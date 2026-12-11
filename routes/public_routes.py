import math
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from config import Config
from routes.deps import get_request_context, render
from services.ml_service import predict_fund_utilisation, predict_project_delays
from services.project_service import (
    get_financial_transparency_data,
    get_public_project_detail,
    get_public_summary_stats,
    list_public_projects,
)
from services.report_service import get_executive_metrics

router = APIRouter()


@router.get("/")
def home(request: Request, ctx: dict = Depends(get_request_context)):
    db = ctx["db"]
    stats = get_public_summary_stats(db)
    metrics = get_executive_metrics(db)
    recent_projects, _ = list_public_projects(db, sort="updated_desc", page=1, per_page=6)
    announcements = db.execute(
        "SELECT * FROM announcements WHERE is_active = 1 ORDER BY created_at DESC LIMIT 4"
    ).fetchall()
    return render(
        request,
        "public/home.html",
        ctx,
        {
            "stats": stats,
            "metrics": metrics,
            "recent_projects": recent_projects,
            "announcements": announcements,
        },
    )


@router.get("/projects")
def public_projects(
    request: Request,
    search: str = "",
    state_id: str = "",
    department_id: str = "",
    scheme_id: str = "",
    status: str = "",
    sort: str = "updated_desc",
    page: int = Query(1, ge=1),
    ctx: dict = Depends(get_request_context),
):
    db = ctx["db"]
    rows, total = list_public_projects(
        db,
        search=search,
        state_id=state_id or None,
        department_id=department_id or None,
        scheme_id=scheme_id or None,
        status=status,
        sort=sort,
        page=page,
        per_page=Config.ITEMS_PER_PAGE,
    )
    total_pages = max(1, math.ceil(total / Config.ITEMS_PER_PAGE))
    states = db.execute("SELECT id, name FROM locations WHERE level = 'State/UT' ORDER BY name").fetchall()
    departments = db.execute("SELECT id, name FROM departments ORDER BY name").fetchall()
    schemes = db.execute("SELECT id, name FROM schemes WHERE is_published = 1 ORDER BY name").fetchall()
    return render(
        request,
        "public/projects.html",
        ctx,
        {
            "projects": rows,
            "total": total,
            "page": page,
            "total_pages": total_pages,
            "states": states,
            "departments": departments,
            "schemes": schemes,
            "filters": {
                "search": search,
                "state_id": state_id,
                "department_id": department_id,
                "scheme_id": scheme_id,
                "status": status,
                "sort": sort,
            },
        },
    )


@router.get("/projects/{project_id}")
def public_project_detail(request: Request, project_id: int, ctx: dict = Depends(get_request_context)):
    db = ctx["db"]
    data = get_public_project_detail(db, project_id)
    if not data:
        raise HTTPException(status_code=404, detail="Project not found.")
    # Public view explicitly omits private documents and unverified internal accusations
    return render(request, "public/project_detail.html", ctx, data)


@router.get("/schemes")
def public_schemes(
    request: Request,
    department_id: str = "",
    search: str = "",
    ctx: dict = Depends(get_request_context),
):
    db = ctx["db"]
    where = ["s.is_published = 1"]
    params = []
    if department_id:
        where.append("s.department_id = ?")
        params.append(int(department_id))
    if search.strip():
        q = f"%{search.strip()}%"
        where.append("(s.name LIKE ? OR s.code LIKE ? OR s.description LIKE ?)")
        params.extend([q, q, q])

    scheme_rows = db.execute(
        f"""SELECT s.*, d.name AS department_name,
                   COUNT(DISTINCT p.id) AS project_count,
                   COALESCE(SUM(f.sanctioned_paise), 0) AS total_sanctioned_paise,
                   COALESCE(SUM(f.released_paise), 0) AS total_released_paise,
                   COALESCE(SUM(f.expenditure_paise), 0) AS total_expenditure_paise
            FROM schemes s
            JOIN departments d ON d.id = s.department_id
            LEFT JOIN projects p ON p.scheme_id = s.id AND p.is_published = 1
            LEFT JOIN financial_records f ON f.scheme_id = s.id AND f.is_published = 1
            WHERE {' AND '.join(where)}
            GROUP BY s.id
            ORDER BY s.name ASC""",
        params,
    ).fetchall()
    departments = db.execute("SELECT id, name FROM departments ORDER BY name").fetchall()
    return render(
        request,
        "public/schemes.html",
        ctx,
        {
            "schemes": scheme_rows,
            "departments": departments,
            "selected_dept": department_id,
            "search": search,
        },
    )


@router.get("/financials")
def public_financials(
    request: Request,
    financial_year: str = "",
    department_id: str = "",
    scheme_id: str = "",
    ctx: dict = Depends(get_request_context),
):
    db = ctx["db"]
    metrics = get_executive_metrics(
        db,
        financial_year=financial_year,
        department_id=int(department_id) if department_id else None,
        scheme_id=int(scheme_id) if scheme_id else None,
    )
    records, by_year = get_financial_transparency_data(
        db,
        financial_year=financial_year,
        department_id=department_id or None,
        scheme_id=scheme_id or None,
    )
    utilisation_pred = predict_fund_utilisation(db, scheme_id=int(scheme_id) if scheme_id else None)
    delay_pred = predict_project_delays(db)
    years = [
        r["financial_year"]
        for r in db.execute("SELECT DISTINCT financial_year FROM financial_records WHERE is_published = 1 ORDER BY financial_year DESC").fetchall()
    ]
    departments = db.execute("SELECT id, name FROM departments ORDER BY name").fetchall()
    schemes = db.execute("SELECT id, name FROM schemes WHERE is_published = 1 ORDER BY name").fetchall()

    return render(
        request,
        "public/financials.html",
        ctx,
        {
            "metrics": metrics,
            "records": records,
            "by_year": by_year,
            "utilisation_pred": utilisation_pred,
            "delay_pred": delay_pred,
            "years": years,
            "departments": departments,
            "schemes": schemes,
            "filters": {
                "financial_year": financial_year,
                "department_id": department_id,
                "scheme_id": scheme_id,
            },
        },
    )


@router.get("/about")
def about(request: Request, ctx: dict = Depends(get_request_context)):
    return render(request, "public/about.html", ctx)
