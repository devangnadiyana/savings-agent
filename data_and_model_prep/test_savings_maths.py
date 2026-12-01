import pytest
# the test runner. It finds every function whose name starts with test_ and runs it

import savings_maths as sm
# the file being tested, under the short name sm

# Run these with:  python -m pytest -q
# Each test works one small case out by hand in the comment, then checks the function gives the same number.


def test_interest_for_a_year_and_for_part_of_a_year():
    # £10,000 at 4.5% is £450 a year, and half of that for six months
    assert sm.interest(10000, 4.5) == pytest.approx(450.0)
    # 10,000 x 4.5 / 100 = 450. approx allows for the tiny rounding errors of decimal numbers in a computer
    assert sm.interest(10000, 4.5, months=6) == pytest.approx(225.0)
    # 450 x 6 / 12 = 225


def test_cost_of_doing_nothing_in_pounds():
    # the latest month in the data: existing easy access 1.65%, new 1 year bond 4.08%
    result = sm.cost_of_doing_nothing(10000, 1.65, 4.08)
    # the cost of staying put on £10,000
    assert result["gap_points"] == pytest.approx(2.43)
    # 4.08 - 1.65 = 2.43 points
    assert result["per_year"] == pytest.approx(243.0)
    # 2.43 points on £10,000 is £243 a year, one point is £100
    assert result["per_month"] == pytest.approx(20.25)
    # 243 / 12 = 20.25


def test_cost_is_negative_when_the_current_rate_is_better():
    # a saver already on the better rate loses nothing by staying
    assert sm.cost_of_doing_nothing(5000, 4.0, 3.0)["per_year"] == pytest.approx(-50.0)
    # 5,000 x (3.0 - 4.0) / 100 = -50


def test_negative_balance_is_rejected():
    # a wrong input must stop the function, not give a quiet wrong answer
    with pytest.raises(ValueError):
        # the block below is expected to raise a ValueError, the test fails if it does not
        sm.cost_of_doing_nothing(-1, 1.0, 2.0)
        # a balance below zero


def test_bonus_that_ends_part_way_through_the_year():
    # an account advertised at 4.0%: 3.0% plus a 1.0 point bonus for six months
    account = sm.Account(name="Example bonus saver", provider="Example Bank", licence_group="Example Group", rate=3.0, bonus_rate=1.0, bonus_months=6)
    # a made up account
    assert sm.first_year_interest(10000, account) == pytest.approx(350.0)
    # six months at 4.0% is 200, six months at 3.0% is 150, so 350, which is 3.5% and not the 4.0% in the advert


def test_account_with_no_bonus_pays_the_plain_rate():
    # with no bonus the first year is simply the rate
    account = sm.Account(name="Example plain saver", provider="Example Bank", licence_group="Example Group", rate=2.5)
    # a made up account with only a rate
    assert sm.first_year_interest(8000, account) == pytest.approx(200.0)
    # 8,000 x 2.5 / 100 = 200


def test_ranking_puts_the_best_first_year_first_and_respects_the_filters():
    # three made up accounts: a plain one, one with a bonus, and a fixed bond with a minimum balance
    plain = sm.Account(name="Plain", provider="A", licence_group="A", rate=3.2)
    # pays 3.2% all year
    bonus = sm.Account(name="Bonus", provider="B", licence_group="B", rate=2.0, bonus_rate=2.0, bonus_months=6)
    # pays 4.0% for six months then 2.0%, so 3.0% over the year
    bond = sm.Account(name="Bond", provider="C", licence_group="C", rate=4.5, term_months=12, min_balance=1000)
    # pays 4.5% but locks the money for a year and needs £1,000
    ranked = sm.rank_accounts(10000, [plain, bonus, bond])
    # all three are usable on £10,000
    assert [item["account"].name for item in ranked] == ["Bond", "Plain", "Bonus"]
    # 450, then 320, then 300. The bonus account has the highest headline rate after the bond but pays the least
    assert ranked[2]["effective_rate"] == pytest.approx(3.0)
    # 300 / 10,000 = 3.0%
    no_fixed = sm.rank_accounts(10000, [plain, bonus, bond], allow_fixed=False)
    # the saver does not want a fixed term
    assert [item["account"].name for item in no_fixed] == ["Plain", "Bonus"]
    # the bond is left out
    small = sm.rank_accounts(500, [plain, bonus, bond])
    # £500 is below the bond's minimum
    assert [item["account"].name for item in small] == ["Plain", "Bonus"]
    # the bond is left out again


def test_fscs_adds_brands_that_share_a_licence():
    # £70,000 in each of two brands under one licence is £140,000 in one firm
    result = sm.fscs_check([("Group One", 70000), ("Group One", 70000), ("Group Two", 50000)], limit=120000)
    # three holdings across two licence groups
    assert result["total_unprotected"] == pytest.approx(20000.0)
    # 140,000 - 120,000 = 20,000 above the limit in Group One, nothing above it in Group Two
    assert result["groups"][0] == {"licence_group": "Group One", "total": 140000.0, "protected": 120000.0, "unprotected": 20000.0}
    # the first group in name order, with its total split in two


def test_fscs_exactly_at_the_limit_is_fully_protected():
    # the limit itself is covered
    assert sm.fscs_check([("Group One", 120000)], limit=120000)["total_unprotected"] == 0.0
    # nothing sits above the limit


