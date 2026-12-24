"""The page says what the numbers say."""
import json
import re
from pathlib import Path

import run

HERE = Path(__file__).parent.parent
PAGE, SAVED = (HERE / "index.html").read_text(), json.loads((HERE / "data" / "results.json").read_text())
FEEDS = {f["name"]: f for f in SAVED["feeds"]}


def says(*texts):
    for t in texts:
        assert t in PAGE, t


def test_the_saved_numbers_are_up_to_date():
    assert json.loads(json.dumps(run.results())) == SAVED


def test_the_headline():
    f = FEEDS["FraudAlert_API"]
    assert (f["old_score"], f["old_grade"]) == (99.0, "healthy")
    says(f"healthy with 1 row in {round(f['rows'] / len(f['broken']))} broken", f"said {f['old_score']}%")


def test_the_dates():
    future = SAVED["future"]
    caught = dict(zip(future["months"], future["caught"]))
    assert (future["first"][:7], future["last"][:7], caught["2025-01"], caught["2026-01"], caught["2026-05"]) == ("2025-02", "2025-12", future["rows"], 0, 0)
    says(f"I had put {future['rows']} of them", f"finds all {future['rows']}", "from February to December 2025")


def test_the_drift_alarms():
    rang = [f for f in FEEDS.values() if f["drift_before"]["alarm"] in ("warning", "critical")]
    assert (len(rang), sum(f["changed"] for f in rang), sum(f["changed"] for f in FEEDS.values())) == (10, 2, 2)
    says("Eight of ten drift alarms were false", "I had changed two of the fifteen. It rang for ten.")


def test_the_totals():
    assert len(FEEDS) == 15
    says(f"all {sum(f['rows'] for f in FEEDS.values()):,} rows", f"{sum(f['grade'] == 'critical' for f in FEEDS.values())} of the 15 feeds fail")
    assert all(len({i for i, _ in f["broken"]}) == len(f["broken"]) for f in FEEDS.values())


def test_the_page_grades_like_the_code():
    limits = re.findall(r"score >= ([0-9.]+)", (HERE / "src" / "score.js").read_text())
    assert [float(x) for x in limits] == [run.load_rules()["grades"]["healthy"], run.load_rules()["grades"]["warning"]]
