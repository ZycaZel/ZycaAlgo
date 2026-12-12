"""Data sources.

LiveData   – free sources, no paid keys:
             stocks / indices / FX / futures / options / news -> Yahoo Finance via OpenBB (no key)
             macro                                        -> FRED via OpenBB (free key: FRED_API_KEY)
             filings                                      -> SEC EDGAR via OpenBB (no key)
             crypto pairs like BTC/USDT                   -> Binance via ccxt (no key)
             central banks, US Treasury curve             -> Federal Reserve, ECB, IMF via OpenBB (no key)
DemoData   – deterministic synthetic data so the UI works fully offline. Every number is FAKE.
"""
from __future__ import annotations

import datetime as dt
import math
import os
import threading
import zlib
from dataclasses import dataclass

import numpy as np
import pandas as pd

OHLCV = ["open", "high", "low", "close", "volume"]

# (short ticker, name, Yahoo symbol)
MONITOR = [
    ("SPX", "S&P 500", "^GSPC"), ("NDX", "Nasdaq 100", "^NDX"), ("INDU", "Dow Jones", "^DJI"),
    ("RTY", "Russell 2000", "^RUT"), ("VIX", "Volatility", "^VIX"), ("SX5E", "Euro Stoxx 50", "^STOXX50E"),
    ("UKX", "FTSE 100", "^FTSE"), ("DAX", "DAX", "^GDAXI"), ("NKY", "Nikkei 225", "^N225"),
    ("HSI", "Hang Seng", "^HSI"), ("SHCOMP", "Shanghai", "000001.SS"), ("KOSPI", "KOSPI", "^KS11"),
]
ACTIVE = ["NVDA", "TSLA", "AAPL", "MSFT", "AMZN", "META", "GOOGL", "AMD", "AVGO", "PLTR", "COIN",
          "INTC", "MSTR", "SMCI", "SOFI"]
TILES = [("EURUSD", "EURUSD=X"), ("USDJPY", "JPY=X"), ("GBPUSD", "GBPUSD=X"), ("DXY", "DX-Y.NYB"),
         ("WTI", "CL=F"), ("BRENT", "BZ=F"), ("GOLD", "GC=F"), ("COPPER", "HG=F"),
         ("BTC", "BTC-USD"), ("ETH", "ETH-USD"), ("SOL", "SOL-USD"), ("NATGAS", "NG=F")]
# (name, SPDR sector ETF, approx. S&P 500 weight %) — sizes the heatmap
SECTORS = [("Info Tech", "XLK", 31.5), ("Financials", "XLF", 13.5), ("Cons Disc", "XLY", 10.5),
           ("Health Care", "XLV", 9.5), ("Comm Svcs", "XLC", 9.5), ("Industrials", "XLI", 8.5),
           ("Cons Staples", "XLP", 5.5), ("Energy", "XLE", 3.0), ("Utilities", "XLU", 2.5),
           ("Real Estate", "XLRE", 2.1), ("Materials", "XLB", 2.0)]
TENORS = [("month_1", "1M"), ("month_3", "3M"), ("month_6", "6M"), ("year_1", "1Y"), ("year_2", "2Y"),
          ("year_3", "3Y"), ("year_5", "5Y"), ("year_7", "7Y"), ("year_10", "10Y"), ("year_20", "20Y"),
          ("year_30", "30Y")]

ALL_QUOTES = list(dict.fromkeys([y for _, _, y in MONITOR] + ACTIVE + [y for _, y in TILES]
                                + [e for _, e, _ in SECTORS]))

FRED_DEFAULT = ["DFF", "DGS10", "T10Y2Y", "CPIAUCSL", "UNRATE", "GDPC1"]
FRED_NAMES = {"DFF": "Fed Funds", "DGS10": "UST 10Y", "T10Y2Y": "10Y-2Y", "CPIAUCSL": "CPI",
              "UNRATE": "Unemployment", "GDPC1": "Real GDP"}


class DataError(RuntimeError):
    pass


@dataclass
class Headline:
    when: dt.datetime | None
    source: str
    title: str
    url: str | None = None


@dataclass
class Chain:
    symbol: str
    spot: float
    expiry: str
    table: pd.DataFrame  # columns: c_oi c_iv c_bid c_ask strike p_bid p_ask p_iv p_oi


def is_crypto(symbol: str) -> bool:
    return "/" in symbol


