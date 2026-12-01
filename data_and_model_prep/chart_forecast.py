"""Draws how the forecast did in its tests.

This is the chart for finding 6. It reads the two csv files that forecast.py
writes to data/ and saves charts/forecast.png, so run forecast.py first.
"""

import os
from pathlib import Path

import matplotlib.pyplot as plt
import pandas as pd

from chart_style import BLUE, INK, MUTED, new_chart, tidy

os.chdir(Path(__file__).parent)

one_month = pd.read_csv("data/forecast_walkforward.csv", parse_dates=["target_month"])
twelve_months = pd.read_csv("data/forecast_twelve_months.csv", parse_dates=["month"])
# Each twelve month forecast is plotted at the month it was forecasting.
twelve_months["target_month"] = twelve_months["month"] + pd.DateOffset(months=12)

naive_miss = one_month["naive_error"].mean()
model_miss = one_month["line_error"].mean()
long_naive_miss = (twelve_months["actual"] - twelve_months["naive"]).abs().mean()
long_model_miss = (twelve_months["actual"] - twelve_months["model_market"]).abs().mean()

figure, (top, bottom) = new_chart(
    f"Average miss one month ahead: model {model_miss:.3f} points, "
    f"no change {naive_miss:.3f}",
    "Forecasts of the existing easy access rate, each made using only what was "
    "known at the time",
    rows=2,
    height=3.9,
)

top.plot(
    one_month["target_month"],
    one_month["naive_error"],
    color=MUTED,
    linewidth=2,
    label=f"Assuming no change, average miss {naive_miss:.3f}",
)
top.plot(
    one_month["target_month"],
    one_month["line_error"],
    color=BLUE,
    linewidth=2,
    label=f"Pass through model, average miss {model_miss:.3f}",
)
tidy(top, "miss, in points")
top.set_title(
    "One month ahead: the size of the miss each month",
    loc="left",
    fontsize=10,
    color=INK,
)
top.legend(loc="upper right", frameon=False, fontsize=9, labelcolor=INK)

bottom.plot(
    twelve_months["target_month"],
    twelve_months["actual"],
    color=INK,
    linewidth=2,
    label="What the rate turned out to be",
)
bottom.plot(
    twelve_months["target_month"],
    twelve_months["naive"],
    color=MUTED,
    linewidth=2,
    label=f"Assuming no change for a year, average miss {long_naive_miss:.2f}",
)
bottom.plot(
    twelve_months["target_month"],
    twelve_months["model_market"],
    color=BLUE,
    linewidth=2,
    label=f"Model on the market's Bank Rate path, average miss {long_model_miss:.2f}",
)
tidy(bottom, "existing easy access, %")
bottom.set_title(
    "Twelve months ahead: forecasts made a year earlier, against what happened",
    loc="left",
    fontsize=10,
    color=INK,
)
bottom.legend(loc="lower right", frameon=False, fontsize=9, labelcolor=INK)
figure.subplots_adjust(top=0.86, left=0.08, right=0.97, bottom=0.06, hspace=0.32)

Path("charts").mkdir(exist_ok=True)
plt.savefig("charts/forecast.png", dpi=150, facecolor=figure.get_facecolor())
plt.show()
