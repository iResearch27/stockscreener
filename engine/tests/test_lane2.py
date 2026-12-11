import json
import os
from dataclasses import replace

import numpy as np
import pandas as pd
import pytest

from engine import lane2, signal_log
from engine.config import CFG
from engine.run_lane2 import main as run_main
from engine.symbols import display, to_yahoo
from conftest import NOW, make_prices


# ---------- symbols and fair-value list ----------
def test_symbols_both_forms():
    assert to_yahoo("tcs") == "TCS.NS" and to_yahoo(" TCS.NS ") == "TCS.NS" and to_yahoo("M&M") == "M&M.NS"
    assert display("TCS.NS") == "TCS" and display("TCS") == "TCS"
    assert to_yahoo("") == "" and to_yahoo("nan") == ""


def test_load_fair_values_loose_headers_commas_duplicates():
    df = pd.DataFrame({"Stock Symbol": ["TCS", "tcs.ns", "INFY", "", "HDFCBANK"], "Stock Name": ["Tata", "Tata new", "Infosys", "x", "HDFC Bank"],
                       "Fair Price": ["3,200", "3,300", "1,500.5", "10", "abc"],
                       "Analysis Date": ["2026-10-01", "2026-12-01", "05-11-2026", "2026-01-01", "2026-12-01"]})
    fv, problems = lane2.load_fair_values(df)
    assert list(fv["symbol"]) == ["HDFCBANK.NS", "INFY.NS", "TCS.NS"]
    tcs = fv[fv["symbol"] == "TCS.NS"].iloc[0]
    assert tcs["fair_price"] == 3300 and tcs["name"] == "Tata new"          # latest analysis date wins
    assert fv[fv["symbol"] == "INFY.NS"].iloc[0]["fv_date"] == pd.Timestamp("2026-11-05")   # day-first dates
    assert np.isnan(fv[fv["symbol"] == "HDFCBANK.NS"].iloc[0]["fair_price"])   # bad price kept, will be "No fair value"
    assert any("empty symbol" in p for p in problems) and any("duplicate" in p for p in problems)


def test_load_fair_values_missing_columns():
    with pytest.raises(ValueError):
        lane2.load_fair_values(pd.DataFrame({"a": [1]}))


# ---------- valuation and groups ----------
@pytest.mark.parametrize("ratio,expected", [(0.5, "Under-valued"), (0.85, "Under-valued"), (0.8501, "Fairly valued"),
                                            (1.0, "Fairly valued"), (1.15, "Fairly valued"), (1.1501, "Over-valued")])
def test_valuation_boundaries(ratio, expected):
    assert lane2.valuation_class(ratio) == expected


def test_group_table():
    g = lane2.assign_group
    assert g("Under-valued", "Buy zone") == 1
    assert all(g("Under-valued", s) == 2 for s in ("Pullback watch", "Breakout watch", "Near setup"))
    assert g("Under-valued", "No setup") == 3
    assert all(g("Fairly valued", s) == 4 for s in ("Buy zone", "Pullback watch", "Breakout watch"))
    assert g("Fairly valued", "Near setup") is None and g("Fairly valued", "No setup") is None
    assert all(g("Over-valued", s) == 5 for s in ("Buy zone", "No setup", "Near setup"))


# ---------- stop rule ----------
def chart(px=1000.0, atr=30.0, swing_lo=(950.0,), res=(1100.0, 1200.0, 1300.0)):
    return dict(px=px, atr=atr, swing_lo=list(swing_lo), sma20=px * 0.5, sma50=px * 0.5, sma200=px * 0.5, res=list(res))


def test_structure_stop_used_when_within_cap():
    p = lane2.make_plan(1000.0, chart(swing_lo=(950.0,)))
    assert p["stop_type"] == "Structure" and p["stop"] == pytest.approx(935.0) and p["risk_pct"] == pytest.approx(6.5)


def test_atr_stop_when_structure_too_wide():
    p = lane2.make_plan(1000.0, chart(swing_lo=(880.0,)))       # structure stop 865 = 13.5% below
    assert p["stop_type"] == "ATR" and p["stop"] == pytest.approx(955.0)   # 1.5 x 30 = 45
    assert p["structure_risk_pct"] == pytest.approx(13.5)


def test_atr_stop_never_beyond_cap():
    p = lane2.make_plan(1000.0, chart(atr=60.0, swing_lo=(800.0,)))   # 1.5 x 60 = 90 > 75: the cap binds
    assert p["stop_type"] == "ATR" and p["risk_pct"] == pytest.approx(7.5)


