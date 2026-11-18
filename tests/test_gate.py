"""
tests/test_gate.py
==================
Unit and integration tests for DownstreamGate quarantine isolation and admission enforcement.
"""

import json
import shutil
import tempfile
from pathlib import Path

import pandas as pd
import pytest

from src.pipeline.gate import DownstreamGate


@pytest.fixture
def temp_dirs():
    tmp = tempfile.mkdtemp()
    clean = Path(tmp) / "clean"
    quarantine = Path(tmp) / "quarantine"
    held = Path(tmp) / "held"
    yield {"clean": clean, "quarantine": quarantine, "held": held, "root": tmp}
    shutil.rmtree(tmp, ignore_errors=True)


def _dummy_df(n: int = 10) -> pd.DataFrame:
    return pd.DataFrame({
        "record_id": [f"REC_{i}" for i in range(n)],
        "amount": [100.0 + i for i in range(n)],
        "status": ["COMPLETED"] * n,
    })


def test_gate_admits_clean_batch(temp_dirs):
    """Batches passing static rules and drift screening must be committed to clean storage."""
    gate = DownstreamGate(
        clean_dir=temp_dirs["clean"],
        quarantine_dir=temp_dirs["quarantine"],
        held_dir=temp_dirs["held"],
    )
    df = _dummy_df(20)
    validation_result = {
        "health": "healthy",
        "quarantine_recommended": False,
        "overall_pass_pct": 100.0,
        "total_issues": 0,
        "drift": {"status": "healthy", "action": "PROCEED", "max_psi": 0.02},
    }

    decision = gate.route_batch("CoreBanking_API", df, validation_result)
    assert decision.admitted is True
    assert decision.gate_action == "ADMITTED"
    assert Path(decision.destination_path).exists()
    assert Path(decision.destination_path).parent == temp_dirs["clean"]
    assert len(list(temp_dirs["quarantine"].glob("*"))) == 0


def test_gate_enforces_quarantine_on_critical_drift(temp_dirs):
    """Batches flagged with critical drift screening must be blocked from clean store and isolated."""
    gate = DownstreamGate(
        clean_dir=temp_dirs["clean"],
        quarantine_dir=temp_dirs["quarantine"],
        held_dir=temp_dirs["held"],
    )
    df = _dummy_df(50)
    validation_result = {
        "health": "critical",
        "quarantine_recommended": True,
        "quarantine_reason": "Statistical distribution drift critical (Max PSI: 0.8520)",
        "overall_pass_pct": 99.5,
        "total_issues": 3,
        "drift": {"status": "critical", "action": "QUARANTINE_RECOMMENDED", "max_psi": 0.852},
    }

    decision = gate.route_batch("BranchOps_Export", df, validation_result)
    assert decision.admitted is False
    assert decision.gate_action == "ENFORCED_QUARANTINE"
    assert Path(decision.destination_path).exists()
    assert Path(decision.destination_path).parent == temp_dirs["quarantine"]

    # Verify no file entered clean storage
    assert len(list(temp_dirs["clean"].glob("*"))) == 0

    # Verify manifest JSON was written
    manifest_files = list(temp_dirs["quarantine"].glob("*_manifest.json"))
    assert len(manifest_files) == 1
    with open(manifest_files[0], "r", encoding="utf-8") as fh:
        manifest = json.load(fh)
    assert manifest["source"] == "BranchOps_Export"
    assert "quarantine_reason" in manifest
    assert manifest["drift_metrics"]["max_psi"] == 0.852


def test_gate_handles_insufficient_data_hold_policy(temp_dirs):
    """Under hold_for_batch policy, insufficient data batches must route to held storage."""
    gate = DownstreamGate(
        clean_dir=temp_dirs["clean"],
        quarantine_dir=temp_dirs["quarantine"],
        held_dir=temp_dirs["held"],
        insufficient_data_policy="hold_for_batch",
    )
    df = _dummy_df(3)
    validation_result = {
        "health": "healthy",
        "quarantine_recommended": False,
        "overall_pass_pct": 100.0,
        "total_issues": 0,
        "drift": {"status": "insufficient_data", "action": "NOT_EVALUATED", "max_psi": None},
    }

    decision = gate.route_batch("MicroBatch_Staging", df, validation_result)
    assert decision.admitted is False
    assert decision.gate_action == "HELD_INSUFFICIENT_DATA"
    assert Path(decision.destination_path).parent == temp_dirs["held"]
    assert len(list(temp_dirs["clean"].glob("*"))) == 0
    assert len(list(temp_dirs["quarantine"].glob("*"))) == 0


def test_gate_handles_insufficient_data_admit_policy(temp_dirs):
    """Under admit_with_screening_flag policy, batch is admitted to clean store."""
    gate = DownstreamGate(
        clean_dir=temp_dirs["clean"],
        quarantine_dir=temp_dirs["quarantine"],
        held_dir=temp_dirs["held"],
        insufficient_data_policy="admit_with_screening_flag",
    )
    df = _dummy_df(3)
    validation_result = {
        "health": "healthy",
        "quarantine_recommended": False,
        "overall_pass_pct": 100.0,
        "total_issues": 0,
        "drift": {"status": "insufficient_data", "action": "NOT_EVALUATED", "max_psi": None},
    }

    decision = gate.route_batch("MicroBatch_Staging", df, validation_result)
    assert decision.admitted is True
    assert decision.gate_action == "ADMITTED"
    assert Path(decision.destination_path).parent == temp_dirs["clean"]


