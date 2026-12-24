"""Does this month's feed look like last month's? Population stability index, plus a KS test for amounts."""
import numpy as np
from scipy.stats import ks_2samp

TINY = 1e-4  # keeps the logarithm away from zero


def _psi(before, after):
    k = len(before)
    p = (np.asarray(before, float) + TINY) / (sum(before) + TINY * k)
    q = (np.asarray(after, float) + TINY) / (sum(after) + TINY * k)
    return float(((q - p) * np.log(q / p)).sum())


def of_numbers(before, after):
    """Ten equal groups of last month, and how this month falls into them."""
    before, after = before.dropna(), after.dropna()
    edges = np.unique(np.quantile(before, np.linspace(0, 1, 11)))
    edges[0], edges[-1] = -np.inf, np.inf
    return _psi(np.histogram(before, edges)[0], np.histogram(after, edges)[0])


def of_words(before, after):
    kinds = sorted(set(before) | set(after))
    return _psi([(before == k).sum() for k in kinds], [(after == k).sum() for k in kinds])


def drift(before, after, rules):
    """The strongest change in amounts, statuses and currencies, and whether to worry."""
    limits = rules["drift"]
    if min(len(before), len(after)) < limits["min_rows"]:
        return {"psi": None, "alarm": "too few rows"}
    numbers = of_numbers(before["amount"], after["amount"])
    psi = max(numbers, of_words(before["status"], after["status"]), of_words(before["currency"], after["currency"]))
    p = ks_2samp(before["amount"].dropna(), after["amount"].dropna()).pvalue
    if psi >= limits["critical"] or p < 0.0001:
        alarm = "critical"
    elif psi >= limits["warning"] or p < 0.01:
        alarm = "warning"
    else:
        alarm = "none"
    return {"psi": round(psi, 3), "alarm": alarm}
