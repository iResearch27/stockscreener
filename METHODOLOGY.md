# Stock Trackers: Logic and Methodology

Reference document for the trackers built in this repo (`iResearch27/stockscreener`).
It records what each tracker measures, the exact rules and parameters, how it runs,
and the known limitations, so the logic can be rebuilt or tuned later.

**Contents**
1. Overview of the trackers
2. Turnaround screener: Early and Confirmed scoring
3. Confirmed Uptrend tracker
3a. Momentum tracker
3b. Quality tracker (fundamentals)
3c. Earnings tracker
4. TradingView Pine Script dashboard
5. Automation and schedules
6. Repo layout and operating notes
7. Known limitations
8. Ideas parked for later

---

## 1. Overview

| Tracker | Purpose | Where it runs | Output |
|---|---|---|---|
| Turnaround screener (`screener.py`) | Catch stocks turning up from a downtrend, ideally before the obvious crossovers | GitHub Actions | Email table |
| Confirmed Uptrend tracker (`uptrend_tracker.py`) | Find stocks already in a sustained, strong uptrend | GitHub Actions | Email table |
| Momentum tracker (`momentum_tracker.py`) | Give every stock one momentum state (Emerging, Building, Strong, Extended, Fading, Dormant, Neutral) with a suggested action; helps discovery and entry timing | GitHub Actions | Email grouped by state |
| Momentum backtests (`backtest_momentum.py`, `_2.py`, `_3.py`) | Replays the momentum states over about 5 years to measure what each state went on to do and how early it appears at real turning points | GitHub Actions (manual only) | Email with tables |
| Quality tracker (`quality_tracker.py`) | Score each stock 0 to 100 on business quality (returns, growth, balance sheet, cash quality) with a grade and red flags | GitHub Actions (weekly) | Email grouped by grade |
| Earnings tracker (`earnings_tracker.py`) | Show latest quarterly results, results due soon, and whether the price has reacted | GitHub Actions (daily) | Email with results tables |
| Pine Script dashboard (TradingView) | Same turnaround logic as a live on-chart table, up to 40 stocks | TradingView | Table + optional alert |
| Keep Repo Active (`keepalive.yml`) | Stops GitHub pausing scheduled workflows after 60 days of no commits | GitHub Actions | A monthly commit |

**Core motivation:** a stock that has already crossed its SMA50/SMA200 has usually
made part of its move, which leaves less room for return. The turnaround screener
therefore scores *leading* signals (momentum stabilising while price is still below
the averages) separately from *lagging* confirmation signals.

---

## 2. Turnaround screener

Every stock gets two scores from 0 to 6. All checks use daily candles and the latest
bar ("today"). Indicators: SMA 20/50/200; RSI(14) with Wilder smoothing; MACD(12, 26, 9);
On-Balance Volume (OBV).

### 2.1 Confirmed score (lagging: has the turn already happened?)

| # | Condition | Rule |
|---|---|---|
| C1 | Price above SMA50 | Close > SMA50 |
| C2 | Price above SMA200 | Close > SMA200 |
| C3 | Golden cross | SMA50 crossed above SMA200 today, or SMA50 > SMA200 now and SMA50 was at or below SMA200 five bars ago |
| C4 | RSI reclaimed 50 | RSI crossed above 50 today, or RSI > 50 now and RSI three bars ago was at or below 50 |
| C5 | MACD bullish cross | MACD line crossed above the signal line today |
| C6 | OBV rising | OBV now > OBV 10 bars ago |

### 2.2 Early score (leading: is a turn forming?)

| # | Condition | Rule |
|---|---|---|
| E1 | MACD histogram improving while negative | Histogram (MACD minus signal) > histogram 3 bars ago, and histogram < 0 |
| E2 | RSI recovering from oversold | RSI now > RSI 5 bars ago, and RSI 5 bars ago < 35 |
| E3 | Higher swing low | Lowest close of the last 10 bars > lowest close of the 10 bars ending 10 bars ago |
| E4 | OBV bullish divergence | OBV now > OBV 15 bars ago, while close now < close 15 bars ago |
| E5 | Nearing SMA50 from below | 0 < (SMA50 minus close) / close x 100 < 5 (price below SMA50 but within 5%) |
| E6 | Reclaimed the 20-day average | Close crossed above SMA20 today |

The email also shows **% to SMA50**: `(SMA50 - close) / close x 100`. A positive number means
price is still below SMA50 by that much; a negative number means it is already above.

### 2.3 How Early and Confirmed relate

They are not a strict inverse. Think of it as a handoff over time: Early signals tend to
switch on first while price is still below the averages, then fade as Confirmed signals
switch on.

- **Mutually exclusive pairs** (cannot both be true on the same day): C1 vs E5 (price is either
  above SMA50 or below it), and C5 vs E1 (at the MACD cross the histogram turns positive).
- **Can overlap:** C4 with E2, C6 with E4, and E6 with C1/C3.
- There is no fixed total. A stock can score 0/0 (no signal), high on one side, or moderate on both.

### 2.4 Flagging and output

- A stock is **flagged** if Confirmed >= 4 **or** Early >= 4 (`MIN_CONFIRMED_SCORE`, `MIN_EARLY_SCORE` at the top of `screener.py`).
- Email: a "Flagged" table (sorted by Early, then Confirmed), then the full list.
- Columns: Ticker, Price, RSI, % to SMA50, Early/6, Confirmed/6. Scores are plain integers
  (a "4/6" style value was auto-converted to a date when pasted into Excel).
- Subject: `Turnaround Screener - <date> (<N> scanned)`.

### 2.4a Stabilizing after oversold flag and liquidity filter (added Nov 2026)

**Stabilizing** is a separate yes/no flag (not part of the Early/Confirmed scores). It is meant to separate a base
from a falling knife. All four must be true:

1. RSI(14) was below 30 at some point in the last 10 days.
2. The lowest close of the last 20 days was at least 5 trading days ago (no fresh low).
3. The close is back above its 10-day average.
4. The bounce from that low is no more than 15% (so it is not already a chase).

