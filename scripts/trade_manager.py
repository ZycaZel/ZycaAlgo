"""
Runs the paper-trading side of ZycaAlgo: applies the liquidity filter,
sizes and places entries, manages exits (flat stop -> trailing stop ->
time stop), and logs everything to trades.md.

This talks to Alpaca's REST API directly (no MCP/Claude tool access is
available in a GitHub Actions runner), and to SEC's XBRL companyfacts API
for shares-outstanding (to compute market cap). Requires these environment
variables to be set (as GitHub Actions secrets):

    APCA_API_KEY_ID
    APCA_API_SECRET_KEY

Always talks to the PAPER endpoint (https://paper-api.alpaca.markets).
This script must never be pointed at a live trading endpoint.

Usage:
    python trade_manager.py enter    # read today's signals.json, place new entries
    python trade_manager.py manage   # check open positions for stop/trailing/time exits
    python trade_manager.py summary  # print the weekly Friday summary
"""

import os
import re
import sys
import json
import math
from datetime import datetime, timedelta, timezone

import requests

# ---------------------------------------------------------------------------
# SETTINGS
# ---------------------------------------------------------------------------

TRADING_BASE = "https://paper-api.alpaca.markets"  # PAPER ONLY. Never change.
DATA_BASE = "https://data.alpaca.markets"

API_KEY = os.environ.get("APCA_API_KEY_ID")
API_SECRET = os.environ.get("APCA_API_SECRET_KEY")

POSITION_PCT_OF_EQUITY = 0.02
# At 15 the book stayed full from mid-August onwards and the scanner became
# decorative: 390 qualifying signals were logged "at cap" without ever being
# considered, because exits only happen when a 15% stop fires. 30 slots at 2%
# each is 60% invested with 40% still in cash. Override with ZYCA_MAX_POSITIONS
# to re-tune without a code change.
#
# This raises capacity; it does not cure the cause. Positions leave this book
# almost exclusively via the 15% stop (21 of the first 22 exits), so any fixed
# cap fills eventually. The real fix is a shorter holding period - see
# data/backtest/exit_rule_report.md.
MAX_OPEN_POSITIONS = int(os.environ.get("ZYCA_MAX_POSITIONS", "30"))
MIN_MARKET_CAP = 1_000_000_000
MIN_AVG_DAILY_VOLUME = 500_000
STOP_LOSS_PCT = 0.15          # flat stop at entry
TRAIL_TRIGGER_PCT = 0.15      # once up this much, switch to trailing
TRAIL_PCT = 0.10              # trail this far below the high-water mark
TIME_STOP_DAYS = 90
TIME_STOP_BAND = 0.03         # "flat" = within +/-3% after 90 days

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(SCRIPT_DIR, "..", "data")
STATE_PATH = os.path.join(DATA_DIR, "positions_state.json")
TRADES_MD_PATH = os.path.join(DATA_DIR, "..", "trades.md")
TRADES_JSON_PATH = os.path.join(DATA_DIR, "trades.json")


def configure(api_key, api_secret, state_path, trades_md_path, trades_json_path):
    """Repoints this module at a different account and a different set of
    state/log files. Used by run_for_ai_managed_users.py to process each
    AI-managed trader's own Alpaca account in turn, one at a time, fully
    completing one user's enter+manage cycle before reconfiguring for the
    next - never two users' credentials or state files active at once.

    The default CLI usage (`python trade_manager.py enter|manage|summary`,
    which is what the daily job runs for the site's own demo account) never
    calls this and is completely unaffected - it keeps using the
    APCA_API_KEY_ID / APCA_API_SECRET_KEY env vars and the paths above."""
    global API_KEY, API_SECRET, STATE_PATH, TRADES_MD_PATH, TRADES_JSON_PATH
    API_KEY = api_key
    API_SECRET = api_secret
    STATE_PATH = state_path
    TRADES_MD_PATH = trades_md_path
    TRADES_JSON_PATH = trades_json_path


def _headers():
    if not API_KEY or not API_SECRET:
        raise RuntimeError(
            "APCA_API_KEY_ID / APCA_API_SECRET_KEY are not set. This script "
            "only ever talks to the PAPER endpoint, but it still needs your "
            "paper account's key pair to authenticate."
        )
    return {"APCA-API-KEY-ID": API_KEY, "APCA-API-SECRET-KEY": API_SECRET}


