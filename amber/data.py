"""Data sources.

LiveData   – free sources, no paid keys:
             stocks / indices / FX / news  -> Yahoo Finance via OpenBB (no key)
             macro                        -> FRED via OpenBB (free key: FRED_API_KEY)
             filings                      -> SEC EDGAR via OpenBB (no key)
             crypto                       -> Binance via ccxt (no key)
             central banks                -> Federal Reserve, ECB, IMF via OpenBB (no key)
DemoData   – deterministic synthetic data so the UI works fully offline.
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

# (symbol, display name) grouped by region — the "world markets" monitor
WORLD = {
    "AMERICAS": [("^GSPC", "S&P 500"), ("^IXIC", "NASDAQ COMP"), ("^DJI", "DOW JONES"),
                 ("^RUT", "RUSSELL 2000"), ("^GSPTSE", "S&P/TSX"), ("^BVSP", "IBOVESPA")],
    "EMEA": [("^STOXX50E", "EURO STOXX 50"), ("^FTSE", "FTSE 100"), ("^GDAXI", "DAX"),
             ("^FCHI", "CAC 40")],
    "ASIA/PAC": [("^N225", "NIKKEI 225"), ("^HSI", "HANG SENG"), ("000001.SS", "SHANGHAI"),
                 ("^AXJO", "ASX 200")],
    "RATES/FX/CMDTY": [("^VIX", "VIX"), ("^TNX", "US 10Y YLD"), ("EURUSD=X", "EUR/USD"),
                       ("JPY=X", "USD/JPY"), ("GC=F", "GOLD"), ("CL=F", "WTI CRUDE"),
                       ("BTC-USD", "BITCOIN")],
}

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


def is_crypto(symbol: str) -> bool:
    return "/" in symbol


def _clean_ohlcv(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    df.columns = [str(c).lower() for c in df.columns]
    if "date" in df.columns:
        df = df.set_index("date")
    df.index = pd.to_datetime(df.index, utc=True).tz_localize(None).normalize()
    missing = [c for c in OHLCV if c not in df.columns]
    if "volume" in missing:
        df["volume"] = 0.0
        missing.remove("volume")
    if missing:
        raise DataError(f"price data missing columns: {missing}")
    df = df[OHLCV].astype(float).dropna(subset=["close"])
    return df[~df.index.duplicated(keep="last")].sort_index()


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
                from openbb import obb  # slow first import: OpenBB builds its static assets
                key = os.environ.get("FRED_API_KEY")
                if key:
                    obb.user.credentials.fred_api_key = key
                self._obb = obb
            return self._obb

    def warm_up(self) -> None:
        _ = self.obb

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
        import ccxt

        if self._ccxt is None:
            name = os.environ.get("AMBER_CRYPTO_EXCHANGE", "binance")
            self._ccxt = getattr(ccxt, name)({"enableRateLimit": True})
        ex = self._ccxt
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

    # ---- world markets
    def markets(self) -> pd.DataFrame:
        syms = [s for group in WORLD.values() for s, _ in group]
        start = dt.date.today() - dt.timedelta(days=12)
        try:
            df = self.obb.yfinance.equity.price.historical(",".join(syms), start_date=start).to_df()
        except Exception as e:  # noqa: BLE001
            raise DataError(f"world markets: {e}") from e
        df = df.reset_index()
        df.columns = [str(c).lower() for c in df.columns]
        if "symbol" not in df.columns:  # single-symbol shape
            df["symbol"] = syms[0]
        out = []
        for sym, g in df.sort_values("date").groupby("symbol"):
            closes = g["close"].dropna()
            if closes.empty:
                continue
            last = float(closes.iloc[-1])
            prev = float(closes.iloc[-2]) if len(closes) > 1 else math.nan
            out.append({"symbol": sym, "last": last, "chg": last - prev,
                        "pct": (last / prev - 1) * 100 if prev else math.nan,
                        "time": pd.Timestamp(g["date"].iloc[-1])})
        return pd.DataFrame(out).set_index("symbol") if out else pd.DataFrame()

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
                            "then  export FRED_API_KEY=...")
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


def _synthetic(symbol: str, days: int) -> pd.DataFrame:
    rng = np.random.default_rng(_seed(symbol))
    idx = pd.bdate_range(end=pd.Timestamp.today().normalize(), periods=days)
    if is_crypto(symbol):
        idx = pd.date_range(end=pd.Timestamp.today().normalize(), periods=days, freq="D")
    base = 20000 * rng.uniform(0.3, 2) if symbol.startswith("^") else rng.uniform(15, 600)
    mu, vol = rng.uniform(0.02, 0.25) / 252, rng.uniform(0.12, 0.55) / math.sqrt(252)
    # regime-switching drift so trend rules have something to find (or not)
    regime = np.sign(np.sin(np.arange(days) / rng.uniform(60, 180) + rng.uniform(0, 6)))
    r = rng.standard_t(4, days) * vol * 0.7 + mu + regime * vol * 0.08
    close = base * np.exp(np.cumsum(r))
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

    def history(self, symbol: str, years: float = 2.0) -> pd.DataFrame:
        # one fixed 15y path per symbol, sliced, so chart and backtest see the same "prices"
        full = _synthetic(symbol, 15 * (365 if is_crypto(symbol) else 252))
        return full.iloc[-int((365 if is_crypto(symbol) else 252) * years) - 5:]

    def markets(self) -> pd.DataFrame:
        rows = []
        for group in WORLD.values():
            for sym, _ in group:
                c = self.history(sym, 0.05)["close"]
                rows.append({"symbol": sym, "last": c.iloc[-1], "chg": c.iloc[-1] - c.iloc[-2],
                             "pct": (c.iloc[-1] / c.iloc[-2] - 1) * 100, "time": c.index[-1]})
        return pd.DataFrame(rows).set_index("symbol")

    def news(self, symbol: str | None) -> list[Headline]:
        now = dt.datetime.now(dt.timezone.utc)
        s = symbol or "MARKETS"
        return [Headline(now - dt.timedelta(minutes=17 * i), "DEMO",
                         f"[DEMO] Placeholder headline {i + 1} for {s} - run without --demo for live news")
                for i in range(12)]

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