The email shows a "Stabilizing after oversold" table plus Stabilizing and "Bounce from low" columns.
The table lists only stocks with Early >= 2 (`STAB_MIN_EARLY_SCORE`; set to 0 to list all), sorted by Early score
(high to low) and then smallest bounce first. Stabilizing stocks with a lower Early score stay marked "Yes" in the full list. Constants: `STAB_OVERSOLD_RSI`, `STAB_OVERSOLD_LOOKBACK`, `STAB_LOW_WINDOW`,
`STAB_MIN_DAYS_SINCE_LOW`, `STAB_MAX_BOUNCE_PCT`, `STAB_SMA_DAYS`, `STAB_MIN_EARLY_SCORE`.

**Liquidity filter.** A stock is low-liquidity if its 20-day average volume is under 100,000 shares or its
average traded value is under Rs 1 crore per day (`MIN_AVG_VOLUME`, `MIN_AVG_TRADED_VALUE`). Low-liquidity stocks are
still listed in the full table, marked "(low liq)", but are excluded from the Flagged and Stabilizing tables.
The email also shows "Avg Vol (20d)".

### 2.5 Data handling

- Source: `yfinance` (Yahoo Finance), 2 years of daily bars, split/dividend adjusted.
- Tickers use Yahoo format with the `.NS` suffix for NSE (e.g. `RELIANCE.NS`), listed in `watchlist.txt` (the one shared list).
- Downloaded in batches of 50 with one retry after a 5-second wait and a 1-second pause between batches.
- A ticker with fewer than 210 rows of history is skipped and logged as "Skipping ...".

---

## 3. Confirmed Uptrend tracker

Looks for strength and durability rather than the transition. Each stock scores 0 to 6.
The benchmark is the Nifty 50 (`^NSEI`).

| # | Condition | Rule |
|---|---|---|
| U1 | Near 52-week high | Within 10% of the highest close of the last 252 trading days |
| U2 | Aligned bullish structure | Close > SMA50 and SMA50 > SMA200 |
| U3 | Sustained above SMA50 | Every one of the last 20 closes was above that day's SMA50 |
| U4 | Higher highs and higher lows | 20-day high now > 20-day high 20 bars ago, and 20-day low now > 20-day low 20 bars ago |
| U5 | Outperforming Nifty | Stock's 63-day (about 3 months) return > Nifty's 63-day return |
| U6 | Sustained momentum | Average RSI(14) over the last 10 days > 50 |

- **Flagged** if score >= 4 (`MIN_UPTREND_SCORE`). Sorted by score, then by "vs Nifty (3M)".
- Email columns: Ticker, Price, % From 52wk High, 3M Return, vs Nifty (3M), Avg RSI (10d), Uptrend/6.
  The Nifty 3-month return is shown at the top. "vs Nifty (3M)" is the most informative column to scan first.
- **Pullback to SMA50 flag** (added Nov 2026, separate from the 6-point score; an entry watch, not a trend signal).
  All must be true: SMA50 above SMA200 and higher than 10 days ago, close above SMA200, 3-month return beating Nifty,
  close between 2% below and 3% above the SMA50, and close at least 3% below its 20-day closing high.
  It deliberately does not require U3, since a pullback may briefly touch or dip under the SMA50.
  The email adds a "Pullback to SMA50 (entry watch)" table (SMA50, % vs SMA50, % off 20d high) and a Pullback column.
  Constants: `PULLBACK_ABOVE_PCT`, `PULLBACK_BELOW_PCT`, `PULLBACK_MIN_DROP_PCT`, `SMA50_SLOPE_DAYS`.
  A pullback can still turn into a trend break, so a stop below the SMA50 is sensible.
- Watchlist: the shared `watchlist.txt` (same ticker format).
- A ticker with fewer than 260 rows of history is skipped (it needs about a year for the 52-week high and SMA200).
- Tunable constants at the top of `uptrend_tracker.py`: `NEAR_52WK_PCT`, `SUSTAINED_DAYS`, `SWING_LOOKBACK`, `RS_LOOKBACK`, `RSI_SUSTAIN_DAYS`.
- Bug fixed during setup: newer `yfinance` versions return multi-level column names even for one ticker,
  which made the Nifty return calculation fail. The script now flattens the columns first.

---

## 3a. Momentum tracker (added Nov 2026)

Answers "does this stock have the right amount of momentum right now?" For a stock you like, the ideal is
early-to-mid momentum (the market starting to notice it), not maximum momentum (already run). Every stock
gets one state. It reads the shared `watchlist.txt` and ranks stocks against each other,
so it needs the whole list scored in one run. Run schedule: 4:10 PM IST, Monday to Friday (`momentum_tracker.yml`).

**Inputs**
- **Relative strength (RS):** `RS_raw = 0.2*R21 + 0.4*R63 + 0.2*R126 + 0.2*R252` (R = % return over N trading days).
  `RS_rank` = percentile of RS_raw among all stocks scanned (0 to 100). `RS_change` = RS_rank today minus RS_rank 21 trading days ago.
  `vs Nifty` = stock's 63-day return minus Nifty's 63-day return.
- **Trend points (0 to 4), one each:** close > SMA50; SMA50 > SMA200; close > SMA200; SMA50 higher than 10 days ago.
- **Participation (0 to 3), one each:** OBV above its 20-day average and above its value 20 days ago;
  up-day volume / down-day volume over 20 days > 1.1; 10-day average volume >= 50-day average volume.
  Labels: Confirming (3), Mixed (1 or 2), Not confirming (0).
- **Stretch:** `ext_ATR = (close - SMA50) / ATR14` (ATR = average true range, a measure of typical daily movement,
  so a calm bank and a volatile small-cap are comparable). Stretched if `ext_ATR >= 6`, or RSI >= 70 and more than 10% above the SMA50.
- **Absolute momentum (added Nov 2026):** the stock's own 1-, 3- and 6-month returns, independent of the other stocks.
  RS rank only says how a stock compares with your list, so a stock can rank well and still be falling in a weak group.
  Displayed: 3M return. Used in rules: 1-month return (Building) and 6-month return (Strong).
- **Trend quality (display only):** `(exp(slope*252) - 1) * 100 * R^2`, where slope and R^2 come from a straight-line fit
  to the last 90 days of log price. High = fast and steady climb; near zero or negative = flat, choppy or falling.
