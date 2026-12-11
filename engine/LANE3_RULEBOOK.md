# Lane 3 Rulebook: Holdings Monitor (v0.1, draft for review)

Purpose: for every stock you hold, say **Hold, Trim or Exit**, with the reasons in plain words, a **trailing stop** to move up to, and how many shares to sell when the verdict is Trim or Exit.

Lane 3 uses only chart signals and your own position (entry, stop, quantity). Fair price is a secondary input. It never uses fundamentals as a gate.

Nothing here is tested on history yet. The engine suggests; you decide.

---

## 1. What the caller supplies

Per holding (StockFarm already stores the first five):

| Field | Meaning |
|---|---|
| `symbol` | `TCS` or `TCS.NS`. Normalised like Lane 2. |
| `entry_price` | Average buy price |
| `entry_date` | Date of the (first) buy |
| `qty` | Shares currently held |
| `stop` | The stop you hold now (the latest one, after any earlier trailing) |
| `initial_stop` | Optional. The stop you set at entry. Used to measure R (below). Falls back to `stop` if it is under the entry, else to 1.5 x ATR at entry. |
| `original_qty` | Optional. Shares bought before any partial sells. Trim sizes are a share of this. |
| `trims_done` | Optional, 0 / 1 / 2. How many partial sells were already made. Stops the same trim being suggested twice. Default 0. |
| `fair_price` | Optional. From the fair-value list. |

Plus daily price history (about 2 years: Open, High, Low, Close, Volume) for each symbol, and optionally the next results date.

**R** is the risk you took at entry: `entry_price - initial_stop`. A stock up 2R has gained twice what you risked. Targets and trailing steps are expressed in R, so they scale to each stock.

All signals use the last **completed** daily bar (same partial-bar guard as Lane 2).

---

## 2. Data checks (a row is "Not analysed" if any fails)

- No price data, or fewer than 120 daily bars
- Entry date in the future, or quantity not above zero
- Last bar more than 3 sessions old
- Entry price or stop not a positive number, or stop at or above the entry price when `initial_stop` is missing and nothing can replace it (flagged, still analysed using 1.5 x ATR as 1R)

A holding that cannot be analysed is listed first, with the reason, so it is never silently skipped.

---

## 3. The trailing stop

The stop only ever moves **up**. It is a suggestion; StockFarm stores the one you accept.

Stage is set by how far the price has run, measured from the entry in R:

| Stage | When | Stop becomes the highest of |
|---|---|---|
| 0 Initial | Under +1R | Your current stop |
| 1 Breakeven | +1R reached (highest close since entry) | Entry price |
| 2 Trailing | +2R reached, or Target 1 reached | Breakeven, the latest swing low formed after the entry minus 0.5 ATR, and the highest high since entry minus 3 ATR |
| 3 Tight | Over-valued band reached (section 6, rule T5), or a Trim signal is active | As stage 2, but with 2 ATR instead of 3 ATR |

The stop is judged on **closing prices**. A close at or below the stop is an Exit. An intraday dip through the stop that closes above it is not an Exit; it raises the flag `STOP_TOUCHED`.

Why three tools: breakeven protects capital early; the swing low follows the chart structure; the ATR line follows a strong run without being shaken out by one bad day.

---

## 4. Targets and R-multiples for a holding

Lane 3 uses no stored targets. It reads them from the chart:

- **Next resistance**: the nearest resistance level above the current price (same level logic as Lane 2).
- **Target 1**: the first resistance at least +1.5R above the entry (else +2R).
- **Target 2**: the next resistance at least 0.75 ATR above Target 1 (else Target 1 + 2 ATR).

These move as the chart changes. They are shown for reference and drive the Trim rules.

---

## 5. Exit rules (any one gives **Exit**, sell all)

| # | Rule | Test |
|---|---|---|
| E1 | Stop hit | Close at or below the current stop (including the trailed one) |
| E2 | Trend break | Two closes in a row below the SMA50, and MACD below its signal line |
| E3 | Bearish pattern confirmed | Double top, triple top or head and shoulders (section 7), with a close below the neckline |
| E4 | Shock bar | Close more than 2 ATR below the previous close on volume at least 2x the 20-day average |
| E5 | Dead money | 90 sessions held and gain under +0.5R. (At 63 sessions the same condition is only a warning.) |
| E6 | Over-valued and rolling over | Price at or above 115% of fair price **and** (MACD crossed below signal, or RSI fell 10 points from a 70+ peak) |

Exit reasons are listed most severe first. A stop hit is always listed first.

---

## 6. Trim rules (any one gives **Trim** if no Exit rule fired)

| # | Rule | Test |
|---|---|---|
| T1 | Target 1 reached | High at or above Target 1 (close within 1% counts) |
| T2 | Target 2 reached | High at or above Target 2 |
| T3 | Topping pattern forming, momentum cooling | Double or triple top or head and shoulders formed, price below the highest top, and RSI cooling (peak of 68 or more in the last 15 bars, now 10 or more points below it) |
| T4 | Bearish divergence | New 20-bar closing high but RSI makes a lower high and sits under 70 |
| T5 | Over-valued band reached | Price at or above 115% of fair price with momentum still intact. Trim and move to the tight stop (stage 3). |
| T6 | Stretched | RSI at or above 75, and close more than 2.5 ATR above the SMA20 |

