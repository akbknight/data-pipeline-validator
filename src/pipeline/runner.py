"""
src/pipeline/runner.py
=======================
Full-pipeline orchestrator.

Reads simulation parameters from the config, generates synthetic data for
each source, delegates per-source validation to ``validate_source``,
aggregates statistics, and writes the JSON report consumed by the dashboard.
"""

from __future__ import annotations

import json
import random
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np
import yaml

from src.data.generator import (
    generate_source_data,
    generate_baseline_reference,
    SOURCE_NAMES,
)
from src.pipeline.validator import validate_source

# Project root is three levels up from this file
_PROJECT_ROOT = Path(__file__).parent.parent.parent
_CONFIG_PATH = _PROJECT_ROOT / "configs" / "validation" / "rules.yaml"


def _load_config() -> dict[str, Any]:
    if _CONFIG_PATH.exists():
        with open(_CONFIG_PATH, "r", encoding="utf-8") as fh:
            return yaml.safe_load(fh)
    return {}


def run_pipeline(enable_drift: bool = True, sync_html: bool = True) -> dict[str, Any]:
    """Execute the full validation pipeline and write the JSON report.

    Reads simulation parameters (n_sources, record counts, seed) from
    ``configs/validation/rules.yaml``. For each source: establishes a baseline
    distribution, generates synthetic data, validates static integrity rules,
    monitors statistical distribution drift (Kolmogorov-Smirnov and PSI), and
    enforces quarantine protocols. Writes the aggregated report to the
    configured output path (default: ``validation_report.json``) and optionally
    syncs it directly into ``index.html`` for standalone browser rendering.

    Parameters
    ----------
    enable_drift : bool, default True
        Whether to execute statistical distribution drift monitoring.
    sync_html : bool, default True
        Whether to update the inline DATA payload in index.html.

    Returns
    -------
    dict[str, Any]
        The full pipeline validation report dictionary.
    """
    config = _load_config()
    sim = config.get("simulation", {})
    output_path = _PROJECT_ROOT / config.get("output", {}).get("path", "validation_report.json")

    n_sources = int(sim.get("n_sources", 15))
    min_records = int(sim.get("min_records_per_source", 400))
    max_records = int(sim.get("max_records_per_source", 1200))
    seed = int(sim.get("seed", 42))

    random.seed(seed)
    np.random.seed(seed)

    demo_sources = SOURCE_NAMES[:n_sources]
    records_per_source = [random.randint(min_records, max_records) for _ in demo_sources]

    print("Data Pipeline Validator & Statistical Drift Monitor")
    print("=" * 52)
    print(f"Processing {len(demo_sources)} sources ({sum(records_per_source):,} total records)...")
    if enable_drift:
        print("Statistical drift detection: ENABLED (KS 2-sample alpha=0.01, PSI deciles)")

    all_results: list[dict[str, Any]] = []
    total_records = 0
    start = time.time()

    for i, (source, n_records) in enumerate(zip(demo_sources, records_per_source), 1):
        baseline_df = generate_baseline_reference(source, n_records=1000) if enable_drift else None

        # Simulated operational profiles:
        # Source 9 (WireTransfer_Log) exhibits moderate status drift (alert / investigate)
        # Source 15 (BranchOps_Export) exhibits significant transaction scaling drift (quarantined)
        drift_profile = None
        if enable_drift:
            if source == "WireTransfer_Log":
                drift_profile = {
                    "status_p": [0.65, 0.15, 0.12, 0.08]  # Status shift: 82% -> 65% completed
                }
            elif source == "BranchOps_Export":
                drift_profile = {
                    "amount_mean": 9.8,
                    "amount_sigma": 1.5,
                    "status_p": [0.35, 0.25, 0.25, 0.15],
                }  # Severe amount & status shift

        df = generate_source_data(source, n_records, drift_profile=drift_profile)
        result = validate_source(source, df, baseline_df=baseline_df)
        all_results.append(result)
        total_records += n_records

        h = result["health"]
        icon = "OK" if h == "healthy" else "!!" if h == "warning" else "XX"
        drift_str = ""
        if "drift" in result:
            d = result["drift"]
            d_act = d["action"]
            max_psi = d["max_psi"]
            drift_str = f" | Drift PSI: {max_psi:5.3f} [{d_act}]"
        print(
            f"  [{i:02d}] {source:<24} {icon} {h:8s} "
            f"{result['overall_pass_pct']:5.1f}% ({result['total_issues']} issues){drift_str}"
        )

    elapsed = round(time.time() - start, 2)

    # ── Aggregate statistics ──────────────────────────────────────────────
    total_issues = sum(r["total_issues"] for r in all_results)
    healthy = sum(1 for r in all_results if r["health"] == "healthy")
    warning = sum(1 for r in all_results if r["health"] == "warning")
    critical = sum(1 for r in all_results if r["health"] == "critical")

    category_issues: dict[str, int] = {}
    for r in all_results:
        for c in r["checks"]:
            cat = c["category"]
            category_issues[cat] = category_issues.get(cat, 0) + c["failed"]

    n_checks = len(all_results[0]["checks"]) if all_results else 7

    # Drift aggregates
    quarantined_sources = [r["source"] for r in all_results if r.get("quarantined")]
    drift_healthy = sum(1 for r in all_results if r.get("drift", {}).get("status") == "healthy")
    drift_warning = sum(1 for r in all_results if r.get("drift", {}).get("status") == "warning")
    drift_critical = sum(1 for r in all_results if r.get("drift", {}).get("status") == "critical")
    mean_psi = (
        round(float(np.mean([r.get("drift", {}).get("max_psi", 0.0) for r in all_results])), 4)
        if all_results
        else 0.0
    )

    output: dict[str, Any] = {
        "generated": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "elapsed_seconds": elapsed,
        "summary": {
            "total_sources": len(demo_sources),
            "total_records": total_records,
            "total_issues": total_issues,
            "healthy": healthy,
            "warning": warning,
            "critical": critical,
            "overall_pass_pct": round(
                (total_records * n_checks - total_issues) / (total_records * n_checks) * 100, 2
            ),
        },
        "drift_summary": {
            "enabled": enable_drift,
            "monitored_sources": len(demo_sources),
            "stable": drift_healthy,
            "warning": drift_warning,
            "critical": drift_critical,
            "quarantined": len(quarantined_sources),
            "quarantined_sources": quarantined_sources,
            "mean_psi": mean_psi,
        },
        "category_breakdown": [
            {"category": k, "issues": v}
            for k, v in sorted(category_issues.items(), key=lambda x: -x[1])
        ],
        "sources": all_results,
    }

    with open(output_path, "w", encoding="utf-8") as fh:
        json.dump(output, fh, indent=2, default=str)

    if sync_html:
        html_path = _PROJECT_ROOT / "index.html"
        if html_path.exists():
            with open(html_path, "r", encoding="utf-8") as fh:
                html_content = fh.read()
            json_str = json.dumps(output, default=str)
            pattern = re.compile(r"const DATA = \{.*?\};", re.DOTALL)
            if pattern.search(html_content):
                updated_html = pattern.sub(f"const DATA = {json_str};", html_content, count=1)
                with open(html_path, "w", encoding="utf-8") as fh:
                    fh.write(updated_html)

    print(
        f"\nSummary: {total_records:,} records · {total_issues} issues · "
        f"{healthy} healthy / {warning} warning / {critical} critical"
    )
    if enable_drift:
        print(
            f"Drift Summary: {drift_healthy} stable / {drift_warning} warning / "
            f"{drift_critical} critical ({len(quarantined_sources)} quarantined) · Mean PSI: {mean_psi:.4f}"
        )
    print(f"Completed in {elapsed}s · Saved: {output_path}")

    return output
