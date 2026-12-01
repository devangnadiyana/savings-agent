"""Draws existing easy access against inflation since 2016.

Saves the chart as charts/real_return.png. This is the chart behind finding 2.
"""

import os
from pathlib import Path

import duckdb
import matplotlib.pyplot as plt

os.chdir(Path(__file__).parent)
con = duckdb.connect("data/warehouse.duckdb", read_only=True)

# CFMZ6IQ is the rate existing easy access accounts paid. The real return is
# that rate minus inflation. Below zero means the money bought less after a year
# than it did before.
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
