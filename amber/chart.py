"""Pure-text chart renderers (Rich Text) — no plotting library needed."""
from __future__ import annotations

import math

import numpy as np
import pandas as pd
from rich.text import Text

AMBER = "#ffb000"
AMBER_DIM = "#8a5f00"
GRID = "#2a1d00"
UP = "#00d75f"
DOWN = "#ff3b3b"
MA_FAST = "#00afff"
MA_SLOW = "#ff5fd7"
WHITE = "#e8e8e8"


def fmt_price(p: float) -> str:
    if p is None or not math.isfinite(p):
        return "-"
    a = abs(p)
    if a >= 10_000:
        return f"{p:,.0f}"
    if a >= 100:
        return f"{p:,.2f}"
    if a >= 1:
        return f"{p:.3f}"
    return f"{p:.5f}"


def _nice_ticks(lo: float, hi: float, n: int) -> list[float]:
    span = hi - lo
    if span <= 0 or n < 1:
        return [lo]
    raw = span / n
    mag = 10 ** math.floor(math.log10(raw))
    step = next(m * mag for m in (1, 2, 2.5, 5, 10) if m * mag >= raw)
    first = math.ceil(lo / step) * step
    return [first + i * step for i in range(int((hi - first) / step) + 1)]


def candles(df: pd.DataFrame, width: int, height: int, symbol: str, mode: str = "") -> Text:
    """Daily candlesticks + SMA50 + SMA200 + volume strip, right-hand price axis."""
    out = Text(no_wrap=True, overflow="crop")
    if df is None or df.empty or width < 30 or height < 8:
        return Text("waiting for data…", style=AMBER_DIM)

    c = df["close"]
    ma50 = c.rolling(50).mean()
    ma200 = c.rolling(200).mean()
    axis_w = 11
    plot_w = width - axis_w
    vol_h = 3 if height >= 18 else (2 if height >= 13 else 0)
    plot_h = height - 2 - vol_h - (1 if vol_h else 0)

    view = df.iloc[-plot_w:]
    m50 = ma50.loc[view.index]
    m200 = ma200.loc[view.index]
    n = len(view)
    lo = np.nanmin([view["low"].min(), m50.min(), m200.min()])
    hi = np.nanmax([view["high"].max(), m50.max(), m200.max()])
    pad = (hi - lo) * 0.04 or hi * 0.01
    lo, hi = lo - pad, hi + pad
    sub = plot_h * 2  # half-block vertical resolution

    def sy(p: float) -> int:  # sub-row index, 0 = top
        return int(round((hi - p) / (hi - lo) * (sub - 1)))

    def ry(p: float) -> int:
        return min(plot_h - 1, max(0, sy(p) // 2))

    grid: list[list[tuple[str, str]]] = [[(" ", "")] * plot_w for _ in range(plot_h)]

    # horizontal grid lines at axis ticks
    ticks = _nice_ticks(lo, hi, max(2, plot_h // 4))
    for t in ticks:
        r = ry(t)
        grid[r] = [("╌", GRID)] * plot_w

    # moving averages (behind candles): braille dots = 2x4 sub-cell resolution, smooth thin lines
    masks: dict[tuple[int, int], int] = {}
    mcolor: dict[tuple[int, int], str] = {}
    ph4 = plot_h * 4
    for series, color in ((m200, MA_SLOW), (m50, MA_FAST)):
        v = series.values.astype(float)
        prev_y = None
        for i in range(n):
            for half in (0, 1):
                val = v[i] if half == 0 or i + 1 >= n else (v[i] + v[i + 1]) / 2
                if not np.isfinite(val):
                    prev_y = None
                    continue
                y = int(round((hi - val) / (hi - lo) * (ph4 - 1)))
                ys = range(min(prev_y, y), max(prev_y, y) + 1) if prev_y is not None else (y,)
                for yy in ys:
                    key = (yy // 4, i)
                    if 0 <= key[0] < plot_h:
                        masks[key] = masks.get(key, 0) | _BRAILLE[yy % 4][half]
                        mcolor[key] = color
                prev_y = y
    for (r, i), m in masks.items():
        grid[r][i] = (chr(0x2800 + m), mcolor[(r, i)])

    o, h, l, cl = (view[k].values for k in ("open", "high", "low", "close"))
    for i in range(n):
        color = UP if cl[i] >= o[i] else DOWN
        wt, wb = sy(h[i]), sy(l[i])
        bt, bb = sy(max(o[i], cl[i])), sy(min(o[i], cl[i]))
        for r in range(wt // 2, min(plot_h - 1, wb // 2) + 1):
            top, bot = 2 * r, 2 * r + 1
            b_top, b_bot = bt <= top <= bb, bt <= bot <= bb
            w_top, w_bot = wt <= top <= wb, wt <= bot <= wb
            if b_top and b_bot:
                ch = "█"
            elif b_top:
                ch = "▀"
            elif b_bot:
                ch = "▄"
            elif w_top and w_bot:
                ch = "│"
            elif w_top:
                ch = "╵"
            elif w_bot:
                ch = "╷"
            else:
                continue
            grid[r][i] = (ch, color)

    # ---- header
    last, prev = cl[-1], (cl[-2] if n > 1 else cl[-1])
    chg = last - prev
    pct = chg / prev * 100 if prev else 0
    col = UP if chg >= 0 else DOWN
    out.append(f" {symbol.upper()} ", style=f"bold black on {AMBER}")
    out.append(f"  {fmt_price(last)} ", style=f"bold {WHITE}")
    out.append(f"{chg:+,.2f} {pct:+.2f}%", style=f"bold {col}")
    out.append("   ─ ", style=MA_FAST)
    out.append(f"SMA50 {fmt_price(m50.iloc[-1])}", style=MA_FAST)
    out.append("   ─ ", style=MA_SLOW)
    out.append(f"SMA200 {fmt_price(m200.iloc[-1])}", style=MA_SLOW)
    out.append(f"   DAILY  {view.index[0]:%d %b %y} → {view.index[-1]:%d %b %y}", style=AMBER_DIM)
    if mode:
        out.append(f"  {mode}", style=f"bold {DOWN}")
    out.append("\n")

    # ---- plot rows with right axis
    tick_rows = {ry(t): t for t in ticks}
    last_row = ry(last)
    for r in range(plot_h):
        for ch, st in grid[r]:
            out.append(ch, style=st or None)
        if r == last_row:
            out.append(f"◀{fmt_price(last):>9} ", style=f"bold black on {col}")
        elif r in tick_rows and abs(r - last_row) > 0:
            out.append(f" {fmt_price(tick_rows[r]):>9} ", style=AMBER_DIM)
        else:
            out.append(" " * axis_w)
        out.append("\n")

    # ---- volume strip
    if vol_h:
        out.append("─" * plot_w + " VOLUME    \n", style=GRID)
        v = view["volume"].fillna(0).values
        vmax = v.max() or 1
        blocks = " ▁▂▃▄▅▆▇█"
        eighths = (v / vmax * vol_h * 8).astype(int)
        for r in range(vol_h):
            floor = (vol_h - 1 - r) * 8
            for i in range(n):
                e = int(min(8, max(0, eighths[i] - floor)))
                out.append(blocks[e], style=(UP if cl[i] >= o[i] else DOWN) + " dim")
            out.append((f" {_human(vmax):>9} " if r == 0 else " " * axis_w) + "\n", style=AMBER_DIM)

    # ---- date axis
    axis = [" "] * plot_w
    last_lab = -99
    prev_m = None
    for i, d in enumerate(view.index):
        key = (d.year, d.month)
        if prev_m is not None and key != prev_m and i - last_lab >= 8 and i + 6 <= plot_w:
            lab = f"{d:%b%y}" if d.month == 1 or last_lab < 0 else f"{d:%b}"
            axis[i] = "╵"
            for j, chh in enumerate(lab):
                if i + 1 + j < plot_w:
                    axis[i + 1 + j] = chh
            last_lab = i
        prev_m = key
    out.append("".join(axis), style=AMBER_DIM)
    return out


def _human(x: float) -> str:
    for unit in ("", "K", "M", "B", "T"):
        if abs(x) < 1000:
            return f"{x:.0f}{unit}" if unit == "" else f"{x:.1f}{unit}"
        x /= 1000
    return f"{x:.1f}P"


# --------------------------------------------------------------------------- braille lines
_BRAILLE = [[0x01, 0x08], [0x02, 0x10], [0x04, 0x20], [0x40, 0x80]]


def lines(series: list[tuple[pd.Series, str, str]], width: int, height: int,
          split: pd.Timestamp | None = None, log: bool = True) -> Text:
    """Braille line chart. series = [(values, color, label)], all on the same index."""
    if not series or width < 20 or height < 3:
        return Text("")
    axis_w = 9
    w, h = width - axis_w, height
    pw, ph = w * 2, h * 4
    idx = series[0][0].index
    tf = (lambda v: np.log(np.maximum(v, 1e-9))) if log else (lambda v: v)
    vals = [tf(s.reindex(idx).astype(float).values) for s, _, _ in series]
    lo = np.nanmin([np.nanmin(v) for v in vals])
    hi = np.nanmax([np.nanmax(v) for v in vals])
    if hi - lo < 1e-12:
        hi = lo + 1
    cells = [[0] * w for _ in range(h)]
    colors: list[list[str | None]] = [[None] * w for _ in range(h)]

    def plot(px: int, py: int, color: str) -> None:
        cx, cy = px // 2, py // 4
        if 0 <= cx < w and 0 <= cy < h:
            cells[cy][cx] |= _BRAILLE[py % 4][px % 2]
            colors[cy][cx] = color

    xs = np.linspace(0, pw - 1, len(idx)).astype(int)
    for v, (_, color, _) in zip(vals, series):
        ys = ((hi - v) / (hi - lo) * (ph - 1))
        prev = None
        for x, y in zip(xs, ys):
            if not np.isfinite(y):
                prev = None
                continue
            y = int(round(y))
            if prev is not None:
                y0 = prev[1]
                for yy in range(min(y0, y), max(y0, y) + 1):
                    plot(x, yy, color)
            plot(x, y, color)
            prev = (x, y)

    split_col = None
    if split is not None and len(idx) > 1:
        pos = idx.searchsorted(split)
        split_col = int(xs[min(pos, len(xs) - 1)]) // 2

    inv = (lambda v: math.exp(v)) if log else (lambda v: v)
    out = Text(no_wrap=True, overflow="crop")
    for r in range(h):
        for cx in range(w):
            b = cells[r][cx]
            if b:
                out.append(chr(0x2800 + b), style=colors[r][cx])
            elif cx == split_col:
                out.append("┊", style=AMBER_DIM)
            else:
                out.append(" ")
        if r in (0, h // 2, h - 1):
            v = inv(hi - (hi - lo) * r / max(h - 1, 1))
            out.append(f" {_human(v):>7} ", style=AMBER_DIM)
        out.append("\n" if r < h - 1 else "")
    return out