def test_too_volatile_returns_none():
    assert lane2.make_plan(1000.0, chart(atr=90.0, swing_lo=(800.0,))) is None     # 1 ATR = 9% > 7.5% cap


def test_legacy_mode_keeps_wide_stop():
    p = lane2.make_plan(1000.0, chart(swing_lo=(880.0,)), replace(CFG, atr_fallback=False))
    assert p["stop_type"] == "Structure" and p["risk_pct"] == pytest.approx(13.5)


def test_stop_cap_is_configurable():
    p = lane2.make_plan(1000.0, chart(swing_lo=(950.0,)), replace(CFG, max_stop_pct=5.0))    # 6.5% > 5%
    assert p["stop_type"] == "ATR" and p["risk_pct"] == pytest.approx(4.5)


# ---------- targets ----------
def test_targets_not_capped_by_default():
    p = lane2.make_plan(1000.0, chart())
    assert (p["t1"], p["t2"]) == (1100.0, 1200.0)


def test_targets_atr_fallback_when_no_resistance():
    p = lane2.make_plan(1000.0, chart(res=()))
    assert p["atr_targets"] and p["t1"] == pytest.approx(1060.0) and p["t2"] == pytest.approx(1120.0)


def test_optional_fv_cap():
    a = chart()
    p = lane2.make_plan(1000.0, a, cap=1150.0)
    assert (p["t1"], p["t2"]) == (1100.0, 1150.0)
    p = lane2.make_plan(1000.0, a, cap=1050.0)              # no resistance below the cap: midpoint
    assert p["t2"] == 1050.0 and p["t1"] == pytest.approx(1025.0)
    assert lane2.make_plan(1000.0, a, cap=1010.0) is None   # no room under the cap


def test_ratios():
    p = lane2.make_plan(1000.0, chart())
    risk = 1000 - 935
    assert p["rr1"] == pytest.approx(100 / risk) and p["rr2"] == pytest.approx(200 / risk)
    assert p["be_win"] == pytest.approx(100 / (1 + p["rr2"]))


# ---------- flags, price checks ----------
def flags(a_over=None, e_over=None, plan=None, fv=100.0, ratio=0.9, age=10, nxt=None, asof="2026-12-09"):
    a = dict(px=90.0, sma200=80.0, sma50_up=True, obv_up=True, liq_lakh=500.0)
    e = dict(overbought=False, extended=False)
    a.update(a_over or {})
    e.update(e_over or {})
    return lane2.compute_flags(a, e, plan, fv, ratio, age, nxt, asof)


def test_flags():
    assert flags(age=181) == ["STALE_FV"] and flags(age=180) == []
    assert "VALUE_TRAP_CHECK" in flags(ratio=0.70, a_over=dict(px=60.0, sma200=80.0, sma50_up=False))
    assert "VALUE_TRAP_CHECK" not in flags(ratio=0.70, a_over=dict(px=60.0, sma200=80.0, sma50_up=True))
    assert "RESULTS_SOON" in flags(nxt=pd.Timestamp("2026-12-14")) and "RESULTS_SOON" not in flags(nxt=pd.Timestamp("2026-12-20"))
    assert "ILLIQUID" in flags(a_over=dict(liq_lakh=10.0)) and "OBV_NOT_CONFIRMING" in flags(a_over=dict(obv_up=False))
    plan = dict(stop_type="ATR", atr_targets=True, t1=95.0, t2=120.0)
    f = flags(plan=plan, fv=100.0)
    assert {"ATR_STOP", "NO_RESISTANCE", "TARGET_ABOVE_FV"} <= set(f)
    assert "TARGET_ABOVE_FV" not in flags(plan=dict(stop_type="Structure", atr_targets=False, t1=90.0, t2=99.0), fv=100.0)


def test_partial_bar_guard():
    df = make_prices(1, end="2026-12-10")
    from datetime import datetime
    assert len(lane2.drop_partial_bar(df, datetime(2026, 12, 10, 11, 0))) == len(df) - 1      # session open: drop today's bar
    assert len(lane2.drop_partial_bar(df, datetime(2026, 12, 10, 16, 10))) == len(df)         # after close: keep
    assert len(lane2.drop_partial_bar(df, datetime(2026, 12, 12, 11, 0))) == len(df)          # a Saturday: keep


