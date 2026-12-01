"""Tests for the API.

The expected values are worked out from the serving files and never typed in,
so the tests still hold after the data is refreshed.

Run them from this folder.

    python -m pytest -q
"""

import pytest
from fastapi.testclient import TestClient

import main

client = TestClient(main.app)


def test_health_reports_the_data_months():
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"
    assert response.json()["savings_month"] == main.LATEST["savings"]["month"]


def test_the_plain_read_endpoints_all_answer():
    for address in ("/rates/latest", "/findings", "/customers", "/forecast"):
        assert client.get(address).status_code == 200


def test_cost_of_doing_nothing_uses_the_market_rate_when_none_is_given():
    savings = main.LATEST["savings"]
    body = client.get("/cost-of-doing-nothing", params={"balance": 10000}).json()
    assert body["current_rate_is_market_average"] is True
    assert body["against_one_year_bond"]["per_year"] == pytest.approx(
        10000 * (savings["bond_1y"] - savings["ea_existing"]) / 100, abs=0.01
    )
    assert body["against_new_easy_access"]["per_year"] == pytest.approx(
        10000 * (savings["ea_new"] - savings["ea_existing"]) / 100, abs=0.01
    )


def test_cost_of_doing_nothing_uses_the_savers_own_rate_when_given():
    body = client.get(
        "/cost-of-doing-nothing", params={"balance": 20000, "current_rate": 0}
    ).json()
    assert body["against_one_year_bond"]["per_year"] == pytest.approx(
        20000 * main.LATEST["savings"]["bond_1y"] / 100, abs=0.01
    )


def test_bad_balances_are_refused():
    negative = client.get("/cost-of-doing-nothing", params={"balance": -5})
    assert negative.status_code == 422
    zero = client.get("/cost-of-doing-nothing", params={"balance": 0})
    assert zero.status_code == 422
    assert client.get("/cost-of-doing-nothing").status_code == 422


def test_fix_or_wait_gives_a_verdict_and_the_breakeven_matches_the_formula():
    inputs = main.DECISION
    body = client.get(
        "/fix-or-wait", params={"balance": 10000, "wait_months": 3}
    ).json()
    assert body["verdict"] in ("fix now", "wait")
    assert body["breakeven_bond_rate"] == pytest.approx(
        inputs["bond_now"] + (inputs["bond_now"] - inputs["easy_now"]) * 3 / 9,
        abs=0.0001,
    )
    assert 0 <= body["chance_waiting_wins"] <= 1
    # The verdict has to follow the rule. It's wait only if the implied rate is
    # above the breakeven rate.
    assert (body["verdict"] == "wait") == (
        body["market_implied_bond_rate"] > body["breakeven_bond_rate"]
    )


def test_fix_or_wait_only_accepts_three_or_six_months():
    four = client.get("/fix-or-wait", params={"balance": 10000, "wait_months": 4})
    assert four.status_code == 422
    six = client.get("/fix-or-wait", params={"balance": 10000, "wait_months": 6})
    assert six.status_code == 200


def test_fscs_check_adds_brands_under_one_licence():
    body = client.post(
        "/fscs-check",
        json={
            "holdings": [
                {"licence_group": "Group One", "balance": 70000},
                {"licence_group": "Group One", "balance": 70000},
            ]
        },
    ).json()
    assert body["total_unprotected"] == pytest.approx(140000 - main.sm.FSCS_LIMIT)


def test_fscs_check_refuses_an_empty_list():
    assert client.post("/fscs-check", json={"holdings": []}).status_code == 422


def test_accounts_are_ranked_by_first_year_interest():
    # Bonus pays 4.0% for six months and then 2.0%, which is 300 on £10,000
    # against 320 from Plain. So the higher headline rate ranks second.
    accounts = [
        {
            "name": "Bonus",
            "provider": "Example B",
            "licence_group": "B",
            "rate": 2.0,
            "bonus_rate": 2.0,
            "bonus_months": 6,
        },
        {"name": "Plain", "provider": "Example A", "licence_group": "A", "rate": 3.2},
    ]
    body = client.post(
        "/accounts/rank", json={"balance": 10000, "accounts": accounts}
    ).json()
    assert [item["name"] for item in body] == ["Plain", "Bonus"]
    assert body[1]["first_year_interest"] == pytest.approx(300.0)


def test_a_scenario_of_no_change_matches_the_stored_hold_scenario():
    body = client.post(
        "/forecast/scenario", json={"bank_rate_changes": [0.0] * 11}
    ).json()
    assert body["path"] == pytest.approx(main.FORECAST["scenarios"]["hold"]["path"])
    assert len(body["path"]) == 12


def test_a_scenario_needs_exactly_eleven_changes():
    response = client.post("/forecast/scenario", json={"bank_rate_changes": [0.0] * 5})
    assert response.status_code == 422


def test_a_rise_in_bank_rate_lifts_the_projected_rate():
    # A one point rise in the first month has fed through every weight within
    # the year, so the two paths end up the sum of the weights apart.
    hold = client.post(
        "/forecast/scenario", json={"bank_rate_changes": [0.0] * 11}
    ).json()["rate_in_12_months"]
    rise = client.post(
        "/forecast/scenario", json={"bank_rate_changes": [1.0] + [0.0] * 10}
    ).json()["rate_in_12_months"]
    assert rise > hold
    assert rise - hold == pytest.approx(
        sum(main.FORECAST["model"]["weights"]), abs=0.001
    )


def test_recommend_returns_the_three_answers():
    body = client.get("/recommend", params={"balance": 150000}).json()
    assert set(body) == {
        "cost_of_doing_nothing",
        "fix_or_wait",
        "fscs",
        "outlook_for_existing_easy_access",
    }
    assert body["fscs"]["above_limit_if_held_with_one_firm"] == pytest.approx(
        150000 - main.sm.FSCS_LIMIT
    )
