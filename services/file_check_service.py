import csv
import io
import json
import re
from datetime import datetime
from pathlib import Path
from flask import current_app

from services.auth_service import log_audit
from services.ml_service import iqr_check, save_ml_alerts, z_score_check
from services.submission_service import allowed_file, save_uploaded_document
from services.validation_service import save_validation_results


def generate_sample_id(db) -> str:
    """Generate a unique Sample / Verification ID such as SMPL-2026-0001."""
    year = datetime.utcnow().year
    count = db.execute("SELECT COUNT(*) FROM submissions").fetchone()[0] + 1
    while True:
        candidate = f"SMPL-{year}-{count:04d}"
        exists = db.execute("SELECT id FROM submissions WHERE project_code = ?", (candidate,)).fetchone()
        if not exists:
            return candidate
        count += 1


def build_sample_csv_bytes() -> bytes:
    """Create a sample CSV file with realistic public fund rows (including 1 anomaly row)."""
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([
        "project_id", "department", "financial_year", "reporting_period",
        "allocated_amount_inr", "sanctioned_amount_inr", "released_funds_inr", "actual_expenditure_inr"
    ])
    writer.writerow(["PRJ-SMPL-101", "Water Supply", "2025-26", "Annual (Apr-Mar)", "5000000", "4800000", "4500000", "4120000"])
    writer.writerow(["PRJ-SMPL-102", "Roads", "2025-26", "Annual (Apr-Mar)", "8200000", "8000000", "7500000", "7100000"])
    writer.writerow(["PRJ-SMPL-103", "Sanitation", "2025-26", "Annual (Apr-Mar)", "3400000", "3200000", "2800000", "2650000"])
    writer.writerow(["PRJ-SMPL-104", "Healthcare", "2025-26", "Annual (Apr-Mar)", "4100000", "4000000", "2900000", "3650000"])
    writer.writerow(["PRJ-SMPL-105", "Education", "2025-26", "Annual (Apr-Mar)", "6000000", "5800000", "5200000", "4950000"])
    return buf.getvalue().encode("utf-8")


def build_sample_pdf_bytes() -> bytes:
    """Generate a valid minimal PDF 1.4 document with sample project fund figures (pure Python)."""
    lines = [
        "FIRST-RUPEE / JAN-NIDHI SAMPLE UTILIZATION CERTIFICATE",
        "Sample Reference ID: FR-PDF-SAMPLE-2026",
        "Department: Water Supply & Sanitation",
        "Financial Year: 2025-26 (Annual Apr-Mar)",
        "Allocated Funds: INR 50,00,000.00",
        "Sanctioned Funds: INR 48,00,000.00",
        "Released Funds: INR 42,00,000.00",
        "Actual Expenditure: INR 39,50,000.00",
        "Status: In Progress (78% Physical Completion)",
    ]
    text_cmds = ["BT", "/F1 12 Tf", "50 750 Td", "18 TL"]
    for idx, line in enumerate(lines):
        safe = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        if idx == 0:
            text_cmds.append(f"({safe}) Tj")
        else:
            text_cmds.append(f"T* ({safe}) Tj")
    text_cmds.append("ET")
    stream_data = "\n".join(text_cmds).encode("latin-1")

    objects = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
        b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>\nendobj\n",
        f"4 0 obj\n<< /Length {len(stream_data)} >>\nstream\n".encode("latin-1") + stream_data + b"\nendstream\nendobj\n",
        b"5 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n",
    ]

    pdf = bytearray(b"%PDF-1.4\n")
    offsets = []
    for obj in objects:
        offsets.append(len(pdf))
        pdf.extend(obj)

    xref_pos = len(pdf)
    pdf.extend(f"xref\n0 {len(objects) + 1}\n".encode("latin-1"))
    pdf.extend(b"0000000000 65535 f \n")
    for off in offsets:
        pdf.extend(f"{off:010d} 00000 n \n".encode("latin-1"))
    pdf.extend(f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("latin-1"))
    return bytes(pdf)


def _to_float(val):
    if val is None:
        return None
    s = str(val).replace(",", "").replace("₹", "").strip()
    if not s:
        return None
    try:
        return float(s)
    except ValueError:
        return None


