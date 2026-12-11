"""
Generator for `sample_datasets/` folder and downloadable `sample_datasets.zip`.
All datasets are 100% synthetic, realistic, and compatible with FIRST RUPEE's
REQUIRED_COLUMNS import schema.
"""

import csv
import io
import zipfile
from pathlib import Path
import openpyxl
from services.import_service import REQUIRED_COLUMNS

BASE_DIR = Path(__file__).resolve().parent.parent
SAMPLE_DIR = BASE_DIR / "sample_datasets"


def _row(tx_id, inv, pay, vcode, vname, dept, scheme, proj, dt, inv_amt, paid_amt, apr, cat):
    return {
        "transaction_id": tx_id,
        "invoice_number": inv,
        "payment_reference": pay,
        "vendor_code": vcode,
        "vendor_name": vname,
        "department": dept,
        "scheme": scheme,
        "project": proj,
        "transaction_date": dt,
        "invoice_amount": f"{inv_amt:.2f}",
        "paid_amount": f"{paid_amt:.2f}",
        "approval_reference": apr,
        "expenditure_category": cat,
    }


def _write_csv(path: Path, rows: list[dict]):
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=REQUIRED_COLUMNS)
    w.writeheader()
    w.writerows(rows)
    path.write_text(buf.getvalue(), encoding="utf-8")


def _write_xlsx(path: Path, sheet_title: str, rows: list[dict]):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = sheet_title[:31]
    ws.append(REQUIRED_COLUMNS)
    for r in rows:
        ws.append([r[c] for c in REQUIRED_COLUMNS])
    wb.save(path)


