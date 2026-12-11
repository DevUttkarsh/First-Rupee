"""
Unified Financial Metrics, Dashboard Aggregations, Vendor Intelligence,
and CSV / XLSX Report Exports for FIRST RUPEE.

Uses integer paise and avoids double-counting across accounting tables.
"""

import csv
import io
import sqlite3
from datetime import datetime, timezone
import openpyxl
from services.security_service import format_paise_inr


def get_executive_metrics(db: sqlite3.Connection, financial_year: str = "", department_id: int | None = None,
                          scheme_id: int | None = None, project_id: int | None = None) -> dict:
    """
    Single consistent source of truth for executive dashboard & budget monitoring.
    Never double-counts financial_records and financial_transactions for the same project:
    - Sanctioned & Released come from `financial_records` (or allocations).
    - Actual Expenditure uses committed `financial_transactions` sum where present, falling back to `financial_records.expenditure_paise` only when a project has no transaction ledger entries.
    """
    fr_where = ["1=1"]
    fr_params: list = []
    tx_where = ["1=1"]
    tx_params: list = []

    if financial_year:
        fr_where.append("fr.financial_year = ?")
        fr_params.append(financial_year)
        tx_where.append("ft.financial_year = ?")
        tx_params.append(financial_year)
    if department_id:
        fr_where.append("fr.department_id = ?")
        fr_params.append(int(department_id))
        tx_where.append("ft.department_id = ?")
        tx_params.append(int(department_id))
    if scheme_id:
        fr_where.append("fr.scheme_id = ?")
        fr_params.append(int(scheme_id))
        tx_where.append("ft.scheme_id = ?")
        tx_params.append(int(scheme_id))
    if project_id:
        fr_where.append("fr.project_id = ?")
        fr_params.append(int(project_id))
        tx_where.append("ft.project_id = ?")
        tx_params.append(int(project_id))

    fr_sql = " AND ".join(fr_where)
    tx_sql = " AND ".join(tx_where)

    # Project-level budget aggregation avoiding double count
    proj_budgets = db.execute(
        f"""SELECT p.id, p.project_code, p.name, p.status, p.progress_percent,
                   d.id AS dept_id, d.name AS department_name, d.code AS department_code,
                   sc.name AS scheme_name,
                   COALESCE(fr_agg.sanctioned_p, 0) AS sanctioned_paise,
                   COALESCE(fr_agg.released_p, 0) AS released_paise,
                   COALESCE(fr_agg.rec_exp_p, 0) AS rec_exp_paise,
                   COALESCE(tx_agg.tx_exp_p, 0) AS tx_exp_paise,
                   COALESCE(tx_agg.tx_cnt, 0) AS tx_count
            FROM projects p
            JOIN departments d ON d.id = p.department_id
            JOIN schemes sc ON sc.id = p.scheme_id
            LEFT JOIN (
                SELECT fr.project_id,
                       SUM(COALESCE(fr.sanctioned_paise, 0)) AS sanctioned_p,
                       SUM(COALESCE(fr.released_paise, 0)) AS released_p,
                       SUM(COALESCE(fr.expenditure_paise, 0)) AS rec_exp_p
                FROM financial_records fr
                WHERE {fr_sql}
                GROUP BY fr.project_id
            ) fr_agg ON fr_agg.project_id = p.id
            LEFT JOIN (
                SELECT ft.project_id,
                       SUM(ft.paid_amount_paise) AS tx_exp_p,
                       COUNT(*) AS tx_cnt
                FROM financial_transactions ft
                WHERE {tx_sql}
                GROUP BY ft.project_id
            ) tx_agg ON tx_agg.project_id = p.id
            WHERE 1=1
            {"AND p.department_id = ?" if department_id else ""}
            {"AND p.scheme_id = ?" if scheme_id else ""}
            {"AND p.id = ?" if project_id else ""}
            ORDER BY p.id""",
        fr_params + tx_params
        + ([int(department_id)] if department_id else [])
        + ([int(scheme_id)] if scheme_id else [])
        + ([int(project_id)] if project_id else []),
    ).fetchall()

    total_sanctioned = 0
    total_released = 0
    total_expenditure = 0
    dept_map: dict[str, dict] = {}
    project_rows = []

    for r in proj_budgets:
        sanc = int(r["sanctioned_paise"] or 0)
        rel = int(r["released_paise"] or 0)
        exp = int(r["tx_exp_paise"]) if r["tx_count"] > 0 else int(r["rec_exp_paise"] or 0)
        total_sanctioned += sanc
        total_released += rel
        total_expenditure += exp

        avail = rel - exp
        unreleased = max(0, sanc - rel)
        excess = max(0, exp - rel)
        util_pct = round((exp / sanc) * 100.0, 1) if sanc > 0 else 0.0
        rel_util_pct = round((exp / rel) * 100.0, 1) if rel > 0 else (100.0 if exp > 0 else 0.0)
        prog = float(r["progress_percent"] or 0.0)
        deviation = round(util_pct - prog, 1)

        dname = r["department_name"]
        if dname not in dept_map:
            dept_map[dname] = {"name": dname, "code": r["department_code"], "sanctioned": 0, "released": 0, "expenditure": 0}
        dept_map[dname]["sanctioned"] += sanc
        dept_map[dname]["released"] += rel
        dept_map[dname]["expenditure"] += exp

        project_rows.append({
            **dict(r),
            "expenditure_paise": exp,
            "available_paise": avail,
            "unreleased_paise": unreleased,
            "excess_paise": excess,
            "util_pct": util_pct,
            "rel_util_pct": rel_util_pct,
            "spend_progress_deviation": deviation,
        })

    available_balance = total_released - total_expenditure
    unreleased_sanctioned = max(0, total_sanctioned - total_released)

    # Transaction & alert counts
    tx_total = db.execute("SELECT COUNT(*) FROM financial_transactions").fetchone()[0]
    tx_flagged = db.execute("SELECT COUNT(*) FROM financial_transactions WHERE risk_score >= 30").fetchone()[0]
    alerts_rows = db.execute("SELECT risk_level, status, exposure_paise FROM risk_alerts").fetchall()

    sev_counts = {"Low": 0, "Medium": 0, "High": 0, "Critical": 0}
    inv_counts = {"New": 0, "Assigned": 0, "Under Review": 0, "Resolved": 0, "Dismissed": 0}
    potential_exposure_paise = 0

    for a in alerts_rows:
        lvl = a["risk_level"]
        if lvl in sev_counts:
            sev_counts[lvl] += 1
        st = a["status"]
        if st in inv_counts:
            inv_counts[st] += 1
        if st not in ("Dismissed",) and lvl in ("Medium", "High", "Critical"):
            potential_exposure_paise += int(a["exposure_paise"] or 0)

    high_critical = sev_counts["High"] + sev_counts["Critical"]
    active_investigations = inv_counts["New"] + inv_counts["Assigned"] + inv_counts["Under Review"]
    resolved_investigations = inv_counts["Resolved"] + inv_counts["Dismissed"]

    # Monthly trend from financial_transactions
    monthly_rows = db.execute(
        """SELECT substr(transaction_date, 1, 7) AS ym,
                  SUM(paid_amount_paise) AS paid_p,
                  COUNT(*) AS cnt
           FROM financial_transactions
           GROUP BY substr(transaction_date, 1, 7)
           ORDER BY ym ASC"""
    ).fetchall()
    monthly_trends = [{"month": m["ym"], "paid_paise": int(m["paid_p"] or 0), "count": m["cnt"]} for m in monthly_rows]

    dept_list = []
    for d in dept_map.values():
        d["util_pct"] = round((d["expenditure"] / d["sanctioned"]) * 100.0, 1) if d["sanctioned"] > 0 else 0.0
        dept_list.append(d)
    dept_list.sort(key=lambda x: x["expenditure"], reverse=True)

    return {
        "total_sanctioned_paise": total_sanctioned,
        "total_released_paise": total_released,
        "total_expenditure_paise": total_expenditure,
        "available_balance_paise": available_balance,
        "unreleased_sanctioned_paise": unreleased_sanctioned,
        "total_transactions": tx_total,
        "flagged_transactions": tx_flagged,
        "high_critical_alerts": high_critical,
        "potential_exposure_paise": potential_exposure_paise,
        "active_investigations": active_investigations,
        "resolved_investigations": resolved_investigations,
        "severity_counts": sev_counts,
        "investigation_counts": inv_counts,
        "monthly_trends": monthly_trends,
        "department_summary": dept_list,
        "project_budgets": project_rows,
    }


