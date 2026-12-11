"""
Intelligent Duplicate-Record Screening Engine for FIRST RUPEE.
Normalizes invoice numbers and vendor names, distinguishes exact/blocking duplicates,
fuzzy invoice/vendor variations, same-vendor/amount/window duplicates, partial payments,
and invoice overpayments.
"""

import difflib
import re
from datetime import datetime


_LEGAL_SUFFIX_RE = re.compile(
    r"\b(pvt|private|ltd|limited|llp|inc|corp|corporation|co|company|infra|enterprises|enterprise|traders|services|solutions)\b",
    re.IGNORECASE,
)


def normalize_invoice_number(inv: str | None) -> str:
    """Strip whitespace, dashes, slashes, underscores, and case-fold invoice references."""
    if not inv:
        return ""
    return re.sub(r"[^A-Z0-9]", "", str(inv).upper())


def normalize_vendor_name(name: str | None) -> str:
    """Lowercase, strip punctuation and common legal suffixes for fuzzy matching."""
    if not name:
        return ""
    cleaned = re.sub(r"[^a-zA-Z0-9\s]", " ", str(name).lower())
    cleaned = _LEGAL_SUFFIX_RE.sub(" ", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


def _parse_date(date_str: str | None):
    if not date_str:
        return None
    try:
        return datetime.strptime(str(date_str).strip()[:10], "%Y-%m-%d").date()
    except ValueError:
        return None


def _similarity(a: str, b: str) -> float:
    if not a or not b:
        return 0.0
    return difflib.SequenceMatcher(None, a, b).ratio()


def screen_incoming_row(
    candidate: dict,
    existing_txs: list[dict],
    vendors_by_id: dict[int, dict],
) -> dict:
    """
    Screen a candidate incoming transaction against existing committed records.
    Returns:
      - is_blocking_duplicate: bool (exact transaction_id or payment_reference)
      - block_reason: str | None
      - duplicate_points: int (0..30)
      - matches: list[dict] (evidence for alerts / staging)
    """
    tx_id = (candidate.get("transaction_id") or "").strip()
    pay_ref = (candidate.get("payment_reference") or "").strip()
    inv_raw = (candidate.get("invoice_number") or "").strip()
    norm_inv = normalize_invoice_number(inv_raw)
    vendor_id = candidate.get("vendor_id")
    vendor_name = candidate.get("vendor_name") or (vendors_by_id.get(vendor_id, {}).get("name", ""))
    norm_vname = normalize_vendor_name(vendor_name)
    paid_paise = int(candidate.get("paid_amount_paise") or 0)
    inv_paise = int(candidate.get("invoice_amount_paise") or 0)
    tx_date = _parse_date(candidate.get("transaction_date"))
    is_partial = bool(candidate.get("is_partial_payment"))
    is_recurring = bool(candidate.get("is_recurring_legitimate"))

    matches = []
    is_blocking = False
    block_reason = None
    dup_points = 0

    # Accumulate paid amount against same (vendor_id, norm_inv)
    prior_same_inv_paise = 0
    prior_same_inv_refs = []

    for ex in existing_txs:
        if ex.get("id") == candidate.get("id"):
            continue
        ex_tx_id = ex["transaction_id"]
        ex_pay_ref = ex["payment_reference"]
        ex_inv_raw = ex["invoice_number"]
        ex_norm_inv = ex["normalized_invoice_number"] or normalize_invoice_number(ex_inv_raw)
        ex_vid = ex["vendor_id"]
        ex_vname = vendors_by_id.get(ex_vid, {}).get("name", "")
        ex_norm_vname = vendors_by_id.get(ex_vid, {}).get("normalized_name") or normalize_vendor_name(ex_vname)
        ex_paid = int(ex["paid_amount_paise"] or 0)
        ex_date = _parse_date(ex["transaction_date"])

        # 1. Exact duplicate transaction ID or payment reference -> BLOCK from double posting
        if tx_id and ex_tx_id == tx_id:
            is_blocking = True
            block_reason = f"Duplicate transaction_id '{tx_id}' already committed."
            dup_points = 30
            matches.append({
                "match_type": "Exact Duplicate Transaction ID",
                "original_ref": ex_tx_id,
                "matching_ref": tx_id,
                "matching_fields": ["transaction_id"],
                "similarity_score": 1.0,
                "reason": block_reason,
                "exposure_paise": paid_paise,
            })
            break

        if pay_ref and ex_pay_ref == pay_ref:
            is_blocking = True
            block_reason = f"Repeated payment_reference '{pay_ref}' already committed (TX {ex_tx_id})."
            dup_points = 30
            matches.append({
                "match_type": "Repeated Payment Reference",
                "original_ref": f"{ex_tx_id} ({ex_pay_ref})",
                "matching_ref": f"{tx_id} ({pay_ref})",
                "matching_fields": ["payment_reference"],
                "similarity_score": 1.0,
                "reason": block_reason,
                "exposure_paise": paid_paise,
            })
            break

        # 2. Same vendor + exact normalized invoice number
        if vendor_id and ex_vid == vendor_id and norm_inv and ex_norm_inv == norm_inv:
            prior_same_inv_paise += ex_paid
            prior_same_inv_refs.append(ex_tx_id)
            if not is_partial and not ex.get("is_partial_payment"):
                dup_points = max(dup_points, 28)
                matches.append({
                    "match_type": "Duplicate Invoice for Same Vendor",
                    "original_ref": f"{ex_tx_id} (Inv {ex_inv_raw})",
                    "matching_ref": f"{tx_id} (Inv {inv_raw})",
                    "matching_fields": ["vendor", "normalized_invoice_number"],
                    "similarity_score": 1.0,
                    "reason": f"Invoice '{inv_raw}' was already billed by vendor '{vendor_name}' in {ex_tx_id}.",
                    "exposure_paise": paid_paise,
                })

        # 3. Fuzzy invoice variation for same vendor (e.g., INV-2026-014 vs INV-2026-014A or INV/2026/014)
        elif vendor_id and ex_vid == vendor_id and norm_inv and ex_norm_inv and norm_inv != ex_norm_inv:
            inv_sim = _similarity(norm_inv, ex_norm_inv)
            if inv_sim >= 0.85 and abs(paid_paise - ex_paid) <= max(100, int(0.05 * max(paid_paise, 1))):
                dup_points = max(dup_points, 24)
                matches.append({
                    "match_type": "Modified Invoice Reference Variation",
                    "original_ref": f"{ex_tx_id} (Inv {ex_inv_raw})",
                    "matching_ref": f"{tx_id} (Inv {inv_raw})",
                    "matching_fields": ["vendor", "invoice_number_fuzzy", "amount"],
                    "similarity_score": round(inv_sim, 3),
                    "reason": f"Near-identical invoice '{inv_raw}' vs '{ex_inv_raw}' ({inv_sim:.0%} match) for same vendor and amount.",
                    "exposure_paise": paid_paise,
                })

        # 4. Similar vendor name + exact/similar invoice or same amount within 7 days
        elif norm_vname and ex_norm_vname and ex_vid != vendor_id:
            v_sim = _similarity(norm_vname, ex_norm_vname)
            if v_sim >= 0.84:
                inv_sim = _similarity(norm_inv, ex_norm_inv) if (norm_inv and ex_norm_inv) else 0.0
                days_diff = abs((tx_date - ex_date).days) if (tx_date and ex_date) else 999
                if inv_sim >= 0.85 or (paid_paise == ex_paid and days_diff <= 7):
                    dup_points = max(dup_points, 22)
                    matches.append({
                        "match_type": "Similar Vendor Name & Matching Billing",
                        "original_ref": f"{ex_tx_id} ({ex_vname})",
                        "matching_ref": f"{tx_id} ({vendor_name})",
                        "matching_fields": ["vendor_name_fuzzy", "amount" if paid_paise == ex_paid else "invoice_number"],
                        "similarity_score": round(max(v_sim, inv_sim), 3),
                        "reason": f"Vendor '{vendor_name}' closely matches '{ex_vname}' ({v_sim:.0%}) with matching invoice/amount within {days_diff}d.",
                        "exposure_paise": paid_paise,
                    })

        # 5. Same vendor, same amount, close dates (<= 7 days), not flagged as legitimate recurring
        if (
            vendor_id
            and ex_vid == vendor_id
            and paid_paise > 0
            and paid_paise == ex_paid
            and not is_recurring
            and not ex.get("is_recurring_legitimate")
            and not is_partial
        ):
            days_diff = abs((tx_date - ex_date).days) if (tx_date and ex_date) else 999
            if days_diff <= 7 and norm_inv != ex_norm_inv:
                dup_points = max(dup_points, 18)
                matches.append({
                    "match_type": "Same Vendor, Same Amount & Close Dates",
                    "original_ref": f"{ex_tx_id} ({ex['transaction_date']})",
                    "matching_ref": f"{tx_id} ({candidate.get('transaction_date')})",
                    "matching_fields": ["vendor", "paid_amount", "transaction_date_window"],
                    "similarity_score": 0.90,
                    "reason": f"Identical payment amount ₹{paid_paise/100:,.2f} to '{vendor_name}' within {days_diff} day(s) of {ex_tx_id}.",
                    "exposure_paise": paid_paise,
                })

    # 6. Multiple payments against same invoice exceeding invoice approved amount
    if prior_same_inv_paise > 0 and inv_paise > 0 and (prior_same_inv_paise + paid_paise) > inv_paise:
        excess = (prior_same_inv_paise + paid_paise) - inv_paise
        dup_points = max(dup_points, 25)
        matches.append({
            "match_type": "Cumulative Invoice Overpayment",
            "original_ref": ", ".join(prior_same_inv_refs[:3]),
            "matching_ref": tx_id,
            "matching_fields": ["vendor", "normalized_invoice_number", "cumulative_paid_gt_invoice"],
            "similarity_score": 1.0,
            "reason": f"Cumulative payments against invoice '{inv_raw}' total ₹{(prior_same_inv_paise + paid_paise)/100:,.2f}, exceeding invoice amount ₹{inv_paise/100:,.2f} by ₹{excess/100:,.2f}.",
            "exposure_paise": excess,
        })

    return {
        "is_blocking_duplicate": is_blocking,
        "block_reason": block_reason,
        "duplicate_points": min(30, dup_points),
        "matches": matches,
    }