def test_gate_unsupported_policies_raise_value_error(temp_dirs):
    """Unsupported gate or insufficient data policy values must raise ValueError explicitly."""
    with pytest.raises(ValueError, match="Unsupported gate policy"):
        DownstreamGate(
            clean_dir=temp_dirs["clean"],
            gate_policy="unsupported_policy",  # type: ignore
        )

    with pytest.raises(ValueError, match="Unsupported insufficient data policy"):
        DownstreamGate(
            clean_dir=temp_dirs["clean"],
            insufficient_data_policy="unsupported_policy",  # type: ignore
        )


def test_gate_distinct_policy_behavior(temp_dirs):
    """Verify distinct routing behavior across gate policies:

    1. quarantine_on_critical: quarantines either static contract breaches or drift alerts.
    2. quarantine_on_drift: quarantines specifically on critical drift, admitting static failures.
    3. audit_only: admits all batches to clean store regardless of status.
    """
    df = _dummy_df(25)

    # Scenario A: Static critical failure, but distribution drift is healthy/stable
    static_critical_result = {
        "health": "critical",
        "quarantine_recommended": False,
        "overall_pass_pct": 88.0,
        "total_issues": 12,
        "drift": {"status": "healthy", "action": "PROCEED", "max_psi": 0.04},
    }

    gate_crit = DownstreamGate(clean_dir=temp_dirs["clean"], quarantine_dir=temp_dirs["quarantine"], gate_policy="quarantine_on_critical")
    dec_crit = gate_crit.route_batch("Feed_StaticCrit", df, static_critical_result, batch_id="b_crit_static")
    assert dec_crit.gate_action == "ENFORCED_QUARANTINE"
    assert dec_crit.admitted is False

    gate_drift_only = DownstreamGate(clean_dir=temp_dirs["clean"], quarantine_dir=temp_dirs["quarantine"], gate_policy="quarantine_on_drift")
    dec_drift_only = gate_drift_only.route_batch("Feed_StaticCrit", df, static_critical_result, batch_id="b_drift_static")
    # Under quarantine_on_drift, static failures are admitted to clean store because drift is healthy
    assert dec_drift_only.gate_action == "ADMITTED"
    assert dec_drift_only.admitted is True

    gate_audit = DownstreamGate(clean_dir=temp_dirs["clean"], quarantine_dir=temp_dirs["quarantine"], gate_policy="audit_only")
    dec_audit = gate_audit.route_batch("Feed_StaticCrit", df, static_critical_result, batch_id="b_audit_static")
    assert dec_audit.gate_action == "ADMITTED"
    assert dec_audit.admitted is True

    # Scenario B: Static 100% pass, but distribution drift is critical
    drift_critical_result = {
        "health": "healthy",
        "quarantine_recommended": True,
        "quarantine_reason": "Statistical distribution drift critical (max PSI=0.65)",
        "overall_pass_pct": 100.0,
        "total_issues": 0,
        "drift": {"status": "critical", "action": "QUARANTINE_RECOMMENDED", "max_psi": 0.65},
    }

    dec_crit_drift = gate_crit.route_batch("Feed_DriftCrit", df, drift_critical_result, batch_id="b_crit_drift")
    assert dec_crit_drift.gate_action == "ENFORCED_QUARANTINE"
    assert dec_crit_drift.admitted is False

    dec_drift_crit = gate_drift_only.route_batch("Feed_DriftCrit", df, drift_critical_result, batch_id="b_drift_drift")
    assert dec_drift_crit.gate_action == "ENFORCED_QUARANTINE"
    assert dec_drift_crit.admitted is False


def test_gate_repeat_batch_overwrite_protection(temp_dirs):
    """Repeat batches attempting to reuse an existing batch ID must be rejected to protect evidence."""
    gate = DownstreamGate(
        clean_dir=temp_dirs["clean"],
        quarantine_dir=temp_dirs["quarantine"],
        held_dir=temp_dirs["held"],
        allow_overwrite=False,
    )
    df1 = _dummy_df(10)
    df2 = _dummy_df(20)

    res_clean = {
        "health": "healthy",
        "quarantine_recommended": False,
        "overall_pass_pct": 100.0,
        "total_issues": 0,
        "drift": {"status": "healthy", "action": "PROCEED", "max_psi": 0.02},
    }

    # First run succeeds
    dec1 = gate.route_batch("CoreBanking_API", df1, res_clean, batch_id="batch_repeat_001")
    assert dec1.admitted is True
    assert Path(dec1.destination_path).exists()

    # Second run with same ID must raise FileExistsError
    with pytest.raises(FileExistsError, match="Clean batch destination file already exists"):
        gate.route_batch("CoreBanking_API", df2, res_clean, batch_id="batch_repeat_001")

    # Repeat with quarantine batch
    res_crit = {
        "health": "critical",
        "quarantine_recommended": True,
        "quarantine_reason": "Drift critical",
        "overall_pass_pct": 98.0,
        "total_issues": 5,
        "drift": {"status": "critical", "action": "QUARANTINE_RECOMMENDED", "max_psi": 0.40},
    }
    dec_q1 = gate.route_batch("Risk_Feed", df1, res_crit, batch_id="batch_quarantine_001")
    assert dec_q1.admitted is False

    with pytest.raises(FileExistsError, match="Audit evidence or quarantine file already exists"):
        gate.route_batch("Risk_Feed", df2, res_crit, batch_id="batch_quarantine_001")

    # Overwrite explicitly allowed
    dec_override = gate.route_batch(
        "Risk_Feed", df2, res_crit, batch_id="batch_quarantine_001", allow_overwrite=True
    )
    assert dec_override.admitted is False
