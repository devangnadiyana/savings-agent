"""Loads the NMG household survey and the HMRC cash ISA table.

It builds two staging tables.

    staging.nmg       one row per household answer from 2011 onwards, with
                      the survey weight. Answers stay as the survey's codes.
    staging.isa_cash  adult cash ISA accounts subscribed, amounts subscribed
                      and market value, by tax year

The survey workbook is about 75 MB and has over a thousand columns per sheet,
so it's read one row at a time and only the columns in WANTED are kept.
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

# The survey's column names and what each one is called in the warehouse.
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
    """Works out the date of a survey wave from its sheet name.

    Yearly sheets like "2014" get September, because the workbook's
    Instructions sheet says that's when the yearly surveys ran. Later sheets are
    named by month, like "March 2025".
    """
    if sheet_name.isdigit():
        return datetime.date(int(sheet_name), 9, 1)
    return datetime.datetime.strptime(sheet_name, "%B %Y").date()


records = []
workbook = load_workbook(NMG_PATH, read_only=True)
wave_order = 0

for sheet_name in workbook.sheetnames:
    # Wave sheets are named by a year or by a month and a year. Anything else is
    # skipped.
    if not sheet_name[-4:].isdigit():
        continue
    wave_order += 1
    row_iterator = workbook[sheet_name].iter_rows(values_only=True)
    header = [
        str(cell).strip().lower() if cell is not None else ""
        for cell in next(row_iterator)
    ]
    # Columns are found by name because their position changes between waves and
    # not every question is asked in every wave.
    position = {name: header.index(name) for name in WANTED if name in header}
    for row in row_iterator:
        # The first column is the weight and it's only empty on blank rows.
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
    """Finds the first row whose first cell starts with label_start.

    It starts looking from row after. Rows are found by their label and not by
    their position, so if HMRC changes the layout this fails with an error
    instead of quietly loading the wrong row.
    """
    for row_number in range(after, len(sheet)):
        if str(sheet.iloc[row_number, 0]).strip().startswith(label_start):
            return row_number
    raise ValueError("no row starts with " + label_start)


# Table 9.4 has the subscriptions and table 9.6 has the market values. The tax
# years run across the columns, under a header row of year labels at the top of
# each block.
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
        # Keep the numeric cells that sit under a tax year. The first 12
        # characters are the year itself, like 2023 to 2024, without the note
        # that sometimes follows it.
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

# Answers stay as the survey's codes here. The labels get added in
# mart.households.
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