def _analyse_csv_file(raw_bytes: bytes, filename: str):
    """Parse a CSV file, run structural + financial + ML anomaly checks across its rows."""
    text = raw_bytes.decode("utf-8-sig", errors="replace")
    reader = csv.DictReader(io.StringIO(text))
    rows = list(reader)
    headers = reader.fieldnames or []

    val_results = []
    ml_alerts = []

    if not headers or not rows:
        val_results.append({
            "layer": "Layer 3: Structural Validation",
            "check_name": "CSV Structure & Rows",
            "status": "Fail",
            "details": f"File '{filename}' has no readable header columns or data rows.",
        })
        return rows, headers, val_results, ml_alerts, {}

    total_cells = len(rows) * len(headers)
    non_empty = sum(1 for r in rows for h in headers if (r.get(h) or "").strip() != "")
    completeness = round((non_empty / total_cells) * 100.0, 2) if total_cells else 0.0

    val_results.append({
        "layer": "Layer 3: Structural Validation",
        "check_name": "CSV Completeness & Schema",
        "status": "Pass" if completeness >= 85.0 else "Warning",
        "details": f"Parsed {len(rows)} row(s) across {len(headers)} column(s) ({', '.join(headers[:6])}{'...' if len(headers) > 6 else ''}). Completeness: {completeness}%.",
    })

    # Detect financial/amount columns dynamically
    def pick_col(candidates):
        lower_map = {h.lower(): h for h in headers}
        for c in candidates:
            if c in lower_map:
                return lower_map[c]
        return None

    rel_col = pick_col(["released_funds_inr", "released_amount", "released", "sanctioned_amount_inr", "sanctioned_amount"])
    exp_col = pick_col(["actual_expenditure_inr", "expenditure_amount", "amount_spent_inr", "expenditure", "invoice_amount_inr", "amount_inr"])
    alloc_col = pick_col(["allocated_amount_inr", "approved_budget_inr", "allocated_amount", "allocated"])
    id_col = pick_col(["project_id", "invoice_id", "transaction_id", "budget_record_id", "id"])

    amounts = []
    neg_count = 0
    overspend_rows = []

    for idx, r in enumerate(rows, start=1):
        row_id = r.get(id_col) if id_col else f"Row {idx}"
        exp_val = _to_float(r.get(exp_col)) if exp_col else None
        rel_val = _to_float(r.get(rel_col)) if rel_col else None
        alloc_val = _to_float(r.get(alloc_col)) if alloc_col else None

        for v in (exp_val, rel_val, alloc_val):
            if v is not None and v < 0:
                neg_count += 1

        if exp_val is not None:
            amounts.append((row_id, exp_val))
        if exp_val is not None and rel_val is not None and rel_val > 0 and exp_val > rel_val:
            overspend_rows.append((row_id, rel_val, exp_val))

    if neg_count > 0:
        val_results.append({
            "layer": "Layer 4: Financial Rule Validation",
            "check_name": "Non-Negative Financial Values",
            "status": "Fail",
            "details": f"Detected {neg_count} negative financial value(s) in '{filename}'.",
        })
    else:
        val_results.append({
            "layer": "Layer 4: Financial Rule Validation",
            "check_name": "Non-Negative Financial Values",
            "status": "Pass",
            "details": "No negative financial amounts found.",
        })

    if overspend_rows:
        sample_list = ", ".join(f"{rid} (Spent ₹{ex:,.2f} > Released ₹{rl:,.2f})" for rid, rl, ex in overspend_rows[:3])
        val_results.append({
            "layer": "Layer 4: Financial Rule Validation",
            "check_name": "Expenditure vs Released/Sanctioned Check",
            "status": "Warning",
            "details": f"{len(overspend_rows)} row(s) report expenditure exceeding released/sanctioned funds: {sample_list}.",
        })
        for rid, rl, ex in overspend_rows[:5]:
            ml_alerts.append({
                "algorithm": "Financial Ratio Rule",
                "anomaly_category": "Expenditure Exceeds Released Funds",
                "severity": "High",
                "detection_reason": f"Record {rid} reports expenditure ₹{ex:,.2f} exceeding released/sanctioned ₹{rl:,.2f}. Requires examination — not proof of wrongdoing.",
                "supporting_values": json.dumps({"record": rid, "released": rl, "expenditure": ex}),
                "input_summary": f"CSV File '{filename}' ({len(rows)} rows)",
                "limitations": "May reflect prior-period carry-forward or pending tranche release.",
            })

    # Custom ML Z-Score & IQR on numeric amount column
    if len(amounts) >= 4:
        pop = [v for _, v in amounts]
        for rid, val in amounts:
            z_res = z_score_check(pop, val, threshold=2.3)
            iqr_res = iqr_check(pop, val)
            if z_res.get("applicable") and z_res.get("is_anomaly"):
                ml_alerts.append({
                    "algorithm": "Custom Z-Score Detector (Pure Python)",
                    "anomaly_category": "Unusually High Amount Outlier",
                    "severity": "High" if abs(z_res["z_score"]) >= 3.0 else "Medium",
                    "detection_reason": f"Record {rid} amount ₹{val:,.2f} has Z-score {z_res['z_score']} (dataset mean ₹{z_res['mean']:,.2f}).",
                    "supporting_values": json.dumps(z_res),
                    "input_summary": f"Column '{exp_col}' across {len(pop)} rows in '{filename}'",
                    "limitations": "Statistical outlier detection is scale-sensitive and indicates need for review only.",
                })
            elif iqr_res.get("applicable") and iqr_res.get("is_anomaly") and len(ml_alerts) < 12:
                ml_alerts.append({
                    "algorithm": "Custom IQR Detector (Pure Python)",
                    "anomaly_category": "IQR Bound Outlier",
                    "severity": "Medium",
                    "detection_reason": f"Record {rid} amount ₹{val:,.2f} falls outside IQR bounds [₹{iqr_res['lower_bound']:,.2f}, ₹{iqr_res['upper_bound']:,.2f}].",
                    "supporting_values": json.dumps(iqr_res),
                    "input_summary": f"Column '{exp_col}' across {len(pop)} rows in '{filename}'",
                    "limitations": "IQR flags extreme values regardless of project scope.",
                })

    summary = {
        "rows_count": len(rows),
        "completeness": completeness,
        "allocated_sum": sum(_to_float(r.get(alloc_col)) or 0 for r in rows) if alloc_col else None,
        "released_sum": sum(_to_float(r.get(rel_col)) or 0 for r in rows) if rel_col else None,
        "expenditure_sum": sum(_to_float(r.get(exp_col)) or 0 for r in rows) if exp_col else None,
    }
    return rows, headers, val_results, ml_alerts, summary


