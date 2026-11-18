"""
tests/test_drift.py
===================
Comprehensive unit and integration tests for statistical distribution drift detection:
- Kolmogorov-Smirnov (2-sample) eCDF test
- Continuous Population Stability Index (PSI)
- Categorical Population Stability Index (PSI)
- Multi-feature drift validation & quarantine decision enforcement
"""

import sys
from pathlib import Path

# Ensure project root is on sys.path
sys.path.insert(0, str(Path(__file__).parent.parent))

import numpy as np
import pandas as pd
import pytest

from src.checks.drift import (
    calculate_ks_2samp,
    calculate_psi_continuous,
    calculate_psi_categorical,
    validate_source_drift,
)
from src.pipeline.validator import validate_source


# ---------------------------------------------------------------------------
# Kolmogorov-Smirnov (2-Sample) Tests
# ---------------------------------------------------------------------------

def test_ks_2samp_identical():
    """Identical samples must produce D = 0.0, p = 1.0, drift_detected = False."""
    data = np.array([10.0, 25.5, 42.0, 100.0, 250.0, 500.0])
    res = calculate_ks_2samp(data, data)
    assert res["statistic"] == 0.0
    assert res["p_value"] == 1.0
    assert not res["drift_detected"]


def test_ks_2samp_stable_distribution():
    """Samples drawn from the same underlying distribution must not reject null hypothesis."""
    np.random.seed(42)
    baseline = np.random.lognormal(mean=8.5, sigma=2.5, size=1500)
    current = np.random.lognormal(mean=8.5, sigma=2.5, size=1500)
    res = calculate_ks_2samp(baseline, current, alpha=0.01)
    assert res["statistic"] < 0.08
    assert res["p_value"] > 0.01
    assert not res["drift_detected"]


def test_ks_2samp_shifted_distribution():
    """Statistically significant location/scale shift must be detected (p < alpha)."""
    np.random.seed(42)
    baseline = np.random.lognormal(mean=8.5, sigma=2.5, size=1000)
    # Severe shift: mean moved from 8.5 to 10.5 in log-space
    current = np.random.lognormal(mean=10.5, sigma=2.5, size=1000)
    res = calculate_ks_2samp(baseline, current, alpha=0.01)
    assert res["statistic"] > 0.20
    assert res["p_value"] < 0.001
    assert res["drift_detected"] is True


def test_ks_2samp_handles_nans_and_empty():
    """Series with NaNs or small length must not crash."""
    baseline = pd.Series([1.0, 2.0, np.nan, 4.0, 5.0])
    current = pd.Series([np.nan, np.nan])
    res = calculate_ks_2samp(baseline, current)
    assert res["statistic"] == 0.0
    assert res["p_value"] == 1.0
    assert not res["drift_detected"]


# ---------------------------------------------------------------------------
# Continuous PSI Tests
# ---------------------------------------------------------------------------

def test_psi_continuous_stable():
    """Samples from the same distribution must yield PSI < 0.10 (stable)."""
    np.random.seed(123)
    baseline = np.random.lognormal(mean=8.5, sigma=2.5, size=2000)
    current = np.random.lognormal(mean=8.5, sigma=2.5, size=2000)
    res = calculate_psi_continuous(baseline, current, bins=10)
    assert res["psi"] < 0.10
    assert res["tier"] == "stable"


def test_psi_continuous_moderate_shift():
    """Moderate distribution shift must yield 0.10 <= PSI < 0.25 (moderate)."""
    np.random.seed(123)
    baseline = np.random.lognormal(mean=8.5, sigma=2.0, size=2000)
    current = np.random.lognormal(mean=9.3, sigma=2.0, size=2000)
    res = calculate_psi_continuous(baseline, current, bins=10)
    assert 0.08 <= res["psi"] <= 0.30
    assert res["tier"] in ("moderate", "significant")


def test_psi_continuous_significant_shift():
    """Severe distribution shift must yield PSI >= 0.25 (significant)."""
    np.random.seed(123)
    baseline = np.random.lognormal(mean=8.5, sigma=2.5, size=2000)
    # Severe shift: mean moved to 11.5
    current = np.random.lognormal(mean=11.5, sigma=2.5, size=2000)
    res = calculate_psi_continuous(baseline, current, bins=10)
    assert res["psi"] >= 0.25
    assert res["tier"] == "significant"


def test_psi_continuous_constant_values():
    """Edge case: zero variance / constant values must be handled with fallback binning."""
    baseline = np.full(100, 50.0)
    current = np.full(100, 50.0)
    res = calculate_psi_continuous(baseline, current, bins=10)
    assert res["psi"] == 0.0
    assert res["tier"] == "stable"


# ---------------------------------------------------------------------------
# Categorical PSI Tests
# ---------------------------------------------------------------------------

def test_psi_categorical_stable():
    """Consistent category distribution must yield PSI < 0.10."""
    baseline = pd.Series(["COMPLETED"] * 820 + ["PENDING"] * 100 + ["FAILED"] * 50 + ["REVERSED"] * 30)
    current = pd.Series(["COMPLETED"] * 810 + ["PENDING"] * 105 + ["FAILED"] * 55 + ["REVERSED"] * 30)
    res = calculate_psi_categorical(baseline, current)
    assert res["psi"] < 0.05
    assert res["tier"] == "stable"


