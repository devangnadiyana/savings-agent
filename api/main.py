import json
# reads the JSON files the batch pipeline wrote
import sys
# gives access to the list of folders Python imports from
from pathlib import Path
# builds file and folder paths

from fastapi import FastAPI, HTTPException, Query
# the web framework. FastAPI is the application, Query describes and checks a value passed in the web address, HTTPException sends back an error
from pydantic import BaseModel, Field
# describes and checks the shape of data sent in the body of a request

PREP = Path(__file__).resolve().parent.parent / "data_and_model_prep"
# the folder of the data pipeline, found from where this file sits: up one folder, then into data_and_model_prep
sys.path.insert(0, str(PREP))
# adds that folder to the places Python looks for imports, so the formulas are not copied into two places
import savings_maths as sm  # noqa: E402
# every formula the API uses. The noqa note tells code checkers this import is placed after the line above on purpose

SERVING = PREP / "serving"
# the folder of small JSON files written by build_serving.py and forecast.py


def load(name):
    # reads one serving file into a Python dictionary
    path = SERVING / name
    # the full path of the file
    if not path.exists():
        # the pipeline has not been run yet
        raise RuntimeError(f"{path} is missing. Run run_all.py in data_and_model_prep first.")
        # stops the API from starting with a message that says what to do
    return json.loads(path.read_text(encoding="utf-8"))
    # reads the text and turns the JSON into a dictionary


LATEST = load("latest.json")
# the newest rates
FINDINGS = load("findings.json")
# the findings from phases 1, 2 and 4
FORECAST = load("forecast.json")
# the pass through model, its test results and its scenarios
DECISION = load("decision_inputs.json")
# what the fix or wait calculation needs
CUSTOMERS = load("customers.json")
# who holds the cash, from the household survey
# The five files are read once, when the API starts. A request never touches the warehouse, it only does arithmetic on these.

app = FastAPI(
    # the application object the web server runs
    title="Savings Agent API",
    # the name shown at the top of the automatic documentation page
    version="0.1.0",
    # the version shown there
    description="What a UK saver loses by doing nothing, whether to fix now or wait, and how much sits above the deposit protection limit. Figures are calculations from Bank of England market averages, not personal advice.",
    # the summary shown there
)
# end of the application settings


class ScenarioRequest(BaseModel):
    # the body of a request for a custom forecast
    bank_rate_changes: list[float] = Field(min_length=11, max_length=11, description="The change in Bank Rate in each of the next 11 months, in points. Use 0 for no change.")
    # exactly eleven numbers, one per month. Anything else is refused before the function runs


class Holding(BaseModel):
    # one place a saver keeps money
    licence_group: str = Field(min_length=1, max_length=100, description="The banking licence the provider sits under. Brands that share a licence share one FSCS limit.")
    # the name of the licence group, not empty
    balance: float = Field(ge=0, le=1_000_000_000, description="Pounds held there.")
    # the balance, zero or more. ge means greater than or equal, le means less than or equal


class FscsRequest(BaseModel):
    # the body of a request for an FSCS check
    holdings: list[Holding] = Field(min_length=1, max_length=100)
    # between 1 and 100 holdings


class AccountIn(BaseModel):
    # the terms of one account, as sent to the API
    name: str = Field(min_length=1, max_length=100)
    # what the account is called
    provider: str = Field(min_length=1, max_length=100)
    # the brand
    licence_group: str = Field(min_length=1, max_length=100)
    # the banking licence
    rate: float = Field(ge=0, le=20)
    # the rate after any bonus ends, in %
    bonus_rate: float = Field(default=0, ge=0, le=20)
    # extra points during the bonus
    bonus_months: int = Field(default=0, ge=0, le=12)
    # how long the bonus lasts
    notice_days: int = Field(default=0, ge=0, le=365)
    # days of notice to withdraw
    term_months: int = Field(default=0, ge=0, le=120)
    # length of a fixed term, 0 if not fixed
    min_balance: float = Field(default=0, ge=0)
    # the least the account accepts
    max_balance: float | None = Field(default=None, gt=0)
    # the most the account accepts, or nothing for no limit


