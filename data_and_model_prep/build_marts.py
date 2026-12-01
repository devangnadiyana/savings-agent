import os
# operating system functions, used to change folder
from pathlib import Path
# builds file and folder paths

import duckdb
# the database library

os.chdir(Path(__file__).parent)
# move into the folder this script lives in, so data/ is found wherever the script is run from
con = duckdb.connect("data/warehouse.duckdb")
# opens the warehouse. The three load scripts must have run first, this script only reads what they built
con.execute("CREATE SCHEMA IF NOT EXISTS mart")
# makes sure the mart schema exists

con.execute("""
    CREATE OR REPLACE TABLE mart.savings_monthly AS
    -- the one table every later question reads: one row per month, plain column names, every source joined in
    WITH month_end AS (
    -- WITH names a small query so the main query below can use it like a table
        SELECT
            date_trunc('month', obs_date)::DATE AS month,
            -- the 1st of the month each day belongs to
            arg_max(value, obs_date) AS bank_rate_end
            -- the value on the latest day of the month, so the Bank Rate in force when the month ended
        FROM staging.boe_series
        -- the long table of all 15 series
        WHERE series_code = 'IUDBEDR'
        -- daily Bank Rate only
        GROUP BY month
        -- one row per month
    ),
    -- end of the first named query
    ois AS (
    -- a second named query: picks six points off the OIS spot curve and puts them side by side
        SELECT
            month,
            -- the month the curve belongs to
            max(rate) FILTER (WHERE maturity_months = 3) AS ois_3m,
            -- the market's expected average overnight rate over the next 3 months
            max(rate) FILTER (WHERE maturity_months = 6) AS ois_6m,
            -- the same over the next 6 months
            max(rate) FILTER (WHERE maturity_months = 12) AS ois_12m,
            -- the same over the next 12 months
            max(rate) FILTER (WHERE maturity_months = 15) AS ois_15m,
            -- the same over the next 15 months
            max(rate) FILTER (WHERE maturity_months = 18) AS ois_18m
            -- the same over the next 18 months
        FROM staging.ois_curve
        -- the long OIS table
        WHERE kind = 'spot'
        -- the spot curve only
        GROUP BY month
        -- one row per month. There is one rate per maturity, so max simply takes it
    )
    -- end of the second named query
    SELECT
        r.month,
        -- the month
        e.bank_rate_end,
        -- Bank Rate on the last day of the month
        r.IUMABEDR AS bank_rate_avg,
        -- Bank Rate averaged over the month, which blurs a month where it changed
        r.CFMZ6IQ AS ea_existing,
        -- what existing easy access savers earned
        r.IUMB6VJ AS ea_new,
        -- what a new easy access account paid
        r.IUMWTFA AS bond_1y,
        -- what a new 1 year fixed bond paid
        r.CFMZ6IW AS td_existing,
        -- what existing fixed term deposits earned
        r.CFMZ6IH AS td_new,
        -- what new fixed term deposits paid
        r.IUMB6VL AS isa_variable,
        -- what a variable rate cash ISA paid
        c.cpi_annual_rate AS inflation,
        -- prices now against a year ago, in %
        i.cpi_index,
        -- the price level, 2015 = 100
        CAST(o.ois_12m AS DECIMAL(9, 4)) AS ois_12m,
        -- the market's expected average overnight rate over the next 12 months
        CAST((o.ois_15m * 15 - o.ois_3m * 3) / 12 AS DECIMAL(9, 4)) AS ois_12m_in_3m,
        -- the 12 month rate the market expects to see in 3 months: 15 months of average, minus the first 3 months, spread over the 12 left
        CAST((o.ois_18m * 18 - o.ois_6m * 6) / 12 AS DECIMAL(9, 4)) AS ois_12m_in_6m
        -- the 12 month rate the market expects to see in 6 months, worked out the same way
    FROM mart.monthly_rates AS r
    -- the wide table of the 15 Bank of England series, called r for short
    LEFT JOIN month_end AS e USING (month)
    -- adds the month end Bank Rate
    LEFT JOIN staging.cpi AS c USING (month)
    -- adds inflation
    LEFT JOIN staging.cpi_index AS i USING (month)
    -- adds the price index
    LEFT JOIN ois AS o USING (month)
    -- adds the OIS points. LEFT JOIN keeps every month even where a source has no value
    ORDER BY r.month
    -- oldest month first
""")
# builds mart.savings_monthly
print(con.sql("""
    SELECT count(*) AS n_months, count(ea_existing) AS with_ea_existing, count(ois_12m) AS with_ois, count(cpi_index) AS with_cpi_index
    FROM mart.savings_monthly
"""))
# the check: 622 months, and how many of them have each source

