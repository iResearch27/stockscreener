# Tracker Guide: what each tracker does, when to use it, when not to

Plain-language companion to `METHODOLOGY.md` (which holds the exact rules and parameters).
Repo: `iResearch27/stockscreener`. Written 3 December 2026. All times are IST.

Everything here is a **screening aid, not investment advice**. No tracker tells you to buy or sell. They
shortlist, rank and flag; the decision stays with you.

---

## 1. The big picture

The trackers answer five different questions. Keeping the questions apart is the easiest way to remember them.

| Question | Tracker(s) | Looks at |
|---|---|---|
| **What is worth looking at at all?** (find candidates) | Universe Screen, Universe Pre-filter, Universe Trackers | Price/liquidity, then Screener.in numbers |
| **Is it a good business, at a sensible price, with good recent results?** | Quality, Earnings, Valuation, then **Combined Shortlist** | Fundamentals |
| **Is the chart doing something right now?** | Turnaround, Confirmed Uptrend, Momentum | Price and volume |
| **Where exactly would I buy, where is the stop, what is the target?** | **Setup Tracker** | Support/resistance, risk/reward, delivery data |
| **How did the signals actually work out?** | Momentum backtests (1 to 3), Setup Tracker's signal log | History |

**Typical flow for a swing idea (1 to 3 months):**

1. **Combined Shortlist / New Ideas** (weekly): which stocks are fundamentally strong and not overpriced?
2. **Momentum / Uptrend / Turnaround** (daily): which of them are also moving the right way?
3. **Setup Tracker** (daily, evening): for the ones that pass 1 and 2, is there a buy zone with a stop and at least 2:1 reward-to-risk?
4. Check the chart yourself, size the position (₹50,000 to ₹1,00,000), set the stop.

**What is NOT covered by any tracker yet:** exits and trailing stops for stocks you already own, position sizing,
market-wide regime (Nifty/VIX/FII flows), sector strength, promoter holding or pledging, news. (An exit/risk monitor
is on the parked list.)

---

## 2. Quick reference

| Tracker | Question it answers | Runs (first schedule, with 2 backups) | Email |
|---|---|---|---|
| Turnaround Screener | Is a downtrend turning up, ideally before the obvious signals? | Mon-Fri 4:00 PM | Every trading day |
| Confirmed Uptrend | Which stocks are already in a strong, sustained uptrend? | Mon-Fri 4:00 PM | Every trading day |
| Momentum | Does this stock have the right amount of momentum now? | Mon-Fri 4:10 PM | Every trading day |
| Earnings | What were the latest results; has the price reacted? | Mon-Fri 4:43 PM | Every trading day |
| Setup Tracker | When and where could I buy, with what stop and targets? | Mon-Fri 9:17 PM | Only on new Buy-zone stocks, plus a weekly digest |
| Quality | Is it a fundamentally strong business? | Saturday 5:00 PM | Weekly |
| Valuation | Am I paying a sensible price for what it earns and grows? | Mon-Fri ~7:13 AM (weekly email) | Weekly |
| Universe Screen, Pre-filter, Universe Trackers | Find new candidates outside the watchlist | Mon-Fri ~6:47 AM, then each triggers the next | Weekly |
| Combined Shortlist (+ New Ideas) | One tiered list from Quality + Earnings + Valuation | Runs after Universe Trackers finish | Weekly |
| Momentum Backtests 1, 2, 3 | Did the momentum rules actually work historically? | Manual only | On demand |
| Pine Script dashboard (TradingView) | Turnaround logic live on a chart, up to 40 stocks | TradingView | Optional alert |
| Delivery Probe | One-off test that NSE's delivery file downloads (done; can be deleted) | Manual only | None |

**Schedules:** GitHub runs scheduled jobs late or drops them, so each daily tracker has three schedules a few hours apart
(for example Momentum 4:10 PM, 7:10 PM, 10:10 PM). A gate step lets only the first successful run per trading day do the work,
so you get one email per day. Backup runs that stop in a few seconds are normal. A manual run ("Run workflow") always works and
never uses up the week's email.

**Shared inputs:** `watchlist.txt` (the one list every tracker reads), `screener_export.xlsx` (manual Screener.in export, used by
Earnings fallback, Valuation and the universe pre-filter), `peers.csv` (optional peer groups), `universe.txt` / `candidates.txt`
(the wider universe and its shortlisted candidates).

**Data caveats that apply to all price trackers:** Yahoo Finance data (free, unofficial, sometimes late or patchy); daily candles
only; scheduled runs drop today's candle if they run before 3:45 PM; emails still go out on NSE holidays with the last close.