def _clean_ohlcv(df: pd.DataFrame, intraday: bool = False) -> pd.DataFrame:
    df = df.copy()
    df.columns = [str(c).lower() for c in df.columns]
    if "date" in df.columns:
        df = df.set_index("date")
    idx = pd.to_datetime(df.index, utc=not intraday)
    if idx.tz is not None:
        idx = idx.tz_localize(None)  # keep exchange wall-clock time
    df.index = idx if intraday else idx.normalize()
    missing = [c for c in OHLCV if c not in df.columns]
    if "volume" in missing:
        df["volume"] = 0.0
        missing.remove("volume")
    if missing:
        raise DataError(f"price data missing columns: {missing}")
    df = df[OHLCV].astype(float).dropna(subset=["close"])
    return df[~df.index.duplicated(keep="last")].sort_index()


def _summarize(sym: str, closes: pd.Series, volumes: pd.Series | None) -> dict:
    closes = closes.dropna()
    last = float(closes.iloc[-1])
    prev = float(closes.iloc[-2]) if len(closes) > 1 else math.nan
    vol = float(volumes.dropna().iloc[-1]) if volumes is not None and len(volumes.dropna()) else 0.0
    return {"symbol": sym, "last": last, "chg": last - prev,
            "pct": (last / prev - 1) * 100 if prev else math.nan,
            "volume": vol, "spark": closes.tail(30).tolist(), "time": closes.index[-1]}


