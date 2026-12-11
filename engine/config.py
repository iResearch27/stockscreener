"""All Lane 2 parameters in one place. Defaults follow LANE2_RULEBOOK.md v0.2. Override with dataclasses.replace(CFG, max_stop_pct=6)."""
from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class Config:
    # valuation (your fair value list)
    under_ratio: float = 0.85          # price / fair value at or below this: Under-valued
    over_ratio: float = 1.15           # above this: Over-valued
    fv_stale_days: int = 180           # fair value older than this is flagged STALE_FV
    value_trap_ratio: float = 0.70     # price at or below this share of fair value, in a downtrend: VALUE_TRAP_CHECK
    fv_far_high: float = 3.0           # price / fair value at or above this, or at or below fv_far_low: FV_CHECK (typo, split or stale value?)
    fv_far_low: float = 0.33
    fv_cap_pct: Optional[float] = None  # None = targets are NOT capped by fair value; e.g. 100 caps targets at fair value

    # reward to risk
    min_rr: float = 2.0                # ratio to target 2 needed
    min_rr1: float = 1.0               # ratio to target 1 needed
    near_min_rr1: float = 0.9          # Near setup: ratio to target 1 may fall this short of min_rr1

    # stop
    max_stop_pct: float = 7.5          # structure stop beyond this: use the ATR stop
    atr_fallback: bool = True          # False = legacy Setup Tracker behaviour (a too-wide stop simply fails the setup)
    atr_stop_mult: float = 1.5         # ATR stop distance = min(atr_stop_mult x ATR, max_stop_pct of entry)
    min_stop_atr: float = 1.0          # a stop is never closer than this many ATRs
    stop_atr_buffer: float = 0.5       # structure stop sits this many ATRs below the support

    # chart structure (same as setup_tracker.py)
    pivot_k: int = 4
    level_tol: float = 0.015
    lookback_levels: int = 250
    min_gap_atr: float = 0.75
    pullback_max_below: float = 0.10
    pullback_watch_max_above: float = 0.08
    breakout_watch_max_below: float = 0.04
    near200_pct: float = 0.05
    rsi_min: float = 45.0
    rsi_max: float = 70.0
    extended_atr: float = 6.0
    atr_fallback_t1: float = 2.0
    atr_fallback_t2: float = 4.0

    # data checks and flags
    min_rows: int = 210
    stale_price_sessions: int = 3
    min_liquidity_lakh: float = 25.0   # average traded value per day over 20 sessions, in lakh rupees
    results_soon_days: int = 7
    rs_window: int = 63                # sessions for the relative-strength display column

    # forward-test log
    horizon: int = 63
    log_cooldown_days: int = 15


CFG = Config()
