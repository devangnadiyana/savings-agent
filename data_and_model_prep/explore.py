"""Checks the loaded data and prints the first two findings.

Finding 1 is what a saver lost each year by staying in an existing easy access
account when a new 1 year bond was on offer. Finding 2 is how often easy access
paid less than inflation, and what £10,000 left alone since January 2016 has
turned into.

Run it after load_series.py and build_marts.py.
"""

import os
from pathlib import Path

import duckdb

os.chdir(Path(__file__).parent)
con = duckdb.connect("data/warehouse.duckdb", read_only=True)

# Check 1. One row per series with its row count, first and last date and its
# lowest and highest value. A wrong date or a wild value shows up here first.
print(con.sql("""
    SELECT
        series_code,
        count(*)        AS n_rows,
        min(obs_date)   AS first_date,
        max(obs_date)   AS last_date,
        min(value)      AS lowest,
        max(value)      AS highest
    FROM staging.boe_series
    GROUP BY series_code
    ORDER BY first_date
"""))

# Check 2. The months where every series has a value. Everything after this uses
# only those months, which is January 2016 to August 2026.
print(con.sql("""
    SELECT
        count(*)   AS complete_months,
        min(month) AS first_complete,
        max(month) AS last_complete
    FROM mart.monthly_rates
    WHERE COLUMNS(*) IS NOT NULL
"""))

# Finding 1. The gap between the new 1 year bond (IUMWTFA) and existing easy
# access (CFMZ6IQ), averaged over each year. One percentage point on £10,000 is
# £100 a year, so the gap times 100 is the pounds lost.
print(con.sql("""
    SELECT
        year(month) AS year,
        round(avg(IUMWTFA - CFMZ6IQ) * 100) AS pounds_lost_per_10k
    FROM mart.monthly_rates
    WHERE month BETWEEN '2016-01-01' AND '2026-08-01'
    GROUP BY year
    ORDER BY year
"""))

# Finding 2. How many months existing easy access paid less than inflation.
print(con.sql("""
    SELECT
        count(*) AS months_checked,
        count(*) FILTER (WHERE CFMZ6IQ - cpi_annual_rate < 0) AS months_losing,
        round(avg(CFMZ6IQ - cpi_annual_rate), 2) AS avg_real_return
    FROM mart.monthly_rates_cpi
    WHERE month BETWEEN '2016-01-01' AND '2026-08-01'
"""))

# The same thing year by year, in pounds on £10,000. Negative is a loss.
print(con.sql("""
    SELECT
        year(month) AS year,
        count(*) AS months,
        count(*) FILTER (WHERE CFMZ6IQ - cpi_annual_rate < 0) AS months_losing,
        round(avg(CFMZ6IQ - cpi_annual_rate) * 100) AS real_pounds_per_10k
    FROM mart.monthly_rates_cpi
    WHERE month BETWEEN '2016-01-01' AND '2026-08-01'
    GROUP BY year
    ORDER BY year
"""))

# Every day Bank Rate changed since 2016. LAG fetches the rate from the day
# before, so the change is that day's rate minus the one before it.
print(con.sql("""
    SELECT obs_date, prev AS old_rate, value AS new_rate, change
    FROM (
        SELECT
            obs_date,
            value,
            LAG(value) OVER (ORDER BY obs_date) AS prev,
            value - LAG(value) OVER (ORDER BY obs_date) AS change
        FROM staging.boe_series
        WHERE series_code = 'IUDBEDR'
    )
    WHERE change <> 0 AND obs_date >= '2016-01-01'
    ORDER BY obs_date
""").df().to_string())

# The same change days counted up as rises, cuts and the biggest single move.
print(con.sql("""
    SELECT
        count(*) AS change_days,
        count(*) FILTER (WHERE change > 0) AS rises,
        count(*) FILTER (WHERE change < 0) AS cuts,
        max(abs(change)) AS biggest_move
    FROM (
        SELECT obs_date, value - LAG(value) OVER (ORDER BY obs_date) AS change
        FROM staging.boe_series
        WHERE series_code = 'IUDBEDR'
    )
    WHERE change <> 0 AND obs_date >= '2016-01-01'
"""))

# Finding 2b. What £10,000 left alone since January 2016 has turned into in each
# kind of account, next to what it needs to be to buy the same as it did then.
# Each month adds rate / 1200 of interest. Adding up the logs and taking exp is
# the same as multiplying every month's growth together.
print(con.sql("""
    SELECT
        count(*) AS months,
        round(10000 * exp(sum(ln(1 + ea_existing / 1200)))) AS in_existing_easy_access,
        round(10000 * exp(sum(ln(1 + ea_new / 1200)))) AS in_new_easy_access,
        round(10000 * exp(sum(ln(1 + bond_1y / 1200)))) AS in_one_year_bonds,
        round(
            10000 * arg_max(cpi_index, month)
            / (SELECT cpi_index FROM mart.savings_monthly WHERE month = '2015-12-01')
        ) AS needed_to_match_prices
    FROM mart.savings_monthly
    WHERE month BETWEEN '2016-01-01' AND '2026-08-01'
"""))

con.close()
