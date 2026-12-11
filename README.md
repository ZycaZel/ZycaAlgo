# AMBER ▸ TERMINAL

A black-and-amber market terminal for the shell **and** the browser, built on
[OpenBB](https://github.com/OpenBB-finance/OpenBB) + [Textual](https://github.com/Textualize/textual),
with honest [vectorbt](https://github.com/polakowo/vectorbt) backtests. Free data only.

![demo screenshot (synthetic data)](docs/screenshot-demo.png)

## Install

```bash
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
git clone https://github.com/ZycaZel/amber-terminal
cd amber-terminal
python -m venv .venv
.venv\Scripts\python -m pip install -e .
.venv\Scripts\amber NVDA GP
.venv\Scripts\textual serve ".venv\Scripts\python -m amber"
```

The first launch is slow (~30s) while OpenBB builds itself, and the first backtest
takes ~20s while vectorbt compiles with numba. Both are cached afterwards.

## Commands

| type | does |
|---|---|
| `NVDA GP` (or just `NVDA`) | daily candles + 50 / 200-day SMAs + volume |
| `NVDA BT` | SMA-cross rule vs buy & hold, 10 years, params picked in-sample |
| `NVDA BT 50 200` | same, with fixed averages |
| `NVDA CN` | company news (ENTER on a headline opens it) |
| `NVDA FIL` / `CF` | SEC EDGAR filings |
| `BTC/USDT GP`, `ETH/USDT BT` | crypto from Binance via ccxt |
| `^GSPC GP`, `EURUSD=X GP`, `GC=F GP` | any Yahoo symbol |
| `GP`, `BT`, `CN`, `FIL` alone | apply to the loaded security |
| `WEI` · `N` · `ECO [SERIES…]` · `CB` · `HELP` · `Q` | world markets · market news · FRED macro · Fed/ECB/IMF · help · quit |

Bloomberg-style suffixes are ignored, so `NVDA US Equity GP` works too.
↑/↓ recalls history, ESC returns to the command line, ENTER on a world-markets row charts it.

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
| stocks, indices, FX, futures, news | Yahoo Finance via OpenBB (`openbb-yfinance`) | none |
| macro | FRED via OpenBB | free: `export FRED_API_KEY=…` ([get one](https://fred.stlouisfed.org/docs/api/api_key.html)) |
| filings | SEC EDGAR via OpenBB | none |
| crypto | Binance via ccxt | none — Binance blocks US IPs; use `AMBER_CRYPTO_EXCHANGE=binanceus` (or `kraken`, `coinbase`) |
| central banks | Federal Reserve, ECB, IMF via OpenBB | none |

Not investment advice. Yahoo data is unofficial and can be delayed or patchy.