con.execute("""
    CREATE OR REPLACE TABLE mart.bank_rate_changes AS
    -- every day Bank Rate changed since 1975, one row per change
    SELECT
        obs_date,
        -- the day of the change
        previous_rate AS old_rate,
        -- the rate the working day before
        value AS new_rate,
        -- the rate from that day
        value - previous_rate AS change,
        -- the size of the move in points, negative for a cut
        CASE WHEN value > previous_rate THEN 'rise' ELSE 'cut' END AS direction
        -- a plain label for the direction
    FROM (
    -- the inner query runs first
        SELECT
            obs_date,
            -- the day
            value,
            -- Bank Rate that day
            LAG(value) OVER (ORDER BY obs_date) AS previous_rate
            -- Bank Rate the working day before
        FROM staging.boe_series
        -- the long table
        WHERE series_code = 'IUDBEDR'
        -- daily Bank Rate only
    )
    -- end of the inner query
    WHERE value <> previous_rate
    -- keeps only the days where the rate differs from the day before
    ORDER BY obs_date
    -- oldest first
""")
# builds mart.bank_rate_changes with LAG
print(con.sql("""
    SELECT count(*) AS changes_since_2016, count(*) FILTER (WHERE direction = 'rise') AS rises, count(*) FILTER (WHERE direction = 'cut') AS cuts
    FROM mart.bank_rate_changes WHERE obs_date >= '2016-01-01'
"""))
# the check: 25 changes since 2016, 16 rises and 9 cuts

con.execute("""
    CREATE OR REPLACE TABLE mart.pass_through AS
    -- month by month since the last quiet month before the rises: how far each rate has moved, against how far Bank Rate has moved
    SELECT
        month,
        -- the month
        bank_rate_end,
        -- Bank Rate at the end of the month
        ea_existing,
        -- existing easy access
        ea_new,
        -- new easy access
        bond_1y,
        -- new 1 year bond
        bank_rate_end - FIRST_VALUE(bank_rate_end) OVER w AS bank_rate_move,
        -- Bank Rate now minus Bank Rate in November 2021, the first row of the window
        ea_existing - FIRST_VALUE(ea_existing) OVER w AS ea_existing_move,
        -- the same for existing easy access
        ea_new - FIRST_VALUE(ea_new) OVER w AS ea_new_move,
        -- the same for new easy access
        bond_1y - FIRST_VALUE(bond_1y) OVER w AS bond_1y_move,
        -- the same for the 1 year bond
        round(100 * (ea_existing - FIRST_VALUE(ea_existing) OVER w) / NULLIF(bank_rate_end - FIRST_VALUE(bank_rate_end) OVER w, 0), 1) AS ea_existing_pct
        -- the share of the Bank Rate move that has reached existing easy access, in %. NULLIF turns a zero move into NULL so nothing is divided by zero
    FROM mart.savings_monthly
    -- the monthly table built above
    WHERE month >= '2021-11-01' AND ea_existing IS NOT NULL
    -- from November 2021, the last full month at 0.10, up to the latest month with an existing easy access rate
    WINDOW w AS (ORDER BY month)
    -- names the ordering once, so FIRST_VALUE means the November 2021 value on every row
    ORDER BY month
    -- oldest first
""")
# builds mart.pass_through
print(con.sql("SELECT count(*) AS n_months, min(month) AS first_month, max(month) AS last_month FROM mart.pass_through"))
# the check: one row per month from November 2021

