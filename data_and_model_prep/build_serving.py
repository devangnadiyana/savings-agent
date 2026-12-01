import datetime
# the standard library for dates, used to stamp when the files were built
import json
# turns Python dictionaries into JSON text
import os
# operating system functions, used to change folder
from decimal import Decimal
# the exact number type DuckDB uses for DECIMAL columns, which JSON cannot store as it is
from pathlib import Path
# builds file and folder paths

import duckdb
# the database library

os.chdir(Path(__file__).parent)
# move into the folder this script lives in, so data/ is found wherever the script is run from
con = duckdb.connect("data/warehouse.duckdb", read_only=True)
# opens the warehouse without the right to change it

# The API never opens the warehouse. This script is the only bridge between the two:
# it runs the queries once and saves the answers as small JSON files in serving/, and the API reads those.


def records(sql):
    # runs a query and gives back its rows as a list of dictionaries, column name to value
    result = con.sql(sql)
    # the query result
    return [dict(zip(result.columns, row)) for row in result.fetchall()]
    # zip pairs each column name with the value in that position, dict turns the pairs into a dictionary


def one(sql):
    # runs a query that gives exactly one row and gives back that row as a dictionary
    return records(sql)[0]
    # the first and only item of the list


def plain(value):
    # tells json how to write the two types it does not know
    if isinstance(value, Decimal):
        # an exact DuckDB number
        return float(value)
        # written as an ordinary number
    return str(value)
    # anything else, which here means a date, written as text such as 2026-08-01


def save(name, content):
    # writes one dictionary to serving/ as readable JSON
    Path("serving").mkdir(exist_ok=True)
    # makes the folder if it is missing
    Path("serving", name).write_text(json.dumps(content, indent=2, default=plain, allow_nan=False) + "\n", encoding="utf-8")
    # indent=2 spreads the JSON over lines, default=plain handles the exact numbers and the dates. allow_nan=False stops with an error if a result is not a real number, which a web API cannot send
    print("saved serving/" + name)
    # confirms what was written


save("latest.json", {
    # the newest rates, the starting point for every answer the API gives
    "built_on": datetime.date.today(),
    # the day this file was made
    "savings": one("""
        SELECT
            month,
            -- the newest month that has every rate the product compares
            bank_rate_end AS bank_rate,
            -- Bank Rate at the end of that month
            ea_existing,
            -- what existing easy access savers earned
            ea_new,
            -- what a new easy access account paid
            bond_1y,
            -- what a new 1 year bond paid
            inflation,
            -- prices against a year earlier, in %
            ea_new - ea_existing AS gap_to_new_easy_access,
            -- points lost by not moving to a new easy access account
            bond_1y - ea_existing AS gap_to_bond,
            -- points lost by not moving to a 1 year bond
            ea_existing - inflation AS real_return
            -- the saver's rate after inflation, in points
        FROM mart.savings_monthly
        -- the monthly table
        WHERE ea_existing IS NOT NULL AND ea_new IS NOT NULL AND bond_1y IS NOT NULL
        -- months where all three savings rates exist
        ORDER BY month DESC
        -- newest first
        LIMIT 1
        -- only the newest
    """),
    # end of the savings block
    "quoted": one("""
        SELECT month, bond_now AS bond_1y, easy_now AS ea_new, market_bond_3m, market_bond_6m
        -- the newest advertised rates, with the bond rate the market implies for 3 and 6 months ahead
        FROM mart.fix_or_wait
        -- the fix or wait table
        WHERE market_bond_3m IS NOT NULL
        -- months with a market view
        ORDER BY month DESC
        -- newest first
        LIMIT 1
        -- only the newest
    """),
    # advertised rates are published about a month before the rates savers actually earned, so this block can be a month ahead of the one above
})
# end of latest.json