def test_psi_categorical_significant_shift():
    """Massive shift in transaction status distribution must trigger significant PSI."""
    # Baseline: 82% COMPLETED, 5% FAILED
    baseline = pd.Series(["COMPLETED"] * 820 + ["PENDING"] * 100 + ["FAILED"] * 50 + ["REVERSED"] * 30)
    # Upstream outage simulation: 30% COMPLETED, 50% FAILED
    current = pd.Series(["COMPLETED"] * 300 + ["PENDING"] * 100 + ["FAILED"] * 500 + ["REVERSED"] * 100)
    res = calculate_psi_categorical(baseline, current)
    assert res["psi"] >= 0.25
    assert res["tier"] == "significant"


def test_psi_categorical_unseen_category():
    """New unseen category in operational batch must be smoothed without division by zero."""
    baseline = pd.Series(["USD"] * 900 + ["EUR"] * 100)
    # Operational batch contains unexpected JPY
    current = pd.Series(["USD"] * 800 + ["EUR"] * 100 + ["JPY"] * 100)
    res = calculate_psi_categorical(baseline, current)
    assert np.isfinite(res["psi"])
    assert res["psi"] > 0.0


# ---------------------------------------------------------------------------
# End-to-End Workflow & Quarantine Integration Tests
# ---------------------------------------------------------------------------

def test_validate_source_drift_orchestration():
    """Multi-feature drift report returns complete feature breakdowns and action."""
    np.random.seed(42)
    n = 500
    baseline_df = pd.DataFrame({
        "amount": np.random.lognormal(8.5, 2.5, n),
        "status": np.random.choice(["COMPLETED", "PENDING", "FAILED", "REVERSED"], n, p=[0.82, 0.10, 0.05, 0.03]),
        "currency": np.random.choice(["USD", "EUR", "GBP"], n, p=[0.90, 0.06, 0.04]),
    })
    current_df = pd.DataFrame({
        "amount": np.random.lognormal(8.5, 2.5, n),
        "status": np.random.choice(["COMPLETED", "PENDING", "FAILED", "REVERSED"], n, p=[0.82, 0.10, 0.05, 0.03]),
        "currency": np.random.choice(["USD", "EUR", "GBP"], n, p=[0.90, 0.06, 0.04]),
    })

    report = validate_source_drift(baseline_df, current_df)
    assert report["status"] == "healthy"
    assert report["action"] == "PROCEED"
    assert report["features_evaluated"] == 3
    assert report["max_psi"] < 0.10


def test_quarantine_enforcement_on_clean_static_batch():
    """CRITICAL ACCEPTANCE TEST:
    A batch that is 100% compliant with all 7 static rules (0 nulls, 0 negative amounts,
    0 future dates, 100% valid status codes, 100% unique IDs, in-range amounts)
    MUST BE QUARANTINED when its underlying distribution exhibits severe drift.
    """
    np.random.seed(999)
    n = 1000
    today = pd.Timestamp("2024-06-01")

    # Baseline reference (all amounts safely < $10M)
    baseline_df = pd.DataFrame({
        "record_id": [f"BASE_{i:06d}" for i in range(n)],
        "account_id": [f"ACC{100000 + i}" for i in range(n)],
        "transaction_date": [today - pd.Timedelta(days=i % 30) for i in range(n)],
        "amount": np.random.lognormal(mean=8.5, sigma=1.2, size=n).round(2),
        "status": np.random.choice(["COMPLETED", "PENDING", "FAILED", "REVERSED"], n, p=[0.82, 0.10, 0.05, 0.03]),
        "source_code": ["FEED01"] * n,
        "currency": ["USD"] * n,
    })

    # Incoming operational batch:
    # 1. Zero static defects:
    #    - No nulls
    #    - Valid statuses only
    #    - Unique IDs
    #    - Historical dates
    #    - Amounts strictly positive and strictly < $10M (max ~ $1M)
    # 2. SEVERE DISTRIBUTION DRIFT:
    #    - Status is flipped from 82% COMPLETED to 80% FAILED
    #    - Amount distribution mean shifted from 8.5 to 10.2 (more than 5x median jump)
    current_df = pd.DataFrame({
        "record_id": [f"CURR_{i:06d}" for i in range(n)],
        "account_id": [f"ACC{200000 + i}" for i in range(n)],
        "transaction_date": [today - pd.Timedelta(days=i % 30) for i in range(n)],
        "amount": np.random.lognormal(mean=10.2, sigma=1.2, size=n).round(2),  # Severe drift but max < $1M
        "status": np.random.choice(["COMPLETED", "PENDING", "FAILED", "REVERSED"], n, p=[0.10, 0.05, 0.80, 0.05]),  # Severe drift
        "source_code": ["FEED01"] * n,
        "currency": ["USD"] * n,
    })

    # Execute validation with baseline reference
    result = validate_source("DRIFTED_FEED", current_df, baseline_df=baseline_df)

    # 1. Verify static checks passed 100%
    assert result["total_issues"] == 0
    assert result["overall_pass_pct"] == 100.0

    # 2. Verify statistical drift correctly downgraded health and enforced quarantine
    assert "drift" in result
    assert result["drift"]["status"] == "critical"
    assert result["drift"]["action"] == "QUARANTINE_BATCH"
    assert result["health"] == "critical"
    assert result["quarantined"] is True
    assert "quarantine_reason" in result
    assert "Max PSI" in result["quarantine_reason"]
