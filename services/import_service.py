"""
Unified Financial Import Center (CSV, Excel XLSX, Manual Entry) for FIRST RUPEE.
Validates columns, types, dates, non-negative paise amounts, explicit Department/Scheme/Project mapping,
prevents duplicate file re-import via SHA-256, blocks duplicate payment references into staging evidence,
persists valid rows transactionally, and automatically triggers the financial risk scan.
"""

import csv
import hashlib
import io
import json
import sqlite3
from datetime import datetime
from decimal import Decimal, InvalidOperation
import openpyxl
from services.auth_service import log_audit
from services.duplicate_service import (
    normalize_invoice_number,
    normalize_vendor_name,
    screen_incoming_row,
)
from services.risk_engine import record_blocked_duplicate_alert, run_full_risk_scan


REQUIRED_COLUMNS = [
    "transaction_id",
    "invoice_number",
    "payment_reference",
    "vendor_code",
    "vendor_name",
    "department",
    "scheme",
    "project",
    "transaction_date",
    "invoice_amount",
    "paid_amount",
    "approval_reference",
    "expenditure_category",
]


def _to_paise(val) -> int | None:
    if val is None:
        return None
    s = str(val).replace(",", "").replace("₹", "").strip()
    if s == "":
        return None
    try:
        dec = Decimal(s)
        if dec < 0:
            return -1
        return int((dec * 100).quantize(Decimal("1")))
    except (InvalidOperation, ValueError):
        return None


def _valid_date(val) -> str | None:
    if val is None:
        return None
    if hasattr(val, "strftime"):
        return val.strftime("%Y-%m-%d")
    s = str(val).strip()[:10]
    try:
        return datetime.strptime(s, "%Y-%m-%d").strftime("%Y-%m-%d")
    except ValueError:
        return None


def _derive_fy(date_str: str) -> str:
    yr = int(date_str[:4])
    mo = int(date_str[5:7])
    start = yr if mo >= 4 else yr - 1
    return f"{start}-{str(start + 1)[-2:]}"


def parse_tabular_upload(raw_bytes: bytes, filename: str) -> tuple[list[str], list[dict], str | None]:
    """Parse CSV or XLSX into normalized lowercase header keys + row dicts."""
    ext = filename.rsplit(".", 1)[1].lower() if "." in filename else ""
    if ext == "csv":
        text = raw_bytes.decode("utf-8-sig", errors="replace")
        reader = csv.DictReader(io.StringIO(text))
        if not reader.fieldnames:
            return [], [], "CSV file has no header row."
        headers = [h.strip().lower() for h in reader.fieldnames if h]
        rows = []
        for idx, r in enumerate(reader, start=2):
            norm_r = {k.strip().lower(): (v.strip() if isinstance(v, str) else v) for k, v in r.items() if k}
            norm_r["_row_number"] = idx
            rows.append(norm_r)
        return headers, rows, None

    if ext == "xlsx":
        try:
            wb = openpyxl.load_workbook(io.BytesIO(raw_bytes), read_only=True, data_only=True)
            ws = wb.active
            iter_rows = ws.iter_rows(values_only=True)
            header_raw = next(iter_rows, None)
            if not header_raw:
                return [], [], "Excel workbook is empty."
            headers = [str(h).strip().lower() if h is not None else "" for h in header_raw]
            rows = []
            for idx, vals in enumerate(iter_rows, start=2):
                if all(v is None or str(v).strip() == "" for v in vals):
                    continue
                norm_r = {}
                for h, v in zip(headers, vals):
                    if h:
                        norm_r[h] = v.strip() if isinstance(v, str) else v
                norm_r["_row_number"] = idx
                rows.append(norm_r)
            return [h for h in headers if h], rows, None
        except Exception as exc:
            return [], [], f"Unable to parse XLSX workbook: {exc}"

    return [], [], "Unsupported file extension. Only .csv and .xlsx are accepted."


