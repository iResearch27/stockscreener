"""
Email the Lane 2 results (temporary output while the StockFarm Dashboard is not ready).

    python -m engine.email_lane2 --results results

Reads results/lane2.csv and lane2_summary.json, writes results/lane2_email.html, and sends it through the same Gmail settings the other
trackers use (GMAIL_USER, GMAIL_APP_PASSWORD, ALERT_RECIPIENT; SKIP_EMAIL=1 to build the page without sending). lane2.csv is attached.
The email contains your fair prices: it goes only to ALERT_RECIPIENT.
"""
import argparse
import html
import json
import os

import numpy as np
import pandas as pd

from .lane2 import GROUP_LABELS

CAPS = {1: 999, 2: 40, 3: 30, 4: 25, 5: 25}
GROUP_COLOR = {1: "#1a7f4b", 2: "#2f6fd6", 3: "#7a4fc4", 4: "#b9770e", 5: "#667085"}
GROUP_INTRO = {
    1: "Under-valued, in the buy zone now. Entry, stop and targets are from the chart.",
    2: "Under-valued, with a trigger price to wait for.",
    3: "Under-valued but not set up yet: what is missing, or which rule failed.",
    4: "Fairly valued with a chart setup. Targets are from the chart and may pass your fair price.",
    5: "Over-valued: not a buy. Listed for awareness; largest premium first.",
}
FLAG_HELP = {
    "STALE_FV": "fair price older than 180 days", "VALUE_TRAP_CHECK": "30% or more under fair value in a downtrend: check the fair value",
    "ATR_STOP": "stop set by ATR, inside the chart structure", "NO_RESISTANCE": "no resistance overhead: ATR targets",
    "TARGET_ABOVE_FV": "a target is above your fair price", "OVERBOUGHT": "RSI 70 or more", "EXTENDED": "far above SMA50",
    "OBV_NOT_CONFIRMING": "OBV below its level 20 sessions ago", "RESULTS_SOON": "results due within 7 days",
    "ILLIQUID": "average traded value under Rs 25 lakh a day",
    "FV_CHECK": "price is 3x or more above, or a third or less of, your fair price: typo, split or stale value?",
}
TH = "text-align:left;padding:5px 7px;border-bottom:2px solid #d0d5dd;font-size:11.5px;color:#475467;white-space:nowrap"
TD = "padding:5px 7px;border-bottom:1px solid #eef0f3;font-size:12.5px;vertical-align:top"


def _num(v, d=1):
    return "-" if v is None or (isinstance(v, float) and np.isnan(v)) or v == "" else f"{float(v):,.{d}f}"


def _clean(v):
    """'' for blank / NaN (a CSV read back from disk has NaN where a cell was empty), else the value."""
    return "" if v is None or (isinstance(v, float) and np.isnan(v)) else v


def _esc(v):
    return html.escape(str(_clean(v)))


def _int(v):
    v = _clean(v)
    return "" if v == "" else str(int(float(v)))


def _fund(r):
    g = r.get("quality_grade", "n/a")
    if g in ("n/a", "", None):
        return "<span style='color:#98a2b3'>n/a</span>"
    try:
        sc = f" ({float(r.get('quality_score')):.0f})"
    except (TypeError, ValueError):
        sc = ""
    bits = [f"{_esc(g)}{sc}", f"earnings: {_esc(r.get('earnings'))}", _esc(r.get("valuation_tag"))]
    return "<br>".join(f"<span style='font-size:11.5px'>{b}</span>" for b in bits if b and "n/a" not in b)


def _flags(r):
    fl = [f for f in str(_clean(r.get("flags"))).split(",") if f]
    return " ".join(f"<span title='{html.escape(FLAG_HELP.get(f, ''))}' style='background:#f2f4f7;color:#475467;border-radius:4px;padding:1px 5px;font-size:10.5px;white-space:nowrap'>{f}</span>" for f in fl)


def _stock(r):
    return f"<b>{_esc(r['symbol'])}</b><br><span style='color:#667085;font-size:11px'>{_esc(r.get('name'))}</span>"


def _price_fv(r):
    d = r["discount_pct"]
    col = "#1a7f4b" if d >= 15 else ("#c4392d" if d < -15 else "#475467")
    lbl = f"{d:.1f}% under" if d >= 0 else f"{-d:.1f}% over"
    return f"{_num(r['price'])}<br><span style='font-size:11.5px;color:#667085'>fair {_num(r['fair_price'], 0)}</span><br><span style='font-size:11.5px;color:{col}'>{lbl}</span>"


def _plan(r):
    if not isinstance(r.get("entry_text"), str) or not r["entry_text"]:
        return "<span style='color:#98a2b3'>-</span>"
    return (f"{_esc(r['entry_text'])}<br><span style='font-size:11.5px;color:#667085'>stop {_num(r['stop'])} "
            f"(-{_num(r['stop_pct'])}%, {_esc(r['stop_type'])})</span>")


def _targets(r):
    if np.isnan(r["t1"]):
        return "-"
    return f"{_num(r['t1'])} / {_num(r['t2'])}<br><span style='font-size:11.5px;color:#667085'>T2 {r['t2_vs_fv_pct']:+.1f}% vs fair</span>"


def _wait(r):
    if r["group"] == 3:
        txt = _clean(r.get("missing_turn")) or _clean(r.get("reason")) or ""
        return f"<span style='font-size:11.5px'>{_esc(txt)}</span>"
    return ""


