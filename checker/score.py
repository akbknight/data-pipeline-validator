"""Two ways to grade a feed."""


def grade(score, rules):
    limits = rules["grades"]
    return "healthy" if score >= limits["healthy"] else "warning" if score >= limits["warning"] else "critical"


def checks_passed(errors, rows, checks):
    """How I did it at first: errors divided by rows times checks. More checks make the same feed look better."""
    return 100 - 100 * errors / (rows * checks)


def good_rows(broken, rows):
    """How I do it now: the share of rows without any problem."""
    return 100 - 100 * broken / rows
