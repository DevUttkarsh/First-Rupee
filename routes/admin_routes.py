from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for
from database.db import get_db
from services.admin_service import get_admin_dashboard_stats, import_csv_dataset
from services.auth_service import log_audit, role_required
from services.ml_service import predict_fund_utilisation, predict_project_delays
from services.submission_service import review_submission
from services.validation_service import verify_file_integrity
from config import Config
from pathlib import Path

admin_bp = Blueprint("admin", __name__, url_prefix="/admin")


@admin_bp.route("/dashboard")
@role_required("Admin")
def dashboard():
    db = get_db()
    stats = get_admin_dashboard_stats(db)
    recent_subs = db.execute(
        """SELECT s.*, u.username, sc.name AS scheme_name
           FROM submissions s
           JOIN users u ON u.id = s.user_id
           JOIN schemes sc ON sc.id = s.scheme_id
           ORDER BY s.created_at DESC LIMIT 6"""
    ).fetchall()
    recent_alerts = db.execute(
        "SELECT * FROM ml_alerts ORDER BY created_at DESC LIMIT 5"
    ).fetchall()
    return render_template("admin/dashboard.html", stats=stats, recent_subs=recent_subs, recent_alerts=recent_alerts)


@admin_bp.route("/submissions")
@role_required("Admin")
def submissions():
    db = get_db()
    search = request.args.get("search", "").strip()
    status = request.args.get("status", "")
    user_id = request.args.get("user_id", "")
    date_from = request.args.get("date_from", "")

    where = ["1=1"]
    params = []
    if search:
        where.append("(s.project_name LIKE ? OR s.project_code LIKE ? OR u.username LIKE ?)")
        params.extend([f"%{search}%", f"%{search}%", f"%{search}%"])
    if status:
        where.append("s.status = ?")
        params.append(status)
    if user_id:
        where.append("s.user_id = ?")
        params.append(int(user_id))
    if date_from:
        where.append("date(s.created_at) >= date(?)")
        params.append(date_from)

    rows = db.execute(
        f"""SELECT s.*, u.username, u.full_name, sc.name AS scheme_name, d.name AS department_name
            FROM submissions s
            JOIN users u ON u.id = s.user_id
            JOIN schemes sc ON sc.id = s.scheme_id
            JOIN departments d ON d.id = s.department_id
            WHERE {' AND '.join(where)}
            ORDER BY s.updated_at DESC""",
        params,
    ).fetchall()
    users_list = db.execute("SELECT id, username, full_name FROM users WHERE role = 'User' ORDER BY username").fetchall()
    return render_template(
        "admin/submissions.html",
        submissions=rows,
        users_list=users_list,
        filters={"search": search, "status": status, "user_id": user_id, "date_from": date_from},
    )


@admin_bp.route("/submissions/<int:submission_id>", methods=["GET", "POST"])
@role_required("Admin")
def submission_detail(submission_id):
    db = get_db()
    sub = db.execute(
        """SELECT s.*, u.username, u.full_name, u.email,
                  sc.name AS scheme_name, d.name AS department_name,
                  st.name AS state_name, dt.name AS district_name,
                  bc.name AS block_city_name, lb.name AS local_body_name
           FROM submissions s
           JOIN users u ON u.id = s.user_id
           JOIN schemes sc ON sc.id = s.scheme_id
           JOIN departments d ON d.id = s.department_id
           JOIN locations st ON st.id = s.state_id
           LEFT JOIN locations dt ON dt.id = s.district_id
           LEFT JOIN locations bc ON bc.id = s.block_city_id
           LEFT JOIN locations lb ON lb.id = s.local_body_id
           WHERE s.id = ?""",
        (submission_id,),
    ).fetchone()
    if not sub:
        abort(404)

    if request.method == "POST":
        decision = request.form.get("decision")
        reason = request.form.get("reason", "")
        internal_notes = request.form.get("internal_notes", "")
        ok, err = review_submission(db, g.current_user, submission_id, decision, reason, internal_notes)
        if not ok:
            flash(err, "danger")
        else:
            flash(f"Submission #{submission_id} updated to '{decision}'.", "success")
            return redirect(url_for("admin.submission_detail", submission_id=submission_id))

    docs = db.execute("SELECT * FROM documents WHERE submission_id = ?", (submission_id,)).fetchall()
    doc_checks = []
    for doc in docs:
        fpath = str(Path(Config.PRIVATE_UPLOAD_FOLDER) / doc["stored_filename"])
        integrity = verify_file_integrity(fpath, doc["file_hash"])
        doc_checks.append({"doc": doc, "integrity": integrity})

    validations = db.execute(
        "SELECT * FROM validation_results WHERE target_type = 'submission' AND target_id = ? ORDER BY id",
        (submission_id,),
    ).fetchall()
    ml_alerts = db.execute(
        "SELECT * FROM ml_alerts WHERE target_type = 'submission' AND target_id = ? ORDER BY created_at DESC",
        (submission_id,),
    ).fetchall()
    reviews = db.execute(
        """SELECT r.*, u.username AS admin_username, u.full_name AS admin_name
           FROM submission_reviews r
           JOIN users u ON u.id = r.admin_id
           WHERE r.submission_id = ?
           ORDER BY r.reviewed_at DESC""",
        (submission_id,),
    ).fetchall()

    return render_template(
        "admin/submission_detail.html",
        submission=sub,
        doc_checks=doc_checks,
        validations=validations,
        ml_alerts=ml_alerts,
        reviews=reviews,
    )


