import os
# operating system functions, used to change folder
from pathlib import Path
# builds file and folder paths

import duckdb
# the database library
import pandas as pd
# the table library
from sklearn.linear_model import LinearRegression
# fits a straight line relationship: a target as a weighted sum of inputs

os.chdir(Path(__file__).parent)
# move into the folder this script lives in, so data/ is found wherever the script is run from
con = duckdb.connect("data/warehouse.duckdb", read_only=True)
# opens the warehouse without the right to change it, this script only asks questions

print("\nPHASE 2. HOW MUCH OF A BANK RATE MOVE REACHES SAVERS, AND HOW FAST\n")
# a heading in the output

print("The cycle: every Bank Rate change from the first rise in December 2021")
# a label for the table below
print(con.sql("""
    SELECT
        direction,
        -- rise or cut
        count(*) AS changes,
        -- how many changes in that direction
        min(obs_date) AS first_change,
        -- the first of them
        max(obs_date) AS last_change,
        -- the last of them
        sum(change) AS total_move
        -- all the changes added up, in points
    FROM mart.bank_rate_changes
    -- the table of change days built by build_marts.py
    WHERE obs_date >= '2021-12-01'
    -- this cycle only
    GROUP BY direction
    -- one row for rises, one for cuts
    ORDER BY first_change
    -- rises first, they came first
""").df().to_string(index=False))
# 14 rises adding up to 5.15 points, then 6 cuts adding up to 1.50

print("\nFinding 3 and finding 4: pass through by product, rises against cuts")
# a label for the table below
print(con.sql("""
    SELECT
        phase,
        -- which window of the cycle
        product,
        -- which savings rate
        bank_rate_move,
        -- how far Bank Rate moved in the window
        product_move,
        -- how far the product moved
        pass_through_pct,
        -- the product's move as a share of the Bank Rate move
        pounds_not_passed_per_10k
        -- the part that did not arrive, in pounds a year on £10,000. In a cut this is negative, the saver kept that much
    FROM mart.pass_through_summary
    -- the summary table built by build_marts.py
    ORDER BY phase, pass_through_pct
    -- phase by phase, lowest pass through first
""").df().to_string(index=False))
# the main result of phase 2

print("\nThe three key rates, rises next to cuts")
# a label for the table below
print(con.sql("""
    PIVOT (
    -- turns the three phase rows for one product into three columns on one row
        SELECT product, phase, pass_through_pct FROM mart.pass_through_summary
        -- the three columns PIVOT needs
        WHERE product IN ('ea_existing', 'ea_new', 'bond_1y')
        -- the three rates the product is about
    )
    -- end of the inner query
    ON phase
    -- each phase becomes a column
    USING first(pass_through_pct)
    -- the number in each cell
    ORDER BY product
    -- alphabetical
""").df().to_string(index=False))
# rises and cuts side by side for the three key rates

print("\nFinding 5: how late. The first nine months of the rises")
# a label for the table below
print(con.sql("""
    SELECT
        month,
        -- the month
        bank_rate_end,
        -- Bank Rate at the end of the month
        ea_existing,
        -- what existing easy access savers earned
        bank_rate_move,
        -- how far Bank Rate had risen since November 2021
        ea_existing_move,
        -- how far the saver's rate had risen since November 2021
        ea_existing_pct
        -- the saver's rise as a share of the Bank Rate rise
    FROM mart.pass_through
    -- the month by month table built by build_marts.py
    WHERE month <= '2022-08-01'
    -- November 2021 to August 2022
    ORDER BY month
    -- oldest first
""").df().to_string(index=False))
# shows the saver's rate barely moving while Bank Rate rose

print("\nThe first month existing easy access had risen by at least 0.10 points")
# a label for the table below
print(con.sql("""
    SELECT
        month AS first_month_up_a_tenth,
        -- the first month that passes the filter below
        date_diff('month', DATE '2021-12-01', month) AS months_after_first_rise,
        -- whole months between December 2021, the month of the first rise, and that month
        bank_rate_move AS bank_rate_had_risen_by,
        -- how far Bank Rate had already moved by then
        ea_existing_move AS saver_rate_had_risen_by
        -- how far the saver's rate had moved by then
    FROM mart.pass_through
    -- the month by month table
    WHERE ea_existing_move >= 0.10
    -- months where the saver's rate was at least a tenth of a point above November 2021
    ORDER BY month
    -- oldest first
    LIMIT 1
    -- only the first such month
""").df().to_string(index=False))
# the lag in months

features = con.sql("""
    SELECT month, br_change_0, br_change_1, br_change_2, br_change_3, br_change_4, br_change_5, target_change
    -- the month, six months of Bank Rate changes, and next month's change in the existing easy access rate
    FROM mart.model_features
    -- the feature table built by build_marts.py
    WHERE target_change IS NOT NULL
    -- the latest month has no next month yet, so it is left out
    ORDER BY month
    -- oldest first
""").df()
# the 127 months since January 2016 as a pandas table
con.close()
# everything needed is in pandas now, so the warehouse can be closed

lag_names = ["br_change_0", "br_change_1", "br_change_2", "br_change_3", "br_change_4", "br_change_5"]
# the six input columns, newest change first
line = LinearRegression().fit(features[lag_names], features["target_change"])
# finds the six weights that best explain next month's change in the saver's rate from the last six Bank Rate changes
weights = pd.DataFrame({"months_after_the_change": [1, 2, 3, 4, 5, 6], "share_arriving_that_month": line.coef_})
# one row per weight. The first weight is the share of a Bank Rate change that shows up one month later
weights["share_arrived_so_far"] = weights["share_arriving_that_month"].cumsum()
# a running total of the weights
print("\nHow a Bank Rate change feeds through, month by month (weights fitted on", len(features), "months)")
# a label for the table below
print(weights.round(3).to_string(index=False))
# the six weights and their running total. The last running total is the pass through after six months

split = pd.DataFrame(index=features.index)
# an empty table with the same rows, to hold rises and cuts in separate columns
for name in lag_names:
    # walks the six Bank Rate change columns
    split[name + "_rise"] = features[name].clip(lower=0)
    # keeps the change when it is a rise and puts 0 when it is a cut
    split[name + "_cut"] = features[name].clip(upper=0)
    # keeps the change when it is a cut and puts 0 when it is a rise
two_sided = LinearRegression().fit(split, features["target_change"])
# the same fit, but now rises and cuts each get their own six weights
two_sided_weights = pd.Series(two_sided.coef_, index=split.columns)
# the twelve weights with their column names
rise_total = two_sided_weights[[name for name in split.columns if name.endswith("_rise")]].sum()
# the six rise weights added up: pass through of a rise after six months
cut_total = two_sided_weights[[name for name in split.columns if name.endswith("_cut")]].sum()
# the six cut weights added up: pass through of a cut after six months
print("\nRises against cuts, by the same method")
# a label for the lines below
print("months with a rise:", int((features["br_change_0"] > 0).sum()), " months with a cut:", int((features["br_change_0"] < 0).sum()))
# how many months the comparison rests on, which is not many
print("pass through of a rise after six months:", round(float(rise_total), 3))
# as a share, for example 0.40 means 40%
print("pass through of a cut after six months: ", round(float(cut_total), 3))
# the same for cuts. If banks passed cuts on more fully than rises, this number would be clearly larger
