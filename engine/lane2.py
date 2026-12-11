"""
Lane 2: Opportunities. Implements LANE2_RULEBOOK.md v0.2.

For every stock in the fair-value list: valuation class (price vs YOUR fair value), momentum label, technical setup state,
entry / stop / two targets, flags, an action group and a rank. Pure functions: no network, no files except load_fair_values().

    fv = load_fair_values("fair_values.csv")
    rows, summary = run_lane2(fv, prices)       # prices: {"TCS.NS": DataFrame(Open, High, Low, Close, Volume), ...}

The chart-structure logic (levels, states, entries A/B/C) is the Setup Tracker's own, so results agree with it. With
Config(atr_fallback=False, max_stop_pct=8) the engine reproduces setup_tracker.py exactly (tests/test_parity.py checks this).
"""
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd

from . import indicators as ind
from .config import CFG, Config
from .levels import cluster, pivots
from .symbols import display, to_yahoo

GROUP_LABELS = {
    1: "Buy zone, under-valued",
    2: "Watch, under-valued",
    3: "Under-valued, no setup yet",
    4: "Fair value with momentum",
    5: "Over-valued: not a buy",
}

OUT_COLS = [
    "symbol", "name", "status", "asof", "price", "fair_price", "fv_date", "fv_age_days", "price_to_fv", "discount_pct",
    "valuation", "momentum", "state", "group", "group_label", "entry_mode", "entry", "entry_text", "stop", "stop_pct",
    "stop_type", "t1", "t2", "t2_vs_fv_pct", "rr1", "rr2", "breakeven_win_pct", "rsi", "sma50", "sma200", "pct_vs_sma200",
    "atr_pct", "rs_3m_vs_nifty", "missing_turn", "reason", "notes", "flags", "quality_grade", "quality_score", "earnings",
    "valuation_tag", "premium_vs_peers", "delivery", "rank", "run_date",
]


# ============================================================
# Inputs
# ============================================================
def parse_date(x, dayfirst=True):
    """Day-first dates, ISO dates, month-first as a fallback, and Excel serial numbers. NaT when blank or unreadable."""
    s = str(x).strip()
    if not s or s.lower() in ("nan", "nat", "none"):
        return pd.NaT
    if s.isdigit() and 30000 < int(s) < 80000:                       # Excel serial date
        return pd.Timestamp("1899-12-30") + pd.Timedelta(days=int(s))
    if len(s) >= 8 and s[:4].isdigit() and s[4] in "-/.":              # 2026-11-05: year first, so never read day-first
        return pd.to_datetime(s[:10].replace("/", "-").replace(".", "-"), format="%Y-%m-%d", errors="coerce")
    d = pd.to_datetime(s, errors="coerce", dayfirst=dayfirst)           # two-digit years (11/12/26) are read as 20xx
    return d if pd.notna(d) else pd.to_datetime(s, errors="coerce", dayfirst=not dayfirst)


