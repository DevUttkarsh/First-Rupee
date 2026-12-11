"""
Explainable Financial Risk Scoring & Evaluation Engine for FIRST RUPEE.
Transparent 0-100 score across 5 prototype components:
  - Duplicate-record risk: up to 30 points
  - ML & statistical anomaly risk: up to 25 points
  - Budget & expenditure deviation: up to 20 points
  - Vendor-related risk: up to 15 points
  - Approval irregularity: up to 10 points

Risk levels:
  0-29  : Low
  30-59 : Medium
  60-79 : High
  80-100: Critical

Disclaimer: Prototype risk scores require human verification and do NOT constitute proof of fraud or corruption.
"""

import hashlib
import json
import sqlite3
from collections import defaultdict
from datetime import datetime, timezone
from config import Config
from services.duplicate_service import normalize_invoice_number, screen_incoming_row
from services.ml_service import score_transactions_ml


def risk_level_from_score(score: int) -> str:
    if score >= 80:
        return "Critical"
    if score >= 60:
        return "High"
    if score >= 30:
        return "Medium"
    return "Low"


def _make_fingerprint(target_type: str, target_id: int, category: str) -> str:
    raw = f"{target_type}:{target_id}:{category}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:32]


def _upsert_alert(db: sqlite3.Connection, alert: dict) -> int:
    """Insert or update an alert by stable fingerprint without resetting active investigations."""
    fp = alert["fingerprint"]
    existing = db.execute("SELECT id, status FROM risk_alerts WHERE fingerprint = ?", (fp,)).fetchone()
    now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")

    if existing:
        db.execute(
            """UPDATE risk_alerts
               SET risk_score = ?, risk_level = ?,
                   duplicate_score = ?, ml_score = ?, budget_score = ?, vendor_score = ?, approval_score = ?,
                   detection_method = ?, anomaly_category = ?, reasons_json = ?,
                   supporting_evidence_json = ?, actual_value = ?, benchmark_value = ?,
                   matched_refs_json = ?, recommended_action = ?, exposure_paise = ?,
                   updated_at = ?
               WHERE id = ?""",
            (
                alert["risk_score"],
                alert["risk_level"],
                alert["duplicate_score"],
                alert["ml_score"],
                alert["budget_score"],
                alert["vendor_score"],
                alert["approval_score"],
                alert["detection_method"],
                alert["anomaly_category"],
                alert["reasons_json"],
                alert["supporting_evidence_json"],
                alert["actual_value"],
                alert["benchmark_value"],
                alert["matched_refs_json"],
                alert["recommended_action"],
                alert["exposure_paise"],
                now_str,
                existing["id"],
            ),
        )
        return existing["id"]

    cur = db.execute(
        """INSERT INTO risk_alerts (
               fingerprint, target_type, target_id, transaction_pk, project_id, department_id, vendor_id,
               risk_score, risk_level, duplicate_score, ml_score, budget_score, vendor_score, approval_score,
               detection_method, anomaly_category, reasons_json, supporting_evidence_json,
               actual_value, benchmark_value, matched_refs_json, recommended_action, exposure_paise,
               status, detected_at, updated_at
           ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'New', ?, ?)""",
        (
            fp,
            alert["target_type"],
            alert["target_id"],
            alert.get("transaction_pk"),
            alert.get("project_id"),
            alert.get("department_id"),
            alert.get("vendor_id"),
            alert["risk_score"],
            alert["risk_level"],
            alert["duplicate_score"],
            alert["ml_score"],
            alert["budget_score"],
            alert["vendor_score"],
            alert["approval_score"],
            alert["detection_method"],
            alert["anomaly_category"],
            alert["reasons_json"],
            alert["supporting_evidence_json"],
            alert["actual_value"],
            alert["benchmark_value"],
            alert["matched_refs_json"],
            alert["recommended_action"],
            alert["exposure_paise"],
            now_str,
            now_str,
        ),
    )
    return cur.lastrowid


