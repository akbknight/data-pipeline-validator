"""
src/checks/drift.py
===================
Statistical distribution drift detection for financial data pipelines.

In enterprise data quality frameworks, schema validation, type constraints,
and null checks only verify structural integrity. They fail silently when
the underlying data-generating distribution shifts (e.g., changes in currency
units, upstream scoring model changes, or fraud pattern spikes) while values
remain within nominal allowable ranges.

This module provides two complementary statistical distribution drift checks:

1. Two-Sample Kolmogorov-Smirnov (KS) Test:
   Non-parametric test comparing the empirical cumulative distribution functions
   (eCDFs) of a continuous numerical feature (e.g. `amount`) between a baseline
   reference batch and an incoming operational batch:
       D = sup_x |F_baseline(x) - F_current(x)|
   Rejection at significance level alpha indicates a statistically significant
   difference in distribution location, scale, or shape.

2. Population Stability Index (PSI):
   Quantifies the magnitude of distributional shift across quantile or categorical
   bins:
       PSI = sum_{k=1}^K (P_k - Q_k) * ln(P_k / Q_k)
   where P_k is the incoming operational batch proportion and Q_k is the baseline
   reference proportion, smoothed with epsilon to avoid division by zero or log(0).

Industry Standard Risk Tiers:
   - PSI < 0.10: Stable / low risk (negligible shift, processing proceeds)
   - 0.10 <= PSI < 0.25: Moderate drift / warning alert (investigation required)
   - PSI >= 0.25: Significant drift / critical risk (quarantine batch)
"""

from __future__ import annotations

from typing import Any
import numpy as np
import pandas as pd

try:
    from scipy.stats import ks_2samp as _scipy_ks_2samp
    _HAS_SCIPY = True
except ImportError:
    _HAS_SCIPY = False


def calculate_ks_2samp(
    baseline: pd.Series | np.ndarray,
    current: pd.Series | np.ndarray,
    alpha: float = 0.01,
) -> dict[str, Any]:
    """Calculate the two-sample Kolmogorov-Smirnov statistic and p-value.

    Parameters
    ----------
    baseline : pd.Series or np.ndarray
        Historical or baseline reference sample of a continuous feature.
    current : pd.Series or np.ndarray
        Incoming operational batch sample of the same feature.
    alpha : float, default 0.01
        Significance level threshold for hypothesis testing.

    Returns
    -------
    dict[str, Any]
        Keys: statistic (D), p_value, alpha, drift_detected (bool),
        baseline_count, current_count.
    """
    b = np.asarray(baseline, dtype=float)
    c = np.asarray(current, dtype=float)
    b = b[np.isfinite(b)]
    c = c[np.isfinite(c)]

    n1, n2 = len(b), len(c)
    if n1 < 2 or n2 < 2:
        return {
            "statistic": 0.0,
            "p_value": 1.0,
            "alpha": float(alpha),
            "drift_detected": False,
            "baseline_count": n1,
            "current_count": n2,
            "method": "Kolmogorov-Smirnov (2-sample)",
        }

    # If scipy is available, prefer its verified implementation
    if _HAS_SCIPY:
        res = _scipy_ks_2samp(b, c)
        d_stat = float(res.statistic)
        p_val = float(res.pvalue)
    else:
        # Analytical exact eCDF difference
        b_sorted = np.sort(b)
        c_sorted = np.sort(c)
        data_all = np.sort(np.concatenate([b_sorted, c_sorted]))
        cdf1 = np.searchsorted(b_sorted, data_all, side="right") / n1
        cdf2 = np.searchsorted(c_sorted, data_all, side="right") / n2
        d_stat = float(np.max(np.abs(cdf1 - cdf2)))

        # Asymptotic p-value approximation via Smirnov series expansion
        en = np.sqrt(n1 * n2 / (n1 + n2))
        z = (en + 0.12 + 0.11 / en) * d_stat
        p_val = 0.0
        for j in range(1, 101):
            term = 2.0 * ((-1) ** (j - 1)) * np.exp(-2.0 * (j * z) ** 2)
            p_val += term
            if abs(term) < 1e-10:
                break
        p_val = float(np.clip(p_val, 0.0, 1.0))

    return {
        "statistic": round(d_stat, 4),
        "p_value": round(p_val, 6),
        "alpha": float(alpha),
        "drift_detected": bool(p_val < alpha),
        "baseline_count": n1,
        "current_count": n2,
        "method": "Kolmogorov-Smirnov (2-sample)",
    }