def _build_lookup_maps(db: sqlite3.Connection) -> dict:
    depts = {}
    for r in db.execute("SELECT id, code, name FROM departments").fetchall():
        depts[r["code"].strip().lower()] = r["id"]
        depts[r["name"].strip().lower()] = r["id"]

    schemes = {}
    for r in db.execute("SELECT id, code, name, department_id FROM schemes").fetchall():
        schemes[r["code"].strip().lower()] = (r["id"], r["department_id"])
        schemes[r["name"].strip().lower()] = (r["id"], r["department_id"])

    projects = {}
    for r in db.execute("SELECT id, project_code, name, department_id, scheme_id FROM projects").fetchall():
        projects[r["project_code"].strip().lower()] = dict(r)
        projects[r["name"].strip().lower()] = dict(r)

    vendors_by_code = {r["vendor_code"].strip().lower(): dict(r) for r in db.execute("SELECT * FROM vendors").fetchall()}
    vendors_by_id = {r["id"]: dict(r) for r in vendors_by_code.values()}
    existing_txs = [dict(r) for r in db.execute("SELECT * FROM financial_transactions").fetchall()]

    return {
        "depts": depts,
        "schemes": schemes,
        "projects": projects,
        "vendors_by_code": vendors_by_code,
        "vendors_by_id": vendors_by_id,
        "existing_txs": existing_txs,
    }


def validate_and_preview_rows(db: sqlite3.Connection, headers: list[str], rows: list[dict], file_hash: str) -> dict:
    """Validate uploaded rows without writing to committed tables."""
    dup_file = db.execute("SELECT id, filename, created_at FROM import_batches WHERE file_hash = ?", (file_hash,)).fetchone()
    missing_cols = [c for c in REQUIRED_COLUMNS if c not in headers]
    if missing_cols:
        return {
            "ok": False,
            "duplicate_file": dict(dup_file) if dup_file else None,
            "error": f"Missing required columns: {', '.join(missing_cols)}",
            "valid_rows": [],
            "invalid_rows": [],
            "duplicate_blocked": [],
        }

    maps = _build_lookup_maps(db)
    seen_tx_in_file = set()
    seen_pay_in_file = set()
    valid_rows = []
    invalid_rows = []
    duplicate_blocked = []

    for row in rows:
        rno = row.get("_row_number", 0)
        errors = []

        tx_id = str(row.get("transaction_id") or "").strip()
        inv_no = str(row.get("invoice_number") or "").strip()
        pay_ref = str(row.get("payment_reference") or "").strip()
        vcode = str(row.get("vendor_code") or "").strip()
        vname = str(row.get("vendor_name") or "").strip()
        dept_key = str(row.get("department") or "").strip().lower()
        scheme_key = str(row.get("scheme") or "").strip().lower()
        proj_key = str(row.get("project") or "").strip().lower()
        tx_date = _valid_date(row.get("transaction_date"))
        inv_paise = _to_paise(row.get("invoice_amount"))
        paid_paise = _to_paise(row.get("paid_amount"))
        app_ref = str(row.get("approval_reference") or "").strip()
        cat = str(row.get("expenditure_category") or "Works").strip() or "Works"

        if not tx_id:
            errors.append("Missing transaction_id")
        if not inv_no:
            errors.append("Missing invoice_number")
        if not pay_ref:
            errors.append("Missing payment_reference")
        if not vcode or not vname:
            errors.append("Missing vendor_code or vendor_name")
        if not tx_date:
            errors.append("Invalid transaction_date (expected YYYY-MM-DD)")
        if inv_paise is None or inv_paise < 0:
            errors.append("Invalid or negative invoice_amount")
        if paid_paise is None or paid_paise < 0:
            errors.append("Invalid or negative paid_amount")

        dept_id = maps["depts"].get(dept_key)
        if not dept_id:
            errors.append(f"Unmapped department '{row.get('department')}' (no silent default allowed)")

        scheme_info = maps["schemes"].get(scheme_key)
        if not scheme_info:
            errors.append(f"Unmapped scheme '{row.get('scheme')}'")
        elif dept_id and scheme_info[1] != dept_id:
            errors.append(f"Scheme '{row.get('scheme')}' does not belong to department '{row.get('department')}'")

        proj_info = maps["projects"].get(proj_key)
        if not proj_info:
            errors.append(f"Unmapped project '{row.get('project')}'")
        elif dept_id and proj_info["department_id"] != dept_id:
            errors.append(f"Project '{row.get('project')}' belongs to a different department")

        if tx_id and tx_id in seen_tx_in_file:
            errors.append(f"Duplicate transaction_id '{tx_id}' within uploaded file")
        if pay_ref and pay_ref in seen_pay_in_file:
            errors.append(f"Duplicate payment_reference '{pay_ref}' within uploaded file")

        if errors:
            invalid_rows.append({"row_number": rno, "raw": row, "reason": "; ".join(errors)})
            continue

        seen_tx_in_file.add(tx_id)
        seen_pay_in_file.add(pay_ref)

        existing_vendor = maps["vendors_by_code"].get(vcode.lower())
        vid = existing_vendor["id"] if existing_vendor else None

        candidate = {
            "transaction_id": tx_id,
            "payment_reference": pay_ref,
            "invoice_number": inv_no,
            "vendor_id": vid,
            "vendor_code": vcode,
            "vendor_name": vname,
            "department_id": dept_id,
            "scheme_id": scheme_info[0],
            "project_id": proj_info["id"],
            "project_code": proj_info["project_code"],
            "transaction_date": tx_date,
            "financial_year": _derive_fy(tx_date),
            "invoice_amount_paise": inv_paise,
            "paid_amount_paise": paid_paise,
            "approval_reference": app_ref,
            "expenditure_category": cat,
        }

        dup_res = screen_incoming_row(candidate, maps["existing_txs"], maps["vendors_by_id"])
        if dup_res["is_blocking_duplicate"]:
            duplicate_blocked.append({
                "row_number": rno,
                "raw": row,
                "candidate": candidate,
                "dup_res": dup_res,
                "reason": dup_res["block_reason"],
            })
        else:
            candidate["dup_warnings"] = [m["reason"] for m in dup_res["matches"]]
            valid_rows.append({"row_number": rno, "raw": row, "candidate": candidate})

    return {
        "ok": True,
        "duplicate_file": dict(dup_file) if dup_file else None,
        "error": None,
        "total_rows": len(rows),
        "valid_rows": valid_rows,
        "invalid_rows": invalid_rows,
        "duplicate_blocked": duplicate_blocked,
    }


