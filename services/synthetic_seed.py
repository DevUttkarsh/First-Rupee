"""
Idempotent Synthetic Demo Dataset Generator for FIRST RUPEE.
Ensures at least:
  - 6+ departments
  - 10+ schemes
  - 20+ projects
  - 25+ fictional vendors
  - 220+ financial transactions covering all 12 competition scenarios
  - Isolated ground_truth_labels (never read by the detection engine)
  - Demo Auditor account (auditor_fr / Auditor@2026)

All synthetic records are explicitly tagged as synthetic/demo data.
"""

import json
import random
import sqlite3
from datetime import date, timedelta
from services.duplicate_service import normalize_invoice_number, normalize_vendor_name
from services.risk_engine import record_blocked_duplicate_alert, run_full_risk_scan
from services.security_service import hash_password


def ensure_synthetic_demo_data(db: sqlite3.Connection) -> dict:
    """Populate realistic synthetic data idempotently if transactions table is empty."""
    # Ensure Auditor demo account exists
    existing_aud = db.execute("SELECT id FROM users WHERE username = 'auditor_fr'").fetchone()
    if not existing_aud:
        db.execute(
            """INSERT INTO users (full_name, username, email, password_hash, role, is_active, terms_accepted)
               VALUES (?, ?, ?, ?, 'Auditor', 1, 1)""",
            ("Meera Kulkarni (Audit Officer)", "auditor_fr", "auditor@firstrupee.gov.in", hash_password("Auditor@2026")),
        )
        db.commit()

    tx_count = db.execute("SELECT COUNT(*) FROM financial_transactions").fetchone()[0]
    if tx_count >= 150:
        return {"seeded": False, "transactions": tx_count}

    admin_row = db.execute("SELECT id FROM users WHERE role = 'Admin' ORDER BY id LIMIT 1").fetchone()
    admin_id = admin_row["id"] if admin_row else None

    # Ensure 10+ schemes across existing 7 departments
    depts = {r["code"]: r["id"] for r in db.execute("SELECT id, code FROM departments").fetchall()}
    extra_schemes = [
        ("Smart Village Solar Grid Initiative", "SVSG", depts.get("MORD", 1), 2023, "Solar microgrids for rural panchayats (Synthetic)."),
        ("District Hospital Diagnostic Modernization", "DHDM", depts.get("MOHFW", 5), 2024, "Diagnostic lab and ICU equipment upgrades (Synthetic)."),
        ("Urban Stormwater & Flood Resilience", "USFR", depts.get("MOHUA", 3), 2023, "Urban drainage and flood mitigation works (Synthetic)."),
    ]
    for name, code, did, yr, obj in extra_schemes:
        if not db.execute("SELECT id FROM schemes WHERE code = ?", (code,)).fetchone():
            db.execute(
                "INSERT INTO schemes (name, code, department_id, launch_year, objective, description, is_published) VALUES (?, ?, ?, ?, ?, ?, 1)",
                (name, code, did, yr, obj, obj),
            )

    schemes = {r["code"]: r["id"] for r in db.execute("SELECT id, code FROM schemes").fetchall()}
    states = [r["id"] for r in db.execute("SELECT id FROM locations WHERE level = 'State/UT' ORDER BY id").fetchall()]
    demo_src = db.execute("SELECT id FROM data_sources WHERE source_type = 'Demo Data' LIMIT 1").fetchone()
    demo_src_id = demo_src["id"] if demo_src else None

    # Ensure 22+ projects
    extra_projects = [
        ("FR-SYN-2025-016", "Kharadi Rural Water Pipeline Extension (Synthetic)", "JJM", "MOJS", 68.0, "In Progress", 40000000, 38000000, 32000000),
        ("FR-SYN-2025-017", "Sanganer Solar Microgrid Cluster II (Synthetic)", "SVSG", "MORD", 72.0, "In Progress", 32000000, 30000000, 26000000),
        ("FR-SYN-2025-018", "Nagpur District Lab Equipment Batch (Synthetic)", "DHDM", "MOHFW", 22.0, "Delayed", 25000000, 24000000, 18000000),
        ("FR-SYN-2025-019", "Chennai North Stormwater Culverts (Synthetic)", "USFR", "MOHUA", 55.0, "In Progress", 55000000, 52000000, 40000000),
        ("FR-SYN-2025-020", "Lucknow Rural School Library Block (Synthetic)", "SSA", "MOE", 84.0, "In Progress", 18000000, 17500000, 16000000),
        ("FR-SYN-2025-021", "Zero-Release Bridge Repair Works (Synthetic)", "DRCP", "ROADS", 18.0, "On Hold", 15000000, 14000000, 0),
        ("FR-SYN-2025-022", "Overrun Community Sanitation Complex (Synthetic)", "SBM", "SAN", 31.0, "Delayed", 12000000, 11000000, 10500000),
    ]
    for idx, (pcode, pname, scode, dcode, prog, status, alloc, sanc, rel) in enumerate(extra_projects):
        if not db.execute("SELECT id FROM projects WHERE project_code = ?", (pcode,)).fetchone():
            st_id = states[idx % len(states)]
            cur = db.execute(
                """INSERT INTO projects (
                       project_code, name, scheme_id, department_id, state_id, description, status,
                       start_date, expected_completion_date, progress_percent, data_source_id,
                       record_origin, verification_status, is_published, created_by
                   ) VALUES (?, ?, ?, ?, ?, ?, ?, '2025-04-01', '2026-09-30', ?, ?, 'Demo Data', 'Demo', 1, ?)""",
                (pcode, pname, schemes[scode], depts[dcode], st_id, pname, status, prog, demo_src_id, admin_id),
            )
            pid = cur.lastrowid
            db.execute(
                """INSERT INTO financial_records (
                       project_id, scheme_id, department_id, state_id, financial_year, reporting_period,
                       allocated_amount, sanctioned_amount, released_amount, expenditure_amount,
                       unspent_balance, unspent_calculable, data_source_id, source_reference,
                       record_origin, verification_status, is_published,
                       allocated_paise, sanctioned_paise, released_paise, expenditure_paise
                   ) VALUES (?, ?, ?, ?, '2025-26', 'Annual (Apr-Mar)', ?, ?, ?, 0, ?, 1, ?, ?, 'Demo Data', 'Demo', 1, ?, ?, ?, 0)""",
                (pid, schemes[scode], depts[dcode], st_id, alloc, sanc, rel, rel, demo_src_id, f"SYN-{pcode}",
                 int(alloc * 100), int(sanc * 100), int(rel * 100)),
            )

    projects = [dict(r) for r in db.execute(
        """SELECT p.id, p.project_code, p.department_id, p.scheme_id, p.progress_percent,
                  COALESCE(SUM(fr.sanctioned_paise), 0) AS sanc_p,
                  COALESCE(SUM(fr.released_paise), 0) AS rel_p
           FROM projects p
           LEFT JOIN financial_records fr ON fr.project_id = p.id
           GROUP BY p.id ORDER BY p.id"""
    ).fetchall()]
    proj_by_code = {p["project_code"]: p for p in projects}

    # Ensure 25+ fictional synthetic vendors
    vendor_specs = [
        ("VND-SYN-001", "Sahyadri Civic Infra Pvt Ltd", "Civil Works"),
        ("VND-SYN-002", "Narmada Pipe & Fittings Co", "Water Supply"),
        ("VND-SYN-003", "Deccan Roadbuilders LLP", "Road Works"),
        ("VND-SYN-004", "Vindhya Solar Systems Ltd", "Energy"),
        ("VND-SYN-005", "Kaveri MedTech Instruments", "Healthcare"),
        ("VND-SYN-006", "Aravalli School Furniture Works", "Education"),
        ("VND-SYN-007", "Godavari Sanitation Solutions", "Sanitation"),
        ("VND-SYN-008", "Cauvery Electricals & Cables", "Electrical"),
        ("VND-SYN-009", "Satpura Earthmovers Pvt Ltd", "Civil Works"),
        ("VND-SYN-010", "Malwa Aggregate Suppliers", "Materials"),
        ("VND-SYN-011", "Konkan Hydro Engineering", "Water Supply"),
        ("VND-SYN-012", "Gomti Bitumen & Asphalt Co", "Road Works"),
        ("VND-SYN-013", "Shivalik Prefab Structures", "Civil Works"),
        ("VND-SYN-014", "Chambal Cement Distributors", "Materials"),
        ("VND-SYN-015", "Indus Water Metering Tech", "Water Supply"),
        ("VND-SYN-016", "Bastar Rural Logistics Corp", "Logistics"),
        ("VND-SYN-017", "Thar Green Energy Traders", "Energy"),
        ("VND-SYN-018", "Nilgiri Medical Diagnostics", "Healthcare"),
        ("VND-SYN-019", "Patliputra EduTech Supplies", "Education"),
        ("VND-SYN-020", "Brahmaputra Pump & Valve Ltd", "Water Supply"),
        ("VND-SYN-021", "Kutch Concrete & Culverts", "Road Works"),
        ("VND-SYN-022", "Doab Municipal Services", "Sanitation"),
        ("VND-SYN-023", "Vidarbha Steel & Rebar Co", "Materials"),
        ("VND-SYN-024", "Sahyadri Civic Infrastructure", "Civil Works"),  # Similar vendor name for fuzzy detection!
        ("VND-SYN-025", "Apex Civic Audit Consultants", "Consultancy"),
    ]
    vendor_ids = {}
    for vcode, vname, cat in vendor_specs:
        row = db.execute("SELECT id FROM vendors WHERE vendor_code = ?", (vcode,)).fetchone()
        if row:
            vendor_ids[vcode] = row["id"]
        else:
            cur = db.execute(
                "INSERT INTO vendors (vendor_code, name, normalized_name, gstin_or_pan, category, is_synthetic) VALUES (?, ?, ?, ?, ?, 1)",
                (vcode, vname, normalize_vendor_name(vname), f"SYN-GST-{vcode[-3:]}", cat),
            )
            vendor_ids[vcode] = cur.lastrowid

    # Build 230+ synthetic transactions deterministically
    rng = random.Random(2026)
    base_date = date(2025, 4, 5)
    categories = ["Civil Works", "Equipment", "Materials", "Consultancy", "Sanitation"]
    normal_projects = [p for p in projects if p["project_code"] not in ("FR-SYN-2025-021", "FR-SYN-2025-022", "PRJ0037", "PRJ0117", "PRJ0153")]

    def insert_tx(tx_id, pay_ref, inv_no, vcode, proj, tx_date_str, inv_inr, paid_inr, app_ref, cat,
                  expected_flagged=0, anomaly_type="Normal", notes="Synthetic normal payment",
                  is_partial=0, is_recurring=0):
        vid = vendor_ids[vcode]
        inv_paise = int(round(inv_inr * 100))
        paid_paise = int(round(paid_inr * 100))
        fy = "2025-26" if tx_date_str >= "2025-04-01" else "2024-25"
        norm_inv = normalize_invoice_number(inv_no)

        inv_row = db.execute(
            "SELECT id FROM invoices WHERE normalized_invoice_number = ? AND vendor_id = ?",
            (norm_inv, vid),
        ).fetchone()
        if inv_row:
            inv_id = inv_row["id"]
        else:
            inv_cur = db.execute(
                """INSERT INTO invoices (invoice_number, normalized_invoice_number, vendor_id, project_id, department_id, scheme_id,
                       invoice_date, invoice_amount_paise, approved_amount_paise, approval_reference, status)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (inv_no, norm_inv, vid, proj["id"], proj["department_id"], proj["scheme_id"], tx_date_str,
                 inv_paise, inv_paise, app_ref, "Paid" if paid_paise >= inv_paise else "Partially Paid"),
            )
            inv_id = inv_cur.lastrowid

        cur = db.execute(
            """INSERT INTO financial_transactions (
                   transaction_id, payment_reference, invoice_id, invoice_number, normalized_invoice_number,
                   vendor_id, department_id, scheme_id, project_id, transaction_date, financial_year,
                   invoice_amount_paise, paid_amount_paise, approval_reference, expenditure_category,
                   source_origin, is_partial_payment, is_recurring_legitimate, created_by
               ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'Synthetic Demo', ?, ?, ?)""",
            (tx_id, pay_ref, inv_id, inv_no, norm_inv, vid, proj["department_id"], proj["scheme_id"],
             proj["id"], tx_date_str, fy, inv_paise, paid_paise, app_ref, cat, is_partial, is_recurring, admin_id),
        )
        tx_pk = cur.lastrowid
        db.execute(
            "INSERT INTO payments (transaction_pk, payment_reference, invoice_id, vendor_id, project_id, payment_date, paid_amount_paise) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (tx_pk, pay_ref, inv_id, vid, proj["id"], tx_date_str, paid_paise),
        )
        db.execute(
            "INSERT OR IGNORE INTO ground_truth_labels (transaction_id, expected_flagged, anomaly_type, notes) VALUES (?, ?, ?, ?)",
            (tx_id, expected_flagged, anomaly_type, notes),
        )
        return tx_pk

    # 1. 200 Normal synthetic baseline transactions (including legitimate recurring & partial payments)
    tx_idx = 1
    for i in range(200):
        proj = normal_projects[i % len(normal_projects)]
        vcode = f"VND-SYN-{(i % 22) + 1:03d}"
        cat = categories[i % len(categories)]
        tdate = (base_date + timedelta(days=(i * 2) % 340)).isoformat()
        amt = round(rng.uniform(45000, 340000), 2)
        tx_id = f"TX-SYN-{tx_idx:04d}"
        pay_ref = f"PAY-2025-{tx_idx:05d}"
        inv_no = f"INV-{2025}-{tx_idx:04d}"
        app_ref = f"APR-GOV-{2025}-{tx_idx:04d}"
        insert_tx(tx_id, pay_ref, inv_no, vcode, proj, tdate, amt, amt, app_ref, cat, 0, "Normal", "Baseline synthetic payment")
        tx_idx += 1

    # Scenario 12: Legitimate monthly recurring consultancy retainer (different months > 25 days apart, distinct invoices)
    p_rec = proj_by_code["FR-KA-2025-003"]
    for m, dt in enumerate(["2025-05-05", "2025-06-05", "2025-07-05"], start=1):
        insert_tx(f"TX-SYN-{tx_idx:04d}", f"PAY-REC-{m:03d}", f"INV-RET-2025-0{m}", "VND-SYN-025", p_rec, dt,
                  125000.0, 125000.0, f"APR-RET-0{m}", "Consultancy", 0, "Legitimate Recurring",
                  "Authorized monthly consultancy retainer", is_recurring=1)
        tx_idx += 1

    # Scenario 12b: Legitimate authorized partial payments (50% + 50% = 100% of invoice)
    p_part = proj_by_code["FR-TN-2025-006"]
    insert_tx(f"TX-SYN-{tx_idx:04d}", "PAY-PART-001", "INV-PART-2025-01", "VND-SYN-015", p_part, "2025-08-10",
              600000.0, 300000.0, "APR-PART-01", "Equipment", 0, "Legitimate Partial", "Tranche 1 of 2", is_partial=1)
    tx_idx += 1
    insert_tx(f"TX-SYN-{tx_idx:04d}", "PAY-PART-002", "INV-PART-2025-01", "VND-SYN-015", p_part, "2025-09-12",
              600000.0, 300000.0, "APR-PART-01", "Equipment", 0, "Legitimate Partial", "Tranche 2 of 2", is_partial=1)
    tx_idx += 1

    # Scenario 1: Duplicate invoices (same vendor, exact invoice re-billed under new payment ref)
    p_dup = proj_by_code["FR-SYN-2025-016"]
    insert_tx(f"TX-SYN-{tx_idx:04d}", "PAY-DUPINV-01", "INV-PIPE-8801", "VND-SYN-002", p_dup, "2025-10-02",
              285000.0, 285000.0, "APR-PIPE-8801", "Water Supply", 0, "Normal", "Original invoice")
    tx_idx += 1
    insert_tx(f"TX-SYN-{tx_idx:04d}", "PAY-DUPINV-02", "INV-PIPE-8801", "VND-SYN-002", p_dup, "2025-10-06",
              285000.0, 285000.0, "APR-PIPE-8801", "Water Supply", 1, "Duplicate Invoice", "Duplicate invoice billing")
    tx_idx += 1

    # Scenario 3: Modified invoice reference (INV-SOL-4420 vs INV/SOL/4420A + fuzzy vendor clone)
    p_mod = proj_by_code["FR-SYN-2025-017"]
    insert_tx(f"TX-SYN-{tx_idx:04d}", "PAY-MOD-01", "INV-SOL-4420", "VND-SYN-001", p_mod, "2025-10-12",
              310000.0, 310000.0, "APR-SOL-4420", "Civil Works", 0, "Normal", "Original solar civil invoice")
    tx_idx += 1
    insert_tx(f"TX-SYN-{tx_idx:04d}", "PAY-MOD-02", "INV-SOL-4420A", "VND-SYN-001", p_mod, "2025-10-15",
              310000.0, 310000.0, "APR-SOL-4420", "Civil Works", 1, "Modified Invoice Ref", "Minor suffix variation on invoice")
    tx_idx += 1
    insert_tx(f"TX-SYN-{tx_idx:04d}", "PAY-FVND-01", "INV/SOL/4420", "VND-SYN-024", p_mod, "2025-10-16",
              310000.0, 310000.0, "APR-SOL-4421", "Civil Works", 1, "Fuzzy Vendor Clone", "Similar vendor name + matching invoice")
    tx_idx += 1

    # Scenario 4: Abnormally high statistical outlier transactions (Z-score + IQR + Isolation Forest)
    p_high = proj_by_code["FR-SYN-2025-019"]
    for j in range(3):
        insert_tx(f"TX-SYN-{tx_idx:04d}", f"PAY-OUTLIER-0{j+1}", f"INV-OUT-90{j+1}", "VND-SYN-009", p_high,
                  f"2025-11-0{j+2}", 4850000.0 + j * 400000, 4850000.0 + j * 400000, f"APR-OUT-90{j+1}",
                  "Civil Works", 1, "Statistical High Outlier", "Abnormally high payment vs peer group")
        tx_idx += 1

    # Scenario 5: Budget overrun on FR-SYN-2025-022 (Sanctioned ₹1.10 Cr, Released ₹1.05 Cr, spend > ₹1.22 Cr)
    p_over = proj_by_code["FR-SYN-2025-022"]
    for j in range(3):
        insert_tx(f"TX-SYN-{tx_idx:04d}", f"PAY-OVR-0{j+1}", f"INV-OVR-30{j+1}", "VND-SYN-007", p_over,
                  f"2025-11-1{j+1}", 4200000.0, 4200000.0, f"APR-OVR-30{j+1}",
                  "Sanitation", 1, "Budget Overrun", "Cumulative spend exceeds sanctioned budget")
        tx_idx += 1

    # Scenario 6: Spending with ZERO released funds on FR-SYN-2025-021
    p_zero = proj_by_code["FR-SYN-2025-021"]
    for j in range(2):
        insert_tx(f"TX-SYN-{tx_idx:04d}", f"PAY-ZREL-0{j+1}", f"INV-ZREL-10{j+1}", "VND-SYN-003", p_zero,
                  f"2025-12-0{j+1}", 750000.0, 750000.0, f"APR-ZREL-10{j+1}",
                  "Road Works", 1, "Zero Release Spend", "Expenditure recorded with zero released funds")
        tx_idx += 1

    # Scenario 7: Missing approval references
    for j in range(3):
        insert_tx(f"TX-SYN-{tx_idx:04d}", f"PAY-NOAPR-0{j+1}", f"INV-NOAPR-50{j+1}", "VND-SYN-010", normal_projects[j],
                  f"2025-12-0{j+3}", 380000.0, 380000.0, "",
                  "Materials", 1, "Missing Approval", "No approval reference provided")
        tx_idx += 1

    # Scenario 8: Invoice overpayment (paid > invoice amount)
    for j in range(2):
        insert_tx(f"TX-SYN-{tx_idx:04d}", f"PAY-OVRPAY-0{j+1}", f"INV-OVRP-70{j+1}", "VND-SYN-008", normal_projects[j + 3],
                  f"2025-12-1{j+1}", 250000.0, 395000.0, f"APR-OVRP-70{j+1}",
                  "Equipment", 1, "Invoice Overpayment", "Paid amount exceeds invoice value")
        tx_idx += 1

    # Scenario 9: Excessive vendor concentration (VND-SYN-023 gets 4 large payments on FR-SYN-2025-020)
    p_conc = proj_by_code["FR-SYN-2025-020"]
    for j in range(4):
        insert_tx(f"TX-SYN-{tx_idx:04d}", f"PAY-CONC-0{j+1}", f"INV-CONC-20{j+1}", "VND-SYN-023", p_conc,
                  f"2026-01-0{j+2}", 1900000.0, 1900000.0, f"APR-CONC-20{j+1}",
                  "Civil Works", 1, "Vendor Concentration", "Single vendor dominates project payments")
        tx_idx += 1

    # Scenario 10: High spending inconsistent with low physical progress (FR-SYN-2025-018: 22% progress, >85% spend)
    p_prog = proj_by_code["FR-SYN-2025-018"]
    for j in range(3):
        insert_tx(f"TX-SYN-{tx_idx:04d}", f"PAY-PROG-0{j+1}", f"INV-PROG-40{j+1}", "VND-SYN-005", p_prog,
                  f"2026-01-1{j+2}", 7100000.0, 7100000.0, f"APR-PROG-40{j+1}",
                  "Equipment", 1, "Progress Mismatch", "High spend despite 22% physical completion")
        tx_idx += 1

    # Scenario 11: Potential transaction splitting just below ₹5,00,000 approval threshold
    p_split = proj_by_code["FR-MH-2024-001"]
    for j, amt in enumerate([488000.0, 492000.0, 495000.0], start=1):
        insert_tx(f"TX-SYN-{tx_idx:04d}", f"PAY-SPLT-0{j}", f"INV-SPLT-60{j}", "VND-SYN-014", p_split,
                  f"2026-02-0{j+1}", amt, amt, f"APR-SPLT-60{j}",
                  "Materials", 1, "Transaction Splitting", "Multiple same-month invoices just below ₹5L threshold")
        tx_idx += 1

    # Scenario 2: Blocked duplicate payment attempt preserved in import_staging_errors + risk_alerts
    batch_cur = db.execute(
        """INSERT INTO import_batches (filename, file_hash, file_type, total_rows, valid_rows, invalid_rows, duplicate_blocked_rows, status, imported_by, summary_json)
           VALUES ('synthetic_seed_initial_batch.csv', 'seed-initial-synthetic-batch-hash-v1', 'csv', 1, 0, 0, 1, 'Committed', ?, ?)""",
        (admin_id, json.dumps({"note": "Synthetic blocked duplicate demonstration"})),
    )
    bid = batch_cur.lastrowid
    raw_dup = {
        "transaction_id": "TX-SYN-0001",
        "payment_reference": "PAY-2025-00001",
        "invoice_number": "INV-2025-0001",
        "vendor_code": "VND-SYN-001",
        "paid_amount_inr": 150000.0,
    }
    stg_cur = db.execute(
        """INSERT INTO import_staging_errors (batch_id, row_number, raw_json, error_type, error_reason, is_duplicate_evidence)
           VALUES (?, 2, ?, 'Duplicate Payment Blocked', 'Repeated payment_reference PAY-2025-00001 / transaction_id TX-SYN-0001 prevented from posting.', 1)""",
        (bid, json.dumps(raw_dup)),
    )
    db.commit()

    record_blocked_duplicate_alert(
        db, bid, stg_cur.lastrowid,
        {
            "transaction_id": "TX-SYN-0001",
            "project_id": normal_projects[0]["id"],
            "department_id": normal_projects[0]["department_id"],
            "vendor_id": vendor_ids["VND-SYN-001"],
            "paid_amount_paise": 15000000,
        },
        {
            "block_reason": "Duplicate payment_reference 'PAY-2025-00001' already committed.",
            "matches": [{
                "match_type": "Repeated Payment Reference",
                "original_ref": "TX-SYN-0001 (PAY-2025-00001)",
                "matching_ref": "TX-SYN-0001 (PAY-2025-00001)",
                "matching_fields": ["transaction_id", "payment_reference"],
                "similarity_score": 1.0,
                "reason": "Attempted re-import of committed payment reference PAY-2025-00001.",
                "exposure_paise": 15000000,
            }],
        },
    )

    scan_summary = run_full_risk_scan(db)
    return {"seeded": True, "transactions": tx_idx - 1, "scan": scan_summary}
