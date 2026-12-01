"""
NSE delivery data: download and parse the daily security-wise delivery file.

One file per trading day holds every stock: sec_bhavdata_full_DDMMYYYY.csv on nsearchives.nseindia.com.
Columns used: SYMBOL, SERIES, CLOSE_PRICE, TTL_TRD_QNTY, DELIV_QTY, DELIV_PER (names have stray spaces in the raw file).
fetch_day() returns (DataFrame or None, note). Never raises: a failed day is just reported.
"""
import io
from datetime import date, datetime, timedelta

import pandas as pd
import requests

URL = "https://nsearchives.nseindia.com/products/content/sec_bhavdata_full_{d}.csv"
HOME = "https://www.nseindia.com"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36",
    "Accept": "text/csv,application/csv,text/plain,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": "https://www.nseindia.com/all-reports",
}
KEEP_SERIES = ("EQ", "BE")


def parse(text):
    """Raw CSV text -> DataFrame[symbol, series, close, traded_qty, deliv_qty, deliv_pct] (EQ/BE only)."""
    df = pd.read_csv(io.StringIO(text), skipinitialspace=True)
    df.columns = [c.strip().upper() for c in df.columns]
    need = ["SYMBOL", "SERIES", "CLOSE_PRICE", "TTL_TRD_QNTY", "DELIV_QTY", "DELIV_PER"]
    miss = [c for c in need if c not in df.columns]
    if miss:
        raise ValueError(f"unexpected layout, missing columns {miss}; got {list(df.columns)[:15]}")
    df["SYMBOL"] = df["SYMBOL"].astype(str).str.strip()
    df["SERIES"] = df["SERIES"].astype(str).str.strip()
    df = df[df["SERIES"].isin(KEEP_SERIES)].copy()
    for c in need[2:]:
        df[c] = pd.to_numeric(df[c].astype(str).str.strip().replace({"-": None, "": None}), errors="coerce")
    out = df[need].rename(columns=dict(SYMBOL="symbol", SERIES="series", CLOSE_PRICE="close", TTL_TRD_QNTY="traded_qty",
                                       DELIV_QTY="deliv_qty", DELIV_PER="deliv_pct"))
    return out.reset_index(drop=True)


def fetch_day(d, session=None, timeout=30):
    """Download one day. d is a date. Returns (DataFrame|None, note)."""
    s = session or requests.Session()
    url = URL.format(d=d.strftime("%d%m%Y"))
    last = ""
    for attempt in (1, 2):
        try:
            if attempt == 2:      # second try: prime cookies from the NSE home page first
                s.get(HOME, headers=HEADERS, timeout=timeout)
            r = s.get(url, headers=HEADERS, timeout=timeout)
        except Exception as ex:
            last = f"request failed: {type(ex).__name__}: {str(ex)[:120]}"
            continue
        if r.status_code == 404:
            return None, "404 (holiday, weekend, or file not published yet)"
        if r.status_code != 200:
            last = f"HTTP {r.status_code}"
            continue
        if len(r.content) < 2000 or b"SYMBOL" not in r.content[:2000].upper():
            last = f"HTTP 200 but not the expected CSV ({len(r.content)} bytes, starts: {r.text[:80]!r})"
            continue
        try:
            return parse(r.text), f"ok, {len(r.content) // 1024} KB"
        except Exception as ex:
            return None, f"downloaded but could not parse: {ex}"
    return None, last


def recent_weekdays(n, end=None):
    """The last n weekdays up to and including `end` (default: today), newest first."""
    d = end or date.today()
    out = []
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d -= timedelta(days=1)
    return out