def load_fair_values(src):
    """Fair-value list -> DataFrame[symbol (Yahoo style), name, fair_price, fv_date] plus a list of problems.
    Accepts a path or a DataFrame. Column names are matched loosely (Stock Symbol / symbol / ticker, Fair Price / fair_price, ...).
    A symbol listed twice keeps the row with the latest analysis date."""
    df = pd.read_csv(src, dtype=str, keep_default_na=False) if not isinstance(src, pd.DataFrame) else src.astype(str)
    norm = {c: "".join(ch for ch in str(c).lower() if ch.isalnum()) for c in df.columns}

    def pick(*names):
        for c, n in norm.items():
            if n in names:
                return c
        return None

    c_sym = pick("stocksymbol", "symbol", "ticker")
    c_name = pick("stockname", "name", "company")
    c_fp = pick("fairprice", "fairvalue", "fv", "fair")
    c_dt = pick("analysisdate", "date", "fvdate", "asof")
    if not c_dt:                                              # headers such as "Analysis Date (mm-dd-yyyy)"
        c_dt = next((c for c, n in norm.items() if n.startswith("analysisdate") or n.endswith("date")), None)
    day_first = True                                          # a header hint such as (mm-dd-yyyy) decides the order
    if c_dt and "mmdd" in norm[c_dt]:
        day_first = False
    if not c_sym or not c_fp:
        raise ValueError("Fair-value list needs a symbol column and a fair-price column "
                         f"(found: {list(df.columns)}). Expected: Stock Symbol, Stock Name, Fair Price, Analysis Date.")
    out, problems, bad_dates = [], [], []
    if not c_dt:
        problems.append("no Analysis Date column found: stale fair values cannot be flagged")
    for i, r in df.iterrows():
        sym = to_yahoo(r[c_sym])
        if not sym:
            problems.append(f"row {i + 2}: empty symbol")
            continue
        raw = str(r[c_fp]).replace(",", "").replace("₹", "").replace("Rs", "").strip()
        try:
            fp = float(raw)
        except ValueError:
            fp = np.nan
        raw_dt = r[c_dt] if c_dt else ""
        dt = parse_date(raw_dt, day_first)
        if pd.isna(dt) and str(raw_dt).strip():
            bad_dates.append(str(raw_dt).strip())
        out.append(dict(symbol=sym, name=(r[c_name] if c_name else "") or "", fair_price=fp, fv_date=dt))
    res = pd.DataFrame(out, columns=["symbol", "name", "fair_price", "fv_date"])
    if res.empty:
        return res, problems
    if bad_dates:
        problems.append(f"{len(bad_dates)} analysis dates could not be read, e.g. {sorted(set(bad_dates))[:3]}")
    n_blank = int(res["fv_date"].isna().sum()) - len(bad_dates)
    if c_dt and n_blank > 0:
        problems.append(f"{n_blank} rows have a blank analysis date: STALE_FV cannot be flagged for them")
    dup = res["symbol"].duplicated(keep=False)
    if dup.any():
        problems.append("duplicate symbols (latest analysis date kept): " + ", ".join(sorted(set(display(s) for s in res.loc[dup, "symbol"]))))
        res = res.sort_values("fv_date", na_position="first").drop_duplicates("symbol", keep="last")
    return res.sort_values("symbol").reset_index(drop=True), problems


def drop_partial_bar(df, now=None):
    """While the NSE session is open (before 15:45 IST on a weekday) the last Yahoo bar is today's partial bar: drop it."""
    now = now or (datetime.now(timezone.utc) + timedelta(hours=5, minutes=30))
    try:
        last = df.index[-1]
        last_date = last.date() if hasattr(last, "date") else last
        if last_date == now.date() and (now.hour, now.minute) < (15, 45) and now.weekday() < 5:
            return df.iloc[:-1]
    except Exception:
        pass
    return df


