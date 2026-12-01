"""Probe: can this machine download NSE's daily delivery file, and does it parse? Writes nothing to results/."""
import sys
from datetime import datetime, timedelta, timezone

import requests

import delivery as dv

IST = timezone(timedelta(hours=5, minutes=30))
today = datetime.now(IST).date()
days = dv.recent_weekdays(8, today)
print(f"Probing {len(days)} weekdays up to {today} (IST)\n")
s = requests.Session()
ok = 0
for d in days:
    df, note = dv.fetch_day(d, s)
    line = f"{d} {d.strftime('%a')}: {note}"
    if df is not None:
        ok += 1
        line += f" | {len(df)} EQ/BE rows, {int(df['deliv_pct'].notna().sum())} with delivery %"
    print(line)
    if df is not None and ok == 1:
        print("  sample rows:")
        print(df.head(5).to_string(index=False))
        for sym in ("LUPIN", "RELIANCE", "TCS"):
            x = df[(df["symbol"] == sym) & (df["series"] == "EQ")]
            if len(x):
                r = x.iloc[0]
                print(f"  {sym}: close {r['close']}, traded {int(r['traded_qty']):,}, delivered {int(r['deliv_qty']):,}, delivery {r['deliv_pct']}%")
print(f"\nPROBE RESULT: {ok} of {len(days)} weekdays downloaded and parsed.")
print("Weekdays marked 404 are normally market holidays or a file not yet published; the most recent days may be missing before about 8 PM IST.")
sys.exit(0 if ok else 1)