def run_full_risk_scan(db: sqlite3.Connection) -> dict:
    """
    Execute duplicate, deterministic financial rule, budget/progress, vendor concentration,
    and ML anomaly scoring across all committed financial transactions.
    Updates `financial_transactions.risk_score/level` and upserts `risk_alerts` idempotently.
    """
    vendors = {r["id"]: dict(r) for r in db.execute("SELECT * FROM vendors").fetchall()}
    proj_rows = db.execute(
        """SELECT p.id, p.project_code, p.name, p.department_id, p.scheme_id, p.progress_percent, p.status,
                  COALESCE(SUM(fr.sanctioned_paise), 0) AS sanctioned_paise,
                  COALESCE(SUM(fr.released_paise), 0) AS released_paise,
                  COALESCE(SUM(fr.expenditure_paise), 0) AS recorded_exp_paise
           FROM projects p
           LEFT JOIN financial_records fr ON fr.project_id = p.id
           GROUP BY p.id"""
    ).fetchall()

    tx_rows = [dict(r) for r in db.execute("SELECT * FROM financial_transactions ORDER BY id ASC").fetchall()]

    # Aggregate actual transaction spend per project & per vendor without double counting
    proj_tx_spend: dict[int, int] = defaultdict(int)
    proj_vendor_spend: dict[tuple[int, int], int] = defaultdict(int)
    vendor_tx_counts: dict[int, int] = defaultdict(int)
    proj_split_clusters: dict[tuple[int, int, str], list[dict]] = defaultdict(list)

    for tx in tx_rows:
        pid = tx["project_id"]
        vid = tx["vendor_id"]
        paid = int(tx["paid_amount_paise"] or 0)
        proj_tx_spend[pid] += paid
        proj_vendor_spend[(pid, vid)] += paid
        vendor_tx_counts[vid] += 1
        # Near-threshold cluster check: transactions between 80% and 100% of approval threshold
        if int(0.80 * Config.APPROVAL_THRESHOLD_PAISE) <= paid < Config.APPROVAL_THRESHOLD_PAISE:
            month_key = (tx["transaction_date"] or "")[:7]
            proj_split_clusters[(pid, vid, month_key)].append(tx)

    project_stats: dict[int, dict] = {}
    for pr in proj_rows:
        pid = pr["id"]
        # Use transaction sum if available, else recorded expenditure (never double count!)
        tx_total = proj_tx_spend.get(pid, 0)
        rec_total = int(pr["recorded_exp_paise"] or 0)
        effective_exp = tx_total if tx_total > 0 else rec_total
        project_stats[pid] = {
            **dict(pr),
            "expenditure_paise": effective_exp,
            "tx_spend_paise": tx_total,
        }

    # Run peer-group ML + statistical scoring across all transactions
    ml_results = score_transactions_ml(tx_rows, project_stats)

    flagged_count = 0
    alert_ids = []
    # Deduplicated exposure tracker by (invoice/tx)
    for idx, tx in enumerate(tx_rows):
        pid = tx["project_id"]
        vid = tx["vendor_id"]
        pinfo = project_stats.get(pid, {})
        vinfo = vendors.get(vid, {})
        paid = int(tx["paid_amount_paise"] or 0)
        inv_amt = int(tx["invoice_amount_paise"] or 0)
        rel_paise = int(pinfo.get("released_paise", 0))
        sanc_paise = int(pinfo.get("sanctioned_paise", 0))
        eff_exp = int(pinfo.get("expenditure_paise", 0))
        prog = float(pinfo.get("progress_percent", 0.0))

        reasons = []
        methods = set()
        evidence = {}
        matched_refs = []
        categories = []

        # 1. Duplicate screening (up to 30 pts) against earlier committed transactions
        prior_txs = tx_rows[:idx]
        dup_res = screen_incoming_row(
            {**tx, "vendor_name": vinfo.get("name", "")},
            prior_txs,
            vendors,
        )
        dup_score = dup_res["duplicate_points"]
        critical_floor = 0
        if dup_res["matches"]:
            methods.add("Duplicate Screening (Normalized + Difflib)")
            categories.append(dup_res["matches"][0]["match_type"])
            for m in dup_res["matches"]:
                reasons.append(m["reason"])
                matched_refs.append(m["original_ref"])
            evidence["duplicate_matches"] = dup_res["matches"]
            if dup_score >= 28:
                critical_floor = max(critical_floor, 68)
            elif dup_score >= 20:
                critical_floor = max(critical_floor, 52)
            elif dup_score >= 15:
                critical_floor = max(critical_floor, 35)

        # 2. ML & Statistical Anomaly Risk (up to 25 pts)
        ml_info = ml_results.get(tx["id"], {})
        ml_score = int(ml_info.get("ml_points", 0))
        if ml_score > 0:
            for m in ml_info.get("methods", []):
                methods.add(f"ML/Stat: {m}")
            reasons.extend(ml_info.get("reasons", []))
            categories.append("Statistical / Isolation Forest Outlier")
            evidence["ml"] = {
                "isolation_score": ml_info.get("iso_score"),
                "z_score": ml_info.get("z_res", {}).get("z_score"),
                "iqr": ml_info.get("iqr_res"),
                "peer_group": ml_info.get("peer_group"),
            }
            if ml_score >= 17:
                # Multi-detector statistical/ML consensus warrants Medium review even without rule breach
                critical_floor = max(critical_floor, 38)

        # 3. Budget & Expenditure Deviation (up to 20 pts)
        budget_score = 0
        if paid > 0 and rel_paise <= 0:
            budget_score = 20
            critical_floor = max(critical_floor, 75)
            methods.add("Deterministic Financial Rule")
            categories.append("Spending With Zero Released Funds")
            reasons.append(f"Expenditure of ₹{paid/100:,.2f} recorded on project '{pinfo.get('project_code')}' with ₹0.00 released funds.")
        elif rel_paise > 0 and eff_exp > rel_paise:
            budget_score = max(budget_score, 18)
            critical_floor = max(critical_floor, 65)
            methods.add("Deterministic Financial Rule")
            categories.append("Expenditure Exceeds Released Funds")
            reasons.append(f"Project cumulative expenditure (₹{eff_exp/100:,.2f}) exceeds released funds (₹{rel_paise/100:,.2f}).")

        if sanc_paise > 0 and eff_exp > sanc_paise:
            budget_score = 20
            critical_floor = max(critical_floor, 75)
            methods.add("Deterministic Financial Rule")
            categories.append("Sanctioned Budget Overrun")
            reasons.append(f"Project cumulative expenditure (₹{eff_exp/100:,.2f}) exceeds sanctioned budget (₹{sanc_paise/100:,.2f}).")

        if sanc_paise > 0 and (eff_exp / sanc_paise) >= 0.80 and prog <= 35.0:
            budget_score = max(budget_score, 16)
            methods.add("Spend-vs-Progress Rule")
            categories.append("High Spending vs Low Physical Progress")
            reasons.append(f"Project spent {(eff_exp/sanc_paise)*100:.1f}% of sanctioned budget while physical progress is only {prog:.1f}%.")

        # 4. Vendor-Related Risk (up to 15 pts)
        vendor_score = 0
        proj_total = max(1, proj_tx_spend.get(pid, 1))
        vendor_share_pct = (proj_vendor_spend.get((pid, vid), 0) / proj_total) * 100.0
        if proj_tx_spend.get(pid, 0) > 0 and vendor_share_pct >= 65.0 and vendor_tx_counts.get(vid, 0) >= 3:
            vendor_score = max(vendor_score, 15)
            methods.add("Vendor Concentration Rule")
            categories.append("High Vendor Concentration")
            reasons.append(f"Vendor '{vinfo.get('name')}' receives {vendor_share_pct:.1f}% of tracked payments in project {pinfo.get('project_code')}.")

        # 5. Approval Irregularity (up to 10 pts)
        approval_score = 0
        if not (tx.get("approval_reference") or "").strip():
            approval_score = max(approval_score, 10)
            critical_floor = max(critical_floor, 45)
            methods.add("Approval Control Rule")
            categories.append("Missing Approval Reference")
            reasons.append("Transaction recorded without a mandatory approval/sanction reference number.")

        if inv_amt > 0 and paid > inv_amt and not any("Overpayment" in c for c in categories):
            approval_score = 10
            critical_floor = max(critical_floor, 60)
            methods.add("Invoice Control Rule")
            categories.append("Invoice Overpayment")
            reasons.append(f"Paid amount ₹{paid/100:,.2f} exceeds invoice value ₹{inv_amt/100:,.2f}.")

        month_key = (tx["transaction_date"] or "")[:7]
        split_cluster = proj_split_clusters.get((pid, vid, month_key), [])
        if len(split_cluster) >= 2:
            approval_score = max(approval_score, 9)
            methods.add("Threshold Splitting Rule")
            categories.append("Potential Transaction Splitting")
            reasons.append(
                f"{len(split_cluster)} payments to '{vinfo.get('name')}' in {month_key} sit just below the ₹{Config.APPROVAL_THRESHOLD_PAISE/100:,.0f} approval threshold."
            )
            matched_refs.extend([c["transaction_id"] for c in split_cluster if c["transaction_id"] != tx["transaction_id"]])

        raw_total = dup_score + ml_score + budget_score + vendor_score + approval_score
        # Apply documented critical-rule floor only when real violations exist
        final_score = min(100, max(raw_total, critical_floor))
        level = risk_level_from_score(final_score)

        db.execute(
            "UPDATE financial_transactions SET risk_score = ?, risk_level = ? WHERE id = ?",
            (final_score, level, tx["id"]),
        )

        if final_score >= 30 and reasons:
            flagged_count += 1
            primary_cat = categories[0] if categories else "Financial Irregularity Indicator"
            fp = _make_fingerprint("transaction", tx["id"], "risk_scan")
            actual_val = f"Paid ₹{paid/100:,.2f} (Invoice ₹{inv_amt/100:,.2f})"
            bench_val = (
                f"Peer Mean ₹{ml_info['z_res']['mean']:,.2f}"
                if ml_info.get("z_res", {}).get("applicable")
                else f"Released ₹{rel_paise/100:,.2f}"
            )
            exposure_paise = paid if dup_score >= 20 or budget_score >= 18 else max(0, paid - inv_amt)
            if exposure_paise == 0:
                exposure_paise = paid

            rec_action = (
                "Escalate immediately to senior audit officer; verify invoice, work order, and sanction release before further disbursement."
                if final_score >= 60
                else "Review supporting voucher, approval reference, and peer-group benchmark; record officer verification note."
            )
            evidence["components"] = {
                "duplicate": dup_score,
                "ml_anomaly": ml_score,
                "budget_deviation": budget_score,
                "vendor_risk": vendor_score,
                "approval_irregularity": approval_score,
                "critical_floor_applied": critical_floor if critical_floor > raw_total else None,
            }
            aid = _upsert_alert(
                db,
                {
                    "fingerprint": fp,
                    "target_type": "transaction",
                    "target_id": tx["id"],
                    "transaction_pk": tx["id"],
                    "project_id": pid,
                    "department_id": tx["department_id"],
                    "vendor_id": vid,
                    "risk_score": final_score,
                    "risk_level": level,
                    "duplicate_score": dup_score,
                    "ml_score": ml_score,
                    "budget_score": budget_score,
                    "vendor_score": vendor_score,
                    "approval_score": approval_score,
                    "detection_method": " + ".join(sorted(methods)),
                    "anomaly_category": primary_cat,
                    "reasons_json": json.dumps(reasons),
                    "supporting_evidence_json": json.dumps(evidence),
                    "actual_value": actual_val,
                    "benchmark_value": bench_val,
                    "matched_refs_json": json.dumps(sorted(set(matched_refs))),
                    "recommended_action": rec_action,
                    "exposure_paise": exposure_paise,
                },
            )
            alert_ids.append(aid)

    db.commit()
    return {
        "evaluated_transactions": len(tx_rows),
        "flagged_transactions": flagged_count,
        "upserted_alerts": len(alert_ids),
    }


