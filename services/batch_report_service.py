"""
Batch-Specific Financial Analysis & Multi-Format Report Exporter
(DOCX via python-docx, PPTX via python-pptx with native charts/shapes, XLSX via OpenPyXL, CSV).

Every exported report uses actual SQLite analysis results for the selected uploaded batch
(or full ledger when batch_id is None). Never uses hardcoded demo results.
"""

import csv
import io
import json
import sqlite3
from collections import defaultdict
from datetime import datetime, timezone

import openpyxl
from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.shared import Inches, Pt, RGBColor
from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.dml.color import RGBColor as PptxRGB
from pptx.enum.chart import XL_CHART_TYPE, XL_LEGEND_POSITION
from pptx.enum.shapes import MSO_SHAPE
from pptx.util import Inches as PptxIn, Pt as PptxPt

from services.report_service import get_executive_metrics
from services.security_service import format_paise_inr

DISCLAIMER = "AI-generated risk indicators require human verification and do not constitute proof of fraud or corruption."


def get_batch_analysis(db: sqlite3.Connection, batch_id: int | None = None) -> dict | None:
    """
    Gather complete analysis metrics, transactions, alerts, staging errors, and risk distribution
    for a specific uploaded batch (or full ledger if batch_id is None).
    """
    now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")

    if batch_id is not None:
        batch = db.execute(
            """SELECT ib.*, u.username AS imported_by_username
               FROM import_batches ib
               LEFT JOIN users u ON u.id = ib.imported_by
               WHERE ib.id = ?""",
            (batch_id,),
        ).fetchone()
        if not batch:
            return None
        batch_info = dict(batch)

        txs = [
            dict(r)
            for r in db.execute(
                """SELECT ft.*, v.vendor_code, v.name AS vendor_name, d.code AS dept_code,
                          d.name AS department_name, sc.code AS scheme_code, p.project_code, p.name AS project_name
                   FROM financial_transactions ft
                   JOIN vendors v ON v.id = ft.vendor_id
                   JOIN departments d ON d.id = ft.department_id
                   JOIN schemes sc ON sc.id = ft.scheme_id
                   JOIN projects p ON p.id = ft.project_id
                   WHERE ft.batch_id = ?
                   ORDER BY ft.risk_score DESC, ft.id ASC""",
                (batch_id,),
            ).fetchall()
        ]
        staging = [
            dict(r)
            for r in db.execute(
                "SELECT * FROM import_staging_errors WHERE batch_id = ? ORDER BY row_number ASC",
                (batch_id,),
            ).fetchall()
        ]
        tx_pks = [t["id"] for t in txs]
        stg_dup_ids = [s["id"] for s in staging if s["is_duplicate_evidence"]]

        alert_clauses = []
        alert_params: list = []
        if tx_pks:
            placeholders = ",".join("?" for _ in tx_pks)
            alert_clauses.append(f"ra.transaction_pk IN ({placeholders})")
            alert_params.extend(tx_pks)
        if stg_dup_ids:
            placeholders = ",".join("?" for _ in stg_dup_ids)
            alert_clauses.append(f"(ra.target_type = 'staging_duplicate' AND ra.target_id IN ({placeholders}))")
            alert_params.extend(stg_dup_ids)

        if alert_clauses:
            alerts = [
                dict(r)
                for r in db.execute(
                    f"""SELECT ra.*, ft.transaction_id, ft.invoice_number, ft.payment_reference,
                               p.project_code, d.name AS department_name, d.code AS department_code,
                               v.name AS vendor_name
                        FROM risk_alerts ra
                        LEFT JOIN financial_transactions ft ON ft.id = ra.transaction_pk
                        LEFT JOIN projects p ON p.id = ra.project_id
                        LEFT JOIN departments d ON d.id = ra.department_id
                        LEFT JOIN vendors v ON v.id = ra.vendor_id
                        WHERE {' OR '.join(alert_clauses)}
                        ORDER BY ra.risk_score DESC, ra.id ASC""",
                    alert_params,
                ).fetchall()
            ]
        else:
            alerts = []

        total_records = batch_info["total_rows"]
        valid_records = batch_info["valid_rows"]
        rejected_records = batch_info["invalid_rows"]
        duplicate_blocked = batch_info["duplicate_blocked_rows"]
    else:
        batch_info = {
            "id": None,
            "filename": "Full Platform Financial Ledger",
            "file_hash": "All committed batches",
            "file_type": "sqlite",
            "created_at": now_str,
            "imported_by_username": "system",
        }
        txs = [
            dict(r)
            for r in db.execute(
                """SELECT ft.*, v.vendor_code, v.name AS vendor_name, d.code AS dept_code,
                          d.name AS department_name, sc.code AS scheme_code, p.project_code, p.name AS project_name
                   FROM financial_transactions ft
                   JOIN vendors v ON v.id = ft.vendor_id
                   JOIN departments d ON d.id = ft.department_id
                   JOIN schemes sc ON sc.id = ft.scheme_id
                   JOIN projects p ON p.id = ft.project_id
                   ORDER BY ft.risk_score DESC, ft.id DESC
                   LIMIT 250"""
            ).fetchall()
        ]
        staging = [dict(r) for r in db.execute("SELECT * FROM import_staging_errors ORDER BY id DESC LIMIT 50").fetchall()]
        alerts = [
            dict(r)
            for r in db.execute(
                """SELECT ra.*, ft.transaction_id, ft.invoice_number, ft.payment_reference,
                          p.project_code, d.name AS department_name, d.code AS department_code,
                          v.name AS vendor_name
                   FROM risk_alerts ra
                   LEFT JOIN financial_transactions ft ON ft.id = ra.transaction_pk
                   LEFT JOIN projects p ON p.id = ra.project_id
                   LEFT JOIN departments d ON d.id = ra.department_id
                   LEFT JOIN vendors v ON v.id = ra.vendor_id
                   ORDER BY ra.risk_score DESC, ra.id ASC
                   LIMIT 150"""
            ).fetchall()
        ]
        total_records = db.execute("SELECT COUNT(*) FROM financial_transactions").fetchone()[0]
        valid_records = total_records
        rejected_records = db.execute("SELECT COUNT(*) FROM import_staging_errors WHERE is_duplicate_evidence = 0").fetchone()[0]
        duplicate_blocked = db.execute("SELECT COUNT(*) FROM import_staging_errors WHERE is_duplicate_evidence = 1").fetchone()[0]

    # Parse reasons JSON safely for display
    for a in alerts:
        try:
            a["reasons"] = json.loads(a.get("reasons_json") or "[]")
        except ValueError:
            a["reasons"] = [a.get("reasons_json") or ""]
        try:
            a["matched_refs"] = json.loads(a.get("matched_refs_json") or "[]")
        except ValueError:
            a["matched_refs"] = []

    risk_dist = {"Critical": 0, "High": 0, "Medium": 0, "Low": 0}
    for t in txs:
        lvl = t["risk_level"]
        if lvl in risk_dist:
            risk_dist[lvl] += 1
    # Count blocked duplicates as Critical suspicious records in batch summary
    blocked_alerts = [a for a in alerts if a["target_type"] == "staging_duplicate"]
    risk_dist["Critical"] += len(blocked_alerts)

    suspicious_records = sum(1 for t in txs if t["risk_score"] >= 30) + len(blocked_alerts)
    total_invoiced_paise = sum(int(t["invoice_amount_paise"] or 0) for t in txs)
    total_paid_paise = sum(int(t["paid_amount_paise"] or 0) for t in txs)
    estimated_exposure_paise = sum(int(a["exposure_paise"] or 0) for a in alerts if a["risk_level"] in ("Medium", "High", "Critical"))

    dept_totals: dict[str, dict] = defaultdict(lambda: {"invoiced": 0, "paid": 0, "flagged": 0, "count": 0})
    for t in txs:
        dc = t["dept_code"]
        dept_totals[dc]["invoiced"] += int(t["invoice_amount_paise"] or 0)
        dept_totals[dc]["paid"] += int(t["paid_amount_paise"] or 0)
        dept_totals[dc]["count"] += 1
        if t["risk_score"] >= 30:
            dept_totals[dc]["flagged"] += 1

    exec_metrics = get_executive_metrics(db)

    return {
        "batch": batch_info,
        "generated_at": now_str,
        "total_records": total_records,
        "valid_records": valid_records,
        "rejected_records": rejected_records,
        "duplicate_blocked_records": duplicate_blocked,
        "suspicious_records": suspicious_records,
        "risk_distribution": risk_dist,
        "total_invoiced_paise": total_invoiced_paise,
        "total_paid_paise": total_paid_paise,
        "estimated_exposure_paise": estimated_exposure_paise,
        "transactions": txs,
        "alerts": alerts,
        "staging_errors": staging,
        "department_breakdown": [
            {"department": k, **v} for k, v in sorted(dept_totals.items(), key=lambda x: x[1]["paid"], reverse=True)
        ],
        "exec_metrics": exec_metrics,
    }


