# Live Demonstration Guide — FIRST RUPEE (TECHKATHON 2026)

1. **Public Transparency Portal (`/`):**
   - Show aggregate sanctioned, released, and expenditure KPIs, the SVG department chart, and the synthetic-data disclaimer.
   - Open `/projects` and click a project to show public budget & progress data with private invoices/internal notes excluded.
2. **Sign In (`/login`):**
   - Click **Fill Admin (`admin_fr` / `Admin@2026`)** and sign in.
3. **Executive Financial Intelligence Dashboard (`/dashboard`):**
   - Walk through the real SQLite-driven KPIs, SVG monthly expenditure chart, SVG risk severity ring, and recent high-priority alerts.
4. **Download & Upload Challenge Dataset (`/import`):**
   - Click **Download Challenge Excel (.xlsx)** or **Download Challenge CSV**.
   - Upload the downloaded file in Step 1 (`Validate & Preview Import`).
   - Show the validation preview: valid rows ready to commit AND the blocked duplicate payment attempt (`TX-SYN-0001` / `PAY-2025-00001`).
   - Click **Commit Valid Records & Run AI Risk Scan**.
5. **Inspect Newly Detected Risk Alerts (`/alerts`):**
   - Filter or open the newly flagged alerts (`TX-CHAL-9002` duplicate invoice, `TX-CHAL-9003` zero-release spending, `TX-CHAL-9004` overpayment + missing approval).
   - Click **Drawer** for quick evidence, then **Open** (`/alerts/{id}`) to show the **SVG Financial Evidence Explorer**, **0–100 Score Breakdown**, and **Deterministic Audit Assistant**.
6. **Investigation Lifecycle (`/alerts/{id}`):**
   - Assign the case to `auditor_fr`, add an investigation note, and transition the case to `Resolved` (or `Dismissed` as false positive) with a mandatory explanation.
7. **Reports, Model Evaluation & Audit Trail (`/reports`, `/audit-logs`):**
   - Show live Precision/Recall/F1 metrics on `/reports`, download the **Excel Audit Report (`.xlsx`)** or **Printable Audit Report**, and verify the **SHA-256 hash-chained Audit Trail** at `/audit-logs`.
