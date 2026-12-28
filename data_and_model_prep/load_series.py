"""Loads the Bank of England and ONS CSVs into the DuckDB warehouse. Rebuilt on every run.

    staging.boe_series      every series, long format
    staging.boe_monthly     one value per series per month
    mart.monthly_rates      one row per month, one column per series
    staging.cpi             CPI annual rate by month
    mart.monthly_rates_cpi  monthly_rates joined to CPI
    staging.cpi_index       CPI index by month, 2015 = 100
"""

import os
from pathlib import Path

import duckdb

os.chdir(Path(__file__).parent)

con = duckdb.connect("data/warehouse.duckdb")

con.execute("CREATE SCHEMA IF NOT EXISTS staging")

# Stack every series file into one long table. Each file names its value column after its
# series code, so rename on load and take the code from the file name.
con.execute("""
    CREATE OR REPLACE TABLE staging.boe_series AS
    SELECT
        parse_filename(filename, true) AS series_code,
        strptime(obs_date, '%d %b %Y')::DATE AS obs_date,
        CAST(value AS DECIMAL(9, 4)) AS value
    FROM read_csv(
        'data/raw/boe/series/*.csv',
        header = true,
        names = ['obs_date', 'value'],
        all_varchar = true,
        filename = true
    )
""")
print(con.sql("""
    SELECT count(*) AS n_rows, count(DISTINCT series_code) AS n_series
    FROM staging.boe_series
"""))

# One value per series per month: the mean of a daily series, the value of a monthly one.
con.execute("""
    CREATE OR REPLACE TABLE staging.boe_monthly AS
    SELECT
        series_code,
        date_trunc('month', obs_date)::DATE AS month,
        CAST(avg(value) AS DECIMAL(9, 4)) AS value
    FROM staging.boe_series
    GROUP BY series_code, month
""")
print(con.sql("SELECT count(*) AS n_rows FROM staging.boe_monthly"))

con.execute("CREATE SCHEMA IF NOT EXISTS mart")

# Wide table: one row per month, one column per series code.
con.execute("""
    CREATE OR REPLACE TABLE mart.monthly_rates AS
    PIVOT staging.boe_monthly
    ON series_code
    USING first(value)
    ORDER BY month
""")
print(con.sql("""
    SELECT count(*) AS n_months, min(month) AS first_month, max(month) AS last_month
    FROM mart.monthly_rates
"""))

# The ONS file mixes notes with yearly, quarterly and monthly rows; only monthly ones
# ('1989 JAN') are 8 characters long.
con.execute("""
    CREATE OR REPLACE TABLE staging.cpi AS
    SELECT
        strptime(period, '%Y %b')::DATE AS month,
        CAST(value AS DECIMAL(9, 4)) AS cpi_annual_rate
    FROM read_csv(
        'data/raw/ons/cpi_annual_rate_D7G7.csv',
        header = false,
        names = ['period', 'value'],
        all_varchar = true
    )
    WHERE length(period) = 8
""")
print(con.sql("""
    SELECT count(*) AS n_months, min(month) AS first_month, max(month) AS last_month
    FROM staging.cpi
"""))

# Join CPI to the rates; LEFT JOIN keeps months with no CPI figure yet.
con.execute("""
    CREATE OR REPLACE TABLE mart.monthly_rates_cpi AS
    SELECT *
    FROM mart.monthly_rates LEFT JOIN staging.cpi USING (month)
    ORDER BY month
""")
print(con.sql("""
    SELECT count(*) AS n_months, count(cpi_annual_rate) AS months_with_cpi
    FROM mart.monthly_rates_cpi
"""))

# CPI index level, for long-run comparisons. Same layout as the annual rate file.
con.execute("""
    CREATE OR REPLACE TABLE staging.cpi_index AS
    SELECT
        strptime(period, '%Y %b')::DATE AS month,
        CAST(value AS DECIMAL(9, 4)) AS cpi_index
    FROM read_csv(
        'data/raw/ons/cpi_index_D7BT.csv',
        header = false,
        names = ['period', 'value'],
        all_varchar = true
    )
    WHERE length(period) = 8
""")
print(con.sql("""
    SELECT count(*) AS n_months, min(month) AS first_month, max(month) AS last_month
    FROM staging.cpi_index
"""))
# List every table as a final check.
print(con.sql("""
    SELECT table_schema, table_name
    FROM information_schema.tables
    WHERE table_catalog = current_database()
    ORDER BY table_schema, table_name
"""))
con.close()