con.execute("""
    CREATE OR REPLACE TABLE mart.pass_through_summary AS
    -- one row per phase of the cycle and per product: how far Bank Rate moved, how far the product moved, and the share
    WITH long AS (
    -- UNPIVOT is PIVOT in reverse: it turns the rate columns back into rows, one per month per product
        UNPIVOT (SELECT month, ea_existing, ea_new, isa_variable, td_existing, td_new, bond_1y FROM mart.savings_monthly)
        -- the six savings rates to compare
        ON ea_existing, ea_new, isa_variable, td_existing, td_new, bond_1y
        -- the columns to turn into rows
        INTO NAME product VALUE rate
        -- the column name goes into product, the number goes into rate
    ),
    -- end of the long table
    phases AS (
    -- the three windows being measured, typed in as a small table
        SELECT * FROM (VALUES
            ('1 rises, to the first full month at 5.25', DATE '2021-11-01', DATE '2023-09-01'),
            -- from the last full month at 0.10 to the first full month at the peak
            ('2 rises, to the last full month at 5.25', DATE '2021-11-01', DATE '2024-07-01'),
            -- the same start, but ending ten months later, just before the first cut
            ('3 cuts, to the latest month', DATE '2024-07-01', (SELECT max(month) FROM mart.savings_monthly WHERE ea_existing IS NOT NULL))
            -- from the last full month at the peak to the latest month with data
        ) AS t(phase, start_month, end_month)
        -- names the table t and its three columns
    )
    -- end of the phases table
    SELECT
        p.phase,
        -- which window
        p.start_month,
        -- where it starts
        p.end_month,
        -- where it ends
        s.product,
        -- which savings rate
        b1.bank_rate_end - b0.bank_rate_end AS bank_rate_move,
        -- Bank Rate at the end minus Bank Rate at the start
        e.rate - s.rate AS product_move,
        -- the product's rate at the end minus its rate at the start
        round(100 * (e.rate - s.rate) / (b1.bank_rate_end - b0.bank_rate_end), 1) AS pass_through_pct,
        -- the product's move as a share of the Bank Rate move, in %
        round(((b1.bank_rate_end - b0.bank_rate_end) - (e.rate - s.rate)) * 100) AS pounds_not_passed_per_10k
        -- the part of the move that did not reach the saver, in pounds a year on £10,000. One point is £100
    FROM phases AS p
    -- start from the three windows
    JOIN long AS s ON s.month = p.start_month
    -- the product rates in the start month, one row per product
    JOIN long AS e ON e.month = p.end_month AND e.product = s.product
    -- the same product in the end month
    JOIN mart.savings_monthly AS b0 ON b0.month = p.start_month
    -- Bank Rate in the start month
    JOIN mart.savings_monthly AS b1 ON b1.month = p.end_month
    -- Bank Rate in the end month
    ORDER BY p.phase, pass_through_pct
    -- phase by phase, lowest pass through first
""")
# builds mart.pass_through_summary
print(con.sql("SELECT count(*) AS n_rows, count(DISTINCT phase) AS phases, count(DISTINCT product) AS products FROM mart.pass_through_summary"))
# the check: 18 rows, 3 phases times 6 products

con.execute("""
    CREATE OR REPLACE TABLE mart.model_features AS
    -- one row per month with everything the forecast may look at, and the answer it has to predict
    SELECT * FROM (
    -- the inner query works over every month, so the lags of the first kept month still have earlier months to look back at
        SELECT
            month,
            -- the month
            ea_existing,
            -- the existing easy access rate this month
            bank_rate_end,
            -- Bank Rate at the end of this month
            bank_rate_end - LAG(bank_rate_end, 1) OVER w AS br_change_0,
            -- how much Bank Rate changed during this month
            LAG(bank_rate_end, 1) OVER w - LAG(bank_rate_end, 2) OVER w AS br_change_1,
            -- how much it changed one month ago. LAG(x, 2) looks two rows back
            LAG(bank_rate_end, 2) OVER w - LAG(bank_rate_end, 3) OVER w AS br_change_2,
            -- two months ago
            LAG(bank_rate_end, 3) OVER w - LAG(bank_rate_end, 4) OVER w AS br_change_3,
            -- three months ago
            LAG(bank_rate_end, 4) OVER w - LAG(bank_rate_end, 5) OVER w AS br_change_4,
            -- four months ago
            LAG(bank_rate_end, 5) OVER w - LAG(bank_rate_end, 6) OVER w AS br_change_5,
            -- five months ago
            ea_existing - LAG(ea_existing) OVER w AS ea_change_0,
            -- how much the existing easy access rate moved this month
            ea_new,
            -- the new easy access rate this month
            bond_1y,
            -- the 1 year bond rate this month
            bank_rate_end - ea_existing AS gap_to_bank_rate,
            -- how far the saver's rate sits below Bank Rate
            ea_new - ea_existing AS gap_to_new,
            -- how far the saver's rate sits below a new account
            LEAD(ea_existing) OVER w AS target_level,
            -- next month's existing easy access rate. LEAD is LAG the other way, it looks one row ahead
            LEAD(ea_existing) OVER w - ea_existing AS target_change
            -- next month's rate minus this month's, the number the models predict
        FROM mart.savings_monthly
        -- the monthly table
        WINDOW w AS (ORDER BY month)
        -- every LAG and LEAD above walks the months in date order
    )
    -- end of the inner query
    WHERE ea_existing IS NOT NULL
    -- keeps the months where the existing easy access rate exists, January 2016 onwards
    ORDER BY month
    -- oldest first
""")
# builds mart.model_features. Everything in a row is known by the end of that month, except the two target columns
print(con.sql("SELECT count(*) AS n_months, count(target_change) AS with_target, count(br_change_5) AS with_all_lags FROM mart.model_features"))
# the check: 128 months, 127 with a next month to predict

