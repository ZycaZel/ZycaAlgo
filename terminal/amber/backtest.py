"""Rule vs buy & hold, done honestly.

* Rule: long when SMA(fast) > SMA(slow), flat otherwise (long-only trend filter).
* Signal is computed on bar t's close and FILLED AT BAR t+1's OPEN (no look-ahead).
* 0.1% fees + 0.1% slippage on every fill, for the rule AND for buy & hold.
* Data is split chronologically: first 70% in-sample, last 30% out-of-sample.
  If you don't pass parameters, they're chosen on the in-sample part ONLY, then
  scored once on the out-of-sample part. Trust the OOS column, not the IS one.
"""
from __future__ import annotations

import itertools
import math
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

FEES = 0.001
SLIPPAGE = 0.001
OOS_FRAC = 0.30
YEARS = 10
GRID_FAST = (10, 20, 50)
GRID_SLOW = (100, 150, 200)


@dataclass
class Stats:
    total: float
    cagr: float
    sharpe: float
    maxdd: float
    trades: int
    exposure: float


@dataclass
class Result:
    symbol: str
    fast: int
    slow: int
    optimized: bool
    start: pd.Timestamp
    split: pd.Timestamp
    end: pd.Timestamp
    rule_is: Stats
    bh_is: Stats
    rule_oos: Stats
    bh_oos: Stats
    rule_equity: pd.Series   # full period, for the chart
    bh_equity: pd.Series
    grid: list[tuple[int, int, float]] = field(default_factory=list)  # (fast, slow, IS sharpe)

    @property
    def verdict(self) -> tuple[bool, str]:
        r, b = self.rule_oos, self.bh_oos
        beats = r.sharpe > b.sharpe and r.total > b.total
        decay = (self.rule_oos.sharpe / self.rule_is.sharpe) if self.rule_is.sharpe > 0 else float("nan")
        if beats:
            msg = (f"OUT-OF-SAMPLE: rule beat buy & hold (Sharpe {r.sharpe:.2f} vs {b.sharpe:.2f}). "
                   "One stock, one split - still not proof.")
        elif r.sharpe > b.sharpe:
            msg = (f"OUT-OF-SAMPLE: better risk-adjusted (Sharpe {r.sharpe:.2f} vs {b.sharpe:.2f}) "
                   f"but LOWER return ({r.total:+.0%} vs {b.total:+.0%}).")
        else:
            msg = (f"OUT-OF-SAMPLE: rule LOST to buy & hold (Sharpe {r.sharpe:.2f} vs {b.sharpe:.2f}). "
                   "Don't trust the in-sample numbers.")
        if not math.isnan(decay):
            msg += f"  IS->OOS Sharpe retained: {decay:.0%}."
        return beats, msg


def _vbt():
    import vectorbt as vbt
    return vbt


def _positions(close: pd.Series, fast: int, slow: int) -> pd.Series:
    """Desired position decided at each bar's close (1 = long, 0 = flat)."""
    f = close.rolling(fast).mean()
    s = close.rolling(slow).mean()
    return ((f > s) & s.notna()).astype(bool)


def _run(df: pd.DataFrame, want: pd.Series):
    """Simulate with vectorbt: position decided at t's close, filled at t+1's open."""
    vbt = _vbt()
    held = want.shift(1, fill_value=False).astype(bool)      # act on the NEXT bar
    entries = held & ~held.shift(1, fill_value=False)
    exits = ~held & held.shift(1, fill_value=False)
    return vbt.Portfolio.from_signals(
        close=df["close"], entries=entries, exits=exits, price=df["open"],
        fees=FEES, slippage=SLIPPAGE, init_cash=10_000.0, freq="1D",
        size=np.inf, direction="longonly", accumulate=False,
    ), held


def _stats(pf, held: pd.Series, year_freq_days: int) -> Stats:
    eq = pf.value()
    rets = eq.pct_change().dropna()
    years = max(len(eq) / year_freq_days, 1e-9)
    total = eq.iloc[-1] / eq.iloc[0] - 1
    cagr = (1 + total) ** (1 / years) - 1 if total > -1 else -1.0
    sd = rets.std()
    sharpe = float(rets.mean() / sd * math.sqrt(year_freq_days)) if sd > 0 else 0.0
    maxdd = float((eq / eq.cummax() - 1).min())
    return Stats(float(total), float(cagr), sharpe, maxdd, int(pf.trades.count()), float(held.mean()))


def run(symbol: str, df: pd.DataFrame, fast: int | None = None, slow: int | None = None,
        crypto: bool = False) -> Result:
    """`df` should hold ~YEARS of daily bars plus >= max(slow) bars of warm-up in front."""
    days = 365 if crypto else 252
    df = df[["open", "high", "low", "close", "volume"]].dropna(subset=["open", "close"])
    end = df.index[-1]
    start = max(df.index[0], end - pd.DateOffset(years=YEARS))
    warm = df.index < start
    if (~warm).sum() < 300:
        raise ValueError(f"{symbol}: need at least ~300 bars after warm-up, got {(~warm).sum()}")

    # indicators are trailing, so computing on the full series then slicing has no look-ahead
    period = df.loc[~warm]
    n = len(period)
    split_i = int(n * (1 - OOS_FRAC))
    split = period.index[split_i]
    is_df, oos_df = period.iloc[:split_i], period.iloc[split_i:]

    def pos(f, s):
        return _positions(df["close"], f, s)

    grid: list[tuple[int, int, float]] = []
    optimized = fast is None or slow is None
    if optimized:
        best = None
        for f, s in itertools.product(GRID_FAST, GRID_SLOW):
            if f >= s:
                continue
            pf, held = _run(is_df, pos(f, s).loc[is_df.index])
            sh = _stats(pf, held, days).sharpe
            grid.append((f, s, sh))
            if best is None or sh > best[2]:
                best = (f, s, sh)
        fast, slow = best[0], best[1]

    want = pos(fast, slow)
    always = pd.Series(True, index=df.index)

    def score(part: pd.DataFrame, w: pd.Series) -> Stats:
        # each segment starts flat with fresh cash -> OOS is a clean, independent test
        pf, held = _run(part, w.loc[part.index])
        return _stats(pf, held, days)

    # B&H "wants" to be long from the first bar, so it buys at bar 2's open like the rule would
    rule_full, _ = _run(period, want.loc[period.index])
    bh_full, _ = _run(period, always.loc[period.index])

    return Result(
        symbol=symbol, fast=fast, slow=slow, optimized=optimized,
        start=period.index[0], split=split, end=end,
        rule_is=score(is_df, want), bh_is=score(is_df, always),
        rule_oos=score(oos_df, want), bh_oos=score(oos_df, always),
        rule_equity=rule_full.value(), bh_equity=bh_full.value(), grid=grid,
    )
