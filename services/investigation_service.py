"""
Investigation Lifecycle, Evidence Explorer, and Local Deterministic Audit Assistant for FIRST RUPEE.
Lifecycle: New -> Assigned -> Under Review -> Resolved / Dismissed
All state transitions require valid authorization, mandatory reason on Resolved/Dismissed,
persist history in investigation_notes, and record tamper-evident audit logs.
"""

import json
import sqlite3
from datetime import datetime, timezone
from services.auth_service import log_audit
from services.security_service import format_paise_inr


VALID_STATUSES = ("New", "Assigned", "Under Review", "Resolved", "Dismissed")


def assign_investigator(
    db: sqlite3.Connection,
    alert_id: int,
    assignee_id: int,
    actor_user,
    note: str = "",
    ip_address: str | None = None,
) -> tuple[bool, str | None]:
    alert = db.execute("SELECT * FROM risk_alerts WHERE id = ?", (alert_id,)).fetchone()
    if not alert:
        return False, "Risk alert not found."

    assignee = db.execute("SELECT id, username, full_name, role, is_active FROM users WHERE id = ?", (assignee_id,)).fetchone()
    if not assignee or not assignee["is_active"]:
        return False, "Selected investigator account is invalid or inactive."

    prev_status = alert["status"]
    new_status = "Assigned" if prev_status == "New" else prev_status
    now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")

    db.execute(
        "UPDATE risk_alerts SET assigned_to = ?, status = ?, updated_at = ? WHERE id = ?",
        (assignee_id, new_status, now_str, alert_id),
    )
    msg = note.strip() or f"Assigned case to {assignee['full_name']} (@{assignee['username']})."
    db.execute(
        """INSERT INTO investigation_notes (alert_id, author_id, author_username, action_type, previous_status, new_status, note, created_at)
           VALUES (?, ?, ?, 'ASSIGNED', ?, ?, ?, ?)""",
        (alert_id, actor_user["id"], actor_user["username"], prev_status, new_status, msg, now_str),
    )
    db.commit()
    log_audit(
        db, "INVESTIGATION_ASSIGNED",
        f"Alert #{alert_id} assigned to {assignee['username']} (status {prev_status} -> {new_status}).",
        "risk_alert", alert_id, actor_user, ip_address,
    )
    return True, None


def add_investigation_note(
    db: sqlite3.Connection,
    alert_id: int,
    actor_user,
    note: str,
    ip_address: str | None = None,
) -> tuple[bool, str | None]:
    alert = db.execute("SELECT * FROM risk_alerts WHERE id = ?", (alert_id,)).fetchone()
    if not alert:
        return False, "Risk alert not found."
    if not note or not note.strip():
        return False, "Investigation note cannot be empty."

    prev_status = alert["status"]
    new_status = "Under Review" if prev_status in ("New", "Assigned") else prev_status
    now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")

    if new_status != prev_status:
        db.execute("UPDATE risk_alerts SET status = ?, updated_at = ? WHERE id = ?", (new_status, now_str, alert_id))
    else:
        db.execute("UPDATE risk_alerts SET updated_at = ? WHERE id = ?", (now_str, alert_id))

    db.execute(
        """INSERT INTO investigation_notes (alert_id, author_id, author_username, action_type, previous_status, new_status, note, created_at)
           VALUES (?, ?, ?, 'NOTE_ADDED', ?, ?, ?, ?)""",
        (alert_id, actor_user["id"], actor_user["username"], prev_status, new_status, note.strip(), now_str),
    )
    db.commit()
    log_audit(
        db, "INVESTIGATION_NOTE_ADDED",
        f"Note added to Alert #{alert_id} (status {prev_status} -> {new_status}).",
        "risk_alert", alert_id, actor_user, ip_address,
    )
    return True, None


def update_investigation_status(
    db: sqlite3.Connection,
    alert_id: int,
    actor_user,
    new_status: str,
    reason: str = "",
    is_false_positive: bool = False,
    ip_address: str | None = None,
) -> tuple[bool, str | None]:
    if new_status not in VALID_STATUSES:
        return False, f"Invalid status '{new_status}'."

    alert = db.execute("SELECT * FROM risk_alerts WHERE id = ?", (alert_id,)).fetchone()
    if not alert:
        return False, "Risk alert not found."

    if new_status in ("Resolved", "Dismissed") and len(reason.strip()) < 5:
        return False, "A mandatory explanation (at least 5 characters) is required when resolving or dismissing a case."

    prev_status = alert["status"]
    now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    fp_flag = 1 if (is_false_positive or new_status == "Dismissed") else 0

    db.execute(
        """UPDATE risk_alerts
           SET status = ?, resolution_reason = COALESCE(NULLIF(?, ''), resolution_reason),
               is_false_positive = ?, updated_at = ?
           WHERE id = ?""",
        (new_status, reason.strip(), fp_flag, now_str, alert_id),
    )
    note_text = reason.strip() or f"Status transitioned from {prev_status} to {new_status}."
    if fp_flag:
        note_text = f"[Marked False Positive / Cleared] {note_text}"

    db.execute(
        """INSERT INTO investigation_notes (alert_id, author_id, author_username, action_type, previous_status, new_status, note, created_at)
           VALUES (?, ?, ?, 'STATUS_CHANGED', ?, ?, ?, ?)""",
        (alert_id, actor_user["id"], actor_user["username"], prev_status, new_status, note_text, now_str),
    )
    db.commit()
    log_audit(
        db, "INVESTIGATION_STATUS_CHANGED",
        f"Alert #{alert_id} status changed {prev_status} -> {new_status}. FalsePositive={bool(fp_flag)}. Reason: {note_text[:180]}",
        "risk_alert", alert_id, actor_user, ip_address,
    )
    return True, None


