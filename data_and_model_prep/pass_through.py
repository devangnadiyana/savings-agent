"""Phase 2. How much of a Bank Rate move reaches savers, and how fast.

It prints findings 3, 4 and 5.

    3 and 4  pass through by product, for the rises and for the cuts
    5        how late the move arrives, as the month by month path and as
             the weights of a six month lag model

It reads mart.bank_rate_changes, mart.pass_through_summary, mart.pass_through
and mart.model_features. It doesn't change anything in the warehouse.
"""

import os
from pathlib import Path

import duckdb
import pandas as pd
from sklearn.linear_model import LinearRegression

os.chdir(Path(__file__).parent)
con = duckdb.connect("data/warehouse.duckdb", read_only=True)

print("\nPHASE 2. HOW MUCH OF A BANK RATE MOVE REACHES SAVERS, AND HOW FAST\n")

print("The cycle: every Bank Rate change from the first rise in December 2021")
print(con.sql("""
    SELECT
        direction,
        count(*) AS changes,
        min(obs_date) AS first_change,
        max(obs_date) AS last_change,
        sum(change) AS total_move
    FROM mart.bank_rate_changes
    WHERE obs_date >= '2021-12-01'
    GROUP BY direction
    ORDER BY first_change
""").df().to_string(index=False))

print("\nFinding 3 and finding 4: pass through by product, rises against cuts")
print(con.sql("""
    SELECT
        phase,
        product,
        bank_rate_move,
        product_move,
        pass_through_pct,
        pounds_not_passed_per_10k
    FROM mart.pass_through_summary
    ORDER BY phase, pass_through_pct
""").df().to_string(index=False))

print("\nThe three key rates, rises next to cuts")
print(con.sql("""
    PIVOT (
        SELECT product, phase, pass_through_pct
        FROM mart.pass_through_summary
        WHERE product IN ('ea_existing', 'ea_new', 'bond_1y')
    )
    ON phase
    USING first(pass_through_pct)
    ORDER BY product
""").df().to_string(index=False))

print("\nFinding 5: how late. The first nine months of the rises")
print(con.sql("""
    SELECT
        month,
        bank_rate_end,
        ea_existing,
        bank_rate_move,
        ea_existing_move,
        ea_existing_pct
    FROM mart.pass_through
    WHERE month <= '2022-08-01'
    ORDER BY month
""").df().to_string(index=False))

print("\nThe first month existing easy access had risen by at least 0.10 points")
print(con.sql("""
    SELECT
        month AS first_month_up_a_tenth,
        date_diff('month', DATE '2021-12-01', month) AS months_after_first_rise,
        bank_rate_move AS bank_rate_had_risen_by,
        ea_existing_move AS saver_rate_had_risen_by
    FROM mart.pass_through
    WHERE ea_existing_move >= 0.10
    ORDER BY month
    LIMIT 1
""").df().to_string(index=False))

features = con.sql("""
    SELECT
        month,
        br_change_0, br_change_1, br_change_2, br_change_3, br_change_4, br_change_5,
        target_change
    FROM mart.model_features
    WHERE target_change IS NOT NULL
    ORDER BY month
""").df()
con.close()

# The lag model. Next month's change in the existing easy access rate is a
# weighted sum of the last six monthly changes in Bank Rate. Each weight is the
# share of a Bank Rate change that arrives that many months later, so the
# running total is the pass through so far.
lag_names = [f"br_change_{k}" for k in range(6)]
line = LinearRegression().fit(features[lag_names], features["target_change"])
weights = pd.DataFrame(
    {
        "months_after_the_change": [1, 2, 3, 4, 5, 6],
        "share_arriving_that_month": line.coef_,
    }
)
weights["share_arrived_so_far"] = weights["share_arriving_that_month"].cumsum()
print(
    "\nHow a Bank Rate change feeds through, month by month (weights fitted on",
    len(features),
    "months)",
)
print(weights.round(3).to_string(index=False))

# The same model with separate weights for rises and for cuts, to test if cuts
# get passed on more fully than rises. clip() zeroes out the other direction.
split = pd.DataFrame(index=features.index)
for name in lag_names:
    split[name + "_rise"] = features[name].clip(lower=0)
    split[name + "_cut"] = features[name].clip(upper=0)
two_sided = LinearRegression().fit(split, features["target_change"])
two_sided_weights = pd.Series(two_sided.coef_, index=split.columns)
rise_total = two_sided_weights[
    [name for name in split.columns if name.endswith("_rise")]
].sum()
cut_total = two_sided_weights[
    [name for name in split.columns if name.endswith("_cut")]
].sum()
print("\nRises against cuts, by the same method")
print(
    "months with a rise:",
    int((features["br_change_0"] > 0).sum()),
    " months with a cut:",
    int((features["br_change_0"] < 0).sum()),
)
print("pass through of a rise after six months:", round(float(rise_total), 3))
print("pass through of a cut after six months: ", round(float(cut_total), 3))
