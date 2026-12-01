import os
# operating system functions, used to change folder
from pathlib import Path
# builds file and folder paths

import duckdb
# the database library

os.chdir(Path(__file__).parent)
# move into the folder this script lives in, so data/ is found wherever the script is run from
con = duckdb.connect("data/warehouse.duckdb", read_only=True)
# opens the warehouse without the right to change it

print("\nPHASE 5. WHO HOLDS THE CASH\n")
# a heading in the output
print("Source: the Bank of England and NMG household survey. Every share below is weighted, so each answer counts for the households it stands for.")
# where the numbers come from and how they are counted
print("Savings are stated in bands. Pound totals use the middle of each band, and £150,000 for the open top band, so the top is understated.\n")
# the one assumption behind every pound figure in this script

print("Finding 8: households by how much cash they hold, latest wave")
# a label for the table below
print(con.sql("""
    SELECT
        savings_label AS cash_savings,
        -- the eight bands, plus not stated
        count(*) AS answers,
        -- how many households in the sample gave that answer
        round(100 * sum(weight) / sum(sum(weight)) OVER (), 1) AS pct_of_households,
        -- this band's weight as a share of all the weight. sum(sum(weight)) OVER () adds the band totals together, across every row of the result
        round(100 * sum(weight) FILTER (WHERE stated_savings) / sum(sum(weight) FILTER (WHERE stated_savings)) OVER (), 1) AS pct_of_those_stating,
        -- the same share, but only among households that stated a band
        round(100 * sum(weight * savings_midpoint) / sum(sum(weight * savings_midpoint)) OVER (), 1) AS pct_of_all_cash
        -- this band's pounds as a share of all the pounds: weight times the middle of the band, added up
    FROM mart.households
    -- the survey with labels, built by build_marts.py
    WHERE wave_order = (SELECT max(wave_order) FROM mart.households)
    -- the newest wave only. The query in brackets finds its number
    GROUP BY savings_label
    -- one row per band
    ORDER BY savings_label
    -- smallest band first, the labels start with a digit so they sort in order
""").df().to_string(index=False))
# who has how much, and where the money sits

print("\nThe same headline numbers in every wave since 2014, among households stating a band")
# a label for the table below
print(con.sql("""
    SELECT
        wave,
        -- the survey wave
        count(*) AS answers,
        -- households in the wave
        round(100 * sum(weight) FILTER (WHERE stated_savings) / sum(weight), 1) AS pct_stating,
        -- the share that gave a band at all
        round(100 * sum(weight) FILTER (WHERE savings_label = '1 none') / sum(weight) FILTER (WHERE stated_savings), 1) AS pct_no_savings,
        -- the share with no cash savings
        round(100 * sum(weight) FILTER (WHERE has_10k) / sum(weight) FILTER (WHERE stated_savings), 1) AS pct_10k_or_more,
        -- the share holding £10,000 or more
        round(100 * sum(weight) FILTER (WHERE has_100k) / sum(weight) FILTER (WHERE stated_savings), 1) AS pct_100k_or_more,
        -- the share holding £100,000 or more
        round(sum(weight * savings_midpoint) / sum(weight) FILTER (WHERE stated_savings)) AS average_pounds
        -- average cash savings per household, from band midpoints
    FROM mart.households
    -- the survey with labels
    GROUP BY wave, wave_order
    -- one row per wave
    ORDER BY wave_order
    -- oldest wave first
""").df().to_string(index=False))
# the trend. These are pounds of the day, not adjusted for inflation

print("\nLatest wave by age of the person answering")
# a label for the table below
print(con.sql("""
    SELECT
        age_label AS age,
        -- the age group
        round(100 * sum(weight) / sum(sum(weight)) OVER (), 1) AS pct_of_households,
        -- the group's share of households
        round(100 * sum(weight) FILTER (WHERE has_10k) / sum(weight) FILTER (WHERE stated_savings), 1) AS pct_10k_or_more,
        -- within the group, the share holding £10,000 or more
        round(sum(weight * savings_midpoint) / sum(weight) FILTER (WHERE stated_savings)) AS average_pounds,
        -- average cash savings in the group
        round(100 * sum(weight * savings_midpoint) / sum(sum(weight * savings_midpoint)) OVER (), 1) AS pct_of_all_cash
        -- the group's share of all the pounds
    FROM mart.households
    -- the survey with labels
    WHERE wave_order = (SELECT max(wave_order) FROM mart.households)
    -- the newest wave only
    GROUP BY age_label
    -- one row per age group
    ORDER BY age_label
    -- youngest first
""").df().to_string(index=False))
# who the cash belongs to by age

print("\nLatest wave by housing tenure")
# a label for the table below
print(con.sql("""
    SELECT
        tenure_label AS tenure,
        -- how the household holds its home
        round(100 * sum(weight) / sum(sum(weight)) OVER (), 1) AS pct_of_households,
        -- the group's share of households
        round(100 * sum(weight) FILTER (WHERE has_10k) / sum(weight) FILTER (WHERE stated_savings), 1) AS pct_10k_or_more,
        -- within the group, the share holding £10,000 or more
        round(sum(weight * savings_midpoint) / sum(weight) FILTER (WHERE stated_savings)) AS average_pounds,
        -- average cash savings in the group
        round(100 * sum(weight * savings_midpoint) / sum(sum(weight * savings_midpoint)) OVER (), 1) AS pct_of_all_cash
        -- the group's share of all the pounds
    FROM mart.households
    -- the survey with labels
    WHERE wave_order = (SELECT max(wave_order) FROM mart.households)
    -- the newest wave only
    GROUP BY tenure_label
    -- one row per tenure
    HAVING sum(weight) > 0
    -- HAVING filters the groups after they are formed. The survey gives households with no stated tenure a weight of 0, so that group is dropped
    ORDER BY tenure_label
    -- in codebook order
""").df().to_string(index=False))
# who the cash belongs to by tenure

print("\nThe cash ISA market, from HMRC, latest three tax years")
# a label for the table below
print(con.sql("""
    SELECT
        tax_year,
        -- the tax year
        round(accounts_subscribed_thousands / 1000, 1) AS million_accounts_paid_into,
        -- cash ISAs that received money that year, in millions. The file holds thousands
        round(amount_subscribed_m / 1000, 1) AS billion_pounds_paid_in,
        -- pounds paid into cash ISAs that year, in billions. The file holds millions
        round(market_value_m / 1000, 1) AS billion_pounds_held
        -- pounds sitting in cash ISAs at the end of that year, in billions
    FROM staging.isa_cash
    -- the small HMRC table built by load_survey.py
    ORDER BY tax_year DESC
    -- newest first
    LIMIT 3
    -- three years
""").df().to_string(index=False))
# one official measure of the size of the market

con.close()
# closes the warehouse, always the last line
