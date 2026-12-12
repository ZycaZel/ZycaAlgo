"""ZycaAlgo data for the terminal: the insider-buy scanner's latest results and the paper account.

The daily GitHub Actions job commits these files to the ZycaAlgo repo, so they are read from
GitHub first (always the latest run, no `git pull` needed) and fall back to the local copy in
the repo's data/ folder (works offline). Set ZYCAALGO_DATA to point at another data folder.
"""
from __future__ import annotations

import json
import os
import urllib.request
from pathlib import Path

import pandas as pd

from .data import DataError

RAW = "https://raw.githubusercontent.com/ZycaZel/ZycaAlgo/main/data/{name}"


def local_dir() -> Path:
    env = os.environ.get("ZYCAALGO_DATA")
    return Path(env) if env else Path(__file__).resolve().parents[2] / "data"


def load(name: str, remote: bool = True) -> tuple[object, str]:
    """Return (parsed JSON, where it came from)."""
    if remote:
        try:
            with urllib.request.urlopen(RAW.format(name=name), timeout=6) as r:
                return json.loads(r.read().decode("utf-8")), "GitHub"
        except Exception:  # noqa: BLE001 - fall back to the local copy
            pass
    path = local_dir() / name
    try:
        return json.loads(path.read_text(encoding="utf-8")), "local data/"
    except Exception as e:  # noqa: BLE001
        raise DataError(f"ZycaAlgo {name}: not on GitHub and no local copy at {path} ({e})") from e


def insider_buys(remote: bool = True) -> tuple[str, pd.DataFrame, dict, str]:
    """Latest scan: (scan date, qualifying buys, cluster tickers, source)."""
    d, src = load("latest.json", remote)
    buys = pd.DataFrame(d.get("qualifying_buys") or [])
    if not buys.empty and "total" in buys.columns:
        buys = buys.sort_values("total", ascending=False)
    return str(d.get("date", "")), buys, d.get("cluster_tickers") or {}, src


def positions(remote: bool = True) -> tuple[pd.DataFrame, str]:
    """Open paper positions from positions_state.json (one row per ticker)."""
    d, src = load("positions_state.json", remote)
    rows = [{"ticker": t, **v} for t, v in (d or {}).items() if isinstance(v, dict)]
    df = pd.DataFrame(rows)
    if not df.empty and "entry_date" in df.columns:
        df = df.sort_values("entry_date", ascending=False)
    return df, src
