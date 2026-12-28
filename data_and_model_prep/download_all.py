"""Downloads raw data to data/raw and writes data/raw/manifest.json.

Sources: Bank of England rate series, yield curves and NMG survey; ONS CPI; HMRC ISA tables.
Each file is validated before it replaces an existing copy.

    python download_all.py
"""

import datetime as dt
import json
import time
from pathlib import Path

import requests

RAW = Path("data/raw")
HEADERS = {"User-Agent": "savings-agent-data/0.1 (personal research project)"}
# Typed out because strftime("%b") depends on the locale.
MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
IADB = "https://www.bankofengland.co.uk/boeapps/database/_iadb-fromshowcolumns.asp"
BOE_MEDIA = "https://www.bankofengland.co.uk/-/media/boe/files/statistics"
ONS_CSV = (
    "https://www.ons.gov.uk/generator?format=csv"
    "&uri=/economy/inflationandpriceindices/timeseries"
)

# Short descriptions; the Bank's own titles are saved to boe/series_titles_raw.csv.
BOE_SERIES = {
    "IUDBEDR": "Bank Rate, daily",
    "IUMABEDR": "Bank Rate, monthly average",
    "IUDSOIA": "SONIA overnight rate, daily",
    "IUMB6VJ": "Advertised rate: instant access, incl. bonuses",
    "IUMB6VK": "Advertised rate: instant access, excl. bonuses",
    "IUMB6VL": "Advertised rate: variable cash ISA, incl. bonuses",
    "IUMB6VM": "Advertised rate: variable cash ISA, excl. bonuses",
    "IUMB6VN": "Advertised rate: 1-year fixed cash ISA",
    "IUMZID2": "Advertised rate: 2-year fixed cash ISA",
    "IUMWTFA": "Advertised rate: 1-year fixed bond",
    "IUMB6RH": "Advertised rate: 2-year fixed bond",
    "IUMB6RI": "Advertised rate: 3-year fixed bond",
    "CFMZ6IQ": "Rate earned: existing household sight deposits",
    "CFMZ6IW": "Rate earned: existing household time deposits",
    "CFMZ6IH": "Rate earned: new household time deposits",
}

# Path under data/raw -> source URL.
FILES = {
    "boe/yield_curves/glcnominalmonthedata.zip": f"{BOE_MEDIA}/yield-curves/glcnominalmonthedata.zip",
    "boe/yield_curves/oismonthedata.zip": f"{BOE_MEDIA}/yield-curves/oismonthedata.zip",
    "boe/yield_curves/glcnominalddata.zip": f"{BOE_MEDIA}/yield-curves/glcnominalddata.zip",
    "boe/yield_curves/oisddata.zip": f"{BOE_MEDIA}/yield-curves/oisddata.zip",
    "boe/nmg/nmg_2004_2011.xlsx": f"{BOE_MEDIA}/research-datasets/boe-nmg-household-survey-data-2004-11.xlsx",
    "boe/nmg/nmg_2011_2026.xlsx": f"{BOE_MEDIA}/research-datasets/boe-nmg-household-survey-data.xlsx",
    "ons/cpi_annual_rate_D7G7.csv": f"{ONS_CSV}/d7g7/mm23",
    "ons/cpi_index_D7BT.csv": f"{ONS_CSV}/d7bt/mm23",
    "hmrc/isa_tables_2025.ods": (
        "https://assets.publishing.service.gov.uk/media/68c94808c6df905ce7708427"
        "/Individual_Savings_Account_Tables_2025.ods"
    ),
}


def boe_date(day: dt.date) -> str:
    """Formats a date the way the Bank's database wants it, like 01/Jan/1975."""
    return f"{day.day:02d}/{MONTHS[day.month - 1]}/{day.year}"


def iadb_url(codes: str, start: dt.date, layout: str) -> str:
    """CSV download URL for the series codes, from start to today.

    layout is the CSVF option: "TN" data only, "TT" with series titles above.
    """
    return (
        f"{IADB}?csv.x=yes&Datefrom={boe_date(start)}"
        f"&Dateto={boe_date(dt.date.today())}"
        f"&SeriesCodes={codes}&UsingCodes=Y&CSVF={layout}"
    )


def looks_like_html(head: bytes) -> bool:
    """Says if the start of a download is a web page instead of data."""
    return b"<html" in head[:2000].lower() or head.lstrip().startswith(b"<")


def download(url: str, target: Path) -> int:
    """Downloads url to target and returns its size in bytes.

    Writes to a .part file, moved into place only after the checks pass.
    """
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_name(target.name + ".part")
    with requests.get(url, headers=HEADERS, timeout=300, stream=True) as response:
        response.raise_for_status()
        with partial.open("wb") as out:
            for chunk in response.iter_content(chunk_size=1 << 20):
                out.write(chunk)
    with partial.open("rb") as saved:
        head = saved.read(2000)
    # Servers can return an error page with status 200, so check the content too.
    if looks_like_html(head):
        partial.unlink()
        raise ValueError("server sent a web page instead of data")
    # zip, xlsx and ods are all zip archives, which start with PK.
    if target.suffix in {".zip", ".xlsx", ".ods"} and not head.startswith(b"PK"):
        partial.unlink()
        raise ValueError("file is not a valid zip/xlsx/ods")
    partial.replace(target)
    return target.stat().st_size


def check_boe_csv(path: Path, code: str) -> int:
    """Checks a series file has the header we expect and returns its row count."""
    lines = [
        line
        for line in path.read_text(encoding="utf-8-sig", errors="replace").splitlines()
        if line.strip()
    ]
    if not lines or not lines[0].strip('"').startswith("DATE") or code not in lines[0]:
        raise ValueError(
            f"unexpected first line: {lines[0][:80] if lines else 'empty file'!r}"
        )
    return len(lines) - 1


def main() -> None:
    """Downloads every file, prints one line per file and writes the manifest."""
    jobs = [
        (f"boe/series/{code}.csv", iadb_url(code, dt.date(1975, 1, 1), "TN"), code)
        for code in BOE_SERIES
    ]
    jobs.append(
        (
            "boe/series_titles_raw.csv",
            iadb_url(",".join(BOE_SERIES), dt.date(2025, 1, 1), "TT"),
            None,
        )
    )
    jobs += [(name, url, None) for name, url in FILES.items()]

    manifest = []
    for name, url, code in jobs:
        target = RAW / name
        entry = {
            "file": name,
            "url": url,
            "downloaded_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(
                timespec="seconds"
            ),
        }
        try:
            entry["bytes"] = download(url, target)
            if code:
                entry["rows"] = check_boe_csv(target, code)
                entry["description"] = BOE_SERIES[code]
            entry["ok"] = True
            detail = (
                f"{entry['rows']:>7} rows"
                if code
                else f"{entry['bytes'] / 1e6:>7.1f} MB"
            )
            print(f"OK    {name:<45} {detail}")
        except Exception as error:
            # Record the failure in the manifest and carry on.
            entry["ok"] = False
            entry["error"] = str(error)
            print(f"FAIL  {name:<45} {error}")
        manifest.append(entry)
        # Wait a second between requests to the Bank's database.
        if url.startswith(IADB):
            time.sleep(1)

    (RAW / "manifest.json").write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
    )
    failed = sum(not entry["ok"] for entry in manifest)
    print(
        f"\n{len(manifest) - failed} of {len(manifest)} downloaded."
        f" Details: {RAW / 'manifest.json'}"
    )


if __name__ == "__main__":
    main()
