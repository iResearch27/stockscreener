# Lane 2 Rulebook: Opportunities

**Status:** v0.2, implemented (see section 12 for two clarifications found while building). (v0.1 changes: over-valued stocks are now listed, targets are no longer capped at fair value, stop cap is 7.5%.)
**Date:** 10 Dec 2026
**Covers:** need (ii) stocks in the fair-value list trading below fair value with momentum, and need (iii) entry, stop and exit targets.
**Does not cover:** Lane 1 (stocks outside the list) and Lane 3 (stocks you already hold, including every exit decision).

---

## 1. What this lane answers

For every stock in the fair-value list, once a day after the close:

1. Is it under-valued, fairly valued or over-valued against **your** fair value?
2. Does the chart show momentum, or is it still waiting for a turn?
3. If it is worth acting on: where to enter, where to put the stop, and where the targets are. Targets come from the chart, not from your fair value.

The result is a ranked list in five groups (step 7), one row per stock.

## 2. Inputs

| Input | Required | Detail |
|---|---|---|
| Fair-value list | Yes | `symbol, name, fair_price, analysis_date`. Up to about 1,000 rows. Symbol may be `TCS` or `TCS.NS`; the engine normalises to `TCS.NS` internally and shows `TCS`. If a symbol appears twice, the row with the latest `analysis_date` wins. |
| Daily prices | Yes | Open, high, low, close, volume, adjusted for splits and bonuses. At least 210 sessions per stock. The partial-bar guard applies: a bar for today, built before 15:45 IST, is dropped. |
| Nifty daily prices | Optional | Only for the display-only relative-strength column. |
| Quality grade and score, earnings result, valuation tag | Optional | **Shown for every stock, never used as a rule.** Shows `n/a` where the existing trackers have no data for that stock. |
| Delivery reading | Optional | Pass-through of the existing Accumulation / Neutral / Distribution label. Display only. |
| Next results date | Optional | Used only for the `RESULTS_SOON` flag. |

## 3. Pipeline per stock

### Step 0. Data checks (a stock that fails is listed as "Not analysed" with the reason)
- Fair price missing, zero or negative: `No fair value`.
- Fewer than 210 price sessions: `Insufficient history`.
- Last price bar older than 3 sessions: `Stale price`.
- ATR is zero or not a number: `Bad data`.

### Step 1. Valuation class (price ÷ fair price, using the last close)

| Ratio | Class |
|---|---|
| 0.85 or lower | **Under-valued** |
| Above 0.85 up to 1.15 | **Fairly valued** |
| Above 1.15 | **Over-valued** |

The bands are configurable. The ratio and the percentage discount are always shown.

### Step 2. Momentum label
These reuse the Setup Tracker's own definitions.

- **Confirmed:** price above SMA50, SMA50 higher than 10 sessions ago, price above SMA200, MACD above its signal line, and RSI at least 45 and below 70.
- **Early turn:** price above a rising SMA50, price no more than 5% under SMA200, and MACD above its signal line. This is the "soft trend" case, common for cheap stocks that have just turned up.
- **None:** anything else.

Separate technical flags (never change the label): `OVERBOUGHT` (RSI 70 or above), `EXTENDED` (price at least 6 ATRs above SMA50), `OBV_NOT_CONFIRMING` (OBV lower than 20 sessions ago).

### Step 3. Entry options (unchanged from the Setup Tracker)
- **A, buy now:** the last close.
- **B, pullback:** the nearest support below price (SMA20, SMA50, SMA200, a swing low, or an old high now acting as support), no more than 10% below price.
- **C, breakout:** just above (+0.3%) the nearest resistance above price.

Levels come from swing highs and lows (4 bars each side) over the last 250 sessions, merged when within 1.5% of each other.

### Step 4. Stop (changed: ATR-based when the chart stop is too far)
1. **Structure stop:** the nearest swing-low or moving-average support at least 0.75 ATR below the entry, minus 0.5 ATR. Never closer than 1 ATR.
2. If the structure stop is **7.5% or less** below the entry, use it. `stop_type = Structure`.
3. Otherwise use an **ATR stop**: the distance is the smaller of `1.5 x ATR` and `7.5% of the entry`, but never less than `1 x ATR`. `stop_type = ATR`. The stop then sits inside the chart structure, so a dip to the real support can stop you out. The flag `ATR_STOP` says so.
4. If even `1 x ATR` is above 7.5% of the entry, the stock is too volatile for the cap: no setup, reason `Too volatile for the stop cap`.

