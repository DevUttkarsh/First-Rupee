import sqlite3


MIGRATION_SQL = """
-- Vendors registry
CREATE TABLE IF NOT EXISTS vendors (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    vendor_code TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    normalized_name TEXT NOT NULL,
    gstin_or_pan TEXT,
    category TEXT DEFAULT 'General Contractor',
    is_synthetic INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_vendors_norm ON vendors(normalized_name);

-- Invoices registry (values in integer paise)
CREATE TABLE IF NOT EXISTS invoices (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    invoice_number TEXT NOT NULL,
    normalized_invoice_number TEXT NOT NULL,
    vendor_id INTEGER NOT NULL REFERENCES vendors(id) ON DELETE RESTRICT,
    project_id INTEGER REFERENCES projects(id) ON DELETE SET NULL,
    department_id INTEGER REFERENCES departments(id) ON DELETE SET NULL,
    scheme_id INTEGER REFERENCES schemes(id) ON DELETE SET NULL,
    invoice_date TEXT NOT NULL,
    invoice_amount_paise INTEGER NOT NULL CHECK (invoice_amount_paise >= 0),
    approved_amount_paise INTEGER NOT NULL CHECK (approved_amount_paise >= 0),
    approval_reference TEXT,
    status TEXT NOT NULL CHECK (status IN ('Open', 'Partially Paid', 'Paid', 'Flagged', 'Overpaid')) DEFAULT 'Open',
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_invoices_norm ON invoices(normalized_invoice_number);
CREATE INDEX IF NOT EXISTS idx_invoices_vendor ON invoices(vendor_id);
CREATE INDEX IF NOT EXISTS idx_invoices_project ON invoices(project_id);

-- Import batches
CREATE TABLE IF NOT EXISTS import_batches (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    filename TEXT NOT NULL,
    file_hash TEXT NOT NULL UNIQUE,
    file_type TEXT NOT NULL,
    total_rows INTEGER NOT NULL DEFAULT 0,
    valid_rows INTEGER NOT NULL DEFAULT 0,
    invalid_rows INTEGER NOT NULL DEFAULT 0,
    duplicate_blocked_rows INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL CHECK (status IN ('Preview', 'Committed', 'Failed')) DEFAULT 'Committed',
    imported_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    summary_json TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_batches_hash ON import_batches(file_hash);

-- Import staging & validation errors (including blocked duplicate attempts for investigation)
CREATE TABLE IF NOT EXISTS import_staging_errors (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_id INTEGER NOT NULL REFERENCES import_batches(id) ON DELETE CASCADE,
    row_number INTEGER NOT NULL,
    raw_json TEXT NOT NULL,
    error_type TEXT NOT NULL,
    error_reason TEXT NOT NULL,
    is_duplicate_evidence INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_staging_batch ON import_staging_errors(batch_id);

-- Unified Financial Transactions (Integer paise for exact arithmetic)
CREATE TABLE IF NOT EXISTS financial_transactions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    transaction_id TEXT NOT NULL UNIQUE,
    payment_reference TEXT NOT NULL UNIQUE,
    invoice_id INTEGER REFERENCES invoices(id) ON DELETE SET NULL,
    invoice_number TEXT NOT NULL,
    normalized_invoice_number TEXT NOT NULL,
    vendor_id INTEGER NOT NULL REFERENCES vendors(id) ON DELETE RESTRICT,
    department_id INTEGER NOT NULL REFERENCES departments(id) ON DELETE RESTRICT,
    scheme_id INTEGER NOT NULL REFERENCES schemes(id) ON DELETE RESTRICT,
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    transaction_date TEXT NOT NULL,
    financial_year TEXT NOT NULL,
    invoice_amount_paise INTEGER NOT NULL CHECK (invoice_amount_paise >= 0),
    paid_amount_paise INTEGER NOT NULL CHECK (paid_amount_paise >= 0),
    approval_reference TEXT,
    expenditure_category TEXT NOT NULL DEFAULT 'Works',
    batch_id INTEGER REFERENCES import_batches(id) ON DELETE SET NULL,
    source_origin TEXT NOT NULL DEFAULT 'Synthetic Demo',
    risk_score INTEGER NOT NULL DEFAULT 0,
    risk_level TEXT NOT NULL CHECK (risk_level IN ('Low', 'Medium', 'High', 'Critical')) DEFAULT 'Low',
    is_partial_payment INTEGER NOT NULL DEFAULT 0,
    is_recurring_legitimate INTEGER NOT NULL DEFAULT 0,
    created_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_tx_txid ON financial_transactions(transaction_id);
CREATE INDEX IF NOT EXISTS idx_tx_payref ON financial_transactions(payment_reference);
CREATE INDEX IF NOT EXISTS idx_tx_inv ON financial_transactions(normalized_invoice_number);
CREATE INDEX IF NOT EXISTS idx_tx_vendor ON financial_transactions(vendor_id);
CREATE INDEX IF NOT EXISTS idx_tx_project ON financial_transactions(project_id);
CREATE INDEX IF NOT EXISTS idx_tx_dept ON financial_transactions(department_id);
CREATE INDEX IF NOT EXISTS idx_tx_date ON financial_transactions(transaction_date);
CREATE INDEX IF NOT EXISTS idx_tx_risk ON financial_transactions(risk_level, risk_score);

-- Payments ledger (1-to-1 committed payment record per unique payment reference)
CREATE TABLE IF NOT EXISTS payments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    transaction_pk INTEGER NOT NULL UNIQUE REFERENCES financial_transactions(id) ON DELETE CASCADE,
    payment_reference TEXT NOT NULL UNIQUE,
    invoice_id INTEGER REFERENCES invoices(id) ON DELETE SET NULL,
    vendor_id INTEGER NOT NULL REFERENCES vendors(id) ON DELETE RESTRICT,
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    payment_date TEXT NOT NULL,
    paid_amount_paise INTEGER NOT NULL CHECK (paid_amount_paise >= 0),
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_payments_ref ON payments(payment_reference);

-- Risk Alerts & Investigation Lifecycle (stable fingerprint prevents duplicates on rescan)
CREATE TABLE IF NOT EXISTS risk_alerts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    fingerprint TEXT NOT NULL UNIQUE,
    target_type TEXT NOT NULL CHECK (target_type IN ('transaction', 'project', 'batch', 'staging_duplicate')),
    target_id INTEGER NOT NULL,
    transaction_pk INTEGER REFERENCES financial_transactions(id) ON DELETE CASCADE,
    project_id INTEGER REFERENCES projects(id) ON DELETE SET NULL,
    department_id INTEGER REFERENCES departments(id) ON DELETE SET NULL,
    vendor_id INTEGER REFERENCES vendors(id) ON DELETE SET NULL,
    risk_score INTEGER NOT NULL CHECK (risk_score >= 0 AND risk_score <= 100),
    risk_level TEXT NOT NULL CHECK (risk_level IN ('Low', 'Medium', 'High', 'Critical')),
    duplicate_score INTEGER NOT NULL DEFAULT 0,
    ml_score INTEGER NOT NULL DEFAULT 0,
    budget_score INTEGER NOT NULL DEFAULT 0,
    vendor_score INTEGER NOT NULL DEFAULT 0,
    approval_score INTEGER NOT NULL DEFAULT 0,
    detection_method TEXT NOT NULL,
    anomaly_category TEXT NOT NULL,
    reasons_json TEXT NOT NULL,
    supporting_evidence_json TEXT NOT NULL,
    actual_value TEXT,
    benchmark_value TEXT,
    matched_refs_json TEXT NOT NULL DEFAULT '[]',
    recommended_action TEXT NOT NULL,
    exposure_paise INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL CHECK (status IN ('New', 'Assigned', 'Under Review', 'Resolved', 'Dismissed')) DEFAULT 'New',
    assigned_to INTEGER REFERENCES users(id) ON DELETE SET NULL,
    is_false_positive INTEGER NOT NULL DEFAULT 0,
    resolution_reason TEXT,
    detected_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_ralerts_status ON risk_alerts(status);
CREATE INDEX IF NOT EXISTS idx_ralerts_level ON risk_alerts(risk_level);
CREATE INDEX IF NOT EXISTS idx_ralerts_tx ON risk_alerts(transaction_pk);
CREATE INDEX IF NOT EXISTS idx_ralerts_proj ON risk_alerts(project_id);

-- Investigation Notes & History
CREATE TABLE IF NOT EXISTS investigation_notes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    alert_id INTEGER NOT NULL REFERENCES risk_alerts(id) ON DELETE CASCADE,
    author_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    author_username TEXT,
    action_type TEXT NOT NULL,
    previous_status TEXT,
    new_status TEXT,
    note TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_inv_notes_alert ON investigation_notes(alert_id);

-- Ground Truth Labels (strictly isolated for model evaluation only — NEVER read by detector)
CREATE TABLE IF NOT EXISTS ground_truth_labels (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    transaction_id TEXT NOT NULL UNIQUE,
    expected_flagged INTEGER NOT NULL CHECK (expected_flagged IN (0, 1)),
    anomaly_type TEXT NOT NULL,
    notes TEXT
);
"""


