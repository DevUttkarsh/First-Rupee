import os
import secrets
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent


def _load_dotenv(env_path: Path) -> None:
    if not env_path.exists():
        return
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_load_dotenv(BASE_DIR / ".env")


class Config:
    APP_NAME = "FIRST RUPEE"
    APP_TAGLINE = "Every Rupee Accounted For."
    APP_DESCRIPTION = "AI-powered public financial intelligence and audit platform."

    ENV = os.environ.get("FIRST_RUPEE_ENV", "development").lower()
    DEMO_MODE = os.environ.get("FIRST_RUPEE_DEMO_MODE", "1") == "1"

    _env_secret = os.environ.get("FIRST_RUPEE_SECRET_KEY", "").strip()
    if _env_secret:
        SECRET_KEY = _env_secret
    elif ENV == "production":
        raise RuntimeError("FIRST_RUPEE_SECRET_KEY must be set in production.")
    else:
        # Stable per-process dev fallback (never hardcoded prod secret)
        SECRET_KEY = os.environ.setdefault("_FR_DEV_EPHEMERAL_KEY", secrets.token_hex(32))

    DATABASE_PATH = os.environ.get("FIRST_RUPEE_DB_PATH", str(BASE_DIR / "database" / "first_rupee.db"))
    PRIVATE_UPLOAD_FOLDER = str(BASE_DIR / "private_uploads")
    ALLOWED_EXTENSIONS = {"csv", "xlsx", "pdf", "png", "jpg", "jpeg"}
    MAX_UPLOAD_BYTES = 16 * 1024 * 1024  # 16 MB
    SESSION_COOKIE_NAME = "fr_session"
    SESSION_MAX_AGE = 7 * 24 * 3600
    ITEMS_PER_PAGE = 15

    # Configurable risk engine assumptions (prototype weights summing to 100)
    RISK_WEIGHTS = {
        "duplicate": 30,
        "ml_anomaly": 25,
        "budget_deviation": 20,
        "vendor_risk": 15,
        "approval_irregularity": 10,
    }
    # Potential transaction splitting threshold: 5,00,000 INR = 50,000,000 paise
    APPROVAL_THRESHOLD_PAISE = int(os.environ.get("FIRST_RUPEE_APPROVAL_THRESHOLD_PAISE", "50000000"))
    VENDOR_CONCENTRATION_WARN_PCT = float(os.environ.get("FIRST_RUPEE_VENDOR_CONC_PCT", "40.0"))