- **Strength score (0 to 100), sorting only:** `0.5*RS_rank + 0.25*(Trend/4*100) + 0.25*(Participation/3*100)`.
- Also reuses the Stabilizing-after-oversold rules (section 2.4a) and the liquidity filter.

**State rules, checked in this order**

| # | State | Rule | Suggested action |
|---|---|---|---|
| 1 | Low liquidity | Fails the liquidity filter (100,000 shares or Rs 1 crore a day, 20-day average) | Listed separately, no state |
| 2 | Extended | Trend >= 3 and stretched | Don't chase |
| 3 | Strong | Trend >= 3, RS_rank >= 60, vs Nifty > 0, 6-month return > 0 | Add on a pullback |
| 4 | Building | (Stabilizing, or RS_change >= +10 with Trend <= 2) and Participation >= 2 and RS_rank >= 30 and 1-month return > 0 | Buy in tranches |
| 5 | Emerging | RS rank up >= 10 points over **10** days, RS_rank >= 30, close above SMA20, own 10-day return > 0, fast participation >= 2 of 3 | Research now; starter only |
| 6 | Fading | Close below SMA50 and RS_change <= -10 | Avoid / exit |
| 7 | Dormant | RS_rank < 40 and Trend <= 1 | Watch |
| 8 | Neutral | Anything else (catch-all) | Watch |

**Emerging (added Nov 2026)** is the early-warning tier. It uses shorter windows than Building so it appears sooner, at the cost of more false starts.
It is checked after Building (stronger evidence wins) and before Fading, so a stock that turns up fast is not held in Fading by the slower 21-day measure.
Fast participation (0 to 3, one each): OBV above its 10-day average and above its value 10 days ago; up/down volume ratio over 10 days > 1.1;
5-day average volume >= 1.2 x the 50-day average (a volume surge). Treat Emerging as "research now, starter position at most"; add size only when it reaches Building or Strong.

**Sorting:** every table is sorted by strength score (highest first) except Building, which is sorted by RS change
(fastest improvers first), then strength score. The strength score is a level (how strong the stock is now), so a stock
turning up from a weak base can have a low score and still be Building. The email prints the formula.

**Email:** header with Nifty 3M return and a count per state; a "What each state means and what to do" legend
(state, meaning, action); then one table each for Building, Strong, Extended
and Fading (sorted by score); then a compact Neutral/Dormant table (with an Action column); then the low-liquidity
tickers, followed by a plain-language definition of low liquidity.
Columns: Ticker, Score, RS rank, RS chg (21d), vs Nifty (3M), Trend, Participation, Stretch (ATR), RSI, Action.
The same data-check banner and `[CHECK DATA]` subject prefix as the other trackers apply.

**Tuning:** all thresholds are named constants at the top of `momentum_tracker.py`. They are reasoned starting
points, not backtested. Likeliest to need tuning after a few weeks of emails: `STRONG_MIN_RANK`,
`BUILDING_MIN_RS_CHANGE` / `FADING_MAX_RS_CHANGE`, `EXTENDED_ATR_MULT`, `BUILDING_MIN_RET_1M`, `STRONG_MIN_RET_6M`, and the `EMERGING_*` constants (rank-change window, minimum rank,
volume-surge multiple). Needs at least 280 rows of history per stock.

**Limits:** price and volume only (no earnings or fundamentals); OBV is crude; ranks are relative to the list you
track, so a weak list gives flattering ranks; states are a sorting aid, not a trading signal.

---

### 3a.1 Momentum backtest (added Nov 2026)

`backtest_momentum.py` replays the momentum states over about 5 years for the stocks in `watchlist.txt`, calling the same
functions as the live tracker so the rules cannot drift apart. Run it manually: Actions -> Momentum Backtest -> Run workflow
(`backtest_momentum.yml`, about 10 to 20 minutes). Results arrive by email. It runs two variants side by side: the current windows,
and a faster-window variant (10-day rank change, 10-day volume windows, 5-day SMA50 slope, 10-day "1-month" return, more weight on recent returns).

**Output 1, what each state went on to do:** observations of each state (sampled every 5 trading days) with average and median 21-day
forward return, hit rate (share positive), excess return versus Nifty at 21 and 63 days, compared with an all-stocks baseline.
A state is only useful if it beats the baseline.

**Output 2, how early each state shows up:** a turning point is the lowest close within +/-40 trading days that was followed by a rally of
15% or more within 63 days. For Emerging, Building and Strong (and the first of the three) it reports the share of turning points caught,
the median days from the low to the first appearance, and the median share of the low-to-peak rally already gone by then.

**Limits:** the watchlist is today's list, so it has survivorship bias (it favors stocks that survived and did well); neighboring observations
overlap, so the effective sample is smaller than the count suggests; no costs or slippage; lag is only accurate to about the sampling step;
the thresholds were not tuned on this data, but tuning them from this report will make results look better than they will be live.
Environment variables `BT_STEP` and `BT_MAX_TICKERS` allow a quicker, smaller run.

---

### 3a.2 Momentum backtest #2: which rules have an edge? (added Nov 2026)

`backtest_momentum_2.py` (workflow `backtest_momentum_2.yml`, manual, about 10 to 15 minutes) follows up the first backtest, which found that the
strength states (Strong, Extended) beat the all-stocks baseline while the recovery states (Building, Emerging) did not. It replays the states once
with the live functions, stores the metrics, and evaluates many candidate rules on them:

