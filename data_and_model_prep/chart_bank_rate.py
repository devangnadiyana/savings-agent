"""Draws Bank Rate since 1975 and saves it as charts/bank_rate.png."""

import os
from pathlib import Path

import duckdb
import matplotlib.pyplot as plt

os.chdir(Path(__file__).parent)

# IUDBEDR is the Bank of England code for the daily Bank Rate series.
con = duckdb.connect("data/warehouse.duckdb", read_only=True)
bank_rate = con.sql("""
    SELECT obs_date, value
    FROM staging.boe_series
    WHERE series_code = 'IUDBEDR'
    ORDER BY obs_date
""").df()
con.close()

plt.plot(bank_rate["obs_date"], bank_rate["value"])
plt.title("UK Bank Rate, 1975-2026")
Path("charts").mkdir(exist_ok=True)
plt.savefig("charts/bank_rate.png")
plt.show()