def commit_import_batch(
    db: sqlite3.Connection,
    filename: str,
    file_hash: str,
    file_type: str,
    preview: dict,
    user_row,
    ip_address: str | None = None,
) -> dict:
    """Commit validated rows inside a single SQLite transaction, stage errors/duplicates, and trigger risk scan."""
    if preview.get("duplicate_file"):
        return {
            "committed": False,
            "error": f"Duplicate dataset blocked: file '{preview['duplicate_file']['filename']}' with identical SHA-256 was already imported on {preview['duplicate_file']['created_at']}.",
        }
    if not preview.get("ok"):
        return {"committed": False, "error": preview.get("error", "Validation failed.")}

    valid_rows = preview["valid_rows"]
    invalid_rows = preview["invalid_rows"]
    dup_blocked = preview["duplicate_blocked"]
    user_id = user_row["id"] if user_row else None

    try:
        db.execute("BEGIN IMMEDIATE;")
        summary = {
            "valid": len(valid_rows),
            "invalid": len(invalid_rows),
            "duplicate_blocked": len(dup_blocked),
        }
        bcur = db.execute(
            """INSERT INTO import_batches
               (filename, file_hash, file_type, total_rows, valid_rows, invalid_rows, duplicate_blocked_rows, status, imported_by, summary_json)
               VALUES (?, ?, ?, ?, ?, ?, ?, 'Committed', ?, ?)""",
            (filename, file_hash, file_type, preview["total_rows"], len(valid_rows), len(invalid_rows), len(dup_blocked), user_id, json.dumps(summary)),
        )
        batch_id = bcur.lastrowid

        for inv in invalid_rows:
            db.execute(
                """INSERT INTO import_staging_errors (batch_id, row_number, raw_json, error_type, error_reason, is_duplicate_evidence)
                   VALUES (?, ?, ?, 'Validation Error', ?, 0)""",
                (batch_id, inv["row_number"], json.dumps(inv["raw"], default=str), inv["reason"]),
            )

        staged_dup_records = []
        for item in valid_rows:
            c = item["candidate"]
            # Resolve or create vendor safely
            vrow = db.execute("SELECT id FROM vendors WHERE lower(vendor_code) = lower(?)", (c["vendor_code"],)).fetchone()
            if vrow:
                vid = vrow["id"]
            else:
                vcur = db.execute(
                    "INSERT INTO vendors (vendor_code, name, normalized_name, category, is_synthetic) VALUES (?, ?, ?, ?, 1)",
                    (c["vendor_code"], c["vendor_name"], normalize_vendor_name(c["vendor_name"]), c["expenditure_category"]),
                )
                vid = vcur.lastrowid
            c["vendor_id"] = vid

            norm_inv = normalize_invoice_number(c["invoice_number"])
            inv_row = db.execute(
                "SELECT id FROM invoices WHERE normalized_invoice_number = ? AND vendor_id = ?",
                (norm_inv, vid),
            ).fetchone()
            if inv_row:
                inv_id = inv_row["id"]
            else:
                icur = db.execute(
                    """INSERT INTO invoices (invoice_number, normalized_invoice_number, vendor_id, project_id, department_id, scheme_id,
                           invoice_date, invoice_amount_paise, approved_amount_paise, approval_reference, status)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'Open')""",
                    (c["invoice_number"], norm_inv, vid, c["project_id"], c["department_id"], c["scheme_id"],
                     c["transaction_date"], c["invoice_amount_paise"], c["invoice_amount_paise"], c["approval_reference"]),
                )
                inv_id = icur.lastrowid

            tcur = db.execute(
                """INSERT INTO financial_transactions (
                       transaction_id, payment_reference, invoice_id, invoice_number, normalized_invoice_number,
                       vendor_id, department_id, scheme_id, project_id, transaction_date, financial_year,
                       invoice_amount_paise, paid_amount_paise, approval_reference, expenditure_category,
                       batch_id, source_origin, created_by
                   ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'Imported Dataset', ?)""",
                (c["transaction_id"], c["payment_reference"], inv_id, c["invoice_number"], norm_inv,
                 vid, c["department_id"], c["scheme_id"], c["project_id"], c["transaction_date"],
                 c["financial_year"], c["invoice_amount_paise"], c["paid_amount_paise"],
                 c["approval_reference"], c["expenditure_category"], batch_id, user_id),
            )
            tx_pk = tcur.lastrowid
            db.execute(
                "INSERT INTO payments (transaction_pk, payment_reference, invoice_id, vendor_id, project_id, payment_date, paid_amount_paise) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (tx_pk, c["payment_reference"], inv_id, vid, c["project_id"], c["transaction_date"], c["paid_amount_paise"]),
            )

        for blk in dup_blocked:
            scur = db.execute(
                """INSERT INTO import_staging_errors (batch_id, row_number, raw_json, error_type, error_reason, is_duplicate_evidence)
                   VALUES (?, ?, ?, 'Duplicate Blocked', ?, 1)""",
                (batch_id, blk["row_number"], json.dumps(blk["raw"], default=str), blk["reason"]),
            )
            staged_dup_records.append((scur.lastrowid, blk["candidate"], blk["dup_res"]))

        db.commit()
    except Exception as exc:
        db.rollback()
        return {"committed": False, "error": f"Database transaction failed: {exc}"}

    for stg_id, cand, dup_res in staged_dup_records:
        record_blocked_duplicate_alert(db, batch_id, stg_id, cand, dup_res)

    scan_result = run_full_risk_scan(db)
    log_audit(
        db,
        "FINANCIAL_BATCH_IMPORTED",
        f"Imported '{filename}' (SHA-256 {file_hash[:12]}...): {len(valid_rows)} committed, {len(invalid_rows)} rejected, {len(dup_blocked)} duplicate attempts staged.",
        "import_batch",
        batch_id,
        user_row,
        ip_address,
    )
    return {
        "committed": True,
        "batch_id": batch_id,
        "valid_committed": len(valid_rows),
        "invalid_rejected": len(invalid_rows),
        "duplicate_blocked": len(dup_blocked),
        "scan_result": scan_result,
    }


