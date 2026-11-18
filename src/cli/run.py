"""
src/cli/run.py
==============
Command-line entry point for the data pipeline validator.

Usage
-----
    # From project root:
    python -m src.cli.run

    # Or via the root shim (backwards-compatible):
    python validate.py
"""

import argparse
import sys
from pathlib import Path

# Ensure project root is on sys.path when run as a module
_PROJECT_ROOT = Path(__file__).parent.parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from src.pipeline.runner import run_pipeline


def main() -> None:
    """Entry point: parse CLI args and launch validation pipeline."""
    parser = argparse.ArgumentParser(
        description="Data Pipeline Validator with Statistical Distribution Drift Detection"
    )
    parser.add_argument(
        "--no-drift",
        action="store_true",
        help="Disable statistical distribution drift monitoring (run static checks only)",
    )
    parser.add_argument(
        "--no-sync",
        action="store_true",
        help="Do not synchronize output into index.html",
    )
    args = parser.parse_args()

    run_pipeline(enable_drift=not args.no_drift, sync_html=not args.no_sync)


if __name__ == "__main__":
    main()