@admin_bp.route("/projects", methods=["GET", "POST"])
@role_required("Admin")
def projects():
    db = get_db()
    if request.method == "POST":
        action = request.form.get("action")
        if action == "create_project":
            code = request.form.get("project_code", "").strip()
            name = request.form.get("name", "").strip()
            scheme_id = int(request.form.get("scheme_id"))
            dept_id = int(request.form.get("department_id"))
            state_id = int(request.form.get("state_id"))
            status = request.form.get("status", "In Progress")
            prog = float(request.form.get("progress_percent", 0) or 0)
            desc = request.form.get("description", "").strip()
            start_dt = request.form.get("start_date", "")
            exp_dt = request.form.get("expected_completion_date", "")
            origin = request.form.get("record_origin", "Officially Sourced")

            dup = db.execute("SELECT id FROM projects WHERE project_code = ?", (code,)).fetchone()
            if dup:
                flash(f"Project code '{code}' already exists.", "danger")
            else:
                cur = db.execute(
                    """INSERT INTO projects
                       (project_code, name, scheme_id, department_id, state_id, description, status,
                        start_date, expected_completion_date, progress_percent, record_origin, verification_status, is_published, created_by)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'Verified', 1, ?)""",
                    (code, name, scheme_id, dept_id, state_id, desc, status, start_dt, exp_dt, prog, origin, g.current_user["id"]),
                )
                db.commit()
                log_audit(db, "PROJECT_CREATED", f"Created project {code} ({name}).", "project", cur.lastrowid, g.current_user)
                flash("Project created and published.", "success")
                return redirect(url_for("admin.projects"))

        elif action == "toggle_publish":
            pid = int(request.form.get("project_id"))
            proj = db.execute("SELECT id, project_code, is_published FROM projects WHERE id = ?", (pid,)).fetchone()
            if proj:
                new_val = 0 if proj["is_published"] else 1
                db.execute("UPDATE projects SET is_published = ?, updated_at = datetime('now') WHERE id = ?", (new_val, pid))
                db.commit()
                log_audit(db, "PROJECT_PUBLISH_TOGGLED", f"Project {proj['project_code']} is_published set to {new_val}.", "project", pid, g.current_user)
                flash("Project publication status updated.", "success")

        elif action == "update_status":
            pid = int(request.form.get("project_id"))
            new_status = request.form.get("status")
            prog = float(request.form.get("progress_percent", 0) or 0)
            db.execute(
                "UPDATE projects SET status = ?, progress_percent = ?, updated_at = datetime('now') WHERE id = ?",
                (new_status, prog, pid),
            )
            db.commit()
            log_audit(db, "PROJECT_UPDATED", f"Updated Project #{pid} status to {new_status} ({prog}%).", "project", pid, g.current_user)
            flash("Project status updated.", "success")

    rows = db.execute(
        """SELECT p.*, s.name AS scheme_name, d.name AS department_name, st.name AS state_name
           FROM projects p
           JOIN schemes s ON s.id = p.scheme_id
           JOIN departments d ON d.id = p.department_id
           JOIN locations st ON st.id = p.state_id
           ORDER BY p.updated_at DESC"""
    ).fetchall()
    schemes = db.execute("SELECT id, name FROM schemes ORDER BY name").fetchall()
    departments = db.execute("SELECT id, name FROM departments ORDER BY name").fetchall()
    states = db.execute("SELECT id, name FROM locations WHERE level = 'State/UT' ORDER BY name").fetchall()
    return render_template("admin/projects.html", projects=rows, schemes=schemes, departments=departments, states=states)


