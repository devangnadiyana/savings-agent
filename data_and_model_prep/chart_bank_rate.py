import os
# operating system functions, used to change folder
from pathlib import Path
# builds file and folder paths
import duckdb
# the database library
import matplotlib.pyplot as plt
# matplotlib is the charting library. pyplot is the part that draws charts, and plt is the short name everyone uses for it

os.chdir(Path(__file__).parent)
# move into the folder this script lives in, so data/ and charts/ are found wherever VS Code runs from

con = duckdb.connect("data/warehouse.duckdb")
# open the warehouse
bank_rate = con.sql("SELECT obs_date, value FROM staging.boe_series WHERE series_code = 'IUDBEDR' ORDER BY obs_date").df()
# every daily Bank Rate value, oldest first, as a pandas table
con.close()
# close the warehouse straight away, the data is in bank_rate now
print(bank_rate)
# shows the first and last rows, a quick check before drawing

plt.plot(bank_rate["obs_date"], bank_rate["value"])
# Draws a line: dates along the bottom (the x-axis), Bank Rate up the side (the y-axis).
# bank_rate["obs_date"] means "the obs_date column of the bank_rate table"; the same goes for "value".
plt.title("UK Bank Rate, 1975-2026")
# The title printed above the chart.
Path("charts").mkdir(exist_ok=True)
# makes the charts folder, does nothing if it already exists
plt.savefig("charts/bank_rate.png")
# saves the chart as an image in charts/, always before plt.show()
plt.show()
# Opens a window showing the chart. The script waits until you close the window.