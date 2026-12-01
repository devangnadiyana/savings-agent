"""Builds the mart tables that every finding reads.

It reads the staging tables and writes seven tables to the mart schema.

    mart.savings_monthly       one row per month with every source joined in
    mart.bank_rate_changes     one row for every day Bank Rate changed
    mart.pass_through          how far each rate has moved since November 2021
    mart.pass_through_summary  pass through by product over three phases
    mart.model_features        the inputs and the target for the forecast
    mart.fix_or_wait           fixing now against waiting, by month since 2011
    mart.households            the NMG survey with labels and band midpoints

Run it after load_series.py, load_ois.py and load_survey.py.
"""

import os
from pathlib import Path

import duckdb

os.chdir(Path(__file__).parent)
con = duckdb.connect("data/warehouse.duckdb")
con.execute("CREATE SCHEMA IF NOT EXISTS mart")

# One row per month, with names you can read in place of the series codes.
con.execute("""
    CREATE OR REPLACE TABLE mart.savings_monthly AS
    WITH month_end AS (
        -- Bank Rate on the last published day of each month. Pass through is
        -- measured from month end to month end. A monthly average would mix two
        -- rates in any month where the rate changed.
        SELECT
            date_trunc('month', obs_date)::DATE AS month,
            arg_max(value, obs_date) AS bank_rate_end
        FROM staging.boe_series
        WHERE series_code = 'IUDBEDR'
        GROUP BY month
    ),
    ois AS (
        -- A few maturities of the OIS spot curve, one column each.
        SELECT
            month,
            max(rate) FILTER (WHERE maturity_months = 3) AS ois_3m,
            max(rate) FILTER (WHERE maturity_months = 6) AS ois_6m,
            max(rate) FILTER (WHERE maturity_months = 12) AS ois_12m,
            max(rate) FILTER (WHERE maturity_months = 15) AS ois_15m,
            max(rate) FILTER (WHERE maturity_months = 18) AS ois_18m
        FROM staging.ois_curve
        WHERE kind = 'spot'
        GROUP BY month
    )
    SELECT
        r.month,
        e.bank_rate_end,
        r.IUMABEDR AS bank_rate_avg,
        r.CFMZ6IQ AS ea_existing,
        r.IUMB6VJ AS ea_new,
        r.IUMWTFA AS bond_1y,
        r.CFMZ6IW AS td_existing,
        r.CFMZ6IH AS td_new,
        r.IUMB6VL AS isa_variable,
        c.cpi_annual_rate AS inflation,
        i.cpi_index,
        CAST(o.ois_12m AS DECIMAL(9, 4)) AS ois_12m,
        -- The 12 month rate the market expects k months from now, worked out
        -- from two spot rates as (spot(k + 12) * (k + 12) - spot(k) * k) / 12.
        -- This treats a spot rate as a simple average over its term.
        CAST((o.ois_15m * 15 - o.ois_3m * 3) / 12 AS DECIMAL(9, 4)) AS ois_12m_in_3m,
        CAST((o.ois_18m * 18 - o.ois_6m * 6) / 12 AS DECIMAL(9, 4)) AS ois_12m_in_6m
    FROM mart.monthly_rates AS r
    LEFT JOIN month_end AS e USING (month)
    LEFT JOIN staging.cpi AS c USING (month)
    LEFT JOIN staging.cpi_index AS i USING (month)
    LEFT JOIN ois AS o USING (month)
    ORDER BY r.month
""")
print(con.sql("""
    SELECT
        count(*) AS n_months,
        count(ea_existing) AS with_ea_existing,
        count(ois_12m) AS with_ois,
        count(cpi_index) AS with_cpi_index
    FROM mart.savings_monthly
"""))

# Every day Bank Rate changed, found by comparing each day with the day before.
con.execute("""
    CREATE OR REPLACE TABLE mart.bank_rate_changes AS
    SELECT
        obs_date,
        previous_rate AS old_rate,
        value AS new_rate,
        value - previous_rate AS change,
        CASE WHEN value > previous_rate THEN 'rise' ELSE 'cut' END AS direction
    FROM (
        SELECT
            obs_date,
            value,
            LAG(value) OVER (ORDER BY obs_date) AS previous_rate
        FROM staging.boe_series
        WHERE series_code = 'IUDBEDR'
    )
    WHERE value <> previous_rate
    ORDER BY obs_date
""")
print(con.sql("""
    SELECT
        count(*) AS changes_since_2016,
        count(*) FILTER (WHERE direction = 'rise') AS rises,
        count(*) FILTER (WHERE direction = 'cut') AS cuts
    FROM mart.bank_rate_changes
    WHERE obs_date >= '2016-01-01'
"""))

