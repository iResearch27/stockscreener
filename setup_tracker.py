"""
Setup tracker: risk-reward and entry timing for stocks that already pass your fundamental filters.

The Combined Shortlist says WHAT is worth owning. This tracker says WHEN: for each stock it finds support and resistance from
the price chart, builds a stop and two targets, and calculates the reward-to-risk ratio for three ways of entering:

  A  now         buy at the last close
  B  pullback    buy at the nearest support below the price (a moving average, a swing low, or an old high that is now support)
  C  breakout    buy just above the nearest resistance above the price

Which stocks are scanned (the fundamental gate):
  watchlist.txt  +  every stock in results/shortlist.csv and results/universe_shortlist.csv that has a tier (1 to 4)

Output states (one per stock):
  Buy zone         trend intact, momentum fine, not overbought or extended, and the ratio to target 2 is at least MIN_RR when
                   buying now (entry A)
  Pullback watch   trend intact, but buying now does not pay enough (or the stock is overbought/extended); a pullback entry (B)
                   would, and the price is not too far above it
  Breakout watch   price is close under a resistance; buying the breakout (C) would pay enough
  Near setup       misses one rule narrowly: ratio to target 1 between NEAR_MIN_RR1 and MIN_RR1, or price up to 5% under the
                   200-day average (above the 50-day). A watch list, not a signal.
  No setup         everything else (including downtrends); the "reason" column in setups.csv says which rule failed first

How the numbers are built (all adjustable below):
  Stop     the nearest swing-low support below the entry, minus STOP_ATR_BUFFER x ATR; never closer than 1 x ATR.
           A natural stop more than MAX_RISK_PCT below the entry means the structure is too loose: not a Buy zone.
  Targets  the next two resistance levels above the entry (swing highs that were rejected, the 200-day and 50-day averages when
           above the price, the 52-week high). With no resistance overhead (a stock at new highs): ATR multiples.
  Ratio    (target - entry) / (entry - stop). Break-even win rate = 1 / (1 + ratio).

Every new Buy zone signal is logged to results/setup_log.csv, and later runs follow what the price did (stop, target 1 or
target 2 first, or 63 sessions elapsed). After a few months that file tells you whether 2:1 setups actually worked.

Run on weekdays after the close (see .github/workflows/setup_tracker.yml). The email goes out when a stock newly enters the
Buy zone, and as a weekly digest otherwise. Levels come from past prices: they describe where the price turned before, they do
not predict where it will turn next.
"""
import os
import sys
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd

import momentum_tracker as m

try:
    import delivery as dv
except Exception:       # delivery data is optional: the tracker runs without it
    dv = None

WATCHLIST = os.environ.get("STOCKS_FILE", "watchlist.txt")
RES = "results"
OUT_FILE = os.path.join(RES, "setups.csv")
STATE_FILE = os.path.join(RES, "setup_state.csv")
LOG_FILE = os.path.join(RES, "setup_log.csv")
DELIVERY_FILE = os.path.join(RES, "delivery_history.csv")
USE_DELIVERY = os.environ.get("DELIVERY", "1") != "0"

# ---- rules (change here) ----
MIN_RR = 2.0                 # ratio to target 2 needed for Buy zone, Pullback watch and Breakout watch
MIN_RR1 = 1.0                # ...and the ratio to target 1 must at least repay the risk (a far-off target 2 cannot carry a weak first target)
NEAR_MIN_RR1 = 0.9           # Near setup: the ratio to target 1 may fall this short of MIN_RR1
NEAR200_PCT = 0.05           # Pullback watch / Near setup: price may be up to 5% under the 200-day average
MAX_RISK_PCT = 8.0           # natural stop further than this below the entry: structure too loose
STOP_ATR_BUFFER = 0.5        # stop sits this many ATRs below the support
MIN_STOP_ATR = 1.0           # a stop is never closer than this many ATRs
PIVOT_K = 4                  # a swing high/low is the extreme of this many bars on each side
LEVEL_TOL = 0.015            # swing levels within 1.5% of each other are merged into one level
LOOKBACK_LEVELS = 250        # sessions of history used for levels
MIN_GAP_ATR = 0.75           # a target or pullback level must be at least this many ATRs away from the entry
PULLBACK_MAX_BELOW = 0.10    # pullback levels more than 10% below the price are ignored
PULLBACK_WATCH_MAX_ABOVE = 0.08   # Pullback watch: price no more than 8% above the pullback level
BREAKOUT_WATCH_MAX_BELOW = 0.04   # Breakout watch: price within 4% under the resistance
RSI_MAX = 70                 # at or above this: overbought, not a Buy zone
RSI_MIN = 45                 # below this: momentum too weak for a Buy zone
EXTENDED_ATR = 6.0           # (close - SMA50) / ATR at or above this: extended
ATR_FALLBACK_T1, ATR_FALLBACK_T2 = 2.0, 4.0   # target multiples when no resistance is overhead
HORIZON = 63                 # sessions (about 3 months) a logged signal is followed
LOG_COOLDOWN = 10            # a stock with a signal logged in the last N sessions is not logged again
MIN_ROWS = 210
MIN_COVERAGE = 0.85
LIST_ROWS = 25               # rows per section in the email (the CSV has everything)
TIERS_ORDER = {"1 Core": 0, "2 Waiting for trend": 1, "3 Good but expensive": 2, "4 Valuation n/a": 3, "": 4}


