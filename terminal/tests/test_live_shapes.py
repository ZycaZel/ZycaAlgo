"""LiveData parsing against OpenBB-shaped frames (no network)."""
import os
from types import SimpleNamespace as NS

import numpy as np
import pandas as pd

from amber.data import ALL_QUOTES, TENORS, LiveData


class R:
    def __init__(self, df): self.df = df
    def to_df(self): return self.df


def hist(symbol, start_date=None, interval="1d", **kw):
    syms = symbol.split(",")
    if interval == "1m":  # two sessions of tz-aware minute bars, like yfinance
        idx = pd.DatetimeIndex(list(pd.date_range("2026-12-09 09:30", periods=5, freq="min", tz="America/New_York"))
                               + list(pd.date_range("2026-12-10 09:30", periods=7, freq="min", tz="America/New_York")))
        c = np.linspace(100, 101, len(idx))
        return R(pd.DataFrame({"open": c, "high": c + .1, "low": c - .1, "close": c, "volume": 10.0},
                              index=pd.Index(idx, name="date")))
    idx = pd.bdate_range(end=pd.Timestamp.today(), periods=8)
    frames = []
    for i, s in enumerate(syms):
        c = np.linspace(100 + i, 110 + i, len(idx))
        frames.append(pd.DataFrame({"open": c, "high": c + 1, "low": c - 1, "close": c,
                                    "volume": 1e6, "symbol": s}, index=pd.Index(idx, name="date")))
    df = pd.concat(frames)
    return R(df if len(syms) > 1 else df.drop(columns="symbol"))


def fake_obb():
    news = pd.DataFrame({"title": ["a", "b"], "url": ["http://x/a", "http://x/b"], "source": ["Reuters", None]},
                        index=pd.Index(pd.to_datetime(["2026-12-10T10:00Z", "2026-12-11T09:00Z"]), name="date"))
    fred = pd.DataFrame({"DFF": [4.3, 4.33], "DGS10": [4.1, np.nan]},
                        index=pd.Index(pd.to_datetime(["2025-12-10", "2026-12-10"]).date, name="date"))
    chain = pd.DataFrame({
        "underlying_price": 101.0, "expiration": ["2026-12-19"] * 4 + ["2027-01-16"] * 2,
        "strike": [100, 100, 105, 105, 100, 100], "option_type": ["call", "put"] * 3,
        "open_interest": [10, 20, 30, 40, 1, 1], "implied_volatility": [.3, .31, .32, .33, .4, .4],
        "bid": [2.0, 1.0, .5, 4.0, 9, 9], "ask": [2.1, 1.1, .6, 4.2, 9, 9]})
    rates = pd.DataFrame({c: [4.0 + i / 10, 4.1 + i / 10] for i, (c, _) in enumerate(TENORS)},
                         index=pd.Index(pd.to_datetime(["2026-11-05", "2026-12-10"]).date, name="date"))
    return NS(
        yfinance=NS(equity=NS(price=NS(historical=hist)),
                    derivatives=NS(options=NS(chains=lambda s, **k: R(chain)))),
        news=NS(company=lambda q, **k: R(news)),
        sec=NS(company_filings=lambda **k: R(pd.DataFrame({"filing_date": ["2026-11-01"], "report_type": ["10-Q"],
                                                             "report_url": ["u"], "extra": [1]}))),
        fred=NS(economy=NS(fred_series=lambda s, **k: R(fred))),
        federal_reserve=NS(treasury_rates=lambda **k: R(rates)),
        ecb=NS(key_interest_rates=lambda **k: (_ for _ in ()).throw(RuntimeError("boom"))),
        imf=NS(cpi=lambda **k: R(pd.DataFrame({"value": [2.9]}))),
    )


def test_live_parsers(monkeypatch):
    src = LiveData()
    src._obb = fake_obb()
    h = src.history("NVDA")
    assert list(h.columns) == ["open", "high", "low", "close", "volume"] and len(h) == 8
    q = src.quotes()
    assert set(q.index) == set(ALL_QUOTES) and (q["chg"] > 0).all() and len(q.iloc[0]["spark"]) == 8
    i = src.intraday("NVDA")
    assert len(i) == 7 and i.index[0].hour == 9 and i.index[0].minute == 30   # latest session, exchange time
    c = src.options("NVDA")
    assert c.spot == 101.0 and c.expiry == "19 Dec 26"
    assert list(c.table["strike"]) == [100, 105] and c.table.iloc[0]["c_bid"] == 2.0 and c.table.iloc[1]["p_ask"] == 4.2
    cv = src.curve()
    assert list(cv.index) == [lab for _, lab in TENORS] and cv.loc["1M", "now"] == 4.1 and cv.loc["1M", "ago"] == 4.0
    n = src.news("NVDA")
    assert n[0].title == "b" and n[0].url == "http://x/b"
    f = src.filings("NVDA")
    assert list(f.columns) == ["filing_date", "report_type", "report_url"]
    monkeypatch.setenv("FRED_API_KEY", "x")
    e = src.macro(["DFF", "DGS10"])
    assert e.loc[0, "last"] == 4.33 and e.loc[0, "1y_ago"] == 4.3
    cb = src.central_banks()
    assert "error" in cb["ECB · KEY RATES"].columns and len(cb) == 3
