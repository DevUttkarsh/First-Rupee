import hashlib
import re
from datetime import datetime


def compute_sha256_bytes(data: bytes) -> str:
    """Calculate SHA-256 hex digest for a byte buffer."""
    return hashlib.sha256(data).hexdigest()


def compute_sha256_file(file_path: str) -> str:
    """Calculate SHA-256 hex digest for a file on disk."""
    h = hashlib.sha256()
    with open(file_path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def verify_file_integrity(file_path: str, expected_hash: str) -> dict:
    """Verify whether a stored file still matches its recorded SHA-256 hash."""
    try:
        actual_hash = compute_sha256_file(file_path)
        matches = actual_hash == expected_hash
        return {
            "matches": matches,
            "actual_hash": actual_hash,
            "expected_hash": expected_hash,
            "note": (
                "File integrity verified against recorded SHA-256 hash. "
                "Note: A matching hash proves the file has not changed since upload; "
                "it does not by itself prove source authenticity or factual accuracy."
                if matches
                else "Hash mismatch detected: file may have been altered or corrupted."
            ),
        }
    except OSError as exc:
        return {
            "matches": False,
            "actual_hash": None,
            "expected_hash": expected_hash,
            "note": f"Could not read file for integrity check: {exc}",
        }


def _parse_date(date_str: str):
    if not date_str:
        return None
    try:
        return datetime.strptime(date_str.strip(), "%Y-%m-%d").date()
    except ValueError:
        return None


def validate_submission(db, submission: dict, documents: list) -> list:
    """
    Run Layers 1 through 5 validation checks on a submission and return
    a list of structured validation result dicts.
    """
    results = []

    # Layer 1: Source Verification
    src_ref = (submission.get("source_reference") or "").strip()
    if src_ref:
        results.append({
            "layer": "Layer 1: Source Verification",
            "check_name": "Source Reference Provided",
            "status": "Pass",
            "details": f"User-submitted record with stated source reference: '{src_ref}'. Requires Admin verification before being treated as an official record.",
        })
    else:
        results.append({
            "layer": "Layer 1: Source Verification",
            "check_name": "Source Reference Provided",
            "status": "Fail",
            "details": "Missing source reference for submitted project data.",
        })

    # Layer 2: File Integrity
    if documents:
        for doc in documents:
            dup_hash = db.execute(
                "SELECT id, submission_id FROM documents WHERE file_hash = ? AND submission_id != ?",
                (doc["file_hash"], submission["id"]),
            ).fetchone()
            if dup_hash:
                results.append({
                    "layer": "Layer 2: File Integrity",
                    "check_name": f"Document Hash Uniqueness ({doc['original_filename']})",
                    "status": "Warning",
                    "details": f"SHA-256 hash ({doc['file_hash'][:16]}...) matches another uploaded document (Submission #{dup_hash['submission_id']}).",
                })
            else:
                results.append({
                    "layer": "Layer 2: File Integrity",
                    "check_name": f"SHA-256 Integrity Recorded ({doc['original_filename']})",
                    "status": "Pass",
                    "details": f"SHA-256 recorded: {doc['file_hash'][:20]}... ({doc['file_size']} bytes). Proves upload integrity, not factual authenticity.",
                })
    else:
        results.append({
            "layer": "Layer 2: File Integrity",
            "check_name": "Supporting Document Attached",
            "status": "Fail",
            "details": "No supporting document attached to this submission.",
        })

    # Layer 3: Structural Validation
    required_fields = [
        ("project_code", "Project ID / Code"),
        ("project_name", "Project Name"),
        ("scheme_id", "Scheme"),
        ("department_id", "Department"),
        ("state_id", "State / UT"),
        ("project_status", "Project Status"),
        ("start_date", "Start Date"),
        ("expected_completion_date", "Expected Completion Date"),
        ("description", "Project Description"),
        ("financial_year", "Financial Year"),
        ("reporting_period", "Reporting Period"),
    ]
    missing = [label for key, label in required_fields if not submission.get(key)]
    if missing:
        results.append({
            "layer": "Layer 3: Structural Validation",
            "check_name": "Required Fields Completeness",
            "status": "Fail",
            "details": f"Missing required fields: {', '.join(missing)}.",
        })
    else:
        results.append({
            "layer": "Layer 3: Structural Validation",
            "check_name": "Required Fields Completeness",
            "status": "Pass",
            "details": "All mandatory project, location, and reporting metadata fields are present.",
        })

    start_dt = _parse_date(submission.get("start_date"))
    exp_dt = _parse_date(submission.get("expected_completion_date"))
    act_dt = _parse_date(submission.get("actual_completion_date"))
    if not start_dt or not exp_dt:
        results.append({
            "layer": "Layer 3: Structural Validation",
            "check_name": "Date Format & Timeline",
            "status": "Fail",
            "details": "Start date and expected completion date must be valid YYYY-MM-DD dates.",
        })
    elif exp_dt < start_dt:
        results.append({
            "layer": "Layer 3: Structural Validation",
            "check_name": "Date Format & Timeline",
            "status": "Fail",
            "details": "Expected completion date cannot be earlier than start date.",
        })
    elif act_dt and act_dt < start_dt:
        results.append({
            "layer": "Layer 3: Structural Validation",
            "check_name": "Date Format & Timeline",
            "status": "Fail",
            "details": "Actual completion date cannot be earlier than start date.",
        })
    else:
        results.append({
            "layer": "Layer 3: Structural Validation",
            "check_name": "Date Format & Timeline",
            "status": "Pass",
            "details": "Project timeline dates are structurally valid.",
        })

    fy = (submission.get("financial_year") or "").strip()
    if not re.match(r"^\d{4}-\d{2}$", fy):
        results.append({
            "layer": "Layer 3: Structural Validation",
            "check_name": "Financial Year Format",
            "status": "Warning",
            "details": f"Financial year '{fy}' does not match standard YYYY-YY format (e.g., 2025-26).",
        })
    else:
        results.append({
            "layer": "Layer 3: Structural Validation",
            "check_name": "Financial Year Format",
            "status": "Pass",
            "details": f"Financial year '{fy}' matches standard format.",
        })

    # Layer 4: Financial Rule Validation
    alloc = submission.get("allocated_amount")
    sanc = submission.get("sanctioned_amount")
    rel = submission.get("released_amount")
    exp = submission.get("expenditure_amount")
    unspent = submission.get("unspent_balance")

    fin_values = [("Allocated", alloc), ("Sanctioned", sanc), ("Released", rel), ("Expenditure", exp), ("Unspent Balance", unspent)]
    negatives = [name for name, val in fin_values if val is not None and val < 0]
    if negatives:
        results.append({
            "layer": "Layer 4: Financial Rule Validation",
            "check_name": "Non-Negative Financial Values",
            "status": "Fail",
            "details": f"Negative financial values detected in: {', '.join(negatives)}.",
        })
    else:
        results.append({
            "layer": "Layer 4: Financial Rule Validation",
            "check_name": "Non-Negative Financial Values",
            "status": "Pass",
            "details": "All provided financial figures are non-negative.",
        })

    if rel is not None and exp is not None:
        if exp > rel:
            results.append({
                "layer": "Layer 4: Financial Rule Validation",
                "check_name": "Expenditure vs Released Funds",
                "status": "Warning",
                "details": f"Reported expenditure (₹{exp:,.2f}) exceeds released funds (₹{rel:,.2f}) for the same reporting period.",
            })
        else:
            results.append({
                "layer": "Layer 4: Financial Rule Validation",
                "check_name": "Expenditure vs Released Funds",
                "status": "Pass",
                "details": f"Expenditure (₹{exp:,.2f}) is within released funds (₹{rel:,.2f}).",
            })

        if unspent is not None:
            expected_unspent = round(rel - exp, 2)
            if abs(unspent - expected_unspent) > 1.0:
                results.append({
                    "layer": "Layer 4: Financial Rule Validation",
                    "check_name": "Unspent Balance Consistency",
                    "status": "Warning",
                    "details": f"Reported unspent balance (₹{unspent:,.2f}) differs from Released − Expenditure (₹{expected_unspent:,.2f}).",
                })
            else:
                results.append({
                    "layer": "Layer 4: Financial Rule Validation",
                    "check_name": "Unspent Balance Consistency",
                    "status": "Pass",
                    "details": "Reported unspent balance aligns with Released − Expenditure for this period.",
                })
    else:
        results.append({
            "layer": "Layer 4: Financial Rule Validation",
            "check_name": "Expenditure vs Released Funds",
            "status": "Not Applicable",
            "details": "Skipped because both Released and Expenditure values are required within the same reporting period.",
        })

    if alloc is not None and sanc is not None and sanc > alloc:
        results.append({
            "layer": "Layer 4: Financial Rule Validation",
            "check_name": "Sanctioned vs Allocated Funds",
            "status": "Warning",
            "details": f"Sanctioned amount (₹{sanc:,.2f}) exceeds Allocated amount (₹{alloc:,.2f}). Requires explanation or verification.",
        })

    if sanc is not None and rel is not None and rel > sanc:
        results.append({
            "layer": "Layer 4: Financial Rule Validation",
            "check_name": "Released vs Sanctioned Funds",
            "status": "Warning",
            "details": f"Released amount (₹{rel:,.2f}) exceeds Sanctioned amount (₹{sanc:,.2f}).",
        })

    # Layer 5: Cross-Source Verification
    existing_proj = db.execute(
        "SELECT * FROM projects WHERE project_code = ? AND is_published = 1",
        (submission.get("project_code"),),
    ).fetchone()
    if existing_proj:
        mismatches = []
        if existing_proj["department_id"] != submission.get("department_id"):
            mismatches.append("Department ID differs from published project record")
        if existing_proj["state_id"] != submission.get("state_id"):
            mismatches.append("State/UT differs from published project record")
        if existing_proj["scheme_id"] != submission.get("scheme_id"):
            mismatches.append("Scheme differs from published project record")

        existing_fin = db.execute(
            """SELECT * FROM financial_records
               WHERE project_id = ? AND financial_year = ? AND reporting_period = ? AND is_published = 1""",
            (existing_proj["id"], fy, submission.get("reporting_period")),
        ).fetchone()
        if existing_fin and exp is not None and existing_fin["expenditure_amount"] is not None:
            if abs(exp - existing_fin["expenditure_amount"]) > 1.0:
                mismatches.append(
                    f"Expenditure differs from published record (Submitted: ₹{exp:,.2f} vs Published: ₹{existing_fin['expenditure_amount']:,.2f})"
                )

        if mismatches:
            results.append({
                "layer": "Layer 5: Cross-Source Verification",
                "check_name": "Cross-Reference Against Published Records",
                "status": "Warning",
                "details": "Discrepancies found against existing published record: " + "; ".join(mismatches) + ".",
            })
        else:
            results.append({
                "layer": "Layer 5: Cross-Source Verification",
                "check_name": "Cross-Reference Against Published Records",
                "status": "Pass",
                "details": f"Matches existing published project '{existing_proj['project_code']}' on department, location, scheme, and compatible financial period.",
            })
    else:
        results.append({
            "layer": "Layer 5: Cross-Source Verification",
            "check_name": "Cross-Reference Against Published Records",
            "status": "Not Applicable",
            "details": "No existing published official record with this Project ID was found for cross-source comparison.",
        })

    return results


def save_validation_results(db, target_type: str, target_id: int, results: list):
    """Persist validation results, replacing prior results for the same target."""
    db.execute(
        "DELETE FROM validation_results WHERE target_type = ? AND target_id = ?",
        (target_type, target_id),
    )
    for item in results:
        db.execute(
            """INSERT INTO validation_results (target_type, target_id, layer, check_name, status, details)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (target_type, target_id, item["layer"], item["check_name"], item["status"], item["details"]),
        )
    db.commit()
