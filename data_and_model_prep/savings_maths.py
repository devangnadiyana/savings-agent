"""The savings sums shared by the analysis scripts and the API.

These are pure functions. Numbers go in and numbers come out, and nothing
touches a file, a database or the network. Keeping the sums in one place means
the backtest and the API can't give different answers.

Rates are yearly percentages, so 4.5 means 4.5%. Money is in pounds. Interest
is simple interest over the first 12 months, before tax.
"""

import random
from dataclasses import dataclass

# The FSCS deposit protection limit in pounds. It applies per person per banking
# licence. TODO check this number against the FSCS website.
FSCS_LIMIT = 120000


def interest(balance, rate, months=12):
    """Simple interest in pounds on balance at rate percent a year.

    months is how long the money is held, out of a 12 month year.
    """
    return balance * rate / 100 * months / 12


def cost_of_doing_nothing(balance, current_rate, better_rate):
    """Works out what a saver gives up by staying on current_rate.

    It returns the gap in percentage points and what that gap is worth in pounds
    per year and per month. All three are negative when the current rate is the
    better one. A negative balance raises a ValueError.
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
    """The terms of one savings account.

    name           the name of the account
    provider       the brand that offers it
    licence_group  the banking licence the provider sits under. Brands that
                   share a licence share one deposit protection limit.
    rate           yearly rate in percent once any bonus has ended
    bonus_rate     extra percentage points paid for the first bonus_months
    bonus_months   how long the bonus lasts
    notice_days    days of notice needed to take money out, 0 for instant
    term_months    length of the fixed term, 0 if the account isn't fixed
    min_balance    the smallest balance the account takes, in pounds
    max_balance    the biggest balance it takes, or None for no limit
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
    """The interest in pounds an account pays in its first 12 months.

    The bonus rate only applies for bonus_months, so an account with a short
    bonus earns less than its headline rate makes it look.
    """
    bonus_months = min(max(account.bonus_months, 0), 12)
    with_bonus = interest(balance, account.rate + account.bonus_rate, bonus_months)
    without_bonus = interest(balance, account.rate, 12 - bonus_months)
    return round(with_bonus + without_bonus, 2)


def rank_accounts(balance, accounts, max_notice_days=None, allow_fixed=True):
    """The accounts a saver can use, with the highest first year interest first.

    An account is left out when the balance is outside its limits, when its
    notice period is longer than max_notice_days or when it's fixed term and
    allow_fixed is False. Each result has the account, its first year interest
    in pounds and the effective rate that interest works out to.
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
    """How much of each licence group's total is above the protection limit.

    holdings is a list of (licence_group, balance) pairs. Balances are added up
    by licence group first, because the limit applies once per licence and not
    once per brand.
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
    """The bond rate a saver has to find after waiting to match fixing now.

    The comparison runs over 12 months. Every month spent waiting earns the easy
    access rate when it could have earned the bond rate, and that shortfall has
    to be made up in the months that are left.

        breakeven = bond_now + (bond_now - easy_rate) * wait / (12 - wait)

    wait_months has to be between 1 and 11 or it raises a ValueError.
    """
    if not 0 < wait_months < 12:
        raise ValueError("wait_months must be between 1 and 11")
    return bond_now + (bond_now - easy_rate) * wait_months / (12 - wait_months)


def interest_if_waiting(balance, easy_rate, bond_later, wait_months):
    """First year interest in pounds from waiting and then fixing.

    The balance earns easy_rate for wait_months and bond_later for the rest of
    the 12 months.
    """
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
    """Estimates how often waiting beats fixing now, with a bootstrap simulation.

    Each draw picks one past change in the bond rate and shifts it so the draws
    are centred on expected_change. So history gives the spread of outcomes and
    the caller gives the central view. The interest from waiting at that rate is
    then compared with the interest from fixing now.

        balance          pounds to be saved
        bond_now         the bond rate on offer today, in percent
        easy_rate        the easy access rate earned while waiting, in percent
        wait_months      how long the saver waits before fixing
        past_changes     past changes in the bond rate over the same number of
                         months, in percentage points
        expected_change  the central expected change in the bond rate
        draws            how many outcomes to simulate
        seed             seed for the random generator, fixed so the results
                         can be repeated

    It returns the share of draws where waiting earned more, the average gain in
    pounds and the 10th, 50th and 90th percentile gains. An empty past_changes
    raises a ValueError.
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
    """The fix now or wait verdict, with the numbers behind it.

    The verdict is "wait" only when the bond rate that expected_change points to
    is above the breakeven rate. The simulation results are included to show how
    likely waiting is to pay off.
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
    """Projects the existing easy access rate forward, month by month.

    It uses the pass through model. Each month's change in the rate is the
    intercept plus the weighted sum of the most recent Bank Rate changes, with
    the newest change taking the first weight.

        rate_now        the current rate in percent
        recent_changes  the latest monthly Bank Rate changes, newest first, at
                        least as many as there are weights
        future_changes  assumed Bank Rate changes for the months ahead, oldest
                        first, at least months - 1 of them
        intercept       the fitted intercept of the model
        weights         the fitted weights of the model
        months          how many months to project

    It returns the projected rate at the end of each month. If either list of
    changes is too short it raises a ValueError.
    """
    if len(recent_changes) < len(weights):
        raise ValueError("recent_changes must hold at least as many values as weights")
    if len(future_changes) < months - 1:
        raise ValueError("future_changes must hold at least months minus 1 values")
    # One timeline of Bank Rate changes, oldest first. The known history comes
    # first and then the assumed future. Each step reads the most recent
    # len(weights) of them.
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
