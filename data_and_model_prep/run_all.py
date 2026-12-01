"""Runs the whole project from the raw files in one go.

It loads the raw files into the warehouse, builds the mart tables, prints the
findings, writes the files the API reads and draws the charts.

It doesn't download anything. If there is no data/raw folder yet, run
download_all.py first.

    python run_all.py
"""

import os
import subprocess
import sys
import time
from pathlib import Path

os.chdir(Path(__file__).parent)

# Each step is a script and what it does. The order matters because each step
# reads what the ones before it built.
STEPS = [
    ("load_series.py", "raw Bank of England and ONS files into the warehouse"),
    ("load_ois.py", "the OIS curve, the market's forecast of Bank Rate"),
    (
        "load_survey.py",
        "the household survey and the HMRC cash ISA table, about a minute",
    ),
    ("build_marts.py", "the tables every question reads"),
    ("explore.py", "phase 1: checks, findings 1 and 2"),
    ("pass_through.py", "phase 2: findings 3, 4 and 5"),
    ("forecast.py", "phase 3: finding 6, and saves the model for the API"),
    ("backtest_fix_or_wait.py", "phase 4: finding 7"),
    ("customer.py", "phase 5: finding 8"),
    ("build_serving.py", "the small files the API reads"),
    ("chart_bank_rate.py", "chart: Bank Rate since 1975"),
    ("chart_gap.py", "chart: what savers could earn against what they did earn"),
    ("chart_real_return.py", "chart: existing easy access against inflation"),
    ("chart_pass_through.py", "chart: how far each rate moved"),
    ("chart_forecast.py", "chart: the forecast tests"),
    ("chart_fix_or_wait.py", "chart: the fix or wait backtest"),
    ("chart_savings_bands.py", "chart: who holds the cash"),
]

# Each step runs as its own Python process. Agg makes matplotlib save the charts
# without opening a window. UTF-8 keeps the pound sign and the table borders
# readable when the output is saved to a file.
settings = dict(os.environ, MPLBACKEND="Agg", PYTHONIOENCODING="utf-8")

started_all = time.time()
for script, what in STEPS:
    print("\n" + "=" * 90, flush=True)
    print(script, "-", what, flush=True)
    print("=" * 90, flush=True)
    started = time.time()
    # check=True stops the whole run at the first step that fails, so later
    # steps never read half built tables.
    subprocess.run([sys.executable, script], check=True, env=settings)
    print(f"({script} took {time.time() - started:.0f} seconds)", flush=True)

print(f"\nall {len(STEPS)} steps finished in {time.time() - started_all:.0f} seconds")
