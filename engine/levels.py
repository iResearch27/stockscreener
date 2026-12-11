"""Swing highs and lows, and merging of nearby levels. Same as setup_tracker.py."""


def pivots(high, low, k=4):
    """Indexes of swing highs and swing lows (the extreme of k bars on each side)."""
    h, l, n = high.values, low.values, len(high)
    ph, pl = [], []
    for i in range(k, n - k):
        if h[i] >= h[i - k:i + k + 1].max():
            ph.append(i)
        if l[i] <= l[i - k:i + k + 1].min():
            pl.append(i)
    return ph, pl


def cluster(levels, tol=0.015):
    """Merge levels within tol of each other (mean of the cluster); returns sorted list of (level, touches)."""
    out = []
    for v in sorted(levels):
        if out and v <= out[-1][0] * (1 + tol):
            lv, n = out[-1]
            out[-1] = ((lv * n + v) / (n + 1), n + 1)
        else:
            out.append((v, 1))
    return out