# ============================================================
# Chart analysis (the Setup Tracker's analyse())
# ============================================================
def analyse(df, cfg=CFG, now=None):
    """Indicators and levels for one stock; None when there is too little usable data."""
    df = drop_partial_bar(df, now)
    if len(df) < cfg.min_rows:
        return None
    c, h, l, v = df["Close"], df["High"], df["Low"], df["Volume"]
    px = float(c.iloc[-1])
    a_ = float(ind.atr(h, l, c).iloc[-1])
    if not np.isfinite(a_) or a_ <= 0 or not np.isfinite(px) or px <= 0:
        return None
    sma20, sma50, sma200 = (float(c.rolling(n).mean().iloc[-1]) for n in (20, 50, 200))
    sma50_prev = float(c.rolling(50).mean().iloc[-11])
    macd, sig = ind.macd_lines(c)
    o = ind.obv(c, v)
    w = df.iloc[-cfg.lookback_levels:]
    ph, pl = pivots(w["High"], w["Low"], cfg.pivot_k)
    swing_hi = [float(w["High"].iloc[i]) for i in ph]
    swing_lo = [float(w["Low"].iloc[i]) for i in pl]
    hi52 = float(h.iloc[-252:].max())
    res_raw = [x for x in swing_hi if x > px] + [x for x in (sma200, sma50, hi52, float(h.iloc[-5:].max())) if x > px]
    sup_raw = swing_lo + [x for x in swing_hi if x < px] + [x for x in (sma20, sma50, sma200) if x < px]
    last = df.index[-1]
    return dict(
        px=px, atr=a_, sma20=sma20, sma50=sma50, sma200=sma200, sma50_up=sma50 > sma50_prev, rsi=float(ind.rsi(c).iloc[-1]),
        macd_up=bool(macd.iloc[-1] > sig.iloc[-1]), obv_up=bool(o.iloc[-1] > o.iloc[-21]), hi52=hi52,
        res=[x for x, _ in cluster(res_raw, cfg.level_tol)], sup=[x for x, _ in cluster(sup_raw, cfg.level_tol)],
        swing_lo=[x for x, _ in cluster(swing_lo, cfg.level_tol)], sma=dict(SMA20=sma20, SMA50=sma50, SMA200=sma200),
        last_date=last.date() if hasattr(last, "date") else last,
        liq_lakh=float((c * v).iloc[-20:].mean() / 1e5),
        ret_rs=float((c.iloc[-1] / c.iloc[-1 - cfg.rs_window] - 1) * 100) if len(c) > cfg.rs_window else np.nan,
    )


# ============================================================
# Entry, stop, targets
# ============================================================
def stop_for(entry, a, cfg=CFG):
    """Structure stop: nearest swing-low / moving-average support at least min_gap_atr below the entry, minus the buffer;
    never closer than min_stop_atr."""
    atr = a["atr"]
    cands = [s for s in a["swing_lo"] + [a["sma20"], a["sma50"], a["sma200"]] if s <= entry - cfg.min_gap_atr * atr]
    base = max(cands) if cands else entry - 2 * atr
    return min(base - cfg.stop_atr_buffer * atr, entry - cfg.min_stop_atr * atr)


def targets_for(entry, a, cfg=CFG, above=None):
    """Next two resistance levels at least min_gap_atr above the entry; ATR multiples when there are fewer than two."""
    atr = a["atr"]
    lv = sorted(x for x in (a["res"] if above is None else above) if x >= entry + cfg.min_gap_atr * atr)
    atr_based = False
    if len(lv) >= 2:
        t1, t2 = lv[0], lv[1]
        if t2 < t1 + cfg.min_gap_atr * atr:
            later = [x for x in lv if x >= t1 + cfg.min_gap_atr * atr]
            t2 = later[0] if later else t1 + cfg.atr_fallback_t2 * atr - cfg.atr_fallback_t1 * atr
    elif len(lv) == 1:
        t1, t2, atr_based = lv[0], lv[0] + (cfg.atr_fallback_t2 - cfg.atr_fallback_t1) * atr, True
    else:
        t1, t2, atr_based = entry + cfg.atr_fallback_t1 * atr, entry + cfg.atr_fallback_t2 * atr, True
    return float(t1), float(t2), atr_based


def apply_fv_cap(entry, t1, t2, cap, a, cfg=CFG):
    """Optional (cfg.fv_cap_pct): limit targets to the cap. None when there is no room left under the cap."""
    if cap < entry + cfg.min_gap_atr * a["atr"]:
        return None
    t2c, t1c = min(t2, cap), min(t1, cap)
    if t1c >= t2c:
        lv = [x for x in a["res"] if entry + cfg.min_gap_atr * a["atr"] <= x < t2c]
        t1c = max(lv) if lv else (entry + t2c) / 2
    return float(t1c), float(t2c)


