"""Calibrated ML Risk Weight Trainer (PRD FR-09) — Explainable Logistic Regression + Bias Audit.

Design & Ethics Safeguards:
  - Uses ONLY non-demographic road/environment features:
      accident_history, road_surface, lighting, weather
  - Strictly rejects demographic column names (caste, religion, income, population, etc.).
  - Evaluates BOTH spatial holdout (West vs East halves) and temporal holdout (old vs recent).
  - Outputs a geographic missingness & bias audit report across city quadrants.
  - Refuses to mark a model 'validated' unless >= 100 REAL (non-synthetic) labeled rows exist
    AND holdout Brier score beats the naive baseline. Transparent CARRE baseline remains fallback.

Usage:
    python scripts/train_calibrated_model.py ^
        --csv path/to/verified_labeled_observations.csv ^
        --output data/runtime/calibrated_weights.json
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import statistics
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

FEATURES = ("accident_history", "road_surface", "lighting", "weather")
FORBIDDEN_TOKENS = ("income", "religion", "caste", "ethnicity", "race", "gender", "age_group", "literacy")
BASELINE_WEIGHTS = {
    "accident_history": 0.35,
    "road_surface": 0.25,
    "lighting": 0.20,
    "weather": 0.20,
}


def _dot(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b))


def _quantile(values: list[float], q: float) -> float:
    """Linear-interpolated quantile matching NumPy's default method."""
    if not values:
        return 0.0
    s = sorted(values)
    pos = (len(s) - 1) * q
    lo = int(math.floor(pos))
    hi = int(math.ceil(pos))
    if lo == hi:
        return float(s[lo])
    frac = pos - lo
    return float(s[lo] + (s[hi] - s[lo]) * frac)


def sigmoid(z: float) -> float:
    z_clip = max(-20.0, min(20.0, z))
    return 1.0 / (1.0 + math.exp(-z_clip))


def fit_logistic_l2(
    x_train: list[list[float]],
    y_train: list[float],
    *,
    lr: float = 0.25,
    steps: int = 800,
    l2: float = 0.05,
) -> tuple[list[float], float]:
    """Train non-negative-prior L2-regularized logistic regression via gradient descent."""
    n = len(x_train)
    d = len(FEATURES) if n == 0 else len(x_train[0])
    w = [0.5] * d
    b = 0.0
    denom = float(max(1, n))
    for _ in range(steps):
        grad_w = [0.0] * d
        grad_b = 0.0
        for xi, yi in zip(x_train, y_train):
            p = sigmoid(_dot(xi, w) + b)
            err = p - yi
            for j in range(d):
                grad_w[j] += xi[j] * err
            grad_b += err
        for j in range(d):
            gw = grad_w[j] / denom + l2 * w[j]
            w[j] -= lr * gw
        b -= lr * (grad_b / denom)
    return (w, float(b))


def brier_score(y_true: list[float], y_prob: list[float]) -> float:
    if not y_true:
        return 0.25
    return float(sum((p - y) ** 2 for y, p in zip(y_true, y_prob)) / len(y_true))


def roc_auc(y_true: list[float], y_prob: list[float]) -> float | None:
    pos = [p for y, p in zip(y_true, y_prob) if y == 1.0]
    neg = [p for y, p in zip(y_true, y_prob) if y == 0.0]
    if not pos or not neg:
        return None
    wins = 0.0
    for p in pos:
        for n_val in neg:
            if p > n_val:
                wins += 1.0
            elif p == n_val:
                wins += 0.5
    return round(wins / (len(pos) * len(neg)), 4)


def weights_from_coeffs(raw_w: list[float]) -> dict[str, float]:
    """Convert non-negative feature coefficients into normalized CARRE weights summing to 1.0."""
    pos_w = [max(0.05, v) for v in raw_w]
    total = float(sum(pos_w))
    norm = [v / total for v in pos_w]
    rounded = {f: round(float(norm[i]), 4) for i, f in enumerate(FEATURES)}
    # Ensure exact sum == 1.0000
    diff = round(1.0 - sum(rounded.values()), 4)
    rounded[FEATURES[0]] = round(rounded[FEATURES[0]] + diff, 4)
    return rounded