# ---------- ranking ----------
def test_sort_key_order():
    rows = [dict(symbol="o_small", group=5, discount_pct=-20.0), dict(symbol="o_big", group=5, discount_pct=-60.0),
            dict(symbol="g3_few", group=3, discount_pct=30.0, _nmiss=1), dict(symbol="g3_many", group=3, discount_pct=40.0, _nmiss=3),
            dict(symbol="g1_low", group=1, discount_pct=20.0, rr2=2.5), dict(symbol="g1_high", group=1, discount_pct=15.0, rr2=4.0),
            dict(symbol="g1_stale", group=1, discount_pct=30.0, rr2=9.0, _stale=True), dict(symbol="none", group=None)]
    order = [r["symbol"] for r in sorted(rows, key=lane2._sort_key)]
    assert order == ["g1_high", "g1_low", "g1_stale", "g3_few", "g3_many", "o_big", "o_small", "none"]


# ---------- end to end on synthetic prices ----------
def build_universe(n=60, **kw):
    prices, rows = {}, []
    for i in range(n):
        sym = f"S{i:03d}.NS"
        df = make_prices(100 + i, **kw)
        prices[sym] = df
        px = float(df["Close"].iloc[-1])
        ratio = [0.6, 0.75, 0.8, 0.9, 1.0, 1.3][i % 6]
        rows.append(dict(symbol=sym, name=f"Stock {i}", fair_price=px / ratio, fv_date=pd.Timestamp("2026-11-01") if i % 7 else pd.Timestamp("2026-03-01")))
    return pd.DataFrame(rows), prices


def test_end_to_end_invariants():
    fv, prices = build_universe()
    out, summary = lane2.run_lane2(fv, prices, now=NOW)
    assert list(out.columns) == lane2.OUT_COLS and len(out) == len(fv)
    an = out[out["status"] == "Analysed"]
    assert len(an) == len(fv)
    assert set(an["valuation"]) <= {"Under-valued", "Fairly valued", "Over-valued"}
    assert (an.loc[an["valuation"] == "Under-valued", "price_to_fv"] <= CFG.under_ratio + 1e-9).all()
    assert (an.loc[an["valuation"] == "Over-valued", "price_to_fv"] > CFG.over_ratio).all()
    assert an.loc[an["valuation"] == "Over-valued", "group"].eq(5).all()
    assert an.loc[an["valuation"] == "Fairly valued", "group"].dropna().eq(4).all()
    assert (an.loc[an["group"] == 1, "state"] == "Buy zone").all() and (an.loc[an["group"] == 1, "entry_mode"] == "A").all()
    plan = an[an["entry"].notna()]
    assert len(plan) > 0
    assert ((plan["stop"] < plan["entry"]) & (plan["entry"] < plan["t1"]) & (plan["t1"] <= plan["t2"])).all()
    assert (plan["stop_pct"] <= CFG.max_stop_pct + 1e-6).all()
    assert (plan["rr2"] >= CFG.min_rr - 1e-9).all() and (plan["rr1"] >= CFG.near_min_rr1 - 1e-9).all()
    assert plan["stop_type"].isin(["Structure", "ATR"]).all()
    assert (an.loc[an["group"] == 3, "state"] == "No setup").all()
    g3 = an[an["group"] == 3]
    assert (g3.loc[g3["momentum"] == "None", "missing_turn"] != "").all()
    assert an.loc[an["fair_price"] > 0, "fv_age_days"].notna().all()
    ranked = out[out["rank"].notna()]
    assert list(ranked["rank"]) == list(range(1, len(ranked) + 1)) and ranked["group"].is_monotonic_increasing
    assert (an["quality_grade"] == "n/a").all()                     # fundamentals absent: n/a, never an error
    assert summary["n_analysed"] == len(an) and sum(summary["group"].values()) == len(ranked)
    json.dumps(summary, default=str)


def test_distribution_is_not_degenerate():
    fv, prices = build_universe(120)
    out, _ = lane2.run_lane2(fv, prices, now=NOW)
    an = out[out["status"] == "Analysed"]
    assert {"Buy zone", "Pullback watch", "Breakout watch", "No setup"} <= set(an["state"]), an["state"].value_counts().to_dict()
    assert "ATR" in set(an["stop_type"]) and "Structure" in set(an["stop_type"])
    assert {1, 2, 3, 5} <= set(an["group"].dropna().astype(int))