def get_alert_detail_context(db: sqlite3.Connection, alert_id: int) -> dict | None:
    """Return full alert, risk breakdown, evidence chain (Dept->Scheme->Project->Vendor->Invoice->Payment->Alert), and notes."""
    alert = db.execute(
        """SELECT ra.*,
                  d.name AS department_name, d.code AS department_code,
                  p.project_code, p.name AS project_name, p.progress_percent, p.status AS project_status,
                  sc.name AS scheme_name, sc.code AS scheme_code,
                  v.vendor_code, v.name AS vendor_name, v.category AS vendor_category,
                  ft.transaction_id, ft.payment_reference, ft.invoice_number, ft.transaction_date,
                  ft.invoice_amount_paise, ft.paid_amount_paise, ft.approval_reference, ft.expenditure_category,
                  u.username AS assignee_username, u.full_name AS assignee_name
           FROM risk_alerts ra
           LEFT JOIN departments d ON d.id = ra.department_id
           LEFT JOIN projects p ON p.id = ra.project_id
           LEFT JOIN schemes sc ON sc.id = p.scheme_id
           LEFT JOIN vendors v ON v.id = ra.vendor_id
           LEFT JOIN financial_transactions ft ON ft.id = ra.transaction_pk
           LEFT JOIN users u ON u.id = ra.assigned_to
           WHERE ra.id = ?""",
        (alert_id,),
    ).fetchone()
    if not alert:
        return None

    notes = db.execute(
        "SELECT * FROM investigation_notes WHERE alert_id = ? ORDER BY created_at DESC, id DESC",
        (alert_id,),
    ).fetchall()

    try:
        reasons = json.loads(alert["reasons_json"] or "[]")
    except ValueError:
        reasons = [alert["reasons_json"]]
    try:
        evidence = json.loads(alert["supporting_evidence_json"] or "{}")
    except ValueError:
        evidence = {}
    try:
        matched_refs = json.loads(alert["matched_refs_json"] or "[]")
    except ValueError:
        matched_refs = []

    assistant_brief = generate_deterministic_audit_summary(dict(alert), reasons, matched_refs)

    return {
        "alert": dict(alert),
        "reasons": reasons,
        "evidence": evidence,
        "matched_refs": matched_refs,
        "notes": [dict(n) for n in notes],
        "assistant_brief": assistant_brief,
    }


def generate_deterministic_audit_summary(alert: dict, reasons: list[str], matched_refs: list[str]) -> dict:
    """
    Local Evidence-Based Audit Assistant (Deterministic Rule & DB Synthesis).
    Explicitly labeled as deterministic database synthesis — NOT a generative LLM claim.
    """
    score = alert.get("risk_score", 0)
    level = alert.get("risk_level", "Low")
    tx_ref = alert.get("transaction_id") or f"Alert #{alert.get('id')}"
    dept = alert.get("department_name") or "Unassigned Department"
    proj = alert.get("project_code") or "N/A"
    vendor = alert.get("vendor_name") or "Unknown Vendor"
    exp_str = format_paise_inr(alert.get("exposure_paise", 0))

    summary_lines = [
        f"Deterministic Evidence Summary for {tx_ref} ({level} Risk, Score {score}/100):",
        f"• Chain: {dept} -> {alert.get('scheme_code') or 'Scheme'} -> Project {proj} ({alert.get('progress_percent') or 0:.0f}% progress) -> Vendor '{vendor}'.",
        f"• Primary Signal: {alert.get('anomaly_category')} detected via {alert.get('detection_method')}.",
        f"• Estimated Flagged Value (not confirmed loss): {exp_str}. Actual: {alert.get('actual_value') or 'N/A'} | Benchmark: {alert.get('benchmark_value') or 'N/A'}.",
    ]
    if matched_refs:
        summary_lines.append(f"• Cross-Referenced Records: {', '.join(matched_refs[:6])}.")
    if reasons:
        summary_lines.append(f"• Key Triggering Findings ({len(reasons)}): " + " | ".join(reasons[:3]))
    summary_lines.append(f"• Recommended Next Step: {alert.get('recommended_action')}")

    return {
        "engine_label": "Deterministic Local Evidence Synthesizer (Database-Grounded — Not an External LLM)",
        "text": "\n".join(summary_lines),
        "disclaimer": "AI-generated risk indicators require human verification and do not constitute proof of fraud or corruption.",
    }
