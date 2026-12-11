from pathlib import Path
from flask import Blueprint, abort, g, jsonify, request, send_from_directory
from config import Config
from database.db import get_db

api_bp = Blueprint("api", __name__, url_prefix="/api")


@api_bp.route("/locations")
def get_child_locations():
    """Return child locations for cascading geographical dropdowns."""
    parent_id = request.args.get("parent_id", type=int)
    level = request.args.get("level", "")
    db = get_db()
    if parent_id:
        rows = db.execute(
            "SELECT id, name, level FROM locations WHERE parent_id = ? ORDER BY name",
            (parent_id,),
        ).fetchall()
    elif level:
        rows = db.execute(
            "SELECT id, name, level FROM locations WHERE level = ? ORDER BY name",
            (level,),
        ).fetchall()
    else:
        rows = []
    return jsonify([dict(r) for r in rows])


@api_bp.route("/schemes")
def get_schemes_by_dept():
    """Return published schemes filtered by department_id."""
    dept_id = request.args.get("department_id", type=int)
    db = get_db()
    if dept_id:
        rows = db.execute(
            "SELECT id, name, code FROM schemes WHERE department_id = ? AND is_published = 1 ORDER BY name",
            (dept_id,),
        ).fetchall()
    else:
        rows = db.execute(
            "SELECT id, name, code FROM schemes WHERE is_published = 1 ORDER BY name"
        ).fetchall()
    return jsonify([dict(r) for r in rows])


@api_bp.route("/documents/<int:doc_id>/download")
def download_document(doc_id):
    """
    Securely serve uploaded documents.
    - Publicly approved project documents (is_public = 1) are accessible.
    - Private submission documents are accessible ONLY to the owning User or an Admin.
    """
    db = get_db()
    doc = db.execute(
        """SELECT d.*, s.user_id AS submission_owner_id
           FROM documents d
           LEFT JOIN submissions s ON s.id = d.submission_id
           WHERE d.id = ?""",
        (doc_id,),
    ).fetchone()
    if not doc:
        abort(404)

    if not doc["is_public"]:
        if g.current_user is None:
            abort(403)
        is_admin = g.current_user["role"] == "Admin"
        is_owner = (doc["uploaded_by"] == g.current_user["id"]) or (doc["submission_owner_id"] == g.current_user["id"])
        if not (is_admin or is_owner):
            abort(403)

    upload_dir = Path(Config.PRIVATE_UPLOAD_FOLDER)
    file_path = upload_dir / doc["stored_filename"]
    if not file_path.exists():
        abort(404)

    return send_from_directory(
        str(upload_dir),
        doc["stored_filename"],
        as_attachment=True,
        download_name=doc["original_filename"],
    )
