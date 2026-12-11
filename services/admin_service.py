import csv
import io
from services.auth_service import log_audit
from services.submission_service import save_uploaded_document


def get_admin_dashboard_stats(db) -> dict:
    """Gather comprehensive metrics for the Admin Dashboard."""
    total_users = db.execute("SELECT COUNT(*) FROM users WHERE role = 'User'").fetchone()[0]
    total_subs = db.execute("SELECT COUNT(*) FROM submissions").fetchone()[0]
    pending_subs = db.execute("SELECT COUNT(*) FROM submissions WHERE status IN ('Submitted', 'Under Review')").fetchone()[0]
    approved_subs = db.execute("SELECT COUNT(*) FROM submissions WHERE status = 'Approved'").fetchone()[0]
    rejected_subs = db.execute("SELECT COUNT(*) FROM submissions WHERE status = 'Rejected'").fetchone()[0]
    correction_subs = db.execute("SELECT COUNT(*) FROM submissions WHERE status = 'Correction Requested'").fetchone()[0]
    published_projects = db.execute("SELECT COUNT(*) FROM projects WHERE is_published = 1").fetchone()[0]
    total_schemes = db.execute("SELECT COUNT(*) FROM schemes").fetchone()[0]
    pending_ml = db.execute("SELECT COUNT(*) FROM ml_alerts WHERE review_status = 'Pending Review'").fetchone()[0]
    total_ml = db.execute("SELECT COUNT(*) FROM ml_alerts").fetchone()[0]
    open_feedback = db.execute("SELECT COUNT(*) FROM feedback WHERE status IN ('Open', 'Under Review')").fetchone()[0]

    val_stats = db.execute(
        "SELECT status, COUNT(*) AS cnt FROM validation_results GROUP BY status"
    ).fetchall()

    recent_audit = db.execute(
        "SELECT * FROM audit_logs ORDER BY created_at DESC, id DESC LIMIT 10"
    ).fetchall()

    return {
        "total_users": total_users,
        "total_submissions": total_subs,
        "pending_submissions": pending_subs,
        "approved_submissions": approved_subs,
        "rejected_submissions": rejected_subs,
        "correction_submissions": correction_subs,
        "published_projects": published_projects,
        "total_schemes": total_schemes,
        "pending_ml_alerts": pending_ml,
        "total_ml_alerts": total_ml,
        "open_feedback": open_feedback,
        "validation_stats": {r["status"]: r["cnt"] for r in val_stats},
        "recent_audit": recent_audit,
    }


def import_csv_dataset(db, file_storage, admin_user, dataset_name: str, description: str):
    """
    Parse an uploaded CSV dataset, store it as a Dataset + Document record,
    compute completeness score, and log the import.
    """
    raw_bytes = file_storage.read()
    file_storage.seek(0)
    doc_id, file_hash = save_uploaded_document(
        db, file_storage, admin_user["id"], document_type="Imported Dataset", is_public=0
    )

    text = raw_bytes.decode("utf-8-sig", errors="replace")
    reader = csv.DictReader(io.StringIO(text))
    rows = list(reader)
    row_count = len(rows)

    if row_count > 0 and reader.fieldnames:
        total_cells = row_count * len(reader.fieldnames)
        non_empty = sum(1 for r in rows for k in reader.fieldnames if (r.get(k) or "").strip() != "")
        completeness = round((non_empty / total_cells) * 100.0, 2) if total_cells else 0.0
    else:
        completeness = 0.0

    ds_row = db.execute(
        "SELECT id FROM data_sources WHERE source_type = 'Manually Imported Dataset' LIMIT 1"
    ).fetchone()
    ds_id = ds_row["id"] if ds_row else None

    status = "Validated" if completeness >= 85.0 and row_count > 0 else "Flagged"
    cur = db.execute(
        """INSERT INTO datasets (name, description, data_source_id, document_id, row_count, completeness_score, status, imported_by)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (dataset_name.strip(), description.strip(), ds_id, doc_id, row_count, completeness, status, admin_user["id"]),
    )
    db.commit()
    log_audit(
        db, "DATASET_IMPORTED",
        f"Imported CSV dataset '{dataset_name}' ({row_count} rows, {completeness}% complete, SHA-256: {file_hash[:16]}...).",
        "dataset", cur.lastrowid, admin_user,
    )
    return cur.lastrowid, row_count, completeness
