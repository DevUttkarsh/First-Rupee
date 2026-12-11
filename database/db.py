import sqlite3
from contextlib import contextmanager
from pathlib import Path
from config import Config


def get_connection(db_path: str | None = None) -> sqlite3.Connection:
    """Create a SQLite connection configured with FK, WAL mode, and busy timeout."""
    target = db_path or Config.DATABASE_PATH
    Path(target).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(target, detect_types=sqlite3.PARSE_DECLTYPES, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA journal_mode = WAL;")
    conn.execute("PRAGMA busy_timeout = 5000;")
    return conn


@contextmanager
def db_session(db_path: str | None = None):
    """Context manager yielding a SQLite connection and closing it cleanly."""
    conn = get_connection(db_path)
    try:
        yield conn
    finally:
        conn.close()


def get_db_dep():
    """FastAPI dependency yielding a per-request SQLite connection."""
    conn = get_connection()
    try:
        yield conn
    finally:
        conn.close()


def init_db(db_path: str | None = None):
    """Initialize base tables from schema.sql and run idempotent migrations."""
    target = db_path or Config.DATABASE_PATH
    Path(target).parent.mkdir(parents=True, exist_ok=True)
    schema_path = Path(__file__).resolve().parent / "schema.sql"
    conn = get_connection(target)
    try:
        with open(schema_path, "r", encoding="utf-8") as f:
            conn.executescript(f.read())
        conn.commit()
    finally:
        conn.close()
