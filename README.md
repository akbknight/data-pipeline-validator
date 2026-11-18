# Data Pipeline Validator

Automated validation framework for multi-source financial data pipelines with dual-engine quality control: 7 discrete static invariant checks, statistical distribution drift screening, and downstream ingestion gate enforcement.

> **Demonstration Scope Note:**
> All data sources, issue injections, and baseline distributions in this repository are **synthetic demonstrations** modeled after typical banking, payment, and transaction schemas. They are designed to benchmark static rule validation, distribution drift screening, and downstream gate enforcement under controlled conditions.

**Live demo:** [akbknight.github.io/data-pipeline-validator](https://akbknight.github.io/data-pipeline-validator/)

---

## Architecture & Quality Tiers

The framework executes two orthogonal quality tiers followed by physical downstream gate routing:

### 1. Static Contract & Invariant Checks

| Check | Category | Catches |
|---|---|---|
| Null Amount | Completeness | Missing transaction values |
| Null Account ID | Completeness | Orphaned records with no customer attribution |
| No Negative Amount | Business Rule | Sign errors, misclassified reversals |
| No Future Dates | Business Rule | Clock skew, ETL date-format parsing errors |
| Valid Status Code | Referential Integrity | Undocumented status values from upstream API changes |
| Unique Record ID | Uniqueness | Duplicate ingestion from ETL retry loops |
| Amount Range Check | Range Validation | $0 extractions and $10M+ outliers requiring manual review |

### 2. Statistical Distribution Drift Screening

| Test | Target Features | Metric | Purpose / Action Gate |
|---|---|---|---|
| **Two-Sample Kolmogorov-Smirnov** | `amount` | Supremum eCDF Distance ($D$) & Asymptotic $p$-value | Detects continuous location/scale shifts at $\alpha = 0.01$ |
| **Population Stability Index (PSI)** | `amount` (deciles), `status`, `currency` | $\sum (P_k - Q_k) \ln(P_k / Q_k)$ with Laplace smoothing | Quantifies empirical distribution shift across risk tiers |

#### Screening Principles vs Definite Corruption
- **Configurable Screening Rules:** Drift thresholds ($\alpha = 0.01$, $\text{PSI} \ge 0.25$) operate as screening heuristics, not definitive proof of data corruption or fraud. Legitimate business shifts (e.g. seasonal promotions, market expansions, portfolio acquisitions) routinely shift distributions while remaining completely valid.
- **Sample Size Sensitivity & Insufficient Data:** Tests require sufficient statistical power. Batches with fewer than `min_samples` (default: 5 records) return an explicit `'insufficient_data'` / `'NOT_EVALUATED'` state rather than inaccurate `'stable'` designations.
- **Robust Fallback Calculation & SciPy Comparison:** Implements an exact eCDF calculation with a dual-branch Kolmogorov distribution survival function (Jacobi theta transformation for $z < 0.3$, Smirnov series for $z \ge 0.3$). Evaluated against SciPy across identical (`np.arange(100)` $\implies D=0, p=1.0$), near-identical, shifted, small-sample, and tied-value fixtures, as well as threshold-boundary cases near $\alpha = 0.01$. Numerical deviations are strictly bounded ($|D_{\text{fb}} - D_{\text{scipy}}| \le 0.005$, $|p_{\text{fb}} - p_{\text{scipy}}| \le 0.02$), and approximate fallback outputs are explicitly tagged with `is_approximate: True`.

### 3. Downstream Ingestion Gate Enforcement

Validation and screening produce recommendations (`'QUARANTINE_RECOMMENDED'`, `'INVESTIGATE'`, `'PROCEED'`, `'NOT_EVALUATED'`). The downstream gate (`src/pipeline/gate.py`) enforces physical routing in a synthetic local file-routing demonstration:
- **Enforced Quarantine:** Feeds triggering critical static failures or critical drift screening are blocked from the clean dataset store and isolated to `data/quarantine/{source}_{id}_quarantined.csv` alongside a write-once JSON audit manifest with overwrite protection recording the quarantine reason, timestamp, record count, and drift metrics.
- **Clean Ingestion:** Feeds passing validation are committed to the downstream clean dataset store (`data/clean/{source}_{id}_clean.csv`).
- **Configurable Gate Policies:** Distinct behaviors supported for `quarantine_on_critical` (quarantines on either static invariant violations or distribution drift alerts), `quarantine_on_drift` (quarantines specifically and exclusively on critical distribution drift while admitting static-only failures), and `audit_only` (admits all batches to clean store). Unsupported policy strings raise `ValueError` explicitly.
- **Repeat-Batch Overwrite Protection:** To protect historical audit evidence from being accidentally overwritten, repeat batches attempting to reuse an existing batch ID without explicit `allow_overwrite=True` raise `FileExistsError`.
- **Insufficient Data Routing:** Micro-batches are admitted with an unverified screening audit flag or held according to gate policy.

---

## Quick Start

```bash
git clone https://github.com/akbknight/data-pipeline-validator.git
cd data-pipeline-validator

# Requires Python >= 3.10 with pandas, numpy, scipy, pyyaml
pip install -r requirements.txt

# Run full pipeline: static validation, drift screening, gate enforcement, HTML sync
python validate.py

# Modular CLI with optional flags
python -m src.cli.run
python -m src.cli.run --no-drift    # run static integrity checks only
python -m src.cli.run --no-sync     # do not update inline DATA in index.html

# Run complete pytest test suite (54 tests)
pytest tests/ -v

# Run Headless Google Chrome browser smoke test
node tests/test_browser_smoke.cjs
```

---

## Demonstration Sample Output

```
Data Pipeline Validator & Statistical Drift Screening Monitor
================================================================
Processing 15 synthetic demonstration sources (11,526 total records)...
Statistical drift screening: ENABLED (KS alpha=0.01, PSI deciles, min_samples=5)
Downstream gate enforcement: ACTIVE (Policy: quarantine_on_critical)
  [01] CoreBanking_API          !! warning   98.4% (118 issues) | Drift PSI: 0.230 [INVESTIGATE] -> Gate: ADMITTED
  [02] CRM_Export               XX critical  97.4% (94 issues)  | Drift PSI: 0.296 [QUARANTINE_RECOMMENDED] -> Gate: ENFORCED_QUARANTINE
  [03] LoanServicing_DB         OK healthy   99.8% (6 issues)   | Drift PSI: 0.052 [PROCEED] -> Gate: ADMITTED
  [04] CardTrans_Stream         !! warning   98.9% (87 issues)  | Drift PSI: 0.148 [INVESTIGATE] -> Gate: ADMITTED
  [05] AML_Feed                 OK healthy   99.8% (10 issues)  | Drift PSI: 0.050 [PROCEED] -> Gate: ADMITTED
  [06] FraudAlert_API           OK healthy   99.0% (45 issues)  | Drift PSI: 0.083 [PROCEED] -> Gate: ADMITTED
  [07] CreditBureau_Pull        XX critical  96.5% (154 issues) | Drift PSI: 0.388 [QUARANTINE_RECOMMENDED] -> Gate: ENFORCED_QUARANTINE
  [08] ACH_Processor            !! warning   99.3% (26 issues)  | Drift PSI: 0.102 [INVESTIGATE] -> Gate: ADMITTED
  [09] WireTransfer_Log         XX critical  95.7% (347 issues) | Drift PSI: 0.684 [QUARANTINE_RECOMMENDED] -> Gate: ENFORCED_QUARANTINE
  [10] Compliance_Registry      OK healthy   99.7% (12 issues)  | Drift PSI: 0.040 [PROCEED] -> Gate: ADMITTED
  [11] Collections_API          XX critical  96.0% (309 issues) | Drift PSI: 0.604 [QUARANTINE_RECOMMENDED] -> Gate: ENFORCED_QUARANTINE
  [12] CustomerPortal_Events    !! warning   98.8% (97 issues)  | Drift PSI: 0.156 [INVESTIGATE] -> Gate: ADMITTED
  [13] ThirdPartyRisk_Feed      XX critical  96.9% (205 issues) | Drift PSI: 0.541 [QUARANTINE_RECOMMENDED] -> Gate: ENFORCED_QUARANTINE
  [14] RegulatoryReport_DB      OK healthy  100.0% (0 issues)   | Drift PSI:   N/A [NOT_EVALUATED] -> Gate: ADMITTED
  [15] BranchOps_Export         XX critical  98.9% (77 issues)  | Drift PSI: 1.060 [QUARANTINE_RECOMMENDED] -> Gate: ENFORCED_QUARANTINE

Summary: 11,526 records · 1587 issues · 5 healthy / 4 warning / 6 critical
Drift Screening: 4 stable / 4 warning / 6 critical / 1 insufficient data · Mean PSI: 0.3167
Gate Enforcement: 6 quarantined (isolated) · 9 admitted (clean) · 0 held
Completed in 0.95s · Saved: validation_report.json
```

---

## Configuration

Rules, thresholds, and simulation parameters are configured in `configs/validation/rules.yaml`:

```yaml
drift:
  enabled: true
  min_samples: 5
  alpha: 0.01
  psi_thresholds:
    warning: 0.10
    critical: 0.25
  features:
    continuous:
      - amount
    categorical:
      - status
      - currency

gate:
  policy: "quarantine_on_critical"
  insufficient_data_policy: "admit_with_screening_flag"
  clean_dir: "data/clean"
  quarantine_dir: "data/quarantine"
  held_dir: "data/held"
```

---

## Test Suites

The repository is covered by 54 automated tests in `tests/`:

- `tests/test_checks.py` (18 tests): verifies individual static rule invariants.
- `tests/test_drift.py` (16 tests): verifies KS fallback calculation, SciPy parity across edge cases, threshold-boundary cases ($\alpha=0.01$), approximate labeling, continuous/categorical PSI, Laplace smoothing, and insufficient-data handling.
- `tests/test_gate.py` (7 tests): verifies downstream gate admission, quarantine isolation, write-once JSON manifests, distinct policy behaviors (`quarantine_on_critical` vs `quarantine_on_drift` vs `audit_only`), repeat-batch overwrite rejection (`FileExistsError`), and hold policies.
- `tests/test_validator.py` (13 tests): verifies multi-source orchestration, health tiering, and quarantine recommendation triggers.
- `tests/test_browser_smoke.cjs`: executes Headless Google Chrome against `index.html` to verify DOM rendering, KPI cards, table row accordion expansion, drift inspection panel, gate callouts, and dark/light theme toggle with zero console errors.

---

## Methodological Boundaries

- **Synthetic Local File-Routing Demonstration:** All data sources, issue rates, baseline distributions, and downstream storage directories are synthetic local file-routing demonstrations modeled after benchmark payment schemas, rather than an established enterprise ingestion integration.
- **Screening Heuristics:** KS and PSI drift scores serve as screening alerts. Automated quarantine in production must consider sample size, effect size, multiple testing adjustments, and business domain context.
- **Batch Processing Scope:** Operates on batch-level tabular snapshots evaluated against a reference baseline in a local filesystem structure. Does not perform real-time continuous Kafka streaming, enterprise warehouse integrations, or automated self-healing data repair.