save("findings.json", {
    # every finding from phases 1, 2 and 4, straight from the warehouse so no number is ever typed by hand
    "finding_1_cost_of_not_switching_by_year": records("""
        SELECT year(month) AS year, round(avg(bond_1y - ea_existing) * 100) AS pounds_lost_per_10k
        -- the average gap between a new 1 year bond and existing easy access, in pounds a year on £10,000
        FROM mart.savings_monthly
        -- the monthly table
        WHERE month BETWEEN '2016-01-01' AND '2026-08-01'
        -- the 128 complete months
        GROUP BY year
        -- one row per year
        ORDER BY year
        -- oldest first
    """),
    # the same query as finding 1 in explore.py, on the renamed columns
    "finding_2_losing_to_inflation": one("""
        SELECT
            count(*) AS months_checked,
            -- every month in the window
            count(*) FILTER (WHERE ea_existing - inflation < 0) AS months_losing,
            -- months the saver's rate was below inflation
            round(avg(ea_existing - inflation), 2) AS average_real_return
            -- the average of rate minus inflation, in points
        FROM mart.savings_monthly
        -- the monthly table
        WHERE month BETWEEN '2016-01-01' AND '2026-08-01'
        -- the 128 complete months
    """),
    # the same query as finding 2 in explore.py
    "finding_2b_what_10k_became": one("""
        SELECT
            count(*) AS months,
            -- how long the money was left
            round(10000 * exp(sum(ln(1 + ea_existing / 1200)))) AS in_existing_easy_access,
            -- £10,000 with every month's interest added on
            round(10000 * exp(sum(ln(1 + ea_new / 1200)))) AS in_new_easy_access,
            -- the same at the going new easy access rate
            round(10000 * exp(sum(ln(1 + bond_1y / 1200)))) AS in_one_year_bonds,
            -- the same at the going 1 year bond rate
            round(10000 * arg_max(cpi_index, month) / (SELECT cpi_index FROM mart.savings_monthly WHERE month = '2015-12-01')) AS needed_to_match_prices
            -- what £10,000 needed to become to buy the same
        FROM mart.savings_monthly
        -- the monthly table
        WHERE month BETWEEN '2016-01-01' AND '2026-08-01'
        -- the 128 complete months
    """),
    # the same query as finding 2b in explore.py
    "finding_3_and_4_pass_through": records("""
        SELECT phase, product, bank_rate_move, product_move, pass_through_pct, pounds_not_passed_per_10k
        -- the whole summary table
        FROM mart.pass_through_summary
        -- built by build_marts.py
        ORDER BY phase, pass_through_pct
        -- phase by phase, lowest pass through first
    """),
    # rises and cuts for six savings rates
    "finding_5_how_late": one("""
        SELECT month AS first_month_up_a_tenth, date_diff('month', DATE '2021-12-01', month) AS months_after_first_rise, bank_rate_move AS bank_rate_had_risen_by
        -- the first month the saver's rate was a tenth of a point up, how long that took, and how far Bank Rate had gone by then
        FROM mart.pass_through
        -- the month by month table
        WHERE ea_existing_move >= 0.10
        -- months at least a tenth of a point above November 2021
        ORDER BY month
        -- oldest first
        LIMIT 1
        -- only the first
    """),
    # the lag
    "finding_7_fix_or_wait": one("""
        SELECT
            count(wait_minus_fix_3m) AS months_tested,
            -- months with a known result
            count(*) FILTER (WHERE wait_minus_fix_3m > 0) AS months_waiting_won,
            -- months waiting 3 months earned more than fixing
            round(avg(wait_minus_fix_3m), 1) AS average_wait_minus_fix,
            -- waiting minus fixing on average, pounds on £10,000
            count(*) FILTER (WHERE market_says_wait_3m AND wait_minus_fix_3m IS NOT NULL) AS months_market_said_wait,
            -- months the market rule said wait
            count(*) FILTER (WHERE market_says_wait_3m AND wait_minus_fix_3m > 0) AS of_which_waiting_won
            -- and in how many of those waiting did win
        FROM mart.fix_or_wait
        -- the backtest table
    """),
    # the backtest in five numbers
    "bank_rate_changes_since_2016": records("""
        SELECT obs_date, old_rate, new_rate, change, direction
        -- every change day
        FROM mart.bank_rate_changes
        -- built by build_marts.py
        WHERE obs_date >= '2016-01-01'
        -- since 2016
        ORDER BY obs_date
        -- oldest first
    """),
    # the 25 change days
})
# end of findings.json

quoted = one("SELECT month, bond_now, easy_now, market_bond_3m, market_bond_6m FROM mart.fix_or_wait WHERE market_bond_3m IS NOT NULL ORDER BY month DESC LIMIT 1")
# the newest month with advertised rates and a market view, the starting point for fix or wait
past_changes = {}
# an empty dictionary, wait length to the list of past moves in the bond rate
for wait_months in (3, 6):
    # the two wait lengths the product offers
    past_changes[str(wait_months)] = [row["change"] for row in records(f"""
        SELECT change FROM (
        -- the inner query works out the change, the outer one drops the empty rows
            SELECT CAST(bond_1y - LAG(bond_1y, {wait_months}) OVER (ORDER BY month) AS DOUBLE) AS change
            -- the bond rate minus the bond rate that many months earlier
            FROM mart.savings_monthly
            -- the monthly table, where the bond rate goes back to 1996
        )
        -- end of the inner query
        WHERE change IS NOT NULL
        -- the first few months have nothing to look back at
    """)]
    # JSON keys must be text, so the wait length is stored as "3" and "6"
