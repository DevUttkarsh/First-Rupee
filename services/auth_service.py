from functools import wraps
from flask import abort, flash, g, redirect, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash
from database.db import get_db


def log_audit(db, event_type: str, details: str, target_type: str = None, target_id: int = None, user_row=None):
    """Record an immutable audit log entry."""
    if user_row is None:
        user_row = getattr(g, "current_user", None)
    account_id = user_row["id"] if user_row else None
    username = user_row["username"] if user_row else None
    role = user_row["role"] if user_row else None
    ip_addr = request.remote_addr if request else None
    db.execute(
        """INSERT INTO audit_logs (account_id, account_username, account_role, event_type, target_type, target_id, details, ip_address)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (account_id, username, role, event_type, target_type, target_id, details, ip_addr),
    )
    db.commit()


def load_logged_in_user():
    """Load current user into flask.g from session."""
    user_id = session.get("user_id")
    if user_id is None:
        g.current_user = None
        return
    db = get_db()
    user = db.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    if user is None or not user["is_active"]:
        session.clear()
        g.current_user = None
    else:
        g.current_user = user


def login_required(view):
    """Ensure the request has an authenticated active account."""
    @wraps(view)
    def wrapped_view(*args, **kwargs):
        if g.current_user is None:
            flash("Please log in to access this page.", "warning")
            return redirect(url_for("auth.login", next=request.path))
        return view(*args, **kwargs)
    return wrapped_view


def role_required(required_role: str):
    """Enforce backend role authorization ('User' or 'Admin')."""
    def decorator(view):
        @wraps(view)
        def wrapped_view(*args, **kwargs):
            if g.current_user is None:
                flash("Authentication required.", "warning")
                return redirect(url_for("auth.login", next=request.path))
            if g.current_user["role"] != required_role:
                abort(403)
            return view(*args, **kwargs)
        return wrapped_view
    return decorator


def authenticate_user(db, identifier: str, password: str):
    """Validate email or username and password against SQLite."""
    ident = identifier.strip()
    user = db.execute(
        "SELECT * FROM users WHERE lower(email) = lower(?) OR lower(username) = lower(?)",
        (ident, ident),
    ).fetchone()
    if user is None:
        return None, "Invalid email/username or password."
    if not user["is_active"]:
        return None, "This account has been restricted or deactivated. Contact an administrator."
    if not check_password_hash(user["password_hash"], password):
        return None, "Invalid email/username or password."
    return user, None


def register_normal_user(db, full_name: str, email: str, username: str, password: str):
    """Register a normal User account. Never allows Admin role assignment."""
    existing_email = db.execute("SELECT id FROM users WHERE lower(email) = lower(?)", (email.strip(),)).fetchone()
    if existing_email:
        return None, "An account with this email address already exists."
    existing_user = db.execute("SELECT id FROM users WHERE lower(username) = lower(?)", (username.strip(),)).fetchone()
    if existing_user:
        return None, "This username is already taken."

    pw_hash = generate_password_hash(password)
    cur = db.execute(
        """INSERT INTO users (full_name, username, email, password_hash, role, is_active, terms_accepted)
           VALUES (?, ?, ?, ?, 'User', 1, 1)""",
        (full_name.strip(), username.strip(), email.strip().lower(), pw_hash),
    )
    db.commit()
    new_user = db.execute("SELECT * FROM users WHERE id = ?", (cur.lastrowid,)).fetchone()
    log_audit(db, "ACCOUNT_CREATED", f"New User account registered: {new_user['username']}", "user", new_user["id"], new_user)
    return new_user, None
