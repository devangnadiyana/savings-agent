import datetime
# the standard library for dates, used to recognise which cells hold a date
import io
# lets Python treat bytes held in memory as if they were a file
import os
# operating system functions, used to change folder
import zipfile
# reads files that sit inside a zip without unpacking the zip to disk
from pathlib import Path
# builds file and folder paths

import duckdb
# the database library
import pandas as pd
# the table library, used to hand the rows to DuckDB
from openpyxl import load_workbook
# reads Excel .xlsx files

os.chdir(Path(__file__).parent)
# move into the folder this script lives in, so data/ is found wherever the script is run from

ZIP_PATH = Path("data/raw/boe/yield_curves/oismonthedata.zip")
# the Bank of England archive of month end OIS curves, three Excel files inside one zip

rows = []
# an empty list, one item will be added per date, per curve, per maturity

with zipfile.ZipFile(ZIP_PATH) as archive:
    # opens the zip, and closes it again when the indented block ends
    for file_name in sorted(archive.namelist()):
        # walks the Excel files inside the zip in name order, oldest years first
        workbook = load_workbook(io.BytesIO(archive.read(file_name)), read_only=True, data_only=True)
        # reads one Excel file straight from the zip. data_only=True gives the stored result of a formula, not the formula text
        for sheet_name in workbook.sheetnames:
            # walks every sheet in that file
            sheet_rows = list(workbook[sheet_name].iter_rows(values_only=True))
            # every row of the sheet as a list of plain values
            if len(sheet_rows) < 5 or not sheet_rows[2] or str(sheet_rows[2][0]).strip().lower() != "months:":
                # the monthly sheets have the label "months:" at the start of their third row, the other sheets do not
                continue
                # skips the info sheet and the sheets that only have half yearly maturities
            kind = "spot" if "spot" in sheet_name.lower() else "fwd"
            # the sheet name says which curve it is. spot is the average rate from now to the maturity, fwd is the rate expected at the maturity
            for row in sheet_rows[4:]:
                # the first four rows are titles. The data starts on the fifth row in the newest file and on the sixth in the two older ones, which have a blank row first
                if not row or not isinstance(row[0], (datetime.datetime, datetime.date)):
                    # a data row starts with a date. A blank row or a note does not, so this test finds the data whichever row it starts on
                    continue
                    # skips rows that are not data
                obs_date = row[0].date() if isinstance(row[0], datetime.datetime) else row[0]
                # keeps the date and drops the time of day
                for maturity_months, rate in enumerate(row[1:61], start=1):
                    # columns 2 to 61 hold maturities of 1 to 60 months, enumerate counts them from 1
                    if rate is not None:
                        # an empty cell means no rate was published for that maturity
                        rows.append((obs_date, kind, maturity_months, float(rate)))
                        # one tidy row: the date, which curve, how many months ahead, the rate in %

ois = pd.DataFrame(rows, columns=["obs_date", "kind", "maturity_months", "rate"])
# turns the list into a table with named columns

con = duckdb.connect("data/warehouse.duckdb")
# opens the warehouse
con.execute("CREATE SCHEMA IF NOT EXISTS staging")
# makes sure the staging schema exists, in case this script is run before load_series.py
con.register("ois_rows", ois)
# lets DuckDB read the pandas table under the name ois_rows

con.execute("""
    CREATE OR REPLACE TABLE staging.ois_curve AS
    -- makes the table staging.ois_curve, replacing any old copy
    SELECT
        date_trunc('month', obs_date)::DATE AS month,
        -- the 1st of the month the curve belongs to, so it lines up with the other monthly tables
        obs_date::DATE AS obs_date,
        -- the last working day of the month, the day the curve was measured
        kind,
        -- spot or fwd
        maturity_months,
        -- how many months ahead, 1 to 60
        CAST(rate AS DECIMAL(9, 4)) AS rate
        -- the rate in %, kept exact to 4 decimal places like every other rate in the warehouse
    FROM ois_rows
    -- the pandas table registered above
    ORDER BY obs_date, kind, maturity_months
    -- oldest first, then by curve, then by maturity
""")
# builds the long table: one row per month, per curve, per maturity

print(con.sql("""
    SELECT
        count(*) AS n_rows,
        -- every row
        count(DISTINCT month) AS n_months,
        -- how many different months have a curve
        min(month) AS first_month,
        -- the earliest month
        max(month) AS last_month
        -- the latest month
    FROM staging.ois_curve
"""))
# the check: rows, months and the date range

print(con.sql("""
    SELECT expected.month AS missing_month
    -- a month that should have a curve and does not
    FROM (
        SELECT unnest(generate_series(DATE '2009-01-01', (SELECT max(month) FROM staging.ois_curve), INTERVAL 1 MONTH))::DATE AS month
        -- every month from January 2009 to the latest month in the table, one row each
    ) AS expected
    LEFT JOIN (SELECT DISTINCT month FROM staging.ois_curve) AS have USING (month)
    -- matches each expected month to the months that are really there
    WHERE have.month IS NULL
    -- keeps only the expected months with no match
"""))
# the gap check: prints every month with no curve at all. It should print no rows, and test_warehouse.py fails if a month is missing

con.close()
# closes the warehouse, always the last line
