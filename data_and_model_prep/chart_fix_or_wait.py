"""Draws the fix or wait backtest month by month.

This is the chart for finding 7. It reads mart.fix_or_wait and saves
charts/fix_or_wait.png.
"""

import os
from pathlib import Path

import duckdb
import matplotlib.pyplot as plt

from chart_style import BLUE, INK, ORANGE, new_chart, tidy

os.chdir(Path(__file__).parent)
con = duckdb.connect("data/warehouse.duckdb", read_only=True)
results = con.sql("""
    SELECT month, CAST(wait_minus_fix_3m AS DOUBLE) AS gain
    FROM mart.fix_or_wait
    WHERE wait_minus_fix_3m IS NOT NULL
    ORDER BY month
""").df()
con.close()

waiting_won = results[results["gain"] > 0]
fixing_won = results[results["gain"] <= 0]

figure, (axis,) = new_chart(
    "Waiting 3 months before fixing beat fixing at once in "
    f"{len(waiting_won)} of {len(results)} months",
    "Interest gained or lost over the first 12 months on £10,000, by the month "
    "the saver was deciding",
)
# On a date axis the bar width is in days. 24 leaves a gap between the months.
axis.bar(
    fixing_won["month"],
    fixing_won["gain"],
    width=24,
    color=BLUE,
    label=f"Fixing at once earned more, {len(fixing_won)} months",
)
axis.bar(
    waiting_won["month"],
    waiting_won["gain"],
    width=24,
    color=ORANGE,
    label=f"Waiting earned more, {len(waiting_won)} months",
)
axis.axhline(0, color=INK, linewidth=0.8)
tidy(axis, "waiting minus fixing, pounds on £10,000")
axis.legend(loc="lower left", frameon=False, fontsize=9, labelcolor=INK)
figure.subplots_adjust(top=0.84, left=0.09, right=0.97, bottom=0.08)

Path("charts").mkdir(exist_ok=True)
plt.savefig("charts/fix_or_wait.png", dpi=150, facecolor=figure.get_facecolor())
plt.show()
