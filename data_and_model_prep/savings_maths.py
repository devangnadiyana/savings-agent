"""Savings calculations shared by the analysis scripts and the API.

Pure functions. Rates are annual percentages (4.5 means 4.5%), amounts are in pounds, and
interest is simple interest over the first 12 months, before tax.
"""

import random
from dataclasses import dataclass

# FSCS deposit protection limit in pounds, per person per banking licence (since 1 Dec 2025).
FSCS_LIMIT = 120000


def interest(balance, rate, months=12):
    """Simple interest in pounds on balance at rate % a year, for months out of 12."""
    return balance * rate / 100 * months / 12


def cost_of_doing_nothing(balance, current_rate, better_rate):
    """Gap to better_rate in points, and its cost in pounds per year and per month.

    Negative when current_rate is better. A negative balance raises ValueError.
    """
    if balance < 0:
        raise ValueError("balance cannot be negative")
    gap = better_rate - current_rate
    per_year = interest(balance, gap)
    return {
        "gap_points": round(gap, 4),
        "per_year": round(per_year, 2),
        "per_month": round(per_year / 12, 2),
    }


@dataclass(frozen=True)
class Account:
    """Terms of one savings account.

    licence_group  banking licence; brands sharing one share an FSCS limit
    rate           annual % once any bonus has ended
    bonus_rate     extra points paid for the first bonus_months
    notice_days    0 for instant access
    term_months    0 if not fixed
    max_balance    None for no limit
    """

    name: str
    provider: str
    licence_group: str
    rate: float
    bonus_rate: float = 0.0
    bonus_months: int = 0
    notice_days: int = 0
    term_months: int = 0
    min_balance: float = 0.0
    max_balance: float | None = None


def first_year_interest(balance, account):
    """Interest in pounds over the first 12 months; the bonus only counts for bonus_months."""
    bonus_months = min(max(account.bonus_months, 0), 12)
    with_bonus = interest(balance, account.rate + account.bonus_rate, bonus_months)
    without_bonus = interest(balance, account.rate, 12 - bonus_months)
    return round(with_bonus + without_bonus, 2)


def rank_accounts(balance, accounts, max_notice_days=None, allow_fixed=True):
    """Usable accounts, highest first-year interest first.

    Skips accounts outside their balance limits, over max_notice_days, or fixed-term when
    allow_fixed is False. Each result has account, first_year_interest and effective_rate.
    """
    usable = []
    for account in accounts:
        if balance < account.min_balance:
            continue
        if account.max_balance is not None and balance > account.max_balance:
            continue
        if max_notice_days is not None and account.notice_days > max_notice_days:
            continue
        if not allow_fixed and account.term_months > 0:
            continue
        yearly = first_year_interest(balance, account)
        effective = round(yearly / balance * 100, 4) if balance > 0 else 0.0
        usable.append(
            {
                "account": account,
                "first_year_interest": yearly,
                "effective_rate": effective,
            }
        )
    return sorted(usable, key=lambda item: item["first_year_interest"], reverse=True)


def fscs_check(holdings, limit=FSCS_LIMIT):
    """Amount above the FSCS limit per licence group.

    holdings is a list of (licence_group, balance); the limit applies per licence, not brand.
    """
    totals = {}
    for licence_group, balance in holdings:
        totals[licence_group] = totals.get(licence_group, 0.0) + balance
    groups = []
    for licence_group, total in sorted(totals.items()):
        unprotected = max(0.0, total - limit)
        groups.append(
            {
                "licence_group": licence_group,
                "total": round(total, 2),
                "protected": round(total - unprotected, 2),
                "unprotected": round(unprotected, 2),
            }
        )
    return {
        "limit": limit,
        "groups": groups,
        "total_unprotected": round(sum(group["unprotected"] for group in groups), 2),
    }


def breakeven_bond_rate(bond_now, easy_rate, wait_months):
    """Bond rate needed after waiting wait_months to match fixing now, over 12 months.

        breakeven = bond_now + (bond_now - easy_rate) * wait / (12 - wait)

    wait_months must be 1 to 11, otherwise ValueError.
    """
    if not 0 < wait_months < 12:
        raise ValueError("wait_months must be between 1 and 11")
    return bond_now + (bond_now - easy_rate) * wait_months / (12 - wait_months)


