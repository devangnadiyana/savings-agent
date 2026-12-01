"""Phase 3. Forecasts the existing easy access rate and tests the forecast.

The question is whether anything predicts next month's rate better than
assuming it won't move. Two models are compared against that naive forecast.

    pass through model  linear regression on the last six monthly changes in
                        Bank Rate
    gradient boosting   the same lags plus the current rate levels and gaps

Both are scored with a walk forward test. For each month the model is fitted
only on the months before it, so no forecast has seen its own answer. The pass
through model is then rolled forward 12 months under three Bank Rate paths,
which are no change, the path the OIS forward curve points to and the path
that really happened.

It prints finding 6 and writes three files.

    serving/forecast.json            the fitted model, its test scores, next
                                     month's forecast and four scenarios
    data/forecast_walkforward.csv    the one month test, for the chart
    data/forecast_twelve_months.csv  the twelve month test, for the chart
"""

import json
import os
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.linear_model import LinearRegression

from savings_maths import project_easy_access

os.chdir(Path(__file__).parent)
con = duckdb.connect("data/warehouse.duckdb", read_only=True)

# Everything is cast to DOUBLE because scikit-learn wants floats and not DuckDB
# decimals.
data = con.sql("""
    SELECT month, CAST(COLUMNS(* EXCLUDE (month)) AS DOUBLE)
    FROM mart.model_features
    ORDER BY month
""").df()
bank_rate = con.sql("""
    SELECT month, CAST(bank_rate_end AS DOUBLE) AS bank_rate_end
    FROM mart.savings_monthly
    WHERE bank_rate_end IS NOT NULL
    ORDER BY month
""").df().set_index("month")["bank_rate_end"]
# The OIS forward curve, one row per month and one column per maturity from 1 to
# 12.
forward_curve = con.sql("""
    SELECT month, maturity_months, CAST(rate AS DOUBLE) AS rate
    FROM staging.ois_curve
    WHERE kind = 'fwd' AND maturity_months <= 12
""").df().pivot(index="month", columns="maturity_months", values="rate")
spot_1m = con.sql("""
    SELECT month, CAST(rate AS DOUBLE) AS rate
    FROM staging.ois_curve
    WHERE kind = 'spot' AND maturity_months = 1
""").df().set_index("month")["rate"]
con.close()

LAGS = [f"br_change_{k}" for k in range(6)]
EXTRA = LAGS + [
    "bank_rate_end",
    "ea_existing",
    "ea_change_0",
    "ea_new",
    "bond_1y",
    "gap_to_bank_rate",
    "gap_to_new",
]
# Forecasts are scored from TEST_START. They start earlier, at WARM_UP_START, to
# build up the record of past errors that the interval is sized from.
TEST_START = pd.Timestamp("2023-01-01")
WARM_UP_START = pd.Timestamp("2019-01-01")

# The months where we know what happened next. The latest month has no next
# month yet.
known = data[data["target_change"].notna()].reset_index(drop=True)
latest = data.iloc[-1]


def tree_model():
    """Makes a new gradient boosting model with fixed settings and a fixed seed."""
    return HistGradientBoostingRegressor(
        max_iter=200,
        learning_rate=0.05,
        max_depth=3,
        min_samples_leaf=5,
        random_state=0,
    )


print("\nPHASE 3. CAN ANYTHING BEAT 'NEXT MONTH EQUALS THIS MONTH'\n")

# Walk forward, one month ahead. Fit on the months before this one, then
# forecast this month's target.
rows = []
for position in range(len(known)):
    month = known.loc[position, "month"]
    if month < WARM_UP_START:
        continue
    past = known.iloc[:position]
    now = known.iloc[[position]]
    line = LinearRegression().fit(past[LAGS], past["target_change"])
    trees = tree_model().fit(past[EXTRA], past["target_change"])
    rows.append(
        {
            "month": month,
            "rate_now": known.loc[position, "ea_existing"],
            "actual_change": known.loc[position, "target_change"],
            "line_change": float(line.predict(now[LAGS])[0]),
            "trees_change": float(trees.predict(now[EXTRA])[0]),
        }
    )
walk = pd.DataFrame(rows)

# Absolute errors. The naive forecast is no change, so its error is just the
# size of the change that happened.
walk["naive_error"] = walk["actual_change"].abs()
walk["line_error"] = (walk["actual_change"] - walk["line_change"]).abs()
walk["trees_error"] = (walk["actual_change"] - walk["trees_change"]).abs()

# The 80% interval is the 0.8 quantile of the absolute errors made before each
# forecast, once there are at least 24 of them. Only earlier errors are used,
# the same as it would have been at the time.
half_widths = []
for position in range(len(walk)):
    earlier = walk["line_error"].iloc[:position]
    half_widths.append(
        float(np.quantile(earlier, 0.8)) if len(earlier) >= 24 else np.nan
    )
walk["half_width"] = half_widths
walk["inside"] = walk["line_error"] <= walk["half_width"]

test = walk[walk["month"] >= TEST_START]
naive_mae = test["naive_error"].mean()
line_mae = test["line_error"].mean()
trees_mae = test["trees_error"].mean()
coverage = test["inside"].mean()

