import io
import os
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import app
from config import Config
from database.db import db_session, init_db
from database.migrations import run_migrations
from database.seed import seed_database
from services.import_service import build_challenge_csv_bytes, build_challenge_xlsx_bytes
from services.synthetic_seed import ensure_synthetic_demo_data


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    tmp_db = tmp_path_factory.mktemp("db") / "test_first_rupee.db"
    Config.DATABASE_PATH = str(tmp_db)
    init_db(str(tmp_db))
    with db_session(str(tmp_db)) as db:
        seed_database(db)
        run_migrations(db)
        ensure_synthetic_demo_data(db)
    with TestClient(app) as c:
        yield c


def _extract_csrf(html: str) -> str:
    import re
    m = re.search(r'name="csrf_token"\s+value="([^"]+)"', html)
    assert m, "CSRF token missing from HTML form"
    return m.group(1)


def _login(client: TestClient, username: str, password: str):
    r = client.get("/login")
    assert r.status_code == 200
    csrf = _extract_csrf(r.text)
    resp = client.post(
        "/login",
        data={"identifier": username, "password": password, "csrf_token": csrf},
        follow_redirects=False,
    )
    assert resp.status_code == 303
    return resp


def test_01_public_portal_and_health(client: TestClient):
    r = client.get("/")
    assert r.status_code == 200
    assert "FIRST RUPEE" in r.text
    assert "SYNTHETIC" in r.text
    assert client.get("/projects").status_code == 200
    assert client.get("/schemes").status_code == 200
    assert client.get("/financials").status_code == 200
    assert client.get("/about").status_code == 200
    h = client.get("/api/health").json()
    assert h["status"] == "ok"
    assert h["transactions"] >= 200


def test_02_unauthorized_access_blocked(client: TestClient):
    r = client.get("/dashboard", follow_redirects=False)
    assert r.status_code == 303
    assert "/login" in r.headers["location"]
    r_api = client.get("/api/dashboard/metrics", follow_redirects=False)
    assert r_api.status_code == 303


def test_03_auditor_login_and_admin_rbac(client: TestClient):
    _login(client, "auditor_fr", "Auditor@2026")
    assert client.get("/dashboard").status_code == 200
    assert client.get("/alerts").status_code == 200
    # Auditor must NOT access Admin-only routes
    assert client.get("/users").status_code == 403
    assert client.get("/audit-logs").status_code == 403
    assert client.get("/projects-admin").status_code == 403


def test_04_admin_login_dashboard_and_api(client: TestClient):
    _login(client, "admin_fr", "Admin@2026")
    dash = client.get("/dashboard")
    assert dash.status_code == 200
    assert "Financial Intelligence Dashboard" in dash.text
    metrics = client.get("/api/dashboard/metrics").json()
    assert metrics["total_sanctioned_paise"] > 0
    assert metrics["total_transactions"] >= 230
    assert metrics["high_critical_alerts"] > 0


