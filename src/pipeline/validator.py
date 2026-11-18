"""
src/pipeline/validator.py
==========================
Per-source validation orchestrator.

Loads configuration from ``configs/validation/rules.yaml`` (resolved
relative to the project root), applies all seven check functions, and
returns a standardised result dict consumed by the runner, downstream gate,
and JSON report.

Health scoring
--------------
Health tier thresholds are read from the config:
  healthy  : overall_pass_pct >= thresholds.health_healthy  (default 99.0)
  warning  : overall_pass_pct >= thresholds.health_warning  (default 97.5)
  critical : overall_pass_pct <  thresholds.health_warning

When a reference baseline distribution is supplied, evaluates statistical
distribution drift across continuous and categorical features. Drift detection
operates as a configurable screening layer; batches triggering critical
screening alerts recommend quarantine to the downstream ingestion gate.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import pandas as pd
import yaml

from src.checks import ALL_CHECKS
from src.checks.drift import validate_source_drift

# ---------------------------------------------------------------------------
# Config loading (cached at module level; safe for single-process use)
# ---------------------------------------------------------------------------

_CONFIG_PATH = Path(__file__).parent.parent.parent / "configs" / "validation" / "rules.yaml"
_config_cache: dict[str, Any] | None = None


def _load_config() -> dict[str, Any]:
    """Load and cache the validation rules YAML config."""
    global _config_cache
    if _config_cache is None:
        if _CONFIG_PATH.exists():
            with open(_CONFIG_PATH, "r", encoding="utf-8") as fh:
                _config_cache = yaml.safe_load(fh)
        else:
            _config_cache = {}
    return _config_cache


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def validate_source(
    source_name: str,
    df: pd.DataFrame,
    baseline_df: pd.DataFrame | None = None,
) -> dict[str, Any]:
    """Run all validation checks against a single source DataFrame.

    Parameters
    ----------
    source_name : str
        Human-readable label for this data source.
    df : pd.DataFrame
        Fully-loaded source DataFrame. Must contain columns: record_id,
        account_id, transaction_date, amount, status, source_code, currency.
    baseline_df : pd.DataFrame, optional
        Baseline reference DataFrame for statistical distribution drift screening.

    Returns
    -------
    dict
        Keys: source, records, checks, total_issues, overall_pass_pct, health,
        quarantine_recommended, quarantine_reason, and optionally drift.
    """
    config = _load_config()
    thresholds = config.get("thresholds", {})
    healthy_threshold = float(thresholds.get("health_healthy", 99.0))
    warning_threshold = float(thresholds.get("health_warning", 97.5))

    n = len(df)
    checks = [check_fn(df, config) for check_fn in ALL_CHECKS]

    total_issues = sum(c["failed"] for c in checks)
    n_checks = len(checks)
    overall_pass = round((n * n_checks - total_issues) / (n * n_checks) * 100, 1) if n > 0 else 0.0

    if overall_pass >= healthy_threshold:
        health = "healthy"
    elif overall_pass >= warning_threshold:
        health = "warning"
    else:
        health = "critical"

    result: dict[str, Any] = {
        "source": source_name,
        "records": n,
        "checks": checks,
        "total_issues": total_issues,
        "overall_pass_pct": overall_pass,
        "health": health,
    }

    if baseline_df is not None:
        drift_report = validate_source_drift(baseline_df, df, config)
        result["drift"] = drift_report

        if drift_report["status"] == "insufficient_data":
            result["drift_status"] = "insufficient_data"
            result["quarantine_recommended"] = False
            result["quarantined"] = False
            result["quarantine_reason"] = None
        elif drift_report["status"] == "critical":
            result["health"] = "critical"
            result["quarantine_recommended"] = True
            result["quarantined"] = True
            max_psi_str = f"{drift_report['max_psi']:.4f}" if drift_report["max_psi"] is not None else "N/A"
            result["quarantine_reason"] = f"Statistical distribution drift critical (Max PSI: {max_psi_str})"
            result["drift_status"] = "critical"
        elif drift_report["status"] == "warning":
            if health == "healthy":
                result["health"] = "warning"
            result["quarantine_recommended"] = False
            result["quarantined"] = False
            result["quarantine_reason"] = None
            result["drift_status"] = "warning"
        else:
            result["quarantine_recommended"] = False
            result["quarantined"] = False
            result["quarantine_reason"] = None
            result["drift_status"] = "healthy"

    return result