# How far each rate has moved since November 2021, which is the last full month
# before the first rise. NULLIF leaves the percentage empty in that first month,
# where Bank Rate hasn't moved yet and we'd be dividing by zero.
con.execute("""
    CREATE OR REPLACE TABLE mart.pass_through AS
    SELECT
        month,
        bank_rate_end,
        ea_existing,
        ea_new,
        bond_1y,
        bank_rate_end - FIRST_VALUE(bank_rate_end) OVER w AS bank_rate_move,
        ea_existing - FIRST_VALUE(ea_existing) OVER w AS ea_existing_move,
        ea_new - FIRST_VALUE(ea_new) OVER w AS ea_new_move,
        bond_1y - FIRST_VALUE(bond_1y) OVER w AS bond_1y_move,
        round(
            100 * (ea_existing - FIRST_VALUE(ea_existing) OVER w)
            / NULLIF(bank_rate_end - FIRST_VALUE(bank_rate_end) OVER w, 0),
            1
        ) AS ea_existing_pct
    FROM mart.savings_monthly
    WHERE month >= '2021-11-01' AND ea_existing IS NOT NULL
    WINDOW w AS (ORDER BY month)
    ORDER BY month
""")
print(con.sql("""
    SELECT count(*) AS n_months, min(month) AS first_month, max(month) AS last_month
    FROM mart.pass_through
"""))

# Pass through by product over three phases. UNPIVOT turns the rate columns into
# one row per month and product, so one query covers all six products.
con.execute("""
    CREATE OR REPLACE TABLE mart.pass_through_summary AS
    WITH long AS (
        UNPIVOT (
            SELECT
                month, ea_existing, ea_new, isa_variable, td_existing, td_new, bond_1y
            FROM mart.savings_monthly
        )
        ON ea_existing, ea_new, isa_variable, td_existing, td_new, bond_1y
        INTO NAME product VALUE rate
    ),
    phases AS (
        -- Every phase starts and ends on a month with no Bank Rate change, so
        -- no monthly number in the comparison mixes two rates.
        SELECT * FROM (VALUES
            (
                '1 rises, to the first full month at 5.25',
                DATE '2021-11-01',
                DATE '2023-09-01'
            ),
            (
                '2 rises, to the last full month at 5.25',
                DATE '2021-11-01',
                DATE '2024-07-01'
            ),
            (
                '3 cuts, to the latest month',
                DATE '2024-07-01',
                (
                    SELECT max(month)
                    FROM mart.savings_monthly
                    WHERE ea_existing IS NOT NULL
                )
            )
        ) AS t(phase, start_month, end_month)
    )
    SELECT
        p.phase,
        p.start_month,
        p.end_month,
        s.product,
        b1.bank_rate_end - b0.bank_rate_end AS bank_rate_move,
        e.rate - s.rate AS product_move,
        round(100 * (e.rate - s.rate) / (b1.bank_rate_end - b0.bank_rate_end), 1)
            AS pass_through_pct,
        -- The part of the Bank Rate move that didn't reach the product, in
        -- pounds a year on £10,000. One percentage point is £100.
        round(((b1.bank_rate_end - b0.bank_rate_end) - (e.rate - s.rate)) * 100)
            AS pounds_not_passed_per_10k
    FROM phases AS p
    -- s and e are the same product at the start month and the end month. b0 and
    -- b1 are Bank Rate at those two months.
    JOIN long AS s ON s.month = p.start_month
    JOIN long AS e ON e.month = p.end_month AND e.product = s.product
    JOIN mart.savings_monthly AS b0 ON b0.month = p.start_month
    JOIN mart.savings_monthly AS b1 ON b1.month = p.end_month
    ORDER BY p.phase, pass_through_pct
""")
print(con.sql("""
    SELECT
        count(*) AS n_rows,
        count(DISTINCT phase) AS phases,
        count(DISTINCT product) AS products
    FROM mart.pass_through_summary
"""))