def calculate_psi_continuous(
    baseline: pd.Series | np.ndarray,
    current: pd.Series | np.ndarray,
    bins: int = 10,
    epsilon: float = 1e-4,
    warning_threshold: float = 0.10,
    critical_threshold: float = 0.25,
) -> dict[str, Any]:
    """Calculate Population Stability Index (PSI) for continuous numerical data.

    Parameters
    ----------
    baseline : pd.Series or np.ndarray
        Baseline reference observations.
    current : pd.Series or np.ndarray
        Incoming operational batch observations.
    bins : int, default 10
        Target number of quantile bins (deciles).
    epsilon : float, default 1e-4
        Laplace smoothing constant added to bins to prevent zero division / log(0).
    warning_threshold : float, default 0.10
        Threshold above which drift is flagged as moderate.
    critical_threshold : float, default 0.25
        Threshold above which drift is flagged as significant (quarantine).

    Returns
    -------
    dict[str, Any]
        PSI value, risk tier ('stable', 'moderate', 'significant'), bin counts,
        and threshold metadata.
    """
    b = np.asarray(baseline, dtype=float)
    c = np.asarray(current, dtype=float)
    b = b[np.isfinite(b)]
    c = c[np.isfinite(c)]

    n1, n2 = len(b), len(c)
    if n1 == 0 or n2 == 0:
        return {
            "psi": 0.0,
            "tier": "stable",
            "bins": 0,
            "baseline_count": n1,
            "current_count": n2,
            "warning_threshold": warning_threshold,
            "critical_threshold": critical_threshold,
        }

    # Establish quantile bin edges from baseline distribution
    quantiles = np.linspace(0, 1, bins + 1)
    bin_edges = np.quantile(b, quantiles)
    bin_edges[0] = -np.inf
    bin_edges[-1] = np.inf
    bin_edges = np.unique(bin_edges)

    # If baseline is entirely constant, fallback to standard range bins
    if len(bin_edges) <= 2:
        min_v = min(np.min(b), np.min(c))
        max_v = max(np.max(b), np.max(c))
        if min_v == max_v:
            bin_edges = np.array([-np.inf, min_v, np.inf])
        else:
            bin_edges = np.linspace(min_v, max_v, bins + 1)
            bin_edges[0] = -np.inf
            bin_edges[-1] = np.inf

    b_counts, _ = np.histogram(b, bins=bin_edges)
    c_counts, _ = np.histogram(c, bins=bin_edges)

    k = len(b_counts)
    b_prop = (b_counts + epsilon) / (n1 + epsilon * k)
    c_prop = (c_counts + epsilon) / (n2 + epsilon * k)

    psi_contributions = (c_prop - b_prop) * np.log(c_prop / b_prop)
    psi_total = float(np.sum(psi_contributions))

    if psi_total >= critical_threshold:
        tier = "significant"
    elif psi_total >= warning_threshold:
        tier = "moderate"
    else:
        tier = "stable"

    return {
        "psi": round(psi_total, 4),
        "tier": tier,
        "bins": k,
        "baseline_count": n1,
        "current_count": n2,
        "warning_threshold": warning_threshold,
        "critical_threshold": critical_threshold,
    }


def calculate_psi_categorical(
    baseline: pd.Series,
    current: pd.Series,
    epsilon: float = 1e-4,
    warning_threshold: float = 0.10,
    critical_threshold: float = 0.25,
) -> dict[str, Any]:
    """Calculate Population Stability Index (PSI) for discrete categorical data.

    Parameters
    ----------
    baseline : pd.Series
        Baseline reference observations of categories.
    current : pd.Series
        Incoming operational batch observations of categories.
    epsilon : float, default 1e-4
        Laplace smoothing constant for zero-count categories.
    warning_threshold : float, default 0.10
        Threshold for moderate drift alert.
    critical_threshold : float, default 0.25
        Threshold for significant drift quarantine.

    Returns
    -------
    dict[str, Any]
        PSI value, risk tier, category breakdown, and threshold metadata.
    """
    b = baseline.dropna().astype(str)
    c = current.dropna().astype(str)

    n1, n2 = len(b), len(c)
    if n1 == 0 or n2 == 0:
        return {
            "psi": 0.0,
            "tier": "stable",
            "categories": [],
            "baseline_count": n1,
            "current_count": n2,
            "warning_threshold": warning_threshold,
            "critical_threshold": critical_threshold,
        }

    categories = sorted(set(b.unique()).union(set(c.unique())))
    k = len(categories)

    b_vc = b.value_counts()
    c_vc = c.value_counts()

    b_counts = np.array([b_vc.get(cat, 0) for cat in categories], dtype=float)
    c_counts = np.array([c_vc.get(cat, 0) for cat in categories], dtype=float)

    b_prop = (b_counts + epsilon) / (n1 + epsilon * k)
    c_prop = (c_counts + epsilon) / (n2 + epsilon * k)

    psi_contributions = (c_prop - b_prop) * np.log(c_prop / b_prop)
    psi_total = float(np.sum(psi_contributions))

    if psi_total >= critical_threshold:
        tier = "significant"
    elif psi_total >= warning_threshold:
        tier = "moderate"
    else:
        tier = "stable"

    category_details = [
        {
            "category": cat,
            "baseline_pct": round(float(b_counts[i] / n1 * 100), 2),
            "current_pct": round(float(c_counts[i] / n2 * 100), 2),
            "psi_contribution": round(float(psi_contributions[i]), 5),
        }
        for i, cat in enumerate(categories)
    ]

    return {
        "psi": round(psi_total, 4),
        "tier": tier,
        "categories": category_details,
        "baseline_count": n1,
        "current_count": n2,
        "warning_threshold": warning_threshold,
        "critical_threshold": critical_threshold,
    }


