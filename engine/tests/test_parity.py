"""The engine reproduces setup_tracker.py exactly when its two deliberate changes are switched off
(no ATR fallback, 8% stop cap). Guards against the engine drifting away from the tracker you already use."""
import sys
import types

import numpy as np
import pytest

from conftest import ROOT, make_prices
from engine import lane2
from engine.config import CFG
from dataclasses import replace

try:
    import yfinance  # noqa: F401
except Exception:                       # the tracker only needs the import to succeed; no download happens here
    sys.modules["yfinance"] = types.ModuleType("yfinance")
try:
    import setup_tracker as st
except Exception as ex:                 # pragma: no cover
    pytest.skip(f"setup_tracker not importable from {ROOT}: {ex}", allow_module_level=True)

LEGACY = replace(CFG, atr_fallback=False, max_stop_pct=st.MAX_RISK_PCT)
N_SEEDS = 300


def close(x, y):
    if x is None or y is None:
        return x is y
    return bool(np.isclose(x, y, rtol=1e-9, atol=1e-9))


def plan_equal(p, q):
    if p is None or q is None:
        return p is None and q is None
    return all(close(p[k], q[k]) for k in ("entry", "stop", "risk_pct", "t1", "t2", "rr1", "rr2", "be_win")) and p["atr_targets"] == q["atr_targets"]


def test_parity_across_seeds():
    states = {}
    for seed in range(N_SEEDS):
        df = make_prices(seed, vol_scale=0.6 + (seed % 5) * 0.35)
        a_t, a_e = st.analyse(df), lane2.analyse(df, LEGACY)
        if a_t is None or a_e is None:
            assert a_t is None and a_e is None
            continue
        for k in ("px", "atr", "sma20", "sma50", "sma200", "rsi", "hi52"):
            assert close(a_t[k], a_e[k]), (seed, k)
        assert a_t["macd_up"] == a_e["macd_up"] and a_t["obv_up"] == a_e["obv_up"] and a_t["sma50_up"] == a_e["sma50_up"]
        assert np.allclose(a_t["res"], a_e["res"]) and np.allclose(a_t["sup"], a_e["sup"])
        e_t, e_e = st.evaluate(a_t), lane2.evaluate(a_e, LEGACY)
        assert e_t["state"] == e_e["state"], (seed, e_t["state"], e_e["state"])
        assert e_t["mode"] == e_e["mode"] and e_t["notes"] == e_e["notes"] and e_t["reason"] == e_e["reason"], seed
        for k in ("A", "B", "C"):
            assert plan_equal(e_t[k], e_e[k]), (seed, k)
        states[e_t["state"]] = states.get(e_t["state"], 0) + 1
    # the comparison is only meaningful if it covered every state
    assert {"Buy zone", "Pullback watch", "Breakout watch", "Near setup", "No setup"} <= set(states), states
    print("parity states covered:", states)
