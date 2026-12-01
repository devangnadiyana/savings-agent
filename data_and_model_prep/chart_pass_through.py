import os
# operating system functions, used to change folder
from pathlib import Path
# builds file and folder paths

import duckdb
# the database library
import matplotlib.pyplot as plt
# the charting library, plt for short

from chart_style import AQUA, BLUE, INK, ORANGE, SECONDARY, label_line_ends, new_chart, tidy
# the shared colours and the three helper functions from chart_style.py

os.chdir(Path(__file__).parent)
# move into the folder this script lives in, so data/ and charts/ are found wherever the script is run from
con = duckdb.connect("data/warehouse.duckdb", read_only=True)
# opens the warehouse without the right to change it
moves = con.sql("""
    SELECT month, bank_rate_move, bond_1y_move, ea_new_move, ea_existing_move
    -- the month, and how far each of the four rates has moved since November 2021
    FROM mart.pass_through
    -- the month by month table built by build_marts.py
    ORDER BY month
    -- oldest first, so the lines draw left to right
""").df()
# the result as a pandas table
bank_rate_rise, saver_rise, measured_at = con.sql("""
    SELECT CAST(bank_rate_move AS DOUBLE), CAST(product_move AS DOUBLE), end_month
    -- how far Bank Rate rose, how far existing easy access rose with it, and the month both are measured at
    FROM mart.pass_through_summary
    -- the summary table built by build_marts.py
    WHERE phase LIKE '1 %' AND product = 'ea_existing'
    -- the first phase, the rises up to the first full month at the peak. LIKE '1 %' matches any text that starts with 1 and a space
""").fetchone()
# fetchone gives the single row as three values, unpacked into three variables
con.close()
# the data is in Python now, so the warehouse can be closed

figure, (axis,) = new_chart(
    # starts a figure with one chart. (axis,) unpacks the list of one chart
    f"Bank Rate rose {bank_rate_rise:.2f} points. Existing easy access rose {saver_rise:.2f}.",
    # the title states the finding, with both numbers read from the warehouse
    f"Change in each rate since November 2021, in percentage points. The title is measured at {measured_at:%B %Y}.",
    # the subtitle says what is plotted and which month the title's numbers are from. %B %Y prints a date as the month name and the year
)
# end of the call

lines = [
    # the four lines: which column, what to call it, which colour
    ("bank_rate_move", "Bank Rate", SECONDARY),
    # the reference line, in grey so the three savings rates stand out against it
    ("bond_1y_move", "New 1 year bond", AQUA),
    # the rate that followed Bank Rate almost fully
    ("ea_new_move", "New easy access", ORANGE),
    # about half of the move
    ("ea_existing_move", "Existing easy access", BLUE),
    # the rate non switchers earn, about a third of the move
]
# end of the list
ends = []
# an empty list, where each line ends and what to write there
for column, name, colour in lines:
    # walks the four lines
    axis.plot(moves["month"], moves[column], color=colour, linewidth=2, label=name)
    # draws the line, 2 points thick, and gives it a name for the legend
    last = moves[column].iloc[-1]
    # the value in the newest month. iloc[-1] is the last row
    ends.append((moves["month"].iloc[-1], last, f"{name}  {last:+.2f}"))
    # where the line ends, and its label. :+.2f prints two decimals with a plus or minus sign

axis.axhline(0, color=INK, linewidth=0.8)
# a thin line at zero, the level every rate started from
tidy(axis, "points since November 2021")
# the shared look, and the label up the side
label_line_ends(axis, ends, gap=0.3)
# a label at the right hand end of each line, kept at least 0.3 points apart
axis.legend(loc="upper left", frameon=False, fontsize=9, labelcolor=INK)
# the box matching colours to names, with no border
figure.subplots_adjust(top=0.84, left=0.08, right=0.77, bottom=0.08)
# leaves room at the top for the title and subtitle, and on the right for the labels at the line ends

Path("charts").mkdir(exist_ok=True)
# makes the charts folder if it is missing
plt.savefig("charts/pass_through.png", dpi=150, facecolor=figure.get_facecolor())
# saves the picture with its background colour, always before show
plt.show()
# opens the chart window, close it to let the script finish