def export_batch_csv(analysis: dict) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf)
    b = analysis["batch"]
    w.writerow(["# FIRST RUPEE — Dataset Analysis Export"])
    w.writerow([f"# Dataset: {b['filename']}", f"Batch ID: {b['id'] or 'ALL'}", f"Generated: {analysis['generated_at']}"])
    w.writerow([f"# DISCLAIMER: {DISCLAIMER}"])
    w.writerow([
        "transaction_id", "payment_reference", "invoice_number", "transaction_date",
        "department", "scheme", "project_code", "vendor_code", "vendor_name",
        "invoice_amount_inr", "paid_amount_inr", "approval_reference",
        "risk_score", "risk_level"
    ])
    for t in analysis["transactions"]:
        w.writerow([
            t["transaction_id"], t["payment_reference"], t["invoice_number"], t["transaction_date"],
            t["dept_code"], t["scheme_code"], t["project_code"], t["vendor_code"], t["vendor_name"],
            f"{t['invoice_amount_paise']/100:.2f}", f"{t['paid_amount_paise']/100:.2f}", t["approval_reference"],
            t["risk_score"], t["risk_level"],
        ])
    return buf.getvalue().encode("utf-8")


def export_batch_xlsx(analysis: dict) -> bytes:
    wb = openpyxl.Workbook()
    b = analysis["batch"]

    ws = wb.active
    ws.title = "Analysis Summary"
    ws.append(["FIRST RUPEE — Dataset Financial Analysis Report"])
    ws.append(["Dataset", b["filename"]])
    ws.append(["Batch ID", b["id"] or "Full Ledger"])
    ws.append(["File SHA-256", b["file_hash"]])
    ws.append(["Generated At", analysis["generated_at"]])
    ws.append(["Disclaimer", DISCLAIMER])
    ws.append([])
    ws.append(["Metric", "Value"])
    ws.append(["Total Rows Uploaded", analysis["total_records"]])
    ws.append(["Valid Committed Records", analysis["valid_records"]])
    ws.append(["Rejected Validation Rows", analysis["rejected_records"]])
    ws.append(["Blocked Duplicate Payment Attempts", analysis["duplicate_blocked_records"]])
    ws.append(["Suspicious Records Flagged", analysis["suspicious_records"]])
    ws.append(["Total Invoiced Amount", format_paise_inr(analysis["total_invoiced_paise"])])
    ws.append(["Total Paid Amount", format_paise_inr(analysis["total_paid_paise"])])
    ws.append(["Estimated Flagged Exposure (Not Confirmed Loss)", format_paise_inr(analysis["estimated_exposure_paise"])])

    ws_tx = wb.create_sheet("Transactions")
    ws_tx.append(["TX ID", "Date", "Dept", "Project", "Vendor", "Invoice #", "Invoiced (INR)", "Paid (INR)", "Approval Ref", "Risk Score", "Risk Level"])
    for t in analysis["transactions"]:
        ws_tx.append([
            t["transaction_id"], t["transaction_date"], t["dept_code"], t["project_code"],
            t["vendor_name"], t["invoice_number"], round(t["invoice_amount_paise"] / 100, 2),
            round(t["paid_amount_paise"] / 100, 2), t["approval_reference"], t["risk_score"], t["risk_level"],
        ])

    ws_al = wb.create_sheet("Detected Irregularities")
    ws_al.append(["Alert ID", "TX / Target", "Category", "Method", "Score", "Level", "Exposure (INR)", "Reasons", "Recommended Action"])
    for a in analysis["alerts"]:
        ws_al.append([
            a["id"], a.get("transaction_id") or a["target_type"], a["anomaly_category"], a["detection_method"],
            a["risk_score"], a["risk_level"], round((a["exposure_paise"] or 0) / 100, 2),
            " | ".join(a.get("reasons", [])), a["recommended_action"],
        ])

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def export_batch_docx(analysis: dict) -> bytes:
    """Generate a formatted Word (.docx) audit report using python-docx."""
    doc = Document()
    b = analysis["batch"]

    # Style defaults
    normal_style = doc.styles["Normal"]
    normal_style.font.name = "Calibri"
    normal_style.font.size = Pt(10.5)
    normal_style.font.color.rgb = RGBColor(0x0F, 0x17, 0x2A)

    # 1. Branding Header
    h = doc.add_heading("FIRST RUPEE — Public Financial Intelligence & Audit Report", level=0)
    for run in h.runs:
        run.font.color.rgb = RGBColor(0x25, 0x63, 0xEB)
    sub = doc.add_paragraph("Every Rupee Accounted For.  |  TECHKATHON 2026 Anti-Corruption Intelligence Platform")
    sub.runs[0].font.color.rgb = RGBColor(0x64, 0x74, 0x8B)
    sub.runs[0].font.size = Pt(10)

    disc = doc.add_paragraph()
    r_disc = disc.add_run(f"RESPONSIBLE AI DISCLAIMER: {DISCLAIMER}")
    r_disc.bold = True
    r_disc.font.color.rgb = RGBColor(0xDC, 0x26, 0x26)
    r_disc.font.size = Pt(9.5)

    # 2. Executive Summary & Uploaded Dataset Info
    doc.add_heading("1. Executive Summary & Dataset Metadata", level=1)
    meta_table = doc.add_table(rows=1, cols=2)
    meta_table.style = "Table Grid"
    meta_table.alignment = WD_TABLE_ALIGNMENT.CENTER
    meta_rows = [
        ("Dataset Filename", str(b["filename"])),
        ("Batch ID / Scope", str(b["id"] if b["id"] is not None else "Full Ledger")),
        ("File SHA-256 Digest", str(b["file_hash"])),
        ("Report Generated", analysis["generated_at"]),
        ("Total Records / Valid / Rejected", f"{analysis['total_records']} total / {analysis['valid_records']} committed / {analysis['rejected_records']} rejected"),
        ("Blocked Duplicate Payment Attempts", str(analysis["duplicate_blocked_records"])),
        ("Suspicious Records Flagged", str(analysis["suspicious_records"])),
        ("Risk Distribution (C / H / M / L)", f"{analysis['risk_distribution']['Critical']} / {analysis['risk_distribution']['High']} / {analysis['risk_distribution']['Medium']} / {analysis['risk_distribution']['Low']}"),
        ("Estimated Flagged Exposure (Not Confirmed Loss)", format_paise_inr(analysis["estimated_exposure_paise"])),
    ]
    meta_table.rows[0].cells[0].text = "Metric / Field"
    meta_table.rows[0].cells[1].text = "Observed Value"
    for k, v in meta_rows:
        row = meta_table.add_row().cells
        row[0].text = k
        row[1].text = v

    # 3. Financial Overview
    doc.add_heading("2. Financial Overview", level=1)
    doc.add_paragraph(
        f"Committed batch transactions total {format_paise_inr(analysis['total_paid_paise'])} paid against "
        f"{format_paise_inr(analysis['total_invoiced_paise'])} invoiced across {len(analysis['department_breakdown'])} department(s). "
        f"Across the broader platform ledger, sanctioned funds total {format_paise_inr(analysis['exec_metrics']['total_sanctioned_paise'])}, "
        f"released funds total {format_paise_inr(analysis['exec_metrics']['total_released_paise'])}, "
        f"and tracked expenditure totals {format_paise_inr(analysis['exec_metrics']['total_expenditure_paise'])}."
    )
    if analysis["department_breakdown"]:
        dtbl = doc.add_table(rows=1, cols=5)
        dtbl.style = "Table Grid"
        for i, title in enumerate(["Department", "TX Count", "Invoiced", "Paid", "Flagged TXs"]):
            dtbl.rows[0].cells[i].text = title
        for d in analysis["department_breakdown"]:
            rc = dtbl.add_row().cells
            rc[0].text = d["department"]
            rc[1].text = str(d["count"])
            rc[2].text = format_paise_inr(d["invoiced"])
            rc[3].text = format_paise_inr(d["paid"])
            rc[4].text = str(d["flagged"])

    # 4. Detected Irregularities & Supporting Evidence
    doc.add_heading("3. Detected Irregularities & Supporting Evidence", level=1)
    if analysis["alerts"]:
        for a in analysis["alerts"][:35]:
            p = doc.add_paragraph()
            run_hdr = p.add_run(
                f"Alert #{a['id']} — {a.get('transaction_id') or a['target_type']} | "
                f"{a['anomaly_category']} | Score: {a['risk_score']}/100 ({a['risk_level']})"
            )
            run_hdr.bold = True
            doc.add_paragraph(
                f"Method: {a['detection_method']} | Exposure: {format_paise_inr(a['exposure_paise'])} | "
                f"Actual: {a.get('actual_value') or 'N/A'} | Benchmark: {a.get('benchmark_value') or 'N/A'}",
                style="List Bullet",
            )
            for reason in a.get("reasons", [])[:4]:
                doc.add_paragraph(f"Evidence: {reason}", style="List Bullet")
            doc.add_paragraph(f"Recommended Action: {a['recommended_action']}", style="List Bullet")
    else:
        doc.add_paragraph("No irregularities or duplicate attempts exceeded the risk reporting threshold in this dataset.")

    # 5. Transaction-wise Risk Scores
    doc.add_heading("4. Transaction-Wise Risk Scores", level=1)
    if analysis["transactions"]:
        ttbl = doc.add_table(rows=1, cols=7)
        ttbl.style = "Table Grid"
        for i, title in enumerate(["TX ID", "Dept", "Project", "Vendor", "Paid", "Score", "Level"]):
            ttbl.rows[0].cells[i].text = title
        for t in analysis["transactions"][:80]:
            rc = ttbl.add_row().cells
            rc[0].text = t["transaction_id"]
            rc[1].text = t["dept_code"]
            rc[2].text = t["project_code"]
            rc[3].text = t["vendor_name"][:24]
            rc[4].text = format_paise_inr(t["paid_amount_paise"])
            rc[5].text = str(t["risk_score"])
            rc[6].text = t["risk_level"]

    # 6. AI/ML Methodology, Recommendations & Limitations
    doc.add_heading("5. AI/ML Methodology & Investigation Recommendations", level=1)
    doc.add_paragraph(
        "FIRST RUPEE combines: (1) Normalized + difflib fuzzy duplicate screening (up to 30 pts), "
        "(2) Peer-group Z-Score, IQR, and 60-tree pure-Python Custom Isolation Forest with fixed seed=42 (up to 25 pts), "
        "(3) Deterministic budget, zero-release, and spend-vs-progress rules (up to 20 pts), "
        "(4) Vendor concentration checks (up to 15 pts), and (5) Approval & threshold-splitting checks (up to 10 pts)."
    )
    doc.add_paragraph(
        "Recommended Next Steps: Prioritize Critical (80–100) and High (60–79) alerts in the Investigations Queue, "
        "verify blocked duplicates in Import Staging, inspect physical milestones against spend, and document Mandatory Reasons before resolving or dismissing cases."
    )
    doc.add_heading("6. Model Limitations & Responsible AI", level=1)
    doc.add_paragraph(
        f"Small peer groups (<4 records) fall back to department or global baselines. Weights are configurable prototype thresholds, not fraud probabilities. {DISCLAIMER}"
    )

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def export_batch_pptx(analysis: dict) -> bytes:
    """Generate a light-theme 8-slide PowerPoint (.pptx) presentation using native shapes and charts."""
    prs = Presentation()
    prs.slide_width = PptxIn(13.333)
    prs.slide_height = PptxIn(7.5)
    blank_layout = prs.slide_layouts[6]

    BG = PptxRGB(0xF5, 0xF7, 0xFB)
    SURFACE = PptxRGB(0xFF, 0xFF, 0xFF)
    ACCENT = PptxRGB(0x25, 0x63, 0xEB)
    INK = PptxRGB(0x0F, 0x17, 0x2A)
    MUTED = PptxRGB(0x64, 0x74, 0x8B)
    BORDER = PptxRGB(0xE2, 0xE8, 0xF0)
    DANGER = PptxRGB(0xDC, 0x26, 0x26)
    SUCCESS = PptxRGB(0x05, 0x96, 0x69)

    b = analysis["batch"]

    def init_slide(title_text: str, subtitle_text: str = ""):
        slide = prs.slides.add_slide(blank_layout)
        bg = slide.background.fill
        bg.solid()
        bg.fore_color.rgb = BG
        # Top accent strip
        bar = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, PptxIn(0), PptxIn(0), PptxIn(13.333), PptxIn(0.1))
        bar.fill.solid()
        bar.fill.fore_color.rgb = ACCENT
        bar.line.fill.background()

        tb = slide.shapes.add_textbox(PptxIn(0.6), PptxIn(0.32), PptxIn(12.1), PptxIn(0.85))
        tf = tb.text_frame
        tf.word_wrap = True
        p = tf.paragraphs[0]
        p.text = title_text
        p.font.size = PptxPt(24)
        p.font.bold = True
        p.font.color.rgb = INK
        if subtitle_text:
            p2 = tf.add_paragraph()
            p2.text = subtitle_text
            p2.font.size = PptxPt(12)
            p2.font.color.rgb = MUTED

        # Footer disclaimer
        ft = slide.shapes.add_textbox(PptxIn(0.6), PptxIn(7.05), PptxIn(12.1), PptxIn(0.35))
        fp = ft.text_frame.paragraphs[0]
        fp.text = f"FIRST RUPEE  •  {DISCLAIMER}"
        fp.font.size = PptxPt(9.5)
        fp.font.color.rgb = MUTED
        return slide

    def add_card(slide, left, top, width, height, title, value, sub="", val_color=INK):
        box = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, PptxIn(left), PptxIn(top), PptxIn(width), PptxIn(height))
        box.fill.solid()
        box.fill.fore_color.rgb = SURFACE
        box.line.color.rgb = BORDER
        tb = slide.shapes.add_textbox(PptxIn(left + 0.2), PptxIn(top + 0.15), PptxIn(width - 0.4), PptxIn(height - 0.3))
        tf = tb.text_frame
        tf.word_wrap = True
        p0 = tf.paragraphs[0]
        p0.text = title
        p0.font.size = PptxPt(11.5)
        p0.font.color.rgb = MUTED
        p1 = tf.add_paragraph()
        p1.text = value
        p1.font.size = PptxPt(22)
        p1.font.bold = True
        p1.font.color.rgb = val_color
        if sub:
            p2 = tf.add_paragraph()
            p2.text = sub
            p2.font.size = PptxPt(10.5)
            p2.font.color.rgb = MUTED

    # Slide 1: Title Slide
    s1 = init_slide("FIRST RUPEE — Financial Analysis Report", "Every Rupee Accounted For.  |  AI-Powered Public Financial Intelligence & Audit")
    hero = s1.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, PptxIn(0.6), PptxIn(1.5), PptxIn(12.1), PptxIn(4.8))
    hero.fill.solid()
    hero.fill.fore_color.rgb = SURFACE
    hero.line.color.rgb = BORDER
    # Native vector shield/badge accent
    badge = s1.shapes.add_shape(MSO_SHAPE.PENTAGON, PptxIn(1.0), PptxIn(2.0), PptxIn(1.1), PptxIn(1.2))
    badge.fill.solid()
    badge.fill.fore_color.rgb = ACCENT
    badge.line.fill.background()
    btf = badge.text_frame
    btf.paragraphs[0].text = "₹"
    btf.paragraphs[0].font.size = PptxPt(36)
    btf.paragraphs[0].font.bold = True
    btf.paragraphs[0].font.color.rgb = SURFACE

    htb = s1.shapes.add_textbox(PptxIn(2.4), PptxIn(2.0), PptxIn(9.8), PptxIn(3.8))
    htf = htb.text_frame
    htf.word_wrap = True
    hp0 = htf.paragraphs[0]
    hp0.text = f"Dataset: {b['filename']}"
    hp0.font.size = PptxPt(22)
    hp0.font.bold = True
    hp0.font.color.rgb = INK
    for line in [
        f"Batch ID: {b['id'] if b['id'] is not None else 'Full Ledger'}   |   Generated: {analysis['generated_at']}",
        f"SHA-256 Digest: {b['file_hash']}",
        f"Records Evaluated: {analysis['total_records']}  (Committed: {analysis['valid_records']}, Rejected: {analysis['rejected_records']}, Blocked Duplicates: {analysis['duplicate_blocked_records']})",
        f"Suspicious Items Flagged: {analysis['suspicious_records']}  |  Estimated Exposure: {format_paise_inr(analysis['estimated_exposure_paise'])}",
    ]:
        p = htf.add_paragraph()
        p.text = line
        p.font.size = PptxPt(13)
        p.font.color.rgb = MUTED
        p.space_before = PptxPt(10)

    # Slide 2: Executive Summary
    s2 = init_slide("Executive Summary", f"Batch Analysis for {b['filename']}")
    add_card(s2, 0.6, 1.4, 2.85, 1.6, "Total Uploaded Rows", str(analysis["total_records"]), f"Valid committed: {analysis['valid_records']}")
    add_card(s2, 3.65, 1.4, 2.85, 1.6, "Rejected / Blocked Dup", f"{analysis['rejected_records']} / {analysis['duplicate_blocked_records']}", "Preserved in Import Staging", DANGER)
    add_card(s2, 6.7, 1.4, 2.85, 1.6, "Suspicious Records", str(analysis["suspicious_records"]), f"Critical: {analysis['risk_distribution']['Critical']}, High: {analysis['risk_distribution']['High']}", DANGER)
    add_card(s2, 9.75, 1.4, 2.95, 1.6, "Est. Flagged Exposure", format_paise_inr(analysis["estimated_exposure_paise"]), "Estimated flagged value (not loss)", DANGER)
    add_card(s2, 0.6, 3.3, 5.9, 3.2, "Committed Financial Totals", format_paise_inr(analysis["total_paid_paise"]),
             f"Total Invoiced in Batch: {format_paise_inr(analysis['total_invoiced_paise'])}\nPlatform Sanctioned: {format_paise_inr(analysis['exec_metrics']['total_sanctioned_paise'])}\nPlatform Released: {format_paise_inr(analysis['exec_metrics']['total_released_paise'])}", ACCENT)
    add_card(s2, 6.8, 3.3, 5.9, 3.2, "Detection Coverage", f"{len(analysis['alerts'])} Alerts",
             "All uploaded records automatically screened via Normalized + Difflib Duplicate Engine, Peer-Group Z-Score/IQR, Custom Isolation Forest (seed=42), Budget & Progress Rules, and Approval Controls.", SUCCESS)

    # Slide 3: Budget and Expenditure Analysis (Native PowerPoint Column Chart)
    s3 = init_slide("Budget and Expenditure Analysis", "Department-wise Invoiced vs Paid Amounts in Selected Dataset (INR)")
    chart_data = CategoryChartData()
    depts = analysis["department_breakdown"][:7]
    if depts:
        chart_data.categories = [d["department"] for d in depts]
        chart_data.add_series("Invoiced (INR)", [round(d["invoiced"] / 100, 2) for d in depts])
        chart_data.add_series("Paid (INR)", [round(d["paid"] / 100, 2) for d in depts])
    else:
        chart_data.categories = ["No Committed Data"]
        chart_data.add_series("Invoiced (INR)", [0])
        chart_data.add_series("Paid (INR)", [0])
    c3 = s3.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, PptxIn(0.6), PptxIn(1.35), PptxIn(12.1), PptxIn(5.4), chart_data).chart
    c3.has_legend = True
    c3.legend.position = XL_LEGEND_POSITION.BOTTOM

    # Slide 4: AI-Detected Financial Irregularities
    s4 = init_slide("AI-Detected Financial Irregularities", f"Top Flagged Records ({len(analysis['alerts'])} total alerts)")
    top_alerts = analysis["alerts"][:8]
    rows_n = max(2, len(top_alerts) + 1)
    tbl_shape = s4.shapes.add_table(rows_n, 5, PptxIn(0.6), PptxIn(1.35), PptxIn(12.1), PptxIn(5.3))
    tbl = tbl_shape.table
    for i, col_name in enumerate(["TX / Target", "Anomaly Category", "Method", "Score", "Exposure"]):
        tbl.cell(0, i).text = col_name
    if top_alerts:
        for r_idx, a in enumerate(top_alerts, start=1):
            tbl.cell(r_idx, 0).text = str(a.get("transaction_id") or a["target_type"])
            tbl.cell(r_idx, 1).text = str(a["anomaly_category"])
            tbl.cell(r_idx, 2).text = str(a["detection_method"])[:42]
            tbl.cell(r_idx, 3).text = f"{a['risk_score']} ({a['risk_level']})"
            tbl.cell(r_idx, 4).text = format_paise_inr(a["exposure_paise"])
    else:
        tbl.cell(1, 0).text = "None"
        tbl.cell(1, 1).text = "No irregularities flagged in this dataset"

    # Slide 5: Risk Distribution and Financial Charts (Native Doughnut Chart)
    s5 = init_slide("Risk Distribution & Severity Breakdown", "Transaction & Blocked-Duplicate Risk Tiers (0–100 Scale)")
    rd_data = CategoryChartData()
    rd = analysis["risk_distribution"]
    rd_data.categories = ["Critical (80-100)", "High (60-79)", "Medium (30-59)", "Low (0-29)"]
    rd_data.add_series("Records", [rd["Critical"], rd["High"], rd["Medium"], rd["Low"]])
    c5 = s5.shapes.add_chart(XL_CHART_TYPE.DOUGHNUT, PptxIn(0.6), PptxIn(1.4), PptxIn(6.2), PptxIn(5.2), rd_data).chart
    c5.has_legend = True
    c5.legend.position = XL_LEGEND_POSITION.BOTTOM
    add_card(s5, 7.1, 1.4, 5.6, 5.2, "Explainable Weighting Model (Max 100 pts)", "5 Components",
             "• Duplicate-Record Risk: up to 30 pts\n"
             "• ML & Statistical Anomaly: up to 25 pts\n"
             "• Budget & Expenditure Deviation: up to 20 pts\n"
             "• Vendor Concentration Risk: up to 15 pts\n"
             "• Approval Irregularity: up to 10 pts\n\n"
             f"Critical: {rd['Critical']} | High: {rd['High']} | Medium: {rd['Medium']} | Low: {rd['Low']}", ACCENT)

    # Slide 6: Critical Findings and Supporting Evidence
    s6 = init_slide("Critical Findings & Supporting Evidence", "Highest-priority transactions requiring audit officer inspection")
    top3 = analysis["alerts"][:3]
    if top3:
        for idx, a in enumerate(top3):
            reason_txt = " • ".join(a.get("reasons", [])[:2])
            add_card(
                s6, 0.6, 1.35 + idx * 1.82, 12.1, 1.65,
                f"#{a['id']} — {a.get('transaction_id') or a['target_type']} ({a['anomaly_category']})",
                f"Risk {a['risk_score']}/100 ({a['risk_level']})  |  Exposure: {format_paise_inr(a['exposure_paise'])}",
                f"{reason_txt}\nActual: {a.get('actual_value') or 'N/A'}  |  Benchmark: {a.get('benchmark_value') or 'N/A'}",
                DANGER if a["risk_level"] in ("Critical", "High") else INK,
            )
    else:
        add_card(s6, 0.6, 1.8, 12.1, 2.2, "Clean Batch", "0 Critical/High Findings", "All records in this batch passed screening thresholds.", SUCCESS)

    # Slide 7: Investigation Recommendations
    s7 = init_slide("Investigation Recommendations", "Audit workflow: New → Assigned → Under Review → Resolved / Dismissed")
    add_card(
        s7, 0.6, 1.45, 12.1, 5.1, "Recommended Audit Action Plan", "Prioritized Triage",
        "1. Review any blocked duplicate payment attempts in Import Staging before releasing payments.\n"
        "2. Assign Critical (80–100) and High (60–79) alerts to Audit Officers in the Investigations Queue.\n"
        "3. Cross-check zero-release expenditure and budget overruns against official sanction orders.\n"
        "4. Inspect physical milestone photos/field certificates for projects with high spending vs low progress.\n"
        "5. Record verification notes and mandatory reasons when marking false positives or resolving cases.",
        ACCENT,
    )

    # Slide 8: AI Methodology and Limitations
    s8 = init_slide("AI Methodology, Limitations & Responsible Use", "Transparent, local-first statistical and rule-based detection")
    add_card(
        s8, 0.6, 1.45, 5.9, 5.1, "Algorithms Executed Locally", "100% Pure Python",
        "• Duplicate Screening: Key collision + invoice/vendor normalization + difflib similarity\n"
        "• Custom Isolation Forest: 60 trees, seed=42, 5-D financial/progress vectors\n"
        "• Peer-Group Z-Score (|z| >= 2.3) & IQR (1.5x bounds)\n"
        "• Deterministic Financial & Approval Control Rules\n"
        "• Zero paid external AI APIs required", ACCENT,
    )
    add_card(
        s8, 6.8, 1.45, 5.9, 5.1, "Limitations & Mandatory Safeguard", "Human-in-the-Loop",
        "• Risk scores are prototype triage priorities, not calibrated fraud probabilities.\n"
        "• Small peer groups (<4 records) fall back to department/global baselines.\n"
        "• Upfront equipment procurement can precede physical progress %.\n\n"
        f"MANDATORY NOTICE: {DISCLAIMER}", DANGER,
    )

    buf = io.BytesIO()
    prs.save(buf)
    return buf.getvalue()
