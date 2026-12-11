import os
import uuid
from pathlib import Path
from flask import current_app
from werkzeug.utils import secure_filename

from services.auth_service import log_audit
from services.ml_service import analyse_submission_anomalies, save_ml_alerts
from services.validation_service import compute_sha256_bytes, save_validation_results, validate_submission


def allowed_file(filename: str) -> bool:
    if "." not in filename:
        return False
    ext = filename.rsplit(".", 1)[1].lower()
    return ext in current_app.config["ALLOWED_EXTENSIONS"]


def _parse_float(val):
    if val is None or str(val).strip() == "":
        return None
    try:
        return round(float(val), 2)
    except ValueError:
        return None


def save_uploaded_document(db, file_storage, user_id: int, submission_id: int = None, project_id: int = None,
                           document_type: str = "Supporting Evidence", is_public: int = 0):
    """Store an uploaded file in private_uploads with SHA-256 hash and metadata."""
    orig_name = secure_filename(file_storage.filename or "document")
    ext = orig_name.rsplit(".", 1)[1].lower() if "." in orig_name else "bin"
    stored_name = f"{uuid.uuid4().hex}.{ext}"

    upload_dir = Path(current_app.config["PRIVATE_UPLOAD_FOLDER"])
    upload_dir.mkdir(parents=True, exist_ok=True)
    dest_path = upload_dir / stored_name

    raw_bytes = file_storage.read()
    file_hash = compute_sha256_bytes(raw_bytes)
    file_size = len(raw_bytes)

    with open(dest_path, "wb") as f:
        f.write(raw_bytes)

    cur = db.execute(
        """INSERT INTO documents
           (original_filename, stored_filename, file_hash, file_size, mime_type,
            document_type, uploaded_by, submission_id, project_id, is_public)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            file_storage.filename or orig_name,
            stored_name,
            file_hash,
            file_size,
            file_storage.mimetype,
            document_type,
            user_id,
            submission_id,
            project_id,
            is_public,
        ),
    )
    db.commit()
    return cur.lastrowid, file_hash


def create_or_update_submission(db, user_row, form_data, files_list, submission_id: int = None, action: str = "submit"):
    """
    Create a new submission or update an existing Draft / Correction Requested submission.
    action: 'draft' or 'submit'.
    """
    new_status = "Draft" if action == "draft" else "Submitted"

    payload = {
        "project_code": (form_data.get("project_code") or "").strip(),
        "project_name": (form_data.get("project_name") or "").strip(),
        "scheme_id": int(form_data["scheme_id"]) if form_data.get("scheme_id") else None,
        "department_id": int(form_data["department_id"]) if form_data.get("department_id") else None,
        "state_id": int(form_data["state_id"]) if form_data.get("state_id") else None,
        "district_id": int(form_data["district_id"]) if form_data.get("district_id") else None,
        "block_city_id": int(form_data["block_city_id"]) if form_data.get("block_city_id") else None,
        "local_body_id": int(form_data["local_body_id"]) if form_data.get("local_body_id") else None,
        "project_status": form_data.get("project_status") or "In Progress",
        "start_date": (form_data.get("start_date") or "").strip(),
        "expected_completion_date": (form_data.get("expected_completion_date") or "").strip(),
        "actual_completion_date": (form_data.get("actual_completion_date") or "").strip() or None,
        "description": (form_data.get("description") or "").strip(),
        "financial_year": (form_data.get("financial_year") or "").strip(),
        "reporting_period": (form_data.get("reporting_period") or "").strip(),
        "allocated_amount": _parse_float(form_data.get("allocated_amount")),
        "sanctioned_amount": _parse_float(form_data.get("sanctioned_amount")),
        "released_amount": _parse_float(form_data.get("released_amount")),
        "expenditure_amount": _parse_float(form_data.get("expenditure_amount")),
        "unspent_balance": _parse_float(form_data.get("unspent_balance")),
        "source_reference": (form_data.get("source_reference") or "").strip(),
    }

    if submission_id:
        existing = db.execute("SELECT * FROM submissions WHERE id = ?", (submission_id,)).fetchone()
        if not existing or existing["user_id"] != user_row["id"]:
            return None, "Submission not found or access denied."
        if existing["status"] not in ("Draft", "Correction Requested"):
            return None, "Only Draft or Correction Requested submissions can be edited."

        db.execute(
            """UPDATE submissions SET
               project_code = ?, project_name = ?, scheme_id = ?, department_id = ?,
               state_id = ?, district_id = ?, block_city_id = ?, local_body_id = ?,
               project_status = ?, start_date = ?, expected_completion_date = ?,
               actual_completion_date = ?, description = ?, financial_year = ?,
               reporting_period = ?, allocated_amount = ?, sanctioned_amount = ?,
               released_amount = ?, expenditure_amount = ?, unspent_balance = ?,
               source_reference = ?, status = ?, updated_at = datetime('now')
               WHERE id = ?""",
            (
                payload["project_code"], payload["project_name"], payload["scheme_id"], payload["department_id"],
                payload["state_id"], payload["district_id"], payload["block_city_id"], payload["local_body_id"],
                payload["project_status"], payload["start_date"], payload["expected_completion_date"],
                payload["actual_completion_date"], payload["description"], payload["financial_year"],
                payload["reporting_period"], payload["allocated_amount"], payload["sanctioned_amount"],
                payload["released_amount"], payload["expenditure_amount"], payload["unspent_balance"],
                payload["source_reference"], new_status, submission_id,
            ),
        )
        db.commit()
        sub_id = submission_id
    else:
        cur = db.execute(
            """INSERT INTO submissions (
               user_id, project_code, project_name, scheme_id, department_id,
               state_id, district_id, block_city_id, local_body_id,
               project_status, start_date, expected_completion_date, actual_completion_date,
               description, financial_year, reporting_period,
               allocated_amount, sanctioned_amount, released_amount, expenditure_amount, unspent_balance,
               source_reference, status
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                user_row["id"], payload["project_code"], payload["project_name"], payload["scheme_id"],
                payload["department_id"], payload["state_id"], payload["district_id"],
                payload["block_city_id"], payload["local_body_id"], payload["project_status"],
                payload["start_date"], payload["expected_completion_date"], payload["actual_completion_date"],
                payload["description"], payload["financial_year"], payload["reporting_period"],
                payload["allocated_amount"], payload["sanctioned_amount"], payload["released_amount"],
                payload["expenditure_amount"], payload["unspent_balance"],
                payload["source_reference"], new_status,
            ),
        )
        db.commit()
        sub_id = cur.lastrowid

    # Save uploaded files
    for f in files_list:
        if f and f.filename:
            if not allowed_file(f.filename):
                return sub_id, f"Unsupported file format: {f.filename}"
            doc_id, fhash = save_uploaded_document(
                db, f, user_row["id"], submission_id=sub_id, document_type="Submission Evidence", is_public=0
            )
            log_audit(
                db, "DOCUMENT_UPLOADED",
                f"Uploaded '{f.filename}' (SHA-256: {fhash[:16]}...) for Submission #{sub_id}",
                "document", doc_id, user_row,
            )

    sub_row = dict(db.execute("SELECT * FROM submissions WHERE id = ?", (sub_id,)).fetchone())
    docs = [dict(r) for r in db.execute("SELECT * FROM documents WHERE submission_id = ?", (sub_id,)).fetchall()]

    # Run validation layers & custom ML anomaly detection
    val_results = validate_submission(db, sub_row, docs)
    save_validation_results(db, "submission", sub_id, val_results)

    if new_status == "Submitted":
        alerts = analyse_submission_anomalies(db, sub_row)
        save_ml_alerts(db, "submission", sub_id, alerts)
        log_audit(
            db, "SUBMISSION_SUBMITTED",
            f"Submission #{sub_id} ({sub_row['project_code']}) submitted for Admin review.",
            "submission", sub_id, user_row,
        )
    else:
        log_audit(
            db, "SUBMISSION_DRAFT_SAVED",
            f"Submission #{sub_id} ({sub_row['project_code']}) saved as Draft.",
            "submission", sub_id, user_row,
        )

    return sub_id, None