@admin_bp.route("/schemes-departments", methods=["GET", "POST"])
@role_required("Admin")
def schemes_departments():
    db = get_db()
    if request.method == "POST":
        action = request.form.get("action")
        if action == "add_department":
            name = request.form.get("name", "").strip()
            code = request.form.get("code", "").strip().upper()
            desc = request.form.get("description", "").strip()
            if name and code:
                try:
                    cur = db.execute("INSERT INTO departments (name, code, description) VALUES (?, ?, ?)", (name, code, desc))
                    db.commit()
                    log_audit(db, "DEPARTMENT_CREATED", f"Added department {code}: {name}", "department", cur.lastrowid, g.current_user)
                    flash("Department added.", "success")
                except Exception as exc:
                    flash(f"Could not add department: {exc}", "danger")
        elif action == "add_scheme":
            name = request.form.get("name", "").strip()
            code = request.form.get("code", "").strip().upper()
            dept_id = int(request.form.get("department_id"))
            year = int(request.form.get("launch_year") or 2024)
            obj = request.form.get("objective", "").strip()
            if name and code:
                try:
                    cur = db.execute(
                        "INSERT INTO schemes (name, code, department_id, launch_year, objective, description) VALUES (?, ?, ?, ?, ?, ?)",
                        (name, code, dept_id, year, obj, obj),
                    )
                    db.commit()
                    log_audit(db, "SCHEME_CREATED", f"Added scheme {code}: {name}", "scheme", cur.lastrowid, g.current_user)
                    flash("Scheme added.", "success")
                except Exception as exc:
                    flash(f"Could not add scheme: {exc}", "danger")
        elif action == "add_location":
            level = request.form.get("level")
            name = request.form.get("name", "").strip()
            parent_id = request.form.get("parent_id") or None
            if level and name:
                try:
                    cur = db.execute(
                        "INSERT INTO locations (level, name, parent_id) VALUES (?, ?, ?)",
                        (level, name, int(parent_id) if parent_id else None),
                    )
                    db.commit()
                    log_audit(db, "LOCATION_CREATED", f"Added {level}: {name}", "location", cur.lastrowid, g.current_user)
                    flash(f"{level} '{name}' added.", "success")
                except Exception as exc:
                    flash(f"Could not add location: {exc}", "danger")

    departments = db.execute("SELECT * FROM departments ORDER BY name").fetchall()
    schemes = db.execute(
        "SELECT s.*, d.name AS department_name FROM schemes s JOIN departments d ON d.id = s.department_id ORDER BY s.name"
    ).fetchall()
    locations = db.execute(
        """SELECT l.*, p.name AS parent_name
           FROM locations l
           LEFT JOIN locations p ON p.id = l.parent_id
           ORDER BY l.level, l.name"""
    ).fetchall()
    return render_template("admin/schemes_departments.html", departments=departments, schemes=schemes, locations=locations)


