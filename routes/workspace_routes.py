import hashlib
import json
import math
from pathlib import Path
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from config import Config
from routes.deps import (
    check_csrf_or_403,
    get_request_context,
    redirect_with_flash,
    render,
    require_admin,
    require_user,
)
from services.auth_service import log_audit, verify_audit_chain
from services.import_service import (
    build_challenge_csv_bytes,
    build_challenge_xlsx_bytes,
    commit_import_batch,
    create_manual_transaction,
    parse_tabular_upload,
    validate_and_preview_rows,
)
from services.investigation_service import (
    add_investigation_note,
    assign_investigator,
    get_alert_detail_context,
    update_investigation_status,
)
from services.ml_service import predict_fund_utilisation, predict_project_delays
from services.report_service import (
    export_alerts_csv,
    export_excel_audit_report,
    export_investigations_csv,
    export_transactions_csv,
    get_executive_metrics,
    get_vendor_intelligence,
)
from services.batch_report_service import (
    export_batch_csv,
    export_batch_docx,
    export_batch_pptx,
    export_batch_xlsx,
    get_batch_analysis,
)
from services.sample_datasets_builder import build_sample_datasets_zip_bytes
from services.risk_engine import compute_model_evaluation, run_full_risk_scan
from services.security_service import safe_resolve_upload

router = APIRouter()


def _client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


# ---------------------------------------------------------------------------
# 1. Executive Dashboard
# ---------------------------------------------------------------------------

@router.get("/dashboard")
def dashboard(request: Request, ctx: dict = Depends(require_user)):
    db = ctx["db"]
    metrics = get_executive_metrics(db)
    recent_alerts = db.execute(
        """SELECT ra.*, ft.transaction_id, p.project_code, d.name AS department_name, v.name AS vendor_name, u.username AS assignee_username
           FROM risk_alerts ra
           LEFT JOIN financial_transactions ft ON ft.id = ra.transaction_pk
           LEFT JOIN projects p ON p.id = ra.project_id
           LEFT JOIN departments d ON d.id = ra.department_id
           LEFT JOIN vendors v ON v.id = ra.vendor_id
           LEFT JOIN users u ON u.id = ra.assigned_to
           ORDER BY CASE ra.risk_level WHEN 'Critical' THEN 4 WHEN 'High' THEN 3 WHEN 'Medium' THEN 2 ELSE 1 END DESC,
                    ra.risk_score DESC, ra.id DESC
           LIMIT 8"""
    ).fetchall()
    recent_batches = db.execute(
        "SELECT ib.*, u.username FROM import_batches ib LEFT JOIN users u ON u.id = ib.imported_by ORDER BY ib.id DESC LIMIT 5"
    ).fetchall()
    return render(
        request,
        "workspace/dashboard.html",
        ctx,
        {
            "metrics": metrics,
            "recent_alerts": recent_alerts,
            "recent_batches": recent_batches,
        },
    )


# ---------------------------------------------------------------------------
# 2. Financial Transactions & Manual Entry
# ---------------------------------------------------------------------------