def record_blocked_duplicate_alert(db: sqlite3.Connection, batch_id: int, staging_id: int, row_data: dict, dup_res: dict) -> int:
    """Create a Critical/High risk alert for a blocked duplicate payment attempt preserved in staging."""
    tx_id = row_data.get("transaction_id") or f"STG-{staging_id}"
    fp = _make_fingerprint("staging_duplicate", staging_id, "blocked_duplicate")
    paid_paise = int(row_data.get("paid_amount_paise") or 0)
    reasons = [m["reason"] for m in dup_res["matches"]] or [dup_res["block_reason"] or "Duplicate payment attempt blocked."]
    matched_refs = [m["original_ref"] for m in dup_res["matches"]]
    return _upsert_alert(
        db,
        {
            "fingerprint": fp,
            "target_type": "staging_duplicate",
            "target_id": staging_id,
            "transaction_pk": None,
            "project_id": row_data.get("project_id"),
            "department_id": row_data.get("department_id"),
            "vendor_id": row_data.get("vendor_id"),
            "risk_score": 88,
            "risk_level": "Critical",
            "duplicate_score": 30,
            "ml_score": 0,
            "budget_score": 0,
            "vendor_score": 0,
            "approval_score": 10,
            "detection_method": "Duplicate Screening Gate (Blocked Before Commit)",
            "anomaly_category": "Blocked Duplicate Payment Attempt",
            "reasons_json": json.dumps(reasons),
            "supporting_evidence_json": json.dumps({"batch_id": batch_id, "staging_id": staging_id, "matches": dup_res["matches"]}),
            "actual_value": f"Attempted ₹{paid_paise/100:,.2f} ({tx_id})",
            "benchmark_value": f"Original committed: {', '.join(matched_refs)}",
            "matched_refs_json": json.dumps(matched_refs),
            "recommended_action": "Investigate duplicate import attempt in Import Staging; confirm whether resubmission was clerical error or intentional double billing.",
            "exposure_paise": paid_paise,
        },
    )