def make_plan(entry, a, cfg=CFG, above=None, structure_stop=None, cap=None):
    """Stop, targets and ratios for one entry price. Returns None when no usable plan exists."""
    st_struct = stop_for(entry, a, cfg) if structure_stop is None else structure_stop
    risk_struct = entry - st_struct
    if risk_struct <= 0:
        return None
    stop, stop_type = st_struct, "Structure"
    if cfg.atr_fallback and risk_struct / entry * 100 > cfg.max_stop_pct:
        dist = min(cfg.atr_stop_mult * a["atr"], cfg.max_stop_pct / 100 * entry)
        if dist < cfg.min_stop_atr * a["atr"]:
            return None                                   # too volatile for the stop cap
        stop, stop_type = entry - dist, "ATR"
    t1, t2, atr_based = targets_for(entry, a, cfg, above)
    if cap is not None:
        capped = apply_fv_cap(entry, t1, t2, cap, a, cfg)
        if capped is None:
            return None
        t1, t2 = capped
    risk = entry - stop
    return dict(entry=entry, stop=stop, stop_type=stop_type, risk_pct=risk / entry * 100, t1=t1, t2=t2,
                rr1=(t1 - entry) / risk, rr2=(t2 - entry) / risk, be_win=100 / (1 + (t2 - entry) / risk), atr_targets=atr_based,
                structure_stop=st_struct, structure_risk_pct=risk_struct / entry * 100)


def pullback_level(a, cfg=CFG):
    px, atr = a["px"], a["atr"]
    cands = [s for s in a["sup"] if px * (1 - cfg.pullback_max_below) <= s <= px - cfg.min_gap_atr * atr]
    if not cands:
        return None, ""
    s = max(cands)
    return s, next((k for k, vv in a["sma"].items() if abs(vv - s) / s < 0.01), "swing level")


def breakout_level(a):
    cands = sorted(x for x in a["res"] if x >= a["px"] + 0.25 * a["atr"])
    return cands[0] if cands else None


# ============================================================
# Technical state (the Setup Tracker's evaluate(), with the new stop and target rules)
# ============================================================
def _fail(p, label, lo_rr1, cfg):
    if not p:
        return f"{label}: no usable level"
    bits = []
    if p["risk_pct"] > cfg.max_stop_pct:
        bits.append(f"stop {p['risk_pct']:.1f}% away (max {cfg.max_stop_pct:g}%)")
    if p["rr2"] < cfg.min_rr:
        bits.append(f"ratio to T2 {p['rr2']:.1f} (min {cfg.min_rr:.1f})")
    if p["rr1"] < lo_rr1:
        bits.append(f"ratio to T1 {p['rr1']:.2f} (min {lo_rr1:.1f})")
    return f"{label}: " + ", ".join(bits) if bits else ""


def _reason(a, cfg, trend, above50, close200, below200, mom_ok, extended, A, B, C, b_loc, c_loc, ok, too_volatile):
    if not close200:
        return f"below SMA200 by {below200:.1f}% (more than {cfg.near200_pct * 100:.0f}%)"
    if not above50:
        return f"below SMA50 by {(1 - a['px'] / a['sma50']) * 100:.1f}%"
    if not a["sma50_up"]:
        return "SMA50 falling"
    if ok(A) and not mom_ok:
        return f"momentum not confirmed (MACD below signal or RSI {a['rsi']:.0f} outside {cfg.rsi_min:g}-{cfg.rsi_max:g})"
    if ok(A) and extended:
        return "extended above SMA50"
    opts = [("buy now", A, True), ("pullback", B, b_loc), ("breakout", C, c_loc)]
    live = [(p["rr2"], lab, p) for lab, p, loc in opts if p and loc]
    if not live:
        if too_volatile:
            return "Too volatile for the stop cap"
        if B and not b_loc:
            return "price too far above the pullback level and no breakout level close"
        return "no usable entry level"
    _, label, p = max(live, key=lambda x: x[0])
    msg = _fail(p, label, cfg.min_rr1, cfg)
    if not trend:
        msg = f"{below200:.1f}% under SMA200; " + msg if msg else f"{below200:.1f}% under SMA200"
    return msg


