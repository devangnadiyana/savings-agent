"""Unit tests for savings_maths.py. Comments show each answer worked by hand.

    python -m pytest -q
"""

import pytest

import savings_maths as sm


def test_interest_for_a_year_and_for_part_of_a_year():
    # 10,000 x 4.5 / 100 = 450 a year; half that for six months.
    assert sm.interest(10000, 4.5) == pytest.approx(450.0)
    assert sm.interest(10000, 4.5, months=6) == pytest.approx(225.0)


def test_cost_of_doing_nothing_in_pounds():
    # 4.08 - 1.65 = 2.43 points: £243 a year on £10,000, £20.25 a month.
    result = sm.cost_of_doing_nothing(10000, 1.65, 4.08)
    assert result["gap_points"] == pytest.approx(2.43)
    assert result["per_year"] == pytest.approx(243.0)
    assert result["per_month"] == pytest.approx(20.25)


def test_cost_is_negative_when_the_current_rate_is_better():
    # 5,000 x (3.0 - 4.0) / 100 = -50.
    assert sm.cost_of_doing_nothing(5000, 4.0, 3.0)["per_year"] == pytest.approx(-50.0)


def test_negative_balance_is_rejected():
    with pytest.raises(ValueError):
        sm.cost_of_doing_nothing(-1, 1.0, 2.0)


def test_bonus_that_ends_part_way_through_the_year():
    # 6 months at 4.0% (200) + 6 at 3.0% (150) = 350: 3.5% effective vs a 4.0% headline.
    account = sm.Account(
        name="Example bonus saver",
        provider="Example Bank",
        licence_group="Example Group",
        rate=3.0,
        bonus_rate=1.0,
        bonus_months=6,
    )
    assert sm.first_year_interest(10000, account) == pytest.approx(350.0)


def test_account_with_no_bonus_pays_the_plain_rate():
    # 8,000 x 2.5 / 100 = 200.
    account = sm.Account(
        name="Example plain saver",
        provider="Example Bank",
        licence_group="Example Group",
        rate=2.5,
    )
    assert sm.first_year_interest(8000, account) == pytest.approx(200.0)


def test_ranking_puts_the_best_first_year_first_and_respects_the_filters():
    # On £10,000: bond 450, plain 320, bonus 300 (4.0% for six months then 2.0%, so 3.0%).
    plain = sm.Account(name="Plain", provider="A", licence_group="A", rate=3.2)
    bonus = sm.Account(
        name="Bonus",
        provider="B",
        licence_group="B",
        rate=2.0,
        bonus_rate=2.0,
        bonus_months=6,
    )
    bond = sm.Account(
        name="Bond",
        provider="C",
        licence_group="C",
        rate=4.5,
        term_months=12,
        min_balance=1000,
    )
    ranked = sm.rank_accounts(10000, [plain, bonus, bond])
    assert [item["account"].name for item in ranked] == ["Bond", "Plain", "Bonus"]
    assert ranked[2]["effective_rate"] == pytest.approx(3.0)
    # The bond drops out without allow_fixed, and below its minimum balance.
    no_fixed = sm.rank_accounts(10000, [plain, bonus, bond], allow_fixed=False)
    assert [item["account"].name for item in no_fixed] == ["Plain", "Bonus"]
    small = sm.rank_accounts(500, [plain, bonus, bond])
    assert [item["account"].name for item in small] == ["Plain", "Bonus"]


def test_fscs_adds_brands_that_share_a_licence():
    # Two brands, one licence: 140,000 together, 20,000 over the limit.
    result = sm.fscs_check(
        [("Group One", 70000), ("Group One", 70000), ("Group Two", 50000)], limit=120000
    )
    assert result["total_unprotected"] == pytest.approx(20000.0)
    assert result["groups"][0] == {
        "licence_group": "Group One",
        "total": 140000.0,
        "protected": 120000.0,
        "unprotected": 20000.0,
    }


def test_fscs_exactly_at_the_limit_is_fully_protected():
    assert (
        sm.fscs_check([("Group One", 120000)], limit=120000)["total_unprotected"] == 0.0
    )


