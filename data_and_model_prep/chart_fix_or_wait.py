import os
# operating system functions, used to change folder
from pathlib import Path
# builds file and folder paths

import duckdb
# the database library
import matplotlib.pyplot as plt
# the charting library, plt for short

from chart_style import BLUE, INK, ORANGE, new_chart, tidy
# the shared colours and helper functions from chart_style.py

os.chdir(Path(__file__).parent)
# move into the folder this script lives in, so data/ and charts/ are found wherever the script is run from
con = duckdb.connect("data/warehouse.duckdb", read_only=True)
# opens the warehouse without the right to change it
results = con.sql("""
    SELECT month, CAST(wait_minus_fix_3m AS DOUBLE) AS gain
    -- the month the saver was deciding in, and what waiting 3 months earned minus what fixing earned, in pounds on £10,000
    FROM mart.fix_or_wait
    -- the backtest table built by build_marts.py
    WHERE wait_minus_fix_3m IS NOT NULL
    -- months where the result is known
    ORDER BY month
    -- oldest first
""").df()
# the result as a pandas table
con.close()
# the data is in pandas now, so the warehouse can be closed

waiting_won = results[results["gain"] > 0]
# the months where waiting earned more
fixing_won = results[results["gain"] <= 0]
# the months where fixing straight away earned more

figure, (axis,) = new_chart(
    # a figure with one chart
    f"Waiting 3 months before fixing beat fixing at once in {len(waiting_won)} of {len(results)} months",
    # the title states the finding, counted from the table
    "Interest gained or lost over the first 12 months on £10,000, by the month the saver was deciding",
    # the subtitle says what each bar is
)
# end of the call
axis.bar(fixing_won["month"], fixing_won["gain"], width=24, color=BLUE, label=f"Fixing at once earned more, {len(fixing_won)} months")
# one thin bar per month, pointing down. On a date axis the width is in days, and 24 leaves a sliver of space between months
axis.bar(waiting_won["month"], waiting_won["gain"], width=24, color=ORANGE, label=f"Waiting earned more, {len(waiting_won)} months")
# the months waiting won, pointing up, in the second colour
axis.axhline(0, color=INK, linewidth=0.8)
# a thin line at zero, where the two choices tie
tidy(axis, "waiting minus fixing, pounds on £10,000")
# the shared look, and the label up the side
axis.legend(loc="lower left", frameon=False, fontsize=9, labelcolor=INK)
# the box matching colours to names, with the counts in it
figure.subplots_adjust(top=0.84, left=0.09, right=0.97, bottom=0.08)
# leaves room at the top for the title and subtitle

Path("charts").mkdir(exist_ok=True)
# makes the charts folder if it is missing
plt.savefig("charts/fix_or_wait.png", dpi=150, facecolor=figure.get_facecolor())
# saves the picture with its background colour, always before show
plt.show()
# opens the chart window, close it to let the script finish
