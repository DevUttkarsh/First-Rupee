# FIRST RUPEE — Sample Datasets Pack

Synthetic CSV and Excel (`.xlsx`) datasets directly compatible with the **FIRST RUPEE Import Center** (`/import`).

## Included Files

1. `normal_transactions.csv` — 8 clean baseline transactions.
2. `duplicate_invoices.csv` — Repeated invoice numbers, modified invoice suffix, and similar vendor clone.
3. `duplicate_payments.xlsx` — Colliding `payment_reference` / `transaction_id` records to verify duplicate blocking & staging evidence.
4. `budget_overrun.csv` — Zero-release spending, sanctioned budget overrun, and high-value statistical outlier.
5. `unauthorized_payments.csv` — Missing approval references and threshold-splitting transactions near ₹5,00,000.
6. `inflated_invoices.xlsx` — Paid amounts exceeding invoice values and outlier magnitudes.
7. `project_progress_mismatch.csv` — High expenditure on projects with low reported physical completion.
8. `mixed_financial_records.xlsx` — Realistic mix of clean rows, blocked duplicate, duplicate invoice, zero-release spend, and overpayment.
9. `complete_demo_dataset.xlsx` — Single 15-row showcase dataset for live hackathon demonstrations.
10. `EXPECTED_RESULTS.md` — Ground-truth expectations per file for accuracy verification.