@router.get("/transactions")
def transactions_list(
    request: Request,
    search: str = "",
    risk_level: str = "",
    department_id: str = "",
    project_id: str = "",
    page: int = Query(1, ge=1),
    ctx: dict = Depends(require_user),
):
    db = ctx["db"]
    where = ["1=1"]
    params = []
    if search.strip():
        q = f"%{search.strip()}%"
        where.append("(ft.transaction_id LIKE ? OR ft.invoice_number LIKE ? OR ft.payment_reference LIKE ? OR v.name LIKE ? OR p.project_code LIKE ?)")
        params.extend([q, q, q, q, q])
    if risk_level:
        where.append("ft.risk_level = ?")
        params.append(risk_level)
    if department_id:
        where.append("ft.department_id = ?")
        params.append(int(department_id))
    if project_id:
        where.append("ft.project_id = ?")
        params.append(int(project_id))

    where_sql = " AND ".join(where)
    total = db.execute(
        f"""SELECT COUNT(*) FROM financial_transactions ft
            JOIN vendors v ON v.id = ft.vendor_id
            JOIN projects p ON p.id = ft.project_id
            WHERE {where_sql}""",
        params,
    ).fetchone()[0]
    per_page = Config.ITEMS_PER_PAGE
    total_pages = max(1, math.ceil(total / per_page))
    offset = (page - 1) * per_page

    rows = db.execute(
        f"""SELECT ft.*, v.vendor_code, v.name AS vendor_name, d.code AS dept_code,
                   d.name AS department_name, sc.code AS scheme_code, p.project_code, p.name AS project_name,
                   ra.id AS alert_id
            FROM financial_transactions ft
            JOIN vendors v ON v.id = ft.vendor_id
            JOIN departments d ON d.id = ft.department_id
            JOIN schemes sc ON sc.id = ft.scheme_id
            JOIN projects p ON p.id = ft.project_id
            LEFT JOIN risk_alerts ra ON ra.transaction_pk = ft.id
            WHERE {where_sql}
            ORDER BY ft.risk_score DESC, ft.transaction_date DESC, ft.id DESC
            LIMIT ? OFFSET ?""",
        params + [per_page, offset],
    ).fetchall()

    departments = db.execute("SELECT id, code, name FROM departments ORDER BY name").fetchall()
    schemes = db.execute("SELECT id, code, name, department_id FROM schemes ORDER BY name").fetchall()
    projects = db.execute("SELECT id, project_code, name, department_id, scheme_id FROM projects ORDER BY project_code").fetchall()
    vendors = db.execute("SELECT id, vendor_code, name FROM vendors ORDER BY name").fetchall()

    return render(
        request,
        "workspace/transactions.html",
        ctx,
        {
            "transactions": rows,
            "total": total,
            "page": page,
            "total_pages": total_pages,
            "departments": departments,
            "schemes": schemes,
            "projects": projects,
            "vendors": vendors,
            "filters": {"search": search, "risk_level": risk_level, "department_id": department_id, "project_id": project_id},
        },
    )


@router.post("/transactions/manual")
def transaction_manual_create(
    request: Request,
    transaction_id: str = Form(""),
    invoice_number: str = Form(""),
    payment_reference: str = Form(""),
    vendor_code: str = Form(""),
    vendor_name: str = Form(""),
    department: str = Form(""),
    scheme: str = Form(""),
    project: str = Form(""),
    transaction_date: str = Form(""),
    invoice_amount: str = Form(""),
    paid_amount: str = Form(""),
    approval_reference: str = Form(""),
    expenditure_category: str = Form("Works"),
    csrf_token: str = Form(""),
    ctx: dict = Depends(require_user),
):
    check_csrf_or_403(ctx, csrf_token)
    res = create_manual_transaction(
        ctx["db"],
        {
            "transaction_id": transaction_id,
            "invoice_number": invoice_number,
            "payment_reference": payment_reference,
            "vendor_code": vendor_code,
            "vendor_name": vendor_name,
            "department": department,
            "scheme": scheme,
            "project": project,
            "transaction_date": transaction_date,
            "invoice_amount": invoice_amount,
            "paid_amount": paid_amount,
            "approval_reference": approval_reference,
            "expenditure_category": expenditure_category,
        },
        ctx["current_user"],
        _client_ip(request),
    )
    if not res["ok"]:
        return redirect_with_flash("/transactions", f"Entry rejected: {res['error']}", "danger", ctx["session"])
    return redirect_with_flash(
        "/transactions",
        f"Transaction {transaction_id} committed and scanned (flagged records across ledger: {res['scan_result']['flagged_transactions']}).",
        "success",
        ctx["session"],
    )


# ---------------------------------------------------------------------------
# 3. Budgets & Expenditure Monitoring
# ---------------------------------------------------------------------------

@router.get("/budgets")
def budgets_page(
    request: Request,
    financial_year: str = "",
    department_id: str = "",
    scheme_id: str = "",
    project_id: str = "",
    ctx: dict = Depends(require_user),
):
    db = ctx["db"]
    metrics = get_executive_metrics(
        db,
        financial_year=financial_year,
        department_id=int(department_id) if department_id else None,
        scheme_id=int(scheme_id) if scheme_id else None,
        project_id=int(project_id) if project_id else None,
    )
    years = [
        r["financial_year"]
        for r in db.execute("SELECT DISTINCT financial_year FROM financial_records ORDER BY financial_year DESC").fetchall()
    ]
    departments = db.execute("SELECT id, name FROM departments ORDER BY name").fetchall()
    schemes = db.execute("SELECT id, name FROM schemes ORDER BY name").fetchall()
    projects = db.execute("SELECT id, project_code, name FROM projects ORDER BY project_code").fetchall()
    return render(
        request,
        "workspace/budgets.html",
        ctx,
        {
            "metrics": metrics,
            "years": years,
            "departments": departments,
            "schemes": schemes,
            "projects": projects,
            "filters": {
                "financial_year": financial_year,
                "department_id": department_id,
                "scheme_id": scheme_id,
                "project_id": project_id,
            },
        },
    )


