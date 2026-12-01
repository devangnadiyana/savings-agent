import random
# the standard library for random numbers, used by the simulation
from dataclasses import dataclass
# dataclass writes the routine parts of a class that only holds named values

# Every formula the product uses lives in this one file, as plain functions.
# Nothing here opens a file, a database or the web, so each function can be checked by hand and tested on its own.
# All interest is simple interest over the first 12 months, before tax. All rates are in % a year, all money in pounds.

FSCS_LIMIT = 120000
# the deposit protection limit per person per authorised firm, in pounds. This is £120,000 from 1 December 2025 as told by Claude, so check the FSCS site before relying on it


def interest(balance, rate, months=12):
    # the interest in pounds on a balance at a yearly rate, held for some months
    return balance * rate / 100 * months / 12
    # balance times rate over 100 is a full year of interest, months over 12 is the part of the year held


def cost_of_doing_nothing(balance, current_rate, better_rate):
    # what a saver gives up by staying on their current rate when a better one is on offer
    if balance < 0:
        # a balance cannot be negative
        raise ValueError("balance cannot be negative")
        # stops with a clear message, a wrong input should never give a quiet wrong answer
    gap = better_rate - current_rate
    # the gap between the two rates, in points
    per_year = interest(balance, gap)
    # the gap turned into pounds over a year
    return {"gap_points": round(gap, 4), "per_year": round(per_year, 2), "per_month": round(per_year / 12, 2)}
    # a dictionary with the gap, the yearly cost and the monthly cost. A negative cost means the current rate is the better one


@dataclass(frozen=True)
class Account:
    # the terms of one savings account, written down as named fields so the maths never has to read small print. frozen=True means an account cannot be changed after it is made
    name: str
    # what the account is called
    provider: str
    # the brand that offers it
    licence_group: str
    # the banking licence the brand sits under. Brands that share a licence share one FSCS limit
    rate: float
    # the rate in % that applies once any bonus has ended
    bonus_rate: float = 0.0
    # extra points paid on top of the rate for a limited time, 0 if there is no bonus
    bonus_months: int = 0
    # how many months the bonus lasts
    notice_days: int = 0
    # days of notice needed to take money out, 0 for easy access
    term_months: int = 0
    # the length of a fixed term in months, 0 if the account is not fixed
    min_balance: float = 0.0
    # the least the account accepts
    max_balance: float | None = None
    # the most the account accepts, None means no upper limit


def first_year_interest(balance, account):
    # the interest an account pays in its first 12 months, taking the end of any bonus into account
    bonus_months = min(max(account.bonus_months, 0), 12)
    # only the bonus months that fall inside the first year count, never fewer than 0 or more than 12
    with_bonus = interest(balance, account.rate + account.bonus_rate, bonus_months)
    # the months paid at the rate plus the bonus
    without_bonus = interest(balance, account.rate, 12 - bonus_months)
    # the rest of the year paid at the rate alone
    return round(with_bonus + without_bonus, 2)
    # the two parts added up, to the penny


def rank_accounts(balance, accounts, max_notice_days=None, allow_fixed=True):
    # sorts the accounts a saver could really use by what they pay in the first year, best first
    usable = []
    # an empty list for the accounts that pass every test
    for account in accounts:
        # walks the accounts on offer
        if balance < account.min_balance:
            # the balance is below what the account accepts
            continue
            # skips this account
        if account.max_balance is not None and balance > account.max_balance:
            # the balance is above what the account accepts
            continue
            # skips this account
        if max_notice_days is not None and account.notice_days > max_notice_days:
            # the saver needs the money sooner than the notice period allows
            continue
            # skips this account
        if not allow_fixed and account.term_months > 0:
            # the saver does not want the money locked in a fixed term
            continue
            # skips this account
        yearly = first_year_interest(balance, account)
        # what this account pays on this balance in the first year
        effective = round(yearly / balance * 100, 4) if balance > 0 else 0.0
        # the same as a single rate, which is lower than the headline rate when a bonus ends part way through
        usable.append({"account": account, "first_year_interest": yearly, "effective_rate": effective})
        # keeps the account with its two numbers
    return sorted(usable, key=lambda item: item["first_year_interest"], reverse=True)
    # the kept accounts, highest first year interest first


def fscs_check(holdings, limit=FSCS_LIMIT):
    # adds up a saver's balances by banking licence and shows how much sits above the protection limit
    totals = {}
    # an empty dictionary, licence group to total balance
    for licence_group, balance in holdings:
        # each holding is a pair: the licence group and the balance held there
        totals[licence_group] = totals.get(licence_group, 0.0) + balance
        # adds the balance to the running total for its group, starting from 0 the first time a group is seen
    groups = []
    # an empty list, one item per licence group
    for licence_group, total in sorted(totals.items()):
        # walks the groups in name order
        unprotected = max(0.0, total - limit)
        # anything above the limit is not protected, and the amount cannot be negative
        groups.append({"licence_group": licence_group, "total": round(total, 2), "protected": round(total - unprotected, 2), "unprotected": round(unprotected, 2)})
        # the total for the group, split into the protected part and the rest
    return {"limit": limit, "groups": groups, "total_unprotected": round(sum(group["unprotected"] for group in groups), 2)}
    # the limit used, the list of groups, and all the unprotected money added up


def breakeven_bond_rate(bond_now, easy_rate, wait_months):
    # the bond rate that must be on offer after waiting for the wait to pay for itself within the first 12 months
    if not 0 < wait_months < 12:
        # waiting 0 months is not waiting, and waiting 12 or more leaves no part of the year to win the money back
        raise ValueError("wait_months must be between 1 and 11")
        # stops with a clear message
    return bond_now + (bond_now - easy_rate) * wait_months / (12 - wait_months)
    # each month of waiting loses the gap between the bond and easy access, and that loss has to be won back over the months that are left


