import os
from datetime import timedelta
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent


class Config:
    SECRET_KEY = os.environ.get("FIRST_RUPEE_SECRET_KEY", "first-rupee-dev-secret-change-in-prod-2026")
    DATABASE_PATH = str(BASE_DIR / "database" / "first_rupee.db")
    PRIVATE_UPLOAD_FOLDER = str(BASE_DIR / "private_uploads")
    ALLOWED_EXTENSIONS = {"pdf", "png", "jpg", "jpeg", "csv", "xlsx"}
    MAX_CONTENT_LENGTH = 16 * 1024 * 1024  # 16 MB max upload
    PERMANENT_SESSION_LIFETIME = timedelta(days=7)
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    ITEMS_PER_PAGE = 10