# ============================================================
# Universe: watchlist plus every tiered stock from the shortlists
# ============================================================
def with_ns(t):
    t = str(t).strip().upper()
    return t if t.endswith(".NS") else t + ".NS"


def load_universe():
    tiers, sectors = {}, {}
    for f in ("shortlist.csv", "universe_shortlist.csv"):
        p = os.path.join(RES, f)
        if not os.path.exists(p):
            continue
        d = pd.read_csv(p, keep_default_na=False)
        for _, r in d.iterrows():
            if str(r.get("tier", "")).strip():
                t = with_ns(r["ticker"])
                tiers[t] = r["tier"]
                sectors[t] = r.get("sector", "")
    watch = set(with_ns(t) for t in m.load_tickers(WATCHLIST)) if os.path.exists(WATCHLIST) else set()
    names = sorted(set(tiers) | watch)
    return names, tiers, sectors, watch


# ============================================================
# Chart structure
# ============================================================
def pivots(high, low, k=PIVOT_K):
    """Indexes of swing highs and swing lows (extreme of k bars on each side)."""
    h, l, n = high.values, low.values, len(high)
    ph, pl = [], []
    for i in range(k, n - k):
        if h[i] >= h[i - k:i + k + 1].max():
            ph.append(i)
        if l[i] <= l[i - k:i + k + 1].min():
            pl.append(i)
    return ph, pl


def cluster(levels, tol=LEVEL_TOL):
    """Merge levels within tol of each other (mean of the cluster); returns sorted list of (level, touches)."""
    out = []
    for v in sorted(levels):
        if out and v <= out[-1][0] * (1 + tol):
            lv, n = out[-1]
            out[-1] = ((lv * n + v) / (n + 1), n + 1)
        else:
            out.append((v, 1))
    return out


def drop_partial_bar(df):
    """If the run happens while the NSE session is still open, the last Yahoo bar is today's partial bar: drop it."""
    now = datetime.now(timezone.utc) + timedelta(hours=5, minutes=30)
    try:
        last = df.index[-1]
        last_date = last.date() if hasattr(last, "date") else last
        if last_date == now.date() and (now.hour, now.minute) < (15, 45) and now.weekday() < 5:
            return df.iloc[:-1]
    except Exception:
        pass
    return df


def analyse(df):
    """Indicators and levels for one stock; returns a dict, or None when there is too little data."""
    df = drop_partial_bar(df)
    if len(df) < MIN_ROWS:
        return None
    c, h, l, v = df["Close"], df["High"], df["Low"], df["Volume"]
    px = float(c.iloc[-1])
    atr = float(m.compute_atr(h, l, c).iloc[-1])
    if not np.isfinite(atr) or atr <= 0 or px <= 0:
        return None
    sma20, sma50, sma200 = (float(c.rolling(n).mean().iloc[-1]) for n in (20, 50, 200))
    sma50_prev = float(c.rolling(50).mean().iloc[-11])
    rsi = float(m.compute_rsi(c).iloc[-1])
    ema12, ema26 = c.ewm(span=12, adjust=False).mean(), c.ewm(span=26, adjust=False).mean()
    macd = ema12 - ema26
    sig = macd.ewm(span=9, adjust=False).mean()
    obv = m.compute_obv(c, v)
    obv_up = bool(obv.iloc[-1] > obv.iloc[-21])

    w = df.iloc[-LOOKBACK_LEVELS:]
    ph, pl = pivots(w["High"], w["Low"])
    swing_hi = [float(w["High"].iloc[i]) for i in ph]
    swing_lo = [float(w["Low"].iloc[i]) for i in pl]
    hi52 = float(h.iloc[-252:].max())

    # resistance: swing highs and averages above the price, plus the 52-week high and the recent 5-day high
    res_raw = [x for x in swing_hi if x > px] + [x for x in (sma200, sma50, hi52, float(h.iloc[-5:].max())) if x > px]
    # support: swing lows, swing highs now below the price (old resistance turned support), averages below the price
    sup_raw = swing_lo + [x for x in swing_hi if x < px] + [x for x in (sma20, sma50, sma200) if x < px]
    return dict(px=px, atr=atr, sma20=sma20, sma50=sma50, sma200=sma200, sma50_up=sma50 > sma50_prev, rsi=rsi,
                macd_up=bool(macd.iloc[-1] > sig.iloc[-1]), obv_up=obv_up, hi52=hi52,
                res=[x for x, _ in cluster(res_raw)], sup=[x for x, _ in cluster(sup_raw)],
                swing_lo=[x for x, _ in cluster(swing_lo)], sup_labels=None,
                sma=dict(SMA20=sma20, SMA50=sma50, SMA200=sma200))