def evaluate(a, cfg=CFG, cap=None):
    px, atr = a["px"], a["atr"]
    trend = px > a["sma50"] and a["sma50_up"] and px > a["sma200"]
    above50 = px > a["sma50"]
    extended = (px - a["sma50"]) / atr >= cfg.extended_atr
    overbought = a["rsi"] >= cfg.rsi_max
    mom_ok = a["macd_up"] and cfg.rsi_min <= a["rsi"] < cfg.rsi_max
    A = make_plan(px, a, cfg, cap=cap)
    pb, pb_label = pullback_level(a, cfg)
    B = make_plan(pb, a, cfg, cap=cap) if pb else None
    r1 = breakout_level(a)
    C = None
    if r1:
        ce = r1 * 1.003
        C = make_plan(ce, a, cfg, above=[x for x in a["res"] if x > ce],
                      structure_stop=min(r1 - 1.0 * atr, ce - cfg.min_stop_atr * atr), cap=cap)
    notes, state, mode = [], "No setup", ""
    ok = lambda p: p and p["rr2"] >= cfg.min_rr and p["rr1"] >= cfg.min_rr1 and p["risk_pct"] <= cfg.max_stop_pct
    near_ok = lambda p: p and p["rr2"] >= cfg.min_rr and p["rr1"] >= cfg.near_min_rr1 and p["risk_pct"] <= cfg.max_stop_pct
    near200 = px >= 0.9 * a["sma200"]
    below200 = (1 - px / a["sma200"]) * 100
    close200 = px >= (1 - cfg.near200_pct) * a["sma200"]
    soft_trend = above50 and a["sma50_up"] and close200
    b_loc = bool(pb) and px <= pb * (1 + cfg.pullback_watch_max_above)
    c_loc = bool(r1) and px >= r1 * (1 - cfg.breakout_watch_max_below)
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
    if above50 and close200 and state == "No setup":
        cands = []
        for md, p, loc in (("A", A, mom_ok and not extended), ("B", B, b_loc), ("C", C, c_loc and a["sma50_up"])):
            if loc and near_ok(p):
                cands.append((md, p))
        if cands:
            mode, p = cands[0]
            state = "Near setup"
            if below200 > 0:
                notes.append(f"{below200:.1f}% under SMA200")
            if not a["sma50_up"]:
                notes.append("SMA50 falling")
            if p["rr1"] < cfg.min_rr1:
                notes.append(f"ratio to T1 {p['rr1']:.2f} (min {cfg.min_rr1:.1f})")
            if mode == "B":
                notes.append("wait for pullback")
            elif mode == "C":
                notes.append("needs a close above the resistance")
    if A and A["risk_pct"] > cfg.max_stop_pct:
        notes.append("stop too wide")
    if A and A["atr_targets"]:
        notes.append("no resistance overhead: ATR targets")
    too_volatile = cfg.atr_fallback and cfg.min_stop_atr * atr > cfg.max_stop_pct / 100 * px
    reason = ""
    if state == "No setup":
        reason = _reason(a, cfg, trend, above50, close200, below200, mom_ok, extended, A, B, C, b_loc, c_loc, ok, too_volatile)
        mode = ""
    # momentum label (rulebook step 2)
    if trend and mom_ok:
        momentum = "Confirmed"
    elif soft_trend and a["macd_up"]:
        momentum = "Early turn"
    else:
        momentum = "None"
    missing = []
    if momentum == "None":
        if not above50:
            missing.append("close above SMA50")
        if not a["sma50_up"]:
            missing.append("SMA50 rising")
        if not close200:
            missing.append(f"price within {cfg.near200_pct * 100:.0f}% of SMA200")
        if not a["macd_up"]:
            missing.append("MACD above signal")
    return dict(state=state, trend=trend, extended=extended, overbought=overbought, momentum=momentum, missing_turn=missing,
                A=A, B=B, B_level=pb, B_label=pb_label, C=C, C_level=r1, notes="; ".join(notes), reason=reason, mode=mode)


