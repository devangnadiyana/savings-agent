import json
# turns Python dictionaries into JSON text, used to save the results for the API
import os
# operating system functions, used to change folder
from pathlib import Path
# builds file and folder paths

import duckdb
# the database library
import numpy as np
# the number library, used for quantiles
import pandas as pd
# the table library
from sklearn.ensemble import HistGradientBoostingRegressor
# gradient boosting: many small decision trees, each one correcting the error the earlier ones left
from sklearn.linear_model import LinearRegression
# a straight line model: the target as a weighted sum of the inputs

from savings_maths import project_easy_access
# the function that rolls the pass through model forward month by month

os.chdir(Path(__file__).parent)
# move into the folder this script lives in, so data/ is found wherever the script is run from
con = duckdb.connect("data/warehouse.duckdb", read_only=True)
# opens the warehouse without the right to change it

data = con.sql("""
    SELECT month, CAST(COLUMNS(* EXCLUDE (month)) AS DOUBLE)
    -- the month as it is, and every other column turned into a plain decimal number, which is what the model library expects
    FROM mart.model_features
    -- the feature table built by build_marts.py
    ORDER BY month
    -- oldest first
""").df()
# 128 months as a pandas table
bank_rate = con.sql("""
    SELECT month, CAST(bank_rate_end AS DOUBLE) AS bank_rate_end
    -- the month and the Bank Rate in force at its end
    FROM mart.savings_monthly
    -- the monthly table
    WHERE bank_rate_end IS NOT NULL
    -- months with a Bank Rate
    ORDER BY month
    -- oldest first
""").df().set_index("month")["bank_rate_end"]
# Bank Rate by month, as a pandas Series that can be looked up by month
forward_curve = con.sql("""
    SELECT month, maturity_months, CAST(rate AS DOUBLE) AS rate
    -- the month, how many months ahead, and the overnight rate the market expects at that point
    FROM staging.ois_curve
    -- the long OIS table
    WHERE kind = 'fwd' AND maturity_months <= 12
    -- the forward curve, the first 12 months of it
""").df().pivot(index="month", columns="maturity_months", values="rate")
# pivot turns the long table wide in pandas: one row per month, one column per maturity
spot_1m = con.sql("""
    SELECT month, CAST(rate AS DOUBLE) AS rate
    -- the month and the 1 month spot rate
    FROM staging.ois_curve
    -- the long OIS table
    WHERE kind = 'spot' AND maturity_months = 1
    -- the first point on the spot curve, the market's view of the overnight rate right now
""").df().set_index("month")["rate"]
# the 1 month OIS rate by month
con.close()
# everything needed is in pandas now, so the warehouse can be closed

LAGS = ["br_change_0", "br_change_1", "br_change_2", "br_change_3", "br_change_4", "br_change_5"]
# the inputs of the pass through model: the last six monthly changes in Bank Rate, newest first
EXTRA = LAGS + ["bank_rate_end", "ea_existing", "ea_change_0", "ea_new", "bond_1y", "gap_to_bank_rate", "gap_to_new"]
# the inputs of the tree model: the same six, plus the levels of the rates and the gaps between them
TEST_START = pd.Timestamp("2023-01-01")
# forecasts made from this month on are scored. Everything before is only ever used for learning
WARM_UP_START = pd.Timestamp("2019-01-01")
# forecasts are made from here but not scored, so that by 2023 there is a record of past errors to size the interval from

known = data[data["target_change"].notna()].reset_index(drop=True)
# the 127 months that have a next month to compare with. reset_index renumbers the rows from 0
latest = data.iloc[-1]
# the newest month, which has inputs but no answer yet


def tree_model():
    # makes a fresh, untrained tree model with fixed settings
    return HistGradientBoostingRegressor(max_iter=200, learning_rate=0.05, max_depth=3, min_samples_leaf=5, random_state=0)
    # 200 small trees, each taking a small step, at most 3 splits deep, at least 5 months in a leaf, and a fixed seed so runs repeat


print("\nPHASE 3. CAN ANYTHING BEAT 'NEXT MONTH EQUALS THIS MONTH'\n")
# a heading in the output

rows = []
# an empty list, one item per forecast
for position in range(len(known)):
    # walks the months in time order
    month = known.loc[position, "month"]
    # the month the forecast is made in
    if month < WARM_UP_START:
        # too early, not enough history to learn from
        continue
        # skips to the next month
    past = known.iloc[:position]
    # every month before this one. The model never sees this month's answer or anything after it
    now = known.iloc[[position]]
    # this month's inputs, kept as a one row table
    line = LinearRegression().fit(past[LAGS], past["target_change"])
    # the pass through model, refitted on everything known so far
    trees = tree_model().fit(past[EXTRA], past["target_change"])
    # the tree model, refitted on the same months
    rows.append({
        # one record per forecast
        "month": month,
        # the month the forecast was made in
        "rate_now": known.loc[position, "ea_existing"],
        # the saver's rate that month
        "actual_change": known.loc[position, "target_change"],
        # what the rate really did the month after
        "line_change": float(line.predict(now[LAGS])[0]),
        # the change the pass through model predicted
        "trees_change": float(trees.predict(now[EXTRA])[0]),
        # the change the tree model predicted
    })
    # end of the record
