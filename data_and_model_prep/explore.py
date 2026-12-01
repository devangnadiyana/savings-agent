import os
# operating system functions, used to change folder
from pathlib import Path
# builds file paths
import duckdb
# the database library

os.chdir(Path(__file__).parent)
# move into the folder this script lives in, so data/ is found wherever VS Code runs from
con = duckdb.connect("data/warehouse.duckdb")
# open the warehouse

print(con.sql("SELECT * FROM read_csv('data/raw/boe/series/IUDBEDR.csv') LIMIT 5"))
# Reads the Bank Rate file straight from disk and prints its first 5 rows. Nothing is saved to the database.
# Under each column name, DuckDB prints the type it guessed for that column.

print(con.sql("""SELECT count(*) AS n_rows, max("DATE") AS latest_date FROM read_csv('data/raw/boe/series/IUDBEDR.csv')"""))
# Counts every row in the file, and asks for the "largest" value in the DATE column.
# The triple quotes """ let this text contain both kinds of quote mark: "DATE" (a column name) and '...' (a file path).

print(con.sql("""SELECT max(strptime("DATE", '%d %b %Y')::DATE) AS latest_date FROM read_csv('data/raw/boe/series/IUDBEDR.csv')"""))
# strptime(text, pattern) reads text as a date using the pattern you give it: %d = day number, %b = short month name, %Y = 4-digit year.
# '%d %b %Y' matches "16 Oct 2026": day, space, month, space, year.
# ::DATE turns the result into a real date, so max() now compares dates, not letters.

print(con.sql("SELECT max(obs_date) AS latest_date FROM staging.boe_series WHERE series_code = 'IUDBEDR'"))
# the latest day with a daily Bank Rate value, read from the long table

print(con.sql("SELECT max(x) AS biggest FROM (VALUES ('9'), ('10')) AS t(x)"))
# made up, the bigger of 9 and 10 stored as text. Delete after question 3
print(con.sql("SELECT max(x) AS biggest FROM (VALUES (9), (10)) AS t(x)"))
# made up, the same two values stored as numbers. Delete after question 3

print(con.sql("""
    SELECT
    -- one row per series, with these six columns
        series_code,
        -- the name of each series
        count(*)        AS n_rows,
        -- how many rows that series has
        min(obs_date)   AS first_date,
        -- its earliest date
        max(obs_date)   AS last_date,
        -- its latest date
        min(value)      AS lowest,
        -- its lowest value
        max(value)      AS highest
        -- its highest value
    FROM staging.boe_series
    -- the 15 series table
    GROUP BY series_code
    -- one pile per series, so each pile becomes one row
    ORDER BY first_date
    -- the series that starts earliest comes first
"""))
# check 1: the profile of every series

print(con.sql("""
    PIVOT (
    -- turns the long table into one row per date, one column per series
        SELECT obs_date, series_code, value
        -- the three columns of boe_series
        FROM staging.boe_series
        -- the long table
        WHERE series_code IN ('IUMABEDR', 'IUMWTFA', 'CFMZ6IQ')
        -- only Bank Rate (monthly average), the 1 year bond, and existing easy access
          AND obs_date IN ('2015-11-30', '2015-12-31', '2016-01-31', '2016-02-29', '2026-07-31', '2026-08-31', '2026-09-30')
        -- only seven month ends, around the start of 2016 and the latest few
    )
    -- end of the inner query
    ON series_code
    -- each series code becomes its own column
    USING first(value)
    -- the number that goes in each cell
    ORDER BY obs_date
    -- oldest date first
"""))
# check 2: shows the NULLs where a series has no value

print(con.sql("""
    SELECT
    -- three numbers about the complete months
        count(*)   AS complete_months,
        -- how many months pass the filter below
        min(month) AS first_complete,
        -- the earliest of those months
        max(month) AS last_complete
        -- the latest of those months
    FROM mart.monthly_rates
    -- the wide table, 622 months, one column per series
    WHERE COLUMNS(*) IS NOT NULL
    -- keeps only months where every column is filled in
"""))
# check 3: the 128 complete months

print(con.sql("""
    SELECT
    -- one row per year
        year(month) AS year,
        -- the year each month belongs to
        round(avg(IUMWTFA - CFMZ6IQ) * 100) AS pounds_lost_per_10k
        -- average gap between the new 1 year bond and existing easy access, in pounds on £10,000
    FROM mart.monthly_rates
    -- the wide table
    WHERE month BETWEEN '2016-01-01' AND '2026-08-01'
    -- the 128 complete months
    GROUP BY year
    -- one pile per year
    ORDER BY year
    -- oldest year first
"""))
# finding 1: pounds lost per £10,000 a year against a new 1 year bond

lines = Path("data/raw/ons/cpi_annual_rate_D7G7.csv").read_text(encoding="utf-8").splitlines()
# reads the raw inflation file as text and splits it into a list of lines
print(len(lines))
# how many lines the file has
for line in lines[0:12] + lines[43:48] + lines[193:198] + lines[-3:]:
    # four slices: the notes at the top, where yearly turns quarterly, where quarterly turns monthly, and the last three lines
    print(line)
    # prints each of those lines