---

## 3. Daily price trackers

### 3.1 Turnaround Screener (`screener.py`)

**Description:** Scores every stock twice, 0 to 6 each: an **Early** score (is a turn forming?) and a **Confirmed** score (has the turn happened?).
Same logic as the TradingView Pine dashboard but without its 40-stock cap.

**Objective:** Catch stocks turning up from a downtrend before the SMA50/SMA200 crossovers that everyone sees, because a stock that
has already crossed has usually made part of its move.

**Key metrics**
- Early (leading): MACD histogram improving while negative; RSI recovering from oversold (<35); higher swing low; OBV rising while price falls (bullish divergence); price within 5% below SMA50; price back above the 20-day average.
- Confirmed (lagging): above SMA50; above SMA200; golden cross; RSI reclaimed 50; MACD bullish cross; OBV rising.
- **Flagged** when either score is 4 or more.
- **Stabilizing after oversold** (separate yes/no flag): RSI was under 30 in the last 10 days, no new low for 5+ days, back above the 10-day average, bounce from the low no more than 15%. Meant to separate a base from a falling knife.
- % to SMA50 (positive = still below it), average volume, "(low liq)" marker.

**Use it when:** hunting for early turnarounds in beaten-down stocks, or checking whether a stock you like is stabilising.

**Don't rely on it when:** you want trend-following entries (use Uptrend/Momentum); on its own as a buy signal. Leading signals are noisy and many "Early" stocks keep falling. Treat a high Early score as a prompt to look closer and wait for Confirmed to follow through. Low-liquidity stocks are shown but excluded from the flagged tables.

### 3.2 Confirmed Uptrend Tracker (`uptrend_tracker.py`)

**Description:** Scores stocks 0 to 6 on strength and durability of an existing uptrend, measured against the Nifty 50.

**Objective:** Find stocks already in a sustained uptrend, and flag healthy pullbacks inside one.

**Key metrics**
- U1 within 10% of the 52-week high; U2 close > SMA50 > SMA200; U3 every one of the last 20 closes above the SMA50; U4 higher highs and higher lows over 20 days; U5 3-month return beats the Nifty; U6 average RSI over 10 days above 50.
- Flagged at 4 or more. The **"vs Nifty (3M)"** column is the best one to scan first.
- **Pullback to SMA50 (entry watch)** flag: SMA50 rising and above SMA200, above SMA200, beating Nifty, price between 2% below and 3% above the SMA50, and at least 3% off its 20-day high.

**Use it when:** you want to ride proven leaders, or wait for a pullback entry in one.

**Don't rely on it when:** you want to catch a move early (by definition these stocks have already moved), or when the market is weak (everything fails U5/U6 together). A pullback can turn into a trend break, so a stop below the SMA50 is sensible.

### 3.3 Momentum Tracker (`momentum_tracker.py`)

**Description:** Gives every stock exactly one state, ranked against the rest of the watchlist. The whole list must be scored in one run.

**Objective:** Answer "does this stock have the right amount of momentum right now?" The ideal for a stock you like is early-to-mid momentum, not maximum momentum.

**States (checked in this order) and the suggested action**

| State | Meaning | Action |
|---|---|---|
| Low liquidity | Under 100,000 shares or ₹1 crore a day (20-day average); never given a state | Skip or size very small |
| Extended | Uptrend but stretched far above the SMA50 (6+ ATR, or RSI 70+ and 10%+ above SMA50) | Don't chase |
| Strong | Uptrend, RS rank 60+, beating Nifty, 6-month return positive | Add on a pullback |
| Building | Turning up from a base, rank improving, volume support | Buy in tranches |
| Emerging | Early-warning tier: faster windows, so it shows up sooner with more false starts | Research now; starter position at most |
| Fading | Below SMA50 and rank falling | Avoid / exit |
| Dormant | Weak trend, low rank, no improvement | Watch |
| Neutral | Anything else | Watch |

**Key metrics:** RS rank (percentile of a weighted 1/3/6/12-month return among the watchlist); RS change over 21 days; vs Nifty (3M); trend points 0 to 4; participation 0 to 3 (OBV, up/down-day volume, volume trend); stretch in ATR; own 1/3/6-month returns; strength score 0 to 100 (for sorting only).

**Use it when:** you want one clear label per stock and a sorted view of who is leading, building or fading. Good for discovery and for timing adds.

