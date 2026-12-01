import os
# operating system functions, used to change folder
from pathlib import Path
# builds file and folder paths

import duckdb
# the database library
import pytest
# the test runner

# Data tests. These do not check formulas, they check the warehouse itself: no gaps, no duplicates, nothing out of range.
# They hold after a fresh download too, because none of them compares against a fixed row count.
# Run them with:  python -m pytest -q   after run_all.py has built the warehouse.

os.chdir(Path(__file__).parent)
# move into the folder this file lives in, so data/ is found wherever the tests are run from
WAREHOUSE = Path("data/warehouse.duckdb")
# the database file the tests read
pytestmark = pytest.mark.skipif(not WAREHOUSE.exists(), reason="the warehouse has not been built yet, run run_all.py first")
# skips every test in this file, with a clear reason, on a machine where the pipeline has not been run


@pytest.fixture(scope="module")
# a fixture is a helper that pytest runs for the tests that ask for it. scope="module" means once for the whole file
def con():
    # any test with a parameter called con receives the connection this function gives out
    connection = duckdb.connect(str(WAREHOUSE), read_only=True)
    # opens the warehouse without the right to change it
    yield connection
    # hands the connection to the tests, and waits here until they have all finished
    connection.close()
    # then closes the warehouse


def value(con, sql):
    # runs a query that gives one number and returns that number
    return con.sql(sql).fetchone()[0]
    # fetchone gives the single row, [0] takes its first column


def test_every_series_loaded_and_nothing_is_empty(con):
    # the long table has all 15 series and no empty cells
    assert value(con, "SELECT count(DISTINCT series_code) FROM staging.boe_series") == 15
    # 15 different series codes
    assert value(con, "SELECT count(*) FROM staging.boe_series WHERE obs_date IS NULL OR value IS NULL OR series_code IS NULL") == 0
    # no row is missing its date, its value or its code, which would mean a line of a raw file failed to convert


def test_one_value_per_series_per_month(con):
    # the monthly table must not hold the same series and month twice
    assert value(con, "SELECT count(*) FROM (SELECT series_code, month FROM staging.boe_monthly GROUP BY series_code, month HAVING count(*) > 1)") == 0
    # groups by series and month and keeps the groups with more than one row. There should be none


def test_no_month_is_missing_from_the_wide_table(con):
    # a month by month table with a hole in it would quietly break every LAG and LEAD
    months, first, last = con.sql("SELECT count(*), min(month), max(month) FROM mart.monthly_rates").fetchone()
    # how many rows, and the first and last month
    expected = (last.year - first.year) * 12 + (last.month - first.month) + 1
    # the number of months from first to last, counting both ends
    assert months == expected
    # equal means no gaps and no duplicates


def test_inflation_has_no_gaps(con):
    # the same check for the inflation table
    months, first, last = con.sql("SELECT count(*), min(month), max(month) FROM staging.cpi").fetchone()
    # how many rows, and the first and last month
    assert months == (last.year - first.year) * 12 + (last.month - first.month) + 1
    # no gaps and no duplicates


def test_rates_are_in_a_believable_range(con):
    # a rate below 0 or above 20 would mean a file was read wrongly
    assert value(con, "SELECT count(*) FROM staging.boe_series WHERE value < 0 OR value > 20") == 0
    # Bank Rate peaked at 17 in this data, so 20 is a safe ceiling


def test_every_bank_rate_change_adds_up(con):
    # in the table of change days, old rate plus change must equal new rate, and no change can be zero
    assert value(con, "SELECT count(*) FROM mart.bank_rate_changes WHERE old_rate + change <> new_rate OR change = 0") == 0
    # the columns are exact decimals, so they can be compared with equals


def test_each_ois_month_has_a_full_curve(con):
    # every month that has an OIS curve should have both curves at all 60 maturities
    assert value(con, "SELECT count(*) FROM (SELECT month FROM staging.ois_curve GROUP BY month HAVING count(*) <> 120)") == 0
    # 2 curves times 60 maturities is 120 rows a month


def test_no_month_is_missing_from_the_ois_curve(con):
    # a month dropped by the loader would quietly remove the market view from every table that uses it
    months, first, last = con.sql("SELECT count(DISTINCT month), min(month), max(month) FROM staging.ois_curve").fetchone()
    # how many different months have a curve, and the first and last of them
    assert months == (last.year - first.year) * 12 + (last.month - first.month) + 1
    # every month from the first to the last is there. This test exists because the first version of load_ois.py dropped January 2025


def test_the_forecast_target_is_really_next_months_rate(con):
    # the most dangerous mistake in a forecast table is a target that is not what it claims to be
    pairs, wrong = con.sql("""
        SELECT
            count(*),
            -- how many months were matched to the month after them
            count(*) FILTER (WHERE this_month.target_level <> next_month.ea_existing)
            -- and in how many of those the stored target differs from that later month's rate
        FROM mart.model_features AS this_month
        -- each row of the feature table
        JOIN mart.model_features AS next_month ON next_month.month = this_month.month + INTERVAL 1 MONTH
        -- joined to the row one month later
    """).fetchone()
    # the two counts
    assert pairs == value(con, "SELECT count(*) FROM mart.model_features") - 1
    # every month but the last found its next month, so the check below is not passing on an empty comparison
    assert wrong == 0
    # and none of the targets is wrong


def test_only_the_newest_month_lacks_a_target(con):
    # every month except the last has a next month to predict
    assert value(con, "SELECT count(*) FROM mart.model_features WHERE target_change IS NULL") == 1
    # exactly one row with no answer yet


def test_pass_through_percentages_match_their_parts(con):
    # the stored percentage must be the product's move over the Bank Rate move
    assert value(con, "SELECT count(*) FROM mart.pass_through_summary WHERE abs(pass_through_pct - 100 * product_move / bank_rate_move) > 0.05") == 0
    # allows 0.05 for rounding to one decimal place


def test_the_breakeven_rate_matches_the_formula(con):
    # the same formula as savings_maths.breakeven_bond_rate, checked on every row of the backtest table
    assert value(con, "SELECT count(*) FROM mart.fix_or_wait WHERE abs(breakeven_3m - (bond_now + (bond_now - easy_now) * 3 / 9)) > 0.0001") == 0
    # the SQL and the Python must agree, or the backtest and the API would be answering different questions


def test_survey_weights_are_not_negative_and_bands_are_consistent(con):
    # a negative weight has no meaning, and a household marked as stating a band must have a pound figure for it
    assert value(con, "SELECT count(*) FROM mart.households WHERE weight < 0") == 0
    # no negative weights
    assert value(con, "SELECT count(*) FROM mart.households WHERE stated_savings <> (savings_midpoint IS NOT NULL)") == 0
    # stated_savings is true exactly when a midpoint exists
