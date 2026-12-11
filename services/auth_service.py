import sqlite3
from datetime import datetime, timezone
from services.security_service import (
    compute_audit_hash,
    hash_password,
    verify_password,
)


def log_audit(
    db: sqlite3.Connection,
    event_type: str,
    details: str,
    target_type: str | None = None,
    target_id: int | None = None,
    user_row=None,
    ip_address: str | None = None,
    commit: bool = True,
):
    """Record a tamper-evident SHA-256 chained audit log entry."""
    account_id = user_row["id"] if user_row else None
    username = user_row["username"] if user_row else None
    role = user_row["role"] if user_row else None
    created_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")

    prev_row = db.execute(
        "SELECT entry_hash FROM audit_logs ORDER BY id DESC LIMIT 1"
    ).fetchone()
    prev_hash = (prev_row["entry_hash"] if prev_row and prev_row["entry_hash"] else "GENESIS")
    entry_hash = compute_audit_hash(
        prev_hash, username or "", event_type, target_type or "", target_id, details, created_at
    )

    db.execute(
        """INSERT INTO audit_logs
           (account_id, account_username, account_role, event_type, target_type, target_id, details, ip_address, created_at, prev_hash, entry_hash)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (account_id, username, role, event_type, target_type, target_id, details, ip_address, created_at, prev_hash, entry_hash),
    )
    if commit:
        db.commit()


def verify_audit_chain(db: sqlite3.Connection) -> dict:
    """Verify SHA-256 chain integrity across all chained audit_logs entries."""
    rows = db.execute(
        "SELECT id, account_username, event_type, target_type, target_id, details, created_at, prev_hash, entry_hash FROM audit_logs WHERE entry_hash IS NOT NULL ORDER BY id ASC"
    ).fetchall()
    if not rows:
        return {"checked": 0, "valid": True, "broken_id": None}
    expected_prev = None
    for idx, r in enumerate(rows):
        if idx > 0 and r["prev_hash"] != expected_prev:
            return {"checked": len(rows), "valid": False, "broken_id": r["id"]}
        recomputed = compute_audit_hash(
            r["prev_hash"] or "GENESIS",
            r["account_username"] or "",
            r["event_type"],
            r["target_type"] or "",
            r["target_id"],
            r["details"],
            r["created_at"],
        )
        if recomputed != r["entry_hash"]:
            return {"checked": len(rows), "valid": False, "broken_id": r["id"]}
        expected_prev = r["entry_hash"]
    return {"checked": len(rows), "valid": True, "broken_id": None}


def authenticate_user(db: sqlite3.Connection, identifier: str, password: str):
    """Validate email or username and password against SQLite."""
    ident = (identifier or "").strip()
    if not ident or not password:
        return None, "Please enter both email/username and password."
    user = db.execute(
        "SELECT * FROM users WHERE lower(email) = lower(?) OR lower(username) = lower(?)",
        (ident, ident),
    ).fetchone()
    if user is None:
        return None, "Invalid email/username or password."
    if not user["is_active"]:
        return None, "This account has been restricted or deactivated. Contact an administrator."
    if not verify_password(user["password_hash"], password):
        return None, "Invalid email/username or password."
    return user, None


def register_normal_user(db: sqlite3.Connection, full_name: str, email: str, username: str, password: str):
    """Register a normal User (Officer) account. Never allows Admin role assignment."""
    existing_email = db.execute("SELECT id FROM users WHERE lower(email) = lower(?)", (email.strip(),)).fetchone()
    if existing_email:
        return None, "An account with this email address already exists."
    existing_user = db.execute("SELECT id FROM users WHERE lower(username) = lower(?)", (username.strip(),)).fetchone()
    if existing_user:
        return None, "This username is already taken."

    pw_hash = hash_password(password)
    cur = db.execute(
        """INSERT INTO users (full_name, username, email, password_hash, role, is_active, terms_accepted)
           VALUES (?, ?, ?, ?, 'User', 1, 1)""",
        (full_name.strip(), username.strip(), email.strip().lower(), pw_hash),
    )
    db.commit()
    new_user = db.execute("SELECT * FROM users WHERE id = ?", (cur.lastrowid,)).fetchone()
    log_audit(db, "ACCOUNT_CREATED", f"New Officer/User account registered: {new_user['username']}", "user", new_user["id"], new_user)
    return new_user, None
