import os
# operating system functions, used to change folder and to read the settings the scripts inherit
import subprocess
# runs another program and waits for it to finish
import sys
# gives the path of the Python that is running this script
import time
# used to time each step
from pathlib import Path
# builds file and folder paths

os.chdir(Path(__file__).parent)
# move into the folder this script lives in, so every script below is found wherever this one is run from

# One command that rebuilds the whole project from the raw files: the warehouse, the findings, the files the API reads, and the charts.
# It does not download anything. Run downloadFiles.py first on a machine that has no data/raw folder yet.

STEPS = [
    # the scripts in the order they must run, each with a line saying what it does
    ("load_series.py", "raw Bank of England and ONS files into the warehouse"),
    # builds staging.boe_series, boe_monthly, cpi, cpi_index and the two original mart tables
    ("load_ois.py", "the OIS curve, the market's forecast of Bank Rate"),
    # builds staging.ois_curve from three Excel files inside a zip
    ("load_survey.py", "the household survey and the HMRC cash ISA table, about a minute"),
    # builds staging.nmg and staging.isa_cash
    ("build_marts.py", "the tables every question reads"),
    # builds the seven newer mart tables, and needs the three loaders above to have run
    ("explore.py", "phase 1: checks, findings 1 and 2"),
    # prints only, changes nothing
    ("pass_through.py", "phase 2: findings 3, 4 and 5"),
    # prints only
    ("forecast.py", "phase 3: finding 6, and saves the model for the API"),
    # prints, and writes serving/forecast.json and two files for the forecast chart
    ("backtest_fix_or_wait.py", "phase 4: finding 7"),
    # prints only
    ("customer.py", "phase 5: finding 8"),
    # prints only
    ("build_serving.py", "the small files the API reads"),
    # writes the other four files in serving/
    ("chart_bank_rate.py", "chart: Bank Rate since 1975"),
    # saves charts/bank_rate.png
    ("chart_gap.py", "chart: what savers could earn against what they did earn"),
    # saves charts/rates_gap.png
    ("chart_real_return.py", "chart: existing easy access against inflation"),
    # saves charts/real_return.png
    ("chart_pass_through.py", "chart: how far each rate moved"),
    # saves charts/pass_through.png
    ("chart_forecast.py", "chart: the forecast tests"),
    # saves charts/forecast.png, and needs forecast.py to have run
    ("chart_fix_or_wait.py", "chart: the fix or wait backtest"),
    # saves charts/fix_or_wait.png
    ("chart_savings_bands.py", "chart: who holds the cash"),
    # saves charts/savings_bands.png
]
# end of the list of steps

settings = dict(os.environ, MPLBACKEND="Agg", PYTHONIOENCODING="utf-8")
# a copy of this program's settings with two added. MPLBACKEND=Agg tells the charting library to save pictures without opening a window, so the run does not stop and wait at every chart
# PYTHONIOENCODING=utf-8 lets the scripts print the £ sign and the lines DuckDB draws round its tables even when the output is sent to a file

started_all = time.time()
# the time the whole run started
for script, what in STEPS:
    # walks the steps in order
    print("\n" + "=" * 90, flush=True)
    # a line of equals signs to separate the steps. flush=True prints it straight away, before the step's own output
    print(script, "-", what, flush=True)
    # which step is running and what it does
    print("=" * 90, flush=True)
    # a second line of equals signs
    started = time.time()
    # the time this step started
    subprocess.run([sys.executable, script], check=True, env=settings)
    # runs the script with the same Python as this one. check=True stops the whole run with an error if the step fails, so a later step never runs on half built tables
    print(f"({script} took {time.time() - started:.0f} seconds)", flush=True)
    # how long the step took

print(f"\nall {len(STEPS)} steps finished in {time.time() - started_all:.0f} seconds")
# the whole run worked
