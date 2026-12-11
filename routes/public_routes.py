import math
from flask import Blueprint, abort, render_template, request
from config import Config
from database.db import get_db
from services.ml_service import predict_fund_utilisation, predict_project_delays
from services.project_service import (
    get_financial_transparency_data,
    get_geographical_hierarchy_summary,
    get_public_project_detail,
    get_public_summary_stats,
    list_public_projects,
)

public_bp = Blueprint("public", __name__)


@public_bp.route("/")
def home():
    db = get_db()
    stats = get_public_summary_stats(db)
    recent_projects, _ = list_public_projects(db, sort="updated_desc", page=1, per_page=6)
    announcements = db.execute(
        "SELECT * FROM announcements WHERE is_active = 1 ORDER BY created_at DESC LIMIT 4"
    ).fetchall()
    return render_template(
        "public/home.html",
        stats=stats,
        recent_projects=recent_projects,
        announcements=announcements,
    )


@public_bp.route("/about")
def about():
    return render_template("public/about.html")


@public_bp.route("/projects")
def projects():
    db = get_db()
    search = request.args.get("search", "")
    state_id = request.args.get("state_id", "")
    department_id = request.args.get("department_id", "")
    scheme_id = request.args.get("scheme_id", "")
    status = request.args.get("status", "")
    origin = request.args.get("origin", "")
    sort = request.args.get("sort", "updated_desc")
    page = max(1, int(request.args.get("page", 1) or 1))
    per_page = Config.ITEMS_PER_PAGE

    rows, total = list_public_projects(
        db, search=search, state_id=state_id or None,
        department_id=department_id or None, scheme_id=scheme_id or None,
        status=status, origin=origin, sort=sort, page=page, per_page=per_page,
    )
    total_pages = max(1, math.ceil(total / per_page))

    states = db.execute("SELECT id, name FROM locations WHERE level = 'State/UT' ORDER BY name").fetchall()
    departments = db.execute("SELECT id, name FROM departments ORDER BY name").fetchall()
    schemes = db.execute("SELECT id, name FROM schemes WHERE is_published = 1 ORDER BY name").fetchall()

    return render_template(
        "public/projects.html",
        projects=rows,
        total=total,
        page=page,
        total_pages=total_pages,
        states=states,
        departments=departments,
        schemes=schemes,
        filters={
            "search": search, "state_id": state_id, "department_id": department_id,
            "scheme_id": scheme_id, "status": status, "origin": origin, "sort": sort,
        },
    )


@public_bp.route("/projects/<int:project_id>")
def project_detail(project_id):
    db = get_db()
    data = get_public_project_detail(db, project_id)
    if not data:
        abort(404)
    return render_template("public/project_detail.html", **data)


@public_bp.route("/schemes")
def schemes():
    db = get_db()
    department_id = request.args.get("department_id", "")
    search = request.args.get("search", "").strip()
    where = ["s.is_published = 1"]
    params = []
    if department_id:
        where.append("s.department_id = ?")
        params.append(int(department_id))
    if search:
        where.append("(s.name LIKE ? OR s.code LIKE ? OR s.description LIKE ?)")
        params.extend([f"%{search}%", f"%{search}%", f"%{search}%"])

    scheme_rows = db.execute(
        f"""SELECT s.*, d.name AS department_name,
                   COUNT(DISTINCT p.id) AS project_count,
                   COALESCE(SUM(f.allocated_amount), 0) AS total_allocated,
                   COALESCE(SUM(f.released_amount), 0) AS total_released,
                   COALESCE(SUM(f.expenditure_amount), 0) AS total_expenditure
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
    return render_template(
        "public/schemes.html",
        schemes=scheme_rows,
        departments=departments,
        selected_dept=department_id,
        search=search,
    )


@public_bp.route("/financials")
def financials():
    db = get_db()
    fy = request.args.get("financial_year", "")
    dept_id = request.args.get("department_id", "")
    scheme_id = request.args.get("scheme_id", "")
    state_id = request.args.get("state_id", "")

    records, by_year = get_financial_transparency_data(
        db, financial_year=fy, department_id=dept_id or None,
        scheme_id=scheme_id or None, state_id=state_id or None,
    )
    utilisation_pred = predict_fund_utilisation(db, scheme_id=int(scheme_id) if scheme_id else None)
    delay_pred = predict_project_delays(db)

    years = [r["financial_year"] for r in db.execute(
        "SELECT DISTINCT financial_year FROM financial_records WHERE is_published = 1 ORDER BY financial_year DESC"
    ).fetchall()]
    departments = db.execute("SELECT id, name FROM departments ORDER BY name").fetchall()
    schemes = db.execute("SELECT id, name FROM schemes WHERE is_published = 1 ORDER BY name").fetchall()
    states = db.execute("SELECT id, name FROM locations WHERE level = 'State/UT' ORDER BY name").fetchall()

    return render_template(
        "public/financials.html",
        records=records,
        by_year=[dict(r) for r in by_year],
        utilisation_pred=utilisation_pred,
        delay_pred=delay_pred,
        years=years,
        departments=departments,
        schemes=schemes,
        states=states,
        filters={"financial_year": fy, "department_id": dept_id, "scheme_id": scheme_id, "state_id": state_id},
    )


@public_bp.route("/geographical")
def geographical():
    db = get_db()
    state_id = request.args.get("state_id", "") or None
    district_id = request.args.get("district_id", "") or None
    block_city_id = request.args.get("block_city_id", "") or None
    local_body_id = request.args.get("local_body_id", "") or None
    department_id = request.args.get("department_id", "") or None
    scheme_id = request.args.get("scheme_id", "") or None

    state_summary, projects = get_geographical_hierarchy_summary(
        db, state_id, district_id, block_city_id, local_body_id, department_id, scheme_id
    )
    states = db.execute("SELECT id, name FROM locations WHERE level = 'State/UT' ORDER BY name").fetchall()
    districts = db.execute(
        "SELECT id, name FROM locations WHERE level = 'District' AND parent_id = ? ORDER BY name",
        (state_id,),
    ).fetchall() if state_id else []
    blocks = db.execute(
        "SELECT id, name FROM locations WHERE level = 'Block/City' AND parent_id = ? ORDER BY name",
        (district_id,),
    ).fetchall() if district_id else []
    local_bodies = db.execute(
        "SELECT id, name FROM locations WHERE level = 'Municipality/Panchayat' AND parent_id = ? ORDER BY name",
        (block_city_id,),
    ).fetchall() if block_city_id else []
    departments = db.execute("SELECT id, name FROM departments ORDER BY name").fetchall()
    schemes = db.execute("SELECT id, name FROM schemes WHERE is_published = 1 ORDER BY name").fetchall()

    return render_template(
        "public/geographical.html",
        state_summary=[dict(r) for r in state_summary],
        projects=projects,
        states=states,
        districts=districts,
        blocks=blocks,
        local_bodies=local_bodies,
        departments=departments,
        schemes=schemes,
        filters={
            "state_id": state_id or "", "district_id": district_id or "",
            "block_city_id": block_city_id or "", "local_body_id": local_body_id or "",
            "department_id": department_id or "", "scheme_id": scheme_id or "",
        },
    )


@public_bp.route("/terms")
def terms():
    return render_template("public/terms.html")


@public_bp.route("/privacy")
def privacy():
    return render_template("public/privacy.html")
