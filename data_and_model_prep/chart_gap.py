import os
# operating system functions, used to change folder
from pathlib import Path
# builds file and folder paths
import duckdb
# the database library
import matplotlib.pyplot as plt
# the charting library, plt for short

os.chdir(Path(__file__).parent)
# work from the folder this script lives in
con = duckdb.connect("data/warehouse.duckdb")
# open the warehouse

rates = con.sql("""
    SELECT month, IUDBEDR, IUMWTFA, IUMB6VJ, CFMZ6IQ
    FROM mart.monthly_rates
    WHERE month BETWEEN '2016-01-01' AND '2026-08-01'
    ORDER BY month
""").df()
# four columns from the wide table, for the 128 complete months, as a pandas table
# IUDBEDR = Bank Rate, IUMWTFA = advertised 1-year bond, IUMB6VJ = advertised easy access,
# CFMZ6IQ = what people actually earn on money already in easy-access accounts
con.close()
# close the warehouse straight away, the data is in rates now

plt.plot(rates["month"], rates["IUDBEDR"], label="Bank Rate")
# One line for Bank Rate. 'label' is the name that appears in the key.
plt.plot(rates["month"], rates["IUMWTFA"], label="Advertised: 1-year fixed bond")
# A line for the rate banks advertise on a new 1-year bond.
plt.plot(rates["month"], rates["IUMB6VJ"], label="Advertised: easy access")
# A line for the rate banks advertise on a new easy-access account.
plt.plot(rates["month"], rates["CFMZ6IQ"], label="Actually earned: easy access")
# A line for what people really earn on easy-access money they already hold.
plt.title("What savers could earn vs what they did earn, 2016-2026")
# the title above the chart
plt.ylabel("%")
# the label on the side axis
plt.legend()
# the key that names each line
Path("charts").mkdir(exist_ok=True)
# makes the charts folder, does nothing if it already exists
plt.savefig("charts/rates_gap.png")
# saves the chart as an image in charts/, always before plt.show()
plt.show()
# opens the chart window, close it to let the script finish