# The inputs and the target for the forecast, one row per month. Every input is
# known by the end of its own month and only the two target columns look ahead.
# The lags are worked out over all months before the WHERE runs, so the first
# month we keep still has its full history behind it.
con.execute("""
    CREATE OR REPLACE TABLE mart.model_features AS
    SELECT * FROM (
        SELECT
            month,
            ea_existing,
            bank_rate_end,
            -- br_change_k is the change in Bank Rate k months ago.
            bank_rate_end - LAG(bank_rate_end, 1) OVER w AS br_change_0,
            LAG(bank_rate_end, 1) OVER w - LAG(bank_rate_end, 2) OVER w AS br_change_1,
            LAG(bank_rate_end, 2) OVER w - LAG(bank_rate_end, 3) OVER w AS br_change_2,
            LAG(bank_rate_end, 3) OVER w - LAG(bank_rate_end, 4) OVER w AS br_change_3,
            LAG(bank_rate_end, 4) OVER w - LAG(bank_rate_end, 5) OVER w AS br_change_4,
            LAG(bank_rate_end, 5) OVER w - LAG(bank_rate_end, 6) OVER w AS br_change_5,
            ea_existing - LAG(ea_existing) OVER w AS ea_change_0,
            ea_new,
            bond_1y,
            bank_rate_end - ea_existing AS gap_to_bank_rate,
            ea_new - ea_existing AS gap_to_new,
            -- The targets are next month's rate and its change from this month.
            LEAD(ea_existing) OVER w AS target_level,
            LEAD(ea_existing) OVER w - ea_existing AS target_change
        FROM mart.savings_monthly
        WINDOW w AS (ORDER BY month)
    )
    WHERE ea_existing IS NOT NULL
    ORDER BY month
""")
print(con.sql("""
    SELECT
        count(*) AS n_months,
        count(target_change) AS with_target,
        count(br_change_5) AS with_all_lags
    FROM mart.model_features
"""))

# The backtest table for fix or wait, in pounds of interest on £10,000. Both
# choices are scored over the same first 12 months. Fixing earns the bond rate
# the whole way. Waiting k months earns the easy access rate for k months and
# then the bond rate on offer at that point for the rest.
con.execute("""
    CREATE OR REPLACE TABLE mart.fix_or_wait AS
    SELECT
        *,
        bond_now * 100 AS fix_now_pounds,
        (easy_while_waiting_3m * 3 / 12 + bond_in_3m * 9 / 12) * 100 AS wait_3m_pounds,
        (easy_while_waiting_6m * 6 / 12 + bond_in_6m * 6 / 12) * 100 AS wait_6m_pounds,
        market_bond_3m > breakeven_3m AS market_says_wait_3m,
        market_bond_6m > breakeven_6m AS market_says_wait_6m,
        (easy_while_waiting_3m * 3 / 12 + bond_in_3m * 9 / 12) * 100 - bond_now * 100
            AS wait_minus_fix_3m
    FROM (
        SELECT
            month,
            bond_1y AS bond_now,
            ea_new AS easy_now,
            LEAD(bond_1y, 3) OVER w AS bond_in_3m,
            LEAD(bond_1y, 6) OVER w AS bond_in_6m,
            avg(ea_new) OVER (ORDER BY month ROWS BETWEEN 1 FOLLOWING AND 3 FOLLOWING)
                AS easy_while_waiting_3m,
            avg(ea_new) OVER (ORDER BY month ROWS BETWEEN 1 FOLLOWING AND 6 FOLLOWING)
                AS easy_while_waiting_6m,
            -- The bond rate you need to find after waiting k months to match
            -- fixing now. It is bond + (bond - easy) * k / (12 - k).
            bond_1y + (bond_1y - ea_new) * 3 / 9 AS breakeven_3m,
            bond_1y + (bond_1y - ea_new) * 6 / 6 AS breakeven_6m,
            -- The bond rate the market points to after the wait. It is today's
            -- rate plus the move the OIS curve expects in the 12 month rate.
            bond_1y + (ois_12m_in_3m - ois_12m) AS market_bond_3m,
            bond_1y + (ois_12m_in_6m - ois_12m) AS market_bond_6m
        FROM mart.savings_monthly
        WINDOW w AS (ORDER BY month)
    )
    WHERE bond_now IS NOT NULL AND easy_now IS NOT NULL
    ORDER BY month
""")
print(con.sql("""
    SELECT
        count(*) AS n_months,
        count(wait_3m_pounds) AS with_3m_result,
        count(market_says_wait_3m) AS with_market_view
    FROM mart.fix_or_wait
"""))