# ---------------------------------------------------------------------------
# 4. Unified Financial Import Center (CSV / XLSX + Challenge Templates)
# ---------------------------------------------------------------------------

def _staging_cache_path(file_hash: str) -> Path:
    base = Path(Config.PRIVATE_UPLOAD_FOLDER) / "_import_cache"
    base.mkdir(parents=True, exist_ok=True)
    return base / f"{file_hash}.json"


@router.get("/import")
def import_page(request: Request, ctx: dict = Depends(require_user)):
    db = ctx["db"]
    batches = db.execute(
        "SELECT ib.*, u.username FROM import_batches ib LEFT JOIN users u ON u.id = ib.imported_by ORDER BY ib.id DESC LIMIT 12"
    ).fetchall()
    staging = db.execute(
        """SELECT ise.*, ib.filename
           FROM import_staging_errors ise
           JOIN import_batches ib ON ib.id = ise.batch_id
           ORDER BY ise.id DESC LIMIT 25"""
    ).fetchall()
    return render(
        request,
        "workspace/import.html",
        ctx,
        {
            "batches": batches,
            "staging": staging,
            "preview": None,
        },
    )


@router.post("/import/preview")
async def import_preview(
    request: Request,
    dataset_file: UploadFile = File(...),
    csrf_token: str = Form(""),
    ctx: dict = Depends(require_user),
):
    check_csrf_or_403(ctx, csrf_token)
    db = ctx["db"]
    fname = dataset_file.filename or "upload"
    ext = fname.rsplit(".", 1)[1].lower() if "." in fname else ""
    if ext not in ("csv", "xlsx"):
        return redirect_with_flash("/import", "Invalid file type. Only .csv and .xlsx workbooks are permitted.", "danger", ctx["session"])

    raw_bytes = await dataset_file.read()
    if not raw_bytes or len(raw_bytes) > Config.MAX_UPLOAD_BYTES:
        return redirect_with_flash("/import", "File is empty or exceeds 16 MB upload limit.", "danger", ctx["session"])

    file_hash = hashlib.sha256(raw_bytes).hexdigest()
    headers, rows, parse_err = parse_tabular_upload(raw_bytes, fname)
    if parse_err:
        return redirect_with_flash("/import", parse_err, "danger", ctx["session"])

    preview = validate_and_preview_rows(db, headers, rows, file_hash)
    cache_payload = {
        "filename": fname,
        "file_hash": file_hash,
        "file_type": ext,
        "preview": preview,
    }
    _staging_cache_path(file_hash).write_text(json.dumps(cache_payload, default=str), encoding="utf-8")

    batches = db.execute(
        "SELECT ib.*, u.username FROM import_batches ib LEFT JOIN users u ON u.id = ib.imported_by ORDER BY ib.id DESC LIMIT 12"
    ).fetchall()
    staging = db.execute(
        """SELECT ise.*, ib.filename
           FROM import_staging_errors ise
           JOIN import_batches ib ON ib.id = ise.batch_id
           ORDER BY ise.id DESC LIMIT 25"""
    ).fetchall()
    return render(
        request,
        "workspace/import.html",
        ctx,
        {
            "batches": batches,
            "staging": staging,
            "preview": preview,
            "preview_filename": fname,
            "preview_hash": file_hash,
        },
    )


@router.post("/import/commit")
def import_commit(
    request: Request,
    file_hash: str = Form(""),
    csrf_token: str = Form(""),
    ctx: dict = Depends(require_user),
):
    check_csrf_or_403(ctx, csrf_token)
    if not file_hash or not file_hash.isalnum():
        return redirect_with_flash("/import", "Invalid import batch token.", "danger", ctx["session"])

    cache_file = _staging_cache_path(file_hash)
    if not cache_file.exists():
        return redirect_with_flash("/import", "Preview session expired. Please upload the file again.", "warning", ctx["session"])

    cached = json.loads(cache_file.read_text(encoding="utf-8"))
    res = commit_import_batch(
        ctx["db"],
        cached["filename"],
        cached["file_hash"],
        cached["file_type"],
        cached["preview"],
        ctx["current_user"],
        _client_ip(request),
    )
    if not res["committed"]:
        return redirect_with_flash("/import", res["error"], "danger", ctx["session"])

    cache_file.unlink(missing_ok=True)
    scan = res["scan_result"]
    msg = (
        f"Import committed! {res['valid_committed']} records persisted, "
        f"{res['invalid_rejected']} invalid rows rejected, "
        f"{res['duplicate_blocked']} duplicate payment attempts staged for audit. "
        f"Risk scan flagged {scan['flagged_transactions']} transactions."
    )
    return redirect_with_flash(f"/import/batch/{res['batch_id']}", msg, "success", ctx["session"])