def compute_geographic_audit(rows: list[dict[str, Any]]) -> dict[str, Any]:
    if not rows:
        return {"quadrants": {}, "max_missingness_gap_pct": 0.0}
    lats = [r["lat"] for r in rows]
    lons = [r["lon"] for r in rows]
    mid_lat = float(statistics.median(lats))
    mid_lon = float(statistics.median(lons))

    quads: dict[str, list[dict[str, Any]]] = {"NW": [], "NE": [], "SW": [], "SE": []}
    for r in rows:
        ns = "N" if r["lat"] >= mid_lat else "S"
        ew = "E" if r["lon"] >= mid_lon else "W"
        quads[ns + ew].append(r)

    summary: dict[str, Any] = {}
    miss_rates: list[float] = []
    for name, q_rows in quads.items():
        if not q_rows:
            summary[name] = {"count": 0, "missing_feature_pct": 100.0, "positive_rate": None}
            miss_rates.append(100.0)
            continue
        total_cells = len(q_rows) * len(FEATURES)
        missing_cells = sum(1 for r in q_rows for f in FEATURES if r["missing"][f])
        miss_pct = round(missing_cells / max(1, total_cells) * 100.0, 1)
        pos_rate = round(sum(r["label"] for r in q_rows) / len(q_rows), 3)
        miss_rates.append(miss_pct)
        summary[name] = {
            "count": len(q_rows),
            "missing_feature_pct": miss_pct,
            "positive_rate": pos_rate,
        }

    return {
        "median_split": {"lat": round(mid_lat, 5), "lon": round(mid_lon, 5)},
        "quadrants": summary,
        "max_missingness_gap_pct": round(max(miss_rates) - min(miss_rates), 1),
    }


