"""Seven rules. Each one says for every row whether something is wrong with it."""
from datetime import date

import pandas as pd


def no_amount(feed, rules):
    return feed["amount"].isna()


def no_account(feed, rules):
    return feed["account_id"].isna()


def negative_amount(feed, rules):
    return feed["amount"] < 0


def future_date(feed, rules):
    """Later than the day the file arrived. Comparing with today makes old mistakes look fine after a while."""
    return feed["transaction_date"] > pd.Timestamp(rules.get("arrived") or date.today())


def unknown_status(feed, rules):
    return ~feed["status"].isin(rules["statuses"])


def repeated_id(feed, rules):
    """Every copy after the first."""
    return feed["record_id"].duplicated()


def amount_out_of_range(feed, rules):
    return (feed["amount"] == 0) | (feed["amount"] > rules["amount"]["max"])


RULES = [no_amount, no_account, negative_amount, future_date, unknown_status, repeated_id, amount_out_of_range]


def check(feed, rules):
    """One column per rule, one line per row, True where the rule is broken."""
    return pd.DataFrame({rule.__name__.replace("_", " "): rule(feed, rules) for rule in RULES})