def interest_if_waiting(balance, easy_rate, bond_later, wait_months):
    """First-year interest: easy_rate for wait_months, then bond_later for the rest."""
    return round(
        interest(balance, easy_rate, wait_months)
        + interest(balance, bond_later, 12 - wait_months),
        2,
    )


def simulate_waiting(
    balance,
    bond_now,
    easy_rate,
    wait_months,
    past_changes,
    expected_change=0.0,
    draws=10000,
    seed=1,
):
    """Bootstrap estimate of how often waiting beats fixing now.

    Each draw takes a past bond rate change over the same horizon (past_changes, in points)
    and recentres it on expected_change; seed makes runs repeatable. Returns the share of
    draws where waiting wins, the mean gain and the 10th/50th/90th percentile gains, in
    pounds. Raises ValueError if past_changes is empty.
    """
    if not past_changes:
        raise ValueError("past_changes cannot be empty")
    average_past = sum(past_changes) / len(past_changes)
    generator = random.Random(seed)
    fix_interest = interest(balance, bond_now)
    gains = []
    for _ in range(draws):
        surprise = generator.choice(past_changes) - average_past
        bond_later = bond_now + expected_change + surprise
        gains.append(
            interest_if_waiting(balance, easy_rate, bond_later, wait_months)
            - fix_interest
        )
    gains.sort()
    return {
        "chance_waiting_wins": round(sum(1 for gain in gains if gain > 0) / draws, 4),
        "average_gain": round(sum(gains) / draws, 2),
        "gain_p10": round(gains[int(draws * 0.10)], 2),
        "gain_p50": round(gains[int(draws * 0.50)], 2),
        "gain_p90": round(gains[int(draws * 0.90)], 2),
    }


def fix_or_wait(
    balance, bond_now, easy_rate, wait_months, past_changes, expected_change=0.0
):
    """Fix-or-wait verdict with the numbers behind it.

    "wait" only if the bond rate implied by expected_change is above breakeven.
    """
    needed = breakeven_bond_rate(bond_now, easy_rate, wait_months)
    implied = bond_now + expected_change
    simulation = simulate_waiting(
        balance, bond_now, easy_rate, wait_months, past_changes, expected_change
    )
    return {
        "verdict": "wait" if implied > needed else "fix now",
        "bond_now": round(bond_now, 4),
        "easy_rate": round(easy_rate, 4),
        "wait_months": wait_months,
        "breakeven_bond_rate": round(needed, 4),
        "rise_needed": round(needed - bond_now, 4),
        "market_implied_bond_rate": round(implied, 4),
        "interest_if_fixing_now": round(interest(balance, bond_now), 2),
        "interest_if_waiting_at_implied_rate": interest_if_waiting(
            balance, easy_rate, implied, wait_months
        ),
        **simulation,
    }


def project_easy_access(
    rate_now, recent_changes, future_changes, intercept, weights, months=12
):
    """Projects the existing easy access rate month by month with the pass-through model.

    Monthly change = intercept + weights x the latest Bank Rate changes, newest first.
    recent_changes is newest first (at least len(weights)); future_changes is oldest first
    (at least months - 1). Returns the rate at each month end. Raises ValueError if either
    list is too short.
    """
    if len(recent_changes) < len(weights):
        raise ValueError("recent_changes must hold at least as many values as weights")
    if len(future_changes) < months - 1:
        raise ValueError("future_changes must hold at least months minus 1 values")
    # One timeline, oldest first: known history, then the assumed future.
    changes = list(reversed(recent_changes[: len(weights)])) + list(future_changes)
    known = len(weights)
    rate = rate_now
    path = []
    for step in range(months):
        window = changes[step : known + step]
        move = intercept + sum(
            weight * change for weight, change in zip(weights, reversed(window))
        )
        rate = rate + move
        path.append(round(rate, 4))
    return path
