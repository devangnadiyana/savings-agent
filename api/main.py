"""Savings Agent API.

A small FastAPI app that answers three questions for a UK saver. What does
doing nothing cost, should they fix now or wait, and how much of their money
sits above the deposit protection limit.

It reads five JSON files from data_and_model_prep/serving when it starts and
never opens the warehouse. It keeps nothing between requests. All the sums are
done by savings_maths.py, the same module the backtest uses.

Run it from this folder.

    python -m uvicorn main:app --reload

The interactive docs are then at http://127.0.0.1:8000/docs
"""

import json
import sys
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel, Field

# savings_maths.py lives with the analysis code. Importing it from there means
# there is only one copy of every formula.
PREP = Path(__file__).resolve().parent.parent / "data_and_model_prep"
sys.path.insert(0, str(PREP))
import savings_maths as sm  # noqa: E402

SERVING = PREP / "serving"


def load(name):
    """Loads one serving file, with a clear error if the pipeline hasn't run yet."""
    path = SERVING / name
    if not path.exists():
        raise RuntimeError(
            f"{path} is missing. Run run_all.py in data_and_model_prep first."
        )
    return json.loads(path.read_text(encoding="utf-8"))


LATEST = load("latest.json")
FINDINGS = load("findings.json")
FORECAST = load("forecast.json")
DECISION = load("decision_inputs.json")
CUSTOMERS = load("customers.json")

app = FastAPI(
    title="Savings Agent API",
    version="0.1.0",
    description=(
        "What a UK saver loses by doing nothing, whether to fix now or wait, and how "
        "much sits above the deposit protection limit. Figures are calculations from "
        "Bank of England market averages, not personal advice."
    ),
)


class ScenarioRequest(BaseModel):
    """The body of POST /forecast/scenario."""

    bank_rate_changes: list[float] = Field(
        min_length=11,
        max_length=11,
        description=(
            "The change in Bank Rate in each of the next 11 months, in points. "
            "Use 0 for no change."
        ),
    )


class Holding(BaseModel):
    """One balance held under one banking licence."""

    licence_group: str = Field(
        min_length=1,
        max_length=100,
        description=(
            "The banking licence the provider sits under. Brands that share a "
            "licence share one FSCS limit."
        ),
    )
    balance: float = Field(ge=0, le=1_000_000_000, description="Pounds held there.")


class FscsRequest(BaseModel):
    """The body of POST /fscs-check."""

    holdings: list[Holding] = Field(min_length=1, max_length=100)


class AccountIn(BaseModel):
    """The terms of one savings account, as a client sends them."""

    name: str = Field(min_length=1, max_length=100)
    provider: str = Field(min_length=1, max_length=100)
    licence_group: str = Field(min_length=1, max_length=100)
    rate: float = Field(ge=0, le=20)
    bonus_rate: float = Field(default=0, ge=0, le=20)
    bonus_months: int = Field(default=0, ge=0, le=12)
    notice_days: int = Field(default=0, ge=0, le=365)
    term_months: int = Field(default=0, ge=0, le=120)
    min_balance: float = Field(default=0, ge=0)
    max_balance: float | None = Field(default=None, gt=0)


class RankRequest(BaseModel):
    """The body of POST /accounts/rank."""

    balance: float = Field(gt=0, le=1_000_000_000)
    accounts: list[AccountIn] = Field(min_length=1, max_length=200)
    max_notice_days: int | None = Field(default=None, ge=0, le=365)
    allow_fixed: bool = True


@app.get("/health")
def health():
    """Says the service is up and which months of data it's serving."""
    return {
        "status": "ok",
        "built_on": LATEST["built_on"],
        "savings_month": LATEST["savings"]["month"],
        "quoted_month": LATEST["quoted"]["month"],
    }


@app.get("/rates/latest")
def rates_latest():
    """The latest rates and the gaps between them."""
    return LATEST


@app.get("/findings")
def findings():
    """The headline findings of the analysis."""
    return FINDINGS


@app.get("/customers")
def customers():
    """Who holds the cash, from the NMG household survey."""
    return CUSTOMERS


@app.get("/forecast")
def forecast():
    """The forecast model, its test results and the standard scenarios."""
    return FORECAST


@app.post("/forecast/scenario")
def forecast_scenario(request: ScenarioRequest):
    """Projects the existing easy access rate 12 months ahead on a Bank Rate path."""
    path = sm.project_easy_access(
        FORECAST["latest"]["ea_existing"],
        FORECAST["latest"]["recent_bank_rate_changes"],
        request.bank_rate_changes,
        FORECAST["model"]["intercept"],
        FORECAST["model"]["weights"],
        months=12,
    )
    return {
        "from_month": FORECAST["latest"]["month"],
        "path": path,
        "rate_in_12_months": path[-1],
        "interest_on_10k": round(sum(path) / 12 * 100, 2),
    }