print(
    "One month ahead, walk forward:",
    len(test),
    "forecasts from",
    test["month"].min().date(),
    "to",
    test["month"].max().date(),
)
print(
    pd.DataFrame(
        {
            "forecast": ["naive, no change", "pass through model", "gradient boosting"],
            "average_miss_points": [naive_mae, line_mae, trees_mae],
            "pounds_per_10k": [naive_mae * 100, line_mae * 100, trees_mae * 100],
            "against_naive_pct": [
                0.0,
                (line_mae / naive_mae - 1) * 100,
                (trees_mae / naive_mae - 1) * 100,
            ],
        }
    )
    .round(4)
    .to_string(index=False)
)
print(
    "\nmonths where the pass through model was closer than naive:",
    int((test["line_error"] < test["naive_error"]).sum()),
    "of",
    len(test),
)
print("\nAverage miss by year")
print(
    test.assign(year=test["month"].dt.year)
    .groupby("year")[["naive_error", "line_error", "trees_error"]]
    .mean()
    .round(4)
    .to_string()
)
print(
    "\n80% interval: plus or minus",
    round(float(test["half_width"].mean()), 4),
    "points on average, and the actual change fell inside it in",
    round(coverage * 100, 1),
    "% of scored months",
)

# Twelve months ahead. The model forecasts one month, so each forecast is fed
# back in for 12 steps. After the first step it needs Bank Rate changes that
# haven't happened yet, so it's given three paths in turn.
print(
    "\nTwelve months ahead, the pass through model rolled forward under three "
    "Bank Rate paths"
)
HORIZON = 12
long_rows = []
for position in range(len(known)):
    month = known.loc[position, "month"]
    target_month = month + pd.DateOffset(months=HORIZON)
    actual = data.loc[data["month"] == target_month, "ea_existing"]
    # Skip the months before the test window, and the months where the rate a
    # year later isn't in the data yet.
    if month < TEST_START or actual.empty:
        continue
    past = known.iloc[:position]
    line = LinearRegression().fit(past[LAGS], past["target_change"])
    recent = [known.loc[position, name] for name in LAGS]
    rate_now = known.loc[position, "ea_existing"]
    future_months = [month + pd.DateOffset(months=step) for step in range(1, HORIZON)]
    actual_changes = [
        bank_rate[future] - bank_rate[future - pd.DateOffset(months=1)]
        for future in future_months
    ]
    record = {"month": month, "actual": float(actual.iloc[0]), "naive": rate_now}
    record["model_hold"] = project_easy_access(
        rate_now,
        recent,
        [0.0] * (HORIZON - 1),
        line.intercept_,
        list(line.coef_),
        HORIZON,
    )[-1]
    record["model_actual"] = project_easy_access(
        rate_now, recent, actual_changes, line.intercept_, list(line.coef_), HORIZON
    )[-1]
    record["bank_rate_now"] = bank_rate[month]
    record["bank_rate_actual"] = bank_rate[target_month]
    # The market path is Bank Rate now plus the OIS forward rate at each horizon
    # minus the 1 month spot rate. Taking off the spot rate ties the curve to
    # today's Bank Rate. A month with no curve is skipped.
    if month in forward_curve.index and month in spot_1m.index:
        expected = [
            bank_rate[month] + forward_curve.loc[month, step] - spot_1m[month]
            for step in range(1, HORIZON + 1)
        ]
        market_changes = [expected[0] - bank_rate[month]] + [
            expected[step] - expected[step - 1] for step in range(1, HORIZON - 1)
        ]
        record["model_market"] = project_easy_access(
            rate_now, recent, market_changes, line.intercept_, list(line.coef_), HORIZON
        )[-1]
        record["bank_rate_market"] = expected[-1]
    long_rows.append(record)
long_test = pd.DataFrame(long_rows)

# pandas leaves a month with no market path out of the average for that column.
long_scores = {
    name: float((long_test["actual"] - long_test[name]).abs().mean())
    for name in ["naive", "model_hold", "model_market", "model_actual"]
}
print(
    len(long_test),
    "forecasts from",
    long_test["month"].min().date(),
    "to",
    long_test["month"].max().date(),
)
print(
    pd.DataFrame(
        {
            "forecast": [
                "naive, no change",
                "model, Bank Rate held",
                "model, market path",
                "model, true path",
            ],
            "average_miss_points": [
                long_scores["naive"],
                long_scores["model_hold"],
                long_scores["model_market"],
                long_scores["model_actual"],
            ],
            "against_naive_pct": [0.0]
            + [
                (long_scores[name] / long_scores["naive"] - 1) * 100
                for name in ["model_hold", "model_market", "model_actual"]
            ],
        }
    )
    .round(3)
    .to_string(index=False)
)
bank_rate_no_change = float(
    (long_test["bank_rate_actual"] - long_test["bank_rate_now"]).abs().mean()
)
bank_rate_market = float(
    (long_test["bank_rate_actual"] - long_test["bank_rate_market"]).abs().mean()
)
print(
    "\nBank Rate a year ahead: 'no change' missed by",
    round(bank_rate_no_change, 3),
    "points on average, the market path by",
    round(bank_rate_market, 3),
)

