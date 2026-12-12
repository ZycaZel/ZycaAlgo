from types import SimpleNamespace as NS

import pandas as pd

from amber.data import LiveData
from amber.symbols import local_search, resolve


def test_local_search_ranks_tickers_and_names():
    assert local_search("NVDA")[0][0] == "NVDA"
    assert local_search("nvid")[0][0] == "NVDA"
    assert local_search("apple")[0][0] == "AAPL"
    assert local_search("kasikorn")[0][0] == "KBANK.BK"
    assert local_search("zzzzzz") == []


def test_resolve_names_but_keep_typed_tickers():
    r = lambda q: resolve(q, local_search(q))
    assert r("apple") == "AAPL"
    assert r("bank of america") == "BAC"
    assert r("ptt") == "PTT.BK"          # home-exchange ticker
    assert r("NVDA") is None             # exact ticker: run as typed
    assert r("ABCD") is None             # unknown ticker: let Yahoo try it


def test_live_search_parses_openbb_rows():
    df = pd.DataFrame({"symbol": ["AAPL", "APLE"], "name": ["Apple Inc.", "Apple Hospitality REIT"],
                       "exchange": ["NMS", "NYQ"], "asset_type": ["EQUITY", "EQUITY"]})
    src = LiveData()
    src._obb = NS(yfinance=NS(search=lambda **k: NS(to_df=lambda: df)))
    out = src.search("apple")
    assert out[0] == ("AAPL", "Apple Inc.", "NMS · EQUITY") and out[1][0] == "APLE"