def test_breakeven_bond_rate():
    # Gap 2.05: a 3-month wait is won back over 9 months, a 6-month wait over 6.
    assert sm.breakeven_bond_rate(4.08, 2.03, 3) == pytest.approx(4.08 + 2.05 * 3 / 9)
    assert sm.breakeven_bond_rate(4.08, 2.03, 6) == pytest.approx(6.13)


def test_waiting_exactly_at_the_breakeven_rate_earns_the_same_as_fixing():
    # Breakeven 4.0 + 2.0 x 3/9 = 4.6667: 3 months at 2.0% (50) + 9 at 4.6667% (350) = 400,
    # the same as a year at 4.0%.
    needed = sm.breakeven_bond_rate(4.0, 2.0, 3)
    assert sm.interest_if_waiting(10000, 2.0, needed, 3) == pytest.approx(
        sm.interest(10000, 4.0), abs=0.01
    )


def test_wait_months_outside_one_to_eleven_is_rejected():
    with pytest.raises(ValueError):
        sm.breakeven_bond_rate(4.0, 2.0, 0)
    with pytest.raises(ValueError):
        sm.breakeven_bond_rate(4.0, 2.0, 12)


def test_simulation_with_no_surprises_always_favours_fixing():
    # Flat bond rate: waiting earns 50 + 300 = 350 against 400.
    result = sm.simulate_waiting(10000, 4.0, 2.0, 3, past_changes=[0.0, 0.0, 0.0])
    assert result["chance_waiting_wins"] == 0.0
    assert result["average_gain"] == pytest.approx(-50.0)


def test_simulation_is_about_half_when_history_is_half_up_and_half_down():
    # Waiting needs +0.67: a +1.0 draw clears it and -1.0 doesn't, so about half win.
    result = sm.simulate_waiting(10000, 4.0, 2.0, 3, past_changes=[-1.0, 1.0])
    assert 0.47 < result["chance_waiting_wins"] < 0.53


def test_simulation_gives_the_same_answer_every_time():
    # Fixed seed, so identical inputs must match exactly.
    first = sm.simulate_waiting(10000, 4.0, 2.0, 3, past_changes=[-0.5, 0.1, 0.9])
    second = sm.simulate_waiting(10000, 4.0, 2.0, 3, past_changes=[-0.5, 0.1, 0.9])
    assert first == second


def test_simulation_needs_some_history():
    with pytest.raises(ValueError):
        sm.simulate_waiting(10000, 4.0, 2.0, 3, past_changes=[])


def test_verdict_is_wait_only_when_the_market_implies_more_than_the_breakeven():
    # Breakeven 4.6667: implied 4.3 falls short, 4.9 clears it.
    low = sm.fix_or_wait(
        10000, 4.0, 2.0, 3, past_changes=[-0.2, 0.0, 0.2], expected_change=0.3
    )
    assert low["verdict"] == "fix now"
    high = sm.fix_or_wait(
        10000, 4.0, 2.0, 3, past_changes=[-0.2, 0.0, 0.2], expected_change=0.9
    )
    assert high["verdict"] == "wait"
    assert high["rise_needed"] == pytest.approx(0.6667, abs=0.0001)


def test_projection_spreads_a_bank_rate_change_over_the_following_months():
    # Weights 0.5, 0.25 on a 0.25 rise: month 1 = 1.125, month 2 adds 0.0625, then nothing.
    path = sm.project_easy_access(
        1.0,
        recent_changes=[0.25, 0.0],
        future_changes=[0.0, 0.0],
        intercept=0.0,
        weights=[0.5, 0.25],
        months=3,
    )
    assert path == pytest.approx([1.125, 1.1875, 1.1875])


def test_projection_needs_enough_history_and_enough_future():
    with pytest.raises(ValueError):
        sm.project_easy_access(
            1.0,
            recent_changes=[0.25],
            future_changes=[0.0],
            intercept=0.0,
            weights=[0.5, 0.25],
            months=2,
        )
    with pytest.raises(ValueError):
        sm.project_easy_access(
            1.0,
            recent_changes=[0.25, 0.0],
            future_changes=[],
            intercept=0.0,
            weights=[0.5, 0.25],
            months=3,
        )
