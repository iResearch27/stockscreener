"""
Run Lane 2 end to end.

    python -m engine.run_lane2 --fv fair_values.csv                  # prices from Yahoo (needs yfinance), results in ./results
    python -m engine.run_lane2 --fv fair_values.csv --prices-dir dir  # offline: dir/TCS.csv per stock (Date, Open, High, Low, Close, Volume)

Writes results/lane2.csv, lane2_summary.json, lane2_state.csv and lane2_log.csv. Fundamentals, delivery and results dates are read
from the existing trackers' files when present (results/shortlist.csv, universe_shortlist.csv, setups.csv, earnings.csv).
Run from the repository root, after the NSE close (the partial-bar guard drops a bar built before 15:45 IST).
"""
import argparse
import json
import os
import sys

import numpy as np
import pandas as pd

from . import signal_log
from .config import CFG
from .lane2 import load_fair_values, run_lane2
from .symbols import display

MIN_COVERAGE = 0.85


def load_fundamentals(res_dir):
    """Quality, earnings and valuation for each stock, from the Combined Shortlist files. Two layouts are understood: the raw
    results/shortlist.csv (ticker, grade, score, earn, tag, premium) and the emailed CSV (Ticker, Quality grade, Earnings result, ...)."""
    frames = []
    for f in ("shortlist.csv", "universe_shortlist.csv"):
        p = os.path.join(res_dir, f)
        if os.path.exists(p):
            frames.append(pd.read_csv(p, dtype=str, keep_default_na=False))
    if not frames:
        return None
    d = pd.concat(frames, ignore_index=True)
    ren = {"ticker": "symbol", "Ticker": "symbol", "grade": "quality_grade", "Quality grade": "quality_grade", "score": "quality_score",
           "Quality score": "quality_score", "earn": "earnings", "Earnings result": "earnings", "tag": "valuation_tag",
           "Valuation tag": "valuation_tag", "premium": "premium_vs_peers", "Premium vs peers": "premium_vs_peers"}
    d = d.rename(columns={k: v for k, v in ren.items() if k in d.columns})
    d = d.loc[:, ~d.columns.duplicated()]
    if "symbol" not in d.columns:
        return None
    d["symbol"] = d["symbol"].map(display)
    if "premium_vs_peers" in d.columns:                  # raw file holds a number (percent); the emailed one already has a % sign
        def pct(x):
            try:
                return f"{float(x):+.0f}%"
            except (TypeError, ValueError):
                return x
        d["premium_vs_peers"] = d["premium_vs_peers"].map(pct)
    keep = ["quality_grade", "quality_score", "earnings", "valuation_tag", "premium_vs_peers"]
    keep = [c for c in keep if c in d.columns]
    d[keep] = d[keep].replace("", "n/a")
    return d.drop_duplicates("symbol", keep="last").set_index("symbol")[keep]


def load_delivery(res_dir):
    p = os.path.join(res_dir, "setups.csv")
    if not os.path.exists(p):
        return None
    d = pd.read_csv(p, dtype=str, keep_default_na=False)
    if "deliv_label" not in d.columns:
        return None
    return {display(t): lab for t, lab in zip(d["ticker"], d["deliv_label"]) if lab}


def load_results_dates(res_dir):
    for f in ("earnings.csv",):
        p = os.path.join(res_dir, f)
        if os.path.exists(p):
            d = pd.read_csv(p, keep_default_na=False)
            tc = "ticker" if "ticker" in d.columns else ("Ticker" if "Ticker" in d.columns else None)
            if tc and "next_date" in d.columns:
                nd = pd.to_datetime(d["next_date"], errors="coerce")
                return {display(t): x for t, x in zip(d[tc], nd) if pd.notna(x)}
    return None


def read_prices_dir(path, symbols):
    data = {}
    for s in symbols:
        for name in (display(s), s):
            f = os.path.join(path, name + ".csv")
            if os.path.exists(f):
                df = pd.read_csv(f, index_col=0, parse_dates=True).sort_index()
                data[s] = df[["Open", "High", "Low", "Close", "Volume"]].dropna(subset=["Close"])
                break
    return data


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--fv", required=True, help="fair-value list: Stock Symbol, Stock Name, Fair Price, Analysis Date")
    ap.add_argument("--out", default="results")
    ap.add_argument("--prices-dir", help="offline prices, one CSV per stock; default is Yahoo via momentum_tracker.fetch_data")
    ap.add_argument("--no-log", action="store_true", help="do not update the forward-test log")
    args = ap.parse_args(argv)
    os.makedirs(args.out, exist_ok=True)

    fv, problems = load_fair_values(args.fv)
    for p in problems:
        print("Fair-value list:", p)
    symbols = list(fv["symbol"])
    print(f"{len(symbols)} stocks in the fair-value list")
    nifty = None
    if args.prices_dir:
        prices = read_prices_dir(args.prices_dir, symbols)
        bench = os.path.join(args.prices_dir, "NIFTY.csv")
        if os.path.exists(bench):
            nifty = pd.read_csv(bench, index_col=0, parse_dates=True).sort_index()["Close"]
    else:
        import momentum_tracker as m                      # the existing trackers' downloader (needs yfinance)
        prices = m.fetch_data(symbols, min_rows=CFG.min_rows)
        try:
            nifty = m.fetch_benchmark()["Close"]
        except Exception as ex:
            print("Nifty not available, relative strength left blank:", ex)
    if len(prices) < MIN_COVERAGE * len(symbols):
        print(f"Only {len(prices)} of {len(symbols)} stocks have prices (Yahoo throttled?). Keeping the previous results; run again later.")
        return 1

    out, summary = run_lane2(fv, prices, CFG, fundamentals=load_fundamentals(args.out), delivery=load_delivery(args.out),
                             results=load_results_dates(args.out), nifty=nifty)
    out.to_csv(os.path.join(args.out, "lane2.csv"), index=False)
    with open(os.path.join(args.out, "lane2_summary.json"), "w") as fh:
        json.dump(summary, fh, indent=2, default=str)

    state_path = os.path.join(args.out, "lane2_state.csv")
    prev = {}
    if os.path.exists(state_path):
        ps = pd.read_csv(state_path, dtype=str, keep_default_na=False)
        prev = {s: (int(g) if g else None) for s, g in zip(ps["symbol"], ps["group"])}
    if not args.no_log:
        log, new = signal_log.update_log(signal_log.load_log(os.path.join(args.out, "lane2_log.csv")), prices, out, prev, summary["run_date"])
        log.to_csv(os.path.join(args.out, "lane2_log.csv"), index=False)
        print("New Group 1 signals logged:", new)
    out[["symbol", "group"]].assign(group=lambda d: d["group"].astype(object).where(d["group"].notna(), "")).to_csv(state_path, index=False)
    print(json.dumps({k: summary[k] for k in ("n_fair_value", "n_analysed", "valuation", "group", "not_analysed")}, indent=2, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
