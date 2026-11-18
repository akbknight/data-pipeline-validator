"""
src/pipeline/gate.py
====================
Downstream Ingestion Gate and Quarantine Isolation Enforcement.

This module enforces data contracts and screening recommendations at the boundary
between upstream pipeline validation and downstream consumption (data warehouse,
feature store, risk models).

Architecture & Separation of Concerns:
--------------------------------------
1. Upstream Validation & Drift Screening (validator.py, drift.py):
   Evaluates data against static rules and baseline distribution profiles.
   Produces analytical metrics, health tiers, and screening recommendations
   ('QUARANTINE_RECOMMENDED', 'INVESTIGATE', 'PROCEED', 'NOT_EVALUATED').

2. Downstream Ingestion Gate (gate.py):
   Enforces physical gating rules. It physically intercepts incoming batches:
   - Admitted Batches: Committed to clean destination storage (`data/clean/`).
   - Quarantined Batches: Physically blocked from clean destination storage and
     isolated to quarantine storage (`data/quarantine/`) alongside an immutable
     JSON audit manifest.
   - Insufficient Data Batches: Handled according to configurable gate policy
     ('admit_with_screening_flag' or 'hold_for_batch').
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal
import pandas as pd


GatePolicy = Literal["quarantine_on_critical", "quarantine_on_drift", "audit_only"]
InsufficientDataPolicy = Literal["admit_with_screening_flag", "hold_for_batch"]


@dataclass
class GateDecision:
    """Represents an immutable downstream gate routing decision."""
    source: str
    gate_action: Literal["ENFORCED_QUARANTINE", "ADMITTED", "HELD_INSUFFICIENT_DATA"]
    admitted: bool
    destination_path: str
    quarantine_reason: str | None
    audit_id: str
    timestamp: str
    record_count: int
    screening_recommendation: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class DownstreamGate:
    """Physical enforcement gate controlling downstream dataset ingestion."""

    def __init__(
        self,
        clean_dir: str | Path | None = None,
        quarantine_dir: str | Path | None = None,
        held_dir: str | Path | None = None,
        gate_policy: GatePolicy = "quarantine_on_critical",
        insufficient_data_policy: InsufficientDataPolicy = "admit_with_screening_flag",
    ):
        project_root = Path(__file__).parent.parent.parent
        self.clean_dir = Path(clean_dir) if clean_dir else project_root / "data" / "clean"
        self.quarantine_dir = Path(quarantine_dir) if quarantine_dir else project_root / "data" / "quarantine"
        self.held_dir = Path(held_dir) if held_dir else project_root / "data" / "held"

        self.gate_policy = gate_policy
        self.insufficient_data_policy = insufficient_data_policy

        self.clean_dir.mkdir(parents=True, exist_ok=True)
        self.quarantine_dir.mkdir(parents=True, exist_ok=True)
        self.held_dir.mkdir(parents=True, exist_ok=True)

    def route_batch(
        self,
        source_name: str,
        df: pd.DataFrame,
        validation_result: dict[str, Any],
        batch_id: str | None = None,
    ) -> GateDecision:
        """Evaluate validation metrics and physically route batch data.

        Parameters
        ----------
        source_name : str
            Identifier of the incoming feed.
        df : pd.DataFrame
            The batch dataset.
        validation_result : dict
            Result dictionary from `validate_source`.
        batch_id : str, optional
            Optional unique batch identifier.

        Returns
        -------
        GateDecision
            The explicit gate routing decision.
        """
        audit_id = batch_id or f"{source_name}_{uuid.uuid4().hex[:8]}"
        ts = datetime.now(timezone.utc).isoformat()
        n_records = len(df)

        drift = validation_result.get("drift", {})
        drift_status = drift.get("status")
        drift_action = drift.get("action", "PROCEED")
        quarantine_rec = validation_result.get("quarantine_recommended", False) or validation_result.get("quarantined", False)
        health = validation_result.get("health", "healthy")

        should_quarantine = False
        quarantine_reason = None

        if self.gate_policy == "audit_only":
            should_quarantine = False
        elif self.gate_policy in ("quarantine_on_critical", "quarantine_on_drift"):
            if quarantine_rec or health == "critical":
                should_quarantine = True
                quarantine_reason = validation_result.get("quarantine_reason") or "Contract violation or severe distribution drift"

        # 1. Enforced Quarantine Isolation
        if should_quarantine:
            quarantine_file = self.quarantine_dir / f"{audit_id}_quarantined.csv"
            df.to_csv(quarantine_file, index=False)

            manifest = {
                "audit_id": audit_id,
                "source": source_name,
                "timestamp": ts,
                "record_count": n_records,
                "quarantine_reason": quarantine_reason,
                "overall_pass_pct": validation_result.get("overall_pass_pct"),
                "total_issues": validation_result.get("total_issues"),
                "drift_metrics": {
                    "status": drift_status,
                    "max_psi": drift.get("max_psi"),
                    "features_evaluated": drift.get("features_evaluated", 0),
                },
                "isolated_file": str(quarantine_file),
            }
            manifest_file = self.quarantine_dir / f"{audit_id}_manifest.json"
            with open(manifest_file, "w", encoding="utf-8") as fh:
                json.dump(manifest, fh, indent=2)

            return GateDecision(
                source=source_name,
                gate_action="ENFORCED_QUARANTINE",
                admitted=False,
                destination_path=str(quarantine_file),
                quarantine_reason=quarantine_reason,
                audit_id=audit_id,
                timestamp=ts,
                record_count=n_records,
                screening_recommendation=drift_action,
            )

        # 2. Insufficient Data Handling
        if drift_status == "insufficient_data" and self.insufficient_data_policy == "hold_for_batch":
            held_file = self.held_dir / f"{audit_id}_held.csv"
            df.to_csv(held_file, index=False)
            return GateDecision(
                source=source_name,
                gate_action="HELD_INSUFFICIENT_DATA",
                admitted=False,
                destination_path=str(held_file),
                quarantine_reason="Sample size insufficient for statistical distribution drift evaluation",
                audit_id=audit_id,
                timestamp=ts,
                record_count=n_records,
                screening_recommendation="NOT_EVALUATED",
            )

        # 3. Admitted Clean Ingestion
        clean_file = self.clean_dir / f"{audit_id}_clean.csv"
        df.to_csv(clean_file, index=False)

        return GateDecision(
            source=source_name,
            gate_action="ADMITTED",
            admitted=True,
            destination_path=str(clean_file),
            quarantine_reason=None,
            audit_id=audit_id,
            timestamp=ts,
            record_count=n_records,
            screening_recommendation=drift_action,
        )