Both the cap (7.5%) and the multiplier (1.5) are configurable. At the cap, the money at risk is Rs 3,750 on a Rs 50,000 position and Rs 7,500 on a Rs 1,00,000 position.

### Step 5. Targets (technical only; fair value does not cap them)
1. The two targets are the next two resistance levels at least 0.75 ATR above the entry: swing highs that were rejected before, SMA200 and SMA50 when above price, and the 52-week high. If there are fewer than two, use 2 ATR and 4 ATR above the entry and set `NO_RESISTANCE`.
2. If the two levels are closer than 0.75 ATR to each other, T2 moves to the next level that is.
3. Your fair value does **not** limit the targets. It is used for the valuation class and for one information field and flag: `t2_vs_fv_pct` shows how far T2 sits above or below fair value, and `TARGET_ABOVE_FV` is set when T1 or T2 is above it. Where a target is above your fair value, you are relying on the chart rather than on your valuation for that part of the move.
4. An optional `FV_CAP_PCT` setting exists to cap targets at a percentage of fair value. It is **off by default**.

**Reward to risk** = `(target - entry) / (entry - stop)`. A setup passes when **R:R to T2 is at least 2.0** and **R:R to T1 is at least 1.0**.

### Step 6. Technical setup state (same states as the Setup Tracker)

| State | Rule |
|---|---|
| **Buy zone** | Confirmed momentum, not extended, entry A passes step 4 and step 5 |
| **Pullback watch** | Soft trend (price above a rising SMA50 and no more than 5% under SMA200), entry B passes, and price is within 8% above the B level. MACD is not required, since it often dips during a pullback |
| **Breakout watch** | Above a rising SMA50, price no more than 10% under SMA200, entry C passes, and price is within 4% under the resistance |
| **Near setup** | Misses one rule narrowly: R:R to T1 between 0.9 and 1.0, or price up to 5% under SMA200 |
| **No setup** | Anything else, with the first failing rule written in `reason` |

### Step 7. Action group (valuation x state)

| Group | Rule | What you do |
|---|---|---|
| **1. Buy zone, under-valued** | Under-valued and state is Buy zone | Candidate to buy now: entry, stop, T1, T2 shown |
| **2. Watch, under-valued** | Under-valued and state is Pullback watch, Breakout watch or Near setup | Wait for the trigger price shown: "buy on dip to X" or "buy on close above X" |
| **3. Under-valued, no setup yet** | Under-valued, state is No setup | Wait. If momentum is None, the row lists which turn conditions are missing (close above SMA50, SMA50 rising, MACD above signal, price within 5% of SMA200). If there is momentum but the setup fails (ratio too low, extended, no usable level), the `reason` column says which rule failed |
| **4. Fair value with momentum** | Fairly valued and state is Buy zone, Pullback watch or Breakout watch | Little room to your fair value; the chart targets are shown, and `t2_vs_fv_pct` shows how far they go past it |
| **5. Over-valued (no new buys)** | Over-valued, any state | Informational. Shown with the premium to fair value, momentum and state, so you can spot stocks to avoid or to review if held. The action label reads "Over-valued: not a buy" even when the chart shows a Buy zone |

Fairly valued stocks without a setup are counted in the header and appear in the full CSV, but are not listed in the groups.

### Step 8. Flags (shown, never change the group)

