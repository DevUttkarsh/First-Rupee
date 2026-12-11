import re
import secrets
from datetime import datetime, timedelta, timezone
from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse
from routes.deps import (
    attach_session_cookie,
    check_csrf_or_403,
    get_request_context,
    redirect_with_flash,
    render,
    set_flash,
)
from services.auth_service import authenticate_user, log_audit, register_normal_user
from services.security_service import (
    check_login_rate_limit,
    clear_login_attempts,
    hash_password,
    new_session_nonce,
    record_failed_login,
)

router = APIRouter()


@router.get("/login")
def login_page(request: Request, next: str = "", ctx: dict = Depends(get_request_context)):
    if ctx["current_user"]:
        return RedirectResponse(url="/dashboard", status_code=303)
    return render(request, "auth/login.html", ctx, {"identifier": "", "next": next})


@router.post("/login")
def login_submit(
    request: Request,
    identifier: str = Form(""),
    password: str = Form(""),
    next: str = Form(""),
    csrf_token: str = Form(""),
    ctx: dict = Depends(get_request_context),
):
    check_csrf_or_403(ctx, csrf_token)
    db = ctx["db"]
    client_ip = request.client.host if request.client else "unknown"
    rate_key = f"{client_ip}:{identifier.strip().lower()}"

    allowed, retry = check_login_rate_limit(rate_key)
    if not allowed:
        log_audit(db, "LOGIN_THROTTLED", f"Login rate limit hit for '{identifier}' from {client_ip}.", ip_address=client_ip)
        return render(
            request,
            "auth/login.html",
            ctx,
            {"identifier": identifier, "next": next, "error": f"Too many failed attempts. Please retry after {retry}s."},
            status_code=429,
        )

    user, err = authenticate_user(db, identifier, password)
    if err:
        record_failed_login(rate_key)
        log_audit(db, "LOGIN_FAILED", f"Failed login attempt for '{identifier}': {err}", ip_address=client_ip)
        return render(
            request,
            "auth/login.html",
            ctx,
            {"identifier": identifier, "next": next, "error": err},
            status_code=401,
        )

    clear_login_attempts(rate_key)
    new_sess = {"nonce": new_session_nonce(), "user_id": user["id"]}
    log_audit(db, "LOGIN_SUCCESS", f"{user['role']} '{user['username']}' logged in.", "user", user["id"], user, ip_address=client_ip)

    target = "/dashboard"
    if next and next.startswith("/") and not next.startswith("//"):
        target = next

    return redirect_with_flash(target, f"Welcome back, {user['full_name']} ({user['role']}).", "success", new_sess)


@router.get("/register")
def register_page(request: Request, ctx: dict = Depends(get_request_context)):
    if ctx["current_user"]:
        return RedirectResponse(url="/dashboard", status_code=303)
    return render(request, "auth/register.html", ctx, {"full_name": "", "email": "", "username": ""})


@router.post("/register")
def register_submit(
    request: Request,
    full_name: str = Form(""),
    email: str = Form(""),
    username: str = Form(""),
    password: str = Form(""),
    confirm_password: str = Form(""),
    terms_accepted: str = Form(""),
    csrf_token: str = Form(""),
    ctx: dict = Depends(get_request_context),
):
    check_csrf_or_403(ctx, csrf_token)
    errors = []
    if len(full_name.strip()) < 2:
        errors.append("Full name must be at least 2 characters.")
    if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email.strip()):
        errors.append("Please enter a valid email address.")
    if not re.match(r"^[a-zA-Z0-9_.-]{3,30}$", username.strip()):
        errors.append("Username must be 3-30 characters (letters, numbers, _, ., -).")
    if len(password) < 8:
        errors.append("Password must be at least 8 characters.")
    if password != confirm_password:
        errors.append("Passwords do not match.")
    if terms_accepted != "on":
        errors.append("You must accept the platform terms and responsible-use policy.")

    if errors:
        return render(
            request,
            "auth/register.html",
            ctx,
            {"full_name": full_name, "email": email, "username": username, "error": " ".join(errors)},
            status_code=400,
        )

    user, err = register_normal_user(ctx["db"], full_name, email, username, password)
    if err:
        return render(
            request,
            "auth/register.html",
            ctx,
            {"full_name": full_name, "email": email, "username": username, "error": err},
            status_code=400,
        )

    return redirect_with_flash("/login", "Officer account created. Please sign in.", "success", ctx["session"])


@router.get("/forgot-password")
def forgot_password_page(request: Request, ctx: dict = Depends(get_request_context)):
    return render(request, "auth/forgot_password.html", ctx, {})


@router.post("/forgot-password")
def forgot_password_submit(
    request: Request,
    email: str = Form(""),
    csrf_token: str = Form(""),
    ctx: dict = Depends(get_request_context),
):
    """Secure password reset request: NEVER exposes raw reset tokens in the HTTP response."""
    check_csrf_or_403(ctx, csrf_token)
    db = ctx["db"]
    clean_email = email.strip().lower()
    user = db.execute("SELECT id, username FROM users WHERE lower(email) = ?", (clean_email,)).fetchone()
    if user:
        token = secrets.token_urlsafe(32)
        expiry = (datetime.now(timezone.utc) + timedelta(minutes=20)).isoformat()
        db.execute("UPDATE users SET reset_token = ?, reset_token_expiry = ? WHERE id = ?", (hash_password(token), expiry, user["id"]))
        db.commit()
        log_audit(db, "PASSWORD_RESET_REQUESTED", f"Password reset requested for {user['username']} (token stored hashed, never publicly exposed).", "user", user["id"], user)

    return redirect_with_flash(
        "/login",
        "If a matching account exists, an administrator-verified password reset request has been logged.",
        "info",
        ctx["session"],
    )


@router.post("/logout")
@router.get("/logout")
def logout(request: Request, ctx: dict = Depends(get_request_context)):
    db = ctx["db"]
    if ctx["current_user"]:
        log_audit(db, "LOGOUT", f"Account '{ctx['current_user']['username']}' signed out.", "user", ctx["current_user"]["id"], ctx["current_user"])
    resp = RedirectResponse(url="/login", status_code=303)
    set_flash(resp, "You have been signed out.", "info")
    attach_session_cookie(resp, {"nonce": new_session_nonce(), "user_id": None})
    return resp
