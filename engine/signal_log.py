"""Forward-test log (rulebook section 8). Every new Group 1 signal is written with all its inputs, and later runs record what the
price did first: stop, target 1 then stop, target 2, or the horizon (63 sessions) expiring. The valuation filter cannot be tested on
history (past fair values are not available), so this log is how the full rule gets honest evidence over the coming months."""
import os

import numpy as np
import pandas as pd

from .config import CFG

LOG_COLS = ["date", "symbol", "fair_price", "fv_date", "entry", "stop", "stop_type", "t1", "t2", "rr2", "momentum", "flags",
            "status", "result", "days", "max_gain_pct", "max_dd_pct", "ret_horizon_pct"]
TEXT = ("date", "symbol", "fv_date", "stop_type", "momentum", "flags", "status", "result")
NUM = ("fair_price", "entry", "stop", "t1", "t2", "rr2", "days", "max_gain_pct", "max_dd_pct", "ret_horizon_pct")


def load_log(path):
    if not os.path.exists(path):
        return pd.DataFrame(columns=LOG_COLS)
    d = pd.read_csv(path, dtype={c: str for c in TEXT})
    for c in TEXT:
        d[c] = d[c].fillna("")
    for c in NUM:
        d[c] = pd.to_numeric(d[c], errors="coerce")
    return d.reindex(columns=LOG_COLS)


def follow_signal(sig, df, cfg=CFG):
    """Follow one entry-A signal through the bars after its date. The stop wins when one bar touches both levels."""
    idx = df.index.tz_localize(None) if getattr(df.index, "tz", None) is not None else df.index
    d = df[idx > pd.Timestamp(sig["date"])]
    entry, stop, t1, t2 = (float(sig[k]) for k in ("entry", "stop", "t1", "t2"))
    result, days, hit1, mg, md = "", 0, False, 0.0, 0.0
    for i in range(min(len(d), cfg.horizon)):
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
        out.update(status="closed", result=result, days=days, ret_horizon_pct=round(((stop if "stop" in result else t2) / entry - 1) * 100, 1))
    elif len(d) >= cfg.horizon:
        out.update(status="closed", result="t1_expired" if hit1 else "expired", days=cfg.horizon,
                   ret_horizon_pct=round((float(d["Close"].iloc[cfg.horizon - 1]) / entry - 1) * 100, 1))
    else:
        out.update(status="open", result="t1_hit" if hit1 else "", days=len(d), ret_horizon_pct=np.nan)
    return out


def update_log(log, prices, out, prev_groups, today, cfg=CFG):
    """Follow open signals, then add today's new Group 1 signals. prices: {yahoo symbol: DataFrame}; out: run_lane2 DataFrame;
    prev_groups: {display symbol: group from the previous run}. Returns (log, [new symbols])."""
    log = log.copy()
    by_disp = {s[:-3] if s.endswith(".NS") else s: df for s, df in prices.items()}
    for i, s in log.iterrows():
        if s["status"] == "closed" or s["symbol"] not in by_disp:
            continue
        for k, v in follow_signal(s, by_disp[s["symbol"]], cfg).items():
            log.at[i, k] = v
    new = []
    for _, r in out[out["group"] == 1].iterrows():
        if prev_groups.get(r["symbol"]) == 1 or r["entry_mode"] != "A":
            continue
        recent = log[log["symbol"] == r["symbol"]]
        if len(recent) and (pd.Timestamp(today) - pd.to_datetime(recent["date"]).max()).days < cfg.log_cooldown_days:
            continue
        new.append(dict(date=today, symbol=r["symbol"], fair_price=r["fair_price"], fv_date=r["fv_date"], entry=r["entry"], stop=r["stop"],
                        stop_type=r["stop_type"], t1=r["t1"], t2=r["t2"], rr2=r["rr2"], momentum=r["momentum"], flags=r["flags"],
                        status="open", result="", days=0, max_gain_pct=0.0, max_dd_pct=0.0, ret_horizon_pct=np.nan))
    if new:
        log = pd.concat([log, pd.DataFrame(new)], ignore_index=True) if len(log) else pd.DataFrame(new)
    return log.reindex(columns=LOG_COLS), [n["symbol"] for n in new]
