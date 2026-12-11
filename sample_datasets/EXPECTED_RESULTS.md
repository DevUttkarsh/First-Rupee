# Expected Detection Results — FIRST RUPEE Sample Datasets

> **Note:** All datasets are 100% synthetic. Ground-truth expectations are documented here solely to verify detector accuracy and never feed into the detection engine.

| File | Total Rows | Expected Blocked Duplicates | Expected Flagged Irregularities | Key Expected Detections |
|---|---|---|---|---|
| `normal_transactions.csv` | 8 | 0 | 0 | Clean baseline transactions (`TX-NRM-1001`..`1008`) |
| `duplicate_invoices.csv` | 6 | 0 | 3 | Exact dup `TX-DUPINV-2002` (`INV-DI-5501`), fuzzy suffix `TX-DUPINV-2003` (`INV-DI-5501A`), fuzzy vendor clone `TX-DUPINV-2005` (`VND-SYN-024`) |
| `duplicate_payments.xlsx` | 4 | 2 | 2 | `TX-SYN-0001` (`PAY-2025-00001`) and `TX-DUPPAY-3002` (`PAY-2025-00002`) blocked into staging & Critical alerts |
| `budget_overrun.csv` | 4 | 0 | 3 | `TX-BOVR-4001` zero-release spend (`FR-SYN-2025-021`), `TX-BOVR-4002` sanctioned overrun (`FR-SYN-2025-022`), `TX-BOVR-4003` statistical outlier |
| `unauthorized_payments.csv` | 5 | 0 | 4 | `TX-UNAUTH-5001/5002` missing `approval_reference`; `TX-UNAUTH-5003/5004` splitting near ₹5,00,000 threshold |
| `inflated_invoices.xlsx` | 4 | 0 | 3 | `TX-INFL-6001/6002` paid > invoice amount; `TX-INFL-6003` statistical outlier |
| `project_progress_mismatch.csv` | 4 | 0 | 3 | `TX-PROG-7001/7002` (`FR-SYN-2025-018` @ 22% progress), `TX-PROG-7003` (`PRJ0037` @ 29% progress) |
| `mixed_financial_records.xlsx` | 7 | 1 | 4 | Blocked dup `TX-SYN-0001`, dup invoice `TX-MIX-8003`, zero-release `TX-MIX-8004`, overpayment+no-approval `TX-MIX-8005` |
| `complete_demo_dataset.xlsx` | 15 | 1 | 11 | Full end-to-end showcase across all anomaly families + 3 normal baseline rows |
