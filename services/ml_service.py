"""
Custom Machine Learning Module for FIRST-RUPEE.
Implemented purely in Python using the standard library (math, statistics, random).
No external ML frameworks (no scikit-learn, TensorFlow, or PyTorch).

Important: An anomaly is an indication that information needs further examination.
It is NOT proof of corruption, fraud, or wrongdoing.
"""

import json
import math
import random
import statistics


# ---------------------------------------------------------------------------
# 1. Statistical Anomaly Detection (Z-Score & IQR)
# ---------------------------------------------------------------------------

def z_score_check(population: list[float], value: float, threshold: float = 2.5) -> dict:
    """Compute Z-score of `value` relative to `population`."""
    if len(population) < 3:
        return {"applicable": False, "reason": "Insufficient comparable records (need >= 3)."}
    mean_val = statistics.mean(population)
    stdev_val = statistics.stdev(population)
    if stdev_val == 0:
        return {"applicable": False, "reason": "Zero variance across comparable records."}
    z = (value - mean_val) / stdev_val
    return {
        "applicable": True,
        "is_anomaly": abs(z) >= threshold,
        "z_score": round(z, 3),
        "mean": round(mean_val, 2),
        "stdev": round(stdev_val, 2),
        "threshold": threshold,
    }


def iqr_check(population: list[float], value: float) -> dict:
    """Compute Interquartile Range (IQR) outlier bounds for `value`."""
    if len(population) < 4:
        return {"applicable": False, "reason": "Insufficient comparable records for IQR (need >= 4)."}
    sorted_vals = sorted(population)
    n = len(sorted_vals)
    q1 = statistics.median(sorted_vals[: n // 2])
    q3 = statistics.median(sorted_vals[(n + 1) // 2 :])
    iqr = q3 - q1
    lower = q1 - 1.5 * iqr
    upper = q3 + 1.5 * iqr
    is_outlier = (value < lower) or (value > upper)
    return {
        "applicable": True,
        "is_anomaly": is_outlier,
        "q1": round(q1, 2),
        "q3": round(q3, 2),
        "iqr": round(iqr, 2),
        "lower_bound": round(lower, 2),
        "upper_bound": round(upper, 2),
    }


# ---------------------------------------------------------------------------
# 2. Custom Isolation Forest (Pure Python)
# ---------------------------------------------------------------------------

def _c_factor(n: int) -> float:
    """Average path length of unsuccessful search in a Binary Search Tree."""
    if n <= 1:
        return 0.0
    if n == 2:
        return 1.0
    return 2.0 * (math.log(n - 1) + 0.5772156649) - (2.0 * (n - 1) / n)


class _IsolationNode:
    __slots__ = ("split_attr", "split_val", "left", "right", "size")

    def __init__(self, size: int, split_attr=None, split_val=None, left=None, right=None):
        self.size = size
        self.split_attr = split_attr
        self.split_val = split_val
        self.left = left
        self.right = right


def _build_itree(data: list[list[float]], depth: int, max_depth: int, rng: random.Random) -> _IsolationNode:
    n = len(data)
    if depth >= max_depth or n <= 1:
        return _IsolationNode(size=n)

    num_features = len(data[0])
    features = list(range(num_features))
    rng.shuffle(features)

    for attr in features:
        col = [row[attr] for row in data]
        min_v, max_v = min(col), max(col)
        if min_v < max_v:
            split_val = rng.uniform(min_v, max_v)
            left_data = [row for row in data if row[attr] < split_val]
            right_data = [row for row in data if row[attr] >= split_val]
            return _IsolationNode(
                size=n,
                split_attr=attr,
                split_val=split_val,
                left=_build_itree(left_data, depth + 1, max_depth, rng),
                right=_build_itree(right_data, depth + 1, max_depth, rng),
            )
    return _IsolationNode(size=n)


def _path_length(point: list[float], node: _IsolationNode, depth: int) -> float:
    if node.left is None or node.right is None:
        return depth + _c_factor(node.size)
    if point[node.split_attr] < node.split_val:
        return _path_length(point, node.left, depth + 1)
    return _path_length(point, node.right, depth + 1)


class CustomIsolationForest:
    """Pure-Python Isolation Forest for multi-dimensional financial anomaly scoring."""

    def __init__(self, n_trees: int = 50, sample_size: int = 64, seed: int = 42):
        self.n_trees = n_trees
        self.sample_size = sample_size
        self.rng = random.Random(seed)
        self.trees: list[_IsolationNode] = []
        self.n_train = 0

    def fit(self, X: list[list[float]]):
        self.n_train = len(X)
        if self.n_train < 4:
            self.trees = []
            return
        sub_n = min(self.sample_size, self.n_train)
        max_depth = math.ceil(math.log2(max(sub_n, 2)))
        self.trees = []
        for _ in range(self.n_trees):
            sample = self.rng.sample(X, sub_n)
            self.trees.append(_build_itree(sample, 0, max_depth, self.rng))

    def score(self, point: list[float]) -> float:
        if not self.trees:
            return 0.5
        avg_h = sum(_path_length(point, t, 0) for t in self.trees) / len(self.trees)
        c = _c_factor(min(self.sample_size, self.n_train))
        if c == 0:
            return 0.5
        return round(2.0 ** (-avg_h / c), 4)


# ---------------------------------------------------------------------------
# 3. Submission & Financial Anomaly Analysis
# ---------------------------------------------------------------------------

def analyse_submission_anomalies(db, submission: dict) -> list[dict]:
    """
    Run Z-score, IQR, and Custom Isolation Forest checks on a User submission
    compared against compatible published financial records.
    """
    alerts = []
    rows = db.execute(
        """SELECT allocated_amount, sanctioned_amount, released_amount, expenditure_amount
           FROM financial_records
           WHERE is_published = 1 AND released_amount IS NOT NULL AND expenditure_amount IS NOT NULL"""
    ).fetchall()

    exp = submission.get("expenditure_amount")
    rel = submission.get("released_amount")
    alloc = submission.get("allocated_amount")
    sanc = submission.get("sanctioned_amount")

    # Check 1: Expenditure vs Released ratio
    if exp is not None and rel is not None and rel > 0:
        ratio = exp / rel
        if ratio > 1.05:
            alerts.append({
                "algorithm": "Financial Ratio Rule + Statistical Check",
                "anomaly_category": "Expenditure Exceeds Released Funds",
                "severity": "High",
                "detection_reason": f"Expenditure-to-released ratio is {ratio:.2f} (exceeds 1.05), indicating reported spending exceeds released funds for the period.",
                "supporting_values": json.dumps({"released": rel, "expenditure": exp, "ratio": round(ratio, 3)}),
                "input_summary": f"Released=₹{rel:,.2f}, Expenditure=₹{exp:,.2f}",
                "limitations": "Does not account for prior-period carry-forward balances if not separately recorded. Requires human review.",
            })

    if len(rows) >= 4 and exp is not None:
        exp_pop = [float(r["expenditure_amount"]) for r in rows if r["expenditure_amount"] is not None]
        z_res = z_score_check(exp_pop, float(exp))
        if z_res.get("applicable") and z_res.get("is_anomaly"):
            alerts.append({
                "algorithm": "Custom Z-Score Detector",
                "anomaly_category": "Unusual Expenditure Magnitude",
                "severity": "Medium",
                "detection_reason": f"Submitted expenditure (₹{exp:,.2f}) has Z-score {z_res['z_score']} relative to published records (mean ₹{z_res['mean']:,.2f}).",
                "supporting_values": json.dumps(z_res),
                "input_summary": f"Compared against {len(exp_pop)} published financial records.",
                "limitations": "Large infrastructure projects naturally have higher expenditure than smaller schemes; Z-score is scale-sensitive.",
            })

        iqr_res = iqr_check(exp_pop, float(exp))
        if iqr_res.get("applicable") and iqr_res.get("is_anomaly"):
            alerts.append({
                "algorithm": "Custom Interquartile Range (IQR) Detector",
                "anomaly_category": "Expenditure Outside IQR Bounds",
                "severity": "Medium",
                "detection_reason": f"Submitted expenditure (₹{exp:,.2f}) falls outside [₹{iqr_res['lower_bound']:,.2f}, ₹{iqr_res['upper_bound']:,.2f}].",
                "supporting_values": json.dumps(iqr_res),
                "input_summary": f"Compared against {len(exp_pop)} published financial records.",
                "limitations": "IQR flags statistical outliers regardless of project scale or department type.",
            })

    # Check 2: Custom Isolation Forest on multi-dimensional financial vector
    if len(rows) >= 6 and all(v is not None for v in (alloc, sanc, rel, exp)):
        X = []
        for r in rows:
            a = float(r["allocated_amount"] or 0)
            s = float(r["sanctioned_amount"] or 0)
            rl = float(r["released_amount"] or 0)
            ex = float(r["expenditure_amount"] or 0)
            util = (ex / rl) if rl > 0 else 0.0
            X.append([a, s, rl, ex, util])

        iso = CustomIsolationForest(n_trees=60, sample_size=32, seed=42)
        iso.fit(X)
        u_sub = (float(exp) / float(rel)) if float(rel) > 0 else 0.0
        score = iso.score([float(alloc), float(sanc), float(rel), float(exp), u_sub])
        if score >= 0.62:
            alerts.append({
                "algorithm": "Custom Isolation Forest (Pure Python)",
                "anomaly_category": "Multi-Dimensional Financial Pattern Outlier",
                "severity": "High" if score >= 0.72 else "Medium",
                "detection_reason": f"Isolation Forest anomaly score {score} (>= 0.62 threshold) across [Allocated, Sanctioned, Released, Expenditure, Utilisation Ratio].",
                "supporting_values": json.dumps({"isolation_score": score, "utilisation_ratio": round(u_sub, 3)}),
                "input_summary": f"Trained on {len(X)} compatible financial records.",
                "limitations": "Isolation Forest identifies unusual combinations, not wrongdoing. Small sample size may increase sensitivity.",
            })

    return alerts


def save_ml_alerts(db, target_type: str, target_id: int, alerts: list[dict]):
    """Save ML alerts for a target record."""
    db.execute(
        "DELETE FROM ml_alerts WHERE target_type = ? AND target_id = ? AND review_status = 'Pending Review'",
        (target_type, target_id),
    )
    for a in alerts:
        db.execute(
            """INSERT INTO ml_alerts
               (target_type, target_id, algorithm, anomaly_category, severity,
                detection_reason, supporting_values, input_summary, limitations)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                target_type,
                target_id,
                a["algorithm"],
                a["anomaly_category"],
                a["severity"],
                a["detection_reason"],
                a["supporting_values"],
                a["input_summary"],
                a["limitations"],
            ),
        )
    db.commit()


# ---------------------------------------------------------------------------
# 4. Custom Random Forest for Project Delay Prediction (Pure Python)
# ---------------------------------------------------------------------------

class _DTNode:
    __slots__ = ("feature", "threshold", "left", "right", "prediction", "prob_delay")

    def __init__(self, feature=None, threshold=None, left=None, right=None, prediction=None, prob_delay=0.0):
        self.feature = feature
        self.threshold = threshold
        self.left = left
        self.right = right
        self.prediction = prediction
        self.prob_delay = prob_delay


def _gini(labels: list[int]) -> float:
    if not labels:
        return 0.0
    p1 = sum(labels) / len(labels)
    p0 = 1.0 - p1
    return 1.0 - (p1 * p1 + p0 * p0)


def _build_dt(X: list[list[float]], y: list[int], depth: int, max_depth: int, rng: random.Random) -> _DTNode:
    n = len(y)
    prob = sum(y) / n if n else 0.0
    pred = 1 if prob >= 0.5 else 0
    if depth >= max_depth or n < 3 or len(set(y)) == 1:
        return _DTNode(prediction=pred, prob_delay=prob)

    n_features = len(X[0])
    k = max(1, int(math.sqrt(n_features)))
    cand_features = rng.sample(range(n_features), k)

    best_gain = 0.0
    best_feat = None
    best_thresh = None
    parent_gini = _gini(y)

    for f in cand_features:
        vals = sorted(set(row[f] for row in X))
        if len(vals) < 2:
            continue
        for i in range(len(vals) - 1):
            thresh = (vals[i] + vals[i + 1]) / 2.0
            left_y = [y[j] for j in range(n) if X[j][f] <= thresh]
            right_y = [y[j] for j in range(n) if X[j][f] > thresh]
            if not left_y or not right_y:
                continue
            weighted_gini = (len(left_y) / n) * _gini(left_y) + (len(right_y) / n) * _gini(right_y)
            gain = parent_gini - weighted_gini
            if gain > best_gain:
                best_gain = gain
                best_feat = f
                best_thresh = thresh

    if best_feat is None:
        return _DTNode(prediction=pred, prob_delay=prob)

    left_idx = [j for j in range(n) if X[j][best_feat] <= best_thresh]
    right_idx = [j for j in range(n) if X[j][best_feat] > best_thresh]
    return _DTNode(
        feature=best_feat,
        threshold=best_thresh,
        left=_build_dt([X[j] for j in left_idx], [y[j] for j in left_idx], depth + 1, max_depth, rng),
        right=_build_dt([X[j] for j in right_idx], [y[j] for j in right_idx], depth + 1, max_depth, rng),
        prediction=pred,
        prob_delay=prob,
    )


def _predict_dt(node: _DTNode, row: list[float]) -> float:
    if node.prediction is not None and node.left is None:
        return node.prob_delay
    if row[node.feature] <= node.threshold:
        return _predict_dt(node.left, row)
    return _predict_dt(node.right, row)


def predict_project_delays(db) -> dict:
    """
    Train a custom Random Forest on historical Completed (0) vs Delayed (1) projects
    and estimate delay risk for active 'In Progress' / 'Planned' projects.
    If insufficient training data (< 8 labeled records or single class), refuses to fabricate a model.
    """
    rows = db.execute(
        """SELECT p.id, p.project_code, p.name, p.status, p.progress_percent,
                  p.start_date, p.expected_completion_date,
                  COALESCE(SUM(f.allocated_amount), 0) AS alloc,
                  COALESCE(SUM(f.released_amount), 0) AS rel,
                  COALESCE(SUM(f.expenditure_amount), 0) AS exp
           FROM projects p
           LEFT JOIN financial_records f ON f.project_id = p.id AND f.is_published = 1
           WHERE p.is_published = 1
           GROUP BY p.id"""
    ).fetchall()

    train_X, train_y = [], []
    active_projects = []

    for r in rows:
        alloc = float(r["alloc"] or 0)
        rel = float(r["rel"] or 0)
        exp = float(r["exp"] or 0)
        rel_ratio = (rel / alloc) if alloc > 0 else 0.0
        util_ratio = (exp / rel) if rel > 0 else 0.0
        prog = float(r["progress_percent"] or 0)
        feats = [prog, rel_ratio, util_ratio, alloc / 1e7]

        if r["status"] in ("Completed", "Delayed"):
            train_X.append(feats)
            train_y.append(1 if r["status"] == "Delayed" else 0)
        elif r["status"] in ("In Progress", "Planned"):
            active_projects.append((r, feats))

    if len(train_X) < 8 or len(set(train_y)) < 2:
        return {
            "available": False,
            "algorithm": "Custom Random Forest Classifier (Pure Python)",
            "message": (
                f"Delay prediction is currently unavailable due to insufficient historical training data "
                f"(found {len(train_X)} labeled historical records across {len(set(train_y))} outcome class(es); "
                f"at least 8 records covering both Completed and Delayed outcomes are required)."
            ),
            "predictions": [],
            "limitations": "Model will not be fabricated without sufficient labeled historical outcomes.",
        }

    rng = random.Random(42)
    n_trees = 15
    trees = []
    n = len(train_X)
    for _ in range(n_trees):
        idxs = [rng.randrange(n) for _ in range(n)]
        trees.append(_build_dt([train_X[i] for i in idxs], [train_y[i] for i in idxs], 0, 4, rng))

    predictions = []
    for r, feats in active_projects:
        avg_prob = sum(_predict_dt(t, feats) for t in trees) / len(trees)
        risk = "High" if avg_prob >= 0.65 else ("Medium" if avg_prob >= 0.4 else "Low")
        predictions.append({
            "project_id": r["id"],
            "project_code": r["project_code"],
            "project_name": r["name"],
            "current_status": r["status"],
            "progress_percent": r["progress_percent"],
            "estimated_delay_probability": round(avg_prob * 100, 1),
            "risk_level": risk,
            "indicators": f"Progress: {r['progress_percent']}%, Release/Alloc: {feats[1]:.2f}, Utilisation: {feats[2]:.2f}",
        })

    predictions.sort(key=lambda x: x["estimated_delay_probability"], reverse=True)
    return {
        "available": True,
        "algorithm": "Custom Random Forest Classifier (15 Decision Trees, Gini Impurity, Pure Python)",
        "training_records": len(train_X),
        "delayed_count": sum(train_y),
        "completed_count": len(train_y) - sum(train_y),
        "predictions": predictions,
        "limitations": (
            "Estimates are derived from historical progress and financial ratios only. "
            "External factors (monsoon, land acquisition, regulatory clearances) are not modeled. "
            "Not an official schedule forecast."
        ),
    }


# ---------------------------------------------------------------------------
# 5. Custom Linear Regression for Fund Utilisation Prediction (Pure Python)
# ---------------------------------------------------------------------------

def predict_fund_utilisation(db, scheme_id=None) -> dict:
    """
    Fit a custom Ordinary Least Squares (OLS) Linear Regression model over
    compatible historical financial years (where both released & expenditure > 0)
    to estimate fund utilisation trends.
    """
    query = """
        SELECT financial_year,
               SUM(released_amount) AS total_rel,
               SUM(expenditure_amount) AS total_exp
        FROM financial_records
        WHERE is_published = 1
          AND released_amount IS NOT NULL AND released_amount > 0
          AND expenditure_amount IS NOT NULL
    """
    params = []
    if scheme_id:
        query += " AND scheme_id = ?"
        params.append(scheme_id)
    query += " GROUP BY financial_year ORDER BY financial_year ASC"

    rows = db.execute(query, params).fetchall()
    historical = []
    for r in rows:
        rel = float(r["total_rel"])
        exp = float(r["total_exp"])
        if rel > 0:
            util_pct = min(round((exp / rel) * 100.0, 2), 150.0)
            historical.append({
                "financial_year": r["financial_year"],
                "released": round(rel, 2),
                "expenditure": round(exp, 2),
                "utilisation_pct": util_pct,
            })

    if len(historical) < 3:
        return {
            "available": False,
            "algorithm": "Custom OLS Linear Regression (Pure Python)",
            "message": (
                f"Fund utilisation trend prediction is unavailable due to insufficient compatible "
                f"multi-year financial records (found {len(historical)} year(s); need >= 3)."
            ),
            "historical": historical,
            "estimates": [],
            "limitations": "Insufficient historical periods to fit a reliable linear trend.",
        }

    xs = [float(i) for i in range(len(historical))]
    ys = [h["utilisation_pct"] for h in historical]
    x_mean = statistics.mean(xs)
    y_mean = statistics.mean(ys)

    denom = sum((x - x_mean) ** 2 for x in xs)
    if denom == 0:
        slope = 0.0
    else:
        slope = sum((x - x_mean) * (y - y_mean) for x, y in zip(xs, ys)) / denom
    intercept = y_mean - slope * x_mean

    # R-squared
    ss_tot = sum((y - y_mean) ** 2 for y in ys)
    ss_res = sum((y - (slope * x + intercept)) ** 2 for x, y in zip(xs, ys))
    r_squared = round(1.0 - (ss_res / ss_tot), 3) if ss_tot > 0 else 1.0

    last_fy = historical[-1]["financial_year"]
    try:
        start_yr = int(last_fy.split("-")[0])
    except ValueError:
        start_yr = 2025

    estimates = []
    for step in (1, 2):
        next_x = len(historical) - 1 + step
        pred_pct = max(0.0, min(100.0, round(slope * next_x + intercept, 2)))
        fy_label = f"{start_yr + step}-{str(start_yr + step + 1)[-2:]}"
        estimates.append({
            "financial_year": fy_label,
            "estimated_utilisation_pct": pred_pct,
            "label": "Estimate (Not Official Financial Figure)",
        })

    return {
        "available": True,
        "algorithm": "Custom Ordinary Least Squares (OLS) Linear Regression (Pure Python)",
        "historical": historical,
        "estimates": estimates,
        "slope_per_year": round(slope, 3),
        "r_squared": r_squared,
        "prediction_period": f"{estimates[0]['financial_year']} to {estimates[-1]['financial_year']}",
        "limitations": (
            "Linear trend estimates assume historical utilisation patterns continue and are capped at [0%, 100%]. "
            "These are statistical estimates only — NOT official government budget or expenditure figures."
        ),
    }
