import io
from flask import Blueprint, abort, flash, g, redirect, render_template, request, send_file, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from database.db import get_db
from services.auth_service import log_audit, role_required
from services.file_check_service import build_sample_csv_bytes, build_sample_pdf_bytes, process_uploaded_check_file
from services.project_service import get_public_summary_stats
from services.submission_service import create_or_update_submission

user_bp = Blueprint("user", __name__, url_prefix="/user")


@user_bp.route("/dashboard")
@role_required("User")
def dashboard():
    db = get_db()
    uid = g.current_user["id"]
    public_stats = get_public_summary_stats(db)

    sub_counts = db.execute(
        """SELECT
             COUNT(*) AS total,
             SUM(CASE WHEN status IN ('Submitted', 'Under Review') THEN 1 ELSE 0 END) AS pending,
             SUM(CASE WHEN status = 'Approved' THEN 1 ELSE 0 END) AS approved,
             SUM(CASE WHEN status IN ('Rejected', 'Correction Requested') THEN 1 ELSE 0 END) AS action_needed
           FROM submissions WHERE user_id = ?""",
        (uid,),
    ).fetchone()

    recent_updates = db.execute(
        """SELECT p.id, p.project_code, p.name, p.status, p.progress_percent, p.updated_at,
                  s.name AS scheme_name, st.name AS state_name
           FROM projects p
           JOIN schemes s ON s.id = p.scheme_id
           JOIN locations st ON st.id = p.state_id
           WHERE p.is_published = 1
           ORDER BY p.updated_at DESC LIMIT 5"""
    ).fetchall()

    announcements = db.execute(
        "SELECT * FROM announcements WHERE is_active = 1 ORDER BY created_at DESC LIMIT 5"
    ).fetchall()

    my_recent_subs = db.execute(
        """SELECT s.*, sc.name AS scheme_name
           FROM submissions s
           JOIN schemes sc ON sc.id = s.scheme_id
           WHERE s.user_id = ?
           ORDER BY s.updated_at DESC LIMIT 5""",
        (uid,),
    ).fetchall()

    return render_template(
        "user/dashboard.html",
        public_stats=public_stats,
        sub_counts=sub_counts,
        recent_updates=recent_updates,
        announcements=announcements,
        my_recent_subs=my_recent_subs,
    )


def _get_form_lookups(db):
    return {
        "departments": db.execute("SELECT id, name FROM departments ORDER BY name").fetchall(),
        "schemes": db.execute("SELECT id, name, department_id FROM schemes WHERE is_published = 1 ORDER BY name").fetchall(),
        "states": db.execute("SELECT id, name FROM locations WHERE level = 'State/UT' ORDER BY name").fetchall(),
    }


@user_bp.route("/submit", methods=["GET", "POST"])
@role_required("User")
def submit():
    db = get_db()

    if request.method == "POST":
        file_obj = request.files.get("check_file")
        note = request.form.get("user_note", "")
        sub_id, sample_id, err = process_uploaded_check_file(db, g.current_user, file_obj, note)
        if err:
            flash(err, "danger")
            return render_template("user/submit.html")

        flash(f"File verified! Assigned Sample ID: {sample_id}. SHA-256 hash, validation, and ML checks completed.", "success")
        return redirect(url_for("user.submission_detail", submission_id=sub_id))

    return render_template("user/submit.html")


@user_bp.route("/sample-file/<fmt>")
@role_required("User")
def download_sample_file(fmt):
    """Download a sample CSV or PDF file with a sample ID for testing."""
    if fmt == "csv":
        data = build_sample_csv_bytes()
        return send_file(
            io.BytesIO(data),
            mimetype="text/csv",
            as_attachment=True,
            download_name="first_rupee_sample.csv",
        )
    if fmt == "pdf":
        data = build_sample_pdf_bytes()
        return send_file(
            io.BytesIO(data),
            mimetype="application/pdf",
            as_attachment=True,
            download_name="first_rupee_sample.pdf",
        )
    abort(404)


@user_bp.route("/submissions")
@role_required("User")
def submissions():
    db = get_db()
    status_filter = request.args.get("status", "")
    where = ["s.user_id = ?"]
    params = [g.current_user["id"]]
    if status_filter:
        where.append("s.status = ?")
        params.append(status_filter)

    rows = db.execute(
        f"""SELECT s.*, sc.name AS scheme_name, d.name AS department_name, st.name AS state_name
            FROM submissions s
            JOIN schemes sc ON sc.id = s.scheme_id
            JOIN departments d ON d.id = s.department_id
            JOIN locations st ON st.id = s.state_id
            WHERE {' AND '.join(where)}
            ORDER BY s.updated_at DESC""",
        params,
    ).fetchall()
    return render_template("user/submissions.html", submissions=rows, status_filter=status_filter)