@router.get("/import/batch/{batch_id}")
def import_batch_analysis(request: Request, batch_id: int, ctx: dict = Depends(require_user)):
    analysis = get_batch_analysis(ctx["db"], batch_id=batch_id)
    if not analysis:
        raise HTTPException(status_code=404, detail="Import batch not found.")
    return render(request, "workspace/batch_analysis.html", ctx, {"analysis": analysis})


@router.get("/import/sample/{fmt}")
def download_challenge_sample(fmt: str, ctx: dict = Depends(require_user)):
    if fmt == "zip":
        return Response(
            content=build_sample_datasets_zip_bytes(),
            media_type="application/zip",
            headers={"Content-Disposition": 'attachment; filename="sample_datasets.zip"'},
        )
    if fmt == "csv":
        return Response(
            content=build_challenge_csv_bytes(),
            media_type="text/csv",
            headers={"Content-Disposition": 'attachment; filename="first_rupee_challenge_dataset.csv"'},
        )
    if fmt == "xlsx":
        return Response(
            content=build_challenge_xlsx_bytes(),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": 'attachment; filename="first_rupee_challenge_dataset.xlsx"'},
        )
    raise HTTPException(status_code=404, detail="Unsupported sample format.")


# ---------------------------------------------------------------------------
# 5. AI Risk Intelligence, Alerts, & Investigations
# ---------------------------------------------------------------------------

@router.get("/alerts")
def alerts_list(
    request: Request,
    severity: str = "",
    status: str = "",
    search: str = "",
    ctx: dict = Depends(require_user),
):
    db = ctx["db"]
    where = ["1=1"]
    params = []
    if severity:
        where.append("ra.risk_level = ?")
        params.append(severity)
    if status:
        where.append("ra.status = ?")
        params.append(status)
    if search.strip():
        q = f"%{search.strip()}%"
        where.append("(ra.anomaly_category LIKE ? OR ft.transaction_id LIKE ? OR p.project_code LIKE ? OR v.name LIKE ?)")
        params.extend([q, q, q, q])

    alerts = db.execute(
        f"""SELECT ra.*, ft.transaction_id, ft.invoice_number, p.project_code, p.name AS project_name,
                   d.name AS department_name, v.name AS vendor_name, u.username AS assignee_username
            FROM risk_alerts ra
            LEFT JOIN financial_transactions ft ON ft.id = ra.transaction_pk
            LEFT JOIN projects p ON p.id = ra.project_id
            LEFT JOIN departments d ON d.id = ra.department_id
            LEFT JOIN vendors v ON v.id = ra.vendor_id
            LEFT JOIN users u ON u.id = ra.assigned_to
            WHERE {' AND '.join(where)}
            ORDER BY ra.risk_score DESC, ra.id DESC""",
        params,
    ).fetchall()

    investigators = db.execute(
        "SELECT id, username, full_name, role FROM users WHERE is_active = 1 ORDER BY role, full_name"
    ).fetchall()

    return render(
        request,
        "workspace/alerts.html",
        ctx,
        {
            "alerts": alerts,
            "investigators": investigators,
            "filters": {"severity": severity, "status": status, "search": search},
        },
    )


@router.get("/alerts/{alert_id}")
def alert_detail(request: Request, alert_id: int, ctx: dict = Depends(require_user)):
    db = ctx["db"]
    detail = get_alert_detail_context(db, alert_id)
    if not detail:
        raise HTTPException(status_code=404, detail="Risk alert not found.")
    investigators = db.execute(
        "SELECT id, username, full_name, role FROM users WHERE is_active = 1 ORDER BY role, full_name"
    ).fetchall()
    return render(
        request,
        "workspace/alert_detail.html",
        ctx,
        {**detail, "investigators": investigators},
    )


@router.post("/alerts/{alert_id}/assign")
def alert_assign(
    request: Request,
    alert_id: int,
    assignee_id: int = Form(...),
    note: str = Form(""),
    csrf_token: str = Form(""),
    ctx: dict = Depends(require_user),
):
    check_csrf_or_403(ctx, csrf_token)
    ok, err = assign_investigator(ctx["db"], alert_id, assignee_id, ctx["current_user"], note, _client_ip(request))
    return redirect_with_flash(f"/alerts/{alert_id}", err or "Investigator assigned.", "danger" if err else "success", ctx["session"])


