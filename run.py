"""Checks the fifteen feeds and writes data/results.json, which the page reads.

python run.py          only the numbers
python run.py --sort   also puts every feed into data/clean or data/quarantine
"""
import json
import sys
from pathlib import Path

import pandas as pd
import yaml

from checker.drift import drift
from checker.feeds import CHANGED, all_feeds
from checker.gate import sort_in
from checker.rules import RULES, check
from checker.score import checks_passed, good_rows, grade

HERE = Path(__file__).parent


def load_rules():
    return yaml.safe_load((HERE / "rules.yaml").read_text())


def caught_when_run_in(dates, first="2025-01", last="2026-12"):
    """How many of the wrong dates the old rule finds, if it compares them with the first day of each month."""
    months = pd.period_range(first, last, freq="M")
    return {"months": [str(m) for m in months], "caught": [int((dates > m.start_time).sum()) for m in months]}


def results(rules=None):
    rules, feeds, future = rules or load_rules(), [], []
    for name, before, now in all_feeds():
        wrong = check(now, rules)
        broken = wrong.any(axis=1)
        future.append(now.loc[wrong["future date"], "transaction_date"])
        found = int(wrong.drop(columns="future date").to_numpy().sum())  # the old rule for dates never found any
        kinds = list(wrong.columns)
        feeds.append({
            "name": name,
            "rows": len(now),
            "found": found,
            "broken": [[int(i), kinds.index(wrong.loc[i].idxmax())] for i in wrong.index[broken]],
            "old_score": round(checks_passed(found, len(now), len(RULES)), 1),
            "good_rows": round(good_rows(int(broken.sum()), len(now)), 1),
            "drift_before": drift(before, now, rules),
            "drift_after": drift(before, now[~broken], rules),
            "changed": name in CHANGED,
        })
    for f in feeds:
        f["old_grade"] = grade(f["old_score"], rules)
        f["grade"] = grade(f["good_rows"], rules) if f["rows"] >= rules["drift"]["min_rows"] else "too few rows"
    dates = pd.concat(future)
    return {"kinds": kinds, "checks": len(RULES), "feeds": feeds, "future": {"rows": len(dates), "first": str(dates.min().date()), "last": str(dates.max().date()), **caught_when_run_in(dates)}}


if __name__ == "__main__":
    out = results()
    (HERE / "data").mkdir(exist_ok=True)
    (HERE / "data" / "results.json").write_text(json.dumps(out, separators=(",", ":")))
    print(f"{'feed':24}{'rows':>6}{'broken':>8}{'good rows':>11}   grade         drift")
    for f in out["feeds"]:
        print(f"{f['name']:24}{f['rows']:>6}{len(f['broken']):>8}{f['good_rows']:>10}%   {f['grade']:14}{f['drift_after']['alarm']}")
    if "--sort" in sys.argv:
        files = {name: now for name, _, now in all_feeds()}
        for f in out["feeds"]:
            why = [f"only {f['good_rows']}% of the rows are good"] * (f["grade"] == "critical") + ["it doesn't look like last month"] * (f["drift_after"]["alarm"] == "critical")
            print(sort_in(f["name"], files[f["name"]], why, HERE / "data"))
