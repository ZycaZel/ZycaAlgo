# AMBER ▸ TERMINAL (ZycaAlgo)

A black-and-amber market terminal for the shell **and** the browser, built on
[OpenBB](https://github.com/OpenBB-finance/OpenBB) + [Textual](https://github.com/Textualize/textual),
with honest [vectorbt](https://github.com/polakowo/vectorbt) backtests. Free data only.

![demo screenshot (synthetic data)](docs/screenshot-demo.png)

Part of [ZycaAlgo](../README.md): `ZYCA` shows the scanner's latest insider buys and `POS` the
paper account's open positions with live P&L.

## Install

```bash
cd terminal
python -m venv .venv && source .venv/bin/activate
pip install -e .          # openbb, openbb-yfinance, textual, textual-dev, vectorbt, ccxt
```

## Run

```bash
amber                     # terminal (live data)
amber NVDA GP             # start on a command
amber --demo              # synthetic offline data — every number is FAKE, for UI testing
textual serve "python -m amber"   # same app in your browser at http://localhost:8000
```

On **Windows PowerShell** (5.1 has no `&&`; no need to activate the venv):

```powershell
git clone https://github.com/ZycaZel/ZycaAlgo
cd ZycaAlgo\terminal
python -m venv .venv
.venv\Scripts\python -m pip install -e .
.venv\Scripts\amber NVDA GP
.venv\Scripts\textual serve ".venv\Scripts\python -m amber"
```

The first launch is slow (~30s) while OpenBB builds itself, and the first backtest
takes ~20s while vectorbt compiles with numba. Both are cached afterwards.

## Search

Type part of a ticker **or a company name** in the command line: `apple`, `nvid`, `kasikorn`, `PTT`, `bitcoin`.
Suggestions drop down instantly (built-in list of ~200 popular symbols, incl. Thai SET stocks) and then from a
live Yahoo search for anything else. ↓/↑ to pick, ENTER or TAB to load, or click. ENTER on a name like `apple`
loads AAPL; `bank of america bt` backtests BAC. Loading a stock updates the chart, time & sales, its news and its options.

## Layout


Title bar · F-key bar · command line (shows the `obb…` call behind each command) · scrolling ticker tape, then a 3×3 grid:

| | | |
|---|---|---|
| **Market monitor**: 12 world indices, colored last, sparkline | **Chart**: `GP` daily candles + SMA 50/200, or `GIP` intraday with VWAP | **Most active** watchlist by volume + **time & sales** (1-min bars) |
| **Top news** (or SEC filings) | **FX · commodities · crypto** tiles | **US Treasury curve**, today vs 1M ago (or FRED macro / central banks) |
| **Options chain**, nearest expiry (or **backtest**) | **Textual devtools**: widget tree + live event log of every data call | **Sector heatmap**: S&P 500 sector ETFs, sized by weight |

…and a breaking-news crawl at the bottom. Click a tab in the top bar (or F2–F10) to maximize a panel; ESC restores it.
In the browser use the tabs: F5 reloads the page and F1/F3/F6 are browser shortcuts.

**Simple view**: click **◧ SIMPLE VIEW** (top right) or type `VIEW` for 4 big panels: monitor, chart, news, options/backtest.
It switches on by itself when the window is small, so zooming the browser in (Ctrl +) gives you bigger text that still fits.

## Commands

| type | does |
|---|---|
| `NVDA GP` (or `NVDA`, or `NVDA US Equity GP`) | daily candles + 50 / 200-day SMAs + volume |
| `NVDA GIP` | intraday 1-minute line with VWAP |
| `NVDA BT` | SMA-cross rule vs buy & hold, 10 years, params picked in-sample (F10 to maximize) |
| `NVDA BT 50 200` | same, with fixed averages |
| `NVDA OMON` | options chain, nearest expiry |
| `NVDA CN` / `NVDA FIL` | company news (ENTER on a headline opens it) / SEC EDGAR filings |
| `BTC-USD CRYPTO GIP`, `BTC/USDT GP` | crypto via Yahoo / via Binance (ccxt) |
| `^GSPC GP`, `EURUSD=X GP`, `GC=F GP` | any Yahoo symbol |
| `GP`, `GIP`, `BT`, `OMON`, `CN`, `FIL` alone | apply to the loaded security |
| `ZYCA` / `POS` | ZycaAlgo: latest insider-buy signals / paper positions with live P&L |
| `MON` · `N` · `RATES` · `ECO [SERIES…]` · `CB` · `HEAT` · `DEV` · `HELP` · `Q` | quotes · market news · Treasury curve · FRED macro · Fed/ECB/IMF · heatmap · devtools · help · quit |

↑/↓ recalls history, ENTER on a monitor or most-active row charts it.
In `--demo` mode prices tick every second so the screen moves; every number there is synthetic.
In live mode quotes and intraday refresh every 60 s (Yahoo has no free streaming), and
"time & sales" shows 1-minute bars, not individual trades.

## Backtest rules (`amber/backtest.py`)

* Long when SMA(fast) > SMA(slow), flat otherwise. Long-only, all-in.
* The signal is taken on bar *t*'s close and **filled at bar t+1's open**.
* **0.1% fees + 0.1% slippage on every fill**, applied to buy & hold as well.
* 10 years of daily bars, plus warm-up history so the 200-day average exists on day 1.
* **Out-of-sample = the last 30%**. Without explicit params, fast ∈ {10,20,50} × slow ∈ {100,150,200}
  is chosen by in-sample Sharpe **only**, then scored once on the untouched OOS segment, starting flat with fresh cash.
  The panel shows IS and OOS side by side, a verdict on the OOS numbers, and how much of the IS Sharpe survived.
* `tests/` checks next-bar fills, cost maths, the 70/30 split, that OOS prices can't change the chosen params,
  and that there is no look-ahead (`python -m pytest tests`).

## Data (all free)

| what | source | key |
|---|---|---|
| stocks, indices, FX, futures, options, news | Yahoo Finance via OpenBB (`openbb-yfinance`) | none |
| macro | FRED via OpenBB | free: `export FRED_API_KEY=…` ([get one](https://fred.stlouisfed.org/docs/api/api_key.html)) |
| filings | SEC EDGAR via OpenBB | none |
| crypto | Binance via ccxt | none — Binance blocks US IPs; use `AMBER_CRYPTO_EXCHANGE=binanceus` (or `kraken`, `coinbase`) |
| central banks, US Treasury curve | Federal Reserve (H.15), ECB, IMF via OpenBB | none |

Not investment advice. Yahoo data is unofficial and can be delayed or patchy.