def _analyse_pdf_file(raw_bytes: bytes, filename: str):
    """Inspect a PDF file header, extract readable text snippets/amounts, and validate structure."""
    val_results = []
    ml_alerts = []

    is_pdf = raw_bytes.startswith(b"%PDF")
    val_results.append({
        "layer": "Layer 3: Structural Validation",
        "check_name": "PDF Signature & Format",
        "status": "Pass" if is_pdf else "Fail",
        "details": "Valid %PDF header signature detected." if is_pdf else "Uploaded file does not have a valid %PDF header.",
    })

    # Extract ASCII/Latin-1 readable text tokens from PDF stream
    decoded = raw_bytes.decode("latin-1", errors="ignore")
    text_chunks = re.findall(r"\(([^()]{3,120})\)", decoded)
    extracted_text = " ".join(text_chunks)
    inr_matches = re.findall(r"(?:INR|Rs\.?|₹)\s*([0-9][0-9,]*(?:\.[0-9]{1,2})?)", extracted_text, flags=re.IGNORECASE)

    if inr_matches:
        val_results.append({
            "layer": "Layer 4: Financial Rule Validation",
            "check_name": "Extracted Monetary Figures",
            "status": "Pass",
            "details": f"Extracted {len(inr_matches)} monetary figure(s) from PDF text: {', '.join(inr_matches[:5])}.",
        })
    else:
        val_results.append({
            "layer": "Layer 4: Financial Rule Validation",
            "check_name": "Extracted Monetary Figures",
            "status": "Warning",
            "details": "No machine-readable INR amounts extracted from PDF text (may be a scanned image PDF; requires Admin visual review).",
        })

    return val_results, ml_alerts, {"extracted_preview": extracted_text[:280], "amounts_found": len(inr_matches)}