print(con.sql("""
    SELECT
    -- three numbers for the whole window
        count(*) AS months_checked,
        -- every month that passes the WHERE below
        count(*) FILTER (WHERE CFMZ6IQ - cpi_annual_rate < 0) AS months_losing,
        -- only the months where existing easy access paid less than inflation
        round(avg(CFMZ6IQ - cpi_annual_rate), 2) AS avg_real_return
        -- average of rate minus inflation, in percentage points
    FROM mart.monthly_rates_cpi
    -- the table with savings rates and inflation in the same row
    WHERE month BETWEEN '2016-01-01' AND '2026-08-01'
    -- the 128 complete months
"""))
# finding 2: how often savers lost to inflation

print(con.sql("""
    SELECT
    -- four columns, one row per year
        year(month) AS year,
        -- the year each month belongs to
        count(*) AS months,
        -- how many months that year has in the window, 12 except 2026
        count(*) FILTER (WHERE CFMZ6IQ - cpi_annual_rate < 0) AS months_losing,
        -- how many of them savers earned less than inflation
        round(avg(CFMZ6IQ - cpi_annual_rate) * 100) AS real_pounds_per_10k
        -- that year's average real return in pounds on £10,000, negative is a loss
    FROM mart.monthly_rates_cpi
    -- the table with savings rates and inflation in the same row
    WHERE month BETWEEN '2016-01-01' AND '2026-08-01'
    -- the 128 complete months
    GROUP BY year
    -- one row per year
    ORDER BY year
    -- oldest year first
"""))
print(con.sql("""
SELECT d, v, LAG(v) OVER (ORDER BY d) AS prev, v - LAG(v) OVER (ORDER BY d) AS change
FROM (VALUES ('2024-01-03'::DATE, 4.75), ('2024-01-01'::DATE, 5.0), ('2024-01-02'::DATE, 5.0)) AS t(d, v)
ORDER BY d
"""))
# each date and value, the value from the day before as prev, and today minus the day before as change
# VALUES builds a three row table called t, with columns d and v, typed in the wrong order on purpose
# prints the result oldest date first

print(con.sql("""
SELECT obs_date, prev AS old_rate, value AS new_rate, change
FROM (
    SELECT obs_date, value, LAG(value) OVER (ORDER BY obs_date) AS prev, value - LAG(value) OVER (ORDER BY obs_date) AS change
    FROM staging.boe_series
    WHERE series_code = 'IUDBEDR'
)
WHERE change <> 0 AND obs_date >= '2016-01-01'
ORDER BY obs_date
""").df().to_string())

# outer SELECT: the four columns you see, with the old and new rate either side of the change
# inner FROM ( opens the inner query, which runs first
# inner SELECT: every day's rate, the day before's, and the difference
# inner FROM: the long table
# inner WHERE: daily Bank Rate only, all of it back to 1975
# ) closes the inner query
# outer WHERE: keeps only days where the rate moved, from 2016 on
# ORDER BY: oldest first

print(con.sql("""
              SELECT count(*) AS change_days,
              count(*) FILTER (WHERE change > 0) AS rises,
              count(*) FILTER (WHERE change < 0) AS cuts,
              max(abs(change)) AS biggest_move
              
              FROM(
                  SELECT obs_date, value - LAG(value) OVER (ORDER BY obs_date) AS change
                  FROM staging.boe_series
                  WHERE series_code = 'IUDBEDR'
              )
              WHERE change <> 0 AND obs_date >= '2016-01-01'
              """))
## line 1: how many change days
# line 2: how many were rises
# line 3: how many were cuts
# line 4: the biggest move, ignoring the minus sign
# FROM ( opens the inner query
# inner SELECT: each day's change against the day before, using LAG
# inner FROM: the long table
# inner WHERE: daily Bank Rate only
# ) closes the inner query
# outer WHERE: change days from 2016 on, the same filter as T9

print(con.sql("""
    SELECT
        count(*) AS months,
        -- how many months the money was left for
        round(10000 * exp(sum(ln(1 + ea_existing / 1200)))) AS in_existing_easy_access,
        -- £10,000 with each month's interest added on. rate / 1200 is one month of interest as a fraction, ln turns multiplying into adding, sum adds the months, exp turns it back
        round(10000 * exp(sum(ln(1 + ea_new / 1200)))) AS in_new_easy_access,
        -- the same money always moved to the going rate on a new easy access account
        round(10000 * exp(sum(ln(1 + bond_1y / 1200)))) AS in_one_year_bonds,
        -- the same money earning the going 1 year bond rate each month, a stand in for a ladder of bonds
        round(10000 * arg_max(cpi_index, month) / (SELECT cpi_index FROM mart.savings_monthly WHERE month = '2015-12-01')) AS needed_to_match_prices
        -- what £10,000 has to have become to buy the same as it did. arg_max takes the price index of the latest month, the brackets fetch it for the month before the start
    FROM mart.savings_monthly
    -- the monthly table built by build_marts.py, so run that first
    WHERE month BETWEEN '2016-01-01' AND '2026-08-01'
    -- the 128 complete months
"""))
# finding 2b: what £10,000 left alone since January 2016 has become, against what prices have done

con.close()
# closes the database file, last line