def review_submission(db, admin_user, submission_id: int, decision: str, reason: str = "", internal_notes: str = ""):
    """
    Admin reviews a submission:
    decision in ('Under Review', 'Approved', 'Rejected', 'Correction Requested')
    """
    sub = db.execute("SELECT * FROM submissions WHERE id = ?", (submission_id,)).fetchone()
    if not sub:
        return False, "Submission not found."

    if decision in ("Rejected", "Correction Requested") and not (reason or "").strip():
        return False, "A clear reason is required when rejecting a submission or requesting corrections."

    prev_status = sub["status"]
    db.execute(
        "UPDATE submissions SET status = ?, admin_notes = ?, updated_at = datetime('now') WHERE id = ?",
        (decision, internal_notes.strip(), submission_id),
    )

    db.execute(
        """INSERT INTO submission_reviews
           (submission_id, admin_id, previous_status, new_status, action, reason, internal_notes)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (submission_id, admin_user["id"], prev_status, decision, f"Status changed to {decision}", reason.strip(), internal_notes.strip()),
    )

    if decision == "Approved":
        _publish_approved_submission(db, sub, admin_user)

    db.commit()
    log_audit(
        db,
        f"SUBMISSION_{decision.upper().replace(' ', '_')}",
        f"Admin {admin_user['username']} changed Submission #{submission_id} from '{prev_status}' to '{decision}'. Reason: {reason or 'N/A'}",
        "submission",
        submission_id,
        admin_user,
    )
    return True, None


def _publish_approved_submission(db, sub, admin_user):
    """
    Convert an approved submission into a published project & financial record,
    clearly labeled as 'User-Submitted (Approved)'.
    """
    ds = db.execute(
        "SELECT id FROM data_sources WHERE source_type = 'User-Submitted Document' LIMIT 1"
    ).fetchone()
    ds_id = ds["id"] if ds else None

    existing_proj = db.execute("SELECT id FROM projects WHERE project_code = ?", (sub["project_code"],)).fetchone()
    if existing_proj:
        project_id = existing_proj["id"]
        db.execute(
            """UPDATE projects SET status = ?, actual_completion_date = COALESCE(?, actual_completion_date),
               updated_at = datetime('now') WHERE id = ?""",
            (sub["project_status"], sub["actual_completion_date"], project_id),
        )
    else:
        cur = db.execute(
            """INSERT INTO projects (
               project_code, name, scheme_id, department_id, state_id, district_id,
               block_city_id, local_body_id, description, status, start_date,
               expected_completion_date, actual_completion_date, progress_percent,
               data_source_id, record_origin, verification_status, is_published, created_by
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'User-Submitted (Approved)', 'Partially Verified', 1, ?)""",
            (
                sub["project_code"], sub["project_name"], sub["scheme_id"], sub["department_id"],
                sub["state_id"], sub["district_id"], sub["block_city_id"], sub["local_body_id"],
                sub["description"], sub["project_status"], sub["start_date"],
                sub["expected_completion_date"], sub["actual_completion_date"],
                100.0 if sub["project_status"] == "Completed" else 50.0,
                ds_id, sub["user_id"],
            ),
        )
        project_id = cur.lastrowid

    db.execute("UPDATE submissions SET project_id = ? WHERE id = ?", (project_id, sub["id"]))

    rel = sub["released_amount"]
    exp = sub["expenditure_amount"]
    unspent_calc = 1 if (rel is not None and exp is not None) else 0
    unspent_val = sub["unspent_balance"] if sub["unspent_balance"] is not None else (round(rel - exp, 2) if unspent_calc else None)

    db.execute(
        """INSERT INTO financial_records (
           project_id, scheme_id, department_id, state_id, financial_year, reporting_period,
           allocated_amount, sanctioned_amount, released_amount, expenditure_amount,
           unspent_balance, unspent_calculable, data_source_id, source_reference,
           record_origin, verification_status, is_published
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'User-Submitted (Approved)', 'Verified', 1)""",
        (
            project_id, sub["scheme_id"], sub["department_id"], sub["state_id"],
            sub["financial_year"], sub["reporting_period"],
            sub["allocated_amount"], sub["sanctioned_amount"], rel, exp,
            unspent_val, unspent_calc, ds_id, sub["source_reference"],
        ),
    )

    # Link submission documents to the published project and mark them public
    db.execute(
        "UPDATE documents SET project_id = ?, is_public = 1 WHERE submission_id = ?",
        (project_id, sub["id"]),
    )