# The NMG survey with labels in place of codes, for the waves that asked the
# savings question. Labels start with a digit so they sort in band order.
# savings_midpoint is the middle of each band in pounds. The top band is
# £150,000 or more and has no upper end, so it gets £150,000. That makes the
# pound totals come out low.
con.execute("""
    CREATE OR REPLACE TABLE mart.households AS
    SELECT
        wave,
        wave_order,
        survey_month,
        weight,
        CASE age_group
            WHEN 1 THEN '18 to 24'
            WHEN 2 THEN '25 to 34'
            WHEN 3 THEN '35 to 44'
            WHEN 4 THEN '45 to 54'
            WHEN 5 THEN '55 to 64'
            WHEN 6 THEN '65 and over'
        END AS age_label,
        CASE tenure
            WHEN 1 THEN '1 mortgage'
            WHEN 2 THEN '2 owned outright'
            WHEN 3 THEN '3 rents, local authority'
            WHEN 4 THEN '4 rents, private'
            ELSE '5 other or not stated'
        END AS tenure_label,
        CASE
            WHEN savings_band = 1 THEN '1 none'
            WHEN savings_band BETWEEN 2 AND 3 THEN '2 under £1,000'
            WHEN savings_band BETWEEN 4 AND 7 THEN '3 £1,000 to £4,999'
            WHEN savings_band BETWEEN 8 AND 12 THEN '4 £5,000 to £9,999'
            WHEN savings_band BETWEEN 13 AND 17 THEN '5 £10,000 to £24,999'
            WHEN savings_band BETWEEN 18 AND 22 THEN '6 £25,000 to £49,999'
            WHEN savings_band BETWEEN 23 AND 24 THEN '7 £50,000 to £99,999'
            WHEN savings_band BETWEEN 25 AND 26 THEN '8 £100,000 or more'
            ELSE '9 not stated'
        END AS savings_label,
        CASE savings_band
            WHEN 1 THEN 0 WHEN 2 THEN 250 WHEN 3 THEN 750
            WHEN 4 THEN 1500 WHEN 5 THEN 2500 WHEN 6 THEN 3500 WHEN 7 THEN 4500
            WHEN 8 THEN 5500 WHEN 9 THEN 6500 WHEN 10 THEN 7500
            WHEN 11 THEN 8500 WHEN 12 THEN 9500
            WHEN 13 THEN 11250 WHEN 14 THEN 13750 WHEN 15 THEN 16250
            WHEN 16 THEN 18750 WHEN 17 THEN 22500
            WHEN 18 THEN 27500 WHEN 19 THEN 32500 WHEN 20 THEN 37500
            WHEN 21 THEN 42500 WHEN 22 THEN 47500
            WHEN 23 THEN 62500 WHEN 24 THEN 87500
            WHEN 25 THEN 125000 WHEN 26 THEN 150000
        END AS savings_midpoint,
        savings_band BETWEEN 1 AND 26 AS stated_savings,
        savings_band BETWEEN 13 AND 26 AS has_10k,
        savings_band BETWEEN 25 AND 26 AS has_100k
    FROM staging.nmg
    WHERE savings_band IS NOT NULL
    ORDER BY wave_order
""")
print(con.sql("""
    SELECT
        count(*) AS households,
        count(DISTINCT wave) AS waves,
        round(100 * avg(CASE WHEN stated_savings THEN 1 ELSE 0 END), 1)
            AS pct_stating_a_band
    FROM mart.households
"""))

print(con.sql("""
    SELECT table_schema, table_name
    FROM information_schema.tables
    WHERE table_catalog = current_database()
    ORDER BY table_schema, table_name
""").df().to_string(index=False))
con.close()