con.execute("""
    CREATE OR REPLACE TABLE mart.fix_or_wait AS
    -- one row per month: what fixing straight away earned over the next 12 months, against waiting 3 or 6 months first
    SELECT
        *,
        -- every column from the inner query, then six more worked out from them
        bond_now * 100 AS fix_now_pounds,
        -- fix straight away: the bond rate for 12 months, in pounds on £10,000
        (easy_while_waiting_3m * 3 / 12 + bond_in_3m * 9 / 12) * 100 AS wait_3m_pounds,
        -- wait 3 months in easy access, then 9 months of the first year at the bond rate on offer by then
        (easy_while_waiting_6m * 6 / 12 + bond_in_6m * 6 / 12) * 100 AS wait_6m_pounds,
        -- wait 6 months in easy access, then 6 months of the first year at the bond rate on offer by then
        market_bond_3m > breakeven_3m AS market_says_wait_3m,
        -- true when the bond rate the market implies for 3 months ahead is above the rate waiting needs
        market_bond_6m > breakeven_6m AS market_says_wait_6m,
        -- the same test for a 6 month wait
        (easy_while_waiting_3m * 3 / 12 + bond_in_3m * 9 / 12) * 100 - bond_now * 100 AS wait_minus_fix_3m
        -- what waiting 3 months earned minus what fixing earned, in pounds on £10,000. Negative means fixing won
    FROM (
    -- the inner query lines up, for each month, the rates that month and the rates that followed
        SELECT
            month,
            -- the month the saver is deciding in
            bond_1y AS bond_now,
            -- the 1 year bond rate on offer that month
            ea_new AS easy_now,
            -- the new easy access rate that month
            LEAD(bond_1y, 3) OVER w AS bond_in_3m,
            -- the bond rate that was on offer 3 months later
            LEAD(bond_1y, 6) OVER w AS bond_in_6m,
            -- the bond rate that was on offer 6 months later
            avg(ea_new) OVER (ORDER BY month ROWS BETWEEN 1 FOLLOWING AND 3 FOLLOWING) AS easy_while_waiting_3m,
            -- the average easy access rate over the next 3 months, what the money earned while waiting
            avg(ea_new) OVER (ORDER BY month ROWS BETWEEN 1 FOLLOWING AND 6 FOLLOWING) AS easy_while_waiting_6m,
            -- the same over the next 6 months
            bond_1y + (bond_1y - ea_new) * 3 / 9 AS breakeven_3m,
            -- the bond rate needed in 3 months for waiting to pay: 3 months of lost interest won back over the 9 months left
            bond_1y + (bond_1y - ea_new) * 6 / 6 AS breakeven_6m,
            -- the bond rate needed in 6 months: 6 months of lost interest won back over the 6 months left
            bond_1y + (ois_12m_in_3m - ois_12m) AS market_bond_3m,
            -- the bond rate the market implies for 3 months ahead: today's bond plus the move the OIS curve expects in 12 month rates
            bond_1y + (ois_12m_in_6m - ois_12m) AS market_bond_6m
            -- the same for 6 months ahead
        FROM mart.savings_monthly
        -- the monthly table
        WINDOW w AS (ORDER BY month)
        -- LEAD walks the months in date order
    )
    -- end of the inner query
    WHERE bond_now IS NOT NULL AND easy_now IS NOT NULL
    -- keeps the months where both rates exist, January 2011 onwards
    ORDER BY month
    -- oldest first
""")
# builds mart.fix_or_wait, the table behind the backtest
print(con.sql("SELECT count(*) AS n_months, count(wait_3m_pounds) AS with_3m_result, count(market_says_wait_3m) AS with_market_view FROM mart.fix_or_wait"))
# the check: months since 2011, and how many have a known result and a market view