# ============================================================
# Valuation, group, flags
# ============================================================
def valuation_class(ratio, cfg=CFG):
    if ratio <= cfg.under_ratio:
        return "Under-valued"
    if ratio > cfg.over_ratio:
        return "Over-valued"
    return "Fairly valued"


def assign_group(valuation, state):
    if valuation == "Over-valued":
        return 5
    if valuation == "Under-valued":
        if state == "Buy zone":
            return 1
        if state in ("Pullback watch", "Breakout watch", "Near setup"):
            return 2
        return 3
    if valuation == "Fairly valued" and state in ("Buy zone", "Pullback watch", "Breakout watch"):
        return 4
    return None


def entry_mode_for(state, e):
    return {"Buy zone": "A", "Pullback watch": "B", "Breakout watch": "C"}.get(state, e["mode"] if state == "Near setup" else "")


def entry_text(mode, plan, a, e):
    if not plan or not mode:
        return ""
    px = a["px"]
    if mode == "A":
        return f"Buy now at {plan['entry']:,.1f}"
    if mode == "B":
        return f"Buy on dip to {plan['entry']:,.1f} ({(plan['entry'] / px - 1) * 100:+.1f}%)"
    lvl = e["C_level"]
    return f"Buy on close above {lvl:,.1f} ({(lvl / px - 1) * 100:+.1f}%)"


def compute_flags(a, e, plan, fv, ratio, fv_age, next_results, asof, cfg=CFG):
    f = []
    if fv_age is not None and fv_age > cfg.fv_stale_days:
        f.append("STALE_FV")
    if ratio <= cfg.value_trap_ratio and a["px"] < a["sma200"] and not a["sma50_up"]:
        f.append("VALUE_TRAP_CHECK")
    if ratio >= cfg.fv_far_high or ratio <= cfg.fv_far_low:
        f.append("FV_CHECK")
    if plan:
        if plan["stop_type"] == "ATR":
            f.append("ATR_STOP")
        if plan["atr_targets"]:
            f.append("NO_RESISTANCE")
        if plan["t1"] > fv or plan["t2"] > fv:
            f.append("TARGET_ABOVE_FV")
    if e["overbought"]:
        f.append("OVERBOUGHT")
    if e["extended"]:
        f.append("EXTENDED")
    if not a["obv_up"]:
        f.append("OBV_NOT_CONFIRMING")
    if next_results is not None and pd.notna(next_results) and asof is not None:
        days = (pd.Timestamp(next_results).normalize() - pd.Timestamp(asof).normalize()).days
        if 0 <= days <= cfg.results_soon_days:
            f.append("RESULTS_SOON")
    if a["liq_lakh"] < cfg.min_liquidity_lakh:
        f.append("ILLIQUID")
    return f


# ============================================================
# One stock, then all stocks
# ============================================================
def _blank(sym, name, status, reason, fv=np.nan, fv_date=pd.NaT):
    return dict(symbol=display(sym), name=name, status=status, reason=reason, fair_price=fv,
                fv_date=None if pd.isna(fv_date) else pd.Timestamp(fv_date).strftime("%Y-%m-%d"), flags="")