@admin_bp.route("/financials", methods=["GET", "POST"])
@role_required("Admin")
def financials():
    db = get_db()
    if request.method == "POST":
        project_id = int(request.form.get("project_id"))
        proj = db.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
        if proj:
            fy = request.form.get("financial_year", "").strip()
            period = request.form.get("reporting_period", "").strip()
            alloc = float(request.form.get("allocated_amount") or 0)
            sanc = float(request.form.get("sanctioned_amount") or 0)
            rel = float(request.form.get("released_amount") or 0)
            exp = float(request.form.get("expenditure_amount") or 0)
            if min(alloc, sanc, rel, exp) < 0:
                flash("Financial values cannot be negative.", "danger")
            else:
                unspent = round(rel - exp, 2)
                cur = db.execute(
                    """INSERT INTO financial_records
                       (project_id, scheme_id, department_id, state_id, financial_year, reporting_period,
                        allocated_amount, sanctioned_amount, released_amount, expenditure_amount,
                        unspent_balance, unspent_calculable, source_reference, record_origin, verification_status, is_published)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, 'Officially Sourced', 'Verified', 1)""",
                    (project_id, proj["scheme_id"], proj["department_id"], proj["state_id"],
                     fy, period, alloc, sanc, rel, exp, unspent, request.form.get("source_reference", "Admin Entry")),
                )
                db.commit()
                log_audit(db, "FINANCIAL_RECORD_ADDED", f"Added financial record #{cur.lastrowid} for project {proj['project_code']}.", "financial_record", cur.lastrowid, g.current_user)
                flash("Financial record added.", "success")
                return redirect(url_for("admin.financials"))

    records = db.execute(
        """SELECT f.*, p.project_code, p.name AS project_name, s.name AS scheme_name, d.name AS department_name
           FROM financial_records f
           LEFT JOIN projects p ON p.id = f.project_id
           JOIN schemes s ON s.id = f.scheme_id
           JOIN departments d ON d.id = f.department_id
           ORDER BY f.financial_year DESC, f.updated_at DESC"""
    ).fetchall()
    projects_list = db.execute("SELECT id, project_code, name FROM projects ORDER BY name").fetchall()
    return render_template("admin/financials.html", records=records, projects_list=projects_list)


@admin_bp.route("/documents", methods=["GET", "POST"])
@role_required("Admin")
def documents():
    db = get_db()
    if request.method == "POST":
        file_obj = request.files.get("dataset_file")
        name = request.form.get("dataset_name", "").strip()
        desc = request.form.get("description", "").strip()
        if not file_obj or not file_obj.filename.lower().endswith(".csv") or not name:
            flash("Please provide a dataset name and a valid CSV file.", "danger")
        else:
            ds_id, row_count, completeness = import_csv_dataset(db, file_obj, g.current_user, name, desc)
            flash(f"Dataset imported ({row_count} rows, {completeness}% completeness).", "success")
            return redirect(url_for("admin.documents"))

    docs = db.execute(
        """SELECT doc.*, u.username AS uploader_username
           FROM documents doc
           JOIN users u ON u.id = doc.uploaded_by
           ORDER BY doc.uploaded_at DESC"""
    ).fetchall()
    datasets = db.execute(
        """SELECT ds.*, u.username AS importer_username, doc.file_hash
           FROM datasets ds
           JOIN users u ON u.id = ds.imported_by
           LEFT JOIN documents doc ON doc.id = ds.document_id
           ORDER BY ds.created_at DESC"""
    ).fetchall()
    return render_template("admin/documents.html", docs=docs, datasets=datasets)


@admin_bp.route("/ml-monitoring", methods=["GET", "POST"])
@role_required("Admin")
def ml_monitoring():
    db = get_db()
    if request.method == "POST":
        alert_id = int(request.form.get("alert_id"))
        review_status = request.form.get("review_status")
        decision = request.form.get("admin_decision", "").strip()
        db.execute(
            """UPDATE ml_alerts
               SET review_status = ?, admin_decision = ?, reviewed_by = ?, reviewed_at = datetime('now')
               WHERE id = ?""",
            (review_status, decision, g.current_user["id"], alert_id),
        )
        db.commit()
        log_audit(db, "ML_ALERT_REVIEWED", f"ML Alert #{alert_id} marked '{review_status}'. Decision: {decision}", "ml_alert", alert_id, g.current_user)
        flash("ML alert review decision recorded.", "success")
        return redirect(url_for("admin.ml_monitoring"))

    alerts = db.execute(
        """SELECT a.*, u.username AS reviewer_username
           FROM ml_alerts a
           LEFT JOIN users u ON u.id = a.reviewed_by
           ORDER BY CASE a.review_status WHEN 'Pending Review' THEN 0 ELSE 1 END, a.created_at DESC"""
    ).fetchall()
    analysed_count = db.execute("SELECT COUNT(*) FROM financial_records").fetchone()[0] + db.execute("SELECT COUNT(*) FROM submissions WHERE status != 'Draft'").fetchone()[0]
    delay_pred = predict_project_delays(db)
    util_pred = predict_fund_utilisation(db)

    return render_template(
        "admin/ml_monitoring.html",
        alerts=alerts,
        analysed_count=analysed_count,
        delay_pred=delay_pred,
        util_pred=util_pred,
    )