@user_bp.route("/submissions/<int:submission_id>", methods=["GET", "POST"])
@role_required("User")
def submission_detail(submission_id):
    db = get_db()
    sub = db.execute(
        """SELECT s.*, sc.name AS scheme_name, d.name AS department_name,
                  st.name AS state_name, dt.name AS district_name,
                  bc.name AS block_city_name, lb.name AS local_body_name
           FROM submissions s
           JOIN schemes sc ON sc.id = s.scheme_id
           JOIN departments d ON d.id = s.department_id
           JOIN locations st ON st.id = s.state_id
           LEFT JOIN locations dt ON dt.id = s.district_id
           LEFT JOIN locations bc ON bc.id = s.block_city_id
           LEFT JOIN locations lb ON lb.id = s.local_body_id
           WHERE s.id = ?""",
        (submission_id,),
    ).fetchone()

    if not sub or sub["user_id"] != g.current_user["id"]:
        abort(403)

    docs = db.execute("SELECT * FROM documents WHERE submission_id = ? ORDER BY uploaded_at DESC", (submission_id,)).fetchall()
    validations = db.execute(
        "SELECT * FROM validation_results WHERE target_type = 'submission' AND target_id = ? ORDER BY id",
        (submission_id,),
    ).fetchall()
    ml_alerts = db.execute(
        "SELECT * FROM ml_alerts WHERE target_type = 'submission' AND target_id = ? ORDER BY created_at DESC",
        (submission_id,),
    ).fetchall()
    reviews = db.execute(
        """SELECT r.*, u.full_name AS admin_name
           FROM submission_reviews r
           JOIN users u ON u.id = r.admin_id
           WHERE r.submission_id = ?
           ORDER BY r.reviewed_at DESC""",
        (submission_id,),
    ).fetchall()

    if request.method == "POST":
        if sub["status"] not in ("Draft", "Correction Requested"):
            flash("This submission can no longer be edited.", "warning")
            return redirect(url_for("user.submission_detail", submission_id=submission_id))

        action = request.form.get("action", "submit")
        files = request.files.getlist("supporting_documents")
        if action == "submit" and not docs and (not files or all(not f.filename for f in files)):
            flash("Please attach at least one supporting document.", "danger")
        else:
            _, err = create_or_update_submission(db, g.current_user, request.form, files, submission_id=submission_id, action=action)
            if err:
                flash(err, "danger")
            else:
                flash("Submission updated and resubmitted for review." if action == "submit" else "Draft updated.", "success")
                return redirect(url_for("user.submission_detail", submission_id=submission_id))

    lookups = _get_form_lookups(db)
    return render_template(
        "user/submission_detail.html",
        submission=sub,
        docs=docs,
        validations=validations,
        ml_alerts=ml_alerts,
        reviews=reviews,
        **lookups,
    )


@user_bp.route("/profile", methods=["GET", "POST"])
@role_required("User")
def profile():
    db = get_db()
    uid = g.current_user["id"]

    if request.method == "POST":
        action = request.form.get("action")
        if action == "update_profile":
            full_name = request.form.get("full_name", "").strip()
            email = request.form.get("email", "").strip().lower()
            if len(full_name) < 2 or "@" not in email:
                flash("Please provide a valid full name and email address.", "danger")
            else:
                dup = db.execute("SELECT id FROM users WHERE lower(email) = ? AND id != ?", (email, uid)).fetchone()
                if dup:
                    flash("Email is already in use by another account.", "danger")
                else:
                    db.execute(
                        "UPDATE users SET full_name = ?, email = ?, updated_at = datetime('now') WHERE id = ?",
                        (full_name, email, uid),
                    )
                    db.commit()
                    log_audit(db, "PROFILE_UPDATED", f"User '{g.current_user['username']}' updated profile.", "user", uid, g.current_user)
                    flash("Profile settings updated.", "success")
                    return redirect(url_for("user.profile"))
        elif action == "change_password":
            curr_pw = request.form.get("current_password", "")
            new_pw = request.form.get("new_password", "")
            conf_pw = request.form.get("confirm_password", "")
            if not check_password_hash(g.current_user["password_hash"], curr_pw):
                flash("Current password is incorrect.", "danger")
            elif len(new_pw) < 8 or new_pw != conf_pw:
                flash("New password must be at least 8 characters and match confirmation.", "danger")
            else:
                db.execute(
                    "UPDATE users SET password_hash = ?, updated_at = datetime('now') WHERE id = ?",
                    (generate_password_hash(new_pw), uid),
                )
                db.commit()
                log_audit(db, "PASSWORD_CHANGED", f"User '{g.current_user['username']}' changed password.", "user", uid, g.current_user)
                flash("Password changed successfully.", "success")
                return redirect(url_for("user.profile"))

    history = db.execute(
        "SELECT id, project_code, project_name, status, updated_at FROM submissions WHERE user_id = ? ORDER BY updated_at DESC",
        (uid,),
    ).fetchall()
    return render_template("user/profile.html", history=history)


@user_bp.route("/feedback", methods=["GET", "POST"])
@role_required("User")
def feedback():
    db = get_db()
    uid = g.current_user["id"]

    if request.method == "POST":
        category = request.form.get("category", "")
        project_id = request.form.get("project_id") or None
        description = request.form.get("description", "").strip()
        if not category or len(description) < 10:
            flash("Please choose a category and provide at least 10 characters of description.", "danger")
        else:
            cur = db.execute(
                "INSERT INTO feedback (user_id, category, project_id, description) VALUES (?, ?, ?, ?)",
                (uid, category, int(project_id) if project_id else None, description),
            )
            db.commit()
            log_audit(db, "FEEDBACK_SUBMITTED", f"User submitted '{category}' report #{cur.lastrowid}.", "feedback", cur.lastrowid, g.current_user)
            flash("Thank you! Your report/feedback has been submitted.", "success")
            return redirect(url_for("user.feedback"))

    my_reports = db.execute(
        """SELECT f.*, p.name AS project_name, p.project_code
           FROM feedback f
           LEFT JOIN projects p ON p.id = f.project_id
           WHERE f.user_id = ?
           ORDER BY f.created_at DESC""",
        (uid,),
    ).fetchall()
    projects = db.execute("SELECT id, project_code, name FROM projects WHERE is_published = 1 ORDER BY name").fetchall()
    return render_template("user/feedback.html", reports=my_reports, projects=projects)