def analyse_stock(sym, name, fv, fv_date, df, cfg=CFG, now=None, fundamentals=None, delivery=None, next_results=None, nifty_ret=None):
    """One output row (a dict keyed by OUT_COLS)."""
    if not (isinstance(fv, (int, float, np.floating)) and np.isfinite(fv) and fv > 0):
        return _blank(sym, name, "Not analysed", "No fair value", fv, fv_date)
    if df is None or len(df) == 0:
        return _blank(sym, name, "Not analysed", "No price data", fv, fv_date)
    a = analyse(df, cfg, now)
    if a is None:
        return _blank(sym, name, "Not analysed", "Insufficient history or bad data", fv, fv_date)
    today = ((now or (datetime.now(timezone.utc) + timedelta(hours=5, minutes=30))).date())
    if int(np.busday_count(a["last_date"], today)) > cfg.stale_price_sessions:
        return _blank(sym, name, "Not analysed", f"Stale price (last bar {a['last_date']})", fv, fv_date)
    px = a["px"]
    ratio = px / fv
    valuation = valuation_class(ratio, cfg)
    cap = fv * cfg.fv_cap_pct / 100 if cfg.fv_cap_pct else None
    e = evaluate(a, cfg, cap)
    state = e["state"]
    group = assign_group(valuation, state)
    mode = entry_mode_for(state, e)
    plan = e.get(mode) if mode else None
    fv_age = None if pd.isna(fv_date) else int((pd.Timestamp(today) - pd.Timestamp(fv_date).normalize()).days)
    flags = compute_flags(a, e, plan, fv, ratio, fv_age, next_results, a["last_date"], cfg)
    rs = np.nan
    if nifty_ret is not None and np.isfinite(nifty_ret) and np.isfinite(a["ret_rs"]):
        rs = round(a["ret_rs"] - nifty_ret, 1)
    fund = fundamentals or {}
    row = dict(
        symbol=display(sym), name=name, status="Analysed", asof=str(a["last_date"]), price=round(px, 2), fair_price=round(fv, 2),
        fv_date=None if pd.isna(fv_date) else pd.Timestamp(fv_date).strftime("%Y-%m-%d"), fv_age_days=fv_age,
        price_to_fv=round(ratio, 3), discount_pct=round((1 - ratio) * 100, 1), valuation=valuation, momentum=e["momentum"], state=state,
        group=group, group_label=GROUP_LABELS.get(group, ""), entry_mode=mode,
        entry=round(plan["entry"], 2) if plan else np.nan,
        entry_text=("Near setup, not a signal yet: " if state == "Near setup" else "") + entry_text(mode, plan, a, e),
        stop=round(plan["stop"], 2) if plan else np.nan, stop_pct=round(plan["risk_pct"], 2) if plan else np.nan,
        stop_type=plan["stop_type"] if plan else "", t1=round(plan["t1"], 2) if plan else np.nan, t2=round(plan["t2"], 2) if plan else np.nan,
        t2_vs_fv_pct=round((plan["t2"] / fv - 1) * 100, 1) if plan else np.nan,
        rr1=round(plan["rr1"], 2) if plan else np.nan, rr2=round(plan["rr2"], 2) if plan else np.nan,
        breakeven_win_pct=round(plan["be_win"], 1) if plan else np.nan,
        rsi=round(a["rsi"], 1), sma50=round(a["sma50"], 2), sma200=round(a["sma200"], 2),
        pct_vs_sma200=round((px / a["sma200"] - 1) * 100, 1), atr_pct=round(a["atr"] / px * 100, 1), rs_3m_vs_nifty=rs,
        missing_turn="; ".join(e["missing_turn"]) if group == 3 else "", reason=e["reason"], notes=e["notes"], flags=",".join(flags),
        quality_grade=fund.get("quality_grade", "n/a"), quality_score=fund.get("quality_score", "n/a"), earnings=fund.get("earnings", "n/a"),
        valuation_tag=fund.get("valuation_tag", "n/a"), premium_vs_peers=fund.get("premium_vs_peers", "n/a"),
        delivery=delivery or "",
    )
    row["_stale"] = "STALE_FV" in flags
    row["_nmiss"] = len(e["missing_turn"])
    return row


