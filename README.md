# Savings Agent

This is a project I'm building to work out how much money people in the UK lose by leaving their savings in low rate accounts. It's still a work in progress and I'm adding to it every day.

The bigger plan is a savings agent that tells people where their money should go and whether to fix now or wait. This repo has the data and modelling side of it, a small API on top and the start of the Java backend.

## What I found so far

Between 2021 and 2023 Bank Rate went up from 0.1% to 5.25%. Banks passed that rise on to new 1 year fixed bonds, which got to about 5.5%, but people with money sitting in their existing easy access accounts were only earning about 1.8%. So if you kept £10,000 in easy access instead of a 1 year bond you lost about £304 in 2023 alone. Back in 2021 it was only £16.

![What savers could earn against what they did earn](data_and_model_prep/charts/rates_gap.png)

The other charts are in the charts folder inside data_and_model_prep. They cover how slowly banks pass a rate rise on, a forecast of the easy access rate, a test of fixing now against waiting and who holds the cash.

## Where the data comes from

Everything is public and gets downloaded by the scripts. Bank Rate, savings rates and yield curves come from the Bank of England, along with their household survey. Inflation comes from the ONS and ISA numbers come from HMRC.

## What's in the repo

The data_and_model_prep folder is the pipeline. It downloads the data, loads it into a DuckDB database, builds the tables, runs the analysis and the forecast and draws the charts.

The api folder is a small FastAPI app that serves the results.

The savingsagent folder is the start of the Java backend. It's only a skeleton for now.

## How to run it

Install the libraries first

    cd data_and_model_prep
    pip install -r requirements.txt

Then run these in order

    python download_all.py
    python run_all.py

The first one downloads around 137 MB of data. The second one builds the database, prints the findings, runs the forecast and draws the charts.

To run the tests

    python -m pytest -q

To start the API

    cd ../api
    pip install -r requirements.txt
    python -m uvicorn main:app --reload

Then open http://127.0.0.1:8000/docs to try it.

## Where it's at

Done so far is the data pipeline, the findings, the forecast, the fix or wait test and the API. Next up is the Java backend.

## Copyright and ownership

© 2026 Devang Nadiyana. All rights reserved worldwide. Savings Agent is proprietary and is not open source. Nothing here may be copied, used, adapted or built on without my written permission. See LICENSE.txt for the terms.