def get_vendor_intelligence(db: sqlite3.Connection) -> list[dict]:
    """Compute per-vendor payment totals, invoice counts, flagged counts, and concentration."""
    rows = db.execute(
        """SELECT v.id, v.vendor_code, v.name, v.category, v.gstin_or_pan,
                  COUNT(ft.id) AS tx_count,
                  COUNT(DISTINCT ft.normalized_invoice_number) AS invoice_count,
                  COALESCE(SUM(ft.paid_amount_paise), 0) AS total_paid_paise,
                  SUM(CASE WHEN ft.risk_score >= 30 THEN 1 ELSE 0 END) AS flagged_tx_count,
                  MAX(ft.risk_score) AS max_risk_score,
                  COUNT(DISTINCT ft.project_id) AS project_count
           FROM vendors v
           LEFT JOIN financial_transactions ft ON ft.vendor_id = v.id
           GROUP BY v.id
           ORDER BY total_paid_paise DESC"""
    ).fetchall()
    grand_total = sum(int(r["total_paid_paise"] or 0) for r in rows) or 1

    dup_counts = {
        r["vendor_id"]: r["cnt"]
        for r in db.execute(
            "SELECT vendor_id, COUNT(*) AS cnt FROM risk_alerts WHERE duplicate_score > 0 AND vendor_id IS NOT NULL GROUP BY vendor_id"
        ).fetchall()
    }

    result = []
    for r in rows:
        paid = int(r["total_paid_paise"] or 0)
        share_pct = round((paid / grand_total) * 100.0, 2)
        result.append({
            **dict(r),
            "share_pct": share_pct,
            "duplicate_indicators": dup_counts.get(r["id"], 0),
        })
    return result


