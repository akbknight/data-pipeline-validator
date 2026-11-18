"""
tests/test_drift.py
===================
Comprehensive unit and integration tests for statistical distribution drift screening:
- Kolmogorov-Smirnov (2-sample) eCDF test with SciPy and verified fallback
- Robust fallback verification on identical (np.arange(100)), shifted, small-sample, and tied-value cases
- Explicit 'insufficient_data' / 'NOT_EVALUATED' handling for empty and small samples (< min_samples)
- Continuous and categorical Population Stability Index (PSI)
- Multi-feature drift screening & quarantine recommendation enforcement
"""

import sys
from pathlib import Path

# Ensure project root is on sys.path
sys.path.insert(0, str(Path(__file__).parent.parent))

import numpy as np
import pandas as pd
import pytest
from scipy import stats

import src.checks.drift as drift_module
from src.checks.drift import (
    calculate_ks_2samp,
    calculate_psi_continuous,
    calculate_psi_categorical,
    validate_source_drift,
)
from src.pipeline.validator import validate_source


# ---------------------------------------------------------------------------
# Kolmogorov-Smirnov (2-Sample) Tests with SciPy & Fallback
# ---------------------------------------------------------------------------

def test_ks_2samp_identical_scipy():
    """Identical samples under standard SciPy must produce D = 0.0, p = 1.0, drift_detected = False, is_approximate = False."""
    data = np.arange(100)
    res = calculate_ks_2samp(data, data)
    assert res["statistic"] == 0.0
    assert res["p_value"] == 1.0
    assert not res["drift_detected"]
    assert res["status"] == "evaluated"
    assert res["is_approximate"] is False
    assert "SciPy" in res["method"] or res["method"] == "Kolmogorov-Smirnov (2-sample)"


def test_ks_2samp_fallback_identical_arange_100(monkeypatch):
    """With _HAS_SCIPY=False, identical np.arange(100) samples must return D=0, p=1.0, drift_detected=False, is_approximate=True."""
    monkeypatch.setattr(drift_module, "_HAS_SCIPY", False)
    data = np.arange(100)
    res = calculate_ks_2samp(data, data)
    assert res["statistic"] == 0.0
    assert res["p_value"] == 1.0
    assert not res["drift_detected"]
    assert res["status"] == "evaluated"
    assert res["is_approximate"] is True
    assert "asymptotic approximation" in res["method"]


def test_ks_2samp_fallback_vs_scipy_parity(monkeypatch):
    """Compare fallback (_HAS_SCIPY=False) against SciPy ground truth across representative test cases:

    1. Identical samples: D = 0.0, p = 1.0
    2. Near-identical samples (sub-noise): D <= 0.02, p > 0.95
    3. Shifted samples (significant difference): D >= 0.20, p < 0.005
    4. Small-sample (n=10): D matches within 0.005, p-value within asymptotic tolerance
    5. Tied-value samples: D matches within 0.005, p-value within asymptotic tolerance

    Documented approximation tolerances:
    - Absolute statistic difference: |D_fallback - D_scipy| <= 0.005
    - Absolute p-value difference: |p_fallback - p_scipy| <= 0.02
    - Decision parity against SciPy at alpha = 0.01
    - Explicit labeling as approximate: fb['is_approximate'] is True
    """
    test_cases = [
        ("Identical", np.arange(100, dtype=float), np.arange(100, dtype=float)),
        ("Near-identical", np.arange(100, dtype=float), np.arange(100, dtype=float) + np.random.RandomState(42).normal(0, 0.01, 100)),
        ("Shifted", np.arange(100, dtype=float), np.arange(100, dtype=float) + 25.0),
        ("Small-sample (n=10)", np.array([1, 2, 3, 4, 5, 6, 7, 8, 9, 10], dtype=float), np.array([2, 3, 4, 5, 6, 7, 8, 9, 10, 11], dtype=float)),
        ("Tied-values", np.array([1, 1, 2, 2, 3, 3, 4, 4, 5, 5], dtype=float), np.array([1, 2, 2, 2, 3, 4, 4, 4, 5, 5], dtype=float)),
    ]

    for name, s1, s2 in test_cases:
        # 1. SciPy ground truth
        sc = stats.ks_2samp(s1, s2)
        sc_p = float(sc.pvalue)

        # 2. Fallback calculation
        monkeypatch.setattr(drift_module, "_HAS_SCIPY", False)
        fb = calculate_ks_2samp(s1, s2)

        # 3. Clearly labeled as approximate
        assert fb["is_approximate"] is True, f"Fallback in {name} must be labeled as approximate"
        assert "asymptotic approximation" in fb["method"], f"Method in {name} must declare asymptotic approximation"

        # 4. Assert statistic matches within precision tolerance
        assert abs(fb["statistic"] - sc.statistic) <= 0.005, f"D mismatch in {name}: fb={fb['statistic']}, sc={sc.statistic}"

        # 5. Assert p-value matches within documented asymptotic approximation tolerance (|p_fb - p_scipy| <= 0.02)
        assert abs(fb["p_value"] - sc_p) <= 0.02, f"P-value tolerance exceeded in {name}: fb={fb['p_value']}, sc={sc_p}"

        # 6. Compare fallback decision directly against SciPy's decision at alpha = 0.01
        sc_drift_decision = bool(sc_p < 0.01)
        assert fb["drift_detected"] == sc_drift_decision, f"Decision mismatch against SciPy in {name}: fb={fb['drift_detected']}, sc={sc_drift_decision}"