con.execute("""
    CREATE OR REPLACE TABLE mart.households AS
    -- the survey with plain labels in place of codes, one row per household answer, from the first wave that asked about savings
    SELECT
        wave,
        -- the survey wave
        wave_order,
        -- for sorting the waves in time order
        survey_month,
        -- when the survey ran
        weight,
        -- the survey weight
        CASE age_group WHEN 1 THEN '18 to 24' WHEN 2 THEN '25 to 34' WHEN 3 THEN '35 to 44' WHEN 4 THEN '45 to 54' WHEN 5 THEN '55 to 64' WHEN 6 THEN '65 and over' END AS age_label,
        -- the age group in words, from the codebook
        CASE tenure WHEN 1 THEN '1 mortgage' WHEN 2 THEN '2 owned outright' WHEN 3 THEN '3 rents, local authority' WHEN 4 THEN '4 rents, private' ELSE '5 other or not stated' END AS tenure_label,
        -- housing tenure in words, numbered so it sorts in the codebook order
        CASE
            WHEN savings_band = 1 THEN '1 none'
            -- code 1 is no cash savings
            WHEN savings_band BETWEEN 2 AND 3 THEN '2 under £1,000'
            -- codes 2 and 3 cover £1 to £999
            WHEN savings_band BETWEEN 4 AND 7 THEN '3 £1,000 to £4,999'
            -- codes 4 to 7
            WHEN savings_band BETWEEN 8 AND 12 THEN '4 £5,000 to £9,999'
            -- codes 8 to 12
            WHEN savings_band BETWEEN 13 AND 17 THEN '5 £10,000 to £24,999'
            -- codes 13 to 17
            WHEN savings_band BETWEEN 18 AND 22 THEN '6 £25,000 to £49,999'
            -- codes 18 to 22
            WHEN savings_band BETWEEN 23 AND 24 THEN '7 £50,000 to £99,999'
            -- codes 23 and 24
            WHEN savings_band BETWEEN 25 AND 26 THEN '8 £100,000 or more'
            -- codes 25 and 26
            ELSE '9 not stated'
            -- 96 prefer not to say, 97 do not know
        END AS savings_label,
        -- the 26 bands gathered into 8, numbered so they sort from smallest to largest
        CASE savings_band
            WHEN 1 THEN 0 WHEN 2 THEN 250 WHEN 3 THEN 750 WHEN 4 THEN 1500 WHEN 5 THEN 2500 WHEN 6 THEN 3500 WHEN 7 THEN 4500
            -- the middle of each band up to £4,999
            WHEN 8 THEN 5500 WHEN 9 THEN 6500 WHEN 10 THEN 7500 WHEN 11 THEN 8500 WHEN 12 THEN 9500
            -- the middle of each £1,000 band up to £9,999
            WHEN 13 THEN 11250 WHEN 14 THEN 13750 WHEN 15 THEN 16250 WHEN 16 THEN 18750 WHEN 17 THEN 22500
            -- the middle of each band up to £24,999
            WHEN 18 THEN 27500 WHEN 19 THEN 32500 WHEN 20 THEN 37500 WHEN 21 THEN 42500 WHEN 22 THEN 47500
            -- the middle of each £5,000 band up to £49,999
            WHEN 23 THEN 62500 WHEN 24 THEN 87500 WHEN 25 THEN 125000 WHEN 26 THEN 150000
            -- the middle of the last three closed bands, and £150,000 for the open top band, which is the least it can be
        END AS savings_midpoint,
        -- a pound figure for each band so totals can be added up. Empty for households that did not state a band
        savings_band BETWEEN 1 AND 26 AS stated_savings,
        -- true when the household gave a band
        savings_band BETWEEN 13 AND 26 AS has_10k,
        -- true when the band starts at £10,000 or more
        savings_band BETWEEN 25 AND 26 AS has_100k
        -- true when the band starts at £100,000 or more
    FROM staging.nmg
    -- the survey table with codes
    WHERE savings_band IS NOT NULL
    -- the waves that asked the savings question, 2014 onwards
    ORDER BY wave_order
    -- oldest wave first
""")
# builds mart.households
print(con.sql("SELECT count(*) AS households, count(DISTINCT wave) AS waves, round(100 * avg(CASE WHEN stated_savings THEN 1 ELSE 0 END), 1) AS pct_stating_a_band FROM mart.households"))
# the check: how many households, how many waves, and the share that gave a savings band

print(con.sql("SELECT table_schema, table_name FROM information_schema.tables WHERE table_catalog = current_database() ORDER BY table_schema, table_name").df().to_string(index=False))
# lists every table in the warehouse now, schema then name
con.close()
# closes the warehouse, always the last line
