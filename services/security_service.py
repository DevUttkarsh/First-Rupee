import hashlib
import hmac
import secrets
import time
from collections import defaultdict
from pathlib import Path
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from werkzeug.security import check_password_hash, generate_password_hash
from config import Config

_serializer = URLSafeTimedSerializer(Config.SECRET_KEY, salt="first-rupee-session")

# In-memory sliding window login throttle: key -> list[timestamps]
_LOGIN_ATTEMPTS: dict[str, list[float]] = defaultdict(list)
_MAX_ATTEMPTS = 7
_WINDOW_SECONDS = 300


def hash_password(password: str) -> str:
    return generate_password_hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    return check_password_hash(password_hash, password)


def sign_session(payload: dict) -> str:
    return _serializer.dumps(payload)


def unsign_session(token: str) -> dict | None:
    if not token:
        return None
    try:
        data = _serializer.loads(token, max_age=Config.SESSION_MAX_AGE)
        return data if isinstance(data, dict) else None
    except (BadSignature, SignatureExpired):
        return None


def make_csrf_token(session_id: str) -> str:
    msg = session_id.encode("utf-8")
    key = Config.SECRET_KEY.encode("utf-8")
    return hmac.new(key, msg, hashlib.sha256).hexdigest()


def verify_csrf_token(session_id: str, provided_token: str | None) -> bool:
    if not session_id or not provided_token:
        return False
    expected = make_csrf_token(session_id)
    return hmac.compare_digest(expected, provided_token.strip())


def new_session_nonce() -> str:
    return secrets.token_urlsafe(24)


def check_login_rate_limit(key: str) -> tuple[bool, int]:
    """Return (allowed, retry_after_seconds)."""
    now = time.monotonic()
    recent = [t for t in _LOGIN_ATTEMPTS[key] if now - t < _WINDOW_SECONDS]
    _LOGIN_ATTEMPTS[key] = recent
    if len(recent) >= _MAX_ATTEMPTS:
        retry = int(_WINDOW_SECONDS - (now - recent[0])) + 1
        return False, max(1, retry)
    return True, 0


def record_failed_login(key: str) -> None:
    _LOGIN_ATTEMPTS[key].append(time.monotonic())


def clear_login_attempts(key: str) -> None:
    _LOGIN_ATTEMPTS.pop(key, None)


def safe_resolve_upload(stored_filename: str) -> Path | None:
    """Prevent path traversal when serving uploaded documents."""
    if not stored_filename or "/" in stored_filename or "\\" in stored_filename or ".." in stored_filename:
        return None
    base = Path(Config.PRIVATE_UPLOAD_FOLDER).resolve()
    candidate = (base / stored_filename).resolve()
    if candidate.parent != base:
        return None
    return candidate


def compute_audit_hash(prev_hash: str, account_username: str, event_type: str, target_type: str, target_id, details: str, created_at: str) -> str:
    payload = f"{prev_hash}|{account_username or ''}|{event_type}|{target_type or ''}|{target_id or ''}|{details}|{created_at}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def format_paise_inr(paise: int | float | None) -> str:
    """Format integer paise as Indian Rupee currency (e.g. ₹1,23,456.00)."""
    if paise is None:
        return "₹0.00"
    try:
        total_paise = int(round(float(paise)))
    except (TypeError, ValueError):
        return "₹0.00"
    sign = "-" if total_paise < 0 else ""
    total_paise = abs(total_paise)
    rupees, rem_paise = divmod(total_paise, 100)
    whole = str(rupees)
    if len(whole) > 3:
        last3 = whole[-3:]
        rest = whole[:-3]
        groups = []
        while len(rest) > 2:
            groups.append(rest[-2:])
            rest = rest[:-2]
        if rest:
            groups.append(rest)
        formatted = ",".join(reversed(groups)) + "," + last3
    else:
        formatted = whole
    return f"{sign}₹{formatted}.{rem_paise:02d}"


def format_inr(amount) -> str:
    """Format a rupee float/Decimal in Indian numbering style."""
    if amount is None:
        return "Not Available"
    try:
        return format_paise_inr(round(float(amount) * 100))
    except (TypeError, ValueError):
        return "Not Available"