# ============================================================
# Entry, stop, targets, ratios
# ============================================================
def stop_for(entry, a):
    """Nearest swing-low support at least MIN_GAP_ATR below the entry, minus the buffer; never closer than MIN_STOP_ATR."""
    atr = a["atr"]
    cands = [s for s in a["swing_lo"] + [x for x in (a["sma20"], a["sma50"], a["sma200"])] if s <= entry - MIN_GAP_ATR * atr]
    base = max(cands) if cands else entry - 2 * atr
    return min(base - STOP_ATR_BUFFER * atr, entry - MIN_STOP_ATR * atr)


def targets_for(entry, a, above=None):
    """Next two resistance levels at least MIN_GAP_ATR above the entry; ATR multiples when there are fewer than two."""
    atr = a["atr"]
    lv = [x for x in (a["res"] if above is None else above) if x >= entry + MIN_GAP_ATR * atr]
    lv = sorted(lv)
    atr_based = False
    if len(lv) >= 2:
        t1, t2 = lv[0], lv[1]
        # keep the two targets meaningfully apart
        if t2 < t1 + MIN_GAP_ATR * atr:
            later = [x for x in lv if x >= t1 + MIN_GAP_ATR * atr]
            t2 = later[0] if later else t1 + ATR_FALLBACK_T2 * atr - ATR_FALLBACK_T1 * atr
    elif len(lv) == 1:
        t1, t2, atr_based = lv[0], lv[0] + (ATR_FALLBACK_T2 - ATR_FALLBACK_T1) * atr, True
    else:
        t1, t2, atr_based = entry + ATR_FALLBACK_T1 * atr, entry + ATR_FALLBACK_T2 * atr, True
    return float(t1), float(t2), atr_based


def plan(entry, a, above=None, stop=None):
    st = stop_for(entry, a) if stop is None else stop
    t1, t2, atr_based = targets_for(entry, a, above)
    risk = entry - st
    if risk <= 0:
        return None
    rr1, rr2 = (t1 - entry) / risk, (t2 - entry) / risk
    return dict(entry=entry, stop=st, risk_pct=risk / entry * 100, t1=t1, t2=t2, rr1=rr1, rr2=rr2,
                be_win=100 / (1 + rr2), atr_targets=atr_based)


def pullback_level(a):
    """Nearest support below the price that is at least MIN_GAP_ATR away and not more than PULLBACK_MAX_BELOW below it."""
    px, atr = a["px"], a["atr"]
    cands = [s for s in a["sup"] if px * (1 - PULLBACK_MAX_BELOW) <= s <= px - MIN_GAP_ATR * atr]
    if not cands:
        return None, ""
    s = max(cands)
    label = next((k for k, vv in a["sma"].items() if abs(vv - s) / s < 0.01), "swing level")
    return s, label


def breakout_level(a):
    """Nearest resistance above the price (at least MIN_GAP_ATR/2 away, so a level just overhead does not count as touched)."""
    px, atr = a["px"], a["atr"]
    cands = sorted(x for x in a["res"] if x >= px + 0.25 * atr)
    return (cands[0] if cands else None)


def _fail(p, label, lo_rr1):
    """Why a plan does not pass, in a few words."""
    if not p:
        return f"{label}: no usable level"
    bits = []
    if p["risk_pct"] > MAX_RISK_PCT:
        bits.append(f"stop {p['risk_pct']:.1f}% away (max {MAX_RISK_PCT:.0f}%)")
    if p["rr2"] < MIN_RR:
        bits.append(f"ratio to T2 {p['rr2']:.1f} (min {MIN_RR:.1f})")
    if p["rr1"] < lo_rr1:
        bits.append(f"ratio to T1 {p['rr1']:.2f} (min {lo_rr1:.1f})")
    return f"{label}: " + ", ".join(bits) if bits else ""


