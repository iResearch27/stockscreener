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


# ============================================================
# History and metrics
# ============================================================
import os

import numpy as np

HIST_COLS = ["date", "symbol", "series", "close", "traded_qty", "deliv_qty", "deliv_pct"]
KEEP_SESSIONS = 45          # sessions kept in the history file
LOOKBACK_WEEKDAYS = 32      # weekdays checked for missing days on each run (first run backfills about 30 sessions)
WINDOW = 20                 # sessions behind the accumulation/distribution reading
MIN_SESSIONS = 10           # fewer than this: no reading
MIN_SIDE_DAYS = 3           # needs at least this many up days and down days in the window
ACC_RATIO = 1.6             # delivered quantity on up days / on down days at or above this: accumulation (about the top quarter of a typical list; the median is 1.26)
DIST_RATIO = 1 / 1.3        # at or below this: distribution
CAP_X = 3.0               # for the up/down ratio, no single day counts for more than this many times the stock's median delivered quantity
SPIKE_X = 4.0             # latest day at or above this many times the 20-day average: flagged in the email
MIN_TRADED_VALUE = 25e5     # median daily traded value (rupees) below this: too thin to read


def load_history(path):
    if not os.path.exists(path):
        return pd.DataFrame(columns=HIST_COLS)
    h = pd.read_csv(path, dtype={"date": str, "symbol": str, "series": str})
    return h.reindex(columns=HIST_COLS)


def update_history(symbols, path, today=None, keep=KEEP_SESSIONS, lookback=LOOKBACK_WEEKDAYS, log=print):
    """Download the delivery files for days missing from the history, keep only `symbols`, trim, save. Returns (history, info).
    Never raises: on any failure returns whatever history exists."""
    info = dict(new_days=0, failed=0, latest="", note="")
    try:
        want = {str(s).replace(".NS", "").strip() for s in symbols}
        hist = load_history(path)
        have = set(hist["date"].unique())
        sess = requests.Session()
        frames = []
        for d in recent_weekdays(lookback, today):
            ds = d.strftime("%Y-%m-%d")
            if ds in have:
                continue
            df, note = fetch_day(d, sess)
            if df is None:
                if not note.startswith("404"):
                    info["failed"] += 1
                    log(f"  delivery {ds}: {note}")
                continue
            df = df[df["symbol"].isin(want)].copy()
            df.insert(0, "date", ds)
            # EQ wins over BE when both exist for a symbol
            df = df.sort_values("series").drop_duplicates(["date", "symbol"], keep="first")
            frames.append(df)
            info["new_days"] += 1
        if frames:
            hist = pd.concat([hist] + frames, ignore_index=True)
        if len(hist):
            keep_dates = sorted(hist["date"].unique())[-keep:]
            hist = hist[hist["date"].isin(keep_dates)].sort_values(["date", "symbol"]).reset_index(drop=True)
            info["latest"] = hist["date"].max()
            if frames:
                hist.to_csv(path, index=False)
        log(f"Delivery history: {info['new_days']} new days, {len(hist['date'].unique()) if len(hist) else 0} sessions kept, latest {info['latest'] or 'none'}")
        return hist, info
    except Exception as ex:
        info["note"] = f"{type(ex).__name__}: {ex}"
        log(f"Delivery history failed: {info['note']}")
        try:
            return load_history(path), info
        except Exception:
            return pd.DataFrame(columns=HIST_COLS), info


def metrics_for(h, window=WINDOW):
    """h: history rows of ONE symbol, any order. Returns dict of delivery readings (NaN / '' when there is too little data)."""
    out = dict(deliv_asof="", deliv_pct=np.nan, deliv_qty_x=np.nan, deliv_updown=np.nan, deliv_label="")
    h = h.sort_values("date").drop_duplicates("date").tail(window + 1)
    if len(h) < MIN_SESSIONS:
        return out
    h = h.copy()
    h["chg"] = h["close"].diff()
    last = h.iloc[-1]
    out["deliv_asof"] = str(last["date"])
    out["deliv_pct"] = last["deliv_pct"]
    base = h["deliv_qty"].iloc[:-1].dropna()
    if len(base) >= MIN_SESSIONS - 1 and base.mean() > 0 and pd.notna(last["deliv_qty"]):
        out["deliv_qty_x"] = float(last["deliv_qty"] / base.mean())
    traded_value = (h["close"] * h["traded_qty"]).median()
    if not traded_value >= MIN_TRADED_VALUE:
        out["deliv_label"] = "thin"
        return out
    d = h.dropna(subset=["deliv_qty", "chg"])
    med = h["deliv_qty"].median()
    if med and med > 0:        # a one-off block or index-rebalance day must not decide the reading
        d = d.assign(deliv_qty=d["deliv_qty"].clip(upper=CAP_X * med))
    up, dn = d[d["chg"] > 0], d[d["chg"] < 0]
    if len(up) >= MIN_SIDE_DAYS and len(dn) >= MIN_SIDE_DAYS and dn["deliv_qty"].mean() > 0:
        r = float(up["deliv_qty"].mean() / dn["deliv_qty"].mean())
        out["deliv_updown"] = r
        out["deliv_label"] = "Accumulation" if r >= ACC_RATIO else ("Distribution" if r <= DIST_RATIO else "Neutral")
    return out