def _sort_key(r):
    g = r.get("group")
    if g is None or (isinstance(g, float) and np.isnan(g)):
        return (9, 0, 0, 0, 0)
    stale = 1 if r.get("_stale") else 0
    disc = r.get("discount_pct", 0) or 0
    rr2 = r.get("rr2")
    rr2 = -1e9 if rr2 is None or (isinstance(rr2, float) and np.isnan(rr2)) else rr2
    if g in (1, 2, 4):
        atr_stop = 1 if r.get("stop_type") == "ATR" else 0     # chart-based stops first: an ATR stop's tight distance inflates its R:R
        return (g, stale, atr_stop, -rr2, -disc)
    if g == 3:
        return (g, stale, 0, r.get("_nmiss", 0), -disc)
    return (g, stale, 0, disc, 0)            # group 5: largest premium (most negative discount) first


def run_lane2(fv, prices, cfg=CFG, fundamentals=None, delivery=None, results=None, nifty=None, now=None, run_date=None):
    """fv: DataFrame from load_fair_values. prices: {yahoo symbol: DataFrame(Open, High, Low, Close, Volume)}.
    fundamentals: DataFrame indexed by display symbol with quality_grade, quality_score, earnings, valuation_tag, premium_vs_peers.
    delivery: {display symbol: label}. results: {display symbol: next results date}. nifty: Series of closes or DataFrame with Close.
    Returns (DataFrame with OUT_COLS, summary dict)."""
    nifty_ret = np.nan
    if nifty is not None:
        s = nifty["Close"] if isinstance(nifty, pd.DataFrame) else nifty
        s = s.dropna()
        if len(s) > cfg.rs_window:
            nifty_ret = float((s.iloc[-1] / s.iloc[-1 - cfg.rs_window] - 1) * 100)
    rows = []
    for _, r in fv.iterrows():
        d = display(r["symbol"])
        fund = fundamentals.loc[d].to_dict() if fundamentals is not None and d in fundamentals.index else None
        rows.append(analyse_stock(r["symbol"], r["name"], r["fair_price"], r["fv_date"], prices.get(r["symbol"]), cfg, now, fund,
                                  (delivery or {}).get(d), (results or {}).get(d), nifty_ret))
    rows.sort(key=_sort_key)
    rank = 0
    for r in rows:
        g = r.get("group")
        if g is not None and not (isinstance(g, float) and np.isnan(g)):
            rank += 1
            r["rank"] = rank
    out = pd.DataFrame(rows)
    run_date = run_date or str(((now or (datetime.now(timezone.utc) + timedelta(hours=5, minutes=30))).date()))
    out["run_date"] = run_date
    for c in OUT_COLS:
        if c not in out.columns:
            out[c] = np.nan
    out = out[OUT_COLS]
    out["group"] = out["group"].astype("Int64")
    out["rank"] = out["rank"].astype("Int64")
    an = out[out["status"] == "Analysed"]
    summary = dict(
        run_date=run_date, asof=str(an["asof"].max()) if len(an) else None, n_fair_value=int(len(fv)), n_analysed=int(len(an)),
        valuation=an["valuation"].value_counts().to_dict(), state=an["state"].value_counts().to_dict(),
        group={int(k): int(v) for k, v in out["group"].value_counts().items()},
        not_analysed=out.loc[out["status"] != "Analysed", "reason"].value_counts().to_dict(),
        stale_fair_values=int(an["flags"].str.contains("STALE_FV").sum()) if len(an) else 0,
        fv_no_date=int(fv["fv_date"].isna().sum()),
        fv_check=int(an["flags"].str.contains("FV_CHECK").sum()) if len(an) else 0,
        price_behind_latest=int((an["asof"] < an["asof"].max()).sum()) if len(an) else 0,
        stop_types=an["stop_type"].replace("", np.nan).dropna().value_counts().to_dict(),
        config={k: v for k, v in cfg.__dict__.items()},
    )
    return out, summary
