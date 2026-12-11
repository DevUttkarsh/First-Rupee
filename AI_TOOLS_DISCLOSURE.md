# AI Tools & Embedded ML Disclosure — FIRST RUPEE

## 1. External AI Development Tools Used During Hackathon Build

| AI Tool / Platform | Purpose / Task | Where Used in Project | Team Contribution / Verification |
|---|---|---|---|
| **Google Antigravity (Gemini 4 Hydrogen)** | Autonomous code migration (Flask → FastAPI), SQLite schema migrations, UI light-theme refactor, and automated smoke test creation | `app.py`, `database/migrations.py`, `services/`, `routes/`, `templates/`, `static/`, `tests/test_smoke.py` | Team provided product requirements, reviewed architecture, verified live server execution, and executed pytest smoke tests against real SQLite data. |

*No real or confidential government financial data was uploaded to any external AI service.*

## 2. Embedded In-Application AI/ML & Analytical Engines (100% Local, Zero Paid APIs)

1. **Custom Isolation Forest (`services/ml_service.py`)**
   - Pure-Python 60-tree Isolation Forest (`seed=42`) trained on 5-dimensional transaction vectors: `[log_paid_inr, paid_to_invoice_ratio, vendor_frequency, project_utilisation_ratio, spend_vs_progress_gap]`.
2. **Peer-Group Statistical Detectors (`services/ml_service.py`)**
   - **Z-Score** (`|z| >= 2.3`, minimum 3 peer records) and **IQR** (`1.5 * IQR`, minimum 4 peer records), grouped by `(department, category)` with safe fallback for small peer groups.
3. **Intelligent Duplicate-Record Screener (`services/duplicate_service.py`)**
   - Exact key collision checks (`transaction_id`, `payment_reference`), normalized invoice matching, `difflib.SequenceMatcher` fuzzy invoice & vendor-name matching (`>= 0.84–0.85`), close-date window detection, and cumulative invoice overpayment checks.
4. **Deterministic Financial Rules & 0–100 Explainable Scorer (`services/risk_engine.py`)**
   - Evaluates zero-release expenditure, released/sanctioned overruns, spend-vs-progress mismatch, vendor concentration, missing approval references, and near-threshold transaction splitting.
5. **Local Evidence-Based Audit Assistant (`services/investigation_service.py`)**
   - Deterministic database-grounded narrative synthesizer (explicitly labeled as deterministic synthesis, never presented as an LLM).
6. **Experimental Forecasting (`services/ml_service.py`)**
   - Pure-Python Random Forest project delay classifier and OLS linear regression utilisation trend (labeled experimental).