class RankRequest(BaseModel):
    # the body of a request to rank accounts
    balance: float = Field(gt=0, le=1_000_000_000)
    # the money to place, above zero
    accounts: list[AccountIn] = Field(min_length=1, max_length=200)
    # the accounts to choose between
    max_notice_days: int | None = Field(default=None, ge=0, le=365)
    # the longest notice the saver accepts, or nothing for any
    allow_fixed: bool = True
    # whether fixed term accounts are acceptable


@app.get("/health")
# answers GET requests to /health
def health():
    # a quick check that the API is up and which data it is serving
    return {"status": "ok", "built_on": LATEST["built_on"], "savings_month": LATEST["savings"]["month"], "quoted_month": LATEST["quoted"]["month"]}
    # FastAPI turns the dictionary into JSON


@app.get("/rates/latest")
# answers GET requests to /rates/latest
def rates_latest():
    # the newest rates and the gaps between them
    return LATEST
    # the file as it is


@app.get("/findings")
# answers GET requests to /findings
def findings():
    # every finding from the analysis
    return FINDINGS
    # the file as it is


@app.get("/customers")
# answers GET requests to /customers
def customers():
    # who holds the cash, from the household survey
    return CUSTOMERS
    # the file as it is


@app.get("/forecast")
# answers GET requests to /forecast
def forecast():
    # the model, how it tested, next month's forecast and the four stored scenarios
    return FORECAST
    # the file as it is


@app.post("/forecast/scenario")
# answers POST requests to /forecast/scenario. POST is used because the request carries a body
def forecast_scenario(request: ScenarioRequest):
    # projects the existing easy access rate over the next 12 months for any Bank Rate path the caller types in
    path = sm.project_easy_access(
        # the same function forecast.py uses
        FORECAST["latest"]["ea_existing"],
        # the newest existing easy access rate
        FORECAST["latest"]["recent_bank_rate_changes"],
        # the last six Bank Rate changes
        request.bank_rate_changes,
        # the eleven assumed changes from the request
        FORECAST["model"]["intercept"],
        # the model's constant
        FORECAST["model"]["weights"],
        # the model's six weights
        months=12,
        # twelve months ahead
    )
    # end of the call
    return {"from_month": FORECAST["latest"]["month"], "path": path, "rate_in_12_months": path[-1], "interest_on_10k": round(sum(path) / 12 * 100, 2)}
    # the month by month path, where it ends, and the interest on £10,000 over the year


@app.get("/cost-of-doing-nothing")
# answers GET requests to /cost-of-doing-nothing
def cost_of_doing_nothing(
    # the inputs come from the web address, for example ?balance=10000&current_rate=1.2
    balance: float = Query(gt=0, le=1_000_000_000, description="Pounds held."),
    # the balance, above zero
    current_rate: float | None = Query(default=None, ge=0, le=20, description="The rate the saver earns now, in %. Leave out to use the market average for existing easy access."),
    # the saver's own rate if they know it
):
    # what staying put costs against the two obvious alternatives
    savings = LATEST["savings"]
    # the newest month with every rate
    rate = savings["ea_existing"] if current_rate is None else current_rate
    # the saver's rate, or the market average if none was given
    return {
        # the answer
        "rates_month": savings["month"],
        # which month the market rates are from
        "balance": balance,
        # the balance used
        "current_rate": rate,
        # the rate used for the saver
        "current_rate_is_market_average": current_rate is None,
        # true when the saver did not give their own rate
        "against_new_easy_access": {"rate": savings["ea_new"], **sm.cost_of_doing_nothing(balance, rate, savings["ea_new"])},
        # the cost against the average new easy access account
        "against_one_year_bond": {"rate": savings["bond_1y"], **sm.cost_of_doing_nothing(balance, rate, savings["bond_1y"])},
        # the cost against the average new 1 year bond, which locks the money for a year
    }
    # end of the answer


