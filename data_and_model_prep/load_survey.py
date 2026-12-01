import datetime
# the standard library for dates, used to turn a sheet name into a survey month
import os
# operating system functions, used to change folder
from pathlib import Path
# builds file and folder paths

import duckdb
# the database library
import pandas as pd
# the table library, used to read the HMRC file and to hand rows to DuckDB
from openpyxl import load_workbook
# reads Excel .xlsx files one row at a time, so a 75 MB file does not fill the memory

os.chdir(Path(__file__).parent)
# move into the folder this script lives in, so data/ is found wherever the script is run from

NMG_PATH = Path("data/raw/boe/nmg/nmg_2011_2026.xlsx")
# the Bank of England and NMG household survey, one sheet per survey wave
ISA_PATH = Path("data/raw/hmrc/isa_tables_2025.ods")
# the HMRC ISA statistics, an OpenDocument spreadsheet

WANTED = {
    # the survey has up to 1,422 columns, these nine are the ones this project uses. Left is the name in the file, right is the name in the warehouse
    "we_factor": "weight",
    # how many households in the country each answer stands for, relative to the others
    "fgenage_1": "age",
    # the respondent's age in years
    "dage": "age_group",
    # age in six groups, a code from 1 to 6
    "dregion": "region",
    # region of the UK, a code from 1 to 9
    "fgen": "sex",
    # 1 male, 2 female
    "dhousing": "tenure",
    # 1 mortgage, 2 owned outright, 3 rents from a council, 4 rents privately, 98 other
    "incomev2comb": "income_band",
    # household income before tax in bands, a code from 0 to 18
    "boe65a": "savings_band",
    # total household cash savings in 26 bands, 96 prefer not to say, 97 do not know
    "boe98a": "savings_change",
    # how savings changed over the last twelve months, only asked from 2023
}
# end of the dictionary of wanted columns


def survey_month(sheet_name):
    # turns a sheet name such as "2019" or "March 2026" into the first day of the month the survey ran
    if sheet_name.isdigit():
        # the yearly sheets are named by year only
        return datetime.date(int(sheet_name), 9, 1)
        # the yearly surveys ran in September, as the Instructions sheet in the file says
    return datetime.datetime.strptime(sheet_name, "%B %Y").date()
    # the newer sheets are named month then year, %B is the full month name


records = []
# an empty list, one item will be added per household answer
workbook = load_workbook(NMG_PATH, read_only=True)
# opens the survey file in read only mode, which reads rows as they are asked for
wave_order = 0
# counts the waves, so they can be sorted in time order later

for sheet_name in workbook.sheetnames:
    # walks every sheet in the file
    if not sheet_name[-4:].isdigit():
        # the data sheets end in a year, the notes and codebook sheets do not
        continue
        # skips the sheets that are not survey data
    wave_order += 1
    # this is the next wave
    row_iterator = workbook[sheet_name].iter_rows(values_only=True)
    # gives the rows of the sheet one at a time as plain values
    header = [str(cell).strip().lower() if cell is not None else "" for cell in next(row_iterator)]
    # the first row holds the column names, made lower case so they match whatever the case in the file
    position = {name: header.index(name) for name in WANTED if name in header}
    # where each wanted column sits in this sheet. The position changes from wave to wave, so it is looked up by name
    for row in row_iterator:
        # every row after the header is one household
        if row[0] is None:
            # a row with no weight is an empty row at the end of the sheet
            continue
            # skips empty rows
        record = {"wave": sheet_name, "wave_order": wave_order, "survey_month": survey_month(sheet_name)}
        # starts the record with which wave it came from
        for file_name, warehouse_name in WANTED.items():
            # walks the nine wanted columns
            record[warehouse_name] = row[position[file_name]] if file_name in position else None
            # takes the value, or nothing if this wave did not ask that question
        records.append(record)
        # adds the finished record to the list
    print(sheet_name, "read")
    # progress, this file takes about a minute

nmg = pd.DataFrame(records)
# turns the list of records into a table

isa_sheets = pd.read_excel(ISA_PATH, engine="odf", sheet_name=None, header=None)
# reads every sheet of the HMRC file into a dictionary of tables. engine="odf" is the reader for .ods files


def labelled_row(sheet, label_start, after=0):
    # finds the first row, at or after a given row number, whose first cell starts with some text, and returns its number
    for row_number in range(after, len(sheet)):
        # walks down the sheet from the starting row
        if str(sheet.iloc[row_number, 0]).strip().startswith(label_start):
            # compares the start of the first cell with the text being looked for
            return row_number
            # found it
    raise ValueError("no row starts with " + label_start)
    # stops loudly if HMRC ever renames the row, which is better than loading the wrong numbers quietly


subscriptions = isa_sheets["9_4_ISA_subscriptions"]
# table 9.4, how many ISAs were paid into each tax year and how much went in
values = isa_sheets["9_6_ISA_market_values"]
# table 9.6, how much money sat in ISAs at the end of each tax year
count_header = labelled_row(subscriptions, "Number of accounts subscribed")
# the row with the tax years above the counts
count_row = labelled_row(subscriptions, "Cash ISA", after=count_header)
# the cash ISA row under it, numbers in thousands
amount_header = labelled_row(subscriptions, "Amounts subscribed")
# the row with the tax years above the amounts
amount_row = labelled_row(subscriptions, "Cash ISA", after=amount_header)
# the cash ISA row under it, in £ million
value_header = labelled_row(values, "Tax Year")
# the row with the tax years in table 9.6
value_row = labelled_row(values, "Total ISA Cash Component")
# the total held in adult cash ISAs, in £ million

