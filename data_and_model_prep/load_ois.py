"""Loads Bank of England month-end OIS spot and forward curves into staging.ois_curve.

Maturities 1-60 months, one row per month, curve and maturity. Used as the market's expected
Bank Rate path.
"""

import datetime
import io
import os
import zipfile
from pathlib import Path

import duckdb
import pandas as pd
from openpyxl import load_workbook

os.chdir(Path(__file__).parent)

ZIP_PATH = Path("data/raw/boe/yield_curves/oismonthedata.zip")

rows = []

with zipfile.ZipFile(ZIP_PATH) as archive:
    for file_name in sorted(archive.namelist()):
        workbook = load_workbook(
            io.BytesIO(archive.read(file_name)), read_only=True, data_only=True
        )
        for sheet_name in workbook.sheetnames:
            sheet_rows = list(workbook[sheet_name].iter_rows(values_only=True))
            # Only sheets with monthly maturities have "months:" in row 3; skip the rest.
            if (
                len(sheet_rows) < 5
                or not sheet_rows[2]
                or str(sheet_rows[2][0]).strip().lower() != "months:"
            ):
                continue
            kind = "spot" if "spot" in sheet_name.lower() else "fwd"
            # Data starts on row 5 or 6 depending on the workbook, so rows are matched by
            # the date in their first cell.
            for row in sheet_rows[4:]:
                if not row or not isinstance(
                    row[0], (datetime.datetime, datetime.date)
                ):
                    continue
                obs_date = (
                    row[0].date() if isinstance(row[0], datetime.datetime) else row[0]
                )
                for maturity_months, rate in enumerate(row[1:61], start=1):
                    if rate is not None:
                        rows.append((obs_date, kind, maturity_months, float(rate)))

ois = pd.DataFrame(rows, columns=["obs_date", "kind", "maturity_months", "rate"])

con = duckdb.connect("data/warehouse.duckdb")
con.execute("CREATE SCHEMA IF NOT EXISTS staging")
con.register("ois_rows", ois)

con.execute("""
    CREATE OR REPLACE TABLE staging.ois_curve AS
    SELECT
        date_trunc('month', obs_date)::DATE AS month,
        obs_date::DATE AS obs_date,
        kind,
        maturity_months,
        CAST(rate AS DECIMAL(9, 4)) AS rate
    FROM ois_rows
    ORDER BY obs_date, kind, maturity_months
""")

print(con.sql("""
    SELECT
        count(*) AS n_rows,
        count(DISTINCT month) AS n_months,
        min(month) AS first_month,
        max(month) AS last_month
    FROM staging.ois_curve
"""))

# Gap check: months since January 2009 with no curve. Should print an empty table.
print(con.sql("""
    SELECT expected.month AS missing_month
    FROM (
        SELECT unnest(generate_series(
            DATE '2009-01-01',
            (SELECT max(month) FROM staging.ois_curve),
            INTERVAL 1 MONTH
        ))::DATE AS month
    ) AS expected
    LEFT JOIN (SELECT DISTINCT month FROM staging.ois_curve) AS have USING (month)
    WHERE have.month IS NULL
"""))

con.close()
