# Data Assumptions, Risk Weights & Responsible AI — FIRST RUPEE

## 1. Synthetic Dataset Scope

- All departments, schemes, projects, locations, vendors (`VND-SYN-*`), invoices, payments, and transactions (`TX-SYN-*`, `TX-CHAL-*`) are **synthetic prototype records**.
- **Target scale seeded idempotently:** 7 departments, 10 schemes, 22 projects, 25 fictional vendors, and 233 financial transactions across FY 2024-25 and FY 2025-26.
- **Ground-Truth Isolation:** `ground_truth_labels` is stored strictly for computing Precision, Recall, and F1 on the Model Evaluation screen (`/reports`) and is **never** read by the risk detector or ML engine.

## 2. Monetary Precision & Anti-Double-Counting

- All new transaction, invoice, payment, and exposure values are stored as **integer paise** (`100 paise = ₹1.00`) to avoid floating-point rounding drift.
- Dashboard and Budget Intelligence aggregations separate **Allocated**, **Sanctioned**, **Released**, and **Actual Expenditure**, and never sum `financial_records` and `financial_transactions` together for the same project.

## 3. Prototype Risk Scoring Assumptions (`0–100`)

| Component | Max Weight | Basis |
|---|---|---|
| Duplicate-Record Risk | 30 | Normalized invoice/payment reference collisions & `difflib` fuzzy matching |
| ML & Statistical Anomaly | 25 | Peer-group Z-Score, IQR, and Custom Isolation Forest (seed=42) |
| Budget & Expenditure Deviation | 20 | Zero-release spend, released/sanctioned overrun, spend-vs-progress gap |
| Vendor Risk | 15 | Single-vendor concentration within project disbursements |
| Approval Irregularity | 10 | Missing approval ref, invoice overpayment, near-₹5L splitting cluster |

- **Severity Bands:** `0–29 Low`, `30–59 Medium`, `60–79 High`, `80–100 Critical`.
- **Critical-Rule Floors:** Severe deterministic violations (e.g., blocked duplicate payment, zero-release spend, sanctioned budget overrun) enforce minimum High/Critical review floors so critical anomalies cannot be masked by low scores in unrelated components.
- These weights and thresholds are **configurable prototype prioritisation rules**, not validated fraud probabilities.

## 4. Model Limitations & Responsible Use

1. Small peer groups (`< 4` transactions) fall back to department or global baselines, which can increase false positives across heterogeneous project scales.
2. High spend ahead of reported physical progress may reflect legitimate upfront equipment procurement or reporting lag.
3. **Human Verification Requirement:** Every alert states: *"AI-generated risk indicators require human verification and do not constitute proof of fraud or corruption."*
