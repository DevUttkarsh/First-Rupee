# FIRST RUPEE — Every Rupee Accounted For

**AI-Powered Public Financial Intelligence & Audit Platform**  
*TECHKATHON 2026 — Problem Statement 01: AI-Powered Public Fund Misuse and Financial Irregularity Detection System*

> **DISCLAIMER:** All financial figures, departments, schemes, vendors, and transactions in this repository are **synthetic demonstration data**. AI-generated risk indicators require human verification and do not constitute proof of fraud or corruption.

## Architecture & Stack

- **Backend:** Python **FastAPI** + **Uvicorn** (`app.py`)
- **Database:** **SQLite** with foreign keys, WAL mode, integer-paise monetary accounting, and idempotent schema migrations (`database/migrations.py`)
- **Frontend:** Server-rendered **Jinja2**, **HTML5**, **CSS3** (light-theme enterprise design), vanilla **JavaScript**, and pure **SVG** charts/diagrams (`static/images/logo.svg`)
- **AI/ML & Screening:** Pure-Python **Custom Isolation Forest** (seed=42), peer-group **Z-Score** & **IQR**, **difflib** fuzzy duplicate screening, deterministic financial rules, and experimental Random Forest / OLS regression (`services/ml_service.py`, `services/duplicate_service.py`, `services/risk_engine.py`)
- **Excel Processing:** **OpenPyXL** for `.xlsx` import validation and multi-sheet audit report export

## Quick Start (Verified)

```bash
pip install -r requirements.txt
python -m uvicorn app:app --host 127.0.0.1 --port 8000
```

Open **`http://127.0.0.1:8000`** in your browser.

On startup, `app.py` automatically:
1. Initializes SQLite tables (`database/schema.sql`) and applies idempotent migrations (`database/migrations.py`).
2. Seeds the synthetic dataset (7 departments, 10 schemes, 22 projects, 25 fictional vendors, 233 financial transactions covering 12 anomaly/normal scenarios, plus isolated ground-truth evaluation labels).
3. Runs the initial risk scan across all transactions.

## Local Demo Login Accounts (`FIRST_RUPEE_DEMO_MODE=1`)

| Role | Username | Password |
|---|---|---|
| Administrator | `admin_fr` | `Admin@2026` |
| Audit Officer | `auditor_fr` | `Auditor@2026` |
| Officer / User | `priya_user` | `User@2026` |

## Documentation

- [AI_TOOLS_DISCLOSURE.md](AI_TOOLS_DISCLOSURE.md) — External AI dev tools & embedded ML algorithms
- [DATA_ASSUMPTIONS.md](DATA_ASSUMPTIONS.md) — Synthetic dataset design, weights, and limitations
- [DEMO_GUIDE.md](DEMO_GUIDE.md) — Step-by-step live hackathon judge walkthrough