@router.post("/alerts/{alert_id}/note")
def alert_add_note(
    request: Request,
    alert_id: int,
    note: str = Form(""),
    csrf_token: str = Form(""),
    ctx: dict = Depends(require_user),
):
    check_csrf_or_403(ctx, csrf_token)
    ok, err = add_investigation_note(ctx["db"], alert_id, ctx["current_user"], note, _client_ip(request))
    return redirect_with_flash(f"/alerts/{alert_id}", err or "Investigation note recorded.", "danger" if err else "success", ctx["session"])


@router.post("/alerts/{alert_id}/status")
def alert_change_status(
    request: Request,
    alert_id: int,
    new_status: str = Form(...),
    reason: str = Form(""),
    is_false_positive: str = Form(""),
    csrf_token: str = Form(""),
    ctx: dict = Depends(require_user),
):
    check_csrf_or_403(ctx, csrf_token)
    ok, err = update_investigation_status(
        ctx["db"], alert_id, ctx["current_user"], new_status, reason, is_false_positive == "on", _client_ip(request)
    )
    return redirect_with_flash(f"/alerts/{alert_id}", err or f"Case status updated to '{new_status}'.", "danger" if err else "success", ctx["session"])


@router.get("/investigations")
def investigations_queue(request: Request, status: str = "", mine: str = "", ctx: dict = Depends(require_user)):
    db = ctx["db"]
    where = ["1=1"]
    params = []
    if status:
        where.append("ra.status = ?")
        params.append(status)
    if mine == "1":
        where.append("ra.assigned_to = ?")
        params.append(ctx["current_user"]["id"])

    cases = db.execute(
        f"""SELECT ra.*, ft.transaction_id, p.project_code, d.name AS department_name,
                   v.name AS vendor_name, u.username AS assignee_username, u.full_name AS assignee_name,
                   (SELECT COUNT(*) FROM investigation_notes n WHERE n.alert_id = ra.id) AS notes_count
            FROM risk_alerts ra
            LEFT JOIN financial_transactions ft ON ft.id = ra.transaction_pk
            LEFT JOIN projects p ON p.id = ra.project_id
            LEFT JOIN departments d ON d.id = ra.department_id
            LEFT JOIN vendors v ON v.id = ra.vendor_id
            LEFT JOIN users u ON u.id = ra.assigned_to
            WHERE {' AND '.join(where)}
            ORDER BY CASE ra.status WHEN 'New' THEN 1 WHEN 'Assigned' THEN 2 WHEN 'Under Review' THEN 3 WHEN 'Resolved' THEN 4 ELSE 5 END,
                     ra.risk_score DESC""",
        params,
    ).fetchall()
    return render(
        request,
        "workspace/investigations.html",
        ctx,
        {"cases": cases, "filters": {"status": status, "mine": mine}},
    )


@router.post("/risk/rescan")
def rescan_risk(request: Request, csrf_token: str = Form(""), ctx: dict = Depends(require_user)):
    check_csrf_or_403(ctx, csrf_token)
    res = run_full_risk_scan(ctx["db"])
    log_audit(
        ctx["db"], "MANUAL_RISK_RESCAN",
        f"Full risk scan triggered: {res['evaluated_transactions']} evaluated, {res['flagged_transactions']} flagged.",
        "system", None, ctx["current_user"], _client_ip(request),
    )
    return redirect_with_flash(
        "/alerts",
        f"Risk scan completed: {res['evaluated_transactions']} transactions evaluated, {res['flagged_transactions']} flagged.",
        "success",
        ctx["session"],
    )


# ---------------------------------------------------------------------------
# 6. Vendor Intelligence & Admin Management
# ---------------------------------------------------------------------------

@router.get("/vendors")
def vendors_page(request: Request, ctx: dict = Depends(require_user)):
    vendors = get_vendor_intelligence(ctx["db"])
    return render(request, "workspace/vendors.html", ctx, {"vendors": vendors})


@router.get("/projects-admin")
def projects_admin_page(request: Request, ctx: dict = Depends(require_admin)):
    db = ctx["db"]
    projects = db.execute(
        """SELECT p.*, d.name AS department_name, sc.name AS scheme_name, st.name AS state_name
           FROM projects p
           JOIN departments d ON d.id = p.department_id
           JOIN schemes sc ON sc.id = p.scheme_id
           JOIN locations st ON st.id = p.state_id
           ORDER BY p.id DESC"""
    ).fetchall()
    departments = db.execute("SELECT * FROM departments ORDER BY name").fetchall()
    schemes = db.execute("SELECT sc.*, d.name AS department_name FROM schemes sc JOIN departments d ON d.id = sc.department_id ORDER BY sc.name").fetchall()
    states = db.execute("SELECT id, name FROM locations WHERE level = 'State/UT' ORDER BY name").fetchall()
    return render(
        request,
        "workspace/projects_admin.html",
        ctx,
        {"projects": projects, "departments": departments, "schemes": schemes, "states": states},
    )