def test_ks_2samp_fallback_threshold_boundary_cases(monkeypatch):
    """Verify fallback behavior on boundary cases near the configured decision threshold alpha = 0.01.

    Case 1: D = 0.23, n = 100 -> p_scipy = 0.009878 (< 0.01), p_fb = 0.008216 (< 0.01)
            Both SciPy and fallback reject null hypothesis (drift_detected = True).
    Case 2: D = 0.22, n = 100 -> p_scipy = 0.015577 (>= 0.01), p_fb = 0.013112 (>= 0.01)
            Both SciPy and fallback fail to reject (drift_detected = False).

    Tolerances:
    - Delta D = 0.000 <= 0.005
    - Delta p <= 0.003 <= 0.005
    - Decision agreement at alpha = 0.01 across threshold
    - Explicit `is_approximate: True` flag on fallback output
    """
    s1 = np.linspace(0, 100, 100)

    # Case 1: Just below alpha=0.01 threshold (rejection / drift detected)
    s2_below = s1.copy()
    s2_below[:23] += 30.0
    s2_below = np.sort(s2_below)

    monkeypatch.setattr(drift_module, "_HAS_SCIPY", True)
    sc_below = calculate_ks_2samp(s1, s2_below, alpha=0.01)
    monkeypatch.setattr(drift_module, "_HAS_SCIPY", False)
    fb_below = calculate_ks_2samp(s1, s2_below, alpha=0.01)

    assert sc_below["drift_detected"] is True, f"SciPy should reject: {sc_below['p_value']}"
    assert fb_below["drift_detected"] is True, f"Fallback should reject: {fb_below['p_value']}"
    assert abs(fb_below["statistic"] - sc_below["statistic"]) <= 0.005
    assert abs(fb_below["p_value"] - sc_below["p_value"]) <= 0.005
    assert fb_below["is_approximate"] is True
    assert sc_below["is_approximate"] is False

    # Case 2: Just above alpha=0.01 threshold (non-rejection / stable)
    s2_above = s1.copy()
    s2_above[:22] += 30.0
    s2_above = np.sort(s2_above)

    monkeypatch.setattr(drift_module, "_HAS_SCIPY", True)
    sc_above = calculate_ks_2samp(s1, s2_above, alpha=0.01)
    monkeypatch.setattr(drift_module, "_HAS_SCIPY", False)
    fb_above = calculate_ks_2samp(s1, s2_above, alpha=0.01)

    assert sc_above["drift_detected"] is False, f"SciPy should not reject: {sc_above['p_value']}"
    assert fb_above["drift_detected"] is False, f"Fallback should not reject: {fb_above['p_value']}"
    assert abs(fb_above["statistic"] - sc_above["statistic"]) <= 0.005
    assert abs(fb_above["p_value"] - sc_above["p_value"]) <= 0.005
    assert fb_above["is_approximate"] is True
    assert sc_above["is_approximate"] is False


