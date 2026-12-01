"""Data tests for the warehouse.

These check the tables and not the formulas. They look for gaps, duplicates,
values out of range and SQL formulas that don't agree with savings_maths.py.
None of them compares against a row count, so they still hold after a fresh
download.

The tests need the warehouse, so run run_all.py first. Without it every test
is skipped.

Run them from this folder.

    python -m pytest -q
"""

import os
from pathlib import Path

import duckdb
import pytest

os.chdir(Path(__file__).parent)
WAREHOUSE = Path("data/warehouse.duckdb")
pytestmark = pytest.mark.skipif(
    not WAREHOUSE.exists(),
    reason="the warehouse has not been built yet, run run_all.py first",
)


@pytest.fixture(scope="module")
def con():
    """A read only connection shared by every test in this file."""
    connection = duckdb.connect(str(WAREHOUSE), read_only=True)
    yield connection
    connection.close()


def value(con, sql):
    """Runs a query that gives a single value and returns that value."""
    return con.sql(sql).fetchone()[0]


def test_every_series_loaded_and_nothing_is_empty(con):
    sql = "SELECT count(DISTINCT series_code) FROM staging.boe_series"
    assert value(con, sql) == 15
    # A NULL here would mean a line of a raw file didn't convert.
    sql = """
        SELECT count(*) FROM staging.boe_series
        WHERE obs_date IS NULL OR value IS NULL OR series_code IS NULL
    """
    assert value(con, sql) == 0


def test_one_value_per_series_per_month(con):
    sql = """
        SELECT count(*) FROM (
            SELECT series_code, month
            FROM staging.boe_monthly
            GROUP BY series_code, month
            HAVING count(*) > 1
        )
    """
    assert value(con, sql) == 0


def test_no_month_is_missing_from_the_wide_table(con):
    # A missing month in a month by month table would quietly break every LAG
    # and LEAD built on it.
    months, first, last = con.sql(
        "SELECT count(*), min(month), max(month) FROM mart.monthly_rates"
    ).fetchone()
    expected = (last.year - first.year) * 12 + (last.month - first.month) + 1
    assert months == expected


def test_inflation_has_no_gaps(con):
    months, first, last = con.sql(
        "SELECT count(*), min(month), max(month) FROM staging.cpi"
    ).fetchone()
    assert months == (last.year - first.year) * 12 + (last.month - first.month) + 1


def test_rates_are_in_a_believable_range(con):
    # Bank Rate peaked at 17% in this data, so 20 is a safe ceiling.
    sql = "SELECT count(*) FROM staging.boe_series WHERE value < 0 OR value > 20"
    assert value(con, sql) == 0


def test_every_bank_rate_change_adds_up(con):
    sql = """
        SELECT count(*) FROM mart.bank_rate_changes
        WHERE old_rate + change <> new_rate OR change = 0
    """
    assert value(con, sql) == 0


def test_each_ois_month_has_a_full_curve(con):
    # Two curves with 60 maturities each.
    sql = """
        SELECT count(*) FROM (
            SELECT month FROM staging.ois_curve GROUP BY month HAVING count(*) <> 120
        )
    """
    assert value(con, sql) == 0


def test_no_month_is_missing_from_the_ois_curve(con):
    # Regression test. The loader once skipped the first data row of the newest
    # workbook, and that took a month out of every table built from it.
    months, first, last = con.sql(
        "SELECT count(DISTINCT month), min(month), max(month) FROM staging.ois_curve"
    ).fetchone()
    assert months == (last.year - first.year) * 12 + (last.month - first.month) + 1


def test_the_forecast_target_is_really_next_months_rate(con):
    pairs, wrong = con.sql("""
        SELECT
            count(*),
            count(*) FILTER (WHERE this_month.target_level <> next_month.ea_existing)
        FROM mart.model_features AS this_month
        JOIN mart.model_features AS next_month
            ON next_month.month = this_month.month + INTERVAL 1 MONTH
    """).fetchone()
    # Every month except the last has to find its next month. Without this check
    # a join that matched nothing would let the test pass on an empty
    # comparison.
    assert pairs == value(con, "SELECT count(*) FROM mart.model_features") - 1
    assert wrong == 0


def test_only_the_newest_month_lacks_a_target(con):
    sql = "SELECT count(*) FROM mart.model_features WHERE target_change IS NULL"
    assert value(con, sql) == 1


def test_pass_through_percentages_match_their_parts(con):
    # 0.05 allows for the percentage being stored to one decimal place.
    sql = """
        SELECT count(*) FROM mart.pass_through_summary
        WHERE abs(pass_through_pct - 100 * product_move / bank_rate_move) > 0.05
    """
    assert value(con, sql) == 0


def test_the_breakeven_rate_matches_the_formula(con):
    # The SQL in build_marts.py and savings_maths.breakeven_bond_rate have to
    # agree, or the backtest and the API would be answering different questions.
    sql = """
        SELECT count(*) FROM mart.fix_or_wait
        WHERE abs(breakeven_3m - (bond_now + (bond_now - easy_now) * 3 / 9)) > 0.0001
    """
    assert value(con, sql) == 0


def test_survey_weights_are_not_negative_and_bands_are_consistent(con):
    assert value(con, "SELECT count(*) FROM mart.households WHERE weight < 0") == 0
    # stated_savings has to be true exactly when the band has a midpoint.
    sql = """
        SELECT count(*) FROM mart.households
        WHERE stated_savings <> (savings_midpoint IS NOT NULL)
    """
    assert value(con, sql) == 0