def validate_source_drift(
    baseline_df: pd.DataFrame,
    current_df: pd.DataFrame,
    config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Execute end-to-end statistical drift validation across all configured features.

    Parameters
    ----------
    baseline_df : pd.DataFrame
        Historical or reference baseline dataset.
    current_df : pd.DataFrame
        Incoming operational batch to validate.
    config : dict, optional
        Rules configuration dict (from rules.yaml).

    Returns
    -------
    dict[str, Any]
        Consolidated drift report with per-feature statistics, overall drift tier,
        and recommended operational action ('PROCEED', 'INVESTIGATE', 'QUARANTINE_BATCH').
    """
    cfg = config or {}
    drift_cfg = cfg.get("drift", {})
    alpha = float(drift_cfg.get("alpha", 0.01))
    thresholds = drift_cfg.get("psi_thresholds", {})
    warn_thresh = float(thresholds.get("warning", 0.10))
    crit_thresh = float(thresholds.get("critical", 0.25))

    features_cfg = drift_cfg.get("features", {})
    cont_features = features_cfg.get("continuous", ["amount"])
    cat_features = features_cfg.get("categorical", ["status", "currency"])

    feature_results: list[dict[str, Any]] = []
    max_psi = 0.0
    critical_detected = False
    warning_detected = False

    # 1. Continuous features (Amount)
    for col in cont_features:
        if col in baseline_df.columns and col in current_df.columns:
            ks_res = calculate_ks_2samp(baseline_df[col], current_df[col], alpha=alpha)
            psi_res = calculate_psi_continuous(
                baseline_df[col],
                current_df[col],
                bins=10,
                warning_threshold=warn_thresh,
                critical_threshold=crit_thresh,
            )
            max_psi = max(max_psi, psi_res["psi"])

            is_crit = psi_res["tier"] == "significant" or (ks_res["drift_detected"] and ks_res["p_value"] < 0.0001)
            is_warn = psi_res["tier"] == "moderate" or ks_res["drift_detected"]

            if is_crit:
                critical_detected = True
            elif is_warn:
                warning_detected = True

            feature_results.append({
                "feature": col,
                "type": "continuous",
                "ks_statistic": ks_res["statistic"],
                "ks_p_value": ks_res["p_value"],
                "ks_drift_detected": ks_res["drift_detected"],
                "psi": psi_res["psi"],
                "tier": psi_res["tier"],
            })

    # 2. Categorical features (Status, Currency)
    for col in cat_features:
        if col in baseline_df.columns and col in current_df.columns:
            psi_res = calculate_psi_categorical(
                baseline_df[col],
                current_df[col],
                warning_threshold=warn_thresh,
                critical_threshold=crit_thresh,
            )
            max_psi = max(max_psi, psi_res["psi"])

            if psi_res["tier"] == "significant":
                critical_detected = True
            elif psi_res["tier"] == "moderate":
                warning_detected = True

            feature_results.append({
                "feature": col,
                "type": "categorical",
                "psi": psi_res["psi"],
                "tier": psi_res["tier"],
                "categories": psi_res["categories"],
            })

    # Determine overall drift tier & recommended action
    if critical_detected:
        overall_tier = "critical"
        action = "QUARANTINE_BATCH"
    elif warning_detected:
        overall_tier = "warning"
        action = "INVESTIGATE"
    else:
        overall_tier = "healthy"
        action = "PROCEED"

    return {
        "status": overall_tier,
        "action": action,
        "max_psi": round(max_psi, 4),
        "features_evaluated": len(feature_results),
        "features": feature_results,
    }