- **Edge** = average over dates of (rule's average forward return minus all-stocks average on the same date), at 21 and 63 trading days. This removes market-wide moves.
- **t-statistic** (rough) with a correction for overlapping observations; above about +2 or below -2 suggests the edge is unlikely to be luck.
- **Risk:** average worst fall from entry within the next 63 days, and the share of observations where that fall exceeded 15%.
  The table starts with an all-liquid-stocks baseline row so the risk columns can be compared with the average stock.
- **Honesty checks:** results split into a first half and a second half ("Holds in both halves?" is Yes only if the edge is positive at both horizons in both halves),
  and into up markets and down markets (Nifty's own 3-month return positive or not).
- **Candidates:** current states and flags (including Stabilizing and Pullback to SMA50), six tighter versions of Building, and simple alternatives
  (a Reclaim rule, Strong near the SMA50, top 20% by RS rank, and top 20% by RS rank beating Nifty with a positive 6-month return).

Limits as for the first backtest, plus: testing many rules raises the chance that one looks good by luck, so prefer rules that hold in both halves, have a clearly
positive t, and make sense on their own. Do not tune the live tracker on this report alone.

---

### 3a.3 Momentum backtest #3: can relative strength find winners early? (added Nov 2026)

`backtest_momentum_3.py` (workflow `backtest_momentum_3.yml`, manual, about 10 to 15 minutes; needs `backtest_momentum_2.py` in the repo) follows up backtest #2,
where the recovery states (Building, Emerging) showed no edge and more downside, and "top 20% by RS rank" was the only rule with a t-score near 2
(its edge faded in the second half). It reuses #2's replay and statistics (edge versus all stocks on the same date, rough t-score, worst fall within 63 days
with a baseline row, first half versus second half, up versus down markets) on about 20 relative-strength rules:

- **Quintiles of RS rank** (below 20, 20-40, 40-60, 60-80, 80+): relative strength is only convincing if performance rises step by step with rank.
- **Early leaders:** just entered the top 20% (rank jump over 21 or 10 days), rising through the ranks, long-standing leaders (for comparison).
- **52-week-high ideas:** within 3% of the high, within 5% with RS rank 70+, a fresh 52-week breakout (last 5 days) alone, with a volume surge (5-day volume 1.5x the 50-day), and with RS rank 70+.
- **Leader refinements:** leader not yet Extended, leader and Extended, leader near the SMA50, leader with a smooth trend (trend quality above 30), leader with a volume surge, leader beating Nifty with a positive 6-month return.

Because about 20 rules are tested, treat a |t| below about 3 as suggestive only. Backtest #2's replay now also stores 52-week-high distance, a 5-day breakout flag, a volume ratio and earlier RS ranks.

---

## 3b. Quality tracker (added Nov 2026)

**Question answered:** is this a fundamentally strong business, one worth holding through a pullback? It is a filter for
choosing which stocks deserve attention, not a buy signal. The Momentum and Earnings trackers handle timing.

**Data:** annual income statement, balance sheet and cash flow from Yahoo Finance, usually 3 to 4 years. Runs weekly
(Saturday 5:00 PM IST), because fundamentals only change when companies report. Reads `watchlist.txt` and also
writes `quality_scores.csv` on the runner.

**Operating companies (100 points):**

| Pillar | Metric | Points | 0 points at | Full points at |
|---|---|---|---|---|
| Profitability (30) | ROCE (EBIT / (total assets - current liabilities)), 3-year average | 15 | 10% | 25% |
| | ROE (net profit / equity), 3-year average | 15 | 10% | 22% |
| Growth (30) | Sales CAGR | 10 | 0% | 20% |
| | Profit CAGR (credit capped at 30%) | 10 | 0% | 20% |
| | Share of years with profit growth | 10 | 0 | all |
| Balance sheet (20) | Debt / equity (lower is better) | 10 | 1.5 | 0.3 |
| | Interest cover (EBIT / interest, capped at 20) | 10 | 2x | 10x |
| Cash quality (20) | Operating cash flow / profit (profit years only) | 10 | 0.5 | 1.1 |
| | Free cash flow positive in the latest year | 5 | no | yes |
| | Operating margin change over the period | 5 | -3 points | +1 point |

**Banks and other lenders (100 points):** debt, ROCE and cash flow do not mean the same thing for a lender, so they are scored on
ROE 30 (8% to 20%), ROA 20 (0.5% to 2% for banks, 0.5% to 3% for other lenders), profit CAGR 15 (0% to 20%), sales CAGR 10 (0% to 15%), years of profit growth 10, and
capital strength 15 (equity / total assets, 6% to 12%). Loan quality (bad loans) is not available from Yahoo, so it is not scored.
Insurers are scored as operating companies.

**Finance arms:** companies whose consolidated accounts include a lending arm (M&M, Ashok Leyland, Titan, L&T) have debt/equity, interest cover and
cash-flow measures left out of the score, because the loan book distorts them. The list is the constant `FINANCE_ARM_TICKERS` at the top of
`quality_tracker.py`.

**Lender, insurer and merger adjustments (Nov 23):** lenders skip the debt and cash tests and bad-loan data is missing, so they need 90+ for A+ and a higher
ROE bar (20%). Insurers are scored on the few metrics Yahoo provides and cannot be A+. Tickers in `MERGER_DISTORTED` (HDFCBANK) carry a caution note.

**Low-base growth:** a profit CAGR above 60% is noted ("Low-base growth") and earns no credit above 30%.

**Time periods** (annual statements from Yahoo, usually 4 financial years; the latest year is the last full year reported, not trailing twelve months):
ROCE, ROE, ROA and Cash/Profit are 3-year averages (Cash/Profit over profit-making years only); sales and profit CAGR run from the oldest to the latest year available;
years of profit growth and operating margin trend use all years available; debt/equity, equity/assets, interest cover, free cash flow and the "profit fell last year" flag use the latest year only.
The same table appears at the top of the email.

**Scoring rules:** points scale linearly between the two ends and are clipped. If some metrics are missing, the score is rescaled over
the ones available. A stock with under 60% of the score computable is listed as "not scored" instead of being graded.
Grades: **A+ 85+ with no red flags (90+ for lenders, and insurers are not eligible)**, A 70 to 85, B 55 to 70, C 40 to 55, D below 40. (The thresholds were tightened on Nov 23, 2026, because the first
run graded 56% of the watchlist A. On that run's data the new rules put roughly 6% at A+ and a third at A.)

**Red flags:** ROE below 8%; ROCE below 10%; debt/equity above 1.5; interest cover below 2.5; operating cash flow under 60% of
profit; negative free cash flow; sales shrinking over the period; profit fell in the latest year. Debt and cash flags are skipped for finance-arm companies.

**Limits:** Yahoo's coverage of Indian companies is patchy and sometimes wrong, especially for small caps. Promoter holding,
pledging and one-off items are not captured. Three to four years is a short history. All weights and cut-offs are starting values,
not backtested. Fundamentals are hard to backtest properly because that needs the figures known on each past date, not today's
restated ones.

---

## 3c. Earnings tracker (added Nov 2026)

**Question answered:** what were the latest results, and has the market priced them in yet? Runs Monday to Friday at 4:30 PM IST.

**Result quality** is judged from actual growth against the same quarter last year (from Yahoo's quarterly statements), not against
analyst estimates, because Yahoo has estimates for few Indian stocks.

**Operating profit, not net profit, decides the grade.** Net profit moves with the tax rate and one-off items, so the grade uses EBIT growth
(pre-tax profit for banks and lenders, which have no operating income). EBITDA, EBIT, pre-tax profit, net profit and book value growth
are all shown in the table. Net profit only has to be not down for a Strong or Good grade.

**Book value** growth (per share when the share count is available, otherwise total equity) is shown for every stock and is required for a
bank or lender to be graded Strong (up 10%+). It comes from Yahoo's latest balance sheet, which can be older than the income statement.

| Result | Rule |
|---|---|
| Strong | Sales up 10%+, operating profit up 15%+, net profit not down, EBIT margin not down more than 100 bps (skipped for banks and lenders, which instead need book value up 10%+), or the company turned profitable with sales up 5%+ |
| Good | Sales up 5%+, operating profit up 5%+, net profit not down |
| Weak | Operating profit fell, or the company made a loss |
| Mixed | Everything else, including profit up while sales fell. Listed in its own table |

A **profit note** appears when net profit moved 40+ points differently from operating profit (tax or other income, or a one-off), or net profit
fell 70%+ while operations did not. Check the company's own results for those.

**Price context** uses the result date from Yahoo's earnings calendar. When Yahoo has no date, it is estimated as the trading day before the
biggest volume spike (at least 2x the prior 20-day median) between 15 and 80 days after quarter-end, and shown with "~":
- **Reaction (1d):** close one trading day after the result date versus the close before it.
- **Since result:** latest close versus the close before the result date.
- **Run-up before:** gain in the 20 trading days before the result.
- **Trend:** above or below the SMA200.

**Sections in the email:**
1. Results due in the next 14 days, with the 1-month return and last quarter's quality. A stock that already ran up needs a better-than-expected result to rise further.
2. Strong or good results with a **muted** price reaction: price up less than 5% and down less than 3% since results, and not below the SMA200. This is a research list based on the idea of post-earnings drift (prices sometimes keep adjusting for weeks after good news). It is not a buy signal, and the first step is to find out why the market is not reacting.
3. All strong and good results, with notes **Sold on good news** (down 3%+ after the result) and **Ran before results** (up 10%+ in the prior 20 days).
4. Weak results, then Mixed results.
5. Limited history: stocks with no year-ago quarter are shown with sequential (quarter-on-quarter) changes, which are seasonal and not graded.
6. Not analysed lists (no data from Yahoo; too little history), so coverage is always visible. The summary line gives the counts.
7. Stocks that have not yet reported the latest quarter.

**"Reported" test:** the current cycle is the most recent quarter-end among stocks that reported within the last 130 days. A stock counts as
reported if its latest quarter ends within 20 days of that.

**Fixes of Nov 23 (after the first real run):** stocks with sales but no profit figures are no longer called Mixed; they go to the limited-history table. That table now also shows
**EPS YoY** from Yahoo's earnings history (reported EPS this quarter vs about a year earlier), the only year-on-year view available for stocks whose income statement is short.
Estimated result dates are confined to 7 to 45 days after quarter-end (60 days after March), the SEBI deadlines. **Sold on good news** (1-day fall of 3%+) is checked before Muted, and a
new **Lagging** list shows good results with the price down 3%+ since but still above the SMA200. Book value changes beyond 40% are flagged as probable splits, bonus issues or demergers.
Tickers whose price download failed are retried one at a time, without threads (the shared downloader in `momentum_tracker.py` now uses a private yfinance cache, because a locked cache silently dropped Kotak Bank). The Earnings tracker needs only 40 days of prices (the trend shows "-" below 210), so recently re-listed stocks are no longer dropped. Estimated result dates start 21 days after quarter-end. The limited-history table is sorted by EPS growth and tags "EPS up, trend intact" (EPS +15% or more, above the SMA200).

**Screener.in fallback (manual export, added Nov 23):** `screener_import.py` reads `screener_export.xlsx` from the repo root. Screener's own year-on-year quarterly growth
(Qtr Sales Var %, Qtr Profit Var %) is used for stocks where Yahoo has no year-ago quarter, which grades them like the rest (net profit basis, because the export has no
quarterly operating profit unless you add it). Where Yahoo does have a number, the two are compared and a note appears when net profit growth differs by 30+ points.
Stocks are matched by the symbol inside the company link in the .xlsx file (CSV exports have no links and cannot be used). Screener's quarter is accepted only if its quarterly sales agree
with Yahoo's latest quarter within 25% (not checked for lenders). The email shows which export was used and its date. Export once after most companies have reported
(late Nov, mid Feb, mid May, mid Aug) and commit it; the daily tracker keeps using the same file until you replace it.

**Label rules tightened (Nov 23, second run):** **Muted** now needs a known trend above the SMA200 and a first-day reaction under 8% (a big jump that faded, such as HEG, is not muted).
When the result date is only estimated from the volume spike, no price label (Sold on good news, Lagging, Muted, Ran before results) is given; the row says "Date estimated: price labels withheld",
because the labels depend on the date being right.

**Limits:** yearly comparison needs 5 quarters of data and Yahoo sometimes gives only 4, so those stocks get the sequential view only. EBITDA is missing
for some companies, and estimated result dates can be a day off or catch another volume event. A strong quarter can come from one-off gains and does not make a strong stock, so check the
Quality tracker and the company's own results. Thresholds are starting values, not backtested.

---

## 3d. Valuation tracker (added Nov 2026, version 1)

**Question answered:** how much am I paying for what a company earns and how fast it grows? It sits between Quality (is it a good business?) and Earnings/technicals (is something happening now?).
It is a risk and sizing aid, not a buy or sell signal: valuation says little about the next 1 to 3 months, and expensive stocks can keep rising.

**Inputs:** the manual Screener.in export `screener_export.xlsx` (columns used: P/E, Ind PE, EV / EBITDA, CMP / BV, ROE 3Yr, Profit Var 5Yrs %; a historical P/E column is used if present), `watchlist.txt`, and an optional `peers.csv`.
Only stocks in both the export and the watchlist are valued. Runs Monday 8:00 AM IST (`valuation_tracker.yml`), or on demand.

**Method**
- **Peer P/E:** the median P/E of the peers listed for that stock in `peers.csv` (peers with a negative P/E or above 100 ignored; at least 3 needed), otherwise Screener's industry P/E.
- **Premium** = P/E / peer P/E - 1. Cheap: -20% or lower. Fair: up to +20%. Rich: up to +50%. Stretched: above +50%.
- **PEG** = P/E / 5-year profit growth (growth capped at 40%; not shown below 5%, or above 60% a year, where the growth comes from a tiny starting profit and is not a reliable guide). At or below 1 the premium is "backed by growth"; above 2.5 it is not. A cheap stock with low growth is noted as a possible value trap.
- **Own history:** if the export has a 3, 5 or 10-year historical P/E column, the premium to it is shown and noted when 25% above or 20% below.
- **Lenders** (banks and NBFCs): judged on P/B divided by ROE against the median of lenders in the export, not on P/E.
- **Cyclicals** (steel, cement, oil, metals, commodity chemicals, paper and similar, by Yahoo's industry wording): not tagged, because P/E is lowest at peak profits. EV/EBITDA and P/B are shown instead.
- **Insurers** are not valued.
- **Types** (lender, insurer, cyclical) come from Yahoo's sector and industry and can be overridden in `peers.csv` (for example, Asian Paints is "Specialty Chemicals" on Yahoo but is a consumer company).

**peers.csv:** columns `ticker, peers, type`. `peers` is a semicolon-separated list of tickers that must also be in the export. Start with the conglomerates the email lists under "Peer groups to check"
(Reliance, L&T, M&M, ITC and similar), where an industry P/E is a poor yardstick.

**Limits:** Screener's industry P/E is a rough yardstick (the method behind it is not published) and mixes different businesses. A premium can be earned or a bubble, and a discount can be a bargain or a trap.
Growth is a 5-year history, not a forecast. Screener's figures are as of the export date. Version 1 does not yet combine with the other trackers into one shortlist.

---

## 4. TradingView Pine Script dashboard

Pine Script v6 indicator ("Multi-Stock Turnaround Screener") using the same 12 conditions and the
same parameters as section 2.

- **Stock list:** one text box in the indicator settings, one symbol per line (e.g. `NSE:AXISBANK`).
  Adding a stock means adding a line there; the table resizes itself.
- **Hard cap of 40 symbols**, because TradingView limits `request.security()` calls to 40 per script.
  Extra symbols are dropped and a red warning row appears in the table.
- **Table:** Symbol, Price, RSI, % to SMA50, Early/6, Confirmed/6. Hover over a score cell to see
  which individual conditions passed (Y/N). Colour coding: 5-6 solid green, 4 light green, 3 orange, below 3 red.
- **Alerts:** one alert, not one per stock. The script builds a message such as
  `EARLY: <symbols> | CONFIRMED: <symbols>` and sends it through `alert()`. To use it, create one alert on the
  indicator with the condition **Any alert() function call** and frequency **Once Per Bar Close**.
- **Inputs (Settings):** minimum Early/Confirmed score to flag (default 4), OBV lookbacks (10 and 15),
  swing-low lookback (10), "near SMA50" threshold (5%).
- **Limit:** per-stock named alerts are not possible with a dynamic list, which is why the single dynamic alert is used.
- **Pine vs Python:** the rules are the same, but TradingView uses its own price data and built-in indicator
  functions, while Python uses adjusted Yahoo data and its own implementations. Small differences in values are normal.

---

## 5. Automation and schedules

Times are IST; GitHub schedules use UTC (IST = UTC + 5:30, no daylight saving). GitHub's scheduler is
best-effort and can run a few minutes late.

| Workflow file | Runs | Cron (UTC) |
|---|---|---|
| `daily_screener.yml` | Turnaround screener, Mon-Fri 4:00 PM IST | `30 10 * * 1-5` |
| `uptrend_tracker.yml` | Uptrend tracker, Mon-Fri 4:00 PM IST | `30 10 * * 1-5` |
| `momentum_tracker.yml` | Momentum tracker, Mon-Fri 4:10 PM IST | `40 10 * * 1-5` |
| `quality_tracker.yml` | Quality tracker, Saturday 5:00 PM IST | `30 11 * * 6` |
| `earnings_tracker.yml` | Earnings tracker, Mon-Fri 4:30 PM IST | `0 11 * * 1-5` |
| `valuation_tracker.yml` | Valuation tracker, Monday 8:00 AM IST | `30 2 * * 1` |
| `backtest_momentum.yml` | Momentum backtest, manual only | `workflow_dispatch` |
| `backtest_momentum_2.yml` | Momentum backtest #2 (rule edge), manual only | `workflow_dispatch` |
| `backtest_momentum_3.yml` | Momentum backtest #3 (relative strength), manual only | `workflow_dispatch` |
| `keepalive.yml` | Monthly commit, 1st of each month 3:00 AM UTC | `0 3 1 * *` |

All workflows can also be run by hand from the Actions tab (**Run workflow**).

**Daily bars caveat:** both trackers use daily candles, which only finalise after NSE closes (3:30 PM IST),
and Yahoo can lag after the close. A three-runs-a-day schedule (9:30 AM, 1:30 PM, 4:00 PM IST) was
considered but not adopted, because the morning and afternoon runs would only repeat the previous close.
Only the 4:00 PM run carries new information.
Switching to intraday bars was considered and rejected: the SMA/RSI/MACD periods count bars, so on
15-minute bars the "SMA200" would cover about 8 trading days instead of about 10 months, which changes what the signals mean.
Yahoo also only provides about 60 days of intraday history.

**Email delivery:** Gmail SMTP using an App Password. Three repository secrets are required
(Settings -> Secrets and variables -> Actions):

| Secret | Value |
|---|---|
| `GMAIL_USER` | Gmail address that sends the email |
| `GMAIL_APP_PASSWORD` | 16-character Google App Password (needs 2-Step Verification on) |
| `ALERT_RECIPIENT` | Address that receives the email (can be the same as the sender) |

**Cost:** GitHub Actions is free for public repos (unlimited minutes) and includes 2,000 free minutes per month
for private repos. Each run takes a few minutes, so usage stays far below that.

---

## 6. Repo layout and operating notes

```
stockscreener/
  screener.py               turnaround screener
  momentum_tracker.py       momentum tracker (reads watchlist.txt)
  backtest_momentum.py      momentum backtest (manual run)
  backtest_momentum_2.py    backtest #2: edge, risk, halves, regimes (manual run)
  backtest_momentum_3.py    backtest #3: relative-strength ideas (manual run; imports #2)
  quality_tracker.py        quality tracker (weekly; reads watchlist.txt)
  earnings_tracker.py       earnings tracker (daily; imports momentum_tracker.py)
  watchlist.txt             the ONE watchlist read by every tracker and backtest
  uptrend_tracker.py        confirmed uptrend tracker
  requirements.txt          yfinance, pandas, numpy, lxml
  README.txt                setup steps
  METHODOLOGY.md            this document
  .github/workflows/
    daily_screener.yml
    uptrend_tracker.yml
    momentum_tracker.yml
    quality_tracker.yml
    earnings_tracker.yml
    backtest_momentum.yml
    backtest_momentum_2.yml
    backtest_momentum_3.yml
    keepalive.yml
```

**Adding stocks:** edit `watchlist.txt` only, one Yahoo-format ticker per line. Every tracker reads it (changed Nov 2026; before that,
the turnaround screener read `stocks.txt` and the others read `uptrend_watchlist.txt`, so a stock added to one list was missing from the other trackers).
Duplicates are removed automatically. The Pine Script keeps its own list in the indicator settings.
Lines starting with `#` and blank lines are ignored. Save as plain text.

**Changing thresholds:** edit the constants at the top of the relevant `.py` file and commit.

**Uploading files through the GitHub web page:**
- The uploader places files in whichever folder you opened it from. Workflow files must end up in
  `.github/workflows/`, so open that folder first, then use **Add file -> Upload files**.
- A file can also be moved by opening it, clicking the pencil icon and editing the path in the filename box.

**Problems already hit and their fixes:**
- Workflow not listed in the Actions sidebar: the file had landed in `.github/.github/workflows/`
  (nested folder), then had a stray trailing period in its name. Workflows must live in exactly
  `.github/workflows/` and end in `.yml` or `.yaml`.
- Script crashed with "float() argument must be a string or a real number, not 'Series'":
  the multi-level column issue described in section 3.
- Pine Script rejected a `\` line continuation: Pine does not support it, so long expressions stay on one line.
- Pine tooltip showed garbled characters: check/cross symbols did not render, so plain Y/N is used.
- Run log notices about Node.js 20 and about `ubuntu-latest` moving to Ubuntu 26 (announced for October 19, 2026)
  are informational. If a workflow ever breaks after such a change, update the versions of
  `actions/checkout` and `actions/setup-python` to the latest major release, or pin `runs-on` to an
  explicit Ubuntu version.

**Diagnosing a failed run:** Actions tab -> the failed run -> click the red step -> read the last lines of the log.
Look for lines starting `Traceback`, and for `Skipping` lines that name dropped tickers.

---

## 7. Known limitations

- **Leading signals are noisy.** A high Early score does not guarantee a turnaround; some stocks will keep falling.
  Treat it as a prompt to look closer, and use Confirmed as the follow-through check.
- **Thresholds are untested.** The 4-out-of-6 cut-offs and all lookback windows are reasonable starting values,
  not backtested results.
- **Data source:** `yfinance` is free but unofficial. It can throttle large requests, return gaps for illiquid
  tickers, or lag after the close. Missing tickers show up as "Skipping" lines in the run log.
- **No market-holiday awareness.** On NSE holidays the workflows still run and email the last available close.
- **Technicals only (turnaround, uptrend, momentum).** These trackers do not look at fundamentals, news or company-specific risks. The Quality and Earnings trackers cover fundamentals, with the data limits described in sections 3b and 3c.
- **Equal weighting.** Every condition counts as one point; none is weighted as more important.
- This is a screening aid, not investment advice.

---

## 8. Ideas parked for later

- Extra conditions: relative strength vs sector index, volume surge vs 20-day average, 52-week-high breakout with volume.
- Market-regime filter using India VIX and FII/DII flows (needs a data source other than `yfinance`).
- Delivery percentage, bulk/block deal and shareholding-change data (NSE publishes these; they need separate parsing).
- Market-holiday skip, and an email only when something changed since the last run.
- A separate intraday tool with its own period settings, rather than reusing the daily logic.
- Backtesting the Early and Confirmed thresholds on historical data.

## Combined shortlist (weekly email)

`combined_shortlist.py` joins the latest saved results of the Quality, Earnings and Valuation trackers (`results/quality.csv`, `results/earnings.csv`, `results/valuation.csv`, committed by each workflow) and emails four tiers. A stock is listed only if Quality is A+/A and the earnings pass (Strong or Good; for stocks Yahoo cannot grade yearly, EPS growth of 15%+, marked `*`).

- **1 Core:** valuation cheap or fair against peers and price above the SMA200.
- **2 Waiting for trend:** cheap or fair, price below the SMA200 or trend unknown.
- **3 Good but expensive:** rich or stretched against peers.
- **4 Valuation n/a:** cyclicals, insurers and unvalued stocks.

The email shows what joined a tier or dropped off since the last run and warns when any input is more than 10 days old. `results/shortlist.csv` holds all scored stocks with their tier. Evidence "Net profit only (Screener)" and "EPS only (Yahoo)" is weaker than "EBIT-graded".

## Universe screen (stage 1, weekly)

`universe_screen.py` reads `universe.txt` (NSE symbols with `.NS`) and downloads prices for every stock. A stock is eligible when its median daily traded value (close x volume, last 20 sessions) is at least Rs 25 lakh, the price is at least Rs 20 and there are 210+ sessions of history. Eligible stocks get a momentum score: the percentile rank, among eligible stocks, of the 1-, 3- and 6-month returns (weights 25/45/30). The email shows how many stocks survive at several liquidity floors, so the floor can be set from data, plus the top 30 by momentum. Everything is saved in `results/universe_prices.csv`. If fewer than 85% of tickers download, the old file is kept and a warning is emailed. This is a price-only screen: it says nothing about quality or valuation.

## Universe pre-filter (stage 2, weekly)

`universe_prefilter.py` takes the stocks that passed the price screen and matches each to its row in `screener_export.xlsx` (no company links) using NSE's official company name from `symbol_names.csv` (columns SYMBOL.NS and NAME OF COMPANY) together with price: only Screener rows whose CMP is within 10% of the Yahoo price are considered, and a match needs a similar name (see `universe_match.py` for the three accept rules; names that share only generic words such as "Industries" or "Capital" do not count). No Yahoo requests are made. Banks and lenders are spotted from the export (debt to equity of 3+ and return on assets of 4% or less).

Quality-lite (0 to 100) uses only the export: 3-year ROCE (ROE for lenders) 30 points, 5-year profit growth 20, 5-year sales growth 10, leverage 15 (ROA for lenders), latest quarter's profit and sales growth 25. Hard flags exclude a stock: low returns, a loss this quarter, no P/E, shrinking 5-year profit. Candidates are the top 200 by score plus steady compounders (ROCE 25%+, ROE 18%+ for lenders, low debt, 5-year profit growth 5%+), capped at 350, excluding stocks already on the watchlist. They are written to `candidates.txt`, the input of the full trackers.

## Universe trackers and New ideas (stage 3, weekly)

After the pre-filter, `universe_trackers.yml` runs the Quality, Earnings and Valuation trackers on `candidates.txt` (set through the `STOCKS_FILE`, `UNIVERSE_MODE` and `SKIP_EMAIL` environment variables), one after another, with no emails. Results go to `results/universe_quality.csv`, `universe_earnings.csv` and `universe_valuation.csv`. Earnings and Valuation reuse the Screener rows matched in stage 2 (`results/universe_candidates.csv`) instead of matching again. Valuation uses Screener's industry P/E unless `peers.csv` has an entry for the stock, and benchmarks lenders against the median of all lenders in the export. `combined_shortlist.py` then adds a "New ideas" section: the same four tiers for the candidates (20 rows per tier in the email, everything in `results/universe_shortlist.csv`), with the 6-month return and an "extended" mark for stocks up more than 100%.

## Setup tracker (daily after the close, email on new buy-zone stocks plus a weekly digest)

`setup_tracker.py` says WHEN to look at stocks the other trackers already like. It scans `watchlist.txt` plus every stock with a tier (1 to 4) in `results/shortlist.csv` and `results/universe_shortlist.csv`, downloads prices, and finds support and resistance from the chart: swing highs and lows (the extreme of 4 bars on each side, merged when within 1.5%), the 20/50/200-day averages and the 52-week high.

For each stock it builds a plan for three entries: **A** buy now (last close), **B** buy the nearest support below the price (an average, a swing low, or an old high now acting as support), **C** buy a close just above the nearest resistance. The stop is the nearest swing-low support at least 0.75 ATR below the entry minus half an ATR, and never closer than 1 ATR. Targets are the next two resistance levels at least 0.75 ATR above the entry (ATR multiples of 2 and 4 when there is no resistance overhead, flagged in the note). Ratio = (target - entry) / (entry - stop); win rate needed = 1 / (1 + ratio) for target 2.

States: **Buy zone** (price above the rising 50-day and above the 200-day, MACD above signal, RSI 45 to 70, not 6+ ATR above the 50-day, ratio to target 2 of at least 2:1, to target 1 of at least 1:1, stop within 8%); **Pullback watch** (price above the rising 50-day and above the 200-day, or up to 5% under it; entry B passes the ratio test and the price is within 8% above it, but entry A does not pass); **Breakout watch** (above the rising 50-day and not more than 10% below the 200-day, within 4% under a resistance, entry C passes the ratio test); **Near setup** (above the 50-day and at most 5% under the 200-day, and one of the entries passes the ratio test with the ratio to target 1 as low as 0.9 instead of 1.0, even if the 50-day is falling; the entry shown is buy now if it qualifies, otherwise the pullback, otherwise the breakout, and a breakout entry counts only while the 50-day is rising; the Note column lists what is missing; a watch list, not a signal); **No setup** (setups.csv has a `reason` column naming the first rule that failed, e.g. "below SMA200 by 16.5%" or "pullback: ratio to T1 0.85 (min 1.0)"). Thresholds are constants at the top of the script.

`results/setups.csv` has one row per stock; `results/setup_state.csv` remembers yesterday's states so only new buy-zone stocks trigger an email. Every new Buy zone signal is appended to `results/setup_log.csv` (entry = that day's close, stop, targets) and followed on later runs: stop first, target 1 then stop, target 2, or 63 sessions elapsed. When a daily bar touches both the stop and a target the stop is assumed to come first. The email summarises the log once 5 signals have closed. This is the forward test: it shows whether 2:1 setups reached target 2 before the stop. Levels describe where the price turned before, not where it will turn next. Delivery percentage is not used yet (NSE publishes it in a daily file that has not been tested from GitHub Actions).


Delivery data (information only): `delivery.py` downloads NSE's daily security-wise delivery file (one file per trading day, all stocks), keeps the tracked stocks in `results/delivery_history.csv` (45 sessions) and, per stock, reads the last 20 sessions: average delivered quantity on up days divided by that on down days. 1.6x or more is labelled Accumulation (the median stock sits near 1.26x because delivery runs higher on up days, so 1.3x labelled almost half the list), 0.77x or less Distribution, otherwise Neutral; no single day counts for more than 3x the stock's median delivered quantity in that ratio (a one-off block or rebalance day cannot decide it); stocks with a median daily traded value under Rs 25 lakh are labelled "thin". It also records today's delivery % and today's delivered quantity relative to the 20-day average. The reading never changes a state; it is shown in the email and saved in the signal log at signal time, and the log summary compares results by reading once enough signals have closed. If NSE cannot be reached the tracker runs without it and says so. Set the environment variable DELIVERY=0 to switch it off. The workflow now runs at about 9:17 PM IST because NSE publishes the file in the evening.