def _column_exists(conn: sqlite3.Connection, table: str, column: str) -> bool:
    cols = [r[1] for r in conn.execute(f"PRAGMA table_info([{table}])").fetchall()]
    return column in cols


def _ensure_auditor_role_in_users(conn: sqlite3.Connection) -> None:
    """Safely allow 'Auditor' alongside 'User' and 'Admin' in users table if old CHECK constraint exists."""
    row = conn.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='users'").fetchone()
    if not row or not row[0]:
        return
    if "'Auditor'" in row[0]:
        return
    conn.execute("PRAGMA foreign_keys = OFF;")
    try:
        conn.executescript(
            """
            CREATE TABLE users_new (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                full_name TEXT NOT NULL,
                username TEXT NOT NULL UNIQUE,
                email TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL CHECK (role IN ('User', 'Auditor', 'Admin')) DEFAULT 'User',
                is_active INTEGER NOT NULL DEFAULT 1,
                terms_accepted INTEGER NOT NULL DEFAULT 1,
                reset_token TEXT,
                reset_token_expiry TEXT,
                created_at TEXT NOT NULL DEFAULT (datetime('now')),
                updated_at TEXT NOT NULL DEFAULT (datetime('now'))
            );
            INSERT INTO users_new (id, full_name, username, email, password_hash, role, is_active, terms_accepted, reset_token, reset_token_expiry, created_at, updated_at)
            SELECT id, full_name, username, email, password_hash, role, is_active, terms_accepted, reset_token, reset_token_expiry, created_at, updated_at FROM users;
            DROP TABLE users;
            ALTER TABLE users_new RENAME TO users;
            CREATE INDEX IF NOT EXISTS idx_users_role ON users(role);
            CREATE INDEX IF NOT EXISTS idx_users_email ON users(email);
            CREATE INDEX IF NOT EXISTS idx_users_username ON users(username);
            """
        )
    finally:
        conn.execute("PRAGMA foreign_keys = ON;")


