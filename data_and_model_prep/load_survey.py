"""Loads the NMG household survey and HMRC cash ISA data.

    staging.nmg       household answers from 2011 onwards, survey codes plus weights
    staging.isa_cash  cash ISA accounts, subscriptions and market value by tax year

The survey workbook is about 75 MB with over 1,000 columns per sheet, so it is streamed row by
row and only the WANTED columns are kept.
"""

import datetime
import os
from pathlib import Path

import duckdb
import pandas as pd
from openpyxl import load_workbook

os.chdir(Path(__file__).parent)

NMG_PATH = Path("data/raw/boe/nmg/nmg_2011_2026.xlsx")
ISA_PATH = Path("data/raw/hmrc/isa_tables_2025.ods")

# Survey column name -> warehouse column name.
WANTED = {
    "we_factor": "weight",
    "fgenage_1": "age",
    "dage": "age_group",
    "dregion": "region",
    "fgen": "sex",
    "dhousing": "tenure",
    "incomev2comb": "income_band",
    "boe65a": "savings_band",
    "boe98a": "savings_change",
}


def survey_month(sheet_name):
    """Date of a survey wave from its sheet name ("2014" or "March 2025").

    Yearly sheets map to September, when the Instructions sheet says they ran.
    """
    if sheet_name.isdigit():
        return datetime.date(int(sheet_name), 9, 1)
    return datetime.datetime.strptime(sheet_name, "%B %Y").date()


records = []
workbook = load_workbook(NMG_PATH, read_only=True)
wave_order = 0

for sheet_name in workbook.sheetnames:
    # Wave sheets are named "2014" or "March 2025"; skip anything else.
    if not sheet_name[-4:].isdigit():
        continue
    wave_order += 1
    row_iterator = workbook[sheet_name].iter_rows(values_only=True)
    header = [
        str(cell).strip().lower() if cell is not None else ""
        for cell in next(row_iterator)
    ]
    # Match columns by name: positions vary by wave and not every question is in every wave.
    position = {name: header.index(name) for name in WANTED if name in header}
    for row in row_iterator:
        # First column is the weight, empty only on blank rows.
        if row[0] is None:
            continue
        record = {
            "wave": sheet_name,
            "wave_order": wave_order,
            "survey_month": survey_month(sheet_name),
        }
        for file_name, warehouse_name in WANTED.items():
            record[warehouse_name] = (
                row[position[file_name]] if file_name in position else None
            )
        records.append(record)
    print(sheet_name, "read")

nmg = pd.DataFrame(records)

isa_sheets = pd.read_excel(ISA_PATH, engine="odf", sheet_name=None, header=None)


def labelled_row(sheet, label_start, after=0):
    """First row from `after` whose first cell starts with label_start.

    Matching on the label means a layout change raises instead of loading the wrong row.
    """
    for row_number in range(after, len(sheet)):
        if str(sheet.iloc[row_number, 0]).strip().startswith(label_start):
            return row_number
    raise ValueError("no row starts with " + label_start)


# Table 9.4: subscriptions; 9.6: market values. Tax years run across the columns.
subscriptions = isa_sheets["9_4_ISA_subscriptions"]
values = isa_sheets["9_6_ISA_market_values"]
count_header = labelled_row(subscriptions, "Number of accounts subscribed")
count_row = labelled_row(subscriptions, "Cash ISA", after=count_header)
amount_header = labelled_row(subscriptions, "Amounts subscribed")
amount_row = labelled_row(subscriptions, "Cash ISA", after=amount_header)
value_header = labelled_row(values, "Tax Year")
value_row = labelled_row(values, "Total ISA Cash Component")

isa_records = {}
for header_row, data_row, sheet, field in (
    (count_header, count_row, subscriptions, "accounts_subscribed_thousands"),
    (amount_header, amount_row, subscriptions, "amount_subscribed_m"),
    (value_header, value_row, values, "market_value_m"),
):
    for column in range(1, sheet.shape[1]):
        year_label = str(sheet.iloc[header_row, column]).strip()
        cell = sheet.iloc[data_row, column]
        # Numeric cells under a tax year; [:12] drops any note after the year label.
        if (
            year_label[:4].isdigit()
            and isinstance(cell, (int, float))
            and not pd.isna(cell)
        ):
            year = year_label[:12]
            isa_records.setdefault(year, {"tax_year": year})[field] = float(cell)

isa = pd.DataFrame(sorted(isa_records.values(), key=lambda record: record["tax_year"]))

con = duckdb.connect("data/warehouse.duckdb")
con.execute("CREATE SCHEMA IF NOT EXISTS staging")
con.register("nmg_rows", nmg)
con.register("isa_rows", isa)

# Answers stay as survey codes; labels are added in mart.households.
con.execute("""
    CREATE OR REPLACE TABLE staging.nmg AS
    SELECT
        wave,
        CAST(wave_order AS INTEGER) AS wave_order,
        CAST(survey_month AS DATE) AS survey_month,
        CAST(weight AS DOUBLE) AS weight,
        CAST(age AS INTEGER) AS age,
        CAST(age_group AS INTEGER) AS age_group,
        CAST(region AS INTEGER) AS region,
        CAST(sex AS INTEGER) AS sex,
        CAST(tenure AS INTEGER) AS tenure,
        CAST(income_band AS INTEGER) AS income_band,
        CAST(savings_band AS INTEGER) AS savings_band,
        CAST(savings_change AS INTEGER) AS savings_change
    FROM nmg_rows
    ORDER BY wave_order
""")

con.execute("""
    CREATE OR REPLACE TABLE staging.isa_cash AS
    SELECT
        tax_year,
        CAST(accounts_subscribed_thousands AS DOUBLE) AS accounts_subscribed_thousands,
        CAST(amount_subscribed_m AS DOUBLE) AS amount_subscribed_m,
        CAST(market_value_m AS DOUBLE) AS market_value_m
    FROM isa_rows
    ORDER BY tax_year
""")

print(con.sql("""
    SELECT
        wave,
        count(*) AS households,
        count(savings_band) AS asked_about_savings,
        round(avg(weight), 3) AS average_weight
    FROM staging.nmg
    GROUP BY wave, wave_order
    ORDER BY wave_order
""").df().to_string(index=False))

print(con.sql("""
    SELECT count(*) AS households, count(DISTINCT wave) AS waves
    FROM staging.nmg
"""))
print(con.sql("SELECT * FROM staging.isa_cash ORDER BY tax_year DESC LIMIT 3"))

con.close()
