"""Fifteen made-up feeds, the same ones on every run. The bank and its systems don't exist."""
import random
from datetime import datetime, timedelta

import numpy as np
import pandas as pd

NAMES = [
    "CoreBanking_API", "CRM_Export", "LoanServicing_DB", "CardTrans_Stream", "AML_Feed",
    "FraudAlert_API", "CreditBureau_Pull", "ACH_Processor", "WireTransfer_Log", "Compliance_Registry",
    "Collections_API", "CustomerPortal_Events", "ThirdPartyRisk_Feed", "RegulatoryReport_DB", "BranchOps_Export",
]
STATUSES, STATUS_MIX = ["COMPLETED", "PENDING", "FAILED", "REVERSED"], [0.82, 0.10, 0.05, 0.03]
CURRENCIES, CURRENCY_MIX = ["USD", "EUR", "GBP", "JPY", "CAD"], [0.88, 0.05, 0.03, 0.02, 0.02]
START = datetime(2024, 1, 1)

# The only two feeds that really changed since last month
CHANGED = {
    "WireTransfer_Log": {"status": [0.65, 0.15, 0.12, 0.08]},
    "BranchOps_Export": {"status": [0.35, 0.25, 0.25, 0.15], "amount": (9.8, 1.5)},
}
MISTAKES = ["no amount", "future date", "negative amount", "unknown status", "no account", "repeated id", "amount out of range"]


def _rows(prefix, n, days, amount=(8.5, 2.5), status=STATUS_MIX, before_accounts=lambda: None):
    dates = [START + timedelta(days=random.randint(0, days)) for _ in range(n)]
    extra = before_accounts()
    accounts = [f"ACC{random.randint(100000, 999999)}" for _ in range(n)]
    feed = pd.DataFrame({
        "record_id": [f"{prefix}_{i:06d}" for i in range(n)],
        "account_id": accounts,
        "transaction_date": dates,
        "amount": np.random.lognormal(*amount, size=n).round(2),
        "status": np.random.choice(STATUSES, size=n, p=status),
        "currency": np.random.choice(CURRENCIES, size=n, p=CURRENCY_MIX),
    })
    return feed, extra


def last_month(name, n=1000):
    """What the feed looked like before, without mistakes."""
    return _rows(f"BASE_{name[:4]}", n, 180)[0]


def _share_of_mistakes():
    """Some systems are worse kept than others."""
    luck = random.random()
    if luck > 0.8:
        return random.uniform(0.15, 0.35)
    if luck > 0.5:
        return random.uniform(0.05, 0.14)
    return random.uniform(0.01, 0.04)


def this_month(name, n):
    """The new file, with one mistake in some of its rows."""
    feed, share = _rows(name[:4], n, 364, before_accounts=_share_of_mistakes, **CHANGED.get(name, {}))
    for i in random.sample(range(n), int(n * share)):
        mistake = random.choice(MISTAKES)
        if mistake == "no amount":
            feed.at[i, "amount"] = np.nan
        elif mistake == "future date":
            feed.at[i, "transaction_date"] = START + timedelta(days=random.randint(400, 730))
        elif mistake == "negative amount":
            feed.at[i, "amount"] = -abs(feed.at[i, "amount"])
        elif mistake == "unknown status":
            feed.at[i, "status"] = random.choice(["UNKNOWN", "ERROR", "NULL", "???"])
        elif mistake == "no account":
            feed.at[i, "account_id"] = np.nan
        elif mistake == "repeated id" and i > 0:
            feed.at[i, "record_id"] = feed.at[0, "record_id"]
        elif mistake == "amount out of range":
            feed.at[i, "amount"] = random.choice([0.0, 999_999_999.0, -1.0])
    return feed


def all_feeds(seed=42):
    """(name, last month, this month) for every feed."""
    random.seed(seed)
    np.random.seed(seed)
    sizes = {name: random.randint(400, 1200) for name in NAMES}
    sizes["RegulatoryReport_DB"] = 3  # too few rows to compare with anything
    return [(name, last_month(name), this_month(name, sizes[name])) for name in NAMES]
