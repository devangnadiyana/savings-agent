"""Loads the Bank of England OIS curves into staging.ois_curve.

The month end OIS spot and forward curves come as three Excel workbooks inside
one zip. This reads the monthly maturities from 1 to 60 months out of each
workbook and stores them long, one row per month, curve and maturity.

The project uses the OIS curve as what the market expects Bank Rate to be.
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
            # Only the sheets with a maturity for every month have "months:" in
            # their third row. The others are notes, or curves with half yearly
            # maturities.
            if (
                len(sheet_rows) < 5
                or not sheet_rows[2]
                or str(sheet_rows[2][0]).strip().lower() != "months:"
            ):
                continue
            kind = "spot" if "spot" in sheet_name.lower() else "fwd"
            # The first four rows are titles. After that the data starts on row
            # 5 in the newest workbook and on row 6 in the older two, so a data
            # row is spotted by the date in its first cell and not by its row
            # number.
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
# This lets SQL read the DataFrame as a table called ois_rows.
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

# Gap check. Every month from January 2009 to the latest one should have a
# curve. This prints the months that don't, so it should print an empty table.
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
