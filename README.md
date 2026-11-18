# Data Pipeline Validator

Automated validation framework for multi-source financial data pipelines with dual-engine quality control: 7 discrete static invariant checks and continuous statistical distribution drift detection. Simulates the quality control layer of an enterprise data aggregation system — enforcing data contracts and quarantining drifted batches before downstream consumption.

**Live demo:** [akbknight.github.io/data-pipeline-validator](https://akbknight.github.io/data-pipeline-validator/)

---

## What It Validates

The validator ingests multi-source financial data (15 sources, 12,000+ records) and runs two orthogonal quality tiers:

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

### 2. Statistical Distribution Drift Detection

| Test | Target Features | Metric | Purpose / Action Gate |
|---|---|---|---|
| **Two-Sample Kolmogorov-Smirnov** | `amount` | Supremum eCDF Distance ($D$) & Asymptotic $p$-value | Detects continuous location/scale shifts at $\alpha = 0.01$ |
| **Population Stability Index (PSI)** | `amount` (deciles), `status`, `currency` | $\sum (P_k - Q_k) \ln(P_k / Q_k)$ with Laplace smoothing | Quantifies empirical distribution shift across risk tiers |

**Drift Risk Tiers & Automated Actions:**
- **$\text{PSI} < 0.10$**: Stable / Low Risk $\implies$ Automated processing proceeds (`PROCEED`)
- **$0.10 \le \text{PSI} < 0.25$**: Moderate Drift $\implies$ Alert raised for investigation (`INVESTIGATE`)
- **$\text{PSI} \ge 0.25$**: Significant Drift $\implies$ **Batch Quarantined** (`QUARANTINE_BATCH`) even if 100% of static checks pass.

Each source receives an overall health classification:
- **healthy**: $\ge 99.0\%$ static pass rate AND stable distribution drift
- **warning**: $97.5\% - 98.9\%$ static pass rate OR moderate distribution drift
- **critical / quarantined**: $< 97.5\%$ static pass rate OR significant distribution drift ($\text{PSI} \ge 0.25$)

---

## Quick Start

```bash
git clone https://github.com/akbknight/data-pipeline-validator.git
cd data-pipeline-validator

pip install -r requirements.txt

# Run the full validation pipeline (static checks + drift detection)
python validate.py
# Outputs: validation_report.json and synchronizes index.html

# Run modular entry point with optional CLI flags
python -m src.cli.run
python -m src.cli.run --no-drift    # run static integrity checks only

# Run complete pytest test suite (41 tests)
pytest tests/ -v

# Run real Headless Google Chrome browser smoke test
node tests/test_browser_smoke.cjs
# or: make test-browser
```

---

## Sample Output

```
Data Pipeline Validator & Statistical Drift Monitor
====================================================
Processing 15 sources (12,012 total records)...
Statistical drift detection: ENABLED (KS 2-sample alpha=0.01, PSI deciles)
  [01] CoreBanking_API          !! warning   98.4% (118 issues) | Drift PSI: 0.230 [INVESTIGATE]
  [02] CRM_Export               XX critical  97.4% (94 issues)  | Drift PSI: 0.296 [QUARANTINE_BATCH]
  [03] LoanServicing_DB         OK healthy   99.8% (6 issues)   | Drift PSI: 0.052 [PROCEED]
  [04] CardTrans_Stream         !! warning   98.9% (87 issues)  | Drift PSI: 0.148 [INVESTIGATE]
  [05] AML_Feed                 OK healthy   99.8% (10 issues)  | Drift PSI: 0.050 [PROCEED]
  [06] FraudAlert_API           OK healthy   99.0% (45 issues)  | Drift PSI: 0.083 [PROCEED]
  [07] CreditBureau_Pull        XX critical  96.5% (154 issues) | Drift PSI: 0.388 [QUARANTINE_BATCH]
  [08] ACH_Processor            !! warning   99.3% (26 issues)  | Drift PSI: 0.102 [INVESTIGATE]
  [09] WireTransfer_Log         XX critical  95.7% (347 issues) | Drift PSI: 0.684 [QUARANTINE_BATCH]
  [10] Compliance_Registry      OK healthy   99.7% (12 issues)  | Drift PSI: 0.040 [PROCEED]
  [11] Collections_API          XX critical  96.0% (309 issues) | Drift PSI: 0.604 [QUARANTINE_BATCH]
  [12] CustomerPortal_Events    !! warning   98.8% (97 issues)  | Drift PSI: 0.156 [INVESTIGATE]
  [13] ThirdPartyRisk_Feed      XX critical  96.9% (205 issues) | Drift PSI: 0.541 [QUARANTINE_BATCH]
  [14] RegulatoryReport_DB      OK healthy   99.4% (19 issues)  | Drift PSI: 0.029 [PROCEED]
  [15] BranchOps_Export         XX critical  99.2% (54 issues)  | Drift PSI: 1.120 [QUARANTINE_BATCH]

Summary: 12,012 records · 1,583 issues · 5 healthy / 4 warning / 6 critical
Drift Summary: 5 stable / 4 warning / 6 critical (6 quarantined) · Mean PSI: 0.3015
Completed in 0.65s · Saved: validation_report.json
```

---

## Configuration

All validation rules, health thresholds, and simulation parameters are controlled by `configs/validation/rules.yaml` — no code changes required to adjust rule parameters.

```yaml
rules:
  amounts:
    allow_negative: false
    max_value: 10000000.0
    allow_zero: false

  status_codes:
    valid_values: [COMPLETED, PENDING, FAILED, REVERSED]

thresholds:
  health_healthy: 99.0
  health_warning: 97.5

simulation:
  n_sources: 15
  seed: 42
```

See `configs/validation/rules.yaml` for the full configuration reference.

---

## Project Structure

```
data-pipeline-validator/
├── validate.py                  # Root entry point (backwards-compatible shim)
├── validation_report.json       # Pre-computed pipeline output with drift metrics
├── index.html                   # Interactive dashboard (Chart.js + Drift Inspector)
├── configs/
│   └── validation/rules.yaml   # Rules, thresholds & statistical drift config
├── src/
│   ├── data/generator.py        # Synthetic data & baseline distribution generation
│   ├── checks/                  # 7 static invariant checks + drift module
│   │   └── drift.py             # KS 2-sample & PSI drift detection engine
│   ├── pipeline/validator.py    # Per-source validation & quarantine orchestrator
│   ├── pipeline/runner.py       # Full pipeline loop, drift summary & HTML sync
│   └── cli/run.py               # CLI entry point with flags
├── tests/
│   ├── test_checks.py           # Unit tests (18 tests across 7 static checks)
│   ├── test_drift.py            # Statistical drift & quarantine tests (13 tests)
│   ├── test_validator.py        # Integration tests for validate_source() (10 tests)
│   └── test_browser_smoke.cjs   # Headless Chrome browser smoke test (0 defects)
├── docs/
│   ├── methodology.md           # ISO 8000 dimensions and check rationale
│   ├── architecture.md          # Data flow and module dependency diagram
│   ├── decision_log.md          # Key design decisions with rationale
│   └── data_dictionary.md       # Field documentation for all schemas
└── reports/
    ├── research_notes.md        # DAMA data quality dimensions, references
    ├── eda.md                   # Synthetic dataset characterisation
    └── results.md               # Validation results interpretation
```

---

## Check Category Descriptions

**Completeness** (ISO 8000 dimension: Completeness)
Detects missing values in mandatory fields. Both `amount` and `account_id` are required for every transaction record. Null rate > 0% triggers severity high.

**Business Rule** (ISO 8000 dimension: Accuracy / Consistency)
Enforces domain-specific invariants: transaction amounts must be non-negative (reversals use `status=REVERSED` with a positive amount); transaction dates must not be in the future beyond a configurable tolerance window.

**Referential Integrity** (ISO 8000 dimension: Validity)
Validates enumerated field values against authorised sets. Status codes (`COMPLETED`, `PENDING`, `FAILED`, `REVERSED`) and currency codes (`USD`, `EUR`, `GBP`, `JPY`, `CAD`, `AUD`, `CHF`) must belong to the defined reference set.

**Uniqueness** (ISO 8000 dimension: Uniqueness)
Detects duplicate `record_id` values within each source batch. Duplicates indicate ETL idempotency failures or parallel extraction collisions.

**Range Validation** (ISO 8000 dimension: Accuracy)
Verifies that `amount` values fall within the expected range: > $0 and <= $10M per transaction. Zero values indicate extraction failures; values above $10M require manual review.

---

## Data Model

The synthetic dataset models financial transaction records from 15 of 50 named enterprise-style sources (core banking, AML, wire transfers, card processing, regulatory reporting, etc.).

Each transaction record contains:

| Field | Description |
|---|---|
| `record_id` | Unique transaction identifier |
| `account_id` | Customer account identifier |
| `transaction_date` | Date of transaction (2024 calendar year) |
| `amount` | Transaction amount — log-normal distribution (mean≈$4,915, heavy right tail to ~$1.8M at 99th pct) |
| `status` | Lifecycle status (COMPLETED 82%, PENDING 10%, FAILED 5%, REVERSED 3%) |
| `source_code` | 6-character source identifier |
| `currency` | ISO 4217 currency code (USD 88%, EUR 5%, GBP 3%, JPY 2%, CAD 2%) |

Issue injection uses a tiered quality model: 50% of sources are high-quality (1–4% issue rate), 30% moderate (5–14%), and 20% poor (15–35%) — simulating realistic enterprise data quality distribution.

See `docs/data_dictionary.md` for the full field reference and `docs/methodology.md` for the synthetic data model rationale.

---

## Tech Stack

| Layer | Technology |
|---|---|
| Data generation | Python, NumPy (log-normal distribution), pandas |
| Validation engine | pandas-based rule assertions, pyyaml config |
| Testing | pytest (28 tests) |
| Dashboard | Chart.js 4, HTML/CSS/JS |
| Deployment | GitHub Pages |
| Package metadata | PEP 517 (pyproject.toml) |

---

## Methodology

The validation framework is designed around the ISO 8000 / DAMA data quality dimensions most relevant to financial transaction pipelines. See `docs/methodology.md` for detailed coverage of:

- How each of the 7 checks maps to ISO 8000 data quality dimensions
- Why log-normal distribution is appropriate for financial transaction amounts
- Health scoring threshold derivation and industry SLA alignment
- Tiered quality model design

---

## Why This Project

In enterprise financial data pipelines — such as platforms ingesting public records, bankruptcy filings, and account registries — automated validation is critical to prevent malformed or unverified records from corrupting downstream credit risk and compliance workflows.

This project demonstrates a standalone, modular validation framework inspired by production financial ETL quality control patterns: enforcing data contracts, referential integrity, and business rule assertions across simulated multi-source feeds before data is committed to storage.

---

## Author

**Akshay Kumar**
[linkedin.com/in/akshaykumardl](https://www.linkedin.com/in/akshaykumardl/) | [akbknight.github.io](https://akbknight.github.io)
