def get_public_summary_stats(db) -> dict:
    """Return high-level counts for public pages and dashboards."""
    projects_count = db.execute("SELECT COUNT(*) FROM projects WHERE is_published = 1").fetchone()[0]
    schemes_count = db.execute("SELECT COUNT(*) FROM schemes WHERE is_published = 1").fetchone()[0]
    fin_count = db.execute("SELECT COUNT(*) FROM financial_records WHERE is_published = 1").fetchone()[0]
    states_count = db.execute(
        "SELECT COUNT(DISTINCT state_id) FROM projects WHERE is_published = 1"
    ).fetchone()[0]
    return {
        "total_projects": projects_count,
        "total_schemes": schemes_count,
        "total_financial_records": fin_count,
        "states_covered": states_count,
    }


def list_public_projects(db, search="", state_id=None, department_id=None, scheme_id=None,
                         status="", origin="", sort="updated_desc", page=1, per_page=10):
    """Query published projects with filters, sorting, and pagination."""
    base_where = ["p.is_published = 1"]
    params = []

    if search:
        q = f"%{search.strip()}%"
        base_where.append("(p.name LIKE ? OR p.project_code LIKE ? OR p.description LIKE ?)")
        params.extend([q, q, q])
    if state_id:
        base_where.append("p.state_id = ?")
        params.append(int(state_id))
    if department_id:
        base_where.append("p.department_id = ?")
        params.append(int(department_id))
    if scheme_id:
        base_where.append("p.scheme_id = ?")
        params.append(int(scheme_id))
    if status:
        base_where.append("p.status = ?")
        params.append(status)
    if origin:
        base_where.append("p.record_origin = ?")
        params.append(origin)

    where_sql = " AND ".join(base_where)
    sort_map = {
        "updated_desc": "p.updated_at DESC",
        "name_asc": "p.name ASC",
        "progress_desc": "p.progress_percent DESC",
        "start_desc": "p.start_date DESC",
    }
    order_sql = sort_map.get(sort, "p.updated_at DESC")

    total = db.execute(f"SELECT COUNT(*) FROM projects p WHERE {where_sql}", params).fetchone()[0]
    offset = (max(1, page) - 1) * per_page

    rows = db.execute(
        f"""SELECT p.*,
                   s.name AS scheme_name, s.code AS scheme_code,
                   d.name AS department_name,
                   st.name AS state_name,
                   dt.name AS district_name,
                   bc.name AS block_city_name,
                   lb.name AS local_body_name
            FROM projects p
            JOIN schemes s ON s.id = p.scheme_id
            JOIN departments d ON d.id = p.department_id
            JOIN locations st ON st.id = p.state_id
            LEFT JOIN locations dt ON dt.id = p.district_id
            LEFT JOIN locations bc ON bc.id = p.block_city_id
            LEFT JOIN locations lb ON lb.id = p.local_body_id
            WHERE {where_sql}
            ORDER BY {order_sql}
            LIMIT ? OFFSET ?""",
        params + [per_page, offset],
    ).fetchall()

    return rows, total


def get_public_project_detail(db, project_id: int):
    """Fetch complete details for a single published project."""
    project = db.execute(
        """SELECT p.*,
                  s.name AS scheme_name, s.code AS scheme_code, s.objective AS scheme_objective,
                  d.name AS department_name, d.code AS department_code,
                  st.name AS state_name,
                  dt.name AS district_name,
                  bc.name AS block_city_name,
                  lb.name AS local_body_name,
                  ds.name AS data_source_name, ds.source_type AS data_source_type,
                  ds.verification_status AS data_source_verification
           FROM projects p
           JOIN schemes s ON s.id = p.scheme_id
           JOIN departments d ON d.id = p.department_id
           JOIN locations st ON st.id = p.state_id
           LEFT JOIN locations dt ON dt.id = p.district_id
           LEFT JOIN locations bc ON bc.id = p.block_city_id
           LEFT JOIN locations lb ON lb.id = p.local_body_id
           LEFT JOIN data_sources ds ON ds.id = p.data_source_id
           WHERE p.id = ? AND p.is_published = 1""",
        (project_id,),
    ).fetchone()
    if not project:
        return None

    financials = db.execute(
        """SELECT f.*, ds.name AS source_name, ds.source_type
           FROM financial_records f
           LEFT JOIN data_sources ds ON ds.id = f.data_source_id
           WHERE f.project_id = ? AND f.is_published = 1
           ORDER BY f.financial_year DESC, f.reporting_period DESC""",
        (project_id,),
    ).fetchall()

    progress = db.execute(
        "SELECT * FROM project_progress WHERE project_id = ? ORDER BY recorded_date DESC, id DESC",
        (project_id,),
    ).fetchall()

    documents = db.execute(
        """SELECT id, original_filename, file_hash, file_size, document_type, uploaded_at
           FROM documents
           WHERE project_id = ? AND is_public = 1
           ORDER BY uploaded_at DESC""",
        (project_id,),
    ).fetchall()

    return {
        "project": project,
        "financials": financials,
        "progress": progress,
        "documents": documents,
    }