def test_ks_2samp_stable_distribution():
    """Samples drawn from identical distribution must not reject null hypothesis."""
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
    current = np.random.lognormal(mean=10.5, sigma=2.5, size=1000)
    res = calculate_ks_2samp(baseline, current, alpha=0.01)
    assert res["statistic"] > 0.20
    assert res["p_value"] < 0.001
    assert res["drift_detected"] is True


# ---------------------------------------------------------------------------
# Insufficient Data Handling Tests
# ---------------------------------------------------------------------------

def test_ks_2samp_insufficient_samples():
    """Empty or insufficient samples (< min_samples) must return explicit 'insufficient_data' state, not 'stable'."""
    # Completely empty
    res_empty = calculate_ks_2samp([], [])
    assert res_empty["status"] == "insufficient_data"
    assert res_empty["statistic"] is None
    assert res_empty["p_value"] is None
    assert res_empty["drift_detected"] is False

    # Sample with only 3 valid numbers (< min_samples 5)
    res_small = calculate_ks_2samp([1.0, 2.0, 3.0], [1.0, 2.0, 3.0], min_samples=5)
    assert res_small["status"] == "insufficient_data"
    assert res_small["statistic"] is None
    assert res_small["p_value"] is None

    # Series with all NaNs
    res_nans = calculate_ks_2samp(pd.Series([np.nan, np.nan]), pd.Series([10.0, 20.0]))
    assert res_nans["status"] == "insufficient_data"
    assert res_nans["statistic"] is None


def test_psi_continuous_insufficient_samples():
    """Continuous PSI with empty or insufficient samples must return tier='insufficient_data', not 'stable'."""
    # Empty
    res_empty = calculate_psi_continuous([], [])
    assert res_empty["tier"] == "insufficient_data"
    assert res_empty["psi"] is None
    assert res_empty["bins"] == 0

    # Below min_samples
    res_small = calculate_psi_continuous([10.0, 20.0, 30.0], [15.0, 25.0, 35.0], min_samples=5)
    assert res_small["tier"] == "insufficient_data"
    assert res_small["psi"] is None


def test_psi_categorical_insufficient_samples():
    """Categorical PSI with empty or insufficient samples must return tier='insufficient_data', not 'stable'."""
    # Empty
    res_empty = calculate_psi_categorical(pd.Series([]), pd.Series([]))
    assert res_empty["tier"] == "insufficient_data"
    assert res_empty["psi"] is None
    assert res_empty["categories"] == []

    # Below min_samples
    res_small = calculate_psi_categorical(pd.Series(["A", "B"]), pd.Series(["A", "B"]), min_samples=5)
    assert res_small["tier"] == "insufficient_data"
    assert res_small["psi"] is None


def test_validate_source_drift_insufficient_data():
    """validate_source_drift with tiny DataFrame (< min_samples) returns 'insufficient_data' status & 'NOT_EVALUATED' action."""
    baseline = pd.DataFrame({"amount": [100.0, 200.0, 300.0], "status": ["COMPLETED"] * 3, "currency": ["USD"] * 3})
    current = pd.DataFrame({"amount": [150.0, 250.0], "status": ["COMPLETED"] * 2, "currency": ["USD"] * 2})

    res = validate_source_drift(baseline, current, min_samples=5)
    assert res["status"] == "insufficient_data"
    assert res["action"] == "NOT_EVALUATED"
    assert res["max_psi"] is None
    assert res["features_evaluated"] == 0


# ---------------------------------------------------------------------------
# Continuous PSI Tests
# ---------------------------------------------------------------------------

def test_psi_continuous_stable():
    """Samples from the same distribution must yield PSI < 0.10 (stable)."""
    np.random.seed(123)
    baseline = np.random.lognormal(mean=8.5, sigma=2.5, size=2000)
    current = np.random.lognormal(mean=8.5, sigma=2.5, size=2000)
    res = calculate_psi_continuous(baseline, current, bins=10)
    assert res["psi"] is not None
    assert res["psi"] < 0.10
    assert res["tier"] == "stable"


def test_psi_continuous_moderate_shift():
    """Moderate distribution shift must yield 0.08 <= PSI < 0.35."""
    np.random.seed(123)
    baseline = np.random.lognormal(mean=8.5, sigma=2.0, size=2000)
    current = np.random.lognormal(mean=9.3, sigma=2.0, size=2000)
    res = calculate_psi_continuous(baseline, current, bins=10)
    assert res["psi"] is not None
    assert 0.08 <= res["psi"] <= 0.35
    assert res["tier"] in ("moderate", "significant")