def export_transactions_csv(db: sqlite3.Connection, risk_level: str = "", department_id: str = "") -> bytes:
    where = ["1=1"]
    params = []
    if risk_level:
        where.append("ft.risk_level = ?")
        params.append(risk_level)
    if department_id:
        where.append("ft.department_id = ?")
        params.append(int(department_id))

    rows = db.execute(
        f"""SELECT ft.transaction_id, ft.payment_reference, ft.invoice_number, ft.transaction_date,
                   ft.financial_year, v.vendor_code, v.name AS vendor_name,
                   d.code AS dept_code, sc.code AS scheme_code, p.project_code,
                   ft.invoice_amount_paise, ft.paid_amount_paise, ft.approval_reference,
                   ft.expenditure_category, ft.risk_score, ft.risk_level, ft.source_origin
            FROM financial_transactions ft
            JOIN vendors v ON v.id = ft.vendor_id
            JOIN departments d ON d.id = ft.department_id
            JOIN schemes sc ON sc.id = ft.scheme_id
            JOIN projects p ON p.id = ft.project_id
            WHERE {' AND '.join(where)}
            ORDER BY ft.risk_score DESC, ft.transaction_date DESC""",
        params,
    ).fetchall()

    buf = io.StringIO()
    w = csv.writer(buf)
    now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    w.writerow(["# FIRST RUPEE Financial Transactions Audit Export"])
    w.writerow([f"# Generated: {now_str}", f"Filters: risk_level={risk_level or 'All'}, department_id={department_id or 'All'}"])
    w.writerow(["# DISCLAIMER: Synthetic/Demo Public Finance Intelligence Data. AI risk indicators require human verification and do not constitute proof of fraud."])
    w.writerow([
        "transaction_id", "payment_reference", "invoice_number", "transaction_date", "financial_year",
        "vendor_code", "vendor_name", "department", "scheme", "project_code",
        "invoice_amount_inr", "paid_amount_inr", "approval_reference", "category",
        "risk_score", "risk_level", "source_origin"
    ])
    for r in rows:
        w.writerow([
            r["transaction_id"], r["payment_reference"], r["invoice_number"], r["transaction_date"], r["financial_year"],
            r["vendor_code"], r["vendor_name"], r["dept_code"], r["scheme_code"], r["project_code"],
            f"{r['invoice_amount_paise']/100:.2f}", f"{r['paid_amount_paise']/100:.2f}", r["approval_reference"],
            r["expenditure_category"], r["risk_score"], r["risk_level"], r["source_origin"],
        ])
    return buf.getvalue().encode("utf-8")