save("decision_inputs.json", {"month": quoted["month"], "bond_now": quoted["bond_now"], "easy_now": quoted["easy_now"], "market_bond": {"3": quoted["market_bond_3m"], "6": quoted["market_bond_6m"]}, "past_bond_changes": past_changes})
# everything the fix or wait calculation needs, so the API can run it without the warehouse

latest_wave = "wave_order = (SELECT max(wave_order) FROM mart.households)"
# a piece of SQL used in three queries below: the filter that keeps only the newest survey wave
save("customers.json", {
    # who holds the cash, from the household survey
    "wave": one(f"SELECT wave, survey_month, count(*) AS households FROM mart.households WHERE {latest_wave} GROUP BY wave, survey_month"),
    # which wave the numbers are from and how many households answered
    "by_savings_band": records(f"""
        SELECT
            savings_label AS cash_savings,
            -- the band
            round(100 * sum(weight) / sum(sum(weight)) OVER (), 1) AS pct_of_households,
            -- the band's share of households
            round(100 * sum(weight * savings_midpoint) / sum(sum(weight * savings_midpoint)) OVER (), 1) AS pct_of_all_cash
            -- the band's share of all the pounds
        FROM mart.households
        -- the survey with labels
        WHERE {latest_wave}
        -- the newest wave
        GROUP BY savings_label
        -- one row per band
        ORDER BY savings_label
        -- smallest first
    """),
    # the distribution
    "by_age": records(f"""
        SELECT
            age_label AS age,
            -- the age group
            round(100 * sum(weight) / sum(sum(weight)) OVER (), 1) AS pct_of_households,
            -- the group's share of households
            round(100 * sum(weight) FILTER (WHERE has_10k) / sum(weight) FILTER (WHERE stated_savings), 1) AS pct_10k_or_more,
            -- the share of the group holding £10,000 or more
            round(100 * sum(weight * savings_midpoint) / sum(sum(weight * savings_midpoint)) OVER (), 1) AS pct_of_all_cash
            -- the group's share of all the pounds
        FROM mart.households
        -- the survey with labels
        WHERE {latest_wave}
        -- the newest wave
        GROUP BY age_label
        -- one row per age group
        ORDER BY age_label
        -- youngest first
    """),
    # by age
    "by_tenure": records(f"""
        SELECT
            tenure_label AS tenure,
            -- housing tenure
            round(100 * sum(weight) / sum(sum(weight)) OVER (), 1) AS pct_of_households,
            -- the group's share of households
            round(100 * sum(weight) FILTER (WHERE has_10k) / sum(weight) FILTER (WHERE stated_savings), 1) AS pct_10k_or_more,
            -- the share of the group holding £10,000 or more
            round(100 * sum(weight * savings_midpoint) / sum(sum(weight * savings_midpoint)) OVER (), 1) AS pct_of_all_cash
            -- the group's share of all the pounds
        FROM mart.households
        -- the survey with labels
        WHERE {latest_wave}
        -- the newest wave
        GROUP BY tenure_label
        -- one row per tenure
        HAVING sum(weight) > 0
        -- drops the group with no stated tenure, which the survey gives a weight of 0
        ORDER BY tenure_label
        -- in codebook order
    """),
    # by tenure
    "trend": records("""
        SELECT
            wave,
            -- the survey wave
            round(100 * sum(weight) FILTER (WHERE has_10k) / sum(weight) FILTER (WHERE stated_savings), 1) AS pct_10k_or_more,
            -- the share holding £10,000 or more
            round(100 * sum(weight) FILTER (WHERE has_100k) / sum(weight) FILTER (WHERE stated_savings), 1) AS pct_100k_or_more
            -- the share holding £100,000 or more
        FROM mart.households
        -- the survey with labels
        GROUP BY wave, wave_order
        -- one row per wave
        ORDER BY wave_order
        -- oldest first
    """),
    # the two headline shares in every wave
    "cash_isa_market": records("SELECT tax_year, accounts_subscribed_thousands, amount_subscribed_m, market_value_m FROM staging.isa_cash ORDER BY tax_year"),
    # the HMRC cash ISA table, every tax year
})
# end of customers.json

con.close()
# closes the warehouse, always the last line