def test_not_analysed_cases():
    df_ok = make_prices(1)
    fv = pd.DataFrame([
        dict(symbol="A.NS", name="a", fair_price=np.nan, fv_date=pd.NaT),                      # no fair value
        dict(symbol="B.NS", name="b", fair_price=500.0, fv_date=pd.NaT),                       # short history
        dict(symbol="C.NS", name="c", fair_price=500.0, fv_date=pd.NaT),                       # stale price
        dict(symbol="D.NS", name="d", fair_price=500.0, fv_date=pd.NaT),                       # no prices at all
        dict(symbol="E.NS", name="e", fair_price=500.0, fv_date=pd.NaT),                       # fine
    ])
    prices = {"A.NS": df_ok, "B.NS": df_ok.iloc[-100:], "C.NS": make_prices(2, end="2026-11-20"), "E.NS": df_ok}
    out, summary = lane2.run_lane2(fv, prices, now=NOW)
    by = out.set_index("symbol")
    assert by.loc["A", "reason"] == "No fair value" and by.loc["B", "reason"].startswith("Insufficient")
    assert by.loc["C", "reason"].startswith("Stale price") and by.loc["D", "reason"] == "No price data"
    assert by.loc["E", "status"] == "Analysed"
    assert (by.drop("E")["status"] == "Not analysed").all() and by.drop("E")["group"].isna().all()
    assert summary["n_analysed"] == 1 and len(summary["not_analysed"]) == 4


def test_fundamentals_delivery_results_pass_through():
    fv, prices = build_universe(6)
    fund = pd.DataFrame({"quality_grade": ["A+"], "quality_score": ["93"], "earnings": ["Strong"], "valuation_tag": ["Cheap vs peers"],
                         "premium_vs_peers": ["-20%"]}, index=["S000"])
    out, _ = lane2.run_lane2(fv, prices, now=NOW, fundamentals=fund, delivery={"S001": "Accumulation"},
                             results={"S002": pd.Timestamp("2026-12-12")}, nifty=make_prices(9)["Close"])
    by = out.set_index("symbol")
    assert by.loc["S000", "quality_grade"] == "A+" and by.loc["S000", "earnings"] == "Strong" and by.loc["S001", "quality_grade"] == "n/a"
    assert by.loc["S001", "delivery"] == "Accumulation"
    assert "RESULTS_SOON" in by.loc["S002", "flags"]
    assert by["rs_3m_vs_nifty"].notna().all()


def test_fv_cap_option_end_to_end():
    fv, prices = build_universe(60)
    out, _ = lane2.run_lane2(fv, prices, replace(CFG, fv_cap_pct=100), now=NOW)
    p = out[out["entry"].notna()]
    assert len(p) > 0 and (p["t2"] <= p["fair_price"] + 0.01).all()
    out0, _ = lane2.run_lane2(fv, prices, now=NOW)
    assert (out0["t2_vs_fv_pct"] > 0).any()                         # uncapped: some targets sit above fair value


# ---------- forward-test log ----------
def bars(rows):
    idx = pd.bdate_range("2026-01-05", periods=len(rows))
    return pd.DataFrame(rows, columns=["High", "Low", "Close"], index=idx).assign(Open=lambda d: d["Close"], Volume=1)


SIG = dict(date="2026-01-02", entry=100.0, stop=95.0, t1=110.0, t2=120.0)


def test_follow_signal_outcomes():
    f = signal_log.follow_signal
    assert f(SIG, bars([(101, 99, 100), (102, 94, 96)]))["result"] == "stop"
    assert f(SIG, bars([(111, 100, 110), (121, 110, 120)]))["result"] == "t2"
    assert f(SIG, bars([(111, 100, 110), (112, 94, 96)]))["result"] == "t1_then_stop"
    assert f(SIG, bars([(125, 94, 100)]))["result"] == "stop"                      # one bar touches both: the stop wins
    r = f(SIG, bars([(105, 99, 102)] * 63))
    assert r["status"] == "closed" and r["result"] == "expired" and r["days"] == 63
    assert f(SIG, bars([(105, 99, 102)] * 5))["status"] == "open"


def test_update_log_adds_once_and_cools_down():
    fv, prices = build_universe(150)
    out, _ = lane2.run_lane2(fv, prices, now=NOW)
    g1 = out[out["group"] == 1]
    assert len(g1) > 0
    log, new = signal_log.update_log(signal_log.load_log("/nonexistent.csv"), prices, out, {}, "2026-12-10")
    assert set(new) == set(g1["symbol"]) and (log["status"] == "open").all()
    log2, new2 = signal_log.update_log(log, prices, out, {s: 1 for s in new}, "2026-12-11")
    assert new2 == [] and len(log2) == len(log)
    log3, new3 = signal_log.update_log(log, prices, out, {}, "2026-12-12")        # inside the cooldown
    assert new3 == []