walk = pd.DataFrame(rows)
# the walk forward record as a table

walk["naive_error"] = walk["actual_change"].abs()
# the naive forecast says no change, so its miss is the size of the actual change
walk["line_error"] = (walk["actual_change"] - walk["line_change"]).abs()
# the size of the pass through model's miss
walk["trees_error"] = (walk["actual_change"] - walk["trees_change"]).abs()
# the size of the tree model's miss

half_widths = []
# an empty list, the half width of the interval for each forecast
for position in range(len(walk)):
    # walks the forecasts in time order
    earlier = walk["line_error"].iloc[:position]
    # the misses of every earlier forecast, the only ones known at the time
    half_widths.append(float(np.quantile(earlier, 0.8)) if len(earlier) >= 24 else np.nan)
    # the size that 80% of the earlier misses stayed inside, once there are at least 24 of them to judge from
walk["half_width"] = half_widths
# the interval is the forecast plus and minus this number
walk["inside"] = walk["line_error"] <= walk["half_width"]
# true when the actual change landed inside the interval

test = walk[walk["month"] >= TEST_START]
# the forecasts that are scored
naive_mae = test["naive_error"].mean()
# the average miss of doing nothing, in points
line_mae = test["line_error"].mean()
# the average miss of the pass through model
trees_mae = test["trees_error"].mean()
# the average miss of the tree model
coverage = test["inside"].mean()
# the share of scored months where the actual change fell inside the interval

print("One month ahead, walk forward:", len(test), "forecasts from", test["month"].min().date(), "to", test["month"].max().date())
# how many forecasts were scored and over what period
print(pd.DataFrame({
    # a small table of the three forecasts
    "forecast": ["naive, no change", "pass through model", "gradient boosting"],
    # the three names
    "average_miss_points": [naive_mae, line_mae, trees_mae],
    # the average miss in points
    "pounds_per_10k": [naive_mae * 100, line_mae * 100, trees_mae * 100],
    # the same in pounds a year on £10,000, one point is £100
    "against_naive_pct": [0.0, (line_mae / naive_mae - 1) * 100, (trees_mae / naive_mae - 1) * 100],
    # how much smaller the miss is than the naive one, negative is better
}).round(4).to_string(index=False))
# finding 6, the headline table
print("\nmonths where the pass through model was closer than naive:", int((test["line_error"] < test["naive_error"]).sum()), "of", len(test))
# a count that does not depend on a few large months
print("\nAverage miss by year")
# a label for the table below
print(test.assign(year=test["month"].dt.year).groupby("year")[["naive_error", "line_error", "trees_error"]].mean().round(4).to_string())
# the same three misses year by year, which shows where the models help and where they do not
print("\n80% interval: plus or minus", round(float(test["half_width"].mean()), 4), "points on average, and the actual change fell inside it in", round(coverage * 100, 1), "% of scored months")
# the interval and how often it held, measured only on months the interval had not seen