def _reason(a, trend, above50, close200, below200, mom_ok, extended, overbought, A, B, C, b_loc, c_loc, ok):
    if not close200:
        return f"below SMA200 by {below200:.1f}% (more than {NEAR200_PCT * 100:.0f}%)"
    if not above50:
        return f"below SMA50 by {(1 - a['px'] / a['sma50']) * 100:.1f}%"
    if not a["sma50_up"]:
        return "SMA50 falling"
    if ok(A) and not mom_ok:
        return f"momentum not confirmed (MACD below signal or RSI {a['rsi']:.0f} outside {RSI_MIN}-{RSI_MAX})"
    if ok(A) and extended:
        return "extended above SMA50"
    # trend fine: report the entry that comes closest (highest ratio to target 2 among the usable ones)
    opts = [("buy now", A, True), ("pullback", B, b_loc), ("breakout", C, c_loc)]
    live = [(p["rr2"], l, p) for l, p, loc in opts if p and loc]
    if not live:
        if B and not b_loc:
            return "price too far above the pullback level and no breakout level close"
        return "no usable entry level"
    _, label, p = max(live, key=lambda x: x[0])
    msg = _fail(p, label, MIN_RR1)
    if not trend:
        msg = f"{below200:.1f}% under SMA200; " + msg if msg else f"{below200:.1f}% under SMA200"
    return msg


def evaluate(a):
    px = a["px"]
    trend = px > a["sma50"] and a["sma50_up"] and px > a["sma200"]
    above50 = px > a["sma50"]
    extended = (px - a["sma50"]) / a["atr"] >= EXTENDED_ATR
    overbought = a["rsi"] >= RSI_MAX
    mom_ok = a["macd_up"] and RSI_MIN <= a["rsi"] < RSI_MAX
    A = plan(px, a)
    pb, pb_label = pullback_level(a)
    B = plan(pb, a) if pb else None
    r1 = breakout_level(a)
    C = None
    if r1:
        ce = r1 * 1.003
        above = [x for x in a["res"] if x > ce]
        C = plan(ce, a, above=above, stop=min(r1 - 1.0 * a["atr"], ce - MIN_STOP_ATR * a["atr"]))
    notes = []
    state = "No setup"
    ok = lambda p: p and p["rr2"] >= MIN_RR and p["rr1"] >= MIN_RR1 and p["risk_pct"] <= MAX_RISK_PCT
    near_ok = lambda p: p and p["rr2"] >= MIN_RR and p["rr1"] >= NEAR_MIN_RR1 and p["risk_pct"] <= MAX_RISK_PCT
    near200 = px >= 0.9 * a["sma200"]
    below200 = (1 - px / a["sma200"]) * 100          # % under the 200-day (negative when above)
    close200 = px >= (1 - NEAR200_PCT) * a["sma200"]  # above, or at most 5% under
    soft_trend = above50 and a["sma50_up"] and close200   # full trend, or just under the 200-day
    b_loc = bool(pb) and px <= pb * (1 + PULLBACK_WATCH_MAX_ABOVE)
    c_loc = bool(r1) and px >= r1 * (1 - BREAKOUT_WATCH_MAX_BELOW)
    mode = ""
    if trend and mom_ok and not extended and ok(A):
        state = "Buy zone"
    elif soft_trend and ok(B) and b_loc:
        state = "Pullback watch"
        if not trend:
            notes.append(f"{below200:.1f}% under SMA200")
        if overbought:
            notes.append("overbought now")
        if extended:
            notes.append("extended above SMA50")
        if A and not ok(A):
            notes.append("ratio too low now")
    elif above50 and a["sma50_up"] and near200 and ok(C) and c_loc:
        state = "Breakout watch"
    if state == "Breakout watch" and overbought:
        notes.append("overbought now")

    # Near setup: one narrow miss (ratio to target 1 just under the minimum, price a little under the 200-day, or a falling 50-day)
    cands = []
    if above50 and close200 and state == "No setup":
        # preference: buy now, then pullback, then breakout (the breakout has not happened yet, its tight stop flatters the ratio,
        # and it is only credible while the 50-day is rising)
        for md, p, loc in (("A", A, mom_ok and not extended), ("B", B, b_loc), ("C", C, c_loc and a["sma50_up"])):
            if loc and near_ok(p):
                cands.append((md, p))
        if cands:
            mode, p = cands[0]
            state = "Near setup"
            miss = []
            if below200 > 0:
                miss.append(f"{below200:.1f}% under SMA200")
            if not a["sma50_up"]:
                miss.append("SMA50 falling")
            if p["rr1"] < MIN_RR1:
                miss.append(f"ratio to T1 {p['rr1']:.2f} (min {MIN_RR1:.1f})")
            if mode == "B":
                miss.append("wait for pullback")
            elif mode == "C":
                miss.append("needs a close above the resistance")
            notes.extend(miss)
    if A and A["risk_pct"] > MAX_RISK_PCT:
        notes.append("stop too wide")
    if A and A["atr_targets"]:
        notes.append("no resistance overhead: ATR targets")

    # reason: for stocks without a Buy zone, the first rule that stops them
    reason = ""
    if state == "No setup":
        reason = _reason(a, trend, above50, close200, below200, mom_ok, extended, overbought, A, B, C, b_loc, c_loc, ok)
    if state == "No setup":
        mode = ""
    return dict(state=state, trend=trend, extended=extended, A=A, B=B, B_level=pb, B_label=pb_label, C=C, C_level=r1, notes="; ".join(notes), reason=reason, mode=mode)