def generate_all_sample_datasets(target_dir: Path | None = None) -> Path:
    out = target_dir or SAMPLE_DIR
    out.mkdir(parents=True, exist_ok=True)

    # 1. normal_transactions.csv (8 clean, valid, normal transactions)
    normal_rows = [
        _row("TX-NRM-1001", "INV-NRM-01", "PAY-NRM-01", "VND-SYN-001", "Sahyadri Civic Infra Pvt Ltd", "MORD", "PMGSY", "FR-MH-2024-001", "2026-03-02", 145000, 145000, "APR-NRM-01", "Civil Works"),
        _row("TX-NRM-1002", "INV-NRM-02", "PAY-NRM-02", "VND-SYN-002", "Narmada Pipe & Fittings Co", "MOJS", "JJM", "FR-MH-2024-002", "2026-03-04", 180000, 180000, "APR-NRM-02", "Water Supply"),
        _row("TX-NRM-1003", "INV-NRM-03", "PAY-NRM-03", "VND-SYN-004", "Vindhya Solar Systems Ltd", "MORD", "SVSG", "FR-SYN-2025-017", "2026-03-05", 210000, 210000, "APR-NRM-03", "Energy"),
        _row("TX-NRM-1004", "INV-NRM-04", "PAY-NRM-04", "VND-SYN-006", "Aravalli School Furniture Works", "MOE", "SSA", "FR-RJ-2024-004", "2026-03-06", 125000, 125000, "APR-NRM-04", "Equipment"),
        _row("TX-NRM-1005", "INV-NRM-05", "PAY-NRM-05", "VND-SYN-011", "Konkan Hydro Engineering", "MOHUA", "AMRUT2", "FR-KA-2025-003", "2026-03-07", 240000, 240000, "APR-NRM-05", "Water Supply"),
        _row("TX-NRM-1006", "INV-NRM-06", "PAY-NRM-06", "VND-SYN-018", "Nilgiri Medical Diagnostics", "MOHFW", "NHM", "FR-KA-2023-008", "2026-03-08", 165000, 165000, "APR-NRM-06", "Equipment"),
        _row("TX-NRM-1007", "INV-NRM-07", "PAY-NRM-07", "VND-SYN-015", "Indus Water Metering Tech", "MOHUA", "AMRUT2", "FR-TN-2025-006", "2026-03-09", 195000, 195000, "APR-NRM-07", "Equipment"),
        _row("TX-NRM-1008", "INV-NRM-08", "PAY-NRM-08", "VND-SYN-012", "Gomti Bitumen & Asphalt Co", "MORD", "PMGSY", "FR-UP-2023-010", "2026-03-10", 220000, 220000, "APR-NRM-08", "Civil Works"),
    ]
    _write_csv(out / "normal_transactions.csv", normal_rows)

    # 2. duplicate_invoices.csv (exact duplicate invoice + fuzzy invoice suffix + similar vendor clone)
    dup_inv_rows = [
        _row("TX-DUPINV-2001", "INV-DI-5501", "PAY-DI-5501", "VND-SYN-002", "Narmada Pipe & Fittings Co", "MOJS", "JJM", "FR-SYN-2025-016", "2026-03-01", 290000, 290000, "APR-DI-5501", "Water Supply"),
        _row("TX-DUPINV-2002", "INV-DI-5501", "PAY-DI-5502", "VND-SYN-002", "Narmada Pipe & Fittings Co", "MOJS", "JJM", "FR-SYN-2025-016", "2026-03-04", 290000, 290000, "APR-DI-5501", "Water Supply"),
        _row("TX-DUPINV-2003", "INV-DI-5501A", "PAY-DI-5503", "VND-SYN-002", "Narmada Pipe & Fittings Co", "MOJS", "JJM", "FR-SYN-2025-016", "2026-03-05", 290000, 290000, "APR-DI-5501", "Water Supply"),
        _row("TX-DUPINV-2004", "INV-DI-5509", "PAY-DI-5504", "VND-SYN-001", "Sahyadri Civic Infra Pvt Ltd", "MORD", "SVSG", "FR-SYN-2025-017", "2026-03-06", 315000, 315000, "APR-DI-5509", "Civil Works"),
        _row("TX-DUPINV-2005", "INV/DI/5509", "PAY-DI-5505", "VND-SYN-024", "Sahyadri Civic Infrastructure", "MORD", "SVSG", "FR-SYN-2025-017", "2026-03-07", 315000, 315000, "APR-DI-5510", "Civil Works"),
        _row("TX-DUPINV-2006", "INV-DI-5599", "PAY-DI-5506", "VND-SYN-004", "Vindhya Solar Systems Ltd", "MORD", "SVSG", "FR-SYN-2025-017", "2026-03-08", 160000, 160000, "APR-DI-5599", "Energy"),
    ]
    _write_csv(out / "duplicate_invoices.csv", dup_inv_rows)

    # 3. duplicate_payments.xlsx (includes exact collision with seeded PAY-2025-00001 + in-file duplicate)
    dup_pay_rows = [
        _row("TX-DUPPAY-3001", "INV-DP-3001", "PAY-DP-3001", "VND-SYN-011", "Konkan Hydro Engineering", "MOHUA", "AMRUT2", "FR-KA-2025-003", "2026-03-02", 185000, 185000, "APR-DP-3001", "Water Supply"),
        _row("TX-SYN-0001", "INV-2025-0001", "PAY-2025-00001", "VND-SYN-001", "Sahyadri Civic Infra Pvt Ltd", "MORD", "PMGSY", "FR-MH-2024-001", "2026-03-03", 150000, 150000, "APR-DP-DUP1", "Civil Works"),
        _row("TX-DUPPAY-3002", "INV-DP-3002", "PAY-2025-00002", "VND-SYN-002", "Narmada Pipe & Fittings Co", "MOJS", "JJM", "FR-MH-2024-002", "2026-03-04", 190000, 190000, "APR-DP-DUP2", "Water Supply"),
        _row("TX-DUPPAY-3003", "INV-DP-3003", "PAY-DP-3003", "VND-SYN-006", "Aravalli School Furniture Works", "MOE", "SSA", "FR-RJ-2024-004", "2026-03-05", 132000, 132000, "APR-DP-3003", "Equipment"),
    ]
    _write_xlsx(out / "duplicate_payments.xlsx", "DuplicatePayments", dup_pay_rows)

    # 4. budget_overrun.csv (zero-release spend + sanctioned overrun + large statistical outlier)
    overrun_rows = [
        _row("TX-BOVR-4001", "INV-BO-4001", "PAY-BO-4001", "VND-SYN-003", "Deccan Roadbuilders LLP", "ROADS", "DRCP", "FR-SYN-2025-021", "2026-03-02", 850000, 850000, "APR-BO-4001", "Civil Works"),
        _row("TX-BOVR-4002", "INV-BO-4002", "PAY-BO-4002", "VND-SYN-007", "Godavari Sanitation Solutions", "SAN", "SBM", "FR-SYN-2025-022", "2026-03-04", 3500000, 3500000, "APR-BO-4002", "Sanitation"),
        _row("TX-BOVR-4003", "INV-BO-4003", "PAY-BO-4003", "VND-SYN-009", "Satpura Earthmovers Pvt Ltd", "MOHUA", "USFR", "FR-SYN-2025-019", "2026-03-06", 5900000, 5900000, "APR-BO-4003", "Civil Works"),
        _row("TX-BOVR-4004", "INV-BO-4004", "PAY-BO-4004", "VND-SYN-013", "Shivalik Prefab Structures", "MORD", "PMGSY", "FR-MH-2024-001", "2026-03-08", 175000, 175000, "APR-BO-4004", "Civil Works"),
    ]
    _write_csv(out / "budget_overrun.csv", overrun_rows)

    # 5. unauthorized_payments.csv (missing approval reference + threshold splitting near ₹5L)
    unauth_rows = [
        _row("TX-UNAUTH-5001", "INV-UA-5001", "PAY-UA-5001", "VND-SYN-010", "Malwa Aggregate Suppliers", "MORD", "PMGSY", "FR-MH-2024-001", "2026-03-01", 340000, 340000, "", "Materials"),
        _row("TX-UNAUTH-5002", "INV-UA-5002", "PAY-UA-5002", "VND-SYN-010", "Malwa Aggregate Suppliers", "MOJS", "JJM", "FR-MH-2024-002", "2026-03-03", 410000, 410000, "", "Materials"),
        _row("TX-UNAUTH-5003", "INV-UA-5003", "PAY-UA-5003", "VND-SYN-014", "Chambal Cement Distributors", "MORD", "PMGSY", "FR-UP-2023-010", "2026-03-05", 491000, 491000, "APR-UA-5003", "Materials"),
        _row("TX-UNAUTH-5004", "INV-UA-5004", "PAY-UA-5004", "VND-SYN-014", "Chambal Cement Distributors", "MORD", "PMGSY", "FR-UP-2023-010", "2026-03-09", 494000, 494000, "APR-UA-5004", "Materials"),
        _row("TX-UNAUTH-5005", "INV-UA-5005", "PAY-UA-5005", "VND-SYN-006", "Aravalli School Furniture Works", "MOE", "SSA", "FR-MH-2023-007", "2026-03-11", 115000, 115000, "APR-UA-5005", "Equipment"),
    ]
    _write_csv(out / "unauthorized_payments.csv", unauth_rows)

    # 6. inflated_invoices.xlsx (paid_amount > invoice_amount + statistical magnitude spikes)
    infl_rows = [
        _row("TX-INFL-6001", "INV-IF-6001", "PAY-IF-6001", "VND-SYN-008", "Cauvery Electricals & Cables", "MOE", "SSA", "FR-RJ-2024-004", "2026-03-02", 200000, 345000, "APR-IF-6001", "Equipment"),
        _row("TX-INFL-6002", "INV-IF-6002", "PAY-IF-6002", "VND-SYN-019", "Patliputra EduTech Supplies", "MOE", "SSA", "FR-MH-2023-007", "2026-03-05", 150000, 260000, "APR-IF-6002", "Equipment"),
        _row("TX-INFL-6003", "INV-IF-6003", "PAY-IF-6003", "VND-SYN-020", "Brahmaputra Pump & Valve Ltd", "MOJS", "JJM", "FR-RJ-2023-009", "2026-03-07", 4800000, 4800000, "APR-IF-6003", "Water Supply"),
        _row("TX-INFL-6004", "INV-IF-6004", "PAY-IF-6004", "VND-SYN-015", "Indus Water Metering Tech", "MOHUA", "AMRUT2", "FR-TN-2025-006", "2026-03-09", 155000, 155000, "APR-IF-6004", "Equipment"),
    ]
    _write_xlsx(out / "inflated_invoices.xlsx", "InflatedInvoices", infl_rows)

    # 7. project_progress_mismatch.csv (high spending on low-progress projects FR-SYN-2025-018 @ 22% & PRJ0037 @ 29%)
    prog_rows = [
        _row("TX-PROG-7001", "INV-PG-7001", "PAY-PG-7001", "VND-SYN-005", "Kaveri MedTech Instruments", "MOHFW", "DHDM", "FR-SYN-2025-018", "2026-03-03", 2650000, 2650000, "APR-PG-7001", "Equipment"),
        _row("TX-PROG-7002", "INV-PG-7002", "PAY-PG-7002", "VND-SYN-018", "Nilgiri Medical Diagnostics", "MOHFW", "DHDM", "FR-SYN-2025-018", "2026-03-06", 1950000, 1950000, "APR-PG-7002", "Equipment"),
        _row("TX-PROG-7003", "INV-PG-7003", "PAY-PG-7003", "VND-SYN-002", "Narmada Pipe & Fittings Co", "MOJS", "JJM", "PRJ0037", "2026-03-08", 1250000, 1250000, "APR-PG-7003", "Water Supply"),
        _row("TX-PROG-7004", "INV-PG-7004", "PAY-PG-7004", "VND-SYN-004", "Vindhya Solar Systems Ltd", "MORD", "SVSG", "FR-SYN-2025-017", "2026-03-10", 140000, 140000, "APR-PG-7004", "Energy"),
    ]
    _write_csv(out / "project_progress_mismatch.csv", prog_rows)

    # 8. mixed_financial_records.xlsx (combination of clean, duplicate invoice, blocked payment, zero-release, missing approval)
    mixed_rows = [
        _row("TX-MIX-8001", "INV-MX-8001", "PAY-MX-8001", "VND-SYN-001", "Sahyadri Civic Infra Pvt Ltd", "MORD", "PMGSY", "FR-MH-2024-001", "2026-03-01", 160000, 160000, "APR-MX-8001", "Civil Works"),
        _row("TX-MIX-8002", "INV-MX-8002", "PAY-MX-8002", "VND-SYN-002", "Narmada Pipe & Fittings Co", "MOJS", "JJM", "FR-SYN-2025-016", "2026-03-02", 240000, 240000, "APR-MX-8002", "Water Supply"),
        _row("TX-MIX-8003", "INV-MX-8002", "PAY-MX-8003", "VND-SYN-002", "Narmada Pipe & Fittings Co", "MOJS", "JJM", "FR-SYN-2025-016", "2026-03-04", 240000, 240000, "APR-MX-8002", "Water Supply"),
        _row("TX-SYN-0001", "INV-2025-0001", "PAY-2025-00001", "VND-SYN-001", "Sahyadri Civic Infra Pvt Ltd", "MORD", "PMGSY", "FR-MH-2024-001", "2026-03-05", 150000, 150000, "APR-MX-DUP", "Civil Works"),
        _row("TX-MIX-8004", "INV-MX-8004", "PAY-MX-8004", "VND-SYN-003", "Deccan Roadbuilders LLP", "ROADS", "DRCP", "FR-SYN-2025-021", "2026-03-06", 540000, 540000, "APR-MX-8004", "Civil Works"),
        _row("TX-MIX-8005", "INV-MX-8005", "PAY-MX-8005", "VND-SYN-008", "Cauvery Electricals & Cables", "MOE", "SSA", "FR-RJ-2024-004", "2026-03-07", 180000, 290000, "", "Equipment"),
        _row("TX-MIX-8006", "INV-MX-8006", "PAY-MX-8006", "VND-SYN-011", "Konkan Hydro Engineering", "MOHUA", "AMRUT2", "FR-KA-2025-003", "2026-03-08", 130000, 130000, "APR-MX-8006", "Water Supply"),
    ]
    _write_xlsx(out / "mixed_financial_records.xlsx", "MixedRecords", mixed_rows)

    # 9. complete_demo_dataset.xlsx (comprehensive 15-row showcase across all anomaly families + normal records)
    demo_rows = [
        _row("TX-DEMO-9101", "INV-DM-9101", "PAY-DM-9101", "VND-SYN-001", "Sahyadri Civic Infra Pvt Ltd", "MORD", "PMGSY", "FR-MH-2024-001", "2026-03-01", 175000, 175000, "APR-DM-9101", "Civil Works"),
        _row("TX-DEMO-9102", "INV-DM-9102", "PAY-DM-9102", "VND-SYN-004", "Vindhya Solar Systems Ltd", "MORD", "SVSG", "FR-SYN-2025-017", "2026-03-02", 210000, 210000, "APR-DM-9102", "Energy"),
        _row("TX-DEMO-9103", "INV-DM-9103", "PAY-DM-9103", "VND-SYN-006", "Aravalli School Furniture Works", "MOE", "SSA", "FR-RJ-2024-004", "2026-03-03", 135000, 135000, "APR-DM-9103", "Equipment"),
        _row("TX-DEMO-9104", "INV-DM-9104", "PAY-DM-9104", "VND-SYN-002", "Narmada Pipe & Fittings Co", "MOJS", "JJM", "FR-SYN-2025-016", "2026-03-04", 275000, 275000, "APR-DM-9104", "Water Supply"),
        _row("TX-DEMO-9105", "INV-DM-9104", "PAY-DM-9105", "VND-SYN-002", "Narmada Pipe & Fittings Co", "MOJS", "JJM", "FR-SYN-2025-016", "2026-03-05", 275000, 275000, "APR-DM-9104", "Water Supply"),
        _row("TX-DEMO-9106", "INV-DM-9104A", "PAY-DM-9106", "VND-SYN-002", "Narmada Pipe & Fittings Co", "MOJS", "JJM", "FR-SYN-2025-016", "2026-03-06", 275000, 275000, "APR-DM-9104", "Water Supply"),
        _row("TX-SYN-0001", "INV-2025-0001", "PAY-2025-00001", "VND-SYN-001", "Sahyadri Civic Infra Pvt Ltd", "MORD", "PMGSY", "FR-MH-2024-001", "2026-03-07", 150000, 150000, "APR-DM-DUP", "Civil Works"),
        _row("TX-DEMO-9107", "INV-DM-9107", "PAY-DM-9107", "VND-SYN-003", "Deccan Roadbuilders LLP", "ROADS", "DRCP", "FR-SYN-2025-021", "2026-03-08", 780000, 780000, "APR-DM-9107", "Civil Works"),
        _row("TX-DEMO-9108", "INV-DM-9108", "PAY-DM-9108", "VND-SYN-007", "Godavari Sanitation Solutions", "SAN", "SBM", "FR-SYN-2025-022", "2026-03-09", 2900000, 2900000, "APR-DM-9108", "Sanitation"),
        _row("TX-DEMO-9109", "INV-DM-9109", "PAY-DM-9109", "VND-SYN-008", "Cauvery Electricals & Cables", "MOE", "SSA", "FR-MH-2023-007", "2026-03-10", 210000, 360000, "APR-DM-9109", "Equipment"),
        _row("TX-DEMO-9110", "INV-DM-9110", "PAY-DM-9110", "VND-SYN-010", "Malwa Aggregate Suppliers", "MORD", "PMGSY", "FR-UP-2023-010", "2026-03-11", 320000, 320000, "", "Materials"),
        _row("TX-DEMO-9111", "INV-DM-9111", "PAY-DM-9111", "VND-SYN-014", "Chambal Cement Distributors", "MORD", "PMGSY", "FR-UP-2023-010", "2026-03-12", 492000, 492000, "APR-DM-9111", "Materials"),
        _row("TX-DEMO-9112", "INV-DM-9112", "PAY-DM-9112", "VND-SYN-014", "Chambal Cement Distributors", "MORD", "PMGSY", "FR-UP-2023-010", "2026-03-13", 496000, 496000, "APR-DM-9112", "Materials"),
        _row("TX-DEMO-9113", "INV-DM-9113", "PAY-DM-9113", "VND-SYN-005", "Kaveri MedTech Instruments", "MOHFW", "DHDM", "FR-SYN-2025-018", "2026-03-14", 3100000, 3100000, "APR-DM-9113", "Equipment"),
        _row("TX-DEMO-9114", "INV-DM-9114", "PAY-DM-9114", "VND-SYN-009", "Satpura Earthmovers Pvt Ltd", "MOHUA", "USFR", "FR-SYN-2025-019", "2026-03-15", 5600000, 5600000, "APR-DM-9114", "Civil Works"),
    ]
    _write_xlsx(out / "complete_demo_dataset.xlsx", "CompleteDemoDataset", demo_rows)

    # 10. EXPECTED_RESULTS.md
    (out / "EXPECTED_RESULTS.md").write_text(
        """# Expected Detection Results — FIRST RUPEE Sample Datasets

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
""",
        encoding="utf-8",
    )

    # 11. README.md
    (out / "README.md").write_text(
        """# FIRST RUPEE — Sample Datasets Pack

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
""",
        encoding="utf-8",
    )
    return out


def build_sample_datasets_zip_bytes() -> bytes:
    """Ensure sample_datasets/ exists and package all files into sample_datasets.zip in memory."""
    out = generate_all_sample_datasets()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for p in sorted(out.iterdir()):
            if p.is_file() and p.name != "sample_datasets.zip":
                zf.write(p, arcname=f"sample_datasets/{p.name}")
    zip_bytes = buf.getvalue()
    (out / "sample_datasets.zip").write_bytes(zip_bytes)
    return zip_bytes
