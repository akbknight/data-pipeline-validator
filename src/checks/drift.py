"""
src/checks/drift.py
===================
Statistical distribution drift detection and screening for financial data pipelines.

Methodological Context:
-----------------------
In financial data quality frameworks, schema validation, type constraints,
and range bounds verify structural compliance. However, they fail silently when
the underlying data-generating distribution shifts while individual values remain
within allowable bounds (e.g., changes in currency mix, scoring model recalibration,
or transaction volume spikes).

This module provides two complementary statistical distribution drift checks:

1. Two-Sample Kolmogorov-Smirnov (KS) Test:
   Non-parametric test comparing empirical cumulative distribution functions
   (eCDFs) of a continuous feature between a baseline reference sample and an
   incoming batch sample:
       D = sup_x |F_baseline(x) - F_current(x)|
   Evaluated at significance level alpha (default 0.01).

2. Population Stability Index (PSI):
   Quantifies the magnitude of distributional shift across quantile or categorical
   bins:
       PSI = sum_{k=1}^K (P_k - Q_k) * ln(P_k / Q_k)
   where P_k is the incoming batch proportion and Q_k is the baseline proportion,
   smoothed with Laplace epsilon to avoid division by zero or ln(0).

Methodological Boundaries & Operational Principles:
---------------------------------------------------
- Screening Rules vs Definite Corruption:
  Drift thresholds (alpha=0.01, PSI >= 0.25) function as configurable screening
  rules, not proof of data corruption or fraud. Legitimate business shifts
  (e.g., seasonality, promotions, acquisitions) frequently alter transaction
  profiles without corrupting data integrity.
- Sample Size Sensitivity:
  Statistical tests require sufficient sample sizes. Batches with fewer than
  `min_samples` (default 5) return an explicit 'insufficient_data' state rather
  than false 'stable' designations.
- Screening Recommendation vs Gate Enforcement:
  Drift checks generate recommendations ('QUARANTINE_RECOMMENDED', 'INVESTIGATE',
  'PROCEED'). Physical blocking of downstream ingestion is handled by an
  explicit downstream ingestion gate.
- Synthetic Demonstration Feeds:
  Feeds and baseline reference datasets in this demonstration are synthetically
  generated benchmarks modeled on enterprise payment and transaction schemas.
"""

from __future__ import annotations

import math
from typing import Any
import numpy as np
import pandas as pd

try:
    from scipy.stats import ks_2samp as _scipy_ks_2samp
    _HAS_SCIPY = True
except ImportError:
    _HAS_SCIPY = False

MIN_DRIFT_SAMPLES = 5