**Don't rely on it when:**
- The watchlist is weak or short. Ranks are *relative* to your list, so a poor list gives flattering ranks.
- You want a trading signal. The states are a sorting aid. The backtests found that **Strong and Extended beat the all-stocks baseline, while Building and Emerging did not** (and carried more downside). So treat Building/Emerging as research prompts, and Strong/Extended as the more reliable trend states.
- It uses price and volume only: no fundamentals, no news.

### 3.4 Momentum backtests (`backtest_momentum.py`, `_2.py`, `_3.py`)

Manual runs only (Actions, then Run workflow, 10 to 20 minutes, results by email). They replay the Momentum states over about
5 years using the live code, to measure what each state went on to do.
- **#1:** forward returns and how early each state appears at real turning points.
- **#2:** which rules have a true edge versus all stocks, with risk, first-half vs second-half checks, up vs down markets.
- **#3:** whether relative-strength rank (quintiles, early leaders, 52-week-high ideas) finds winners early. #3 needs #2 in the repo.

**Use them when:** you change the Momentum rules and want evidence, not hope. **Don't:** tune the live tracker from one report; the watchlist is today's list (survivorship bias), samples overlap, no costs, one market regime, and testing many rules makes one look good by luck.

---

## 4. Fundamentals trackers

### 4.1 Quality Tracker (`quality_tracker.py`)

**Description:** Scores each stock 0 to 100 on four pillars from annual statements (usually 3 to 4 years), then grades A+ / A / B / C / D with red flags.

**Objective:** Is this a business worth holding through a pullback? It is a filter for where to spend your time, not a buy signal.

**Key metrics**
- Profitability 30: ROCE and ROE (3-year averages). Growth 30: sales CAGR, profit CAGR, share of years with profit growth. Balance sheet 20: debt/equity, interest cover. Cash quality 20: operating cash flow vs profit, free cash flow, margin trend.
- Banks and lenders use their own pillars (ROE, ROA, growth, equity/assets). Insurers use the operating-company scale but cannot reach A+. Companies with a finance arm (M&M, Titan, L&T, Ashok Leyland) skip debt and cash tests.
- Grades: A+ 85+ with no red flags (90+ for lenders); A 70 to 85; B 55 to 70; C 40 to 55; D below 40.
- Red flags: ROE <8%, ROCE <10%, debt/equity >1.5, interest cover <2.5, cash flow <60% of profit, negative FCF, shrinking sales, profit fell last year.

**Use it when:** deciding which stocks deserve attention or a longer holding period.

**Don't rely on it when:** judging banks' loan quality (bad loans are not in the data), small caps (Yahoo coverage is patchy and sometimes wrong), or timing. It misses promoter pledging, one-offs and recent changes (annual data lags up to a year).

### 4.2 Earnings Tracker (`earnings_tracker.py`)

**Description:** Reads the latest quarterly results for each stock and shows how the price has reacted.

**Objective:** Show results due soon, which stocks reported well but have not moved yet (post-earnings drift ideas), and which reported badly.

**Key metrics**
- Grading is on **actual year-on-year growth**, using operating profit (EBIT; pre-tax profit for lenders), not net profit.
- Strong: sales +10%, operating profit +15%, net profit not down, margin not down >100 bps (lenders need book value +10%). Good: sales +5%, operating profit +5%. Weak: operating profit fell or a loss. Mixed: everything else.
- Price context: 1-day reaction, since-result move, 20-day run-up before results, trend vs SMA200. Labels: **Muted** (research list), **Sold on good news**, **Ran before results**, **Lagging**.
- Sections: results due in 14 days, strong/good with muted reaction, all strong/good, weak, mixed, limited history, not analysed, not yet reported.

**Use it when:** results season, or checking a holding's latest quarter. The "Strong results, muted reaction" list is a research list, and the first question is *why* the market is not reacting.

**Don't rely on it when:** it is not results season for the stock; Yahoo often has only 4 quarters (then you see a sequential, ungraded view); estimated result dates ("~") can be a day off, so price labels are withheld for those. A strong quarter can be one-off gains, so cross-check Quality and the company's own results. The optional Screener export fills gaps; refresh it once per results season.

### 4.3 Valuation Tracker (`valuation_tracker.py`)

**Description:** Compares a stock's P/E with peers and with its growth, using the manual Screener.in export.

**Objective:** Size positions and judge how much you are paying for quality. It is a risk aid, not a timing tool: expensive stocks can keep rising.