# The final model, fitted on every month where we know what happened next. This
# is the model the API serves, an intercept and six weights.
final = LinearRegression().fit(known[LAGS], known["target_change"])
weights = [float(weight) for weight in final.coef_]
intercept = float(final.intercept_)
recent = [float(latest[name]) for name in LAGS]
rate_now = float(latest["ea_existing"])
half_width = float(np.quantile(walk["line_error"], 0.8))
next_month = project_easy_access(rate_now, recent, [], intercept, weights, months=1)[0]

# Scenarios from the latest month. Each one is 11 monthly Bank Rate changes. The
# market scenario uses the newest forward curve dated no later than the latest
# savings month.
latest_curve_month = max(
    month for month in forward_curve.index if month <= latest["month"]
)
expected = [
    bank_rate[latest_curve_month]
    + forward_curve.loc[latest_curve_month, step]
    - spot_1m[latest_curve_month]
    for step in range(1, 13)
]
market_changes = [expected[0] - bank_rate[latest_curve_month]] + [
    expected[step] - expected[step - 1] for step in range(1, 11)
]
scenario_changes = {
    "hold": [0.0] * 11,
    "market": [round(change, 4) for change in market_changes],
    "cut_a_quarter_point_each_quarter": [0.0, 0.0, -0.25] * 3 + [0.0, 0.0],
    "rise_a_quarter_point_each_quarter": [0.0, 0.0, 0.25] * 3 + [0.0, 0.0],
}
scenarios = {}
for name, changes in scenario_changes.items():
    path = project_easy_access(rate_now, recent, changes, intercept, weights, months=12)
    # Interest on £10,000 over the year is the average of the 12 monthly rates
    # times 100.
    scenarios[name] = {
        "bank_rate_changes": changes,
        "path": path,
        "rate_in_12_months": path[-1],
        "interest_on_10k": round(sum(path) / 12 * 100, 2),
    }

print("\nFrom", latest["month"].date(), "with existing easy access at", rate_now, "%")
print("next month:", round(next_month, 3), "% plus or minus", round(half_width, 3))
for name, result in scenarios.items():
    print(
        "in 12 months if",
        name + ":",
        result["rate_in_12_months"],
        "%, interest on £10,000 over the year £" + str(result["interest_on_10k"]),
    )

# allow_nan=False turns a NaN in the results into an error right here, where
# it's easy to trace, and not invalid JSON for the API to trip over later.
Path("serving").mkdir(exist_ok=True)
Path("serving/forecast.json").write_text(
    json.dumps(
        {
            "model": {
                "name": "pass through model, six monthly lags of Bank Rate changes",
                "intercept": round(intercept, 6),
                "weights": [round(weight, 6) for weight in weights],
                "trained_on_months": len(known),
                "first_month": str(known["month"].min().date()),
                "last_month": str(known["month"].max().date()),
            },
            "accuracy": {
                "one_month": {
                    "forecasts": len(test),
                    "naive_miss": round(naive_mae, 4),
                    "model_miss": round(line_mae, 4),
                    "trees_miss": round(trees_mae, 4),
                    "interval_half_width": round(half_width, 4),
                    "interval_coverage": round(float(coverage), 4),
                },
                "twelve_months": {
                    "forecasts": len(long_test),
                    "naive_miss": round(long_scores["naive"], 4),
                    "model_hold_miss": round(long_scores["model_hold"], 4),
                    "model_market_miss": round(long_scores["model_market"], 4),
                    "model_true_path_miss": round(long_scores["model_actual"], 4),
                },
            },
            "latest": {
                "month": str(latest["month"].date()),
                "ea_existing": rate_now,
                "recent_bank_rate_changes": recent,
            },
            "next_month": {
                "forecast": round(next_month, 4),
                "low": round(next_month - half_width, 4),
                "high": round(next_month + half_width, 4),
            },
            "scenarios": scenarios,
        },
        indent=2,
        allow_nan=False,
    )
    + "\n",
    encoding="utf-8",
)

# The test results that chart_forecast.py draws.
chart_data = walk[walk["month"] >= TEST_START].copy()
chart_data["target_month"] = chart_data["month"] + pd.DateOffset(months=1)
chart_data["actual_rate"] = chart_data["rate_now"] + chart_data["actual_change"]
chart_data["naive_rate"] = chart_data["rate_now"]
chart_data["model_rate"] = chart_data["rate_now"] + chart_data["line_change"]
chart_data[
    [
        "target_month",
        "actual_rate",
        "naive_rate",
        "model_rate",
        "half_width",
        "naive_error",
        "line_error",
    ]
].to_csv("data/forecast_walkforward.csv", index=False)
long_test.to_csv("data/forecast_twelve_months.csv", index=False)
print(
    "\nsaved serving/forecast.json, data/forecast_walkforward.csv and "
    "data/forecast_twelve_months.csv"
)