# ============================================================
# One row per stock
# ============================================================
def row_for(t, df, tiers, sectors, watch):
    a = analyse(df)
    if a is None:
        return None
    e = evaluate(a)
    r = dict(ticker=t, tier=tiers.get(t, ""), sector=sectors.get(t, ""), on_watchlist=t in watch, state=e["state"],
             price=round(a["px"], 2), rsi=round(a["rsi"], 1), sma50=round(a["sma50"], 2), sma200=round(a["sma200"], 2),
             pct_above_sma50=round((a["px"] / a["sma50"] - 1) * 100, 1), pct_vs_sma200=round((a["px"] / a["sma200"] - 1) * 100, 1),
             atr_pct=round(a["atr"] / a["px"] * 100, 1), macd_up=a["macd_up"], obv_up=a["obv_up"], trend_ok=e["trend"],
             extended=e["extended"], high_52w=round(a["hi52"], 2), notes=e["notes"], reason=e["reason"], near_mode=e["mode"], pullback_label=e["B_label"])
    for key in ("A", "B", "C"):
        p = e[key]
        for f in ("entry", "stop", "risk_pct", "t1", "t2", "rr1", "rr2", "be_win"):
            r[f"{key}_{f}"] = round(p[f], 2) if p else np.nan
    return r


# ============================================================
# Signal log: what happened after each Buy zone signal
# ============================================================
LOG_COLS = ["date", "ticker", "tier", "entry", "stop", "t1", "t2", "rr2", "status", "result", "days", "max_gain_pct", "max_dd_pct", "ret_horizon_pct", "deliv"]


def load_log():
    if not os.path.exists(LOG_FILE):
        return pd.DataFrame(columns=LOG_COLS)
    d = pd.read_csv(LOG_FILE, dtype={c: str for c in ("date", "ticker", "tier", "status", "result", "deliv")})
    if "deliv" not in d.columns:
        d["deliv"] = ""
    for c in ("tier", "status", "result", "deliv"):
        d[c] = d[c].fillna("")
    for c in ("entry", "stop", "t1", "t2", "rr2", "days", "max_gain_pct", "max_dd_pct", "ret_horizon_pct"):
        d[c] = pd.to_numeric(d[c], errors="coerce")
    return d


def follow_signal(sig, df):
    """Follow one entry-A signal through the bars after its date. The stop wins when a bar touches both levels."""
    idx = df.index.tz_localize(None) if getattr(df.index, "tz", None) is not None else df.index
    d = df[idx > pd.Timestamp(sig["date"])]
    entry, stop, t1, t2 = (float(sig[k]) for k in ("entry", "stop", "t1", "t2"))
    result, days, hit1 = "", 0, False
    mg, md = 0.0, 0.0
    n = min(len(d), HORIZON)
    for i in range(n):
        hi, lo = float(d["High"].iloc[i]), float(d["Low"].iloc[i])
        mg, md = max(mg, (hi / entry - 1) * 100), min(md, (lo / entry - 1) * 100)
        if lo <= stop:
            result, days = ("stop" if not hit1 else "t1_then_stop"), i + 1
            break
        if hi >= t2:
            result, days = "t2", i + 1
            break
        if hi >= t1 and not hit1:
            hit1 = True
    out = dict(max_gain_pct=round(mg, 1), max_dd_pct=round(md, 1))
    if result:
        out.update(status="closed", result=result, days=days,
                   ret_horizon_pct=round(((stop if "stop" in result else t2) / entry - 1) * 100, 1))
    elif len(d) >= HORIZON:
        out.update(status="closed", result="t1_expired" if hit1 else "expired", days=HORIZON,
                   ret_horizon_pct=round((float(d["Close"].iloc[HORIZON - 1]) / entry - 1) * 100, 1))
    else:
        out.update(status="open", result="t1_hit" if hit1 else "", days=len(d), ret_horizon_pct=np.nan)
    return out