def test_psi_continuous_significant_shift():
    """Severe distribution shift must exceed critical threshold (PSI >= 0.25)."""
    np.random.seed(123)
    baseline = np.random.lognormal(mean=8.5, sigma=2.0, size=2000)
    current = np.random.lognormal(mean=10.5, sigma=2.0, size=2000)
    res = calculate_psi_continuous(baseline, current, bins=10)
    assert res["psi"] is not None
    assert res["psi"] >= 0.25
    assert res["tier"] == "significant"


# ---------------------------------------------------------------------------
# Categorical PSI Tests
# ---------------------------------------------------------------------------

def test_psi_categorical_stable():
    """Similar category distributions must yield stable tier."""
    np.random.seed(42)
    cats = ["COMPLETED", "PENDING", "FAILED", "REVERSED"]
    p_base = [0.82, 0.10, 0.05, 0.03]
    baseline = pd.Series(np.random.choice(cats, size=1000, p=p_base))
    current = pd.Series(np.random.choice(cats, size=1000, p=[0.81, 0.11, 0.05, 0.03]))
    res = calculate_psi_categorical(baseline, current)
    assert res["psi"] is not None
    assert res["psi"] < 0.05
    assert res["tier"] == "stable"


def test_psi_categorical_significant():
    """Major category shift must trigger significant drift tier."""
    np.random.seed(42)
    cats = ["COMPLETED", "PENDING", "FAILED", "REVERSED"]
    p_base = [0.82, 0.10, 0.05, 0.03]
    p_shift = [0.35, 0.25, 0.25, 0.15]
    baseline = pd.Series(np.random.choice(cats, size=1000, p=p_base))
    current = pd.Series(np.random.choice(cats, size=1000, p=p_shift))
    res = calculate_psi_categorical(baseline, current)
    assert res["psi"] is not None
    assert res["psi"] >= 0.25
    assert res["tier"] == "significant"


# ---------------------------------------------------------------------------
# End-to-End Validator & Screening Recommendation Tests
# ---------------------------------------------------------------------------

def test_quarantine_enforcement_on_clean_static_batch():
    """Batch passing 100% of static checks must trigger quarantine recommendation when severe drift is present."""
    from datetime import datetime, timedelta
    today = datetime.now()
    n = 500

    np.random.seed(99)
    baseline_df = pd.DataFrame({
        "record_id": [f"BASE_{i:06d}" for i in range(n)],
        "account_id": [f"ACC{100000 + i}" for i in range(n)],
        "transaction_date": [today - timedelta(days=(i % 30) + 1) for i in range(n)],
        "amount": np.random.lognormal(mean=8.5, sigma=1.2, size=n),
        "status": ["COMPLETED"] * int(n * 0.82) + ["PENDING"] * int(n * 0.10) + ["FAILED"] * int(n * 0.05) + ["REVERSED"] * (n - int(n * 0.97)),
        "source_code": ["SRC01"] * n,
        "currency": ["USD"] * n,
    })

    current_amounts = np.random.lognormal(mean=10.2, sigma=1.2, size=n)
    current_amounts = np.clip(current_amounts, 1.0, 999999.0)

    current_df = pd.DataFrame({
        "record_id": [f"CURR_{i:06d}" for i in range(n)],
        "account_id": [f"ACC{200000 + i}" for i in range(n)],
        "transaction_date": [today - timedelta(days=(i % 30) + 1) for i in range(n)],
        "amount": current_amounts,
        "status": ["FAILED"] * int(n * 0.50) + ["REVERSED"] * int(n * 0.30) + ["PENDING"] * int(n * 0.15) + ["COMPLETED"] * (n - int(n * 0.95)),
        "source_code": ["SRC01"] * n,
        "currency": ["USD"] * n,
    })

    res = validate_source("BranchOps_Export", current_df, baseline_df=baseline_df)
    assert res["total_issues"] == 0
    assert res["overall_pass_pct"] == 100.0
    assert res["health"] == "critical"
    assert res["quarantine_recommended"] is True
    assert res["quarantined"] is True
    assert "quarantine_reason" in res
    assert "Statistical distribution drift critical" in res["quarantine_reason"]
