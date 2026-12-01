import os
# operating system functions, used to change folder
from pathlib import Path
# builds file and folder paths

import duckdb
# the database library
import matplotlib.pyplot as plt
# the charting library, plt for short

from chart_style import AXIS, BLUE, INK, ORANGE, SECONDARY, new_chart, tidy
# the shared colours and helper functions from chart_style.py

os.chdir(Path(__file__).parent)
# move into the folder this script lives in, so data/ and charts/ are found wherever the script is run from
con = duckdb.connect("data/warehouse.duckdb", read_only=True)
# opens the warehouse without the right to change it
bands = con.sql("""
    SELECT
        savings_label,
        -- the savings band
        any_value(wave) AS wave,
        -- the name of the survey wave, the same on every row. any_value takes one of them
        CAST(100 * sum(weight) / sum(sum(weight)) OVER () AS DOUBLE) AS pct_of_households,
        -- the band's share of households, among those that stated a band
        CAST(100 * sum(weight * savings_midpoint) / sum(sum(weight * savings_midpoint)) OVER () AS DOUBLE) AS pct_of_cash
        -- the band's share of all the pounds
    FROM mart.households
    -- the survey with labels, built by build_marts.py
    WHERE stated_savings AND wave_order = (SELECT max(wave_order) FROM mart.households)
    -- households that stated a band, in the newest wave
    GROUP BY savings_label
    -- one row per band
    ORDER BY savings_label
    -- smallest band first
""").df()
# the result as a pandas table
con.close()
# the data is in pandas now, so the warehouse can be closed

top_band = bands.iloc[-1]
# the last row, the largest band
figure, (axis,) = new_chart(
    # a figure with one chart
    f"{top_band['pct_of_households']:.0f}% of households hold {top_band['pct_of_cash']:.0f}% of the cash savings",
    # the title states the finding for the largest band, read from the table
    f"Households that stated their cash savings, {top_band['wave']} survey. Pound shares use the middle of each band.",
    # the subtitle says who is counted and the one assumption behind the pound shares
    height=5.6,
    # a little taller than the default, to fit eight pairs of bars
)
# end of the call

positions = list(range(len(bands)))
# 0 to 7, one position down the chart per band
axis.barh([position - 0.17 for position in positions], bands["pct_of_households"], height=0.3, color=BLUE, label="Share of households")
# the upper bar of each pair. barh draws bars sideways, and height is how thick each bar is
axis.barh([position + 0.17 for position in positions], bands["pct_of_cash"], height=0.3, color=ORANGE, label="Share of all cash savings")
# the lower bar of each pair, in the second colour
for position, households, cash in zip(positions, bands["pct_of_households"], bands["pct_of_cash"]):
    # walks the bands, with both of each band's numbers
    axis.text(households + 0.8, position - 0.17, f"{households:.1f}%", va="center", fontsize=8.5, color=SECONDARY)
    # the value just past the end of the upper bar
    axis.text(cash + 0.8, position + 0.17, f"{cash:.1f}%", va="center", fontsize=8.5, color=SECONDARY)
    # the value just past the end of the lower bar
axis.set_yticks(positions, labels=[label[2:] for label in bands["savings_label"]])
# the band names down the side. label[2:] drops the digit and space each label starts with, which were only there for sorting
axis.invert_yaxis()
# puts the smallest band at the top
tidy(axis, "", grid_axis="x")
# the shared look, with guide lines running up and down because the bars run sideways
axis.tick_params(axis="y", labelcolor=INK, labelsize=9.5)
# the band names in dark text, a little larger than the axis numbers
axis.axvline(0, color=AXIS, linewidth=1)
# a line down the left, the level every bar starts from
axis.set_xlabel("% of the total", color=SECONDARY, fontsize=9)
# says what the numbers along the bottom are
axis.set_xlim(0, bands[["pct_of_households", "pct_of_cash"]].max().max() * 1.12)
# stretches the axis a little past the longest bar, so its value has room
axis.legend(loc="upper right", frameon=False, fontsize=9, labelcolor=INK)
# the box matching colours to names, in the corner the bars leave empty
figure.subplots_adjust(top=0.85, left=0.2, right=0.97, bottom=0.1)
# room at the top for the title, and on the left for the band names

Path("charts").mkdir(exist_ok=True)
# makes the charts folder if it is missing
plt.savefig("charts/savings_bands.png", dpi=150, facecolor=figure.get_facecolor())
# saves the picture with its background colour, always before show
plt.show()
# opens the chart window, close it to let the script finish
