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

    # ---- header (one line, cropped to width)
    last, prev = cl[-1], (cl[-2] if n > 1 else cl[-1])
    chg = last - prev
    pct = chg / prev * 100 if prev else 0
    col = UP if chg >= 0 else DOWN
    hdr = Text(no_wrap=True, overflow="crop")
    hdr.append(f"{symbol.upper()} ", style=f"bold {AMBER}")
    hdr.append(f" {fmt_price(last)} ", style=f"bold {WHITE}")
    hdr.append(f" {chg:+,.2f}  {pct:+.2f}%", style=f"bold {col}")
    if mode:
        hdr.append(f"  {mode}", style=f"bold {DOWN}")
    hdr.append("   ─ ", style=MA_FAST)
    hdr.append(f"SMA50 {fmt_price(m50.iloc[-1])}", style=MA_FAST)
    hdr.append("   ─ ", style=MA_SLOW)
    hdr.append(f"SMA200 {fmt_price(m200.iloc[-1])}", style=MA_SLOW)
    hdr.append(f"   {view.index[0]:%d %b %y} → {view.index[-1]:%d %b %y}", style=AMBER_DIM)
    hdr.truncate(width)
    out.append_text(hdr)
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


# --------------------------------------------------------------------------- sparkline
def spark(values, width: int, color: str) -> Text:
    """One-row braille sparkline (4 vertical dots per cell, 2 points per cell)."""
    v = np.asarray([x for x in values if x is not None and np.isfinite(x)], dtype=float)
    out = Text(no_wrap=True)
    if len(v) < 2 or width < 2:
        return out
    xs = np.linspace(0, len(v) - 1, width * 2)
    v = np.interp(xs, np.arange(len(v)), v)
    lo, hi = v.min(), v.max()
    ys = np.zeros(len(v), dtype=int) if hi - lo < 1e-12 else np.round((hi - v) / (hi - lo) * 3).astype(int)
    cells = [0] * width
    for i, y in enumerate(ys):
        cx, half = i // 2, i % 2
        prev = ys[i - 1] if i else y
        for yy in range(min(prev, y), max(prev, y) + 1):
            cells[cx] |= _BRAILLE[yy][half]
    out.append("".join(chr(0x2800 + c) for c in cells), style=color)
    return out