def chain_table(df: pd.DataFrame, spot: float, n: int = 12) -> tuple[str, pd.DataFrame]:
    """Pivot a long options chain into calls | strike | puts for the nearest expiry."""
    df = df.copy()
    df.columns = [str(c).lower() for c in df.columns]
    df["expiration"] = pd.to_datetime(df["expiration"])
    exp = df["expiration"].min()
    df = df[df["expiration"] == exp]
    df["side"] = df["option_type"].astype(str).str.lower().str[0]
    cols = {"open_interest": "oi", "implied_volatility": "iv", "bid": "bid", "ask": "ask"}
    for c in cols:
        if c not in df.columns:
            df[c] = np.nan
    calls = df[df["side"] == "c"].set_index("strike")[list(cols)].rename(columns=cols).add_prefix("c_")
    puts = df[df["side"] == "p"].set_index("strike")[list(cols)].rename(columns=cols).add_prefix("p_")
    t = calls.join(puts, how="outer").sort_index()
    t = t[~t.index.duplicated()]
    if spot and len(t):
        centre = int(np.abs(t.index.values - spot).argmin())
        t = t.iloc[max(0, centre - n // 2): centre + n // 2 + 1]
    t = t.reset_index()
    return f"{exp:%d %b %y}", t[["c_oi", "c_iv", "c_bid", "c_ask", "strike", "p_bid", "p_ask", "p_iv", "p_oi"]]


# --------------------------------------------------------------------------- live
class LiveData:
    name = "LIVE"

    def __init__(self) -> None:
        self._obb = None
        self._lock = threading.Lock()
        self._ccxt = None

    @property
    def obb(self):
        with self._lock:
            if self._obb is None:
                from openbb import obb  # already imported on the main thread by __main__
                key = os.environ.get("FRED_API_KEY")
                if key:
                    obb.user.credentials.fred_api_key = key
                self._obb = obb
            return self._obb

    def warm_up(self) -> None:
        _ = self.obb

    def _exchange(self):
        import ccxt

        if self._ccxt is None:
            name = os.environ.get("AMBER_CRYPTO_EXCHANGE", "binance")
            self._ccxt = getattr(ccxt, name)({"enableRateLimit": True})
        return self._ccxt

    # ---- prices
    def history(self, symbol: str, years: float = 2.0) -> pd.DataFrame:
        start = dt.date.today() - dt.timedelta(days=int(365.25 * years) + 5)
        if is_crypto(symbol):
            return self._crypto_history(symbol, start)
        try:
            res = self.obb.yfinance.equity.price.historical(symbol, start_date=start, interval="1d")
        except Exception as e:  # noqa: BLE001
            raise DataError(f"{symbol}: {e}") from e
        df = _clean_ohlcv(res.to_df())
        if df.empty:
            raise DataError(f"no data for {symbol}")
        return df

    def _crypto_history(self, symbol: str, start: dt.date) -> pd.DataFrame:
        ex = self._exchange()
        since = int(dt.datetime.combine(start, dt.time()).replace(tzinfo=dt.timezone.utc).timestamp() * 1000)
        rows: list[list] = []
        try:
            while True:
                batch = ex.fetch_ohlcv(symbol.upper(), "1d", since=since, limit=1000)
                if not batch:
                    break
                rows += batch
                if len(batch) < 1000:
                    break
                since = batch[-1][0] + 86_400_000
        except Exception as e:  # noqa: BLE001
            raise DataError(f"{ex.id} {symbol}: {e}") from e
        if not rows:
            raise DataError(f"no data for {symbol} on {ex.id}")
        df = pd.DataFrame(rows, columns=["date", *OHLCV])
        df["date"] = pd.to_datetime(df["date"], unit="ms", utc=True)
        return _clean_ohlcv(df)

    def intraday(self, symbol: str) -> pd.DataFrame:
        """1-minute bars for the latest session."""
        try:
            if is_crypto(symbol):
                rows = self._exchange().fetch_ohlcv(symbol.upper(), "1m", limit=600)
                df = pd.DataFrame(rows, columns=["date", *OHLCV])
                df["date"] = pd.to_datetime(df["date"], unit="ms", utc=True)
            else:
                start = dt.date.today() - dt.timedelta(days=6)
                df = self.obb.yfinance.equity.price.historical(symbol, start_date=start, interval="1m").to_df()
        except Exception as e:  # noqa: BLE001
            raise DataError(f"{symbol} intraday: {e}") from e
        df = _clean_ohlcv(df, intraday=True)
        if df.empty:
            raise DataError(f"no intraday data for {symbol}")
        if not is_crypto(symbol):
            df = df[df.index.date == df.index[-1].date()]
        return df

    # ---- quotes for monitor / tape / tiles / most active / sectors
    def quotes(self, symbols: list[str] | None = None) -> pd.DataFrame:
        syms = symbols or ALL_QUOTES
        start = dt.date.today() - dt.timedelta(days=60)
        try:
            df = self.obb.yfinance.equity.price.historical(",".join(syms), start_date=start).to_df()
        except Exception as e:  # noqa: BLE001
            raise DataError(f"quotes: {e}") from e
        df = df.reset_index()
        df.columns = [str(c).lower() for c in df.columns]
        if "symbol" not in df.columns:
            df["symbol"] = syms[0]
        out = []
        for sym, g in df.sort_values("date").groupby("symbol"):
            g = g.set_index("date")
            if g["close"].notna().any():
                out.append(_summarize(sym, g["close"], g.get("volume")))
        if not out:
            raise DataError("quotes: no data returned")
        return pd.DataFrame(out).set_index("symbol")

    # ---- symbol search (any Yahoo-listed security, by ticker or company name)
    def search(self, query: str, limit: int = 10) -> list[tuple[str, str, str]]:
        try:
            df = self.obb.yfinance.search(query=query, limit=limit).to_df().reset_index()
        except Exception as e:  # noqa: BLE001
            raise DataError(f"search '{query}': {e}") from e
        out = []
        for _, r in df.iterrows():
            sym = str(r.get("symbol") or "").strip()
            if not sym:
                continue
            kind = " · ".join(str(x) for x in (r.get("exchange"), r.get("asset_type")) if x and str(x) != "nan")
            out.append((sym, str(r.get("name") or r.get("description") or ""), kind))
        return out

    # ---- news
    def news(self, symbol: str | None) -> list[Headline]:
        query = symbol or "SPY,QQQ,DIA"
        if symbol and is_crypto(symbol):
            query = symbol.split("/")[0].upper() + "-USD"
        try:
            df = self.obb.news.company(query, provider="yfinance", limit=40).to_df()
        except Exception as e:  # noqa: BLE001
            raise DataError(f"news: {e}") from e
        df = df.reset_index()
        out = []
        for _, r in df.iterrows():
            when = pd.to_datetime(r.get("date"), errors="coerce", utc=True)
            out.append(Headline(None if pd.isna(when) else when.to_pydatetime(),
                                str(r.get("source") or r.get("publisher") or r.get("author") or "")[:14],
                                str(r.get("title", "")), r.get("url")))
        out.sort(key=lambda h: h.when or dt.datetime.min.replace(tzinfo=dt.timezone.utc), reverse=True)
        return out

    # ---- options
    def options(self, symbol: str) -> Chain:
        try:
            df = self.obb.yfinance.derivatives.options.chains(symbol).to_df().reset_index()
        except Exception as e:  # noqa: BLE001
            raise DataError(f"options {symbol}: {e}") from e
        if df.empty:
            raise DataError(f"no options for {symbol}")
        cols = {str(c).lower(): c for c in df.columns}
        spot = float(df[cols["underlying_price"]].dropna().iloc[0]) if "underlying_price" in cols else math.nan
        if not math.isfinite(spot):
            spot = float(self.history(symbol, 0.05)["close"].iloc[-1])
        exp, table = chain_table(df, spot)
        return Chain(symbol, spot, exp, table)

    # ---- US Treasury curve (Federal Reserve H.15)
    def curve(self) -> pd.DataFrame:
        start = dt.date.today() - dt.timedelta(days=50)
        try:
            df = self.obb.federal_reserve.treasury_rates(start_date=start).to_df()
        except Exception as e:  # noqa: BLE001
            raise DataError(f"treasury curve: {e}") from e
        return _curve_from_rates(df)

    # ---- SEC EDGAR
    def filings(self, symbol: str) -> pd.DataFrame:
        try:
            df = self.obb.sec.company_filings(symbol=symbol, limit=60).to_df().reset_index()
        except Exception as e:  # noqa: BLE001
            raise DataError(f"SEC EDGAR {symbol}: {e}") from e
        keep = [c for c in ["filing_date", "report_type", "primary_doc_description", "report_url"]
                if c in df.columns]
        return df[keep] if keep else df

    # ---- FRED
    def macro(self, series: list[str] | None = None) -> pd.DataFrame:
        if not os.environ.get("FRED_API_KEY"):
            raise DataError("FRED needs a free key: https://fred.stlouisfed.org/docs/api/api_key.html "
                            "then set FRED_API_KEY")
        series = series or FRED_DEFAULT
        start = dt.date.today() - dt.timedelta(days=800)
        try:
            df = self.obb.fred.economy.fred_series(",".join(series), start_date=start).to_df()
        except Exception as e:  # noqa: BLE001
            raise DataError(f"FRED: {e}") from e
        return _macro_summary(df, series)

    # ---- central banks
    def central_banks(self) -> dict[str, pd.DataFrame]:
        out: dict[str, pd.DataFrame] = {}
        start = dt.date.today() - dt.timedelta(days=30)
        calls = {
            "FED · TREASURY YIELDS": lambda: self.obb.federal_reserve.treasury_rates(start_date=start),
            "ECB · KEY RATES": lambda: self.obb.ecb.key_interest_rates(),
            "IMF · CPI YoY (US)": lambda: self.obb.imf.cpi(country="united_states", transform="yoy"),
        }
        for name, fn in calls.items():
            try:
                out[name] = fn().to_df().reset_index().tail(8)
            except Exception as e:  # noqa: BLE001
                out[name] = pd.DataFrame({"error": [str(e)[:200]]})
        return out


def _curve_from_rates(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    if "date" in df.columns:
        df = df.set_index("date")
    df.index = pd.to_datetime(df.index)
    df = df.sort_index()
    cols = [(c, lab) for c, lab in TENORS if c in df.columns]
    if not cols:
        raise DataError("treasury curve: no tenor columns")
    df = df[[c for c, _ in cols]].dropna(how="all")
    now = df.iloc[-1]
    ago_rows = df[df.index <= df.index[-1] - pd.Timedelta(days=30)]
    ago = ago_rows.iloc[-1] if len(ago_rows) else df.iloc[0]
    out = pd.DataFrame({"now": now.values, "ago": ago.values}, index=[lab for _, lab in cols])
    out.attrs["date"] = df.index[-1]
    out.attrs["ago_date"] = ago.name
    return out


def _macro_summary(df: pd.DataFrame, series: list[str]) -> pd.DataFrame:
    df = df.copy()
    if "date" in df.columns:
        df = df.set_index("date")
    rows = []
    for s in series:
        col = next((c for c in df.columns if str(c).upper() == s.upper()), None)
        if col is None:
            continue
        x = df[col].dropna()
        if x.empty:
            continue
        prev = x.iloc[-2] if len(x) > 1 else math.nan
        yago = x[x.index <= x.index[-1] - pd.Timedelta(days=365)]
        rows.append({"series": s, "name": FRED_NAMES.get(s.upper(), s), "date": str(x.index[-1])[:10],
                     "last": x.iloc[-1], "prev": prev,
                     "1y_ago": yago.iloc[-1] if len(yago) else math.nan})
    return pd.DataFrame(rows)


# --------------------------------------------------------------------------- demo
def _seed(s: str) -> int:
    return zlib.crc32(s.upper().encode())


_DEMO_BASE = {"^GSPC": 6800, "^NDX": 25000, "^DJI": 48000, "^RUT": 2450, "^VIX": 16, "^STOXX50E": 5700,
              "^FTSE": 9800, "^GDAXI": 24000, "^N225": 50000, "^HSI": 26000, "000001.SS": 3900,
              "^KS11": 4000, "EURUSD=X": 1.10, "JPY=X": 150, "GBPUSD=X": 1.27, "DX-Y.NYB": 104,
              "CL=F": 71, "BZ=F": 74, "GC=F": 2600, "HG=F": 4.5, "BTC-USD": 60000, "ETH-USD": 3200,
              "SOL-USD": 180, "NG=F": 3.2}


def _synthetic(symbol: str, days: int) -> pd.DataFrame:
    rng = np.random.default_rng(_seed(symbol))
    if is_crypto(symbol) or symbol.endswith("-USD"):
        idx = pd.date_range(end=pd.Timestamp.today().normalize(), periods=days, freq="D")
    else:
        idx = pd.bdate_range(end=pd.Timestamp.today().normalize(), periods=days)
    base = _DEMO_BASE.get(symbol.upper(), rng.uniform(15, 600))
    mu, vol = rng.uniform(0.02, 0.25) / 252, rng.uniform(0.12, 0.55) / math.sqrt(252)
    if symbol.upper() in ("EURUSD=X", "JPY=X", "GBPUSD=X", "DX-Y.NYB"):
        vol /= 4
    elif symbol.startswith("^") or symbol.endswith(".SS"):
        vol /= 2.5
    regime = np.sign(np.sin(np.arange(days) / rng.uniform(60, 180) + rng.uniform(0, 6)))
    r = rng.standard_t(4, days) * vol * 0.7 + mu + regime * vol * 0.08
    close = np.exp(np.cumsum(r))
    close = base * close / close[-1] * rng.uniform(0.9, 1.1)  # end near a plausible level
    gap = rng.normal(0, vol * 0.4, days)
    open_ = np.r_[close[0], close[:-1]] * np.exp(gap)
    hi = np.maximum(open_, close) * np.exp(np.abs(rng.normal(0, vol * 0.6, days)))
    lo = np.minimum(open_, close) * np.exp(-np.abs(rng.normal(0, vol * 0.6, days)))
    v = rng.lognormal(16, 0.35, days) * (1 + 3 * np.abs(r) / vol / 10)
    return pd.DataFrame({"open": open_, "high": hi, "low": lo, "close": close, "volume": v}, index=idx)


class DemoData:
    """Synthetic, deterministic data. Every number here is FAKE — for offline UI testing only."""
    name = "DEMO"

    def warm_up(self) -> None:
        pass

    def search(self, query: str, limit: int = 10) -> list[tuple[str, str, str]]:
        from .symbols import local_search
        return local_search(query, limit)

    def history(self, symbol: str, years: float = 2.0) -> pd.DataFrame:
        per_year = 365 if is_crypto(symbol) else 252
        full = _synthetic(symbol, 15 * per_year)  # one fixed path per symbol, sliced
        return full.iloc[-int(per_year * years) - 5:]

    def intraday(self, symbol: str) -> pd.DataFrame:
        last = float(self.history(symbol, 0.05)["close"].iloc[-1])
        rng = np.random.default_rng(_seed(symbol + "1m"))
        n = 390
        idx = pd.date_range(end=pd.Timestamp.now().floor("min"), periods=n, freq="min")
        r = rng.normal(0, 0.0012, n) + np.sin(np.arange(n) / rng.uniform(25, 70)) * 0.0006
        close = np.exp(np.cumsum(r))
        close = last * close / close[-1]
        open_ = np.r_[close[0], close[:-1]]
        spread = np.abs(rng.normal(0, 0.0006, n))
        vol = rng.lognormal(10, 0.6, n) * (1 + 2 * np.exp(-np.arange(n) / 30) + 2 * np.exp(-(n - np.arange(n)) / 30))
        return pd.DataFrame({"open": open_, "high": np.maximum(open_, close) * (1 + spread),
                             "low": np.minimum(open_, close) * (1 - spread), "close": close, "volume": vol},
                            index=idx)

    def quotes(self, symbols: list[str] | None = None) -> pd.DataFrame:
        rows = []
        for sym in symbols or ALL_QUOTES:
            h = self.history(sym, 0.2)
            rows.append(_summarize(sym, h["close"], h["volume"]))
        return pd.DataFrame(rows).set_index("symbol")

    def news(self, symbol: str | None) -> list[Headline]:
        now = dt.datetime.now(dt.timezone.utc)
        s = symbol or "MARKETS"
        return [Headline(now - dt.timedelta(minutes=17 * i), "DEMO",
                         f"[DEMO] Placeholder headline {i + 1} for {s} - run without --demo for live news")
                for i in range(14)]

    def options(self, symbol: str) -> Chain:
        spot = float(self.history(symbol, 0.05)["close"].iloc[-1])
        rng = np.random.default_rng(_seed(symbol + "opt"))
        step = next((x for x in (0.5, 1, 2.5, 5, 10, 25, 50, 100, 250, 500, 1000, 2500) if x >= spot * 0.02), 5000)
        strikes = np.round(spot / step) * step + step * np.arange(-12, 13)
        t, r = 30 / 365, 0.04
        rows = []
        from math import erf, exp, log, sqrt

        def ncdf(x):
            return 0.5 * (1 + erf(x / sqrt(2)))
        for k in strikes:
            iv = 0.35 + 0.8 * (log(k / spot)) ** 2 + rng.normal(0, 0.005)
            d1 = (log(spot / k) + (r + iv * iv / 2) * t) / (iv * sqrt(t))
            d2 = d1 - iv * sqrt(t)
            call = spot * ncdf(d1) - k * exp(-r * t) * ncdf(d2)
            put = call - spot + k * exp(-r * t)
            for side, px in (("call", call), ("put", put)):
                px = max(px, 0.01)
                rows.append({"expiration": pd.Timestamp.today().normalize() + pd.Timedelta(days=30), "strike": k,
                             "option_type": side, "open_interest": int(rng.lognormal(7.5, 0.8)),
                             "implied_volatility": iv, "bid": px * 0.99, "ask": px * 1.01})
        exp_, table = chain_table(pd.DataFrame(rows), spot)
        return Chain(symbol, spot, exp_, table)

    def curve(self) -> pd.DataFrame:
        base = [4.32, 4.25, 4.12, 3.95, 3.88, 3.86, 3.92, 4.03, 4.15, 4.48, 4.52]
        idx = pd.bdate_range(end=pd.Timestamp.today().normalize(), periods=35)
        rng = np.random.default_rng(7)
        drift = np.linspace(0.25, 0, len(idx))
        data = {c: np.array(base[i]) + drift * (1 - i / 14) + rng.normal(0, 0.01, len(idx))
                for i, (c, _) in enumerate(TENORS)}
        return _curve_from_rates(pd.DataFrame(data, index=idx))

    def filings(self, symbol: str) -> pd.DataFrame:
        today = dt.date.today()
        forms = ["10-Q", "8-K", "4", "10-K", "8-K", "DEF 14A", "4", "10-Q"]
        return pd.DataFrame({"filing_date": [today - dt.timedelta(days=23 * i) for i in range(len(forms))],
                             "report_type": forms,
                             "primary_doc_description": [f"[DEMO] {symbol} sample filing" for _ in forms]})

    def macro(self, series: list[str] | None = None) -> pd.DataFrame:
        series = series or FRED_DEFAULT
        rows = []
        for s in series:
            rng = np.random.default_rng(_seed(s))
            v = rng.uniform(1, 6)
            rows.append({"series": s, "name": FRED_NAMES.get(s, s), "date": str(dt.date.today()),
                         "last": v, "prev": v - rng.normal(0, .1), "1y_ago": v - rng.normal(0, .8)})
        return pd.DataFrame(rows)

    def central_banks(self) -> dict[str, pd.DataFrame]:
        return {"[DEMO] CENTRAL BANKS": pd.DataFrame(
            {"bank": ["Fed", "ECB", "BoJ"], "policy_rate": ["x.xx%", "x.xx%", "x.xx%"],
             "note": ["demo mode — no live data"] * 3})}