@app.get("/cost-of-doing-nothing")
def cost_of_doing_nothing(
    balance: float = Query(gt=0, le=1_000_000_000, description="Pounds held."),
    current_rate: float | None = Query(
        default=None,
        ge=0,
        le=20,
        description=(
            "The rate the saver earns now, in %. Leave out to use the market average "
            "for existing easy access."
        ),
    ),
):
    """What staying on the current rate costs, in pounds.

    The cost is worked out against a new easy access account and against a new
    1 year bond.
    """
    savings = LATEST["savings"]
    rate = savings["ea_existing"] if current_rate is None else current_rate
    return {
        "rates_month": savings["month"],
        "balance": balance,
        "current_rate": rate,
        "current_rate_is_market_average": current_rate is None,
        "against_new_easy_access": {
            "rate": savings["ea_new"],
            **sm.cost_of_doing_nothing(balance, rate, savings["ea_new"]),
        },
        "against_one_year_bond": {
            "rate": savings["bond_1y"],
            **sm.cost_of_doing_nothing(balance, rate, savings["bond_1y"]),
        },
    }


@app.get("/fix-or-wait")
def fix_or_wait(
    balance: float = Query(gt=0, le=1_000_000_000, description="Pounds to place."),
    wait_months: int = Query(
        default=3,
        description=(
            "How long the saver is thinking of waiting, 3 or 6. Only those two have "
            "a market view and a history behind them."
        ),
    ),
    easy_rate: float | None = Query(
        default=None,
        ge=0,
        le=20,
        description=(
            "The easy access rate earned while waiting, in %. Leave out to use the "
            "market average for a new account."
        ),
    ),
):
    """The fix now or wait verdict for a saver about to fix for a year."""
    # This is checked by hand because the serving files only have a market view
    # and a history for these two waits.
    if wait_months not in (3, 6):
        raise HTTPException(status_code=422, detail="wait_months must be 3 or 6")
    waiting_rate = DECISION["easy_now"] if easy_rate is None else easy_rate
    answer = sm.fix_or_wait(
        balance,
        DECISION["bond_now"],
        waiting_rate,
        wait_months,
        DECISION["past_bond_changes"][str(wait_months)],
        expected_change=DECISION["market_bond"][str(wait_months)]
        - DECISION["bond_now"],
    )
    return {"rates_month": DECISION["month"], "balance": balance, **answer}


@app.post("/fscs-check")
def fscs_check(request: FscsRequest):
    """How much of the holdings sits above the deposit protection limit."""
    return sm.fscs_check(
        [(holding.licence_group, holding.balance) for holding in request.holdings]
    )


@app.post("/accounts/rank")
def accounts_rank(request: RankRequest):
    """Ranks the given accounts by first year interest on this balance."""
    accounts = [sm.Account(**account.model_dump()) for account in request.accounts]
    ranked = sm.rank_accounts(
        request.balance, accounts, request.max_notice_days, request.allow_fixed
    )
    return [
        {
            "name": item["account"].name,
            "provider": item["account"].provider,
            "licence_group": item["account"].licence_group,
            "first_year_interest": item["first_year_interest"],
            "effective_rate": item["effective_rate"],
        }
        for item in ranked
    ]


@app.get("/recommend")
def recommend(
    balance: float = Query(gt=0, le=1_000_000_000, description="Pounds held."),
    current_rate: float | None = Query(
        default=None,
        ge=0,
        le=20,
        description=(
            "The rate the saver earns now, in %. Leave out to use the market average."
        ),
    ),
):
    """All three answers for one balance in a single response."""
    # The endpoint functions are called directly here, so every argument is
    # passed in by name and nothing is left to its Query default.
    return {
        "cost_of_doing_nothing": cost_of_doing_nothing(
            balance=balance, current_rate=current_rate
        ),
        "fix_or_wait": fix_or_wait(balance=balance, wait_months=3, easy_rate=None),
        "fscs": {
            "limit": sm.FSCS_LIMIT,
            "above_limit_if_held_with_one_firm": max(0.0, balance - sm.FSCS_LIMIT),
        },
        "outlook_for_existing_easy_access": {
            "now": FORECAST["latest"]["ea_existing"],
            "next_month": FORECAST["next_month"],
            "in_12_months_on_the_market_path": FORECAST["scenarios"]["market"][
                "rate_in_12_months"
            ],
        },
    }