def export_alerts_csv(db: sqlite3.Connection, severity: str = "", status: str = "") -> bytes:
    where = ["1=1"]
    params = []
    if severity:
        where.append("ra.risk_level = ?")
        params.append(severity)
    if status:
        where.append("ra.status = ?")
        params.append(status)

    rows = db.execute(
        f"""SELECT ra.*, d.name AS department_name, p.project_code, v.name AS vendor_name,
                   ft.transaction_id, u.username AS assignee_username
            FROM risk_alerts ra
            LEFT JOIN departments d ON d.id = ra.department_id
            LEFT JOIN projects p ON p.id = ra.project_id
            LEFT JOIN vendors v ON v.id = ra.vendor_id
            LEFT JOIN financial_transactions ft ON ft.id = ra.transaction_pk
            LEFT JOIN users u ON u.id = ra.assigned_to
            WHERE {' AND '.join(where)}
            ORDER BY ra.risk_score DESC, ra.id DESC""",
        params,
    ).fetchall()

    buf = io.StringIO()
    w = csv.writer(buf)
    now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    w.writerow(["# FIRST RUPEE Risk Alerts & Investigations Audit Export"])
    w.writerow([f"# Generated: {now_str}", f"Filters: severity={severity or 'All'}, status={status or 'All'}"])
    w.writerow(["# DISCLAIMER: Prototype synthetic data & indicators require human verification; not proof of corruption."])
    w.writerow([
        "alert_id", "transaction_id", "project_code", "department", "vendor",
        "risk_score", "risk_level", "anomaly_category", "detection_method",
        "estimated_flagged_value_inr", "status", "assigned_to", "is_false_positive",
        "resolution_reason", "detected_at"
    ])
    for r in rows:
        w.writerow([
            r["id"], r["transaction_id"] or r["target_type"], r["project_code"] or "", r["department_name"] or "",
            r["vendor_name"] or "", r["risk_score"], r["risk_level"], r["anomaly_category"], r["detection_method"],
            f"{r['exposure_paise']/100:.2f}", r["status"], r["assignee_username"] or "Unassigned",
            "Yes" if r["is_false_positive"] else "No", r["resolution_reason"] or "", r["detected_at"],
        ])
    return buf.getvalue().encode("utf-8")


def export_investigations_csv(db: sqlite3.Connection) -> bytes:
    rows = db.execute(
        """SELECT ra.id AS alert_id, ra.risk_score, ra.risk_level, ra.anomaly_category, ra.status,
                  ra.is_false_positive, ra.resolution_reason, u.username AS assigned_to,
                  COUNT(n.id) AS notes_count, MAX(n.created_at) AS last_note_at
           FROM risk_alerts ra
           LEFT JOIN users u ON u.id = ra.assigned_to
           LEFT JOIN investigation_notes n ON n.alert_id = ra.id
           GROUP BY ra.id
           ORDER BY ra.updated_at DESC"""
    ).fetchall()
    buf = io.StringIO()
    w = csv.writer(buf)
    now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    w.writerow(["# FIRST RUPEE Investigation Summary Report", f"Generated: {now_str}"])
    w.writerow(["# DISCLAIMER: Prototype synthetic dataset. Risk indicators require human verification."])
    w.writerow(["alert_id", "risk_score", "risk_level", "category", "status", "assigned_to", "false_positive", "notes_count", "last_activity", "resolution_reason"])
    for r in rows:
        w.writerow([
            r["alert_id"], r["risk_score"], r["risk_level"], r["anomaly_category"], r["status"],
            r["assigned_to"] or "Unassigned", "Yes" if r["is_false_positive"] else "No",
            r["notes_count"], r["last_note_at"] or "", r["resolution_reason"] or "",
        ])
    return buf.getvalue().encode("utf-8")


