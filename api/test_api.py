import pytest
# the test runner
from fastapi.testclient import TestClient
# calls the API inside Python, with no web server running

import main
# the API being tested

# Run these from the api folder with:  python -m pytest -q
# The expected numbers are worked out from the serving files, never typed in, so the tests still pass after the data is refreshed.

client = TestClient(main.app)
# a stand in for a browser: client.get("/health") behaves like opening that address


def test_health_reports_the_data_months():
    # the API is up and says which months it is serving
    response = client.get("/health")
    # calls the endpoint
    assert response.status_code == 200
    # 200 means the request worked
    assert response.json()["status"] == "ok"
    # .json() turns the reply back into a dictionary
    assert response.json()["savings_month"] == main.LATEST["savings"]["month"]
    # the month matches the file it was read from


def test_the_plain_read_endpoints_all_answer():
    # the four endpoints that hand back a stored file
    for address in ("/rates/latest", "/findings", "/customers", "/forecast"):
        # walks the four addresses
        assert client.get(address).status_code == 200
        # each one works


def test_cost_of_doing_nothing_uses_the_market_rate_when_none_is_given():
    # with no rate given, the saver is assumed to earn the market average for existing easy access
    savings = main.LATEST["savings"]
    # the newest rates
    body = client.get("/cost-of-doing-nothing", params={"balance": 10000}).json()
    # params builds the ?balance=10000 part of the address
    assert body["current_rate_is_market_average"] is True
    # the API says it filled the rate in
    assert body["against_one_year_bond"]["per_year"] == pytest.approx(10000 * (savings["bond_1y"] - savings["ea_existing"]) / 100, abs=0.01)
    # balance times the gap over 100, worked out here from the file
    assert body["against_new_easy_access"]["per_year"] == pytest.approx(10000 * (savings["ea_new"] - savings["ea_existing"]) / 100, abs=0.01)
    # the same against a new easy access account


def test_cost_of_doing_nothing_uses_the_savers_own_rate_when_given():
    # a saver earning nothing at all
    body = client.get("/cost-of-doing-nothing", params={"balance": 20000, "current_rate": 0}).json()
    # £20,000 at 0%
    assert body["against_one_year_bond"]["per_year"] == pytest.approx(20000 * main.LATEST["savings"]["bond_1y"] / 100, abs=0.01)
    # the whole bond rate is lost


def test_bad_balances_are_refused():
    # zero and negative balances never reach the formulas
    assert client.get("/cost-of-doing-nothing", params={"balance": -5}).status_code == 422
    # 422 is FastAPI's code for an input that failed its check
    assert client.get("/cost-of-doing-nothing", params={"balance": 0}).status_code == 422
    # zero fails too, the check is greater than zero
    assert client.get("/cost-of-doing-nothing").status_code == 422
    # leaving the balance out fails as well


def test_fix_or_wait_gives_a_verdict_and_the_breakeven_matches_the_formula():
    # the endpoint returns the same breakeven as the formula does
    inputs = main.DECISION
    # the rates the endpoint uses
    body = client.get("/fix-or-wait", params={"balance": 10000, "wait_months": 3}).json()
    # a 3 month wait on £10,000
    assert body["verdict"] in ("fix now", "wait")
    # one of the two verdicts
    assert body["breakeven_bond_rate"] == pytest.approx(inputs["bond_now"] + (inputs["bond_now"] - inputs["easy_now"]) * 3 / 9, abs=0.0001)
    # bond plus the gap times 3 over 9
    assert 0 <= body["chance_waiting_wins"] <= 1
    # a share between 0 and 1
    assert (body["verdict"] == "wait") == (body["market_implied_bond_rate"] > body["breakeven_bond_rate"])
    # the verdict follows the rule: wait only when the market implies more than waiting needs


def test_fix_or_wait_only_accepts_three_or_six_months():
    # there is no history or market view stored for other waits
    assert client.get("/fix-or-wait", params={"balance": 10000, "wait_months": 4}).status_code == 422
    # 4 is refused
    assert client.get("/fix-or-wait", params={"balance": 10000, "wait_months": 6}).status_code == 200
    # 6 is accepted


def test_fscs_check_adds_brands_under_one_licence():
    # two brands under one licence, £70,000 each
    body = client.post("/fscs-check", json={"holdings": [{"licence_group": "Group One", "balance": 70000}, {"licence_group": "Group One", "balance": 70000}]}).json()
    # json= sends the dictionary as the body of the request
    assert body["total_unprotected"] == pytest.approx(140000 - main.sm.FSCS_LIMIT)
    # everything above the limit in that one group


def test_fscs_check_refuses_an_empty_list():
    # at least one holding is required
    assert client.post("/fscs-check", json={"holdings": []}).status_code == 422
    # refused


def test_accounts_are_ranked_by_first_year_interest():
    # a bonus account with the higher headline rate against a plain account
    accounts = [
        # two made up accounts
        {"name": "Bonus", "provider": "Example B", "licence_group": "B", "rate": 2.0, "bonus_rate": 2.0, "bonus_months": 6},
        # 4.0% for six months then 2.0%, so 3.0% over the year
        {"name": "Plain", "provider": "Example A", "licence_group": "A", "rate": 3.2},
        # 3.2% all year
    ]
    # end of the list
    body = client.post("/accounts/rank", json={"balance": 10000, "accounts": accounts}).json()
    # ranks them for £10,000
    assert [item["name"] for item in body] == ["Plain", "Bonus"]
    # 320 beats 300
    assert body[1]["first_year_interest"] == pytest.approx(300.0)
    # six months at 4.0% is 200, six at 2.0% is 100


def test_a_scenario_of_no_change_matches_the_stored_hold_scenario():
    # eleven zeros is the hold scenario, so the two paths must be identical
    body = client.post("/forecast/scenario", json={"bank_rate_changes": [0.0] * 11}).json()
    # Bank Rate does not move
    assert body["path"] == pytest.approx(main.FORECAST["scenarios"]["hold"]["path"])
    # the same twelve numbers forecast.py saved
    assert len(body["path"]) == 12
    # one rate per month


def test_a_scenario_needs_exactly_eleven_changes():
    # too few or too many is refused
    assert client.post("/forecast/scenario", json={"bank_rate_changes": [0.0] * 5}).status_code == 422
    # five is too few


def test_a_rise_in_bank_rate_lifts_the_projected_rate():
    # the model has positive weights, so a rise must end higher than no change
    hold = client.post("/forecast/scenario", json={"bank_rate_changes": [0.0] * 11}).json()["rate_in_12_months"]
    # where the rate ends with no change
    rise = client.post("/forecast/scenario", json={"bank_rate_changes": [1.0] + [0.0] * 10}).json()["rate_in_12_months"]
    # where it ends after a 1 point rise next month
    assert rise > hold
    # higher
    assert rise - hold == pytest.approx(sum(main.FORECAST["model"]["weights"]), abs=0.001)
    # and higher by the sum of the six weights, which is the pass through after six months


def test_recommend_returns_the_three_answers():
    # the combined endpoint holds all three parts
    body = client.get("/recommend", params={"balance": 150000}).json()
    # a balance above the protection limit
    assert set(body) == {"cost_of_doing_nothing", "fix_or_wait", "fscs", "outlook_for_existing_easy_access"}
    # the four blocks
    assert body["fscs"]["above_limit_if_held_with_one_firm"] == pytest.approx(150000 - main.sm.FSCS_LIMIT)
    # the part above the limit
