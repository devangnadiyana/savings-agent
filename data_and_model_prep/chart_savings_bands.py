"""Draws how households and cash are spread across the savings bands.

This is the chart for finding 8. It reads the latest survey wave from
mart.households and saves charts/savings_bands.png.
"""

import os
from pathlib import Path

import duckdb
import matplotlib.pyplot as plt

from chart_style import AXIS, BLUE, INK, ORANGE, SECONDARY, new_chart, tidy

os.chdir(Path(__file__).parent)
con = duckdb.connect("data/warehouse.duckdb", read_only=True)
bands = con.sql("""
    SELECT
        savings_label,
        any_value(wave) AS wave,
        CAST(100 * sum(weight) / sum(sum(weight)) OVER () AS DOUBLE)
            AS pct_of_households,
        CAST(
            100 * sum(weight * savings_midpoint)
            / sum(sum(weight * savings_midpoint)) OVER ()
            AS DOUBLE
        ) AS pct_of_cash
    FROM mart.households
    WHERE stated_savings AND wave_order = (SELECT max(wave_order) FROM mart.households)
    GROUP BY savings_label
    ORDER BY savings_label
""").df()
con.close()

top_band = bands.iloc[-1]
figure, (axis,) = new_chart(
    f"{top_band['pct_of_households']:.0f}% of households hold "
    f"{top_band['pct_of_cash']:.0f}% of the cash savings",
    f"Households that stated their cash savings, {top_band['wave']} survey. "
    "Pound shares use the middle of each band.",
    height=5.6,
)

# Two bars per band, one above the other, each with its value written at the
# end.
positions = list(range(len(bands)))
axis.barh(
    [position - 0.17 for position in positions],
    bands["pct_of_households"],
    height=0.3,
    color=BLUE,
    label="Share of households",
)
axis.barh(
    [position + 0.17 for position in positions],
    bands["pct_of_cash"],
    height=0.3,
    color=ORANGE,
    label="Share of all cash savings",
)
for position, households, cash in zip(
    positions, bands["pct_of_households"], bands["pct_of_cash"]
):
    axis.text(
        households + 0.8,
        position - 0.17,
        f"{households:.1f}%",
        va="center",
        fontsize=8.5,
        color=SECONDARY,
    )
    axis.text(
        cash + 0.8,
        position + 0.17,
        f"{cash:.1f}%",
        va="center",
        fontsize=8.5,
        color=SECONDARY,
    )
# The labels start with a digit so they sort in band order. The digit is dropped
# when they're shown.
axis.set_yticks(positions, labels=[label[2:] for label in bands["savings_label"]])
axis.invert_yaxis()
tidy(axis, "", grid_axis="x")
axis.tick_params(axis="y", labelcolor=INK, labelsize=9.5)
axis.axvline(0, color=AXIS, linewidth=1)
axis.set_xlabel("% of the total", color=SECONDARY, fontsize=9)
axis.set_xlim(0, bands[["pct_of_households", "pct_of_cash"]].max().max() * 1.12)
axis.legend(loc="upper right", frameon=False, fontsize=9, labelcolor=INK)
figure.subplots_adjust(top=0.85, left=0.2, right=0.97, bottom=0.1)

Path("charts").mkdir(exist_ok=True)
plt.savefig("charts/savings_bands.png", dpi=150, facecolor=figure.get_facecolor())
plt.show()
