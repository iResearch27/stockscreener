"""Shared fixtures: synthetic price histories (no network) and path setup so `engine` imports from the repository root."""
import os
import sys
from datetime import datetime

import numpy as np
import pandas as pd
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

NOW = datetime(2026, 12, 10, 18, 0)          # 6 PM IST on Thursday 10 Dec 2026: after the close, last full bar is 9 Dec
LAST_BAR = "2026-12-09"


def make_prices(seed, n=320, end=LAST_BAR, base=500.0, vol_scale=1.0, volume=2_000_000):
    """Random walk with regime changes (up, down, flat), so the Setup Tracker's states all occur across seeds."""
    rng = np.random.default_rng(seed)
    rets, left = [], n
    while left > 0:
        seg = int(min(left, rng.integers(25, 90)))
        drift = rng.choice([-0.0025, -0.001, 0.0, 0.0012, 0.0025, 0.004])
        rets.append(rng.normal(drift, 0.014 * vol_scale, seg))
        left -= seg
    r = np.concatenate(rets)[:n]
    close = base * np.exp(np.cumsum(r))
    open_ = np.r_[close[0], close[:-1]] * (1 + rng.normal(0, 0.004, n))
    high = np.maximum(open_, close) * (1 + np.abs(rng.normal(0, 0.006 * vol_scale, n)))
    low = np.minimum(open_, close) * (1 - np.abs(rng.normal(0, 0.006 * vol_scale, n)))
    vol = volume * (1 + np.abs(r) * 30) * rng.uniform(0.7, 1.3, n)
    idx = pd.bdate_range(end=end, periods=n)
    return pd.DataFrame(dict(Open=open_, High=high, Low=low, Close=close, Volume=vol), index=idx)


@pytest.fixture
def now():
    return NOW


@pytest.fixture
def prices_factory():
    return make_prices