def export_excel_audit_report(db: sqlite3.Connection) -> bytes:
    """Multi-sheet XLSX audit report using OpenPyXL."""
    metrics = get_executive_metrics(db)
    wb = openpyxl.Workbook()

    ws_sum = wb.active
    ws_sum.title = "Executive Summary"
    ws_sum.append(["FIRST RUPEE — Public Financial Intelligence Audit Report"])
    ws_sum.append(["Generated At", datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")])
    ws_sum.append(["Disclaimer", "SYNTHETIC DEMO DATA. AI-generated risk indicators require human verification and do not constitute proof of fraud."])
    ws_sum.append([])
    ws_sum.append(["Metric", "Value"])
    ws_sum.append(["Total Sanctioned Funds", format_paise_inr(metrics["total_sanctioned_paise"])])
    ws_sum.append(["Total Released Funds", format_paise_inr(metrics["total_released_paise"])])
    ws_sum.append(["Total Expenditure", format_paise_inr(metrics["total_expenditure_paise"])])
    ws_sum.append(["Available Balance", format_paise_inr(metrics["available_balance_paise"])])
    ws_sum.append(["Total Transactions", metrics["total_transactions"]])
    ws_sum.append(["Flagged Transactions", metrics["flagged_transactions"]])
    ws_sum.append(["High/Critical Alerts", metrics["high_critical_alerts"]])
    ws_sum.append(["Estimated Flagged Exposure (Not Confirmed Loss)", format_paise_inr(metrics["potential_exposure_paise"])])
    ws_sum.append(["Active Investigations", metrics["active_investigations"]])
    ws_sum.append(["Resolved / Dismissed Investigations", metrics["resolved_investigations"]])

    ws_alerts = wb.create_sheet("Risk Alerts")
    ws_alerts.append(["Alert ID", "TX ID", "Project", "Department", "Vendor", "Score", "Level", "Category", "Status", "Exposure (INR)", "Reason"])
    for r in db.execute(
        """SELECT ra.id, ft.transaction_id, p.project_code, d.name AS dept, v.name AS vendor,
                  ra.risk_score, ra.risk_level, ra.anomaly_category, ra.status, ra.exposure_paise, ra.resolution_reason
           FROM risk_alerts ra
           LEFT JOIN financial_transactions ft ON ft.id = ra.transaction_pk
           LEFT JOIN projects p ON p.id = ra.project_id
           LEFT JOIN departments d ON d.id = ra.department_id
           LEFT JOIN vendors v ON v.id = ra.vendor_id
           ORDER BY ra.risk_score DESC"""
    ).fetchall():
        ws_alerts.append([
            r["id"], r["transaction_id"] or r["id"], r["project_code"] or "", r["dept"] or "",
            r["vendor"] or "", r["risk_score"], r["risk_level"], r["anomaly_category"],
            r["status"], round((r["exposure_paise"] or 0) / 100.0, 2), r["resolution_reason"] or "",
        ])

    ws_bud = wb.create_sheet("Project Budgets")
    ws_bud.append(["Project Code", "Name", "Department", "Sanctioned (INR)", "Released (INR)", "Expenditure (INR)", "Util %", "Progress %", "Deviation %"])
    for pb in metrics["project_budgets"]:
        ws_bud.append([
            pb["project_code"], pb["name"], pb["department_name"],
            round(pb["sanctioned_paise"] / 100.0, 2),
            round(pb["released_paise"] / 100.0, 2),
            round(pb["expenditure_paise"] / 100.0, 2),
            pb["util_pct"], pb["progress_percent"], pb["spend_progress_deviation"],
        ])

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
