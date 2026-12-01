import os
# operating system functions, used to change folder
from pathlib import Path
# builds file and folder paths

import matplotlib.pyplot as plt
# the charting library, plt for short
import pandas as pd
# the table library, used to read the two files forecast.py saved

from chart_style import BLUE, INK, MUTED, new_chart, tidy
# the shared colours and helper functions from chart_style.py

os.chdir(Path(__file__).parent)
# move into the folder this script lives in, so data/ and charts/ are found wherever the script is run from

one_month = pd.read_csv("data/forecast_walkforward.csv", parse_dates=["target_month"])
# the one month ahead test, one row per forecast. parse_dates turns the text dates into real dates. Run forecast.py first
twelve_months = pd.read_csv("data/forecast_twelve_months.csv", parse_dates=["month"])
# the twelve month ahead test, one row per forecast
twelve_months["target_month"] = twelve_months["month"] + pd.DateOffset(months=12)
# the month each twelve month forecast was about, a year after it was made

naive_miss = one_month["naive_error"].mean()
# the average one month miss of assuming no change
model_miss = one_month["line_error"].mean()
# the average one month miss of the pass through model
long_naive_miss = (twelve_months["actual"] - twelve_months["naive"]).abs().mean()
# the average twelve month miss of assuming no change
long_model_miss = (twelve_months["actual"] - twelve_months["model_market"]).abs().mean()
# the average twelve month miss of the model fed the market's Bank Rate path

figure, (top, bottom) = new_chart(
    # a figure with two charts, one above the other
    f"Average miss one month ahead: model {model_miss:.3f} points, no change {naive_miss:.3f}",
    # the title states the finding, with both numbers worked out from the file
    "Forecasts of the existing easy access rate, each made using only what was known at the time",
    # the subtitle says what is plotted
    rows=2,
    # two charts
    height=3.9,
    # each 3.9 inches tall
)
# end of the call

top.plot(one_month["target_month"], one_month["naive_error"], color=MUTED, linewidth=2, label=f"Assuming no change, average miss {naive_miss:.3f}")
# the miss of the naive forecast in each month, in grey because it is the yardstick
top.plot(one_month["target_month"], one_month["line_error"], color=BLUE, linewidth=2, label=f"Pass through model, average miss {model_miss:.3f}")
# the miss of the model in each month
tidy(top, "miss, in points")
# the shared look, and the label up the side
top.set_title("One month ahead: the size of the miss each month", loc="left", fontsize=10, color=INK)
# a small heading for the top chart
top.legend(loc="upper right", frameon=False, fontsize=9, labelcolor=INK)
# the box matching colours to names, with the averages in it

bottom.plot(twelve_months["target_month"], twelve_months["actual"], color=INK, linewidth=2, label="What the rate turned out to be")
# the actual rate, in near black
bottom.plot(twelve_months["target_month"], twelve_months["naive"], color=MUTED, linewidth=2, label=f"Assuming no change for a year, average miss {long_naive_miss:.2f}")
# the naive forecast made a year earlier
bottom.plot(twelve_months["target_month"], twelve_months["model_market"], color=BLUE, linewidth=2, label=f"Model on the market's Bank Rate path, average miss {long_model_miss:.2f}")
# the model's forecast made a year earlier. A month with no market path would leave a gap in the line
tidy(bottom, "existing easy access, %")
# the shared look, and the label up the side
bottom.set_title("Twelve months ahead: forecasts made a year earlier, against what happened", loc="left", fontsize=10, color=INK)
# a small heading for the bottom chart
bottom.legend(loc="lower right", frameon=False, fontsize=9, labelcolor=INK)
# the box matching colours to names, in the corner the lines leave empty
figure.subplots_adjust(top=0.86, left=0.08, right=0.97, bottom=0.06, hspace=0.32)
# room for the title at the top, and a gap between the two charts

Path("charts").mkdir(exist_ok=True)
# makes the charts folder if it is missing
plt.savefig("charts/forecast.png", dpi=150, facecolor=figure.get_facecolor())
# saves the picture with its background colour, always before show
plt.show()
# opens the chart window, close it to let the script finish
