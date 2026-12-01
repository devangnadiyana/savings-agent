"""Writes the JSON files the API reads.

The API never opens the warehouse. This runs the queries once and saves the
answers as four small files in serving/. The fifth one, forecast.json, is
written by forecast.py.

    latest.json           the newest rates and the gaps between them
    findings.json         findings 1 to 5 and 7, and Bank Rate changes since 2016
    decision_inputs.json  what the fix or wait decision needs
    customers.json        finding 8, who holds the cash
"""

import datetime
import json
import os
from decimal import Decimal
from pathlib import Path

import duckdb

os.chdir(Path(__file__).parent)
con = duckdb.connect("data/warehouse.duckdb", read_only=True)


def records(sql):
    """Runs a query and returns its rows as a list of dictionaries."""
    result = con.sql(sql)
    return [dict(zip(result.columns, row)) for row in result.fetchall()]


def one(sql):
    """Runs a query that gives one row and returns that row as a dictionary."""
    return records(sql)[0]


def plain(value):
    """Turns a value json can't write into one it can.

    A Decimal becomes a float and a date becomes text.
    """
    if isinstance(value, Decimal):
        return float(value)
    return str(value)


def save(name, content):
    """Writes content to serving/name as JSON.

    allow_nan=False turns a NaN in the results into an error at build time, and
    not invalid JSON for the API to serve.
    """
    Path("serving").mkdir(exist_ok=True)
    Path("serving", name).write_text(
        json.dumps(content, indent=2, default=plain, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    print("saved serving/" + name)


# Two "latest" months. Rates earned on existing balances come out later than
# advertised rates, so each block uses the newest month it has.
save(
    "latest.json",
    {
        "built_on": datetime.date.today(),
        "savings": one("""
            SELECT
                month,
                bank_rate_end AS bank_rate,
                ea_existing,
                ea_new,
                bond_1y,
                inflation,
                ea_new - ea_existing AS gap_to_new_easy_access,
                bond_1y - ea_existing AS gap_to_bond,
                ea_existing - inflation AS real_return
            FROM mart.savings_monthly
            WHERE ea_existing IS NOT NULL AND ea_new IS NOT NULL AND bond_1y IS NOT NULL
            ORDER BY month DESC
            LIMIT 1
        """),
        "quoted": one("""
            SELECT
                month,
                bond_now AS bond_1y,
                easy_now AS ea_new,
                market_bond_3m,
                market_bond_6m
            FROM mart.fix_or_wait
            WHERE market_bond_3m IS NOT NULL
            ORDER BY month DESC
            LIMIT 1
        """),
    },
)

save(
    "findings.json",
    {
        "finding_1_cost_of_not_switching_by_year": records("""
            SELECT
                year(month) AS year,
                round(avg(bond_1y - ea_existing) * 100) AS pounds_lost_per_10k
            FROM mart.savings_monthly
            WHERE month BETWEEN '2016-01-01' AND '2026-08-01'
            GROUP BY year
            ORDER BY year
        """),
        "finding_2_losing_to_inflation": one("""
            SELECT
                count(*) AS months_checked,
                count(*) FILTER (WHERE ea_existing - inflation < 0) AS months_losing,
                round(avg(ea_existing - inflation), 2) AS average_real_return
            FROM mart.savings_monthly
            WHERE month BETWEEN '2016-01-01' AND '2026-08-01'
        """),
        "finding_2b_what_10k_became": one("""
            SELECT
                count(*) AS months,
                -- exp(sum(ln(x))) multiplies all the x together, which is
                -- £10,000 compounded monthly.
                round(10000 * exp(sum(ln(1 + ea_existing / 1200))))
                    AS in_existing_easy_access,
                round(10000 * exp(sum(ln(1 + ea_new / 1200))))
                    AS in_new_easy_access,
                round(10000 * exp(sum(ln(1 + bond_1y / 1200))))
                    AS in_one_year_bonds,
                round(
                    10000 * arg_max(cpi_index, month) / (
                        SELECT cpi_index
                        FROM mart.savings_monthly
                        WHERE month = '2015-12-01'
                    )
                ) AS needed_to_match_prices
            FROM mart.savings_monthly
            WHERE month BETWEEN '2016-01-01' AND '2026-08-01'
        """),
        "finding_3_and_4_pass_through": records("""
            SELECT
                phase,
                product,
                bank_rate_move,
                product_move,
                pass_through_pct,
                pounds_not_passed_per_10k
            FROM mart.pass_through_summary
            ORDER BY phase, pass_through_pct
        """),
        "finding_5_how_late": one("""
            SELECT
                month AS first_month_up_a_tenth,
                date_diff('month', DATE '2021-12-01', month) AS months_after_first_rise,
                bank_rate_move AS bank_rate_had_risen_by
            FROM mart.pass_through
            WHERE ea_existing_move >= 0.10
            ORDER BY month
            LIMIT 1
        """),
        "finding_7_fix_or_wait": one("""
            SELECT
                count(wait_minus_fix_3m) AS months_tested,
                count(*) FILTER (WHERE wait_minus_fix_3m > 0) AS months_waiting_won,
                round(avg(wait_minus_fix_3m), 1) AS average_wait_minus_fix,
                count(*) FILTER (
                    WHERE market_says_wait_3m AND wait_minus_fix_3m IS NOT NULL
                ) AS months_market_said_wait,
                count(*) FILTER (WHERE market_says_wait_3m AND wait_minus_fix_3m > 0)
                    AS of_which_waiting_won
            FROM mart.fix_or_wait
        """),
        "bank_rate_changes_since_2016": records("""
            SELECT obs_date, old_rate, new_rate, change, direction
            FROM mart.bank_rate_changes
            WHERE obs_date >= '2016-01-01'
            ORDER BY obs_date
        """),
    },
)

# Everything the API needs for the fix or wait decision. That's the latest
# quoted rates, the bond rates the market points to and every past 3 and 6 month
# change in the bond rate for the simulation to draw from.
quoted = one("""
    SELECT month, bond_now, easy_now, market_bond_3m, market_bond_6m
    FROM mart.fix_or_wait
    WHERE market_bond_3m IS NOT NULL
    ORDER BY month DESC
    LIMIT 1
""")
past_changes = {}
for wait_months in (3, 6):
    past_changes[str(wait_months)] = [row["change"] for row in records(f"""
        SELECT change FROM (
            SELECT
                CAST(
                    bond_1y - LAG(bond_1y, {wait_months}) OVER (ORDER BY month)
                    AS DOUBLE
                ) AS change
            FROM mart.savings_monthly
        )
        WHERE change IS NOT NULL
    """)]
save(
    "decision_inputs.json",
    {
        "month": quoted["month"],
        "bond_now": quoted["bond_now"],
        "easy_now": quoted["easy_now"],
        "market_bond": {"3": quoted["market_bond_3m"], "6": quoted["market_bond_6m"]},
        "past_bond_changes": past_changes,
    },
)

# The filter for the newest survey wave, shared by the queries below.
latest_wave = "wave_order = (SELECT max(wave_order) FROM mart.households)"
save(
    "customers.json",
    {
        "wave": one(f"""
            SELECT wave, survey_month, count(*) AS households
            FROM mart.households
            WHERE {latest_wave}
            GROUP BY wave, survey_month
        """),
        "by_savings_band": records(f"""
            SELECT
                savings_label AS cash_savings,
                round(100 * sum(weight) / sum(sum(weight)) OVER (), 1)
                    AS pct_of_households,
                round(
                    100 * sum(weight * savings_midpoint)
                    / sum(sum(weight * savings_midpoint)) OVER (),
                    1
                ) AS pct_of_all_cash
            FROM mart.households
            WHERE {latest_wave}
            GROUP BY savings_label
            ORDER BY savings_label
        """),
        "by_age": records(f"""
            SELECT
                age_label AS age,
                round(100 * sum(weight) / sum(sum(weight)) OVER (), 1)
                    AS pct_of_households,
                round(
                    100 * sum(weight) FILTER (WHERE has_10k)
                    / sum(weight) FILTER (WHERE stated_savings),
                    1
                ) AS pct_10k_or_more,
                round(
                    100 * sum(weight * savings_midpoint)
                    / sum(sum(weight * savings_midpoint)) OVER (),
                    1
                ) AS pct_of_all_cash
            FROM mart.households
            WHERE {latest_wave}
            GROUP BY age_label
            ORDER BY age_label
        """),
        "by_tenure": records(f"""
            SELECT
                tenure_label AS tenure,
                round(100 * sum(weight) / sum(sum(weight)) OVER (), 1)
                    AS pct_of_households,
                round(
                    100 * sum(weight) FILTER (WHERE has_10k)
                    / sum(weight) FILTER (WHERE stated_savings),
                    1
                ) AS pct_10k_or_more,
                round(
                    100 * sum(weight * savings_midpoint)
                    / sum(sum(weight * savings_midpoint)) OVER (),
                    1
                ) AS pct_of_all_cash
            FROM mart.households
            WHERE {latest_wave}
            GROUP BY tenure_label
            -- A group where every weight is zero would divide zero by zero, so
            -- those are left out.
            HAVING sum(weight) > 0
            ORDER BY tenure_label
        """),
        "trend": records("""
            SELECT
                wave,
                round(
                    100 * sum(weight) FILTER (WHERE has_10k)
                    / sum(weight) FILTER (WHERE stated_savings),
                    1
                ) AS pct_10k_or_more,
                round(
                    100 * sum(weight) FILTER (WHERE has_100k)
                    / sum(weight) FILTER (WHERE stated_savings),
                    1
                ) AS pct_100k_or_more
            FROM mart.households
            GROUP BY wave, wave_order
            ORDER BY wave_order
        """),
        "cash_isa_market": records("""
            SELECT
                tax_year,
                accounts_subscribed_thousands,
                amount_subscribed_m,
                market_value_m
            FROM staging.isa_cash
            ORDER BY tax_year
        """),
    },
)

con.close()