def get_financial_transparency_data(db, financial_year="", department_id=None, scheme_id=None, state_id=None):
    """
    Fetch financial records separately by category without conflating incompatible periods.
    """
    where = ["f.is_published = 1"]
    params = []
    if financial_year:
        where.append("f.financial_year = ?")
        params.append(financial_year)
    if department_id:
        where.append("f.department_id = ?")
        params.append(int(department_id))
    if scheme_id:
        where.append("f.scheme_id = ?")
        params.append(int(scheme_id))
    if state_id:
        where.append("f.state_id = ?")
        params.append(int(state_id))

    where_sql = " AND ".join(where)
    records = db.execute(
        f"""SELECT f.*,
                   p.name AS project_name, p.project_code,
                   s.name AS scheme_name,
                   d.name AS department_name,
                   st.name AS state_name,
                   ds.name AS source_name, ds.source_type
            FROM financial_records f
            LEFT JOIN projects p ON p.id = f.project_id
            JOIN schemes s ON s.id = f.scheme_id
            JOIN departments d ON d.id = f.department_id
            LEFT JOIN locations st ON st.id = f.state_id
            LEFT JOIN data_sources ds ON ds.id = f.data_source_id
            WHERE {where_sql}
            ORDER BY f.financial_year DESC, f.updated_at DESC""",
        params,
    ).fetchall()

    # Summarize by financial year (compatible period grouping)
    by_year = db.execute(
        f"""SELECT f.financial_year,
                   SUM(COALESCE(f.allocated_amount, 0)) AS total_allocated,
                   SUM(COALESCE(f.sanctioned_amount, 0)) AS total_sanctioned,
                   SUM(COALESCE(f.released_amount, 0)) AS total_released,
                   SUM(COALESCE(f.expenditure_amount, 0)) AS total_expenditure,
                   SUM(CASE WHEN f.unspent_calculable = 1 THEN COALESCE(f.unspent_balance, 0) ELSE 0 END) AS total_unspent_supported,
                   COUNT(*) AS record_count
            FROM financial_records f
            WHERE {where_sql}
            GROUP BY f.financial_year
            ORDER BY f.financial_year ASC""",
        params,
    ).fetchall()

    return records, by_year


def get_geographical_hierarchy_summary(db, state_id=None, district_id=None, block_city_id=None,
                                       local_body_id=None, department_id=None, scheme_id=None):
    """Return location-based project distribution and financial summaries."""
    state_summary = db.execute(
        """SELECT l.id, l.name,
                  COUNT(DISTINCT p.id) AS project_count,
                  SUM(COALESCE(f.allocated_amount, 0)) AS total_allocated,
                  SUM(COALESCE(f.released_amount, 0)) AS total_released,
                  SUM(COALESCE(f.expenditure_amount, 0)) AS total_expenditure
           FROM locations l
           LEFT JOIN projects p ON p.state_id = l.id AND p.is_published = 1
           LEFT JOIN financial_records f ON f.project_id = p.id AND f.is_published = 1
           WHERE l.level = 'State/UT'
           GROUP BY l.id
           HAVING project_count > 0
           ORDER BY project_count DESC, l.name ASC"""
    ).fetchall()

    where = ["p.is_published = 1"]
    params = []
    for col, val in [
        ("p.state_id", state_id),
        ("p.district_id", district_id),
        ("p.block_city_id", block_city_id),
        ("p.local_body_id", local_body_id),
        ("p.department_id", department_id),
        ("p.scheme_id", scheme_id),
    ]:
        if val:
            where.append(f"{col} = ?")
            params.append(int(val))

    projects = db.execute(
        f"""SELECT p.*, s.name AS scheme_name, d.name AS department_name,
                   st.name AS state_name, dt.name AS district_name,
                   bc.name AS block_city_name, lb.name AS local_body_name
            FROM projects p
            JOIN schemes s ON s.id = p.scheme_id
            JOIN departments d ON d.id = p.department_id
            JOIN locations st ON st.id = p.state_id
            LEFT JOIN locations dt ON dt.id = p.district_id
            LEFT JOIN locations bc ON bc.id = p.block_city_id
            LEFT JOIN locations lb ON lb.id = p.local_body_id
            WHERE {' AND '.join(where)}
            ORDER BY p.updated_at DESC""",
        params,
    ).fetchall()

    return state_summary, projects
