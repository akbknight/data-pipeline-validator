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
