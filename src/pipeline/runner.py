"""
src/pipeline/runner.py
=======================
Full-pipeline orchestrator for synthetic data pipeline validation,
statistical distribution drift screening, and downstream gate enforcement.

Executes:
1. Synthetic demonstration data generation across configured sources.
2. Static invariant contract checks (Completeness, Business Rules, Referential Integrity, Uniqueness, Range Bounds).
3. Statistical distribution drift screening (Two-Sample KS test and PSI deciles).
4. Downstream ingestion gate enforcement (isolates quarantined batches and commits clean batches).
5. Consolidation of metrics into validation_report.json and synchronization into index.html.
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
from src.pipeline.gate import DownstreamGate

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

    Parameters
    ----------
    enable_drift : bool, default True
        Whether to execute statistical distribution drift screening.
    sync_html : bool, default True
        Whether to update the inline DATA payload in index.html.

    Returns
    -------
    dict[str, Any]
        The full pipeline validation report dictionary.
    """
    config = _load_config()
    sim = config.get("simulation", {})
    gate_cfg = config.get("gate", {})
    output_path = _PROJECT_ROOT / config.get("output", {}).get("path", "validation_report.json")

    clean_dir = _PROJECT_ROOT / gate_cfg.get("clean_dir", "data/clean")
    quarantine_dir = _PROJECT_ROOT / gate_cfg.get("quarantine_dir", "data/quarantine")
    held_dir = _PROJECT_ROOT / gate_cfg.get("held_dir", "data/held")
    gate_policy = gate_cfg.get("policy", "quarantine_on_critical")
    insufficient_policy = gate_cfg.get("insufficient_data_policy", "admit_with_screening_flag")

    gate = DownstreamGate(
        clean_dir=clean_dir,
        quarantine_dir=quarantine_dir,
        held_dir=held_dir,
        gate_policy=gate_policy,
        insufficient_data_policy=insufficient_policy,
    )

    n_sources = int(sim.get("n_sources", 15))
    min_records = int(sim.get("min_records_per_source", 400))
    max_records = int(sim.get("max_records_per_source", 1200))
    seed = int(sim.get("seed", 42))

    random.seed(seed)
    np.random.seed(seed)

    demo_sources = SOURCE_NAMES[:n_sources]
    records_per_source = [random.randint(min_records, max_records) for _ in demo_sources]

    # Explicit demonstration profile for source 14 (RegulatoryReport_DB):
    # Micro-batch of 3 records (< min_samples 5) to demonstrate explicit 'insufficient_data' state
    for idx, s in enumerate(demo_sources):
        if s == "RegulatoryReport_DB":
            records_per_source[idx] = 3

    print("Data Pipeline Validator & Statistical Drift Screening Monitor")
    print("=" * 64)
    print(f"Processing {len(demo_sources)} synthetic demonstration sources ({sum(records_per_source):,} total records)...")
    if enable_drift:
        print("Statistical drift screening: ENABLED (KS alpha=0.01, PSI deciles, min_samples=5)")
    print(f"Downstream gate enforcement: ACTIVE (Policy: {gate_policy})")

    all_results: list[dict[str, Any]] = []
    total_records = 0
    start = time.time()

    for i, (source, n_records) in enumerate(zip(demo_sources, records_per_source), 1):
        baseline_df = generate_baseline_reference(source, n_records=1000) if enable_drift else None

        # Synthetic demonstration profiles:
        # WireTransfer_Log: moderate status distribution shift
        # BranchOps_Export: severe transaction scaling & status shift (quarantine screening trigger)
        drift_profile = None
        if enable_drift:
            if source == "WireTransfer_Log":
                drift_profile = {
                    "status_p": [0.65, 0.15, 0.12, 0.08]
                }
            elif source == "BranchOps_Export":
                drift_profile = {
                    "amount_mean": 9.8,
                    "amount_sigma": 1.5,
                    "status_p": [0.35, 0.25, 0.25, 0.15],
                }

        df = generate_source_data(source, n_records, drift_profile=drift_profile)
        result = validate_source(source, df, baseline_df=baseline_df)

        # Enforce downstream gate
        gate_decision = gate.route_batch(source, df, result)
        result["gate"] = gate_decision.to_dict()

        all_results.append(result)
        total_records += n_records

        h = result["health"]
        icon = "OK" if h == "healthy" else "!!" if h == "warning" else "XX"
        drift_str = ""
        if "drift" in result:
            d = result["drift"]
            d_act = d["action"]
            max_psi = d["max_psi"]
            psi_label = f"{max_psi:5.3f}" if max_psi is not None else "  N/A"
            drift_str = f" | Drift PSI: {psi_label} [{d_act}]"

        gate_str = f" -> Gate: {gate_decision.gate_action}"
        print(
            f"  [{i:02d}] {source:<24} {icon} {h:8s} "
            f"{result['overall_pass_pct']:5.1f}% ({result['total_issues']} issues){drift_str}{gate_str}"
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

    # Drift screening aggregates
    quarantined_sources = [r["source"] for r in all_results if r.get("quarantine_recommended")]
    drift_healthy = sum(1 for r in all_results if r.get("drift", {}).get("status") == "healthy")
    drift_warning = sum(1 for r in all_results if r.get("drift", {}).get("status") == "warning")
    drift_critical = sum(1 for r in all_results if r.get("drift", {}).get("status") == "critical")
    drift_insufficient = sum(1 for r in all_results if r.get("drift", {}).get("status") == "insufficient_data")

    evaluated_psis = [
        r.get("drift", {}).get("max_psi")
        for r in all_results
        if r.get("drift", {}).get("max_psi") is not None
    ]
    mean_psi = round(float(np.mean(evaluated_psis)), 4) if evaluated_psis else 0.0

    # Gate enforcement aggregates
    gate_quarantined = sum(1 for r in all_results if r.get("gate", {}).get("gate_action") == "ENFORCED_QUARANTINE")
    gate_admitted = sum(1 for r in all_results if r.get("gate", {}).get("gate_action") == "ADMITTED")
    gate_held = sum(1 for r in all_results if r.get("gate", {}).get("gate_action") == "HELD_INSUFFICIENT_DATA")

    output: dict[str, Any] = {
        "generated": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "elapsed_seconds": elapsed,
        "is_synthetic_demonstration": True,
        "summary": {
            "total_sources": len(demo_sources),
            "total_records": total_records,
            "total_issues": total_issues,
            "healthy": healthy,
            "warning": warning,
            "critical": critical,
            "overall_pass_pct": round(
                (total_records * n_checks - total_issues) / (total_records * n_checks) * 100, 2
            ) if total_records > 0 else 0.0,
        },
        "drift_summary": {
            "enabled": enable_drift,
            "monitored_sources": len(demo_sources),
            "evaluated_sources": len(evaluated_psis),
            "insufficient_data_sources": drift_insufficient,
            "stable": drift_healthy,
            "warning": drift_warning,
            "critical": drift_critical,
            "quarantine_recommended": len(quarantined_sources),
            "quarantined_sources": quarantined_sources,
            "mean_psi": mean_psi,
        },
        "gate_summary": {
            "policy": gate_policy,
            "insufficient_data_policy": insufficient_policy,
            "quarantined_batches": gate_quarantined,
            "admitted_batches": gate_admitted,
            "held_batches": gate_held,
            "clean_storage": "data/clean",
            "quarantine_storage": "data/quarantine",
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
            f"Drift Screening: {drift_healthy} stable / {drift_warning} warning / "
            f"{drift_critical} critical / {drift_insufficient} insufficient data · Mean PSI: {mean_psi:.4f}"
        )
    print(
        f"Gate Enforcement: {gate_quarantined} quarantined (isolated) · "
        f"{gate_admitted} admitted (clean) · {gate_held} held"
    )
    print(f"Completed in {elapsed}s · Saved: {output_path}")

    return output
