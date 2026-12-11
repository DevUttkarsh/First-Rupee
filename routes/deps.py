import json
import sqlite3
from pathlib import Path
from fastapi import Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates
from config import Config
from database.db import get_db_dep
from services.security_service import (
    format_inr,
    format_paise_inr,
    make_csrf_token,
    new_session_nonce,
    sign_session,
    unsign_session,
    verify_csrf_token,
)

BASE_DIR = Path(__file__).resolve().parent.parent
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))
templates.env.filters["inr"] = format_inr
templates.env.filters["paise"] = format_paise_inr


def _from_json(val):
    if not val:
        return {}
    try:
        return json.loads(val)
    except ValueError:
        return {}


templates.env.filters["from_json"] = _from_json


class AuthRedirectException(Exception):
    def __init__(self, location: str):
        self.location = location


def get_session_data(request: Request) -> dict:
    raw = request.cookies.get(Config.SESSION_COOKIE_NAME)
    data = unsign_session(raw) if raw else None
    if not data or not data.get("nonce"):
        return {"nonce": new_session_nonce(), "user_id": None, "is_new": True}
    return {**data, "is_new": False}


def attach_session_cookie(response, session_data: dict):
    token = sign_session({"nonce": session_data["nonce"], "user_id": session_data.get("user_id")})
    response.set_cookie(
        key=Config.SESSION_COOKIE_NAME,
        value=token,
        max_age=Config.SESSION_MAX_AGE,
        httponly=True,
        samesite="lax",
    )
    return response


def set_flash(response, message: str, category: str = "info"):
    payload = sign_session({"msg": message, "cat": category})
    response.set_cookie("fr_flash", payload, max_age=60, httponly=True, samesite="lax")
    return response


def pop_flash(request: Request) -> dict | None:
    raw = request.cookies.get("fr_flash")
    if not raw:
        return None
    data = unsign_session(raw)
    return data if isinstance(data, dict) else None


def get_request_context(request: Request, db: sqlite3.Connection = Depends(get_db_dep)) -> dict:
    sess = get_session_data(request)
    user = None
    if sess.get("user_id"):
        row = db.execute("SELECT * FROM users WHERE id = ?", (sess["user_id"],)).fetchone()
        if row and row["is_active"]:
            user = dict(row)
        else:
            sess["user_id"] = None

    csrf_token = make_csrf_token(sess["nonce"])
    flash = pop_flash(request)

    open_alerts_count = 0
    if user:
        open_alerts_count = db.execute(
            "SELECT COUNT(*) FROM risk_alerts WHERE risk_level IN ('High', 'Critical') AND status IN ('New', 'Assigned', 'Under Review')"
        ).fetchone()[0]

    return {
        "request": request,
        "db": db,
        "session": sess,
        "current_user": user,
        "csrf_token": csrf_token,
        "flash": flash,
        "open_alerts_count": open_alerts_count,
        "app_name": Config.APP_NAME,
        "app_tagline": Config.APP_TAGLINE,
        "demo_mode": Config.DEMO_MODE,
    }


def render(request: Request, template_name: str, ctx: dict, extra: dict | None = None, status_code: int = 200):
    merged = {
        "request": request,
        "current_user": ctx.get("current_user"),
        "csrf_token": ctx.get("csrf_token"),
        "flash": ctx.get("flash"),
        "open_alerts_count": ctx.get("open_alerts_count", 0),
        "app_name": Config.APP_NAME,
        "app_tagline": Config.APP_TAGLINE,
        "demo_mode": Config.DEMO_MODE,
        "active_path": request.url.path,
    }
    if extra:
        merged.update(extra)
    resp = templates.TemplateResponse(request, template_name, merged, status_code=status_code)
    if ctx.get("flash"):
        resp.delete_cookie("fr_flash")
    if ctx["session"].get("is_new"):
        attach_session_cookie(resp, ctx["session"])
    return resp


def require_user(ctx: dict = Depends(get_request_context)) -> dict:
    if not ctx["current_user"]:
        raise AuthRedirectException(f"/login?next={ctx['request'].url.path}")
    return ctx


def require_admin(ctx: dict = Depends(require_user)) -> dict:
    if ctx["current_user"]["role"] != "Admin":
        raise HTTPException(status_code=403, detail="Administrator privileges required.")
    return ctx


def check_csrf_or_403(ctx: dict, token: str | None):
    if not verify_csrf_token(ctx["session"]["nonce"], token):
        raise HTTPException(status_code=403, detail="Invalid or missing CSRF security token.")


def redirect_with_flash(url: str, message: str, category: str = "info", session_data: dict | None = None):
    resp = RedirectResponse(url=url, status_code=303)
    set_flash(resp, message, category)
    if session_data:
        attach_session_cookie(resp, session_data)
    return resp