def interest_if_waiting(balance, easy_rate, bond_later, wait_months):
    # the first 12 months of interest for a saver who waits in easy access and then fixes
    return round(interest(balance, easy_rate, wait_months) + interest(balance, bond_later, 12 - wait_months), 2)
    # the waiting months at the easy access rate, then the rest of the year at the bond rate found after the wait


def simulate_waiting(balance, bond_now, easy_rate, wait_months, past_changes, expected_change=0.0, draws=10000, seed=1):
    # tries the wait many times over, each time with a different move in the bond rate, to see how often waiting wins
    if not past_changes:
        # the simulation needs some history to draw from
        raise ValueError("past_changes cannot be empty")
        # stops with a clear message
    average_past = sum(past_changes) / len(past_changes)
    # the average move in the bond rate over a wait of this length, in the history supplied
    generator = random.Random(seed)
    # a random number generator with a fixed seed, so the same inputs always give the same answer
    fix_interest = interest(balance, bond_now)
    # what fixing straight away earns over the 12 months, known for certain
    gains = []
    # an empty list, the gain from waiting in each try
    for _ in range(draws):
        # repeats the try, the underscore means the counter itself is not used
        surprise = generator.choice(past_changes) - average_past
        # picks one move the bond rate really made over a wait this long, and takes off the average so only the surprise is left
        bond_later = bond_now + expected_change + surprise
        # the bond rate after the wait: today's rate, plus the move the market expects, plus the surprise
        gains.append(interest_if_waiting(balance, easy_rate, bond_later, wait_months) - fix_interest)
        # waiting minus fixing, in pounds. Above zero means waiting won this try
    gains.sort()
    # smallest gain first, so the middle and the edges can be read off by position
    return {
        # the summary of all the tries
        "chance_waiting_wins": round(sum(1 for gain in gains if gain > 0) / draws, 4),
        # the share of tries where waiting earned more than fixing
        "average_gain": round(sum(gains) / draws, 2),
        # the average of waiting minus fixing, in pounds
        "gain_p10": round(gains[int(draws * 0.10)], 2),
        # one try in ten did worse than this
        "gain_p50": round(gains[int(draws * 0.50)], 2),
        # the middle try
        "gain_p90": round(gains[int(draws * 0.90)], 2),
        # one try in ten did better than this
    }
    # end of the summary


def fix_or_wait(balance, bond_now, easy_rate, wait_months, past_changes, expected_change=0.0):
    # the full answer to fix now or wait: the rate waiting needs, the rate the market implies, and how often waiting wins
    needed = breakeven_bond_rate(bond_now, easy_rate, wait_months)
    # the bond rate waiting needs to see
    implied = bond_now + expected_change
    # the bond rate the market implies for the end of the wait
    simulation = simulate_waiting(balance, bond_now, easy_rate, wait_months, past_changes, expected_change)
    # the many tries around that implied rate
    return {
        # everything the saver needs to see, in one dictionary
        "verdict": "wait" if implied > needed else "fix now",
        # the rule tested in the backtest: wait only when the market implied rate is above the rate waiting needs
        "bond_now": round(bond_now, 4),
        # today's 1 year bond rate
        "easy_rate": round(easy_rate, 4),
        # the easy access rate earned while waiting
        "wait_months": wait_months,
        # the length of the wait being judged
        "breakeven_bond_rate": round(needed, 4),
        # the bond rate needed after the wait
        "rise_needed": round(needed - bond_now, 4),
        # how far the bond rate has to rise for waiting to pay, in points
        "market_implied_bond_rate": round(implied, 4),
        # where the market implies the bond rate will be
        "interest_if_fixing_now": round(interest(balance, bond_now), 2),
        # the certain 12 months of interest from fixing today
        "interest_if_waiting_at_implied_rate": interest_if_waiting(balance, easy_rate, implied, wait_months),
        # the 12 months of interest from waiting, if the market turns out to be right
        **simulation,
        # the two stars unpack the simulation dictionary, adding its five results to this one
    }
    # end of the answer


def project_easy_access(rate_now, recent_changes, future_changes, intercept, weights, months=12):
    # projects the existing easy access rate forward month by month, from past and assumed Bank Rate changes
    if len(recent_changes) < len(weights):
        # the model needs as many past Bank Rate changes as it has weights
        raise ValueError("recent_changes must hold at least as many values as weights")
        # stops with a clear message
    if len(future_changes) < months - 1:
        # month 1 needs only the past, every later month needs one more assumed change
        raise ValueError("future_changes must hold at least months minus 1 values")
        # stops with a clear message
    changes = list(reversed(recent_changes[:len(weights)])) + list(future_changes)
    # one list in time order: the past changes turned round so the oldest is first, then the assumed future changes
    known = len(weights)
    # how many items at the start of the list are the past
    rate = rate_now
    # starts from the rate today
    path = []
    # an empty list, the projected rate for each coming month
    for step in range(months):
        # one step per coming month
        window = changes[step:known + step]
        # the latest changes the model may look at for this step, oldest first
        move = intercept + sum(weight * change for weight, change in zip(weights, reversed(window)))
        # the model: a small constant plus each weight times its Bank Rate change, newest change first to match the weights
        rate = rate + move
        # next month's rate is this month's rate plus the move
        path.append(round(rate, 4))
        # keeps the projected rate
    return path
    # the projected rates, one per month