def _table(df, g):
    cols = ["#", "Stock", "Price / fair", "Fundamentals", "Momentum", "State"]
    if g in (1, 2, 4):
        cols += ["Plan and stop", "T1 / T2", "R:R to T2"]
    elif g == 3:
        cols += ["Waiting for"]
    cols += ["Flags"]
    head = "".join(f"<th style='{TH}'>{c}</th>" for c in cols)
    body = []
    for _, r in df.iterrows():
        cells = [_int(r["rank"]), _stock(r), _price_fv(r), _fund(r), _esc(r["momentum"]), _esc(r["state"]) + ("<br><span style='font-size:10.5px;color:#98a2b3'>chart only, not a buy</span>" if g == 5 and r["state"] != "No setup" else "")]
        if g in (1, 2, 4):
            cells += [_plan(r), _targets(r), _num(r["rr2"])]
        elif g == 3:
            cells += [_wait(r)]
        cells += [_flags(r)]
        body.append("<tr>" + "".join(f"<td style='{TD}'>{c}</td>" for c in cells) + "</tr>")
    return f"<table style='border-collapse:collapse;width:100%'><tr>{head}</tr>{''.join(body)}</table>"


def build_html(out, summary):
    an = out[out["status"] == "Analysed"].copy()
    parts = [f"<html><body style='font-family:Arial,Helvetica,sans-serif;color:#1b1f24;max-width:1100px'>",
             f"<h2 style='margin:0 0 4px'>Lane 2 Opportunities, {_esc(summary.get('run_date'))}</h2>",
             f"<div style='color:#667085;font-size:12.5px;margin-bottom:10px'>Prices as of {_esc(summary.get('asof'))}. "
             f"{summary.get('n_analysed')} of {summary.get('n_fair_value')} stocks in your fair-value list analysed.</div>"]
    val = summary.get("valuation", {})
    grp = summary.get("group", {})
    parts.append("<p style='font-size:13px;margin:6px 0'>"
                 f"<b>Valuation:</b> {val.get('Under-valued', 0)} under-valued, {val.get('Fairly valued', 0)} fairly valued, {val.get('Over-valued', 0)} over-valued.<br>"
                 + "<b>Listed:</b> " + ", ".join(f"{GROUP_LABELS[g]}: {grp.get(str(g), grp.get(g, 0))}" for g in range(1, 6)) + ".</p>")
    warns = []
    na = summary.get("not_analysed") or {}
    if na:
        warns.append("Not analysed: " + "; ".join(f"{v} x {_esc(k)}" for k, v in na.items()))
    if summary.get("fv_no_date"):
        warns.append(f"{summary['fv_no_date']} fair prices have no readable analysis date, so their age is unknown (STALE_FV cannot fire).")
    if summary.get("fv_check"):
        warns.append(f"{summary['fv_check']} stocks are flagged FV_CHECK: the fair price is far from the market price. Check for a typo, a split or an old value.")
    if summary.get("price_behind_latest"):
        warns.append(f"{summary['price_behind_latest']} stocks are priced as of an earlier session than {_esc(summary.get('asof'))} (no newer bar from Yahoo).")
    if summary.get("stale_fair_values"):
        warns.append(f"{summary['stale_fair_values']} fair prices are older than 180 days (flagged STALE_FV).")
    st = summary.get("stop_types") or {}
    if st:
        warns.append("Stops: " + ", ".join(f"{v} {k}" for k, v in st.items()) + " (ATR means the chart stop was wider than the cap).")
    warns.append("First runs: check a few rows against TradingView before acting. The rules are not backtested yet.")
    parts.append("<ul style='font-size:12px;color:#475467;margin:6px 0 14px'>" + "".join(f"<li>{w}</li>" for w in warns) + "</ul>")
    for g in range(1, 6):
        d = an[an["group"] == g].sort_values("rank")
        parts.append(f"<h3 style='margin:18px 0 2px;color:{GROUP_COLOR[g]}'>{g}. {GROUP_LABELS[g]} ({len(d)})</h3>"
                     f"<div style='color:#667085;font-size:12px;margin-bottom:5px'>{GROUP_INTRO[g]}</div>")
        if d.empty:
            parts.append("<div style='color:#98a2b3;font-size:12.5px'>None today.</div>")
            continue
        parts.append(_table(d.head(CAPS[g]), g))
        if len(d) > CAPS[g]:
            parts.append(f"<div style='color:#667085;font-size:12px;margin-top:4px'>+{len(d) - CAPS[g]} more in the attached lane2.csv.</div>")
    used = sorted({f for s in an["flags"].fillna("") for f in s.split(",") if f})
    if used:
        parts.append("<p style='font-size:11.5px;color:#667085;margin-top:18px'><b>Flags today:</b> " + "; ".join(f"{f} = {FLAG_HELP.get(f, '')}" for f in used) + ".</p>")
    parts.append("<p style='font-size:11.5px;color:#98a2b3'>Screening aid, not investment advice. Full list with every column: attached lane2.csv.</p></body></html>")
    return "".join(parts)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--results", default="results")
    args = ap.parse_args(argv)
    csv_path = os.path.join(args.results, "lane2.csv")
    out = pd.read_csv(csv_path, keep_default_na=False, na_values=[""])
    with open(os.path.join(args.results, "lane2_summary.json")) as fh:
        summary = json.load(fh)
    html_body = build_html(out, summary)
    page = os.path.join(args.results, "lane2_email.html")
    with open(page, "w", encoding="utf-8") as fh:
        fh.write(html_body)
    g = summary.get("group", {})
    n1, n2 = g.get("1", 0), g.get("2", 0)
    subject = f"Lane 2 Opportunities, {summary.get('run_date')} ({n1} buy zone, {n2} to watch)"
    try:
        import momentum_tracker as m                      # the existing trackers' Gmail sender
        m.send_email(subject, html_body, attachments=[csv_path])
    except KeyError as ex:
        print(f"Email not sent: the setting {ex} is missing (GMAIL_USER, GMAIL_APP_PASSWORD).")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
