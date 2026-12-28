"""Existing easy access rate vs inflation since 2016 (finding 2) -> charts/real_return.png."""

import os
from pathlib import Path

import duckdb
import matplotlib.pyplot as plt

os.chdir(Path(__file__).parent)
con = duckdb.connect("data/warehouse.duckdb", read_only=True)

# Real return: CFMZ6IQ (existing easy access) minus CPI inflation.
df = con.sql("""
    SELECT
        month,
        CFMZ6IQ,
        cpi_annual_rate,
        CFMZ6IQ - cpi_annual_rate AS real_return
    FROM mart.monthly_rates_cpi
    WHERE month BETWEEN '2016-01-01' AND '2026-08-01'
    ORDER BY month
""").df()
con.close()

plt.plot(df["month"], df["CFMZ6IQ"], label="Existing easy access")
plt.plot(df["month"], df["cpi_annual_rate"], label="Inflation")
plt.plot(df["month"], df["real_return"], label="Real return")
plt.axhline(0, color="black")
plt.legend()
plt.title("Existing easy access savers vs inflation, 2016 to 2026")
plt.ylabel("% a year")
Path("charts").mkdir(exist_ok=True)
plt.savefig("charts/real_return.png", dpi=150)
plt.show()