def test_breakeven_bond_rate():
    # August 2026 in the data: bond 4.08%, new easy access 2.03%
    assert sm.breakeven_bond_rate(4.08, 2.03, 3) == pytest.approx(4.08 + 2.05 * 3 / 9)
    # waiting 3 months loses the 2.05 point gap for 3 months, won back over the 9 left: 4.08 + 0.6833 = 4.7633
    assert sm.breakeven_bond_rate(4.08, 2.03, 6) == pytest.approx(6.13)
    # waiting 6 months loses the gap for 6 months, won back over 6: 4.08 + 2.05 = 6.13


def test_waiting_exactly_at_the_breakeven_rate_earns_the_same_as_fixing():
    # the breakeven rate is defined as the rate where the two choices tie
    needed = sm.breakeven_bond_rate(4.0, 2.0, 3)
    # 4.0 + 2.0 x 3 / 9 = 4.6667
    assert sm.interest_if_waiting(10000, 2.0, needed, 3) == pytest.approx(sm.interest(10000, 4.0), abs=0.01)
    # 3 months at 2.0% is 50, 9 months at 4.6667% is 350, total 400, the same as a year at 4.0%. abs=0.01 allows a penny of rounding


def test_wait_months_outside_one_to_eleven_is_rejected():
    # a wait of 0 or 12 months has no meaning in a 12 month comparison
    with pytest.raises(ValueError):
        # expects an error
        sm.breakeven_bond_rate(4.0, 2.0, 0)
        # no wait at all
    with pytest.raises(ValueError):
        # expects an error
        sm.breakeven_bond_rate(4.0, 2.0, 12)
        # no months left to win the loss back


def test_simulation_with_no_surprises_always_favours_fixing():
    # if the bond rate never moves, waiting just loses the gap for the waiting months
    result = sm.simulate_waiting(10000, 4.0, 2.0, 3, past_changes=[0.0, 0.0, 0.0])
    # history in which the bond rate never changed
    assert result["chance_waiting_wins"] == 0.0
    # waiting never wins
    assert result["average_gain"] == pytest.approx(-50.0)
    # waiting earns 50 + 300 = 350 against 400 from fixing, so -50 every time


def test_simulation_is_about_half_when_history_is_half_up_and_half_down():
    # the bond rate either rises 1 point or falls 1 point, and waiting needs a rise of 0.67
    result = sm.simulate_waiting(10000, 4.0, 2.0, 3, past_changes=[-1.0, 1.0])
    # a made up history with two equally likely moves
    assert 0.47 < result["chance_waiting_wins"] < 0.53
    # a rise of 1.0 beats the 0.67 needed and a fall does not, so waiting wins in about half of 10,000 tries


def test_simulation_gives_the_same_answer_every_time():
    # the seed is fixed, so two runs with the same inputs must match exactly
    first = sm.simulate_waiting(10000, 4.0, 2.0, 3, past_changes=[-0.5, 0.1, 0.9])
    # one run
    second = sm.simulate_waiting(10000, 4.0, 2.0, 3, past_changes=[-0.5, 0.1, 0.9])
    # the same run again
    assert first == second
    # identical results


def test_simulation_needs_some_history():
    # an empty history cannot be drawn from
    with pytest.raises(ValueError):
        # expects an error
        sm.simulate_waiting(10000, 4.0, 2.0, 3, past_changes=[])
        # no history at all


def test_verdict_is_wait_only_when_the_market_implies_more_than_the_breakeven():
    # the rule: wait only if the market implied bond rate is above the rate waiting needs
    low = sm.fix_or_wait(10000, 4.0, 2.0, 3, past_changes=[-0.2, 0.0, 0.2], expected_change=0.3)
    # implied 4.3 against 4.6667 needed
    assert low["verdict"] == "fix now"
    # the market does not imply enough
    high = sm.fix_or_wait(10000, 4.0, 2.0, 3, past_changes=[-0.2, 0.0, 0.2], expected_change=0.9)
    # implied 4.9 against 4.6667 needed
    assert high["verdict"] == "wait"
    # the market implies more than waiting needs
    assert high["rise_needed"] == pytest.approx(0.6667, abs=0.0001)
    # 4.6667 - 4.0


def test_projection_spreads_a_bank_rate_change_over_the_following_months():
    # a model with two weights: half of a change arrives after one month, a quarter after two
    path = sm.project_easy_access(1.0, recent_changes=[0.25, 0.0], future_changes=[0.0, 0.0], intercept=0.0, weights=[0.5, 0.25], months=3)
    # Bank Rate rose 0.25 this month and is assumed not to move again
    assert path == pytest.approx([1.125, 1.1875, 1.1875])
    # month 1: 1.0 + 0.5 x 0.25 = 1.125. Month 2: + 0.25 x 0.25 = 1.1875. Month 3: nothing left to arrive


def test_projection_needs_enough_history_and_enough_future():
    # the model cannot run without its inputs
    with pytest.raises(ValueError):
        # expects an error
        sm.project_easy_access(1.0, recent_changes=[0.25], future_changes=[0.0], intercept=0.0, weights=[0.5, 0.25], months=2)
        # one past change for a model with two weights
    with pytest.raises(ValueError):
        # expects an error
        sm.project_easy_access(1.0, recent_changes=[0.25, 0.0], future_changes=[], intercept=0.0, weights=[0.5, 0.25], months=3)
        # three months ahead needs two assumed changes and none were given