def update_log(log, data, rows, prev_state):
    """Follow open signals, then add today's new Buy zone signals."""
    for i, s in log.iterrows():
        if s["status"] == "closed" or s["ticker"] not in data:
            continue
        for k, v in follow_signal(s, data[s["ticker"]]).items():
            log.at[i, k] = v
    today = rows[0]["_date"] if rows else datetime.now().strftime("%Y-%m-%d")
    new = []
    for r in rows:
        if r["state"] != "Buy zone" or prev_state.get(r["ticker"]) == "Buy zone":
            continue
        recent = log[(log["ticker"] == r["ticker"])]
        if len(recent) and (pd.Timestamp(today) - pd.to_datetime(recent["date"]).max()).days < LOG_COOLDOWN * 1.5:
            continue
        new.append(dict(date=today, ticker=r["ticker"], tier=r["tier"], entry=r["A_entry"], stop=r["A_stop"], t1=r["A_t1"], t2=r["A_t2"],
                        rr2=r["A_rr2"], status="open", result="", days=0, max_gain_pct=0.0, max_dd_pct=0.0, ret_horizon_pct=np.nan, deliv=r.get("deliv_label", "") if pd.notna(r.get("deliv_label", "")) else ""))
    if new:
        log = pd.concat([log, pd.DataFrame(new)], ignore_index=True)
    return log, [n["ticker"] for n in new]


def log_summary(log):
    if log.empty:
        return "No signals logged yet."
    closed = log[log["status"] == "closed"]
    n_open = int((log["status"] == "open").sum())
    if len(closed) < 5:
        return f"{len(log)} signals logged ({n_open} open, {len(closed)} closed). Statistics start once 5 have closed."
    res = closed["result"].value_counts()
    t2 = int(res.get("t2", 0))
    stops = int(res.get("stop", 0) + res.get("t1_then_stop", 0))
    ret = pd.to_numeric(closed["ret_horizon_pct"], errors="coerce").mean()
    txt = (f"{len(log)} signals logged: {n_open} open, {len(closed)} closed. Of the closed: {t2} reached target 2, {stops} stopped out, "
           f"{len(closed) - t2 - stops} ran out of time. Average result on closed signals {ret:+.1f}% per trade.")
    # did delivery data at the time of the signal separate winners from losers?
    parts = []
    for lab in ("Accumulation", "Neutral", "Distribution"):
        g = closed[closed["deliv"] == lab]
        if len(g) >= 3:
            gr = pd.to_numeric(g["ret_horizon_pct"], errors="coerce").mean()
            parts.append(f"{lab}: {len(g)} closed, {int((g['result'] == 't2').sum())} reached target 2, average {gr:+.1f}%")
    if parts:
        txt += " By delivery reading at signal time: " + "; ".join(parts) + "."
    return txt


# ============================================================
# Email
# ============================================================
def fmt(x, nd=0, pre="", suf=""):
    return "-" if pd.isna(x) else f"{pre}{x:,.{nd}f}{suf}"


def deliv_text(r):
    lab = r.get("deliv_label", "")
    if not isinstance(lab, str) or not lab:
        return "-"
    if lab == "thin":
        return "thin volume"
    x = r.get("deliv_updown", np.nan)
    txt = f"{lab} ({x:.1f}x)" if pd.notna(x) else lab
    q = r.get("deliv_qty_x", np.nan)
    if pd.notna(q) and q >= dv.SPIKE_X:
        txt += f"; latest day {q:.0f}x normal"
    return txt


def table(df, mode, state):
    head = ["Ticker", "Tier", "Price", "Trend", "RSI", "Entry", "Stop", "Risk", "Target 1", "Target 2", "Ratio T1", "Ratio T2", "Win rate needed", "Delivery", "Note"]
    th = "".join(f'<th style="text-align:left;padding:3px 8px;background:#eee;font-size:12px;">{x}</th>' for x in head)
    body = ""
    for _, r in df.head(LIST_ROWS).iterrows():
        mode_all = mode
        if mode == "auto":
            mode = r["near_mode"] or "A"
        trend = "Above 50 and 200" if r["trend_ok"] else ("Above SMA50, near SMA200" if r["price"] > r["sma50"] and r["pct_vs_sma200"] >= -NEAR200_PCT * 100 else ("Above SMA50" if r["price"] > r["sma50"] else "Below SMA50"))
        note = r["notes"]
        if mode == "B":
            note = (f"Wait for {r['pullback_label']}" if r["pullback_label"] else "Wait for pullback") + ("; " + note if note else "")
        if mode == "C":
            note = "Close above this level first"
        if state == "Near setup":
            note = r["notes"] or "-"
        cells = [r["ticker"].replace(".NS", ""), r["tier"] or "(watchlist)", fmt(r["price"], 1), trend, fmt(r["rsi"]),
                 fmt(r[f"{mode}_entry"], 1), fmt(r[f"{mode}_stop"], 1), fmt(r[f"{mode}_risk_pct"], 1, suf="%"), fmt(r[f"{mode}_t1"], 1),
                 fmt(r[f"{mode}_t2"], 1), fmt(r[f"{mode}_rr1"], 2, suf=":1"), fmt(r[f"{mode}_rr2"], 1, suf=":1"),
                 fmt(r[f"{mode}_be_win"], 0, suf="%"), deliv_text(r), note or "-"]
        body += "<tr>" + "".join(f'<td style="padding:3px 8px;font-size:12px;border-bottom:1px solid #eee;">{c}</td>' for c in cells) + "</tr>"
        mode = mode_all
    extra = f"<p style='font-size:12px;'>{len(df) - LIST_ROWS} more in the CSV.</p>" if len(df) > LIST_ROWS else ""
    return f"<table style='border-collapse:collapse;'><tr>{th}</tr>{body}</table>{extra}"