# ---------- runner (offline) ----------
def test_runner_offline(tmp_path):
    fv, prices = build_universe(12)
    pdir, rdir = tmp_path / "prices", tmp_path / "results"
    pdir.mkdir()
    for s, df in prices.items():
        df.rename_axis("Date").to_csv(pdir / (s[:-3] + ".csv"))
    fvdf = pd.DataFrame({"Stock Symbol": [s[:-3] for s in fv["symbol"]], "Stock Name": fv["name"], "Fair Price": fv["fair_price"].round(2),
                         "Analysis Date": fv["fv_date"].dt.strftime("%Y-%m-%d")})
    fvdf.to_csv(tmp_path / "fv.csv", index=False)
    assert run_main(["--fv", str(tmp_path / "fv.csv"), "--out", str(rdir), "--prices-dir", str(pdir)]) == 0
    for f in ("lane2.csv", "lane2_summary.json", "lane2_state.csv", "lane2_log.csv"):
        assert (rdir / f).exists()
    out = pd.read_csv(rdir / "lane2.csv")
    assert list(out.columns) == lane2.OUT_COLS and len(out) == 12
    # too few prices: refuses to overwrite
    for f in list(pdir.glob("*.csv"))[:8]:
        f.unlink()
    assert run_main(["--fv", str(tmp_path / "fv.csv"), "--out", str(rdir), "--prices-dir", str(pdir)]) == 1


def test_near_setup_text_is_not_a_buy_signal():
    fv, prices = build_universe(150)
    out, _ = lane2.run_lane2(fv, prices, now=NOW)
    near = out[out["state"] == "Near setup"]
    assert len(near) > 0 and near["entry_text"].str.startswith("Near setup, not a signal yet: ").all()
    assert not out.loc[out["state"] != "Near setup", "entry_text"].str.startswith("Near setup").any()


# ---------- email ----------
def test_email_page_and_cli(tmp_path, monkeypatch):
    from engine import email_lane2
    fv, prices = build_universe(150)
    out, summary = lane2.run_lane2(fv, prices, now=NOW)
    out.loc[out.index[out["group"] == 1][0], "name"] = "M&M <Ltd>"          # a listed stock with characters that need escaping
    out.to_csv(tmp_path / "lane2.csv", index=False)
    (tmp_path / "lane2_summary.json").write_text(json.dumps(summary, default=str))
    page = email_lane2.build_html(out, summary)
    for g, label in lane2.GROUP_LABELS.items():
        assert f"{g}. {label} (" in page
    n1 = int((out["group"] == 1).sum())
    assert f"1. Buy zone, under-valued ({n1})" in page
    assert "M&amp;M &lt;Ltd&gt;" in page and "M&M <Ltd>" not in page
    assert page.count("<tr>") >= int((out["rank"].notna()).sum()) // 2        # caps limit the long groups
    monkeypatch.setenv("SKIP_EMAIL", "1")
    import sys, types
    if "momentum_tracker" not in sys.modules:
        sys.modules["yfinance"] = sys.modules.get("yfinance") or types.ModuleType("yfinance")
    assert email_lane2.main(["--results", str(tmp_path)]) == 0
    assert (tmp_path / "lane2_email.html").read_text(encoding="utf-8").startswith("<html>")


# ---------- regressions found on the first real run ----------
def test_email_from_csv_roundtrip_has_no_nan_text(tmp_path):
    """The first real email showed 'nan' flags, '1.0' ranks and an empty 'Waiting for' for stocks with momentum: all from reading the CSV back."""
    from engine import email_lane2
    fv, prices = build_universe(150)
    out, summary = lane2.run_lane2(fv, prices, now=NOW)
    out.to_csv(tmp_path / "lane2.csv", index=False)
    back = pd.read_csv(tmp_path / "lane2.csv", keep_default_na=False, na_values=[""])
    page = email_lane2.build_html(back, summary)
    assert ">nan<" not in page and "nan</td>" not in page and "nan " not in page.replace("nan(", "")
    assert ">1.0<" not in page and "<td style=" in page
    g3 = back[(back["group"] == 3) & (back["momentum"] != "None")]
    assert len(g3) > 0
    for _, r in g3.head(5).iterrows():
        assert str(r["reason"]) in page.replace("&amp;", "&").replace("&#x27;", "'")      # the failing rule is shown, not a blank