@app.get("/fix-or-wait")
# answers GET requests to /fix-or-wait
def fix_or_wait(
    # the inputs come from the web address, for example ?balance=10000&wait_months=3
    balance: float = Query(gt=0, le=1_000_000_000, description="Pounds to place."),
    # the balance, above zero
    wait_months: int = Query(default=3, description="How long the saver is thinking of waiting, 3 or 6. Only those two have a market view and a history behind them."),
    # a whole number, checked against 3 and 6 inside the function
    easy_rate: float | None = Query(default=None, ge=0, le=20, description="The easy access rate earned while waiting, in %. Leave out to use the market average for a new account."),
    # the saver's own easy access rate if they know it
):
    # fix for a year today, or wait in easy access and fix later
    if wait_months not in (3, 6):
        # no history or market view is stored for any other wait
        raise HTTPException(status_code=422, detail="wait_months must be 3 or 6")
        # 422 is the code for an input that failed its check, the same code FastAPI uses for its own checks
    waiting_rate = DECISION["easy_now"] if easy_rate is None else easy_rate
    # the rate earned while waiting
    answer = sm.fix_or_wait(
        # the same function the backtest uses
        balance,
        # the money
        DECISION["bond_now"],
        # today's 1 year bond rate
        waiting_rate,
        # the easy access rate while waiting
        wait_months,
        # the length of the wait
        DECISION["past_bond_changes"][str(wait_months)],
        # every move the bond rate has made over a wait this long since 1996
        expected_change=DECISION["market_bond"][str(wait_months)] - DECISION["bond_now"],
        # the move the OIS curve implies over the wait
    )
    # end of the call
    return {"rates_month": DECISION["month"], "balance": balance, **answer}
    # the month the rates are from, the balance, and every number in the answer


@app.post("/fscs-check")
# answers POST requests to /fscs-check
def fscs_check(request: FscsRequest):
    # adds a saver's holdings up by banking licence and shows what sits above the protection limit
    return sm.fscs_check([(holding.licence_group, holding.balance) for holding in request.holdings])
    # turns each holding into the pair the formula expects, and returns its answer


@app.post("/accounts/rank")
# answers POST requests to /accounts/rank
def accounts_rank(request: RankRequest):
    # ranks the accounts sent in by what they pay this saver in the first year
    accounts = [sm.Account(**account.model_dump()) for account in request.accounts]
    # turns each account from the request into the Account class the formulas use. model_dump gives its fields as a dictionary
    ranked = sm.rank_accounts(request.balance, accounts, request.max_notice_days, request.allow_fixed)
    # the usable accounts, best first
    return [
        # one item per usable account
        {"name": item["account"].name, "provider": item["account"].provider, "licence_group": item["account"].licence_group, "first_year_interest": item["first_year_interest"], "effective_rate": item["effective_rate"]}
        # the account's name and its two numbers
        for item in ranked
        # in ranked order
    ]
    # end of the list


@app.get("/recommend")
# answers GET requests to /recommend
def recommend(
    # the three product answers in one call
    balance: float = Query(gt=0, le=1_000_000_000, description="Pounds held."),
    # the balance, above zero
    current_rate: float | None = Query(default=None, ge=0, le=20, description="The rate the saver earns now, in %. Leave out to use the market average."),
    # the saver's own rate if they know it
):
    # what doing nothing costs, whether to fix or wait, and whether the balance is above the protection limit
    return {
        # the combined answer
        "cost_of_doing_nothing": cost_of_doing_nothing(balance=balance, current_rate=current_rate),
        # the first answer, from the function above
        "fix_or_wait": fix_or_wait(balance=balance, wait_months=3, easy_rate=None),
        # the second answer, for a 3 month wait
        "fscs": {"limit": sm.FSCS_LIMIT, "above_limit_if_held_with_one_firm": max(0.0, balance - sm.FSCS_LIMIT)},
        # the third answer: how much of this balance would be unprotected if it all sat under one banking licence
        "outlook_for_existing_easy_access": {"now": FORECAST["latest"]["ea_existing"], "next_month": FORECAST["next_month"], "in_12_months_on_the_market_path": FORECAST["scenarios"]["market"]["rate_in_12_months"]},
        # where the model sees the average existing easy access rate going
    }
    # end of the answer
