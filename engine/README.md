# engine/: technical-analysis engine for StockFarm

Lane 2 (Opportunities) is implemented here. The rules are in `LANE2_RULEBOOK.md` (v0.2); this file is the interface and how to run it.
Lanes 1 and 3 will be added to this folder.

## What it does
For every stock in your fair-value list, once a day after the close: valuation class against **your** fair value, momentum label, technical
setup state, entry / stop / two targets, flags, an action group (1 to 5) and a rank. Fundamentals are shown, never used as rules.

## Layout
| File | Purpose |
|---|---|
| `config.py` | Every parameter, with the defaults from the rulebook. Override with `dataclasses.replace(CFG, max_stop_pct=6)` |
| `lane2.py` | The logic. `load_fair_values()`, `run_lane2()`, and the pure functions behind them |
| `signal_log.py` | Forward-test log: every new Group 1 signal, followed until stop, target 2 or 63 sessions |
| `run_lane2.py` | Command-line runner (files in, files out) |
| `email_lane2.py` | Temporary email of the results (`python -m engine.email_lane2`), used until the Dashboard exists |
| `indicators.py`, `levels.py`, `symbols.py` | RSI / ATR / OBV / MACD (same formulas as `momentum_tracker.py`), swing levels, symbol handling |
| `tests/` | 34 tests. `test_parity.py` proves the engine reproduces `setup_tracker.py` when its two deliberate changes are switched off |
| `samples/` | `fair_values_EXAMPLE_format_only.csv` (input format; the values are made up) and `lane2_sample_output_SYNTHETIC.csv` (output on made-up prices) |

## Run
From the repository root (the folder that holds `setup_tracker.py`):

    python -m engine.run_lane2 --fv fair_values.csv                    # prices from Yahoo, via momentum_tracker.fetch_data
    python -m engine.run_lane2 --fv fair_values.csv --prices-dir DIR    # offline: DIR/TCS.csv per stock, optional DIR/NIFTY.csv
    python -m pytest engine/tests -q                                    # tests (no network needed)

Run after 15:45 IST on a trading day (a bar built earlier is dropped by the partial-bar guard).

As a library: `fv, problems = load_fair_values(path_or_dataframe)`, then `out, summary = run_lane2(fv, prices)` where `prices` is
`{"TCS.NS": DataFrame(Open, High, Low, Close, Volume, DatetimeIndex)}`, adjusted for splits and bonuses, at least 210 sessions each.

## Inputs
| Input | Required | Format |
|---|---|---|
| Fair-value list | Yes | CSV: `Stock Symbol, Stock Name, Fair Price, Analysis Date`. Symbol with or without `.NS`. Prices may contain commas. Dates may be day-first or ISO. A symbol listed twice keeps the latest date |
| Daily prices | Yes | As above |
| `results/shortlist.csv`, `results/universe_shortlist.csv` | No | Fundamentals pass-through (`n/a` when a stock is missing) |
| `results/setups.csv` (`deliv_label`) | No | Delivery label pass-through |
| `results/earnings.csv` (`ticker`, `next_date`) | No | Only for the `RESULTS_SOON` flag |
| Nifty closes | No | Only for `rs_3m_vs_nifty` (display) |

## Outputs (written to `results/`)
| File | Content |
|---|---|
| `lane2.csv` | One row per fair-value stock, columns below, ranked (rank 1 first; unranked and not-analysed rows at the end) |
| `lane2_summary.json` | Counts by valuation, state and group; why stocks were not analysed; stale fair values; stop types; the config used |
| `lane2_state.csv` | `symbol, group` of this run, used to detect new Group 1 signals tomorrow |
| `lane2_log.csv` | Forward-test log |

### `lane2.csv` columns
| Column | Meaning |
|---|---|
| `symbol`, `name` | Symbol without `.NS`; name from your list |
| `status` | `Analysed` or `Not analysed` (then `reason` says why: No fair value, No price data, Insufficient history or bad data, Stale price) |
| `asof` | Date of the last price bar used |
| `price`, `fair_price`, `fv_date`, `fv_age_days` | Last close; from your list |
| `price_to_fv`, `discount_pct` | Ratio, and `(1 - ratio) x 100` (negative means above fair value) |
| `valuation` | Under-valued (ratio 0.85 or below) / Fairly valued / Over-valued (above 1.15) |
| `momentum` | Confirmed / Early turn / None |
| `state` | Buy zone / Pullback watch / Breakout watch / Near setup / No setup |
| `group`, `group_label` | 1 Buy zone, under-valued; 2 Watch, under-valued; 3 Under-valued, no setup yet; 4 Fair value with momentum; 5 Over-valued: not a buy. Blank otherwise |
| `entry_mode`, `entry`, `entry_text` | A (now), B (pullback) or C (breakout); the price; words such as "Buy on dip to 4,001.0 (-5.4%)". Near setup rows start with "Near setup, not a signal yet:" |
| `stop`, `stop_pct`, `stop_type` | Price, distance below entry, `Structure` (chart) or `ATR` |
| `t1`, `t2`, `t2_vs_fv_pct` | Chart targets (not capped by fair value); T2 versus fair price in percent |
| `rr1`, `rr2`, `breakeven_win_pct` | Reward to risk to each target; win rate needed to break even at T2 |
| `rsi`, `sma50`, `sma200`, `pct_vs_sma200`, `atr_pct`, `rs_3m_vs_nifty` | Supporting numbers |
| `missing_turn` | Group 3 with no momentum: the turn conditions still missing |
| `reason`, `notes` | Why a stock is No setup; extra notes on a setup |
| `flags` | Comma-separated: STALE_FV, VALUE_TRAP_CHECK, ATR_STOP, NO_RESISTANCE, TARGET_ABOVE_FV, OVERBOUGHT, EXTENDED, OBV_NOT_CONFIRMING, RESULTS_SOON, ILLIQUID |
| `quality_grade`, `quality_score`, `earnings`, `valuation_tag`, `premium_vs_peers` | Fundamentals as available, else `n/a` |
| `delivery` | Delivery label as available |
| `rank`, `run_date` | Position in the listed groups; date of the run |

## Behaviour to know
- **Safe to re-run.** Same inputs give the same `lane2.csv`. The log adds a signal only when a stock newly enters Group 1 and has had no logged signal in the last 15 days.
- **Coverage guard.** If fewer than 85% of the stocks get prices, the runner exits with code 1 and leaves the previous results untouched.
- **Over-valued stocks are listed (Group 5)** with their chart state and plan for information, labelled "not a buy".
- **Fairly valued stocks without a setup** are counted in the summary and present in the CSV, but have no group.
- **Targets are technical.** `FV_CAP_PCT` exists in config and is off.
- **Stops:** the chart stop when within 7.5% of entry; otherwise 1.5 ATR (never beyond 7.5%, never closer than 1 ATR); a stock whose 1 ATR exceeds 7.5% is rejected as too volatile.

## What is and is not verified
- Verified by tests: the stop and target rules, valuation bands, group table, flags, ranking, data-quality handling, the log, the runner, and exact agreement with `setup_tracker.py` on 300 synthetic histories covering all five states.
- **Not yet run on real prices.** My workspace cannot reach the price sources. Run it once on your fair-value list and compare a few rows with TradingView before relying on it.
- **Not yet backtested.** The validation report is the fast follow. The valuation filter cannot be tested on history; the forward-test log collects that evidence from the first run.