# --------------------------------------------------------------------------- intraday area
def _blend(c1: str, c2: str, t: float) -> str:
    a = [int(c1[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(c2[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x + (y - x) * t):02x}" for x, y in zip(a, b))


def area(df: pd.DataFrame, width: int, height: int, symbol: str, mode: str = "") -> Text:
    """Intraday line with gradient fill, dotted VWAP, volume bars, time axis."""
    if df is None or df.empty or width < 30 or height < 8:
        return Text("waiting for data…", style=AMBER_DIM)
    axis_w = 10
    plot_w = width - axis_w
    vol_h = 3 if height >= 16 else 2
    plot_h = height - 2 - vol_h
    tp = (df["high"] + df["low"] + df["close"]) / 3
    vwap = (tp * df["volume"]).cumsum() / df["volume"].cumsum().replace(0, np.nan)

    # resample bars into plot columns (last close per column)
    n = len(df)
    cols = min(plot_w, n)
    edges = np.linspace(0, n, cols + 1).astype(int)
    close = np.array([df["close"].values[edges[i + 1] - 1] for i in range(cols)])
    vw = np.array([vwap.values[edges[i + 1] - 1] for i in range(cols)])
    vol = np.array([df["volume"].values[edges[i]:edges[i + 1]].sum() for i in range(cols)])
    up = np.array([df["close"].values[edges[i + 1] - 1] >= df["open"].values[edges[i]] for i in range(cols)])
    lo = np.nanmin([close.min(), np.nanmin(vw)])
    hi = np.nanmax([close.max(), np.nanmax(vw)])
    pad = (hi - lo) * 0.08 or hi * 0.002
    lo, hi = lo - pad, hi + pad
    sub = plot_h * 2

    def sy(p):
        return int(round((hi - p) / (hi - lo) * (sub - 1)))

    line_c, fill_top, fill_bot = "#ffa31a", "#3d2300", "#0a0500"
    grid: list[list[tuple[str, str]]] = [[(" ", "")] * plot_w for _ in range(plot_h)]
    ticks = _nice_ticks(lo, hi, max(2, plot_h // 4))
    for t in ticks:
        r = min(plot_h - 1, max(0, sy(t) // 2))
        grid[r] = [("╌", GRID)] * plot_w
    ph4 = plot_h * 4

    def y4(p):
        return min(ph4 - 1, max(0, int(round((hi - p) / (hi - lo) * (ph4 - 1)))))

    # gradient fill under the line (cells fully below the line's cell)
    line_rows = [y4(c) // 4 for c in close]
    for i in range(cols):
        r0 = line_rows[i]
        for r in range(r0 + 1, plot_h):
            t = (r - r0) / max(1, plot_h - r0)
            grid[r][i] = (" ", "on " + _blend(fill_top, fill_bot, t))
    # thin braille line (2 sub-columns per bar, vertically connected) + dotted VWAP
    masks: dict[tuple[int, int], int] = {}
    owner: dict[tuple[int, int], str] = {}
    pts = []
    for i in range(cols):
        nxt = close[i + 1] if i + 1 < cols else close[i]
        pts += [(i, 0, y4(close[i])), (i, 1, y4((close[i] + nxt) / 2))]
    prev = None
    for i, half, y in pts:
        ys = range(min(prev, y), max(prev, y) + 1) if prev is not None else (y,)
        for yy in ys:
            key = (yy // 4, i)
            masks[key] = masks.get(key, 0) | _BRAILLE[yy % 4][half]
            owner[key] = line_c
        prev = y
    for i in range(0, cols, 2):
        if np.isfinite(vw[i]):
            yy = y4(vw[i])
            key = (yy // 4, i)
            if key not in owner:
                masks[key] = masks.get(key, 0) | _BRAILLE[yy % 4][0]
                owner[key] = "#a8a8a8"
    for (r, i), m in masks.items():
        bg = "on " + _blend(fill_top, fill_bot, 0) if owner[(r, i)] == line_c else (
            grid[r][i][1] if grid[r][i][1].startswith("on ") else "")
        grid[r][i] = (chr(0x2800 + m), f"bold {owner[(r, i)]} {bg}".strip())

    last = close[-1]
    first = df["open"].values[0]
    chg = last - first
    pct = chg / first * 100 if first else 0
    col = UP if chg >= 0 else DOWN
    out = Text(no_wrap=True, overflow="crop")
    out.append(f"{symbol.upper()} ", style=f"bold {AMBER}")
    out.append(f" {fmt_price(last)}", style=f"bold {WHITE}")
    out.append(f"   {chg:+,.2f}  {pct:+.2f}%", style=f"bold {col}")
    out.append(f"     H {fmt_price(df['high'].max())}  L {fmt_price(df['low'].min())}  "
               f"VWAP {fmt_price(vwap.iloc[-1])}", style=AMBER_DIM)
    if mode:
        out.append(f"   {mode}", style=f"bold {DOWN}")
    out.append("\n")
    tick_rows = {min(plot_h - 1, max(0, sy(t) // 2)): t for t in ticks}
    last_row = min(plot_h - 1, max(0, sy(last) // 2))
    for r in range(plot_h):
        for ch, st in grid[r]:
            out.append(ch, style=st or None)
        if r == last_row:
            out.append(f" {fmt_price(last):>8} ", style=f"bold black on {col}")
        elif r in tick_rows:
            out.append(f" {fmt_price(tick_rows[r]):>8} ", style=AMBER_DIM)
        else:
            out.append(" " * axis_w)
        out.append("\n")
    vmax = vol.max() or 1
    blocks = " ▁▂▃▄▅▆▇█"
    eighths = (vol / vmax * vol_h * 8).astype(int)
    for r in range(vol_h):
        floor = (vol_h - 1 - r) * 8
        for i in range(cols):
            e = int(min(8, max(0, eighths[i] - floor)))
            out.append(blocks[e], style="#1f9d55" if up[i] else "#b33030")
        out.append(" " * (plot_w - cols) + (f" {_human(vmax):>8} " if r == 0 else " " * axis_w) + "\n",
                   style=AMBER_DIM)
    axis = [" "] * plot_w
    last_lab = -99
    times = [df.index[edges[i]] for i in range(cols)]
    for i, t in enumerate(times):
        if i - last_lab >= 9 and i + 5 <= plot_w and (i == 0 or t.minute in (0, 30) and times[i - 1].minute != t.minute):
            for j, chh in enumerate(f"{t:%H:%M}"):
                axis[i + j] = chh
            last_lab = i
    out.append("".join(axis), style=AMBER_DIM)
    return out


# --------------------------------------------------------------------------- yield curve
def curve(df: pd.DataFrame, width: int, height: int) -> Text:
    """Treasury curve: today (amber line) vs one month ago (grey dots) + key spreads."""
    if df is None or df.empty or width < 24 or height < 6:
        return Text("waiting for data…", style=AMBER_DIM)
    axis_w = 6
    stats_h = 3
    w, h = width - axis_w, height - 1 - stats_h
    if h < 3:
        h, stats_h = height - 1, 0
    pw, ph = w * 2, h * 4
    now, ago = df["now"].values.astype(float), df["ago"].values.astype(float)
    lo = np.nanmin([np.nanmin(now), np.nanmin(ago)])
    hi = np.nanmax([np.nanmax(now), np.nanmax(ago)])
    pad = (hi - lo) * 0.12 or 0.1
    lo, hi = lo - pad, hi + pad
    xs = np.linspace(1, pw - 2, len(df)).astype(int)
    cells = [[0] * w for _ in range(h)]
    colors: list[list[str | None]] = [[None] * w for _ in range(h)]

    def plot(px, py, color):
        cx, cy = px // 2, py // 4
        if 0 <= cx < w and 0 <= cy < h:
            cells[cy][cx] |= _BRAILLE[py % 4][px % 2]
            colors[cy][cx] = color

    def ypix(v):
        return int(round((hi - v) / (hi - lo) * (ph - 1)))

    for vals, color, dotted in ((ago, "#7a7a7a", True), (now, "#ffa31a", False)):
        pts = [(x, ypix(v)) for x, v in zip(xs, vals) if np.isfinite(v)]
        for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
            steps = max(abs(x1 - x0), abs(y1 - y0), 1)
            for s in range(steps + 1):
                if dotted and s % 3:
                    continue
                plot(round(x0 + (x1 - x0) * s / steps), round(y0 + (y1 - y0) * s / steps), color)
        if not dotted:
            for x, y in pts:  # markers
                for dx in (0, 1):
                    for dy in (-1, 0, 1):
                        plot(x + dx, y + dy, color)
    out = Text(no_wrap=True, overflow="crop")
    d = df.attrs.get("date")
    out.append("— today ", style="#ffa31a")
    out.append("··· 1M ago", style="#7a7a7a")
    if d is not None:
        out.append(f"   as of {pd.Timestamp(d):%d %b}", style=AMBER_DIM)
    out.append("\n")
    for r in range(h):
        for cx in range(w):
            b = cells[r][cx]
            out.append(chr(0x2800 + b) if b else " ", style=colors[r][cx])
        if r in (0, h // 2, h - 1):
            out.append(f" {hi - (hi - lo) * r / max(h - 1, 1):>4.2f}%", style=AMBER_DIM)
        out.append("\n")
    if stats_h:
        lab = [" "] * w
        for x, t in zip(xs, df.index):
            cx = min(max(0, x // 2 - len(t) // 2), w - len(t))
            for j, ch in enumerate(t):
                if cx + j < w and lab[cx + j] == " ":
                    lab[cx + j] = ch
        out.append("".join(lab) + "\n", style=AMBER_DIM)
        g = df["now"]
        ga = df["ago"]

        def bp(a, b):
            return (g.get(a, np.nan) - g.get(b, np.nan)) * 100

        def dbp(k):
            return (g.get(k, np.nan) - ga.get(k, np.nan)) * 100
        items = [("2Y", f"{g.get('2Y', np.nan):.3f}%", dbp("2Y")), ("10Y", f"{g.get('10Y', np.nan):.3f}%", dbp("10Y")),
                 ("2s10s", f"{bp('10Y', '2Y'):.1f}bp", None), ("5Y", f"{g.get('5Y', np.nan):.3f}%", dbp("5Y")),
                 ("30Y", f"{g.get('30Y', np.nan):.3f}%", dbp("30Y")), ("5s30s", f"{bp('30Y', '5Y'):.1f}bp", None)]
        colw = max(10, width // 3)
        for row in (items[:3], items[3:]):
            for name, val, ch in row:
                cell = Text()
                cell.append(f"{name} ", style=AMBER)
                cell.append(val, style=WHITE)
                if ch is not None and np.isfinite(ch):
                    cell.append(f" {ch:+.0f}", style=UP if ch < 0 else DOWN)
                cell.truncate(colw - 1, pad=True)
                out.append_text(cell)
                out.append(" ")
            out.append("\n")
    out.rstrip()
    return out


# --------------------------------------------------------------------------- treemap
def _squarify(values: list[float], x: float, y: float, w: float, h: float) -> list[tuple[float, float, float, float]]:
    """Squarified treemap (Bruls et al.) — returns rects in input order (values sorted desc)."""
    rects: list[tuple[float, float, float, float]] = []
    vals = list(values)
    total = sum(vals)
    vals = [v * w * h / total for v in vals]

    def worst(row, side):
        s = sum(row)
        return max(max(side * side * r / (s * s), (s * s) / (side * side * r)) for r in row)

    while vals:
        side = min(w, h)
        row = [vals.pop(0)]
        while vals and worst(row + [vals[0]], side) <= worst(row, side):
            row.append(vals.pop(0))
        s = sum(row)
        if w >= h:  # lay row out vertically along the left edge
            cw = s / h
            yy = y
            for r in row:
                rects.append((x, yy, cw, r / cw))
                yy += r / cw
            x, w = x + cw, w - cw
        else:
            rh = s / w
            xx = x
            for r in row:
                rects.append((xx, y, r / rh, rh))
                xx += r / rh
            y, h = y + rh, h - rh
    return rects


def heat_color(pct: float) -> str:
    if pct is None or not np.isfinite(pct):
        return "#222222"
    t = min(1.0, abs(pct) / 2.5)
    return _blend("#202020", "#0f8a3c" if pct >= 0 else "#c42020", 0.25 + 0.75 * t)


def treemap(items: list[tuple[str, float, float]], width: int, height: int) -> Text:
    """items = [(label, weight, pct)] -> coloured treemap."""
    if not items or width < 10 or height < 4:
        return Text("")
    items = sorted(items, key=lambda t: -t[1])
    rects = _squarify([w for _, w, _ in items], 0, 0, width, height)
    grid: list[list[tuple[str, str]]] = [[(" ", "")] * width for _ in range(height)]
    for (label, _, pct), (x, y, w, h) in zip(items, rects):
        x0, y0 = int(round(x)), int(round(y))
        x1, y1 = int(round(x + w)), int(round(y + h))
        bg = heat_color(pct)
        for r in range(y0, min(y1, height)):
            for c in range(x0, min(x1, width)):
                edge = (c == x1 - 1 and x1 < width) or (r == y1 - 1 and y1 < height)
                grid[r][c] = (" ", "on #000000" if edge else f"on {bg}")
        inner_w = max(0, x1 - x0 - 2)
        lines_ = [(label, f"bold white on {bg}"),
                  (f"{pct:+.2f}%" if np.isfinite(pct) else "n/a", f"white on {bg}")]
        if y1 - y0 - 1 < 2:
            lines_ = [(f"{label} {pct:+.1f}%", f"bold white on {bg}")]
        for k, (txt, st) in enumerate(lines_):
            r = y0 + k
            if r >= min(y1 - 1 if y1 < height else y1, height) or inner_w <= 0:
                break
            for j, ch in enumerate(txt[:inner_w]):
                grid[r][x0 + 1 + j] = (ch, st)
    out = Text(no_wrap=True, overflow="crop")
    for r, row in enumerate(grid):
        for ch, st in row:
            out.append(ch, style=st or None)
        if r < height - 1:
            out.append("\n")
    return out
