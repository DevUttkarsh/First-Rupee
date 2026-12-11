import re
import secrets
from datetime import datetime, timedelta
from flask import Blueprint, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import generate_password_hash
from database.db import get_db
from services.auth_service import authenticate_user, log_audit, register_normal_user

auth_bp = Blueprint("auth", __name__)


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    if g.current_user is not None:
        return redirect(url_for("admin.dashboard") if g.current_user["role"] == "Admin" else url_for("user.dashboard"))

    if request.method == "POST":
        identifier = request.form.get("identifier", "").strip()
        password = request.form.get("password", "")
        remember = request.form.get("remember_me") == "on"

        if not identifier or not password:
            flash("Please enter both your email/username and password.", "danger")
            return render_template("auth/login.html", identifier=identifier)

        db = get_db()
        user, err = authenticate_user(db, identifier, password)
        if err:
            log_audit(db, "LOGIN_FAILED", f"Failed login attempt for '{identifier}': {err}")
            flash(err, "danger")
            return render_template("auth/login.html", identifier=identifier)

        session.clear()
        session["user_id"] = user["id"]
        session.permanent = remember
        log_audit(db, "LOGIN_SUCCESS", f"{user['role']} '{user['username']}' logged in.", "user", user["id"], user)

        next_url = request.args.get("next")
        if next_url and next_url.startswith("/"):
            return redirect(next_url)
        if user["role"] == "Admin":
            return redirect(url_for("admin.dashboard"))
        return redirect(url_for("user.dashboard"))

    return render_template("auth/login.html", identifier="")


@auth_bp.route("/register", methods=["GET", "POST"])
def register():
    if g.current_user is not None:
        return redirect(url_for("user.dashboard"))

    if request.method == "POST":
        full_name = request.form.get("full_name", "").strip()
        email = request.form.get("email", "").strip()
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")
        terms = request.form.get("terms_accepted") == "on"

        errors = []
        if len(full_name) < 2:
            errors.append("Full name must be at least 2 characters.")
        if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email):
            errors.append("Please enter a valid email address.")
        if not re.match(r"^[a-zA-Z0-9_.-]{3,30}$", username):
            errors.append("Username must be 3–30 characters (letters, numbers, _, ., -).")
        if len(password) < 8:
            errors.append("Password must be at least 8 characters long.")
        if password != confirm_password:
            errors.append("Passwords do not match.")
        if not terms:
            errors.append("You must accept the Terms of Service and Privacy Policy.")

        if errors:
            for e in errors:
                flash(e, "danger")
            return render_template("auth/register.html", full_name=full_name, email=email, username=username)

        db = get_db()
        user, err = register_normal_user(db, full_name, email, username, password)
        if err:
            flash(err, "danger")
            return render_template("auth/register.html", full_name=full_name, email=email, username=username)

        flash("Registration successful! Please log in with your credentials.", "success")
        return redirect(url_for("auth.login"))

    return render_template("auth/register.html", full_name="", email="", username="")


@auth_bp.route("/forgot-password", methods=["GET", "POST"])
def forgot_password():
    """Safe password recovery flow using a short-lived single-use reset token."""
    token_preview = None
    if request.method == "POST":
        action = request.form.get("action", "request")
        db = get_db()

        if action == "request":
            email = request.form.get("email", "").strip().lower()
            user = db.execute("SELECT * FROM users WHERE lower(email) = ?", (email,)).fetchone()
            if user:
                token = secrets.token_urlsafe(24)
                expiry = (datetime.utcnow() + timedelta(minutes=30)).isoformat()
                db.execute("UPDATE users SET reset_token = ?, reset_token_expiry = ? WHERE id = ?", (token, expiry, user["id"]))
                db.commit()
                log_audit(db, "PASSWORD_RESET_REQUESTED", f"Reset token issued for {user['username']}", "user", user["id"], user)
                token_preview = token
            flash("If an account matches that email, a time-limited reset token has been generated (shown below for local demo).", "info")
        elif action == "reset":
            token = request.form.get("token", "").strip()
            new_pw = request.form.get("new_password", "")
            confirm_pw = request.form.get("confirm_password", "")
            user = db.execute("SELECT * FROM users WHERE reset_token = ?", (token,)).fetchone()
            if not user or not user["reset_token_expiry"] or datetime.utcnow() > datetime.fromisoformat(user["reset_token_expiry"]):
                flash("Invalid or expired reset token.", "danger")
            elif len(new_pw) < 8 or new_pw != confirm_pw:
                flash("Password must be at least 8 characters and match confirmation.", "danger")
            else:
                db.execute(
                    "UPDATE users SET password_hash = ?, reset_token = NULL, reset_token_expiry = NULL, updated_at = datetime('now') WHERE id = ?",
                    (generate_password_hash(new_pw), user["id"]),
                )
                db.commit()
                log_audit(db, "PASSWORD_RESET_COMPLETED", f"Password reset via token for {user['username']}", "user", user["id"], user)
                flash("Password updated successfully. You may now log in.", "success")
                return redirect(url_for("auth.login"))

    return render_template("auth/forgot_password.html", token_preview=token_preview)


@auth_bp.route("/logout", methods=["POST", "GET"])
def logout():
    db = get_db()
    if g.current_user is not None:
        log_audit(db, "LOGOUT", f"Account '{g.current_user['username']}' logged out.", "user", g.current_user["id"], g.current_user)
    session.clear()
    flash("You have been logged out.", "info")
    return redirect(url_for("auth.login"))