def create_manual_transaction(db: sqlite3.Connection, data: dict, user_row, ip_address: str | None = None) -> dict:
    """Validate and commit a single manual transaction, blocking duplicates and running risk scan."""
    row = {**data, "_row_number": 1}
    fake_hash = hashlib.sha256(f"manual-{datetime.utcnow().isoformat()}-{data.get('transaction_id')}".encode()).hexdigest()
    preview = validate_and_preview_rows(db, REQUIRED_COLUMNS, [row], fake_hash)
    if not preview["ok"]:
        return {"ok": False, "error": preview["error"]}
    if preview["invalid_rows"]:
        return {"ok": False, "error": preview["invalid_rows"][0]["reason"]}
    if preview["duplicate_blocked"]:
        return {"ok": False, "error": preview["duplicate_blocked"][0]["reason"], "duplicate_blocked": True}

    res = commit_import_batch(db, "manual_entry", fake_hash, "manual", preview, user_row, ip_address)
    if not res["committed"]:
        return {"ok": False, "error": res["error"]}
    return {"ok": True, **res}


def build_challenge_dataset_rows() -> list[dict]:
    """
    Reproducible synthetic challenge dataset containing normal records + planted anomalies
    (duplicate invoice, duplicate payment ref, zero-release spend, missing approval,
     invoice overpayment, statistical outlier) for live hackathon judge demonstration.
    """
    return [
        {
            "transaction_id": "TX-CHAL-9001",
            "invoice_number": "INV-CHAL-2026-01",
            "payment_reference": "PAY-CHAL-2026-01",
            "vendor_code": "VND-SYN-001",
            "vendor_name": "Sahyadri Civic Infra Pvt Ltd",
            "department": "MORD",
            "scheme": "PMGSY",
            "project": "FR-MH-2024-001",
            "transaction_date": "2026-03-01",
            "invoice_amount": "245000.00",
            "paid_amount": "245000.00",
            "approval_reference": "APR-CHAL-9001",
            "expenditure_category": "Civil Works",
        },
        {
            "transaction_id": "TX-CHAL-9002",
            "invoice_number": "INV-CHAL-2026-01",
            "payment_reference": "PAY-CHAL-2026-02",
            "vendor_code": "VND-SYN-001",
            "vendor_name": "Sahyadri Civic Infra Pvt Ltd",
            "department": "MORD",
            "scheme": "PMGSY",
            "project": "FR-MH-2024-001",
            "transaction_date": "2026-03-03",
            "invoice_amount": "245000.00",
            "paid_amount": "245000.00",
            "approval_reference": "APR-CHAL-9001",
            "expenditure_category": "Civil Works",
        },
        {
            "transaction_id": "TX-SYN-0001",
            "invoice_number": "INV-2025-0001",
            "payment_reference": "PAY-2025-00001",
            "vendor_code": "VND-SYN-001",
            "vendor_name": "Sahyadri Civic Infra Pvt Ltd",
            "department": "MORD",
            "scheme": "PMGSY",
            "project": "FR-MH-2024-001",
            "transaction_date": "2026-03-04",
            "invoice_amount": "150000.00",
            "paid_amount": "150000.00",
            "approval_reference": "APR-DUP-001",
            "expenditure_category": "Civil Works",
        },
        {
            "transaction_id": "TX-CHAL-9003",
            "invoice_number": "INV-CHAL-2026-03",
            "payment_reference": "PAY-CHAL-2026-03",
            "vendor_code": "VND-SYN-003",
            "vendor_name": "Deccan Roadbuilders LLP",
            "department": "ROADS",
            "scheme": "DRCP",
            "project": "FR-SYN-2025-021",
            "transaction_date": "2026-03-05",
            "invoice_amount": "620000.00",
            "paid_amount": "620000.00",
            "approval_reference": "APR-CHAL-9003",
            "expenditure_category": "Road Works",
        },
        {
            "transaction_id": "TX-CHAL-9004",
            "invoice_number": "INV-CHAL-2026-04",
            "payment_reference": "PAY-CHAL-2026-04",
            "vendor_code": "VND-SYN-008",
            "vendor_name": "Cauvery Electricals & Cables",
            "department": "MOE",
            "scheme": "SSA",
            "project": "FR-RJ-2024-004",
            "transaction_date": "2026-03-06",
            "invoice_amount": "180000.00",
            "paid_amount": "295000.00",
            "approval_reference": "",
            "expenditure_category": "Equipment",
        },
        {
            "transaction_id": "TX-CHAL-9005",
            "invoice_number": "INV-CHAL-2026-05",
            "payment_reference": "PAY-CHAL-2026-05",
            "vendor_code": "VND-SYN-009",
            "vendor_name": "Satpura Earthmovers Pvt Ltd",
            "department": "MOHUA",
            "scheme": "USFR",
            "project": "FR-SYN-2025-019",
            "transaction_date": "2026-03-07",
            "invoice_amount": "5400000.00",
            "paid_amount": "5400000.00",
            "approval_reference": "APR-CHAL-9005",
            "expenditure_category": "Civil Works",
        },
        {
            "transaction_id": "TX-CHAL-9006",
            "invoice_number": "INV-CHAL-2026-06",
            "payment_reference": "PAY-CHAL-2026-06",
            "vendor_code": "VND-SYN-006",
            "vendor_name": "Aravalli School Furniture Works",
            "department": "MOE",
            "scheme": "SSA",
            "project": "FR-MH-2023-007",
            "transaction_date": "2026-03-08",
            "invoice_amount": "140000.00",
            "paid_amount": "140000.00",
            "approval_reference": "APR-CHAL-9006",
            "expenditure_category": "Equipment",
        },
    ]


def build_challenge_csv_bytes() -> bytes:
    rows = build_challenge_dataset_rows()
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=REQUIRED_COLUMNS)
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue().encode("utf-8")


def build_challenge_xlsx_bytes() -> bytes:
    rows = build_challenge_dataset_rows()
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "FirstRupee_Challenge_Data"
    ws.append(REQUIRED_COLUMNS)
    for r in rows:
        ws.append([r[col] for col in REQUIRED_COLUMNS])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