| Flag | When |
|---|---|
| `STALE_FV` | Fair price older than 180 days. It still counts, but the row is marked and ranks below fresh ones in its group. |
| `VALUE_TRAP_CHECK` | Price is 30% or more below fair value, below SMA200 and SMA50 is falling. Means the fair value may be out of date or the thesis may have changed. |
| `ATR_STOP` | The stop was set by ATR because the chart stop was beyond 7.5%. |
| `NO_RESISTANCE` | Targets are ATR multiples because nothing overhead was found. |
| `OVERBOUGHT`, `EXTENDED`, `OBV_NOT_CONFIRMING` | See step 2. |
| `RESULTS_SOON` | Next results date is within 7 days. |
| `TARGET_ABOVE_FV` | T1 or T2 is above your fair price. |
| `ILLIQUID` | Average traded value over 20 sessions is below Rs 25 lakh a day (the Universe Screen's floor). |

### Step 9. Ranking inside each group (no composite score yet)
1. Fresh fair value before stale.
2. Groups 1, 2 and 4: higher R:R to T2 first, then deeper discount.
3. Group 3: fewest missing turn conditions first, then deeper discount.
4. Group 5: largest premium to fair value first.

A weighted score is not used because no weight has been tested. The validation report (fast follow) decides whether one earns its place.

## 4. Output (one row per stock)

| Field | Meaning |
|---|---|
| `symbol`, `name` | `TCS`, display name |
| `asof` | Date of the last price bar used |
| `price` | Last close |
| `fair_price`, `fv_date`, `fv_age_days` | From your list |
| `price_to_fv`, `discount_pct` | Ratio and `(1 - ratio) x 100` |
| `valuation` | Under-valued / Fairly valued / Over-valued |
| `momentum` | Confirmed / Early turn / None |
| `state` | Buy zone / Pullback watch / Breakout watch / Near setup / No setup |
| `group` | 1 to 5, or blank |
| `entry_mode` | A, B or C |
| `entry`, `entry_text` | Price, and words such as "Buy on dip to 4,001" |
| `stop`, `stop_pct`, `stop_type` | Price, distance below entry, Structure or ATR |
| `t1`, `t2`, `t2_vs_fv_pct` | Chart targets, and T2 versus fair price in percent (positive means T2 is above fair value) |
| `rr1`, `rr2`, `breakeven_win_pct` | Ratios and `1 / (1 + rr2) x 100` |
| `rsi`, `sma50`, `sma200`, `pct_vs_sma200`, `atr_pct` | Supporting numbers |
| `rs_3m_vs_nifty` | Display only |
| `missing_turn` | Group 3 only: the conditions still missing |
| `reason` | Why a stock is No setup, or why it was not analysed |
| `flags` | Comma-separated flags |
| `quality_grade`, `quality_score`, `earnings`, `valuation_tag`, `premium_vs_peers` | Fundamentals as available, else `n/a` |
| `delivery` | Pass-through label, else blank |
| `run_date` | Date of the run |

## 5. Parameters (all configurable)

| Parameter | Default | Origin |
|---|---|---|
| `UNDER_RATIO` / `OVER_RATIO` | 0.85 / 1.15 | You |
| `FV_STALE_DAYS` | 180 | You |
| `MIN_RR` / `MIN_RR1` | 2.0 / 1.0 | You / Setup Tracker |
| `MAX_STOP_PCT` | 7.5 | You (was 8.0 in the Setup Tracker) |
| `ATR_STOP_MULT` | 1.5 | New |
| `MIN_STOP_ATR` | 1.0 | Setup Tracker |
| `FV_CAP_PCT` | off | New, optional cap on targets |
| `VALUE_TRAP_PCT` | 70 (price at or below 70% of fair value) | New |
| `RSI_MIN` / `RSI_MAX` | 45 / 70 | Setup Tracker |
| `EXTENDED_ATR` | 6.0 | Setup Tracker |
| `PIVOT_K`, `LEVEL_TOL`, `LOOKBACK_LEVELS` | 4, 1.5%, 250 | Setup Tracker |
| `PULLBACK_WATCH_MAX_ABOVE`, `BREAKOUT_WATCH_MAX_BELOW` | 8%, 4% | Setup Tracker |
| `NEAR200_PCT` | 5% | Setup Tracker |
| `MIN_LIQUIDITY_LAKH` | 25 | Universe Screen |

## 6. Worked examples

The prices, stops and chart targets are from your Setup Tracker output of 1 December 2026. **The fair values are hypothetical** (I do not have your list).

**Example 1: TCS, structure stop**
- Last close and entry A: 2,600.2. Structure stop 2,473.9, which is 4.86% below: within 7.5%, so it is used.
- Chart targets: T1 3,158.98 and T2 3,269.78. Hypothetical fair price 3,200: ratio 0.813, so **Under-valued** (18.7% discount).
- Risk 126.3. R:R to T1 is 4.42 and to T2 is 5.30. With Confirmed momentum and a Buy zone state it is a **Group 1** row.
- T2 is 2.2% above the hypothetical fair price, so the row carries `TARGET_ABOVE_FV`. The chart supports a little more than your fair value.

**Example 2: LTTS pullback entry, ATR stop**
- Pullback entry B: 4,001.0. Chart stop 3,688.26 is 7.82% below, which is beyond 7.5%.
- ATR is about 3.0% of price, roughly 127. ATR stop distance is `min(1.5 x 127, 7.5% of 4,001)` = about 190, so the stop is about 3,811 (4.75% below).
- Chart targets: T1 4,321.1 and T2 4,640.87. R:R to T1 is about 1.7 and to T2 about 3.4. With the chart stop they were 1.02 and 2.05, so the setup only just passed.
- The row carries `ATR_STOP`.

The trade-off in example 2 is real: the tighter stop improves the ratio but sits inside the chart structure. See section 7.

## 7. Effect of the 7.5% cap on your 1 December data

Of the 95 stocks that were in Buy zone, Pullback watch or Breakout watch:
- **92** already had a chart stop within 7.5%. Nothing changes for them.
- **3** (AGIIL, LTTS, ANGELONE) had chart stops of 7.6% to 7.9% and would get an ATR stop instead.
- **0** are rejected as too volatile.

Separately, the Setup Tracker flagged 89 stocks as "stop too wide" for a buy-now entry, and 71 of those ended as No setup. Some of them may qualify under the ATR fallback. The count only appears once the engine runs.

**What to be aware of:** the median stock in your data moves about 3.3% a day on average (ATR as a percent of price), so 7.5% is about 2.3 ATR for a typical stock. That is wide enough that most chart stops hold. The remaining weakness is the ATR fallback itself, a 1.5 ATR stop that is closer than the chart level. The validation report should test it. Until then, `stop_type` and the `ATR_STOP` flag tell you which stops are chart-based and which are noise-based.

## 8. Forward-test log (built in from day one)

Every new Group 1 signal is written to a log with all inputs: date, symbol, fair price and its date, entry, stop, stop type, T1, T2, momentum, flags. Later runs record what happened first (stop, T1, T2, or 63 sessions elapsed), as the Setup Tracker does today. The valuation filter cannot be tested on history (past fair values are not available), so this log is how the **full** rule gets honest evidence over the coming months.

## 9. Differences from the existing Setup Tracker

| Area | Setup Tracker today | Lane 2 |
|---|---|---|
| Universe | Watchlist plus tiered shortlist stocks | Your fair-value list |
| Fundamental gate | Tier 1 to 4 | None. Fundamentals are shown only |
| Valuation | Peer-premium tag | Your fair value: ratio, discount, class |
| Stop cap | 8% and reject | 7.5% with ATR stop, reject only if ATR is above 7.5% |
| Targets | Chart levels only | Same chart levels, not capped. Fair value shown beside them |
| New fields | None | Group, flags, missing turn conditions, T2 versus fair value, relative strength |

The Setup Tracker stays as it is. The engine reuses its logic in a separate folder.

## 10. Decisions (all closed)

1. Over-valued stocks are listed (Group 5, "not a buy"). Fairly valued stocks without a setup are only counted.
2. Fairly valued stocks with a setup are shown as Group 4.
3. Early turn counts as momentum for Groups 2 and 3, including stocks up to 5% under SMA200.
4. Targets are technical and are not capped by fair value.
5. A stale fair value (over 180 days) still qualifies but ranks lower and is flagged.
6. `VALUE_TRAP_CHECK` applies at price 70% of fair value or lower, in a downtrend.
7. Stop cap is 7.5%, with an ATR fallback of 1.5 ATR. Tested first in validation.
8. Ranking in Groups 1, 2 and 4: fresh fair values first, then chart-based (Structure) stops before ATR stops, then higher reward-to-risk, then bigger discount. An ATR stop is tight, so its reward-to-risk looks better than it is.

## 11. Known limits

- Levels come from past prices. They show where the price turned before, not where it will turn next.
- Fair value is only as good as the number you entered and how recent it is. The engine never changes it.
- Nothing here is tested on history yet. Only the technical part (states, stops, targets) can be backtested, and that is the fast-follow validation report.
- Delivery, fundamentals and results dates depend on the existing trackers having data for the stock.
- This is a screening aid, not investment advice. Check the chart before acting.

## 12. Implementation notes (clarifications found while building)

1. **Pullback watch does not require MACD.** v0.2 said "Early turn or Confirmed". The Setup Tracker, which this lane reuses, requires only the soft trend, because MACD usually dips during a pullback. The engine follows the tracker. The rule above now says so.
2. **Group 3 is "Under-valued, no setup yet", not "no momentum yet".** An under-valued stock can have momentum and still fail the setup (for example the reward-to-risk is too low). Those stocks land in Group 3 with the failing rule in `reason`. Stocks with no momentum also get `missing_turn`.
3. **Parity with the Setup Tracker is tested.** With the ATR fallback off and the stop cap at 8%, the engine reproduces the tracker's states, entries, stops, targets, notes and reasons exactly on 300 synthetic price histories covering all five states.