def test_05_invalid_file_rejected(client: TestClient):
    _login(client, "admin_fr", "Admin@2026")
    imp_page = client.get("/import")
    csrf = _extract_csrf(imp_page.text)
    resp = client.post(
        "/import/preview",
        data={"csrf_token": csrf},
        files={"dataset_file": ("bad.exe", b"MZ-invalid", "application/octet-stream")},
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert "Invalid file type" in resp.text


def test_06_csv_import_duplicate_blocking_and_risk_scan(client: TestClient):
    _login(client, "admin_fr", "Admin@2026")
    csv_bytes = build_challenge_csv_bytes()
    imp_page = client.get("/import")
    csrf = _extract_csrf(imp_page.text)

    prev = client.post(
        "/import/preview",
        data={"csrf_token": csrf},
        files={"dataset_file": ("challenge.csv", csv_bytes, "text/csv")},
    )
    assert prev.status_code == 200
    assert "Validation Preview" in prev.text
    assert "Duplicate Blocked" in prev.text

    import re
    m = re.search(r'name="file_hash"\s+value="([a-f0-9]+)"', prev.text)
    assert m, "file_hash missing in preview"
    file_hash = m.group(1)

    commit = client.post(
        "/import/commit",
        data={"csrf_token": _extract_csrf(prev.text), "file_hash": file_hash},
        follow_redirects=True,
    )
    assert commit.status_code == 200
    assert "Import committed!" in commit.text
    # Check newly flagged challenge transactions appear
    alerts_html = client.get("/alerts").text
    assert "TX-CHAL-9002" in alerts_html or "TX-CHAL-9003" in alerts_html
    assert "TX-CHAL-9004" in alerts_html


def test_07_xlsx_import_validation(client: TestClient):
    _login(client, "admin_fr", "Admin@2026")
    # Build a unique XLSX with 1 valid normal row so its SHA-256 differs from CSV
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append([
        "transaction_id", "invoice_number", "payment_reference", "vendor_code", "vendor_name",
        "department", "scheme", "project", "transaction_date", "invoice_amount", "paid_amount",
        "approval_reference", "expenditure_category"
    ])
    ws.append([
        "TX-XLSX-7701", "INV-XLSX-7701", "PAY-XLSX-7701", "VND-SYN-001", "Sahyadri Civic Infra Pvt Ltd",
        "MORD", "PMGSY", "FR-MH-2024-001", "2026-03-11", "110000.00", "110000.00",
        "APR-XLSX-7701", "Civil Works"
    ])
    buf = io.BytesIO()
    wb.save(buf)

    imp_page = client.get("/import")
    csrf = _extract_csrf(imp_page.text)
    prev = client.post(
        "/import/preview",
        data={"csrf_token": csrf},
        files={"dataset_file": ("test_import.xlsx", buf.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert prev.status_code == 200
    import re
    fhash = re.search(r'name="file_hash"\s+value="([a-f0-9]+)"', prev.text).group(1)
    commit = client.post(
        "/import/commit",
        data={"csrf_token": _extract_csrf(prev.text), "file_hash": fhash},
        follow_redirects=True,
    )
    assert commit.status_code == 200
    assert "Import committed!" in commit.text


def test_08_investigation_lifecycle_assign_note_resolve(client: TestClient):
    _login(client, "admin_fr", "Admin@2026")
    with db_session(Config.DATABASE_PATH) as db:
        alert_id = db.execute("SELECT id FROM risk_alerts ORDER BY risk_score DESC LIMIT 1").fetchone()[0]
        aud_id = db.execute("SELECT id FROM users WHERE username = 'auditor_fr'").fetchone()[0]

    page = client.get(f"/alerts/{alert_id}")
    assert page.status_code == 200
    csrf = _extract_csrf(page.text)

    r1 = client.post(f"/alerts/{alert_id}/assign", data={"csrf_token": csrf, "assignee_id": aud_id, "note": "Smoke test assign"}, follow_redirects=True)
    assert r1.status_code == 200
    assert "Assigned" in r1.text

    r2 = client.post(f"/alerts/{alert_id}/note", data={"csrf_token": _extract_csrf(r1.text), "note": "Verified voucher mismatch with department."}, follow_redirects=True)
    assert r2.status_code == 200
    assert "Under Review" in r2.text

    r3 = client.post(
        f"/alerts/{alert_id}/status",
        data={"csrf_token": _extract_csrf(r2.text), "new_status": "Resolved", "reason": "Confirmed discrepancy and escalated recovery order."},
        follow_redirects=True,
    )
    assert r3.status_code == 200
    assert "Resolved" in r3.text


def test_09_exports_audit_chain_and_assets(client: TestClient):
    _login(client, "admin_fr", "Admin@2026")
    assert client.get("/static/images/logo.svg").status_code == 200
    assert client.get("/static/css/app.css").status_code == 200
    assert client.get("/static/js/app.js").status_code == 200

    c1 = client.get("/reports/export/transactions-csv")
    assert c1.status_code == 200 and "TX-XLSX-7701" in c1.text
    c2 = client.get("/reports/export/alerts-csv")
    assert c2.status_code == 200 and "DISCLAIMER" in c2.text
    c3 = client.get("/reports/export/investigations-csv")
    assert c3.status_code == 200
    x1 = client.get("/reports/export/audit-xlsx")
    assert x1.status_code == 200 and len(x1.content) > 1000
    assert client.get("/import/sample/csv").status_code == 200
    assert client.get("/import/sample/xlsx").status_code == 200

    audit_page = client.get("/audit-logs")
    assert audit_page.status_code == 200
    assert "SHA-256 Chain Verified" in audit_page.text
    assert client.get("/reports").status_code == 200
    assert client.get("/vendors").status_code == 200
    assert client.get("/budgets").status_code == 200


def test_10_sample_datasets_zip_and_docx_pptx_exports(client: TestClient):
    _login(client, "admin_fr", "Admin@2026")
    # Verify sample_datasets folder & zip download
    sample_dir = Path(__file__).resolve().parent.parent / "sample_datasets"
    expected_files = [
        "normal_transactions.csv",
        "duplicate_invoices.csv",
        "duplicate_payments.xlsx",
        "budget_overrun.csv",
        "unauthorized_payments.csv",
        "inflated_invoices.xlsx",
        "project_progress_mismatch.csv",
        "mixed_financial_records.xlsx",
        "complete_demo_dataset.xlsx",
        "EXPECTED_RESULTS.md",
        "README.md",
    ]
    for fn in expected_files:
        assert (sample_dir / fn).exists(), f"Missing sample file: {fn}"

    z_resp = client.get("/import/sample/zip")
    assert z_resp.status_code == 200
    import zipfile
    with zipfile.ZipFile(io.BytesIO(z_resp.content)) as zf:
        names = zf.namelist()
        for fn in expected_files:
            assert f"sample_datasets/{fn}" in names

    # Upload complete_demo_dataset.xlsx -> preview -> commit -> lands on batch analysis page
    demo_bytes = (sample_dir / "complete_demo_dataset.xlsx").read_bytes()
    imp_page = client.get("/import")
    csrf = _extract_csrf(imp_page.text)
    prev = client.post(
        "/import/preview",
        data={"csrf_token": csrf},
        files={"dataset_file": ("complete_demo_dataset.xlsx", demo_bytes, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert prev.status_code == 200
    import re
    fhash = re.search(r'name="file_hash"\s+value="([a-f0-9]+)"', prev.text).group(1)
    commit = client.post(
        "/import/commit",
        data={"csrf_token": _extract_csrf(prev.text), "file_hash": fhash},
        follow_redirects=True,
    )
    assert commit.status_code == 200
    assert "Automated Financial Risk Analysis Result" in commit.text
    assert "complete_demo_dataset.xlsx" in commit.text

    m_bid = re.search(r"/reports/export/docx\?batch_id=(\d+)", commit.text)
    assert m_bid, "Batch DOCX export link missing"
    bid = m_bid.group(1)

    # Verify DOCX export parses cleanly with python-docx and uses actual batch filename
    from docx import Document
    docx_resp = client.get(f"/reports/export/docx?batch_id={bid}")
    assert docx_resp.status_code == 200
    doc = Document(io.BytesIO(docx_resp.content))
    full_docx_text = "\n".join(p.text for p in doc.paragraphs)
    assert "FIRST RUPEE" in full_docx_text
    assert "human verification" in full_docx_text

    # Verify PPTX export parses cleanly with python-pptx and has 8 slides + native charts
    from pptx import Presentation
    pptx_resp = client.get(f"/reports/export/pptx?batch_id={bid}")
    assert pptx_resp.status_code == 200
    prs = Presentation(io.BytesIO(pptx_resp.content))
    assert len(prs.slides) == 8
    has_chart = any(shape.has_chart for slide in prs.slides for shape in slide.shapes)
    assert has_chart, "Expected native PowerPoint charts in PPTX export"

    # Verify batch XLSX, CSV, and Print PDF views
    assert client.get(f"/reports/export/xlsx?batch_id={bid}").status_code == 200
    csv_r = client.get(f"/reports/export/csv?batch_id={bid}")
    assert csv_r.status_code == 200 and "TX-DEMO-9101" in csv_r.text
    assert client.get(f"/reports/print?batch_id={bid}").status_code == 200