**How much to sell** (of the shares you started with)
- First trim (`trims_done` = 0): **30%**.
- Second trim (`trims_done` = 1): **25%** (half of half, as agreed). Together 55% is sold.
- The remaining **45%** rides the trailing stop, with Exit rules only.
- The engine measures these against the original share count. StockFarm should pass `original_qty`; if it is missing, the original is worked out from the current quantity and `trims_done` (current / 0.70 after one trim).
- Share counts are rounded to whole shares, with a minimum of 1. If the position is too small for the percentage to make sense (under 4 shares), the verdict says Trim but names no quantity and says "sell all or hold".
- If two Trim rules fire together, it is still one trim (no double counting).
- T1 can only be the first trim and T2 only the second. T3 to T6 use the next trim that is due.

---

## 7. Bearish patterns (build-first group from strike.money)

Swing highs and lows come from the same pivot logic as Lane 2. A "match" between two highs means within 1.5% or 0.5 x ATR%, whichever is larger. Each top must be at least 5 bars after the one before, and the whole pattern must fit inside 80 bars. The dips between the tops must be at least 3% (or 1.5 ATR) deep.

| Pattern | Definition | Neckline | Confirmed |
|---|---|---|---|
| Double top | Two matching swing highs | Lowest low between them | Close below the neckline by 0.25 ATR |
| Triple top | Three matching swing highs | Lowest of the two dips | Same |
| Head and shoulders | Three swing highs, the middle one at least 1.5% above the other two, the two shoulders within 3% of each other | Lower of the two troughs | Same |

States: **None**, **Forming** (second or third top in place, price still under it and above the neckline), **Confirmed** (neckline broken), **Failed** (close above the highest top by 0.25 ATR; the pattern is dropped).

The measured move (neckline minus the pattern height) is shown as the pattern's downside reference. It is information only.

**Supporting only (never a verdict by itself):** bearish engulfing, evening star, shooting star at a resistance. They appear in the reasons and lift a Forming pattern's warning level.

**Later (approximate group):** rising wedge, broadening top, trendline breaks. **Excluded:** harmonic, Wolfe wave, Elliott wave.

---

## 8. Warnings (shown with any verdict, never change it)

| Flag | Meaning |
|---|---|
| `STOP_TOUCHED` | Intraday low went through the stop, but the day closed above it |
| `NEAR_STOP` | Close within 1 ATR of the stop |
| `RSI_COOLING` | RSI fell from 70 or more but the pattern or trim tests are not met |
| `MACD_CROSS_DOWN` | MACD crossed below signal in the last 3 sessions |
| `BELOW_SMA20` | First close below the SMA20 in an uptrend |
| `OBV_NOT_CONFIRMING` | OBV below its level 20 sessions ago |
| `TIME_WARNING` | 63 sessions held and gain under +0.5R |
| `RESULTS_SOON` | Results due within 3 days. This is only shown; it does not change the verdict. |
| `FV_CHECK` | Price is 3x or more above, or a third or less of, the fair price. Check the number. |
| `GAP_RISK` | Overnight gap of more than 3 ATR in the last 5 sessions |

---

## 9. Verdict and priority

1. If any Exit rule fires, the verdict is **Exit**.
2. Else if any Trim rule fires and a trim is due, the verdict is **Trim**.
3. Else **Hold**, with the suggested stop and the main reason (for example "trend intact, above a rising SMA50, stop raised to 1,234").

Each row also shows the stop stage, the stop basis (Initial, Breakeven, Swing low or ATR line), the distance to the stop in percent, and whether the stop moved today.

**Sort order for the dashboard:** Not analysed, then Exit, then Trim, then Hold with warnings, then Hold. Within each, the largest position value first.

---

## 10. Output columns (see INTEGRATION_CONTRACT.md for types)

`symbol, name, status, asof, price, entry_price, entry_date, qty, pnl_pct, pnl_value, sessions_held, r_multiple, stage, verdict, headline, reasons, flags, sell_qty, current_stop, suggested_stop, stop_basis, stop_moved, stop_distance_pct, next_resistance, target1, target2, pattern, pattern_state, neckline, rsi, atr, sma20, sma50, fair_price, fair_gap_pct, priority, run_date`

`reasons` is a semicolon-separated list, most severe first. `headline` is one line, for example: "Trim half: triple top forming at 1,512, RSI cooling from 74."

---

## 11. Configuration (all in one place, as in Lane 2)

`breakeven_r` 1.0 | `trail_start_r` 2.0 | `chandelier_atr` 3.0 | `tight_atr` 2.0 | `swing_buffer_atr` 0.5 | `target1_min_r` 1.5 | `trim1_pct` 30 | `trim2_pct` 25 | `fv_over_band` 1.15 | `rsi_hot` 75 | `stretch_atr` 2.5 | `time_warn_sessions` 63 | `time_exit_sessions` 90 | `shock_atr` 2.0 | `shock_volume_mult` 2.0 | `pattern_tol_pct` 1.5 | `pattern_max_bars` 80 | `pattern_min_gap_bars` 5

---

## 12. Decisions

Closed:
1. **Trim size**: 30%, then 25% (half of half), then the remaining 45% rides the trailing stop.
2. **Over-valued band** for holdings: 115% of fair price.
3. **Stop logic**: closing-basis stop, with the staged trailing stop in section 3.
4. **Trailing stop and partial exits** are both included.

Open (the defaults apply until you say otherwise):
5. **Dead money**: warning at 63 sessions (about 3 months, the end of your swing window), exit suggestion at 90 (about 4 months). A shorter exit point, such as 75 sessions, is an alternative.

## 13. Known limits

- Patterns come from past highs and lows. A confirmed top can still fail.
- A trailing stop cannot stop a gap-down. It can only be used at the next open.
- Entry date matters. If a holding was topped up later, give the date of the first buy and tell us if the average price changed; R is then approximate.
- Nothing is backtested yet. The first test, as a fast follow, is replaying these exit rules against the Lane 2 forward log, comparing the trailing stop with a fixed stop.