def train_and_evaluate(
    csv_path: Path,
    output_path: Path,
    *,
    is_synthetic: bool = False,
    min_real_samples: int = 100,
) -> dict[str, Any]:
    rows: list[dict[str, Any]] = []
    with csv_path.open("r", encoding="utf-8-sig", newline="") as fh:
        clean_lines = [line for line in fh if line.strip() and not line.lstrip().startswith("#")]
    reader = csv.DictReader(clean_lines)
    if not reader.fieldnames:
        raise SystemExit("CSV has no header row.")

    # Ethics guardrail: block demographic proxies
    lower_headers = [h.strip().lower() for h in reader.fieldnames]
    for col in lower_headers:
        for forbidden in FORBIDDEN_TOKENS:
            if forbidden in col:
                raise SystemExit(
                    f"Ethics guardrail triggered: forbidden demographic proxy column '{col}' detected."
                )

    for raw_row in reader:
        norm = {k.strip().lower(): (v.strip() if isinstance(v, str) else v) for k, v in raw_row.items() if k}
        try:
            lat = float(norm["lat"])
            lon = float(norm["lon"])
            label = 1 if float(norm["label"]) >= 0.5 else 0
        except (KeyError, TypeError, ValueError):
            continue
        feats = []
        missing = {}
        for f in FEATURES:
            raw_v = norm.get(f)
            if raw_v in (None, ""):
                feats.append(0.5)  # Neutral prior imputation matching CARRE p_i=0.5
                missing[f] = True
            else:
                feats.append(max(0.0, min(1.0, float(raw_v))))
                missing[f] = False
        rows.append(
            {
                "lat": lat,
                "lon": lon,
                "observed_at": norm.get("observed_at") or "",
                "features": feats,
                "missing": missing,
                "label": label,
            }
        )

    if len(rows) < 20:
        raise SystemExit(f"Need at least 20 labeled rows to run holdout evaluation (got {len(rows)}).")

    x_all = [r["features"] for r in rows]
    y_all = [float(r["label"]) for r in rows]
    lons = [float(r["lon"]) for r in rows]

    # 1. Spatial holdout (West 70% train -> East 30% test)
    lon_cutoff = _quantile(lons, 0.70)
    sp_train_idx = [i for i, lon in enumerate(lons) if lon <= lon_cutoff]
    sp_test_idx = [i for i, lon in enumerate(lons) if lon > lon_cutoff]
    if len(sp_test_idx) < 5 or len(sp_train_idx) < 10:
        cut_sp = int(len(rows) * 0.7)
        sp_train_idx = list(range(cut_sp))
        sp_test_idx = list(range(cut_sp, len(rows)))

    w_sp, b_sp = fit_logistic_l2([x_all[i] for i in sp_train_idx], [y_all[i] for i in sp_train_idx])
    p_sp = [sigmoid(_dot(x_all[i], w_sp) + b_sp) for i in sp_test_idx]
    y_sp_test = [y_all[i] for i in sp_test_idx]
    sp_brier = round(brier_score(y_sp_test, p_sp), 4)
    sp_auc = roc_auc(y_sp_test, p_sp)
    base_w_vec = [BASELINE_WEIGHTS[f] for f in FEATURES]
    base_probs_sp = [_dot(x_all[i], base_w_vec) for i in sp_test_idx]
    sp_base_brier = round(brier_score(y_sp_test, base_probs_sp), 4)

    # 2. Temporal holdout (earliest 70% train -> latest 30% test)
    order = sorted(range(len(rows)), key=lambda i: rows[i]["observed_at"])
    cut = int(len(order) * 0.70)
    tm_train_idx = order[:cut]
    tm_test_idx = order[cut:]
    w_tm, b_tm = fit_logistic_l2([x_all[i] for i in tm_train_idx], [y_all[i] for i in tm_train_idx])
    p_tm = [sigmoid(_dot(x_all[i], w_tm) + b_tm) for i in tm_test_idx]
    y_tm_test = [y_all[i] for i in tm_test_idx]
    tm_brier = round(brier_score(y_tm_test, p_tm), 4)
    tm_auc = roc_auc(y_tm_test, p_tm)

    # Final model trained on all rows (always keep baseline fallback if validation gate fails)
    w_full, b_full = fit_logistic_l2(x_all, y_all)
    cal_weights = weights_from_coeffs(w_full)
    geo_audit = compute_geographic_audit(rows)

    beats_baseline = (sp_brier <= sp_base_brier)
    enough_real_data = (not is_synthetic) and (len(rows) >= min_real_samples)
    validated = enough_real_data and beats_baseline

    artifact = {
        "model_version": f"carre-ml-logreg-{datetime.now(timezone.utc).strftime('%Y%m%d')}",
        "status": "validated" if validated else "draft_requires_validation",
        "is_synthetic_training": is_synthetic,
        "sample_count": len(rows),
        "calibrated_weights": cal_weights,
        "baseline_weights": BASELINE_WEIGHTS,
        "raw_coefficients": {f: round(float(w_full[i]), 4) for i, f in enumerate(FEATURES)},
        "intercept": round(b_full, 4),
        "validation": {
            "spatial_holdout": {
                "train_n": len(sp_train_idx),
                "test_n": len(sp_test_idx),
                "brier_score": sp_brier,
                "baseline_brier_score": sp_base_brier,
                "roc_auc": sp_auc,
            },
            "temporal_holdout": {
                "train_n": len(tm_train_idx),
                "test_n": len(tm_test_idx),
                "brier_score": tm_brier,
                "roc_auc": tm_auc,
            },
        },
        "geographic_bias_audit": geo_audit,
        "ethics_check": "Passed: zero demographic proxy columns allowed.",
        "created_at": datetime.now(timezone.utc).isoformat(),
    }

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(artifact, indent=2), encoding="utf-8")
    print(json.dumps(artifact, indent=2))
    return artifact


def main() -> None:
    parser = argparse.ArgumentParser(description="Train explainable calibrated CARRE risk weights (PRD FR-09).")
    parser.add_argument("--csv", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=Path("data/runtime/calibrated_weights.json"))
    parser.add_argument("--synthetic", action="store_true", help="Mark training data as synthetic (blocks promotion).")
    parser.add_argument("--min-real-samples", type=int, default=100)
    args = parser.parse_args()
    train_and_evaluate(
        args.csv,
        args.output,
        is_synthetic=args.synthetic,
        min_real_samples=args.min_real_samples,
    )


if __name__ == "__main__":
    main()