def test_fundamentals_both_layouts(tmp_path):
    from engine.run_lane2 import load_fundamentals
    raw = pd.DataFrame({"ticker": ["TCS", "LUPIN.NS"], "sector": ["IT", "Pharma"], "score": [91, 93], "grade": ["A+", "A+"],
                        "earn": ["Strong", "EPS +20%*"], "tag": ["Fair vs peers", "Cheap vs peers"], "premium": [-3.4, -51.0], "tier": ["1 Core", ""]})
    raw.to_csv(tmp_path / "shortlist.csv", index=False)
    f = load_fundamentals(str(tmp_path))
    assert f.loc["TCS", "quality_grade"] == "A+" and f.loc["TCS", "earnings"] == "Strong" and f.loc["LUPIN", "premium_vs_peers"] == "-51%"
    (tmp_path / "shortlist.csv").unlink()
    emailed = pd.DataFrame({"Ticker": ["INFY"], "Quality grade": ["A"], "Quality score": ["88"], "Earnings result": ["Good"],
                            "Valuation tag": ["Fair vs peers"], "Premium vs peers": ["-17%"]})
    emailed.to_csv(tmp_path / "shortlist.csv", index=False)
    f = load_fundamentals(str(tmp_path))
    assert f.loc["INFY", "quality_grade"] == "A" and f.loc["INFY", "premium_vs_peers"] == "-17%"


def test_fv_check_flag():
    assert "FV_CHECK" in flags(ratio=3.0) and "FV_CHECK" in flags(ratio=0.33) and "FV_CHECK" in flags(ratio=91.0)
    assert "FV_CHECK" not in flags(ratio=2.9) and "FV_CHECK" not in flags(ratio=0.34)


def test_fair_value_dates_and_diagnostics():
    df = pd.DataFrame({"Stock Symbol": ["A", "B", "C", "D", "E"], "Stock Name": list("abcde"), "Fair Price": ["1"] * 5,
                       "Analysis Date": ["2026-11-05", "", "05/11/2026", "46000", "not a date"]})
    fv, problems = lane2.load_fair_values(df)
    d = dict(zip(fv["symbol"], fv["fv_date"]))
    assert d["A.NS"] == pd.Timestamp("2026-11-05") and d["C.NS"] == pd.Timestamp("2026-11-05")
    assert d["D.NS"] == pd.Timestamp("1899-12-30") + pd.Timedelta(days=46000)            # Excel serial number
    assert pd.isna(d["B.NS"]) and pd.isna(d["E.NS"])
    assert any("could not be read" in p for p in problems) and any("blank analysis date" in p for p in problems)
    _, problems = lane2.load_fair_values(df.drop(columns=["Analysis Date"]))
    assert any("no Analysis Date column" in p for p in problems)


def test_summary_counts_for_data_quality():
    fv, prices = build_universe(30)
    fv.loc[:4, "fv_date"] = pd.NaT
    prices["S000.NS"] = make_prices(100, end="2026-12-08")                      # one session behind the others
    _, s = lane2.run_lane2(fv, prices, now=NOW)
    assert s["fv_no_date"] == 5 and s["price_behind_latest"] >= 1 and s["fv_check"] >= 0


def test_date_header_with_format_hint_and_two_digit_year():
    df = pd.DataFrame({"Stock Symbol": ["DHANUKA"], "Stock Name": ["x"], "Fair Price": ["1,225"], "Analysis Date (mm-dd-yyyy)": ["11/12/26"]})
    fv, problems = lane2.load_fair_values(df)
    assert not problems and fv.loc[0, "fv_date"] == pd.Timestamp("2026-11-12")           # header says month first
    df = df.rename(columns={"Analysis Date (mm-dd-yyyy)": "Analysis Date"})
    fv, _ = lane2.load_fair_values(df)
    assert fv.loc[0, "fv_date"] == pd.Timestamp("2026-12-11")                            # no hint: day first


def test_structure_stops_rank_before_atr_stops():
    rows = [dict(group=4, stop_type="ATR", rr2=5.8, discount_pct=10), dict(group=4, stop_type="Structure", rr2=2.4, discount_pct=5),
            dict(group=4, stop_type="Structure", rr2=3.1, discount_pct=5)]
    rows.sort(key=lane2._sort_key)
    assert [(r["stop_type"], r["rr2"]) for r in rows] == [("Structure", 3.1), ("Structure", 2.4), ("ATR", 5.8)]
