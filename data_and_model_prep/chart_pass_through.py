"""Draws how far each rate has moved since November 2021.

This is the chart for findings 3 to 5. It reads mart.pass_through and
mart.pass_through_summary and saves charts/pass_through.png.
"""

import os
from pathlib import Path

import duckdb
import matplotlib.pyplot as plt

from chart_style import (
    AQUA,
    BLUE,
    INK,
    ORANGE,
    SECONDARY,
    label_line_ends,
    new_chart,
    tidy,
)

os.chdir(Path(__file__).parent)
con = duckdb.connect("data/warehouse.duckdb", read_only=True)
moves = con.sql("""
    SELECT month, bank_rate_move, bond_1y_move, ea_new_move, ea_existing_move
    FROM mart.pass_through
    ORDER BY month
""").df()
# The numbers for the title come from phase 1 of the summary table, which is the
# rises up to the first full month at the peak.
bank_rate_rise, saver_rise, measured_at = con.sql("""
    SELECT CAST(bank_rate_move AS DOUBLE), CAST(product_move AS DOUBLE), end_month
    FROM mart.pass_through_summary
    WHERE phase LIKE '1 %' AND product = 'ea_existing'
""").fetchone()
con.close()

figure, (axis,) = new_chart(
    f"Bank Rate rose {bank_rate_rise:.2f} points. "
    f"Existing easy access rose {saver_rise:.2f}.",
    "Change in each rate since November 2021, in percentage points. "
    f"The title is measured at {measured_at:%B %Y}.",
)

lines = [
    ("bank_rate_move", "Bank Rate", SECONDARY),
    ("bond_1y_move", "New 1 year bond", AQUA),
    ("ea_new_move", "New easy access", ORANGE),
    ("ea_existing_move", "Existing easy access", BLUE),
]
ends = []
for column, name, colour in lines:
    axis.plot(moves["month"], moves[column], color=colour, linewidth=2, label=name)
    last = moves[column].iloc[-1]
    ends.append((moves["month"].iloc[-1], last, f"{name}  {last:+.2f}"))

axis.axhline(0, color=INK, linewidth=0.8)
tidy(axis, "points since November 2021")
label_line_ends(axis, ends, gap=0.3)
axis.legend(loc="upper left", frameon=False, fontsize=9, labelcolor=INK)
# The right hand margin holds the labels at the ends of the lines.
figure.subplots_adjust(top=0.84, left=0.08, right=0.77, bottom=0.08)

Path("charts").mkdir(exist_ok=True)
plt.savefig("charts/pass_through.png", dpi=150, facecolor=figure.get_facecolor())
plt.show()