def _get(base, path, params=None):
    r = requests.get(f"{base}{path}", headers=_headers(), params=params, timeout=20)
    r.raise_for_status()
    return r.json()


def _post(base, path, body):
    r = requests.post(f"{base}{path}", headers=_headers(), json=body, timeout=20)
    if r.status_code >= 400:
        raise RuntimeError(f"POST {path} failed [{r.status_code}]: {r.text}")
    return r.json()


def _delete(base, path, params=None):
    r = requests.delete(f"{base}{path}", headers=_headers(), params=params, timeout=20)
    if r.status_code >= 400:
        raise RuntimeError(f"DELETE {path} failed [{r.status_code}]: {r.text}")
    return r.json() if r.text else {}


# ---------------------------------------------------------------------------
# STATE (persisted in data/positions_state.json, committed back to the repo
# by the GitHub Actions workflow after every run)
# ---------------------------------------------------------------------------

def load_state():
    if os.path.exists(STATE_PATH):
        with open(STATE_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    return {}


def save_state(state):
    os.makedirs(DATA_DIR, exist_ok=True)
    with open(STATE_PATH, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2)


def append_trade_log(row):
    os.makedirs(os.path.dirname(TRADES_MD_PATH), exist_ok=True)
    is_new = not os.path.exists(TRADES_MD_PATH)
    with open(TRADES_MD_PATH, "a", encoding="utf-8") as f:
        if is_new:
            f.write("# ZycaAlgo Trade Log\n\n")
            f.write("| Date | Ticker | Insider | Entry | Size | Stop | Event | Filing |\n")
            f.write("|---|---|---|---:|---:|---:|---|---|\n")
        f.write(
            f"| {row['date']} | {row['ticker']} | {row['insider']} | "
            f"{row.get('entry', '')} | {row.get('size', '')} | {row.get('stop', '')} | "
            f"{row['event']} | {row.get('filing_url', '')} |\n"
        )

    # Structured twin for the live activity feed on the website - append-only,
    # newest last (the frontend reverses it for display).
    os.makedirs(DATA_DIR, exist_ok=True)
    entries = []
    if os.path.exists(TRADES_JSON_PATH):
        with open(TRADES_JSON_PATH, "r", encoding="utf-8") as f:
            entries = json.load(f)
    entries.append({
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "date": row["date"],
        "ticker": row["ticker"],
        "insider": row["insider"],
        "entry": row.get("entry", ""),
        "size": row.get("size", ""),
        "stop": row.get("stop", ""),
        "event": row["event"],
        "filing_url": row.get("filing_url", ""),
    })
    with open(TRADES_JSON_PATH, "w", encoding="utf-8") as f:
        json.dump(entries, f, indent=2)


# ---------------------------------------------------------------------------
# MARKET CAP / LIQUIDITY FILTER
# ---------------------------------------------------------------------------

SEC_USER_AGENT = "ZycaAlgo trade_manager (contact via repo owner)"


def shares_outstanding(cik):
    url = f"https://data.sec.gov/api/xbrl/companyfacts/CIK{int(cik):010d}.json"
    r = requests.get(url, headers={"User-Agent": SEC_USER_AGENT}, timeout=20)
    if r.status_code != 200:
        return None
    data = r.json()
    tag = data.get("facts", {}).get("dei", {}).get("EntityCommonStockSharesOutstanding")
    if not tag:
        return None
    units = tag["units"]["shares"]
    return sorted(units, key=lambda x: x["end"])[-1]["val"]


def latest_price(symbol):
    data = _get(DATA_BASE, "/v2/stocks/trades/latest", {"symbols": symbol})
    trade = data.get("trades", {}).get(symbol)
    return trade["p"] if trade else None


def avg_daily_volume(symbol, days=21):
    # The raw bars endpoint (unlike a couple of higher-level SDK wrappers)
    # does NOT default to "last N days" from `limit` alone - it needs an
    # explicit `start`, or it silently returns zero bars.
    start = (datetime.now(timezone.utc) - timedelta(days=days * 2)).strftime("%Y-%m-%d")
    data = _get(
        DATA_BASE, "/v2/stocks/bars",
        {"symbols": symbol, "timeframe": "1Day", "start": start, "limit": days},
    )
    bars = data.get("bars", {}).get(symbol, [])
    if not bars:
        return None
    return sum(b["v"] for b in bars) / len(bars)


def passes_liquidity_filter(ticker, cik):
    price = latest_price(ticker)
    adv = avg_daily_volume(ticker)
    so = shares_outstanding(cik) if cik else None
    market_cap = so * price if (so and price) else None

    reasons = []
    if market_cap is None:
        reasons.append("market cap unknown (no shares-outstanding data)")
    elif market_cap < MIN_MARKET_CAP:
        reasons.append(f"market cap ${market_cap:,.0f} < $1B")
    if adv is None:
        reasons.append("average volume unknown")
    elif adv < MIN_AVG_DAILY_VOLUME:
        reasons.append(f"avg volume {adv:,.0f} < 500K")

    return {
        "passes": not reasons,
        "reasons": reasons,
        "price": price,
        "market_cap": market_cap,
        "adv": adv,
    }


# ---------------------------------------------------------------------------
# ENTRIES
# ---------------------------------------------------------------------------

def _conviction(signal):
    """The published 1-10 signal grade, used here to rank competing entries.

    Imported lazily and guarded: grading lives with the watchlist code, and a
    problem over there must never be able to stop the trading run. If it is
    unavailable the ranking falls back to dollar size, which is the larger of
    the two effects the ablation study measured anyway.
    """
    try:
        from notion_client import conviction_score
        return conviction_score(signal)
    except Exception:  # noqa: BLE001 - ranking must not break entries
        return 0


def get_account():
    return _get(TRADING_BASE, "/v2/account")


def get_positions():
    return _get(TRADING_BASE, "/v2/positions")


def enter_new_signals(signals_path):
    with open(signals_path, "r", encoding="utf-8") as f:
        payload = json.load(f)

    buys = payload.get("qualifying_buys", [])
    date = payload.get("date", datetime.now().strftime("%Y-%m-%d"))

    account = get_account()
    equity = float(account["equity"])
    positions = get_positions()
    held_symbols = {p["symbol"] for p in positions}
    open_count = len(positions)

    state = load_state()
    clusters = payload.get("cluster_tickers") or {}

    # One candidate per ticker. The largest purchase wins rather than whichever
    # happened to be parsed first - the day's biggest buy is the one the
    # conviction grade is about, and "first in the file" is meaningless.
    per_ticker = {}
    for b in buys:
        prior = per_ticker.get(b["ticker"])
        if prior is None or (b.get("total") or 0) > (prior.get("total") or 0):
            per_ticker[b["ticker"]] = b
    for ticker, b in per_ticker.items():
        insiders = clusters.get(ticker)
        b["is_cluster"] = bool(insiders)
        b["insider_count"] = len(insiders) if insiders else 1

    # Slots are scarce, so spend them on the strongest signals instead of
    # whatever the SEC feed listed first. The grade is the same evidence-based
    # one the watchlist publishes: cluster buys and larger purchases, the only
    # two dimensions the ablation study could separate.
    candidates = sorted(
        per_ticker.values(),
        key=lambda b: (_conviction(b), b.get("total") or 0),
        reverse=True,
    )

    results = []
    order_errors = []
    deferred = []
    for b in candidates:
        ticker = b["ticker"]
        if ticker in held_symbols:
            results.append({"ticker": ticker, "action": "skip", "reason": "already held"})
            continue

        # Liquidity is checked before the cap, not after. The other way round,
        # a full book logged every signal as "at cap" - including ones that
        # were never tradeable - which made the cap look like the binding
        # constraint on days when it was not. It costs a few extra lookups on
        # a full day and buys an honest log.
        liq = passes_liquidity_filter(ticker, b.get("cik"))
        if not liq["passes"]:
            reason = "; ".join(liq["reasons"])
            results.append({"ticker": ticker, "action": "skip", "reason": reason})
            append_trade_log({
                "date": date, "ticker": ticker, "insider": b["insider"],
                "event": f"SKIPPED - {reason}", "filing_url": b["filing_url"],
            })
            continue

        if open_count >= MAX_OPEN_POSITIONS:
            reason = f"at {MAX_OPEN_POSITIONS}-position cap"
            deferred.append(ticker)
            results.append({"ticker": ticker, "action": "skip", "reason": reason})
            append_trade_log({
                "date": date, "ticker": ticker, "insider": b["insider"],
                "event": f"SKIPPED - {reason} (conviction {_conviction(b)}/10)",
                "filing_url": b["filing_url"],
            })
            continue

        price = liq["price"]
        dollar_size = equity * POSITION_PCT_OF_EQUITY
        qty = math.floor(dollar_size / price)
        if qty < 1:
            results.append({"ticker": ticker, "action": "skip", "reason": "too expensive for 2% allocation"})
            continue

        try:
            order = _post(TRADING_BASE, "/v2/orders", {
                "symbol": ticker,
                "qty": str(qty),
                "side": "buy",
                "type": "market",
                "time_in_force": "day",
                "client_order_id": f"za-{ticker}-{date}",
            })
        except RuntimeError as e:
            msg = str(e)
            if "client_order_id must be unique" in msg:
                # The id is deliberately deterministic per ticker per signal
                # date, so a duplicate means this exact signal was already
                # submitted - by an earlier run of the same day, a manual
                # re-run, or the backup trigger. Alpaca refusing it is the
                # safeguard doing its job, not a failure: skip and move on.
                # (A filled order would already have been caught by the
                # held_symbols check above; this covers the case where it
                # was placed but never filled.)
                results.append({"ticker": ticker, "action": "skip",
                                "reason": "order already submitted for this signal date"})
                continue
            # Anything else is a genuine problem, but one bad ticker must not
            # cost the other fourteen their entries - or abort the run before
            # stops are placed and data is committed. Record it, keep going,
            # and fail loudly at the end.
            print(f"[error] {ticker}: {msg}")
            order_errors.append(f"{ticker}: {msg}")
            results.append({"ticker": ticker, "action": "error", "reason": msg})
            continue

        stop_price = round(price * (1 - STOP_LOSS_PCT), 2)
        state[ticker] = {
            "entry_date": date,
            "entry_price": price,
            "qty": qty,
            "mode": "initial_stop",
            "stop_price": stop_price,
            "high_water_mark": price,
            "insider": b["insider"],
            "filing_url": b["filing_url"],
            "buy_order_id": order.get("id"),
            "stop_order_id": None,  # placed once the buy fills, see manage_exits()
        }
        open_count += 1

        results.append({"ticker": ticker, "action": "bought", "qty": qty, "price": price})
        append_trade_log({
            "date": date, "ticker": ticker, "insider": b["insider"],
            "entry": f"${price:,.2f}", "size": f"{qty} sh (${qty * price:,.0f})",
            "stop": f"${stop_price:,.2f}", "event": "ENTRY",
            "filing_url": b["filing_url"],
        })

    save_state(state)

    # A full book is the quiet failure mode: the scan succeeds, finds real
    # signals, and discards every one of them. Say so loudly in the log rather
    # than leaving it to be noticed weeks later.
    if deferred:
        print(f"  [warn] book is full at {MAX_OPEN_POSITIONS} positions - "
              f"{len(deferred)} tradeable signal(s) turned away today: "
              + ", ".join(deferred[:10])
              + (f" (+{len(deferred) - 10} more)" if len(deferred) > 10 else ""))
        print("  [warn] these passed every filter and were rejected only for "
              "lack of a slot. Positions here leave almost exclusively via the "
              "15% stop, so this will recur until the holding period changes.")

    # Every ticker has now had its turn, and anything that did succeed is
    # saved above - so failing here still lets the good entries stand, while
    # making sure a real broker error can't pass silently as a green run.
    if order_errors:
        raise RuntimeError(
            f"{len(order_errors)} order(s) failed: " + "; ".join(order_errors)
        )
    return results


# ---------------------------------------------------------------------------
# EXITS: flat stop -> trailing stop after +15% -> 90-day time stop
# ---------------------------------------------------------------------------

def ensure_stop_order(ticker, qty, stop_price, existing_order_id):
    """Places a fresh stop-sell order, canceling any previous one for this
    ticker first. Alpaca doesn't let us just edit a stop order's price down
    through PATCH in every state, so cancel+recreate is the reliable path."""
    if existing_order_id:
        try:
            _delete(TRADING_BASE, f"/v2/orders/{existing_order_id}")
        except RuntimeError:
            pass  # already filled/canceled - fine

    body = {
        "symbol": ticker,
        "qty": str(qty),
        "side": "sell",
        "type": "stop",
        "stop_price": str(stop_price),
        "time_in_force": "gtc",
    }
    try:
        return _post(TRADING_BASE, "/v2/orders", body)["id"]
    except RuntimeError as e:
        msg = str(e)
        if "insufficient qty available" not in msg:
            raise

        # The shares are already reserved by a stop order this state file
        # doesn't know about - a previous run placed one and didn't record
        # the id, or recorded a stale one. The position is protected either
        # way, so adopt the order Alpaca is pointing at instead of failing.
        # Left unhandled this took down the whole manage pass, and with it
        # every later step in the daily job.
        found = re.search(r'"related_orders"\s*:\s*\[\s*"([^"]+)"', msg)
        if found:
            print(f"  [info] {ticker}: a stop order already holds these shares; "
                  f"adopting {found.group(1)} rather than placing a duplicate.")
            return found.group(1)

        # No id to adopt, but the shares are still held by something. Look
        # the open stop up directly before giving up.
        try:
            for o in _get(TRADING_BASE, "/v2/orders", {"status": "open", "symbols": ticker}):
                if o.get("side") == "sell" and o.get("type") in ("stop", "stop_limit"):
                    print(f"  [info] {ticker}: adopting existing open stop {o['id']}.")
                    return o["id"]
        except RuntimeError:
            pass
        raise


def order_status(order_id):
    """Returns an order's current status string, or None if it can't be found."""
    try:
        return _get(TRADING_BASE, f"/v2/orders/{order_id}").get("status")
    except RuntimeError:
        return None


def order_detail(order_id):
    """Full order record, or None. Used to recover what a filled stop
    actually sold at, so an exit can be logged with a real price."""
    if not order_id:
        return None
    try:
        return _get(TRADING_BASE, f"/v2/orders/{order_id}")
    except RuntimeError:
        return None


STILL_PENDING_STATUSES = {"new", "accepted", "pending_new", "partially_filled", "held"}


def manage_exits():
    state = load_state()
    positions = {p["symbol"]: p for p in get_positions()}
    today = datetime.now(timezone.utc).date()
    changed = False

    # Open at the broker but not in the state file: nothing below will trail or
    # time-stop these, so name them in the log instead of skipping them silently.
    untracked = sorted(set(positions) - set(state))
    if untracked:
        print(f"  [warn] {len(untracked)} open position(s) missing from the state "
              f"file, so not managed: {', '.join(untracked)}")

    manage_errors = []
    for ticker, info in list(state.items()):
      # One ticker's broker error must not abort the pass and leave every
      # later position unmanaged - or, as happened on 10 October, take down
      # the whole daily job with it. Record it, carry on, fail at the end.
      try:
        position = positions.get(ticker)
        if position is None:
            # No open position - but that's ALSO what a same-day entry looks
            # like before the market has had a chance to fill it (e.g. the
            # job ran while markets were closed). Only treat this as "closed"
            # if we can confirm the original buy order isn't still pending.
            buy_id = info.get("buy_order_id")
            if buy_id and order_status(buy_id) in STILL_PENDING_STATUSES:
                continue  # entry order hasn't filled yet - leave state alone

            # The position is genuinely gone, which for this strategy almost
            # always means the stop order filled. That is a real exit and has
            # to reach the trade log: dropping it silently is why the public
            # activity feed only ever showed entries, and why realised P&L
            # couldn't be reconstructed from trades.md at all.
            stop_order = order_detail(info.get("stop_order_id"))
            exit_price = None
            if stop_order and stop_order.get("filled_avg_price"):
                try:
                    exit_price = float(stop_order["filled_avg_price"])
                except (TypeError, ValueError):
                    exit_price = None

            entry_price = info.get("entry_price")
            qty = info.get("qty")
            if exit_price is not None and entry_price:
                gain_pct = (exit_price - entry_price) / entry_price
                event = f"EXIT - stop filled at ${exit_price:,.2f} ({gain_pct:+.1%})"
            else:
                # Closed by something we can't price from here (a manual
                # close, or an order Alpaca no longer returns). Still worth a
                # row - an exit with an unknown price beats no record of it.
                event = "EXIT - position closed"

            append_trade_log({
                "date": today.isoformat(), "ticker": ticker,
                "insider": info.get("insider", ""),
                "entry": f"${entry_price:,.2f}" if entry_price else "",
                "size": f"{qty} sh" if qty else "",
                "stop": f"${exit_price:,.2f}" if exit_price is not None else "",
                "event": event,
                "filing_url": info.get("filing_url", ""),
            })
            del state[ticker]
            changed = True
            continue

        entry_price = info["entry_price"]
        current_price = float(position["current_price"])
        qty = int(float(position["qty"]))
        gain_pct = (current_price - entry_price) / entry_price

        # --- time stop: flat after 90 days closes regardless of mode ---
        entry_date = datetime.strptime(info["entry_date"], "%Y-%m-%d").date()
        age_days = (today - entry_date).days
        if age_days >= TIME_STOP_DAYS and -TIME_STOP_BAND <= gain_pct <= TIME_STOP_BAND:
            if info.get("stop_order_id"):
                try:
                    _delete(TRADING_BASE, f"/v2/orders/{info['stop_order_id']}")
                except RuntimeError:
                    pass
            _delete(TRADING_BASE, f"/v2/positions/{ticker}")
            append_trade_log({
                "date": today.isoformat(), "ticker": ticker, "insider": info["insider"],
                "event": f"TIME STOP - flat after {age_days}d ({gain_pct:+.1%})",
                "filing_url": info["filing_url"],
            })
            del state[ticker]
            changed = True
            continue

        # --- first-ever stop placement (buy order has since filled) ---
        if info.get("stop_order_id") is None:
            info["stop_order_id"] = ensure_stop_order(ticker, qty, info["stop_price"], None)
            changed = True

        # --- trailing logic: once +15%, track high-water mark, floor only rises ---
        if gain_pct >= TRAIL_TRIGGER_PCT or info["mode"] == "trailing":
            new_high = max(info["high_water_mark"], current_price)
            new_stop = round(new_high * (1 - TRAIL_PCT), 2)
            if info["mode"] != "trailing" or new_high > info["high_water_mark"] or new_stop > info["stop_price"]:
                info["mode"] = "trailing"
                info["high_water_mark"] = new_high
                if new_stop > info["stop_price"]:
                    info["stop_order_id"] = ensure_stop_order(ticker, qty, new_stop, info["stop_order_id"])
                    info["stop_price"] = new_stop
                changed = True

        state[ticker] = info

      except RuntimeError as e:
        print(f"[error] {ticker}: {e}")
        manage_errors.append(f"{ticker}: {e}")

    if changed:
        save_state(state)
    if manage_errors:
        # Saved above, so everything that did work is persisted before this.
        raise RuntimeError(f"{len(manage_errors)} position(s) failed to manage: "
                           + "; ".join(manage_errors))
    return state


# ---------------------------------------------------------------------------
# WEEKLY SUMMARY (run on Fridays)
# ---------------------------------------------------------------------------

def weekly_summary():
    state = load_state()
    positions = {p["symbol"]: p for p in get_positions()}
    account = get_account()

    lines = [f"# ZycaAlgo Weekly Summary - {datetime.now().strftime('%Y-%m-%d')}\n"]
    lines.append(f"Equity: ${float(account['equity']):,.2f} | Open positions: {len(positions)}\n")

    if not positions:
        lines.append("No open positions.\n")
    else:
        lines.append("| Ticker | Insider | Entry | Current | Return | Mode |")
        lines.append("|---|---|---:|---:|---:|---|")
        for ticker, p in positions.items():
            # A position can be open at Alpaca but missing from the state file
            # (a run that bought it and then failed before committing). Use the
            # broker's own average entry price for it: this report crashing on
            # such a row is what stopped two Fridays of data being saved.
            info = state.get(ticker, {})
            entry = info.get("entry_price") or float(p.get("avg_entry_price") or 0) or None
            current = float(p["current_price"])
            entry_str = f"${entry:,.2f}" if entry else "n/a"
            ret_str = f"{(current - entry) / entry:+.1%}" if entry else "n/a"
            mode = info.get("mode", "n/a") if ticker in state else "untracked"
            lines.append(
                f"| {ticker} | {info.get('insider', 'n/a')} | "
                f"{entry_str} | ${current:,.2f} | {ret_str} | {mode} |"
            )

    # Win rate / avg return / by-insider performance come from closed trades
    # logged in trades.md (EXIT/STOP/TIME STOP rows) - left as a manual read
    # of that file for now since it's a small, human-scale log.
    lines.append("\nFor closed-trade win rate and per-insider performance, see trades.md.")

    print("\n".join(lines))
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "manage"
    if cmd == "enter":
        signals_path = sys.argv[2] if len(sys.argv) > 2 else os.path.join(DATA_DIR, "latest.json")
        print(json.dumps(enter_new_signals(signals_path), indent=2))
    elif cmd == "manage":
        print(json.dumps(manage_exits(), indent=2, default=str))
    elif cmd == "summary":
        weekly_summary()
    else:
        print(f"Unknown command: {cmd}. Use enter | manage | summary.")
        sys.exit(1)
