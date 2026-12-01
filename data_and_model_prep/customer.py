"""Phase 5. Who holds the cash.

It prints finding 8 from the NMG household survey in mart.households and the
HMRC cash ISA table in staging.isa_cash. That is how households and cash are
spread across the savings bands, the trend since 2014 and the split by age and
by housing tenure.

Every share is weighted, so each answer counts for the number of households
it stands for. Pound totals use the middle of each band.
"""

import os
from pathlib import Path

import duckdb

os.chdir(Path(__file__).parent)
con = duckdb.connect("data/warehouse.duckdb", read_only=True)

print("\nPHASE 5. WHO HOLDS THE CASH\n")
print(
    "Source: the Bank of England and NMG household survey. Every share below is "
    "weighted, so each answer counts for the households it stands for."
)
print(
    "Savings are stated in bands. Pound totals use the middle of each band, and "
    "£150,000 for the open top band, so the top is understated.\n"
)

print("Finding 8: households by how much cash they hold, latest wave")
print(con.sql("""
    SELECT
        savings_label AS cash_savings,
        count(*) AS answers,
        -- sum(sum(x)) OVER () adds up the group totals across every group,
        -- which gives each band its share of the whole.
        round(100 * sum(weight) / sum(sum(weight)) OVER (), 1) AS pct_of_households,
        round(
            100 * sum(weight) FILTER (WHERE stated_savings)
            / sum(sum(weight) FILTER (WHERE stated_savings)) OVER (),
            1
        ) AS pct_of_those_stating,
        round(
            100 * sum(weight * savings_midpoint)
            / sum(sum(weight * savings_midpoint)) OVER (),
            1
        ) AS pct_of_all_cash
    FROM mart.households
    WHERE wave_order = (SELECT max(wave_order) FROM mart.households)
    GROUP BY savings_label
    ORDER BY savings_label
""").df().to_string(index=False))

print(
    "\nThe same headline numbers in every wave since 2014, among households "
    "stating a band"
)
print(con.sql("""
    SELECT
        wave,
        count(*) AS answers,
        round(100 * sum(weight) FILTER (WHERE stated_savings) / sum(weight), 1)
            AS pct_stating,
        round(
            100 * sum(weight) FILTER (WHERE savings_label = '1 none')
            / sum(weight) FILTER (WHERE stated_savings),
            1
        ) AS pct_no_savings,
        round(
            100 * sum(weight) FILTER (WHERE has_10k)
            / sum(weight) FILTER (WHERE stated_savings),
            1
        ) AS pct_10k_or_more,
        round(
            100 * sum(weight) FILTER (WHERE has_100k)
            / sum(weight) FILTER (WHERE stated_savings),
            1
        ) AS pct_100k_or_more,
        round(
            sum(weight * savings_midpoint)
            / sum(weight) FILTER (WHERE stated_savings)
        ) AS average_pounds
    FROM mart.households
    GROUP BY wave, wave_order
    ORDER BY wave_order
""").df().to_string(index=False))

print("\nLatest wave by age of the person answering")
print(con.sql("""
    SELECT
        age_label AS age,
        round(100 * sum(weight) / sum(sum(weight)) OVER (), 1) AS pct_of_households,
        round(
            100 * sum(weight) FILTER (WHERE has_10k)
            / sum(weight) FILTER (WHERE stated_savings),
            1
        ) AS pct_10k_or_more,
        round(
            sum(weight * savings_midpoint)
            / sum(weight) FILTER (WHERE stated_savings)
        ) AS average_pounds,
        round(
            100 * sum(weight * savings_midpoint)
            / sum(sum(weight * savings_midpoint)) OVER (),
            1
        ) AS pct_of_all_cash
    FROM mart.households
    WHERE wave_order = (SELECT max(wave_order) FROM mart.households)
    GROUP BY age_label
    ORDER BY age_label
""").df().to_string(index=False))

print("\nLatest wave by housing tenure")
print(con.sql("""
    SELECT
        tenure_label AS tenure,
        round(100 * sum(weight) / sum(sum(weight)) OVER (), 1) AS pct_of_households,
        round(
            100 * sum(weight) FILTER (WHERE has_10k)
            / sum(weight) FILTER (WHERE stated_savings),
            1
        ) AS pct_10k_or_more,
        round(
            sum(weight * savings_midpoint)
            / sum(weight) FILTER (WHERE stated_savings)
        ) AS average_pounds,
        round(
            100 * sum(weight * savings_midpoint)
            / sum(sum(weight * savings_midpoint)) OVER (),
            1
        ) AS pct_of_all_cash
    FROM mart.households
    WHERE wave_order = (SELECT max(wave_order) FROM mart.households)
    GROUP BY tenure_label
    -- A group where every weight is zero would divide zero by zero, so those
    -- are left out.
    HAVING sum(weight) > 0
    ORDER BY tenure_label
""").df().to_string(index=False))

print("\nThe cash ISA market, from HMRC, latest three tax years")
print(con.sql("""
    SELECT
        tax_year,
        round(accounts_subscribed_thousands / 1000, 1) AS million_accounts_paid_into,
        round(amount_subscribed_m / 1000, 1) AS billion_pounds_paid_in,
        round(market_value_m / 1000, 1) AS billion_pounds_held
    FROM staging.isa_cash
    ORDER BY tax_year DESC
    LIMIT 3
""").df().to_string(index=False))

con.close()
