"""Draws what savers could earn against what they did earn since 2016.

Saves the chart as charts/rates_gap.png. This is the chart behind finding 1.
"""

import os
from pathlib import Path

import duckdb
import matplotlib.pyplot as plt

os.chdir(Path(__file__).parent)
con = duckdb.connect("data/warehouse.duckdb", read_only=True)

# The columns are named by their Bank of England series codes. IUDBEDR is Bank
# Rate, IUMWTFA is the 1 year fixed bond, IUMB6VJ is new easy access and CFMZ6IQ
# is what existing easy access accounts paid. The dates are the first and last
# month where every series has a value.
rates = con.sql("""
    SELECT month, IUDBEDR, IUMWTFA, IUMB6VJ, CFMZ6IQ
    FROM mart.monthly_rates
    WHERE month BETWEEN '2016-01-01' AND '2026-08-01'
    ORDER BY month
""").df()
con.close()

plt.plot(rates["month"], rates["IUDBEDR"], label="Bank Rate")
plt.plot(rates["month"], rates["IUMWTFA"], label="Advertised: 1-year fixed bond")
plt.plot(rates["month"], rates["IUMB6VJ"], label="Advertised: easy access")
plt.plot(rates["month"], rates["CFMZ6IQ"], label="Actually earned: easy access")
plt.title("What savers could earn vs what they did earn, 2016-2026")
plt.ylabel("%")
plt.legend()
Path("charts").mkdir(exist_ok=True)
plt.savefig("charts/rates_gap.png")
plt.show()
