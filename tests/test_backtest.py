import numpy as np
import pandas as pd

from amber import backtest as bt


def _frame(n=3000, seed=1):
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range("2014-01-01", periods=n)
    close = 100 * np.exp(np.cumsum(rng.normal(0.0003, 0.012, n)))
    open_ = close * np.exp(rng.normal(0, 0.004, n))
    return pd.DataFrame({"open": open_, "high": np.maximum(open_, close) * 1.01,
                         "low": np.minimum(open_, close) * 0.99, "close": close,
                         "volume": 1e6}, index=idx)


def test_fills_next_bar_open_with_costs():
    df = _frame(400)
    want = pd.Series(False, index=df.index)
    want.iloc[100:] = True                        # decide to go long at bar 100's close
    pf, held = bt._run(df, want)
    orders = pf.orders.records_readable
    first = orders.iloc[0]
    assert first["Timestamp"] == df.index[101]     # filled on the NEXT bar...
    expected = df["open"].iloc[101] * (1 + bt.SLIPPAGE)  # ...at its open, plus slippage
    assert abs(first["Price"] - expected) < 1e-9
    assert abs(first["Fees"] - first["Size"] * first["Price"] * bt.FEES) < 1e-6


def test_oos_is_last_30pct_and_params_from_is_only():
    df = _frame()
    r = bt.run("TEST", df)
    period = df[df.index >= r.start]
    oos_share = (period.index >= r.split).mean()
    assert abs(oos_share - bt.OOS_FRAC) < 0.01
    assert r.optimized and (r.fast, r.slow) == max(r.grid, key=lambda g: g[2])[:2]
    # changing OOS prices must not change the chosen parameters
    df2 = df.copy()
    df2.loc[df2.index >= r.split, ["open", "high", "low", "close"]] *= np.linspace(1, 3, (df2.index >= r.split).sum())[:, None]
    r2 = bt.run("TEST", df2)
    assert (r2.fast, r2.slow) == (r.fast, r.slow)


def test_no_lookahead_in_signal():
    df = _frame(600)
    a = bt._positions(df["close"], 20, 100)
    df2 = df.copy()
    df2.iloc[400:, df2.columns.get_loc("close")] *= 5   # mess with the future
    b = bt._positions(df2["close"], 20, 100)
    assert a.iloc[:400].equals(b.iloc[:400])