@admin_bp.route("/users", methods=["GET", "POST"])
@role_required("Admin")
def users():
    db = get_db()
    if request.method == "POST":
        target_uid = int(request.form.get("user_id"))
        target = db.execute("SELECT * FROM users WHERE id = ? AND role = 'User'", (target_uid,)).fetchone()
        if target:
            new_active = 0 if target["is_active"] else 1
            db.execute("UPDATE users SET is_active = ?, updated_at = datetime('now') WHERE id = ?", (new_active, target_uid))
            db.commit()
            state_str = "activated" if new_active else "deactivated"
            log_audit(db, "USER_STATUS_CHANGED", f"User '{target['username']}' {state_str} by Admin.", "user", target_uid, g.current_user)
            flash(f"Account '{target['username']}' has been {state_str}. Historical records are preserved.", "success")

    search = request.args.get("search", "").strip()
    where = ["u.role = 'User'"]
    params = []
    if search:
        where.append("(u.username LIKE ? OR u.full_name LIKE ? OR u.email LIKE ?)")
        params.extend([f"%{search}%", f"%{search}%", f"%{search}%"])

    users_rows = db.execute(
        f"""SELECT u.*,
                   COUNT(DISTINCT s.id) AS submission_count,
                   COUNT(DISTINCT f.id) AS feedback_count
            FROM users u
            LEFT JOIN submissions s ON s.user_id = u.id
            LEFT JOIN feedback f ON f.user_id = u.id
            WHERE {' AND '.join(where)}
            GROUP BY u.id
            ORDER BY u.created_at DESC""",
        params,
    ).fetchall()
    return render_template("admin/users.html", users=users_rows, search=search)


@admin_bp.route("/feedback", methods=["GET", "POST"])
@role_required("Admin")
def feedback():
    db = get_db()
    if request.method == "POST":
        fid = int(request.form.get("feedback_id"))
        status = request.form.get("status")
        response = request.form.get("admin_response", "").strip()
        db.execute(
            """UPDATE feedback
               SET status = ?, admin_response = ?, responded_by = ?, responded_at = datetime('now'), updated_at = datetime('now')
               WHERE id = ?""",
            (status, response, g.current_user["id"], fid),
        )
        db.commit()
        log_audit(db, "FEEDBACK_RESPONDED", f"Admin updated Feedback #{fid} to '{status}'.", "feedback", fid, g.current_user)
        flash("Feedback response saved.", "success")
        return redirect(url_for("admin.feedback"))

    category = request.args.get("category", "")
    status = request.args.get("status", "")
    where = ["1=1"]
    params = []
    if category:
        where.append("f.category = ?")
        params.append(category)
    if status:
        where.append("f.status = ?")
        params.append(status)

    rows = db.execute(
        f"""SELECT f.*, u.username, u.full_name, p.project_code, p.name AS project_name
            FROM feedback f
            JOIN users u ON u.id = f.user_id
            LEFT JOIN projects p ON p.id = f.project_id
            WHERE {' AND '.join(where)}
            ORDER BY f.created_at DESC""",
        params,
    ).fetchall()
    return render_template("admin/feedback.html", reports=rows, category=category, status=status)


@admin_bp.route("/audit-logs")
@role_required("Admin")
def audit_logs():
    db = get_db()
    event_type = request.args.get("event_type", "").strip()
    search = request.args.get("search", "").strip()
    where = ["1=1"]
    params = []
    if event_type:
        where.append("event_type = ?")
        params.append(event_type)
    if search:
        where.append("(details LIKE ? OR account_username LIKE ?)")
        params.extend([f"%{search}%", f"%{search}%"])

    logs = db.execute(
        f"SELECT * FROM audit_logs WHERE {' AND '.join(where)} ORDER BY created_at DESC, id DESC LIMIT 200",
        params,
    ).fetchall()
    event_types = [r["event_type"] for r in db.execute("SELECT DISTINCT event_type FROM audit_logs ORDER BY event_type").fetchall()]
    return render_template("admin/audit_logs.html", logs=logs, event_types=event_types, selected_event=event_type, search=search)