isa_records = {}
# an empty dictionary, tax year to a record
for header_row, data_row, sheet, field in (
    # the three series are read the same way, so one loop does all three
    (count_header, count_row, subscriptions, "accounts_subscribed_thousands"),
    # cash ISAs paid into that year
    (amount_header, amount_row, subscriptions, "amount_subscribed_m"),
    # pounds paid into cash ISAs that year
    (value_header, value_row, values, "market_value_m"),
    # pounds held in cash ISAs at the end of that year
):
    # end of the list of series
    for column in range(1, sheet.shape[1]):
        # walks across the sheet, skipping the first column which holds the row labels
        year_label = str(sheet.iloc[header_row, column]).strip()
        # the text of the tax year cell, for example "2023 to 2024 [provisional]"
        cell = sheet.iloc[data_row, column]
        # the number under it
        if year_label[:4].isdigit() and isinstance(cell, (int, float)) and not pd.isna(cell):
            # keeps real tax years with a real number, and skips blanks and notes such as [not available]
            isa_records.setdefault(year_label[:12], {"tax_year": year_label[:12]})[field] = float(cell)
            # the first 12 characters are the tax year, for example "2023 to 2024". setdefault makes the record the first time a year is seen

isa = pd.DataFrame(sorted(isa_records.values(), key=lambda record: record["tax_year"]))
# turns the dictionary into a table, oldest tax year first

con = duckdb.connect("data/warehouse.duckdb")
# opens the warehouse
con.execute("CREATE SCHEMA IF NOT EXISTS staging")
# makes sure the staging schema exists
con.register("nmg_rows", nmg)
# lets DuckDB read the survey table under the name nmg_rows
con.register("isa_rows", isa)
# lets DuckDB read the ISA table under the name isa_rows

con.execute("""
    CREATE OR REPLACE TABLE staging.nmg AS
    -- makes the table staging.nmg, one row per household answer, replacing any old copy
    SELECT
        wave,
        -- the sheet the answer came from, for example 2019 or March 2026
        CAST(wave_order AS INTEGER) AS wave_order,
        -- 1 for the oldest wave up to 17 for the newest, for sorting
        CAST(survey_month AS DATE) AS survey_month,
        -- the first day of the month the survey ran
        CAST(weight AS DOUBLE) AS weight,
        -- the survey weight. It is a ratio with many decimals, so DOUBLE is the right type, unlike a rate
        CAST(age AS INTEGER) AS age,
        -- age in years
        CAST(age_group AS INTEGER) AS age_group,
        -- age group code
        CAST(region AS INTEGER) AS region,
        -- region code
        CAST(sex AS INTEGER) AS sex,
        -- sex code
        CAST(tenure AS INTEGER) AS tenure,
        -- housing tenure code
        CAST(income_band AS INTEGER) AS income_band,
        -- income band code
        CAST(savings_band AS INTEGER) AS savings_band,
        -- savings band code, empty before 2014 because the question was not asked
        CAST(savings_change AS INTEGER) AS savings_change
        -- change in savings code, empty before 2023
    FROM nmg_rows
    -- the pandas table registered above
    ORDER BY wave_order
    -- oldest wave first
""")
# builds the survey table. The codes are kept as they are in the file, the labels are added later in build_marts.py

con.execute("""
    CREATE OR REPLACE TABLE staging.isa_cash AS
    -- makes the table staging.isa_cash, one row per tax year, replacing any old copy
    SELECT
        tax_year,
        -- for example 2023 to 2024
        CAST(accounts_subscribed_thousands AS DOUBLE) AS accounts_subscribed_thousands,
        -- cash ISAs paid into that year, in thousands
        CAST(amount_subscribed_m AS DOUBLE) AS amount_subscribed_m,
        -- pounds paid in that year, in £ million
        CAST(market_value_m AS DOUBLE) AS market_value_m
        -- pounds held at the end of that year, in £ million, empty for years before table 9.6 starts
    FROM isa_rows
    -- the pandas table registered above
    ORDER BY tax_year
    -- oldest tax year first
""")
# builds the small cash ISA table

print(con.sql("""
    SELECT
        wave,
        -- the survey wave
        count(*) AS households,
        -- how many households answered
        count(savings_band) AS asked_about_savings,
        -- how many have an answer to the savings question
        round(avg(weight), 3) AS average_weight
        -- should be 1, the weights are scaled so each wave averages 1
    FROM staging.nmg
    GROUP BY wave, wave_order
    -- one row per wave
    ORDER BY wave_order
    -- oldest wave first
""").df().to_string(index=False))
# the check: one line per wave, printed in full

print(con.sql("SELECT count(*) AS households, count(DISTINCT wave) AS waves FROM staging.nmg"))
# the total across all waves
print(con.sql("SELECT * FROM staging.isa_cash ORDER BY tax_year DESC LIMIT 3"))
# the three latest tax years of the cash ISA table

con.close()
# closes the warehouse, always the last line
