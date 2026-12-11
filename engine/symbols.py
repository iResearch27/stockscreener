"""Symbol handling. Internally Yahoo style ('TCS.NS', as in watchlist.txt); shown without the suffix, as in the trackers' emails."""


def to_yahoo(sym):
    s = str(sym).strip().upper()
    if not s or s in ("NAN", "NONE"):
        return ""
    return s if s.endswith((".NS", ".BO")) else s + ".NS"


def display(sym):
    s = str(sym).strip().upper()
    return s[:-3] if s.endswith(".NS") else s
