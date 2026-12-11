"""LiveData parsing against OpenBB-shaped frames (no network)."""
import os
from types import SimpleNamespace as NS

import numpy as np
import pandas as pd

from amber.data import WORLD, LiveData


class R:
    def __init__(self, df): self.df = df
    def to_df(self): return self.df


def hist(symbol, start_date=None, **kw):
    syms = symbol.split(",")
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
    return NS(
        yfinance=NS(equity=NS(price=NS(historical=hist))),
        news=NS(company=lambda q, **k: R(news)),
        sec=NS(company_filings=lambda **k: R(pd.DataFrame({"filing_date": ["2026-11-01"], "report_type": ["10-Q"],
                                                             "report_url": ["u"], "extra": [1]}))),
        fred=NS(economy=NS(fred_series=lambda s, **k: R(fred))),
        federal_reserve=NS(treasury_rates=lambda **k: R(pd.DataFrame({"month_3": [4.2]}))),
        ecb=NS(key_interest_rates=lambda **k: (_ for _ in ()).throw(RuntimeError("boom"))),
        imf=NS(cpi=lambda **k: R(pd.DataFrame({"value": [2.9]}))),
    )


def test_live_parsers(monkeypatch):
    src = LiveData()
    src._obb = fake_obb()
    h = src.history("NVDA")
    assert list(h.columns) == ["open", "high", "low", "close", "volume"] and len(h) == 8
    m = src.markets()
    assert set(m.index) == {s for g in WORLD.values() for s, _ in g}
    assert (m["chg"] > 0).all()
    n = src.news("NVDA")
    assert n[0].title == "b" and n[0].url == "http://x/b"
    f = src.filings("NVDA")
    assert list(f.columns) == ["filing_date", "report_type", "report_url"]
    monkeypatch.setenv("FRED_API_KEY", "x")
    e = src.macro(["DFF", "DGS10"])
    assert e.loc[0, "last"] == 4.33 and e.loc[0, "1y_ago"] == 4.3
    cb = src.central_banks()
    assert "error" in cb["ECB · KEY RATES"].columns and len(cb) == 3