@router.post("/projects-admin/create-department")
def create_department(
    request: Request,
    name: str = Form(""),
    code: str = Form(""),
    description: str = Form(""),
    csrf_token: str = Form(""),
    ctx: dict = Depends(require_admin),
):
    check_csrf_or_403(ctx, csrf_token)
    if not name.strip() or not code.strip():
        return redirect_with_flash("/projects-admin", "Department name and code are required.", "danger", ctx["session"])
    try:
        cur = ctx["db"].execute(
            "INSERT INTO departments (name, code, description) VALUES (?, ?, ?)",
            (name.strip(), code.strip().upper(), description.strip()),
        )
        ctx["db"].commit()
        log_audit(ctx["db"], "DEPARTMENT_CREATED", f"Created department {code.strip().upper()}", "department", cur.lastrowid, ctx["current_user"], _client_ip(request))
        return redirect_with_flash("/projects-admin", "Department created.", "success", ctx["session"])
    except Exception as exc:
        return redirect_with_flash("/projects-admin", f"Could not create department: {exc}", "danger", ctx["session"])


@router.post("/projects-admin/create-scheme")
def create_scheme(
    request: Request,
    name: str = Form(""),
    code: str = Form(""),
    department_id: int = Form(...),
    launch_year: int = Form(2026),
    objective: str = Form(""),
    csrf_token: str = Form(""),
    ctx: dict = Depends(require_admin),
):
    check_csrf_or_403(ctx, csrf_token)
    if not name.strip() or not code.strip():
        return redirect_with_flash("/projects-admin", "Scheme name and code are required.", "danger", ctx["session"])
    try:
        cur = ctx["db"].execute(
            "INSERT INTO schemes (name, code, department_id, launch_year, objective, description, is_published) VALUES (?, ?, ?, ?, ?, ?, 1)",
            (name.strip(), code.strip().upper(), department_id, launch_year, objective.strip(), objective.strip()),
        )
        ctx["db"].commit()
        log_audit(ctx["db"], "SCHEME_CREATED", f"Created scheme {code.strip().upper()}", "scheme", cur.lastrowid, ctx["current_user"], _client_ip(request))
        return redirect_with_flash("/projects-admin", "Scheme created.", "success", ctx["session"])
    except Exception as exc:
        return redirect_with_flash("/projects-admin", f"Could not create scheme: {exc}", "danger", ctx["session"])


# ---------------------------------------------------------------------------
# 7. Reports, Exports & Model Evaluation
# ---------------------------------------------------------------------------

@router.get("/reports")
def reports_page(request: Request, batch_id: int | None = None, ctx: dict = Depends(require_user)):
    db = ctx["db"]
    metrics = get_executive_metrics(db)
    eval_metrics = compute_model_evaluation(db, score_threshold=30)
    delay_pred = predict_project_delays(db)
    util_pred = predict_fund_utilisation(db)
    batches = db.execute(
        "SELECT id, filename, total_rows, valid_rows, duplicate_blocked_rows, created_at FROM import_batches ORDER BY id DESC LIMIT 25"
    ).fetchall()
    selected_analysis = get_batch_analysis(db, batch_id=batch_id)
    return render(
        request,
        "workspace/reports.html",
        ctx,
        {
            "metrics": metrics,
            "eval_metrics": eval_metrics,
            "delay_pred": delay_pred,
            "util_pred": util_pred,
            "risk_weights": Config.RISK_WEIGHTS,
            "batches": batches,
            "selected_batch_id": batch_id,
            "selected_analysis": selected_analysis,
        },
    )


@router.get("/reports/print")
def reports_print(request: Request, batch_id: int | None = None, ctx: dict = Depends(require_user)):
    db = ctx["db"]
    metrics = get_executive_metrics(db)
    eval_metrics = compute_model_evaluation(db, score_threshold=30)
    analysis = get_batch_analysis(db, batch_id=batch_id)
    if not analysis:
        raise HTTPException(status_code=404, detail="Batch not found.")
    return render(
        request,
        "workspace/report_print.html",
        ctx,
        {"metrics": metrics, "eval_metrics": eval_metrics, "alerts": analysis["alerts"], "analysis": analysis},
    )


