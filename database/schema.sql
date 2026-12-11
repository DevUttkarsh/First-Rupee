PRAGMA foreign_keys = ON;

-- 1. Users (Only two roles: 'User' and 'Admin')
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    full_name TEXT NOT NULL,
    username TEXT NOT NULL UNIQUE,
    email TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('User', 'Admin')) DEFAULT 'User',
    is_active INTEGER NOT NULL DEFAULT 1,
    terms_accepted INTEGER NOT NULL DEFAULT 1,
    reset_token TEXT,
    reset_token_expiry TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_users_role ON users(role);
CREATE INDEX IF NOT EXISTS idx_users_email ON users(email);
CREATE INDEX IF NOT EXISTS idx_users_username ON users(username);

-- 2. Locations (Hierarchical: State/UT -> District -> Block/City -> Municipality/Panchayat)
CREATE TABLE IF NOT EXISTS locations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    level TEXT NOT NULL CHECK (level IN ('State/UT', 'District', 'Block/City', 'Municipality/Panchayat')),
    name TEXT NOT NULL,
    code TEXT,
    parent_id INTEGER REFERENCES locations(id) ON DELETE RESTRICT,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE(level, name, parent_id)
);

CREATE INDEX IF NOT EXISTS idx_locations_level ON locations(level);
CREATE INDEX IF NOT EXISTS idx_locations_parent ON locations(parent_id);

-- 3. Departments
CREATE TABLE IF NOT EXISTS departments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    code TEXT NOT NULL UNIQUE,
    description TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- 4. Schemes
CREATE TABLE IF NOT EXISTS schemes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    code TEXT NOT NULL UNIQUE,
    department_id INTEGER NOT NULL REFERENCES departments(id) ON DELETE RESTRICT,
    description TEXT,
    objective TEXT,
    launch_year INTEGER,
    is_published INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_schemes_dept ON schemes(department_id);