**Key metrics**
- Premium vs peers (peer median P/E from `peers.csv`, else Screener's industry P/E): **Cheap** -20% or lower; **Fair** up to +20%; **Rich** up to +50%; **Stretched** above +50%.
- PEG (P/E divided by 5-year profit growth, capped); "backed by growth" at 1 or below, not backed above 2.5; "possible value trap" for cheap with low growth.
- Premium to the stock's own history (when the export has that column).
- Lenders judged on P/B per point of ROE against other lenders. Cyclicals (steel, cement, oil, metals, commodity chemicals) are **not tagged** because P/E is lowest at peak profits (EV/EBITDA and P/B shown). Insurers are not valued.

**Use it when:** deciding between two good businesses, or how big a position to take.

**Don't rely on it when:** the stock is a cyclical, lender or insurer (read the alternative metrics yourself); the industry P/E is a poor yardstick (conglomerates: add peers in `peers.csv`); you need a 1 to 3 month timing view. Figures are as of the export date.

### 4.4 Combined Shortlist and New Ideas (`combined_shortlist.py`)

**Description:** Joins the latest saved Quality, Earnings and Valuation results into one tiered list. A stock appears only if Quality is A+ or A and the earnings pass (Strong or Good; or EPS growth 15%+, marked `*`).

**Objective:** One weekly answer to "which fundamentally strong stocks are not overpriced?"

**Tiers**
1. **Core:** cheap or fair valuation and price above the SMA200.
2. **Waiting for trend:** cheap or fair, but below the SMA200 or trend unknown. Candidates for the Setup Tracker's pullback or near-setup states.
3. **Good but expensive:** rich or stretched against peers.
4. **Valuation n/a:** cyclicals, insurers, unvalued stocks. Judge on EV/EBITDA and P/B yourself.

The email also shows what joined or dropped since last time, and warns if any input is more than 10 days old. **New Ideas** applies the same tiers to
stocks *not* on your watchlist (from the universe pipeline), with the 6-month return and an "extended" mark for stocks up over 100%.

**Use it when:** choosing what to research or add to the watchlist. **Don't rely on it when:** you want timing (it has none), or for New Ideas valuation, which uses Screener's industry P/E (a rougher yardstick). Evidence labelled "Net profit only" or "EPS only" is weaker than "EBIT-graded".

---

## 5. The Setup Tracker (`setup_tracker.py`)

**Description:** Takes the stocks the other trackers already like (the whole watchlist plus every stock in a shortlist tier) and works out *when and where* to act, from the chart's own support and resistance.

**Objective:** Turn "this is a good stock" into a concrete plan with a stop and two targets, and only flag it when the risk/reward is at least 2:1.

**How it builds a plan**
- Support and resistance from swing highs/lows (4 bars each side, merged within 1.5%), the 20/50/200-day averages and the 52-week high.
- Three entries: **A** buy now (last close), **B** buy the nearest support below (pullback), **C** buy a close just above the nearest resistance (breakout).
- Stop: nearest swing-low support at least 0.75 ATR below the entry, minus half an ATR, never closer than 1 ATR, and the risk must be 8% or less. Targets: the next two resistance levels (or 2x and 4x ATR if nothing overhead, flagged).
- Ratio = reward to target / risk. Win rate needed = 1 / (1 + ratio).

**States**

| State | In plain words |
|---|---|
| **Buy zone** | Rising SMA50, above SMA200, MACD above signal, RSI 45 to 70, not stretched, ratio at least 2:1 to target 2 and 1:1 to target 1. Only new Buy-zone stocks trigger an email. |
| **Pullback watch** | Trend OK (SMA200 may be up to 5% above price); entry B passes the ratio test but buying now does not. Wait for the dip. |
| **Breakout watch** | Within 4% under a resistance; entry C passes the ratio test. Wait for the close above. |
| **Near setup** | Almost there: above the SMA50 and no more than 5% under the SMA200, with an entry passing a slightly looser ratio test (0.9 to target 1). A watch list, not a signal. The Note column says what is missing. |
| **No setup** | The `reason` column says which rule failed first (e.g. "below SMA200 by 16.5%"). |

**Delivery data (information only, never changes a state):** from NSE's daily delivery file, over 20 sessions: delivered quantity on up days vs down days.
**Accumulation** 1.6x or more, **Distribution** 0.77x or less, otherwise Neutral; "thin" for stocks under ₹25 lakh a day; a flag when the latest day is 4x+ normal. Single huge days are capped so one block deal cannot decide the label.

**Forward test:** every new Buy-zone signal is logged (entry, stop, targets) and followed: stop, target 1, target 2, or 63 sessions. After 5 signals close, the email summarises
results, split by delivery reading. When one bar touches both stop and target, the stop is assumed first. This will show over time whether the 2:1 setups actually work. **It is unproven so far.**

**Use it when:** you have a stock you like and want an entry, stop and target, or you want to know whether it is a buy now or a wait.

**Don't rely on it when:** you want an exit tool for holdings (it plans entries only); the levels describe where price turned *before*, not where it will turn next; the stock sits in a market-wide sell-off, since all stocks lose their setups together; you treat Near setup or the delivery reading as a signal. It runs at about 9:17 PM because NSE publishes delivery data in the evening; if NSE is unreachable it runs without it and says so.

---

## 6. Finding new candidates (the universe pipeline)

Runs weekly, each stage triggering the next. Builds the "New Ideas" list.

1. **Universe Screen (`universe_screen.py`):** price and liquidity for every stock in `universe.txt`. Drops stocks with median daily traded value under ₹25 lakh, price under ₹20 or under 210 sessions of history; ranks the rest by 1/3/6-month return. If under 85% of tickers download, the old file is kept and a warning emailed. Price-only: says nothing about quality or valuation.
2. **Pre-filter (`universe_prefilter.py`):** matches the survivors to the Screener export and scores a cut-down quality ("quality-lite", 0 to 100) from the export alone; applies hard flags (low returns, loss this quarter, no P/E, shrinking profit). Writes up to 350 candidates to `candidates.txt`, excluding stocks already on the watchlist.
3. **Universe Trackers:** runs Quality, Earnings and Valuation on those candidates (no emails). Combined Shortlist then adds the New Ideas section.

**Use it for:** discovering stocks outside the watchlist. **Don't rely on it when:** the Screener export is old (matching and fundamentals depend on it), or for exact valuation of new ideas (industry P/E is rough).

---

## 7. TradingView Pine Script dashboard

On-chart table with the same Early/Confirmed scoring for up to 40 symbols (a TradingView limit). One dynamic alert for the whole list (condition "Any alert() function call", once per bar close).
**Use it for** a live view while charting. **Don't use it** for large lists (cap 40) or expect values identical to the Python screener (different data and indicator code).

---

## 8. How to combine them (practical rules)

- **Best-evidence order:** fundamentals filter (Combined Shortlist) first, then a trend state (Strong, Uptrend), then a Setup Tracker plan. Skip the shortlist and you are trading charts alone.
- **Early signals** (Turnaround Early, Momentum Emerging/Building) are *prompts to research*, with small starter positions at most. The backtests gave them no edge.
- **Strong / Uptrend + pullback + Buy zone** is the most trustworthy combination in the toolkit, and it still has not been proven by the forward test.
- **One market, many stocks:** most of your holdings move together on a market-wide shock. Several trackers flipping at once usually means the market, not the stocks.
- **Exits:** none of the trackers handles them. Use the stop from the Setup plan or the SMA50, and trail it up as the price rises.
- **If an email is missing:** check Actions for that tracker's runs; a failed step shows the error. A short run that stopped itself is the once-per-day gate working. If nothing ran by next morning, the schedule was dropped, so run it by hand.

---

## 9. Glossary

- **SMA20 / SMA50 / SMA200:** simple moving average of the last 20 / 50 / 200 daily closes. Price above a rising SMA50 is the basic "uptrend" test.
- **RSI(14):** momentum oscillator, 0 to 100. Below 30 oversold, above 70 overbought, 50 is the midline.
- **MACD (12, 26, 9):** trend-momentum indicator; a bullish cross is when the MACD line rises above its signal line.
- **OBV:** on-balance volume; running total that adds volume on up days and subtracts it on down days. Rising OBV means volume supports the move.
- **ATR(14):** average true range, a measure of a stock's typical daily move. Used to size stops and to measure stretch fairly across calm and volatile stocks.
- **RS rank:** percentile of a stock's weighted past returns among all tracked stocks (100 = strongest).
- **Delivery %:** share of traded shares actually taken for delivery, not squared off intraday. High delivery on up days suggests real buying.
- **Reward-to-risk (ratio):** (target - entry) / (entry - stop). 2:1 means the potential gain is twice the potential loss.
- **ROCE / ROE / ROA:** return on capital employed / equity / assets, measures of how well the business earns on its money.
- **PEG:** P/E divided by growth rate; below 1 means growth justifies the multiple.

---

## 10. Limits that apply to everything

- Data from Yahoo Finance and Screener exports can be wrong, late or missing, especially for small caps.
- Thresholds are reasoned starting values, not backtested (except what backtests 1 to 3 examined).
- Equal weights: every condition counts as one point, none as more important.
- Past support, resistance and returns do not predict the next move.
- No news, promoter behaviour, pledging or macro signals. Check those before acting.
- This is a screening aid, not investment advice.