print("\nTwelve months ahead, the pass through model rolled forward under three Bank Rate paths")
# a heading for the second test
HORIZON = 12
# how many months ahead
long_rows = []
# an empty list, one item per starting month
for position in range(len(known)):
    # walks the months in time order
    month = known.loc[position, "month"]
    # the month the forecast is made in
    target_month = month + pd.DateOffset(months=HORIZON)
    # the month being forecast, a year later
    actual = data.loc[data["month"] == target_month, "ea_existing"]
    # the saver's rate in that later month, if the data reaches that far
    if month < TEST_START or actual.empty:
        # too early to score, or the answer is not known yet
        continue
        # skips to the next month
    past = known.iloc[:position]
    # every month before this one
    line = LinearRegression().fit(past[LAGS], past["target_change"])
    # the pass through model as it would have been fitted at the time
    recent = [known.loc[position, name] for name in LAGS]
    # the last six Bank Rate changes known that month, newest first
    rate_now = known.loc[position, "ea_existing"]
    # the saver's rate that month
    future_months = [month + pd.DateOffset(months=step) for step in range(1, HORIZON)]
    # the eleven months that follow
    actual_changes = [bank_rate[future] - bank_rate[future - pd.DateOffset(months=1)] for future in future_months]
    # what Bank Rate really did in each of them, known only with hindsight
    record = {"month": month, "actual": float(actual.iloc[0]), "naive": rate_now}
    # starts the record with the answer and the naive forecast, which is the rate that month
    record["model_hold"] = project_easy_access(rate_now, recent, [0.0] * (HORIZON - 1), line.intercept_, list(line.coef_), HORIZON)[-1]
    # the model if Bank Rate is assumed not to move. [-1] takes the last item, the rate in month 12
    record["model_actual"] = project_easy_access(rate_now, recent, actual_changes, line.intercept_, list(line.coef_), HORIZON)[-1]
    # the model given the true Bank Rate path, which tests the model alone and not the Bank Rate guess
    record["bank_rate_now"] = bank_rate[month]
    # Bank Rate when the forecast was made
    record["bank_rate_actual"] = bank_rate[target_month]
    # Bank Rate a year later
    if month in forward_curve.index and month in spot_1m.index:
        # the market path needs an OIS curve for that month. Every month has one today, and the check stays in case a fresh download ever lacks one
        expected = [bank_rate[month] + forward_curve.loc[month, step] - spot_1m[month] for step in range(1, HORIZON + 1)]
        # the Bank Rate the market expected in each of the next 12 months: today's Bank Rate plus the move the forward curve shows
        market_changes = [expected[0] - bank_rate[month]] + [expected[step] - expected[step - 1] for step in range(1, HORIZON - 1)]
        # the same path written as month by month changes, eleven of them
        record["model_market"] = project_easy_access(rate_now, recent, market_changes, line.intercept_, list(line.coef_), HORIZON)[-1]
        # the model given the path the market expected at the time, which is all a saver could have known
        record["bank_rate_market"] = expected[-1]
        # where the market expected Bank Rate to be a year later
    long_rows.append(record)
    # keeps the record
long_test = pd.DataFrame(long_rows)
# the twelve month record as a table

long_scores = {name: float((long_test["actual"] - long_test[name]).abs().mean()) for name in ["naive", "model_hold", "model_market", "model_actual"]}
# the average miss of each forecast, in points. pandas leaves out any month with no market path when it averages
print(len(long_test), "forecasts from", long_test["month"].min().date(), "to", long_test["month"].max().date())
# how many twelve month forecasts were scored
print(pd.DataFrame({
    # a small table of the four forecasts
    "forecast": ["naive, no change", "model, Bank Rate held", "model, market path", "model, true path"],
    # the four names
    "average_miss_points": [long_scores["naive"], long_scores["model_hold"], long_scores["model_market"], long_scores["model_actual"]],
    # the average miss in points
    "against_naive_pct": [0.0] + [(long_scores[name] / long_scores["naive"] - 1) * 100 for name in ["model_hold", "model_market", "model_actual"]],
    # how much smaller than the naive miss, negative is better
}).round(3).to_string(index=False))
# the twelve month table
bank_rate_no_change = float((long_test["bank_rate_actual"] - long_test["bank_rate_now"]).abs().mean())
# how wrong it was to assume Bank Rate would not move over a year
bank_rate_market = float((long_test["bank_rate_actual"] - long_test["bank_rate_market"]).abs().mean())
# how wrong the market's own forecast of Bank Rate was
print("\nBank Rate a year ahead: 'no change' missed by", round(bank_rate_no_change, 3), "points on average, the market path by", round(bank_rate_market, 3))
# shows whether the OIS curve is worth using

final = LinearRegression().fit(known[LAGS], known["target_change"])
# the pass through model fitted one last time, on all 127 months, for use from now on
weights = [float(weight) for weight in final.coef_]
# the six weights as plain Python numbers
intercept = float(final.intercept_)
# the small constant the model adds every month
recent = [float(latest[name]) for name in LAGS]
# the last six Bank Rate changes as of the newest month
rate_now = float(latest["ea_existing"])
# the newest existing easy access rate
half_width = float(np.quantile(walk["line_error"], 0.8))
# the interval for the next forecast, sized from every walk forward miss so far
next_month = project_easy_access(rate_now, recent, [], intercept, weights, months=1)[0]
# the forecast for the month after the newest one, which needs no assumption about the future