def compute_model_evaluation(db: sqlite3.Connection, score_threshold: int = 30) -> dict:
    """
    Compute real Precision, Recall, F1, TP, FP, FN, TN against isolated ground_truth_labels.
    Never invents metrics; returns unavailable if no labels exist.
    """
    labels = db.execute("SELECT transaction_id, expected_flagged, anomaly_type FROM ground_truth_labels").fetchall()
    if not labels:
        return {"available": False, "message": "No labeled synthetic evaluation records present."}

    tx_scores = {
        r["transaction_id"]: r["risk_score"]
        for r in db.execute("SELECT transaction_id, risk_score FROM financial_transactions").fetchall()
    }

    tp = fp = fn = tn = 0
    evaluated = 0
    by_type: dict[str, dict] = defaultdict(lambda: {"total": 0, "detected": 0})

    for lbl in labels:
        tid = lbl["transaction_id"]
        if tid not in tx_scores:
            continue
        evaluated += 1
        actual = int(lbl["expected_flagged"])
        predicted = 1 if tx_scores[tid] >= score_threshold else 0
        atype = lbl["anomaly_type"]
        by_type[atype]["total"] += 1
        if predicted == 1:
            by_type[atype]["detected"] += 1

        if actual == 1 and predicted == 1:
            tp += 1
        elif actual == 0 and predicted == 1:
            fp += 1
        elif actual == 1 and predicted == 0:
            fn += 1
        else:
            tn += 1

    if evaluated == 0:
        return {"available": False, "message": "Labeled transaction IDs do not match committed transactions."}

    precision = round(tp / (tp + fp), 4) if (tp + fp) > 0 else 0.0
    recall = round(tp / (tp + fn), 4) if (tp + fn) > 0 else 0.0
    f1 = round((2 * precision * recall) / (precision + recall), 4) if (precision + recall) > 0 else 0.0

    return {
        "available": True,
        "score_threshold": score_threshold,
        "evaluated_records": evaluated,
        "true_positives": tp,
        "false_positives": fp,
        "false_negatives": fn,
        "true_negatives": tn,
        "precision": precision,
        "recall": recall,
        "f1_score": f1,
        "breakdown": dict(by_type),
    }