@router.get("/reports/export/{fmt}")
def export_report(
    fmt: str,
    batch_id: int | None = None,
    risk_level: str = "",
    department_id: str = "",
    severity: str = "",
    status: str = "",
    ctx: dict = Depends(require_user),
):
    db = ctx["db"]
    if fmt in ("docx", "pptx", "xlsx", "csv"):
        analysis = get_batch_analysis(db, batch_id=batch_id)
        if not analysis:
            raise HTTPException(status_code=404, detail="Import batch not found.")
        tag = f"batch_{batch_id}" if batch_id is not None else "full_ledger"
        if fmt == "docx":
            return Response(
                content=export_batch_docx(analysis),
                media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                headers={"Content-Disposition": f'attachment; filename="first_rupee_report_{tag}.docx"'},
            )
        if fmt == "pptx":
            return Response(
                content=export_batch_pptx(analysis),
                media_type="application/vnd.openxmlformats-officedocument.presentationml.presentation",
                headers={"Content-Disposition": f'attachment; filename="first_rupee_presentation_{tag}.pptx"'},
            )
        if fmt == "xlsx":
            return Response(
                content=export_batch_xlsx(analysis),
                media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                headers={"Content-Disposition": f'attachment; filename="first_rupee_analysis_{tag}.xlsx"'},
            )
        if fmt == "csv":
            return Response(
                content=export_batch_csv(analysis),
                media_type="text/csv",
                headers={"Content-Disposition": f'attachment; filename="first_rupee_analysis_{tag}.csv"'},
            )
    if fmt == "transactions-csv":
        return Response(
            content=export_transactions_csv(db, risk_level=risk_level, department_id=department_id),
            media_type="text/csv",
            headers={"Content-Disposition": 'attachment; filename="first_rupee_transactions_audit.csv"'},
        )
    if fmt == "alerts-csv":
        return Response(
            content=export_alerts_csv(db, severity=severity, status=status),
            media_type="text/csv",
            headers={"Content-Disposition": 'attachment; filename="first_rupee_risk_alerts.csv"'},
        )
    if fmt == "investigations-csv":
        return Response(
            content=export_investigations_csv(db),
            media_type="text/csv",
            headers={"Content-Disposition": 'attachment; filename="first_rupee_investigations.csv"'},
        )
    if fmt == "audit-xlsx":
        return Response(
            content=export_excel_audit_report(db),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": 'attachment; filename="first_rupee_audit_report.xlsx"'},
        )
    raise HTTPException(status_code=404, detail="Unknown export format.")


# ---------------------------------------------------------------------------
# 8. Users & Roles + Tamper-Evident Audit Logs (Admin)
# ---------------------------------------------------------------------------

@router.get("/users")
def users_page(request: Request, ctx: dict = Depends(require_admin)):
    users = ctx["db"].execute("SELECT * FROM users ORDER BY id ASC").fetchall()
    return render(request, "workspace/users.html", ctx, {"users": users})


@router.post("/users/{uid}/role")
def update_user_role(
    request: Request,
    uid: int,
    role: str = Form(...),
    csrf_token: str = Form(""),
    ctx: dict = Depends(require_admin),
):
    check_csrf_or_403(ctx, csrf_token)
    if role not in ("User", "Auditor", "Admin"):
        return redirect_with_flash("/users", "Invalid role.", "danger", ctx["session"])
    if uid == ctx["current_user"]["id"] and role != "Admin":
        return redirect_with_flash("/users", "Cannot demote your own active Admin account.", "warning", ctx["session"])
    ctx["db"].execute("UPDATE users SET role = ?, updated_at = datetime('now') WHERE id = ?", (role, uid))
    ctx["db"].commit()
    log_audit(ctx["db"], "USER_ROLE_CHANGED", f"Updated user #{uid} role to {role}", "user", uid, ctx["current_user"], _client_ip(request))
    return redirect_with_flash("/users", f"User #{uid} role updated to {role}.", "success", ctx["session"])