def email_html(res, new_buy, summary, warns, n_scanned):
    h = f'<html><body style="font-family:Arial,sans-serif;font-size:13px;"><h2>Setup Tracker, {datetime.now().strftime("%d %b %Y")}</h2>'
    cnt = res["state"].value_counts()
    h += (f"<p>{n_scanned} stocks scanned (watchlist plus every tiered stock in the shortlists): <b>{cnt.get('Buy zone', 0)}</b> in the buy zone, "
          f"{cnt.get('Pullback watch', 0)} on pullback watch, {cnt.get('Breakout watch', 0)} on breakout watch, {cnt.get('Near setup', 0)} near a setup. A timing aid for names you already like, "
          "not a buy list.</p>")
    for w in warns:
        h += f'<p style="color:#a00;">{w}</p>'
    if DELIV_NOTE:
        h += f'<p style="font-size:12px;">{DELIV_NOTE}</p>'
    if new_buy:
        h += "<p><b>New in the buy zone today:</b> " + ", ".join(t.replace(".NS", "") for t in new_buy) + "</p>"
    key = lambda d: d.assign(_t=d["tier"].map(TIERS_ORDER).fillna(4)).sort_values(["_t"], kind="stable")
    for state, mode, intro in (
        ("Buy zone", "A", "Trend intact, momentum fine, not overbought, and buying now pays at least {r}:1 to target 2. Entry is the last close."),
        ("Pullback watch", "B", "Good stock in an uptrend, but buying now does not pay enough or it is overbought or extended. Entry shown is the pullback level to wait for."),
        ("Breakout watch", "C", "Price is just under a resistance. Entry shown is a close above it; targets are the next levels after it."),
        ("Near setup", "auto", "Misses one rule narrowly (see the Note column): for example a ratio to target 1 just under {m1:.1f}, or price a little under the 200-day. Not a buy signal; worth watching. Entry shown is buy now if it qualifies, otherwise the pullback, otherwise the breakout.")):
        d = res[res["state"] == state].sort_values("A_rr2" if mode == "auto" else f"{mode}_rr2", ascending=False)
        h += f"<h3>{state} ({len(d)})</h3><p style='font-size:12px;'>{intro.format(r=MIN_RR, m1=MIN_RR1)}</p>"
        h += table(d, mode, state) if len(d) else "<p style='font-size:12px;'>None today.</p>"
    h += f"<h3>Signal log</h3><p style='font-size:12px;'>{summary}</p>"
    h += f"""<h3>How to read this</h3><p style="font-size:12px;">Levels come from past prices: swing highs and lows, the 50-day and 200-day averages and the 52-week high. The stop is the nearest swing-low
support minus half an ATR (ATR is the average daily range); the targets are the next two resistances above the entry, or ATR multiples when there is none.
Ratio = (target - entry) / (entry - stop). Win rate needed = 1 / (1 + ratio) for target 2: the share of trades that must reach target 2 for you to break even
(ignoring costs and trades that end in between). Buy zone requires a ratio of at least {MIN_RR}:1 to target 2 with a stop within {MAX_RISK_PCT:.0f}%,
price above the 50-day (rising) and 200-day averages, MACD above its signal, RSI between {RSI_MIN} and {RSI_MAX}, and not extended
({EXTENDED_ATR:.0f} ATRs or more above the 50-day). Levels say where the price turned before, not where it will turn next: check the news and the results calendar.</p>
<p style="font-size:12px;">Delivery column: over the last 20 sessions, the average shares delivered (not squared off the same day) on up days divided by the average on down days.
Accumulation = 1.6x or more (buyers taking delivery on rises), Distribution = 0.77x or less, Neutral in between; "thin volume" = too little trading to read. It is shown for information only
and does not change any state; the signal log records the reading at signal time so we can later check whether it helped. It cannot tell who is buying and who is selling.</p></body></html>"""
    return h


