import json

import numpy as np
import pandas as pd
import pytest

import run
from checker.drift import drift, of_numbers, of_words
from checker.feeds import CHANGED, NAMES, all_feeds, last_month
from checker.gate import sort_in
from checker.rules import RULES, check
from checker.score import checks_passed, good_rows, grade

RULEBOOK = run.load_rules()


def feed(**changes):
    row = {"record_id": "A_1", "account_id": "ACC1", "transaction_date": pd.Timestamp("2024-06-01"), "amount": 12.5, "status": "COMPLETED", "currency": "USD"}
    return pd.DataFrame([row, {**row, "record_id": "A_2", **changes}])


@pytest.mark.parametrize("change, rule", [
    ({"amount": np.nan}, "no amount"),
    ({"account_id": np.nan}, "no account"),
    ({"amount": -3.0}, "negative amount"),
    ({"transaction_date": pd.Timestamp("2025-02-04")}, "future date"),
    ({"status": "???"}, "unknown status"),
    ({"record_id": "A_1"}, "repeated id"),
    ({"amount": 0.0}, "amount out of range"),
    ({"amount": 999_999_999.0}, "amount out of range"),
])
def test_each_mistake_breaks_one_rule_in_one_row(change, rule):
    wrong = check(feed(**change), RULEBOOK)
    assert list(wrong.columns[wrong.iloc[1]]) == [rule]
    assert not wrong.iloc[0].any()


def test_a_clean_row_breaks_nothing():
    assert not check(feed(), RULEBOOK).to_numpy().any()
    assert not check(feed(amount=10_000_000.0, transaction_date=pd.Timestamp("2025-01-01")), RULEBOOK).to_numpy().any()


def test_dates_are_compared_with_the_day_the_file_arrived():
    late = feed(transaction_date=pd.Timestamp("2025-06-01"))
    assert check(late, RULEBOOK)["future date"].sum() == 1
    assert check(late, {**RULEBOOK, "arrived": "2026-05-05"})["future date"].sum() == 0
    assert check(late, {**RULEBOOK, "arrived": None})["future date"].sum() == 0  # today, long after 2025


def test_more_checks_make_the_same_feed_look_better():
    scores = [checks_passed(45, 650, k) for k in range(1, 31)]
    assert scores == sorted(scores) and scores[0] < 93.1 and scores[-1] > 99.7
    assert good_rows(51, 650) == pytest.approx(92.15, abs=0.01)


def test_grades():
    assert [grade(x, RULEBOOK) for x in (100, 99, 98.99, 97.5, 97.49)] == ["healthy", "healthy", "warning", "warning", "critical"]


def test_drift_is_zero_for_the_same_data_and_large_for_other_data():
    before = last_month("AML_Feed")
    assert of_numbers(before["amount"], before["amount"]) == 0
    assert of_words(before["status"], before["status"]) == 0
    assert drift(before, before.assign(amount=before["amount"] * 100), RULEBOOK)["alarm"] == "critical"
    assert drift(before, before.head(3), RULEBOOK) == {"psi": None, "alarm": "too few rows"}


def test_the_drift_number_by_hand():
    before, after = pd.Series(["a"] * 50 + ["b"] * 50), pd.Series(["a"] * 80 + ["b"] * 20)
    assert of_words(before, after) == pytest.approx(0.3 * np.log(1.6) - 0.3 * np.log(0.4), abs=1e-4)


def test_every_run_makes_the_same_feeds():
    one, two = all_feeds(), all_feeds()
    assert [n for n, _, _ in one] == NAMES
    for a, b in zip(one, two):
        pd.testing.assert_frame_equal(a[2], b[2])


def test_good_feeds_and_bad_feeds_go_to_different_folders(tmp_path):
    good = sort_in("Good", feed(), [], tmp_path)
    bad = sort_in("Bad", feed(), ["only 50.0% of the rows are good"], tmp_path)
    assert (good.parent.name, bad.parent.name) == ("clean", "quarantine")
    assert json.loads(bad.with_suffix(".json").read_text())["why"] == ["only 50.0% of the rows are good"]
    with pytest.raises(FileExistsError):
        sort_in("Good", feed(), [], tmp_path)


def test_only_the_feeds_that_changed_ring_once_the_broken_rows_are_out():
    rang = [f["name"] for f in run.results()["feeds"] if f["drift_after"]["alarm"] in ("warning", "critical")]
    assert sorted(rang) == sorted(CHANGED)


def test_seven_rules():
    assert len(RULES) == 7
