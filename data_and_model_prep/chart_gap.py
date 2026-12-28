"""What savers could earn vs what they did earn since 2016 (finding 1) -> charts/rates_gap.png."""

import os
from pathlib import Path

import duckdb
import matplotlib.pyplot as plt

os.chdir(Path(__file__).parent)
con = duckdb.connect("data/warehouse.duckdb", read_only=True)

# IUDBEDR Bank Rate, IUMWTFA 1-year bond, IUMB6VJ new easy access, CFMZ6IQ existing easy
# access. Dates span the months where every series has a value.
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