@router.post("/users/{uid}/toggle")
def toggle_user_active(
    request: Request,
    uid: int,
    csrf_token: str = Form(""),
    ctx: dict = Depends(require_admin),
):
    check_csrf_or_403(ctx, csrf_token)
    if uid == ctx["current_user"]["id"]:
        return redirect_with_flash("/users", "Cannot deactivate your own active Admin account.", "warning", ctx["session"])
    row = ctx["db"].execute("SELECT is_active, username FROM users WHERE id = ?", (uid,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="User not found.")
    new_val = 0 if row["is_active"] else 1
    ctx["db"].execute("UPDATE users SET is_active = ?, updated_at = datetime('now') WHERE id = ?", (new_val, uid))
    ctx["db"].commit()
    log_audit(ctx["db"], "USER_STATUS_TOGGLED", f"User '{row['username']}' active={bool(new_val)}", "user", uid, ctx["current_user"], _client_ip(request))
    return redirect_with_flash("/users", f"Account '{row['username']}' updated.", "success", ctx["session"])


@router.get("/audit-logs")
def audit_logs_page(request: Request, event_type: str = "", ctx: dict = Depends(require_admin)):
    db = ctx["db"]
    where = ["1=1"]
    params = []
    if event_type:
        where.append("event_type = ?")
        params.append(event_type)
    logs = db.execute(
        f"SELECT * FROM audit_logs WHERE {' AND '.join(where)} ORDER BY id DESC LIMIT 150",
        params,
    ).fetchall()
    event_types = [r[0] for r in db.execute("SELECT DISTINCT event_type FROM audit_logs ORDER BY event_type").fetchall()]
    chain_status = verify_audit_chain(db)
    return render(
        request,
        "workspace/audit_logs.html",
        ctx,
        {"logs": logs, "event_types": event_types, "selected_event": event_type, "chain_status": chain_status},
    )


# ---------------------------------------------------------------------------
# 9. REST API Endpoints
# ---------------------------------------------------------------------------

@router.get("/api/health")
def api_health(ctx: dict = Depends(get_request_context)):
    cnt = ctx["db"].execute("SELECT COUNT(*) FROM financial_transactions").fetchone()[0]
    return JSONResponse({"status": "ok", "app": Config.APP_NAME, "transactions": cnt})


@router.get("/api/dashboard/metrics")
def api_dashboard_metrics(ctx: dict = Depends(require_user)):
    return JSONResponse(get_executive_metrics(ctx["db"]))


@router.get("/api/alerts/{alert_id}")
def api_alert_detail(alert_id: int, ctx: dict = Depends(require_user)):
    detail = get_alert_detail_context(ctx["db"], alert_id)
    if not detail:
        raise HTTPException(status_code=404, detail="Alert not found.")
    return JSONResponse(detail)


@router.get("/api/locations")
def api_locations(parent_id: int | None = None, level: str = "", ctx: dict = Depends(get_request_context)):
    db = ctx["db"]
    if parent_id:
        rows = db.execute("SELECT id, name, level FROM locations WHERE parent_id = ? ORDER BY name", (parent_id,)).fetchall()
    elif level:
        rows = db.execute("SELECT id, name, level FROM locations WHERE level = ? ORDER BY name", (level,)).fetchall()
    else:
        rows = []
    return JSONResponse([dict(r) for r in rows])


@router.get("/api/schemes")
def api_schemes(department_id: int | None = None, ctx: dict = Depends(get_request_context)):
    db = ctx["db"]
    if department_id:
        rows = db.execute("SELECT id, name, code FROM schemes WHERE department_id = ? AND is_published = 1 ORDER BY name", (department_id,)).fetchall()
    else:
        rows = db.execute("SELECT id, name, code FROM schemes WHERE is_published = 1 ORDER BY name").fetchall()
    return JSONResponse([dict(r) for r in rows])


@router.get("/api/documents/{doc_id}/download")
def api_download_document(doc_id: int, ctx: dict = Depends(get_request_context)):
    db = ctx["db"]
    doc = db.execute(
        """SELECT d.*, s.user_id AS submission_owner_id
           FROM documents d
           LEFT JOIN submissions s ON s.id = d.submission_id
           WHERE d.id = ?""",
        (doc_id,),
    ).fetchone()
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found.")

    if not doc["is_public"]:
        user = ctx["current_user"]
        if not user:
            raise HTTPException(status_code=403, detail="Authentication required.")
        is_admin = user["role"] == "Admin"
        is_owner = (doc["uploaded_by"] == user["id"]) or (doc["submission_owner_id"] == user["id"])
        if not (is_admin or is_owner):
            raise HTTPException(status_code=403, detail="Access denied.")

    safe_path = safe_resolve_upload(doc["stored_filename"])
    if not safe_path or not safe_path.exists():
        raise HTTPException(status_code=404, detail="Stored file not found.")

    return FileResponse(path=str(safe_path), filename=doc["original_filename"])