# ============================================================
# Main
# ============================================================
DELIV_NOTE = ""     # one line about the delivery data, shown in the email


def add_delivery(rows, warns):
    """Add the delivery readings to every row. Optional and never fatal: if NSE's file cannot be fetched the tracker runs without it."""
    global DELIV_NOTE
    if dv is None or not USE_DELIVERY:
        return
    try:
        hist, info = dv.update_history([r["ticker"] for r in rows], DELIVERY_FILE, today=datetime.now(timezone(timedelta(hours=5, minutes=30))).date(), log=print)
        if hist is None or hist.empty:
            warns.append("Delivery data unavailable today (NSE file could not be downloaded); delivery columns are blank.")
            return
        groups = {k: g for k, g in hist.groupby("symbol")}
        empty = pd.DataFrame(columns=dv.HIST_COLS)
        for r in rows:
            r.update(dv.metrics_for(groups.get(r["ticker"].replace(".NS", ""), empty)))
        latest = hist["date"].max()
        price_dates = {r["_date"] for r in rows if "_date" in r}
        stale = price_dates and latest < max(price_dates)
        DELIV_NOTE = f"Delivery data as of {latest}" + (" (one session behind the prices: the NSE file for the latest day was not out yet)" if stale else "") + "."
        if info.get("failed"):
            warns.append(f"{info['failed']} delivery file downloads failed; the history may have gaps.")
    except Exception as ex:
        print("Delivery step failed, continuing without it:", ex)
        warns.append("Delivery data step failed today; delivery columns are blank.")


def main():
    os.makedirs(RES, exist_ok=True)
    names, tiers, sectors, watch = load_universe()
    if not names:
        print("Nothing to scan: no watchlist and no tiered stocks in results/shortlist.csv.")
        return
    print(f"Scanning {len(names)} stocks ({len(tiers)} tiered, {len(watch)} on the watchlist)")
    data = m.fetch_data(names, min_rows=MIN_ROWS)
    warns = []
    if len(data) < MIN_COVERAGE * len(names):
        msg = f"Only {len(data)} of {len(names)} stocks downloaded (Yahoo throttled?). Keeping the previous results; run again later."
        print(msg)
        try:
            m.send_email(f"Setup Tracker, {datetime.now().strftime('%d %b %Y')} [NO DATA]", f"<html><body><p>{msg}</p></body></html>")
        except Exception as ex:
            print("Could not send the problem email:", ex)
        return
    rows = []
    for t, df in data.items():
        r = row_for(t, df, tiers, sectors, watch)
        if r:
            r["_date"] = str(drop_partial_bar(df).index[-1].date())
            rows.append(r)
    if not rows:
        print("No stock could be analysed.")
        return
    add_delivery(rows, warns)
    res = pd.DataFrame(rows)
    missing = len(names) - len(res)
    if missing:
        warns.append(f"{missing} stocks had no usable data (listed recently or download failed).")
    prev_state = {}
    if os.path.exists(STATE_FILE):
        ps = pd.read_csv(STATE_FILE, keep_default_na=False)
        prev_state = dict(zip(ps["ticker"], ps["state"]))

    log, new_buy = update_log(load_log(), data, rows, prev_state)
    log = log.reindex(columns=LOG_COLS)
    log.to_csv(LOG_FILE, index=False)
    out = res.drop(columns=["_date"]).assign(run_date=datetime.now().strftime("%Y-%m-%d"))
    out.sort_values(["state", "A_rr2"], ascending=[True, False]).to_csv(OUT_FILE, index=False)
    res[["ticker", "state"]].to_csv(STATE_FILE, index=False)
    print(res["state"].value_counts().to_string())
    print("New Buy zone signals:", new_buy)

    newly = [t for t in res.loc[res["state"] == "Buy zone", "ticker"] if prev_state.get(t) != "Buy zone"]
    digest_due = m.email_due("setup_digest")
    if not newly and not digest_due:
        print("No new Buy zone stock and this week's digest has gone out: no email.")
        return
    html = email_html(res.drop(columns=["_date"]), newly, log_summary(log), warns, len(res))
    subject = f"Setup Tracker, {datetime.now().strftime('%d %b %Y %H:%M')}" + (f" ({len(newly)} new in buy zone)" if newly else " (weekly digest)")
    if m.send_email(subject, html, attachments=[OUT_FILE, LOG_FILE]):
        m.mark_sent("setup_digest")


if __name__ == "__main__":
    main()
