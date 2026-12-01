import os
# operating system functions, used to change folder
from pathlib import Path
# builds file and folder paths

import duckdb
# the database library

from savings_maths import fix_or_wait
# the decision function, the same one the API uses

os.chdir(Path(__file__).parent)
# move into the folder this script lives in, so data/ is found wherever the script is run from
con = duckdb.connect("data/warehouse.duckdb", read_only=True)
# opens the warehouse without the right to change it

print("\nPHASE 4. FIX NOW OR WAIT, TESTED ON EVERY MONTH SINCE 2011\n")
# a heading in the output
print("The test: a saver has £10,000 and can fix for a year today, or sit in a new easy access account for 3 or 6 months and fix then.")
# what is being compared
print("Each choice is scored on the interest it earned over the same first 12 months.\n")
# how it is scored

print("Finding 7: how often waiting won")
# a label for the table below
print(con.sql("""
    SELECT
        '3 months' AS wait,
        -- the length of the wait
        count(wait_minus_fix_3m) AS months_tested,
        -- months where the result is known, count skips the empty ones
        count(*) FILTER (WHERE wait_minus_fix_3m > 0) AS months_waiting_won,
        -- months where waiting earned more than fixing
        round(100.0 * count(*) FILTER (WHERE wait_minus_fix_3m > 0) / count(wait_minus_fix_3m), 1) AS pct_waiting_won,
        -- the same as a share. 100.0 has a decimal point so the division keeps its decimals
        round(avg(wait_minus_fix_3m), 1) AS average_pounds,
        -- waiting minus fixing on average, in pounds on £10,000
        round(min(wait_minus_fix_3m)) AS worst_pounds,
        -- the month waiting did worst
        round(max(wait_minus_fix_3m)) AS best_pounds
        -- the month waiting did best
    FROM mart.fix_or_wait
    -- the backtest table built by build_marts.py
    UNION ALL
    -- stacks the 6 month result under the 3 month one
    SELECT
        '6 months',
        -- the length of the wait
        count(wait_6m_pounds),
        -- months where the result is known
        count(*) FILTER (WHERE wait_6m_pounds > fix_now_pounds),
        -- months where waiting earned more than fixing
        round(100.0 * count(*) FILTER (WHERE wait_6m_pounds > fix_now_pounds) / count(wait_6m_pounds), 1),
        -- the same as a share
        round(avg(wait_6m_pounds - fix_now_pounds), 1),
        -- waiting minus fixing on average
        round(min(wait_6m_pounds - fix_now_pounds)),
        -- the worst month
        round(max(wait_6m_pounds - fix_now_pounds))
        -- the best month
    FROM mart.fix_or_wait
    -- the same table
""").df().to_string(index=False))
# the headline of phase 4

print("\nThe years in which waiting 3 months won")
# a label for the table below
print(con.sql("""
    SELECT
        year(month) AS year,
        -- the year the saver was deciding in
        count(*) AS months_waiting_won,
        -- how many months of that year waiting came out ahead
        round(avg(wait_minus_fix_3m), 1) AS average_gain_pounds
        -- by how much, on average, in pounds on £10,000
    FROM mart.fix_or_wait
    -- the backtest table
    WHERE wait_minus_fix_3m > 0
    -- only the months waiting won
    GROUP BY year
    -- one row per year
    ORDER BY year
    -- oldest first
""").df().to_string(index=False))
# shows that waiting only pays when rates are rising fast

print("\nDid the market see those months coming? The rule: wait only when the bond rate the OIS curve implies is above the rate waiting needs")
# a label for the table below
print(con.sql("""
    SELECT
        market_says_wait_3m AS market_said_wait,
        -- true for months the rule said wait, false for months it said fix
        count(*) AS months,
        -- how many months fell on each side
        count(*) FILTER (WHERE wait_minus_fix_3m > 0) AS months_waiting_won,
        -- in how many of them waiting really did win
        round(avg(wait_minus_fix_3m), 1) AS average_wait_minus_fix
        -- what waiting earned against fixing in those months, on average
    FROM mart.fix_or_wait
    -- the backtest table
    WHERE wait_minus_fix_3m IS NOT NULL AND market_says_wait_3m IS NOT NULL
    -- months with both a known result and a market view
    GROUP BY market_says_wait_3m
    -- one row for each answer the rule gave
    ORDER BY market_says_wait_3m
    -- false first
""").df().to_string(index=False))
# if the rule works, waiting should win mostly in the months it said wait