def run_migrations(conn: sqlite3.Connection) -> None:
    """Run idempotent schema migrations preserving all existing data."""
    _ensure_auditor_role_in_users(conn)
    conn.executescript(MIGRATION_SQL)

    # Add tamper-evident hash chain columns to audit_logs if missing
    if not _column_exists(conn, "audit_logs", "prev_hash"):
        conn.execute("ALTER TABLE audit_logs ADD COLUMN prev_hash TEXT;")
    if not _column_exists(conn, "audit_logs", "entry_hash"):
        conn.execute("ALTER TABLE audit_logs ADD COLUMN entry_hash TEXT;")

    # Add paise columns to financial_records for exact integer accounting alongside legacy REALs
    for col in ("allocated_paise", "sanctioned_paise", "released_paise", "expenditure_paise"):
        if not _column_exists(conn, "financial_records", col):
            conn.execute(f"ALTER TABLE financial_records ADD COLUMN {col} INTEGER;")

    # Backfill paise columns from legacy REAL rupee values where null
    conn.execute(
        """UPDATE financial_records
           SET allocated_paise = COALESCE(allocated_paise, CAST(ROUND(COALESCE(allocated_amount, 0) * 100) AS INTEGER)),
               sanctioned_paise = COALESCE(sanctioned_paise, CAST(ROUND(COALESCE(sanctioned_amount, 0) * 100) AS INTEGER)),
               released_paise = COALESCE(released_paise, CAST(ROUND(COALESCE(released_amount, 0) * 100) AS INTEGER)),
               expenditure_paise = COALESCE(expenditure_paise, CAST(ROUND(COALESCE(expenditure_amount, 0) * 100) AS INTEGER))
           WHERE allocated_paise IS NULL OR sanctioned_paise IS NULL OR released_paise IS NULL OR expenditure_paise IS NULL"""
    )

    # Correct misleading 'Officially Verified' / 'Verified' labels on demo/synthetic data
    conn.execute(
        """UPDATE projects
           SET record_origin = 'Demo Data', verification_status = 'Demo'
           WHERE record_origin = 'Officially Sourced' AND verification_status = 'Verified'"""
    )
    conn.execute(
        """UPDATE financial_records
           SET record_origin = 'Demo Data', verification_status = 'Demo'
           WHERE record_origin = 'Officially Sourced' AND verification_status = 'Verified'"""
    )
    conn.execute(
        """UPDATE data_sources
           SET verification_status = 'Demo Sample'
           WHERE verification_status = 'Officially Verified'"""
    )
    conn.commit()