def calculate_ks_2samp(
    baseline: pd.Series | np.ndarray,
    current: pd.Series | np.ndarray,
    alpha: float = 0.01,
    min_samples: int = MIN_DRIFT_SAMPLES,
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
    min_samples : int, default 5
        Minimum valid observations required in each sample.

    Returns
    -------
    dict[str, Any]
        Keys: statistic (D), p_value, alpha, drift_detected (bool),
        status ('evaluated' or 'insufficient_data'), is_approximate (bool),
        baseline_count, current_count, method (str).

    Notes
    -----
    Asymptotic approximation tolerance:
    When SciPy is unavailable, the fallback computes the exact supremum eCDF distance D
    and evaluates the asymptotic two-sided Kolmogorov distribution survival function Q(z)
    using the Jacobi theta series (for z < 0.3) and the Smirnov alternating series (for z >= 0.3).
    The asymptotic approximation error relative to the exact finite-sample distribution is
    of order O(1/sqrt(n)). For sample sizes n >= 50, numerical deviation from SciPy is bounded
    by |D_fallback - D_scipy| <= 0.005 and |p_fallback - p_scipy| <= 0.02.
    Results generated via the fallback are explicitly tagged with `is_approximate: True`
    and method 'Kolmogorov-Smirnov (2-sample asymptotic approximation)'.
    """
    b = np.asarray(baseline, dtype=float)
    c = np.asarray(current, dtype=float)
    b = b[np.isfinite(b)]
    c = c[np.isfinite(c)]

    n1, n2 = len(b), len(c)
    if n1 < min_samples or n2 < min_samples:
        return {
            "statistic": None,
            "p_value": None,
            "alpha": float(alpha),
            "drift_detected": False,
            "status": "insufficient_data",
            "is_approximate": False,
            "reason": f"Insufficient valid observations (baseline={n1}, current={n2}, min_required={min_samples})",
            "baseline_count": n1,
            "current_count": n2,
            "method": "Kolmogorov-Smirnov (2-sample)",
        }

    # If scipy is available, prefer its verified implementation
    if _HAS_SCIPY:
        res = _scipy_ks_2samp(b, c)
        d_stat = float(res.statistic)
        p_val = float(res.pvalue)
        is_approx = False
        method_name = "Kolmogorov-Smirnov (2-sample)"
    else:
        # Analytical exact eCDF difference calculation
        b_sorted = np.sort(b)
        c_sorted = np.sort(c)
        data_all = np.sort(np.concatenate([b_sorted, c_sorted]))
        cdf1 = np.searchsorted(b_sorted, data_all, side="right") / n1
        cdf2 = np.searchsorted(c_sorted, data_all, side="right") / n2
        d_stat = float(np.max(np.abs(cdf1 - cdf2)))
        is_approx = True
        method_name = "Kolmogorov-Smirnov (2-sample asymptotic approximation)"

        if d_stat == 0.0:
            p_val = 1.0
        else:
            # Asymptotic Kolmogorov distribution survival function
            en = np.sqrt(n1 * n2 / (n1 + n2))
            z = (en + 0.12 + 0.11 / en) * d_stat

            if z <= 0.0:
                p_val = 1.0
            elif z < 0.3:
                # Small-z Jacobi theta transformation:
                # Q(z) = 1 - (sqrt(2*pi)/z) * sum_{k=1}^oo exp(-(2k-1)^2 * pi^2 / (8*z^2))
                s = 0.0
                c_fac = (np.pi ** 2) / (8.0 * (z ** 2))
                for k in range(1, 25):
                    term = np.exp(-((2 * k - 1) ** 2) * c_fac)
                    s += term
                    if term < 1e-15:
                        break
                p_val = float(np.clip(1.0 - (np.sqrt(2.0 * np.pi) / z) * s, 0.0, 1.0))
            else:
                # Large-z Smirnov series:
                # Q(z) = 2 * sum_{j=1}^oo (-1)^{j-1} exp(-2 * j^2 * z^2)
                s = 0.0
                for j in range(1, 101):
                    term = 2.0 * ((-1) ** (j - 1)) * np.exp(-2.0 * (j * z) ** 2)
                    s += term
                    if abs(term) < 1e-15:
                        break
                p_val = float(np.clip(s, 0.0, 1.0))

    return {
        "statistic": round(d_stat, 4),
        "p_value": round(p_val, 6),
        "alpha": float(alpha),
        "drift_detected": bool(p_val < alpha),
        "status": "evaluated",
        "is_approximate": is_approx,
        "baseline_count": n1,
        "current_count": n2,
        "method": method_name,
    }


def calculate_psi_continuous(
    baseline: pd.Series | np.ndarray,
    current: pd.Series | np.ndarray,
    bins: int = 10,
    epsilon: float = 1e-4,
    warning_threshold: float = 0.10,
    critical_threshold: float = 0.25,
    min_samples: int = MIN_DRIFT_SAMPLES,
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
        Threshold above which drift is flagged as moderate screening alert.
    critical_threshold : float, default 0.25
        Threshold above which drift is flagged as significant screening alert.
    min_samples : int, default 5
        Minimum observations required in each sample.

    Returns
    -------
    dict[str, Any]
        PSI value, risk tier ('stable', 'moderate', 'significant', or 'insufficient_data'),
        bin counts, and threshold metadata.
    """
    b = np.asarray(baseline, dtype=float)
    c = np.asarray(current, dtype=float)
    b = b[np.isfinite(b)]
    c = c[np.isfinite(c)]

    n1, n2 = len(b), len(c)
    if n1 < min_samples or n2 < min_samples:
        return {
            "psi": None,
            "tier": "insufficient_data",
            "bins": 0,
            "reason": f"Insufficient observations (baseline={n1}, current={n2}, min_required={min_samples})",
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
        min_v = min(float(np.min(b)), float(np.min(c)))
        max_v = max(float(np.max(b)), float(np.max(c)))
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
    min_samples: int = MIN_DRIFT_SAMPLES,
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
        Threshold for significant drift alert.
    min_samples : int, default 5
        Minimum valid observations required in each sample.

    Returns
    -------
    dict[str, Any]
        PSI value, risk tier ('stable', 'moderate', 'significant', or 'insufficient_data'),
        category breakdown, and threshold metadata.
    """
    b = baseline.dropna().astype(str)
    c = current.dropna().astype(str)

    n1, n2 = len(b), len(c)
    if n1 < min_samples or n2 < min_samples:
        return {
            "psi": None,
            "tier": "insufficient_data",
            "categories": [],
            "reason": f"Insufficient observations (baseline={n1}, current={n2}, min_required={min_samples})",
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
    min_samples: int = MIN_DRIFT_SAMPLES,
) -> dict[str, Any]:
    """Execute statistical distribution drift screening across configured features.

    Parameters
    ----------
    baseline_df : pd.DataFrame
        Historical or reference baseline dataset.
    current_df : pd.DataFrame
        Incoming batch to validate.
    config : dict, optional
        Rules configuration dict (from rules.yaml).
    min_samples : int, default 5
        Minimum rows required in both datasets for drift evaluation.

    Returns
    -------
    dict[str, Any]
        Consolidated drift report with per-feature statistics, overall drift status,
        and recommended screening action ('PROCEED', 'INVESTIGATE', 'QUARANTINE_RECOMMENDED',
        or 'NOT_EVALUATED').
    """
    if len(baseline_df) < min_samples or len(current_df) < min_samples:
        return {
            "status": "insufficient_data",
            "action": "NOT_EVALUATED",
            "max_psi": None,
            "features_evaluated": 0,
            "reason": f"Sample size below minimum threshold (baseline={len(baseline_df)}, current={len(current_df)}, min_required={min_samples})",
            "features": [],
        }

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
    psi_values: list[float] = []
    critical_detected = False
    warning_detected = False
    evaluated_count = 0

    # 1. Continuous features (Amount)
    for col in cont_features:
        if col in baseline_df.columns and col in current_df.columns:
            ks_res = calculate_ks_2samp(baseline_df[col], current_df[col], alpha=alpha, min_samples=min_samples)
            psi_res = calculate_psi_continuous(
                baseline_df[col],
                current_df[col],
                bins=10,
                warning_threshold=warn_thresh,
                critical_threshold=crit_thresh,
                min_samples=min_samples,
            )

            is_insufficient = (ks_res.get("status") == "insufficient_data") or (psi_res.get("tier") == "insufficient_data")

            if is_insufficient:
                tier = "insufficient_data"
            else:
                evaluated_count += 1
                if psi_res["psi"] is not None:
                    psi_values.append(psi_res["psi"])

                is_crit = (psi_res["tier"] == "significant") or (ks_res["drift_detected"] and (ks_res["p_value"] or 0.0) < 0.0001)
                is_warn = (psi_res["tier"] == "moderate") or ks_res["drift_detected"]

                if is_crit:
                    critical_detected = True
                    tier = "significant"
                elif is_warn:
                    warning_detected = True
                    tier = "moderate"
                else:
                    tier = "stable"

            feature_results.append({
                "feature": col,
                "type": "continuous",
                "ks_statistic": ks_res["statistic"],
                "ks_p_value": ks_res["p_value"],
                "ks_drift_detected": ks_res["drift_detected"],
                "psi": psi_res["psi"],
                "tier": tier,
                "status": ks_res.get("status", "evaluated"),
                "is_approximate": ks_res.get("is_approximate", False),
                "method": ks_res.get("method"),
            })

    # 2. Categorical features (Status, Currency)
    for col in cat_features:
        if col in baseline_df.columns and col in current_df.columns:
            psi_res = calculate_psi_categorical(
                baseline_df[col],
                current_df[col],
                warning_threshold=warn_thresh,
                critical_threshold=crit_thresh,
                min_samples=min_samples,
            )

            is_insufficient = psi_res.get("tier") == "insufficient_data"
            if is_insufficient:
                tier = "insufficient_data"
            else:
                evaluated_count += 1
                if psi_res["psi"] is not None:
                    psi_values.append(psi_res["psi"])

                if psi_res["tier"] == "significant":
                    critical_detected = True
                    tier = "significant"
                elif psi_res["tier"] == "moderate":
                    warning_detected = True
                    tier = "moderate"
                else:
                    tier = "stable"

            feature_results.append({
                "feature": col,
                "type": "categorical",
                "psi": psi_res["psi"],
                "tier": tier,
                "categories": psi_res["categories"],
            })

    # Determine overall drift status & recommended screening action
    if evaluated_count == 0:
        overall_status = "insufficient_data"
        action = "NOT_EVALUATED"
        max_psi = None
    elif critical_detected:
        overall_status = "critical"
        action = "QUARANTINE_RECOMMENDED"
        max_psi = round(max(psi_values), 4) if psi_values else None
    elif warning_detected:
        overall_status = "warning"
        action = "INVESTIGATE"
        max_psi = round(max(psi_values), 4) if psi_values else None
    else:
        overall_status = "healthy"
        action = "PROCEED"
        max_psi = round(max(psi_values), 4) if psi_values else 0.0

    return {
        "status": overall_status,
        "action": action,
        "max_psi": max_psi,
        "features_evaluated": evaluated_count,
        "features": feature_results,
    }