print("\nThe rule against always fixing")
# a label for the table below
print(con.sql("""
    SELECT
        count(*) AS months,
        -- months with a known result and a market view
        round(avg(CASE WHEN market_says_wait_3m THEN wait_minus_fix_3m ELSE 0 END), 2) AS rule_minus_always_fix,
        -- following the rule earns the waiting result when it says wait and the fixing result otherwise, so its edge over always fixing is this average
        round(avg(wait_minus_fix_3m), 2) AS always_wait_minus_always_fix
        -- always waiting against always fixing, for comparison
    FROM mart.fix_or_wait
    -- the backtest table
    WHERE wait_minus_fix_3m IS NOT NULL AND market_says_wait_3m IS NOT NULL
    -- the same months as above
""").df().to_string(index=False))
# the value of the rule in pounds on £10,000 per decision

print("\nHow well the OIS curve predicted the bond rate")
# a label for the table below
print(con.sql("""
    SELECT
        '3 months ahead' AS horizon,
        -- how far ahead
        count(*) AS months,
        -- how many predictions
        round(avg(abs(bond_in_3m - bond_now)), 3) AS no_change_miss,
        -- the average miss of assuming the bond rate stays where it is, in points
        round(avg(abs(bond_in_3m - market_bond_3m)), 3) AS market_miss
        -- the average miss of the rate the OIS curve implied
    FROM mart.fix_or_wait
    -- the backtest table
    WHERE bond_in_3m IS NOT NULL AND market_bond_3m IS NOT NULL
    -- months with both the outcome and a market view
    UNION ALL
    -- stacks the 6 month result underneath
    SELECT '6 months ahead', count(*), round(avg(abs(bond_in_6m - bond_now)), 3), round(avg(abs(bond_in_6m - market_bond_6m)), 3)
    -- the same four columns for 6 months ahead
    FROM mart.fix_or_wait
    -- the same table
    WHERE bond_in_6m IS NOT NULL AND market_bond_6m IS NOT NULL
    -- months with both the outcome and a market view
""").df().to_string(index=False))
# the market path is a little better than no change, not a lot

today = con.sql("""
    SELECT month, CAST(bond_now AS DOUBLE), CAST(easy_now AS DOUBLE), CAST(market_bond_3m AS DOUBLE), CAST(market_bond_6m AS DOUBLE)
    -- the month and four rates as plain decimal numbers
    FROM mart.fix_or_wait
    -- the backtest table
    WHERE market_bond_3m IS NOT NULL
    -- months with a market view
    ORDER BY month DESC
    -- newest first
    LIMIT 1
    -- only the newest
""").fetchone()
# fetchone gives the single row as a tuple of five values
month, bond_now, easy_now, market_bond_3m, market_bond_6m = today
# unpacks the tuple into five named variables

past_changes = {}
# an empty dictionary, wait length to the list of moves the bond rate has made over a wait that long
for wait_months in (3, 6):
    # the two wait lengths
    past_changes[wait_months] = [row[0] for row in con.sql(f"""
        SELECT change FROM (
        -- the inner query works out the change, the outer one drops the empty rows
            SELECT CAST(bond_1y - LAG(bond_1y, {wait_months}) OVER (ORDER BY month) AS DOUBLE) AS change
            -- the bond rate minus the bond rate that many months earlier. The f before the quotes lets Python put the number in
            FROM mart.savings_monthly
            -- the monthly table, where the bond rate goes back to 1996
        )
        -- end of the inner query
        WHERE change IS NOT NULL
        -- the first few months have nothing to look back at
    """).fetchall()]
    # fetchall gives a list of one item tuples, row[0] takes the number out of each
con.close()
# everything needed is in Python now, so the warehouse can be closed

print("\nThe decision in", month, "on £10,000: bond", bond_now, "%, new easy access", easy_now, "%")
# a heading for the forward looking part
for wait_months, market_bond in ((3, market_bond_3m), (6, market_bond_6m)):
    # the two wait lengths, each with the bond rate the market implies for it
    answer = fix_or_wait(10000, bond_now, easy_now, wait_months, past_changes[wait_months], expected_change=market_bond - bond_now)
    # the full answer from savings_maths.py, using every past move of that length since 1996
    print("\nwait", wait_months, "months:", answer["verdict"].upper())
    # the verdict in capitals
    for key in ("breakeven_bond_rate", "rise_needed", "market_implied_bond_rate", "interest_if_fixing_now", "interest_if_waiting_at_implied_rate", "chance_waiting_wins", "average_gain", "gain_p10", "gain_p90"):
        # the numbers behind the verdict, in reading order
        print("   ", key, "=", answer[key])
        # one line per number