latest_curve_month = max(month for month in forward_curve.index if month <= latest["month"])
# the newest OIS curve dated no later than the newest savings month
expected = [bank_rate[latest_curve_month] + forward_curve.loc[latest_curve_month, step] - spot_1m[latest_curve_month] for step in range(1, 13)]
# the Bank Rate the market expects in each of the next 12 months
market_changes = [expected[0] - bank_rate[latest_curve_month]] + [expected[step] - expected[step - 1] for step in range(1, 11)]
# that path as eleven monthly changes
scenario_changes = {
    # four views of where Bank Rate goes next, each as eleven monthly changes
    "hold": [0.0] * 11,
    # Bank Rate does not move
    "market": [round(change, 4) for change in market_changes],
    # Bank Rate follows the path the OIS curve implies
    "cut_a_quarter_point_each_quarter": [0.0, 0.0, -0.25, 0.0, 0.0, -0.25, 0.0, 0.0, -0.25, 0.0, 0.0],
    # three cuts of 0.25, in months 3, 6 and 9
    "rise_a_quarter_point_each_quarter": [0.0, 0.0, 0.25, 0.0, 0.0, 0.25, 0.0, 0.0, 0.25, 0.0, 0.0],
    # three rises of 0.25, in months 3, 6 and 9
}
# end of the scenarios
scenarios = {}
# an empty dictionary, scenario name to its result
for name, changes in scenario_changes.items():
    # walks the four scenarios
    path = project_easy_access(rate_now, recent, changes, intercept, weights, months=12)
    # the saver's rate in each of the next 12 months under that scenario
    scenarios[name] = {"bank_rate_changes": changes, "path": path, "rate_in_12_months": path[-1], "interest_on_10k": round(sum(path) / 12 * 100, 2)}
    # the path, where it ends, and the interest on £10,000 over the year, which is the average rate times 100

print("\nFrom", latest["month"].date(), "with existing easy access at", rate_now, "%")
# a heading for the forward looking part
print("next month:", round(next_month, 3), "% plus or minus", round(half_width, 3))
# the one month forecast and its 80% interval
for name, result in scenarios.items():
    # walks the four scenarios
    print("in 12 months if", name + ":", result["rate_in_12_months"], "%, interest on £10,000 over the year £" + str(result["interest_on_10k"]))
    # where the saver's rate ends and what the year pays

Path("serving").mkdir(exist_ok=True)
# makes the serving folder, which holds the small files the API reads
Path("serving/forecast.json").write_text(json.dumps({
    # everything the API needs about the forecast, written as JSON
    "model": {"name": "pass through model, six monthly lags of Bank Rate changes", "intercept": round(intercept, 6), "weights": [round(weight, 6) for weight in weights], "trained_on_months": len(known), "first_month": str(known["month"].min().date()), "last_month": str(known["month"].max().date())},
    # the model itself: a constant and six weights, enough for the API to run it without any model library
    "accuracy": {
        # how well it did when tested
        "one_month": {"forecasts": len(test), "naive_miss": round(naive_mae, 4), "model_miss": round(line_mae, 4), "trees_miss": round(trees_mae, 4), "interval_half_width": round(half_width, 4), "interval_coverage": round(float(coverage), 4)},
        # the one month test
        "twelve_months": {"forecasts": len(long_test), "naive_miss": round(long_scores["naive"], 4), "model_hold_miss": round(long_scores["model_hold"], 4), "model_market_miss": round(long_scores["model_market"], 4), "model_true_path_miss": round(long_scores["model_actual"], 4)},
        # the twelve month test
    },
    # end of the accuracy block
    "latest": {"month": str(latest["month"].date()), "ea_existing": rate_now, "recent_bank_rate_changes": recent},
    # the starting point of every projection
    "next_month": {"forecast": round(next_month, 4), "low": round(next_month - half_width, 4), "high": round(next_month + half_width, 4)},
    # the one month forecast with its interval
    "scenarios": scenarios,
    # the four twelve month paths
}, indent=2, allow_nan=False) + "\n", encoding="utf-8")
# indent=2 spreads the JSON over lines so a person can read it. allow_nan=False stops with an error if any number is missing, which a web API cannot send

chart_data = walk[walk["month"] >= TEST_START].copy()
# the scored forecasts, copied so new columns can be added without touching walk
chart_data["target_month"] = chart_data["month"] + pd.DateOffset(months=1)
# the month each forecast was about
chart_data["actual_rate"] = chart_data["rate_now"] + chart_data["actual_change"]
# what the saver's rate turned out to be
chart_data["naive_rate"] = chart_data["rate_now"]
# what naive said it would be
chart_data["model_rate"] = chart_data["rate_now"] + chart_data["line_change"]
# what the pass through model said it would be
chart_data[["target_month", "actual_rate", "naive_rate", "model_rate", "half_width", "naive_error", "line_error"]].to_csv("data/forecast_walkforward.csv", index=False)
# saves the record for chart_forecast.py. It goes in data/, which git ignores, because it can always be rebuilt
long_test.to_csv("data/forecast_twelve_months.csv", index=False)
# saves the twelve month record too
print("\nsaved serving/forecast.json, data/forecast_walkforward.csv and data/forecast_twelve_months.csv")
# confirms what was written
