"""Phase 4. Fix now or wait, tested on every month since 2011.

It prints finding 7 from mart.fix_or_wait. That is how often waiting 3 or 6
months before fixing for a year beat fixing straight away, whether the OIS
curve picked those months out in advance and how well it predicted the bond
rate.

It ends with the decision for the latest month, worked out by
savings_maths.fix_or_wait, which is the same function the API calls.
"""

import os
from pathlib import Path

import duckdb

from savings_maths import fix_or_wait

os.chdir(Path(__file__).parent)
con = duckdb.connect("data/warehouse.duckdb", read_only=True)

print("\nPHASE 4. FIX NOW OR WAIT, TESTED ON EVERY MONTH SINCE 2011\n")
print(
    "The test: a saver has £10,000 and can fix for a year today, or sit in a new "
    "easy access account for 3 or 6 months and fix then."
)
print(
    "Each choice is scored on the interest it earned over the same first 12 months.\n"
)

print("Finding 7: how often waiting won")
print(con.sql("""
    SELECT
        '3 months' AS wait,
        count(wait_minus_fix_3m) AS months_tested,
        count(*) FILTER (WHERE wait_minus_fix_3m > 0) AS months_waiting_won,
        round(
            100.0 * count(*) FILTER (WHERE wait_minus_fix_3m > 0)
            / count(wait_minus_fix_3m),
            1
        ) AS pct_waiting_won,
        round(avg(wait_minus_fix_3m), 1) AS average_pounds,
        round(min(wait_minus_fix_3m)) AS worst_pounds,
        round(max(wait_minus_fix_3m)) AS best_pounds
    FROM mart.fix_or_wait
    UNION ALL
    SELECT
        '6 months',
        count(wait_6m_pounds),
        count(*) FILTER (WHERE wait_6m_pounds > fix_now_pounds),
        round(
            100.0 * count(*) FILTER (WHERE wait_6m_pounds > fix_now_pounds)
            / count(wait_6m_pounds),
            1
        ),
        round(avg(wait_6m_pounds - fix_now_pounds), 1),
        round(min(wait_6m_pounds - fix_now_pounds)),
        round(max(wait_6m_pounds - fix_now_pounds))
    FROM mart.fix_or_wait
""").df().to_string(index=False))

print("\nThe years in which waiting 3 months won")
print(con.sql("""
    SELECT
        year(month) AS year,
        count(*) AS months_waiting_won,
        round(avg(wait_minus_fix_3m), 1) AS average_gain_pounds
    FROM mart.fix_or_wait
    WHERE wait_minus_fix_3m > 0
    GROUP BY year
    ORDER BY year
""").df().to_string(index=False))

print(
    "\nDid the market see those months coming? The rule: wait only when the bond rate "
    "the OIS curve implies is above the rate waiting needs"
)
print(con.sql("""
    SELECT
        market_says_wait_3m AS market_said_wait,
        count(*) AS months,
        count(*) FILTER (WHERE wait_minus_fix_3m > 0) AS months_waiting_won,
        round(avg(wait_minus_fix_3m), 1) AS average_wait_minus_fix
    FROM mart.fix_or_wait
    WHERE wait_minus_fix_3m IS NOT NULL AND market_says_wait_3m IS NOT NULL
    GROUP BY market_says_wait_3m
    ORDER BY market_says_wait_3m
""").df().to_string(index=False))

print("\nThe rule against always fixing")
print(con.sql("""
    SELECT
        count(*) AS months,
        -- In a month where the rule says fix, it earns exactly what fixing
        -- earns, so that month adds 0 to the difference.
        round(avg(CASE WHEN market_says_wait_3m THEN wait_minus_fix_3m ELSE 0 END), 2)
            AS rule_minus_always_fix,
        round(avg(wait_minus_fix_3m), 2) AS always_wait_minus_always_fix
    FROM mart.fix_or_wait
    WHERE wait_minus_fix_3m IS NOT NULL AND market_says_wait_3m IS NOT NULL
""").df().to_string(index=False))

print("\nHow well the OIS curve predicted the bond rate")
print(con.sql("""
    SELECT
        '3 months ahead' AS horizon,
        count(*) AS months,
        round(avg(abs(bond_in_3m - bond_now)), 3) AS no_change_miss,
        round(avg(abs(bond_in_3m - market_bond_3m)), 3) AS market_miss
    FROM mart.fix_or_wait
    WHERE bond_in_3m IS NOT NULL AND market_bond_3m IS NOT NULL
    UNION ALL
    SELECT
        '6 months ahead',
        count(*),
        round(avg(abs(bond_in_6m - bond_now)), 3),
        round(avg(abs(bond_in_6m - market_bond_6m)), 3)
    FROM mart.fix_or_wait
    WHERE bond_in_6m IS NOT NULL AND market_bond_6m IS NOT NULL
""").df().to_string(index=False))

# The latest month with a market view, as plain floats for the maths module.
today = con.sql("""
    SELECT
        month,
        CAST(bond_now AS DOUBLE),
        CAST(easy_now AS DOUBLE),
        CAST(market_bond_3m AS DOUBLE),
        CAST(market_bond_6m AS DOUBLE)
    FROM mart.fix_or_wait
    WHERE market_bond_3m IS NOT NULL
    ORDER BY month DESC
    LIMIT 1
""").fetchone()
month, bond_now, easy_now, market_bond_3m, market_bond_6m = today

# Every change the bond rate has made over 3 and over 6 months. This is the
# history the simulation draws from.
past_changes = {}
for wait_months in (3, 6):
    past_changes[wait_months] = [row[0] for row in con.sql(f"""
        SELECT change FROM (
            SELECT
                CAST(
                    bond_1y - LAG(bond_1y, {wait_months}) OVER (ORDER BY month)
                    AS DOUBLE
                ) AS change
            FROM mart.savings_monthly
        )
        WHERE change IS NOT NULL
    """).fetchall()]
con.close()

print(
    f"\nThe decision in {month} on £10,000: bond {bond_now} %, "
    f"new easy access {easy_now} %"
)
for wait_months, market_bond in ((3, market_bond_3m), (6, market_bond_6m)):
    answer = fix_or_wait(
        10000,
        bond_now,
        easy_now,
        wait_months,
        past_changes[wait_months],
        expected_change=market_bond - bond_now,
    )
    print("\nwait", wait_months, "months:", answer["verdict"].upper())
    for key in (
        "breakeven_bond_rate",
        "rise_needed",
        "market_implied_bond_rate",
        "interest_if_fixing_now",
        "interest_if_waiting_at_implied_rate",
        "chance_waiting_wins",
        "average_gain",
        "gain_p10",
        "gain_p90",
    ):
        print("   ", key, "=", answer[key])