def process_uploaded_check_file(db, user_row, file_storage, user_note: str = ""):
    """
    Process a single uploaded CSV or PDF file:
    1. Generate a unique Sample ID (SMPL-YYYY-NNNN).
    2. Store file securely in private_uploads/ and compute SHA-256 hash.
    3. Run structural, financial, and custom ML checks.
    4. Create submission record in 'Submitted' status for Admin review.
    """
    if not file_storage or not file_storage.filename:
        return None, None, "Please select a CSV or PDF file to check."

    filename = file_storage.filename
    ext = filename.rsplit(".", 1)[1].lower() if "." in filename else ""
    if ext not in ("csv", "pdf") or not allowed_file(filename):
        return None, None, "Only CSV (.csv) and PDF (.pdf) files are accepted for automated verification."

    raw_bytes = file_storage.read()
    file_storage.seek(0)

    sample_id = generate_sample_id(db)
    dept = db.execute("SELECT id FROM departments ORDER BY id LIMIT 1").fetchone()
    scheme = db.execute("SELECT id FROM schemes ORDER BY id LIMIT 1").fetchone()
    state = db.execute("SELECT id FROM locations WHERE level = 'State/UT' ORDER BY id LIMIT 1").fetchone()
    today = datetime.utcnow().strftime("%Y-%m-%d")

    if ext == "csv":
        rows, headers, val_results, ml_alerts, summary = _analyse_csv_file(raw_bytes, filename)
        desc = (
            f"Automated CSV Verification ({filename}): {summary.get('rows_count', 0)} row(s), "
            f"{summary.get('completeness', 0)}% completeness, {len(ml_alerts)} ML alert(s) flagged."
        )
        alloc = summary.get("allocated_sum")
        rel = summary.get("released_sum")
        exp = summary.get("expenditure_sum")
    else:
        val_results, ml_alerts, summary = _analyse_pdf_file(raw_bytes, filename)
        desc = (
            f"Automated PDF Verification ({filename}): {summary.get('amounts_found', 0)} monetary figure(s) extracted. "
            f"{'Note: ' + user_note if user_note else 'Ready for Admin visual & documentary review.'}"
        )
        alloc = rel = exp = None

    if user_note:
        desc += f" User Note: {user_note.strip()}"

    cur = db.execute(
        """INSERT INTO submissions (
           user_id, project_code, project_name, scheme_id, department_id, state_id,
           project_status, start_date, expected_completion_date, description,
           financial_year, reporting_period, allocated_amount, released_amount, expenditure_amount,
           source_reference, status
        ) VALUES (?, ?, ?, ?, ?, ?, 'In Progress', ?, ?, ?, '2025-26', 'File Upload Check', ?, ?, ?, ?, 'Submitted')""",
        (
            user_row["id"],
            sample_id,
            f"{ext.upper()} Check: {filename}",
            scheme["id"],
            dept["id"],
            state["id"],
            today,
            today,
            desc,
            alloc,
            rel,
            exp,
            f"Uploaded {ext.upper()}: {filename}",
        ),
    )
    sub_id = cur.lastrowid
    db.commit()

    doc_id, file_hash = save_uploaded_document(
        db, file_storage, user_row["id"], submission_id=sub_id,
        document_type=f"Uploaded {ext.upper()} for Verification", is_public=0
    )

    val_results.insert(0, {
        "layer": "Layer 2: File Integrity",
        "check_name": f"SHA-256 Recorded ({filename})",
        "status": "Pass",
        "details": f"SHA-256: {file_hash[:24]}... Sample ID {sample_id} assigned.",
    })
    val_results.insert(0, {
        "layer": "Layer 1: Source Verification",
        "check_name": "Uploaded Document Origin",
        "status": "Pass",
        "details": f"User-uploaded {ext.upper()} file assigned Sample ID {sample_id}. Pending Admin verification.",
    })

    save_validation_results(db, "submission", sub_id, val_results)
    save_ml_alerts(db, "submission", sub_id, ml_alerts)

    log_audit(
        db,
        "FILE_CHECK_SUBMITTED",
        f"Sample ID {sample_id} created for uploaded file '{filename}' (SHA-256: {file_hash[:16]}..., {len(ml_alerts)} ML alerts).",
        "submission",
        sub_id,
        user_row,
    )
    return sub_id, sample_id, None