-- 5. Data Sources
CREATE TABLE IF NOT EXISTS data_sources (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    source_type TEXT NOT NULL CHECK (source_type IN (
        'Official Government Portal',
        'Official Government Document',
        'Government API',
        'User-Submitted Document',
        'Manually Imported Dataset',
        'Demo Data'
    )),
    url_or_reference TEXT,
    verification_status TEXT NOT NULL CHECK (verification_status IN (
        'Officially Verified', 'Pending Verification', 'Unverified', 'Demo Sample'
    )) DEFAULT 'Pending Verification',
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- 6. Projects (Publicly visible only when is_published = 1)
CREATE TABLE IF NOT EXISTS projects (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_code TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    scheme_id INTEGER NOT NULL REFERENCES schemes(id) ON DELETE RESTRICT,
    department_id INTEGER NOT NULL REFERENCES departments(id) ON DELETE RESTRICT,
    state_id INTEGER NOT NULL REFERENCES locations(id) ON DELETE RESTRICT,
    district_id INTEGER REFERENCES locations(id) ON DELETE RESTRICT,
    block_city_id INTEGER REFERENCES locations(id) ON DELETE RESTRICT,
    local_body_id INTEGER REFERENCES locations(id) ON DELETE RESTRICT,
    description TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('Planned', 'In Progress', 'Completed', 'Delayed', 'On Hold')) DEFAULT 'In Progress',
    start_date TEXT,
    expected_completion_date TEXT,
    actual_completion_date TEXT,
    progress_percent REAL NOT NULL DEFAULT 0.0 CHECK (progress_percent >= 0 AND progress_percent <= 100),
    data_source_id INTEGER REFERENCES data_sources(id) ON DELETE SET NULL,
    record_origin TEXT NOT NULL CHECK (record_origin IN (
        'Officially Sourced', 'User-Submitted (Approved)', 'Manually Imported', 'Demo Data'
    )) DEFAULT 'Officially Sourced',
    verification_status TEXT NOT NULL CHECK (verification_status IN (
        'Verified', 'Partially Verified', 'Pending Examination', 'Demo'
    )) DEFAULT 'Verified',
    is_published INTEGER NOT NULL DEFAULT 1,
    created_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_projects_scheme ON projects(scheme_id);
CREATE INDEX IF NOT EXISTS idx_projects_dept ON projects(department_id);
CREATE INDEX IF NOT EXISTS idx_projects_state ON projects(state_id);
CREATE INDEX IF NOT EXISTS idx_projects_published ON projects(is_published);
CREATE INDEX IF NOT EXISTS idx_projects_status ON projects(status);

-- 7. Project Progress History
CREATE TABLE IF NOT EXISTS project_progress (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    milestone_title TEXT NOT NULL,
    progress_percent REAL NOT NULL CHECK (progress_percent >= 0 AND progress_percent <= 100),
    notes TEXT,
    recorded_date TEXT NOT NULL,
    recorded_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- 8. Financial Records (Never conflate Allocated, Sanctioned, Released, Expenditure, Unspent Balance)
CREATE TABLE IF NOT EXISTS financial_records (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER REFERENCES projects(id) ON DELETE CASCADE,
    scheme_id INTEGER NOT NULL REFERENCES schemes(id) ON DELETE RESTRICT,
    department_id INTEGER NOT NULL REFERENCES departments(id) ON DELETE RESTRICT,
    state_id INTEGER REFERENCES locations(id) ON DELETE RESTRICT,
    financial_year TEXT NOT NULL,
    reporting_period TEXT NOT NULL,
    allocated_amount REAL,
    sanctioned_amount REAL,
    released_amount REAL,
    expenditure_amount REAL,
    unspent_balance REAL,
    unspent_calculable INTEGER NOT NULL DEFAULT 0,
    data_source_id INTEGER REFERENCES data_sources(id) ON DELETE SET NULL,
    source_reference TEXT,
    record_origin TEXT NOT NULL CHECK (record_origin IN (
        'Officially Sourced', 'User-Submitted (Approved)', 'Manually Imported', 'Demo Data'
    )) DEFAULT 'Officially Sourced',
    verification_status TEXT NOT NULL CHECK (verification_status IN (
        'Verified', 'Under Examination', 'Discrepancy Flagged', 'Demo'
    )) DEFAULT 'Verified',
    is_published INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_fin_project ON financial_records(project_id);
CREATE INDEX IF NOT EXISTS idx_fin_fy ON financial_records(financial_year);
CREATE INDEX IF NOT EXISTS idx_fin_period ON financial_records(reporting_period);

-- 9. Submissions (User-submitted project & financial records)
CREATE TABLE IF NOT EXISTS submissions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    project_id INTEGER REFERENCES projects(id) ON DELETE SET NULL,
    project_code TEXT NOT NULL,
    project_name TEXT NOT NULL,
    scheme_id INTEGER NOT NULL REFERENCES schemes(id) ON DELETE RESTRICT,
    department_id INTEGER NOT NULL REFERENCES departments(id) ON DELETE RESTRICT,
    state_id INTEGER NOT NULL REFERENCES locations(id) ON DELETE RESTRICT,
    district_id INTEGER REFERENCES locations(id) ON DELETE RESTRICT,
    block_city_id INTEGER REFERENCES locations(id) ON DELETE RESTRICT,
    local_body_id INTEGER REFERENCES locations(id) ON DELETE RESTRICT,
    project_status TEXT NOT NULL CHECK (project_status IN ('Planned', 'In Progress', 'Completed', 'Delayed', 'On Hold')),
    start_date TEXT NOT NULL,
    expected_completion_date TEXT NOT NULL,
    actual_completion_date TEXT,
    description TEXT NOT NULL,
    financial_year TEXT NOT NULL,
    reporting_period TEXT NOT NULL,
    allocated_amount REAL,
    sanctioned_amount REAL,
    released_amount REAL,
    expenditure_amount REAL,
    unspent_balance REAL,
    source_reference TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN (
        'Draft', 'Submitted', 'Under Review', 'Correction Requested', 'Approved', 'Rejected'
    )) DEFAULT 'Draft',
    admin_notes TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_submissions_user ON submissions(user_id);
CREATE INDEX IF NOT EXISTS idx_submissions_status ON submissions(status);

-- 10. Documents (Unified metadata for both submission documents & official project documents)
CREATE TABLE IF NOT EXISTS documents (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    original_filename TEXT NOT NULL,
    stored_filename TEXT NOT NULL UNIQUE,
    file_hash TEXT NOT NULL,
    file_size INTEGER NOT NULL,
    mime_type TEXT,
    document_type TEXT NOT NULL DEFAULT 'Supporting Evidence',
    uploaded_by INTEGER NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    submission_id INTEGER REFERENCES submissions(id) ON DELETE CASCADE,
    project_id INTEGER REFERENCES projects(id) ON DELETE CASCADE,
    is_public INTEGER NOT NULL DEFAULT 0,
    uploaded_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_documents_submission ON documents(submission_id);
CREATE INDEX IF NOT EXISTS idx_documents_project ON documents(project_id);
CREATE INDEX IF NOT EXISTS idx_documents_hash ON documents(file_hash);

-- 11. Datasets (Manually imported CSV/batch datasets)
CREATE TABLE IF NOT EXISTS datasets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    description TEXT,
    data_source_id INTEGER REFERENCES data_sources(id) ON DELETE SET NULL,
    document_id INTEGER REFERENCES documents(id) ON DELETE SET NULL,
    row_count INTEGER NOT NULL DEFAULT 0,
    completeness_score REAL,
    status TEXT NOT NULL CHECK (status IN ('Imported', 'Validated', 'Flagged')) DEFAULT 'Imported',
    imported_by INTEGER NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- 12. Validation Results (Layer 3, 4, 5 checks)
CREATE TABLE IF NOT EXISTS validation_results (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    target_type TEXT NOT NULL CHECK (target_type IN ('submission', 'financial_record', 'dataset', 'project')),
    target_id INTEGER NOT NULL,
    layer TEXT NOT NULL CHECK (layer IN (
        'Layer 1: Source Verification',
        'Layer 2: File Integrity',
        'Layer 3: Structural Validation',
        'Layer 4: Financial Rule Validation',
        'Layer 5: Cross-Source Verification'
    )),
    check_name TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('Pass', 'Warning', 'Fail', 'Not Applicable')),
    details TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_val_target ON validation_results(target_type, target_id);

-- 13. ML Alerts (Never automatically declare fraud or corruption)
CREATE TABLE IF NOT EXISTS ml_alerts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    target_type TEXT NOT NULL CHECK (target_type IN ('submission', 'financial_record', 'project')),
    target_id INTEGER NOT NULL,
    algorithm TEXT NOT NULL,
    anomaly_category TEXT NOT NULL,
    severity TEXT NOT NULL CHECK (severity IN ('Low', 'Medium', 'High')),
    detection_reason TEXT NOT NULL,
    supporting_values TEXT NOT NULL,
    input_summary TEXT NOT NULL,
    limitations TEXT NOT NULL,
    review_status TEXT NOT NULL CHECK (review_status IN ('Pending Review', 'Examined - Cleared', 'Examined - Escalated', 'Dismissed')) DEFAULT 'Pending Review',
    admin_decision TEXT,
    reviewed_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    reviewed_at TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_ml_target ON ml_alerts(target_type, target_id);
CREATE INDEX IF NOT EXISTS idx_ml_status ON ml_alerts(review_status);

-- 14. Submission Reviews (Preserves full review history)
CREATE TABLE IF NOT EXISTS submission_reviews (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    submission_id INTEGER NOT NULL REFERENCES submissions(id) ON DELETE CASCADE,
    admin_id INTEGER NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    previous_status TEXT NOT NULL,
    new_status TEXT NOT NULL,
    action TEXT NOT NULL,
    reason TEXT,
    internal_notes TEXT,
    reviewed_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_reviews_sub ON submission_reviews(submission_id);

-- 15. Feedback and Reporting
CREATE TABLE IF NOT EXISTS feedback (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    category TEXT NOT NULL CHECK (category IN (
        'General Feedback',
        'Project-Related Concern',
        'Missing Information Report',
        'Data Inconsistency Report',
        'Suggestion'
    )),
    project_id INTEGER REFERENCES projects(id) ON DELETE SET NULL,
    description TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('Open', 'Under Review', 'Resolved', 'Closed')) DEFAULT 'Open',
    admin_response TEXT,
    responded_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    responded_at TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- 16. Announcements
CREATE TABLE IF NOT EXISTS announcements (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    content TEXT NOT NULL,
    published_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- 17. Audit Logs
CREATE TABLE IF NOT EXISTS audit_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    account_username TEXT,
    account_role TEXT,
    event_type TEXT NOT NULL,
    target_type TEXT,
    target_id INTEGER,
    details TEXT NOT NULL,
    ip_address TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_audit_event ON audit_logs(event_type);
CREATE INDEX IF NOT EXISTS idx_audit_account ON audit_logs(account_id);
CREATE INDEX IF NOT EXISTS idx_audit_created ON audit_logs(created_at);
