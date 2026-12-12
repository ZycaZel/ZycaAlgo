"""AMBER terminal — Textual app (3x3 panel layout)."""
from __future__ import annotations

import datetime as dt
import math
import random
import time
from typing import Callable

import pandas as pd
from rich.console import Group
from rich.table import Table
from rich.text import Text
from textual import on, work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Container, Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.theme import Theme
from textual.widget import Widget
from rich.style import Style
from textual.widgets import ContentSwitcher, DataTable, Input, OptionList, RichLog, Static
from textual.widgets.option_list import Option

from . import backtest as bt
from . import chart
from .chart import AMBER, AMBER_DIM, DOWN, UP, WHITE, fmt_price
from .data import ACTIVE, MONITOR, SECTORS, TILES, DataError, DemoData, LiveData, is_crypto
from .symbols import local_search, lookup, resolve
from . import zyca

AMBER_THEME = Theme(
    name="amber", primary="#ffb000", secondary="#ff8c00", accent="#ffb000",
    foreground="#ffb000", background="#000000", surface="#000000", panel="#140e00",
    boost="#1a1200", warning="#ffd75f", error=DOWN, success=UP, dark=True,
)
GREEN_BG, RED_BG = "#0f3d22", "#4a1414"
MUTED = "#a07a3a"
LINK = "#6fa8ff"

SECURITY_VERBS = {"GP", "GIP", "BT", "CN", "FIL", "CF", "DES", "OMON", "OPT"}
GLOBAL_VERBS = {"WEI", "MON", "N", "TOP", "ECO", "FRED", "CB", "FED", "ECB", "IMF", "RATES", "GC",
                "HEAT", "DEV", "HELP", "H", "?", "Q", "QUIT", "EXIT", "VIEW", "SIMPLE", "FULL",
                "ZYCA", "INS", "SIG", "POS", "PORT"}
NOISE = {"US", "EQUITY", "<GO>", "GO", "CURNCY", "INDEX", "CRYPTO", "COMDTY"}

# F-key -> (label, panel id)
FKEYS = [("f1", "HELP", None), ("f2", "MON", "p-mon"), ("f3", "CHART", "p-chart"), ("f4", "NEWS", "p-news"),
         ("f5", "ECO", "p-rates"), ("f6", "OPT", "p-opt"), ("f7", "RATES", "p-rates"), ("f8", "HEAT", "p-heat"),
         ("f9", "DEV", "p-dev"), ("f10", "BT", "p-opt"), ("f11", "ZYCA", "p-news")]

HELP = """[b]SEARCH[/b]  type part of a ticker or a company name in the command line:
  [b]apple[/b] · [b]nvid[/b] · [b]kasikorn[/b] · [b]PTT[/b] · [b]bitcoin[/b] — suggestions drop down as you type
  ↓/↑ to pick, ENTER or TAB to load it (or click it). ENTER on a name like "apple" loads AAPL.
  Loading a stock updates the chart, time & sales, its news and its options together.

[b]COMMANDS[/b]  type, then ENTER (case-insensitive; "US EQUITY", "CRYPTO", "<GO>" are ignored)

  [b]NVDA GP[/b]             daily candles + 50 / 200-day averages (NVDA alone = GP)
  [b]NVDA GIP[/b]            intraday 1-minute chart with VWAP
  [b]NVDA BT[/b]             backtest SMA-cross rule vs buy & hold, 10y, 0.1% fees + slippage,
                        next-bar fills, params picked in-sample, scored on the last 30%
  [b]NVDA BT 50 200[/b]      backtest with fixed averages
  [b]NVDA OMON[/b]           options chain, nearest expiry
  [b]NVDA CN[/b]             company news          [b]NVDA FIL[/b]   SEC EDGAR filings
  [b]BTC-USD GP[/b]          crypto via Yahoo;  [b]BTC/USDT GP[/b] via Binance (ccxt)
  [b]GP GIP BT OMON CN FIL[/b] alone = apply to the loaded security

  [b]MON[/b] / WEI  refresh quotes     [b]N[/b] market news     [b]RATES[/b] Treasury curve
  [b]ECO[/b] [SERIES …] FRED macro (FRED_API_KEY)   [b]CB[/b] Fed · ECB · IMF   [b]HEAT[/b]  [b]DEV[/b]  [b]Q[/b] quit
  [b]ZYCA[/b]  ZycaAlgo's latest insider-buy signals     [b]POS[/b]  ZycaAlgo paper positions, live P&L
        (ENTER or click on a row charts that stock)
  [b]VIEW[/b]  switch between the simple 4-panel view and the full 9-panel view (or click it top-right)

[b]KEYS[/b]  click a tab in the top bar, or F2–F10, to maximize a panel (again or ESC to restore)
      in the browser F1/F3/F5/F6 are browser shortcuts (F5 reloads!) — click the tabs instead
      ↑/↓ command history
      ESC back to the command line · ENTER on a row: monitor/most-active → chart, news → open
"""


# ---------------------------------------------------------------------------- small widgets
class HelpScreen(ModalScreen):
    BINDINGS = [Binding("escape,f1,q", "dismiss", "close")]

    def compose(self) -> ComposeResult:
        with VerticalScroll(id="helpbox"):
            yield Static(HELP)


class Panel(Container):
    ALLOW_MAXIMIZE = True

    def __init__(self, title: str, sub: str = "", **kw) -> None:
        super().__init__(**kw)
        self.add_class("panel")
        self.set_title(title, sub)

    def set_title(self, title: str, sub: str = "") -> None:
        self.border_title = f"[b]{title}[/b]" + (f" [{MUTED}]· {sub}[/]" if sub else "")


class CommandLine(Input):
    BINDINGS = [Binding("up", "hist(-1)", show=False), Binding("down", "hist(1)", show=False),
                Binding("tab", "complete", show=False)]

    def __init__(self, **kw) -> None:
        super().__init__(**kw)
        self.history: list[str] = []
        self.pos = 0

    def remember(self, cmd: str) -> None:
        if cmd and (not self.history or self.history[-1] != cmd):
            self.history.append(cmd)
        self.pos = len(self.history)
        self.stale = True  # the executed command stays visible until you start typing

    async def _on_key(self, event) -> None:
        if getattr(self, "stale", False) and event.is_printable:
            self.value = ""
        if event.key not in ("enter",):
            self.stale = False
        await super()._on_key(event)

    def action_complete(self) -> None:
        self.app.suggest_accept()

    def action_hist(self, step: int) -> None:
        if self.app.suggest_move(step):
            return
        if not self.history:
            return
        self.pos = max(0, min(len(self.history), self.pos + step))
        self.value = self.history[self.pos] if self.pos < len(self.history) else ""
        self.cursor_position = len(self.value)


class Crawl(Static):
    """A one-line marquee (ticker tape / breaking news)."""

    def __init__(self, prefix: Text | None = None, **kw) -> None:
        super().__init__(**kw)
        self.prefix = prefix
        self._crawl = Text("")
        self.offset_ = 0

    def set_content(self, t: Text) -> None:
        self._crawl = t

    def step(self, n: int = 1) -> None:
        w = self.size.width
        L = len(self._crawl.plain)
        out = Text(no_wrap=True, overflow="crop")
        if self.prefix:
            out.append_text(self.prefix)
            w -= len(self.prefix.plain)
        if L and w > 0:
            self.offset_ = (self.offset_ + n) % L
            loop = self._crawl + self._crawl
            while len(loop.plain) < self.offset_ + w:
                loop = loop + self._crawl
            out.append_text(loop[self.offset_:self.offset_ + w])
        self.update(out)


class ChartView(Widget, can_focus=True):
    def __init__(self, **kw) -> None:
        super().__init__(**kw)
        self.df: pd.DataFrame | None = None
        self.symbol, self.kind, self.mode, self.message = "", "GP", "", "loading…"

    def show(self, symbol: str, df: pd.DataFrame, kind: str, mode: str) -> None:
        self.symbol, self.df, self.kind, self.mode, self.message = symbol, df, kind, mode, ""
        self.refresh()

    def note(self, msg: str) -> None:
        self.message = msg
        self.refresh()

    def render(self) -> Text:
        w, h = self.content_size
        if self.message or self.df is None:
            return Text(self.message or "", style=AMBER_DIM)
        if self.kind == "GIP":
            return chart.area(self.df, w, h, self.symbol, self.mode)
        return chart.candles(self.df, w, h, self.symbol, self.mode)


class Tiles(Widget):
    """FX · commodities · crypto tiles, 3 x 4."""

    def __init__(self, **kw) -> None:
        super().__init__(**kw)
        self.q: pd.DataFrame | None = None
        self.message = "loading…"

    def render(self) -> Text:
        w, h = self.content_size
        out = Text(no_wrap=True, overflow="crop")
        if self.q is None:
            return Text(self.message, style=AMBER_DIM)
        cols, rows = 3, 4
        tw = (w - (cols - 1)) // cols
        th = max(2, (h - (rows - 1)) // rows)
        for r in range(rows):
            block = [Text(no_wrap=True) for _ in range(th)]
            for c in range(cols):
                name, sym = TILES[r * cols + c]
                if sym in self.q.index:
                    x = self.q.loc[sym]
                    pct, last = x["pct"], x["last"]
                else:
                    pct, last = math.nan, math.nan
                up = pct >= 0 if math.isfinite(pct) else True
                bg = GREEN_BG if up else RED_BG
                pct_s = f"{pct:+.2f}%" if math.isfinite(pct) else "n/a"
                line1 = Text(f" {name}", style=f"bold {AMBER} on {bg}")
                line1.append(" " * max(1, tw - len(name) - len(pct_s) - 2), style=f"on {bg}")
                line1.append(pct_s + " ", style=f"{UP if up else DOWN} on {bg}")
                line2 = Text(f" {fmt_price(last)}".ljust(tw), style=f"bold {WHITE} on {bg}")
                lines_ = [line1, line2] + [Text(" " * tw, style=f"on {bg}")] * (th - 2)
                for k in range(th):
                    seg = lines_[k]
                    seg.truncate(tw, pad=True)
                    block[k].append_text(seg)
                    if c < cols - 1:
                        block[k].append(" ")
            for k, line in enumerate(block):
                out.append_text(line)
                out.append("\n")
            if r < rows - 1:
                out.append("\n")
        out.rstrip()
        return out


class Heatmap(Widget):
    def __init__(self, **kw) -> None:
        super().__init__(**kw)
        self.q: pd.DataFrame | None = None
        self.message = "loading…"

    def render(self) -> Text:
        w, h = self.content_size
        if self.q is None:
            return Text(self.message, style=AMBER_DIM)
        items = [(name, wt, float(self.q.loc[etf, "pct"]) if etf in self.q.index else math.nan)
                 for name, etf, wt in SECTORS]
        return chart.treemap(items, w, h)


class CurveView(Widget):
    def __init__(self, **kw) -> None:
        super().__init__(**kw)
        self.df: pd.DataFrame | None = None
        self.message = "loading…"

    def render(self) -> Text:
        w, h = self.content_size
        if self.df is None:
            return Text(self.message, style=AMBER_DIM)
        return chart.curve(self.df, w, h)


class BacktestView(Widget, can_focus=True):
    def __init__(self, **kw) -> None:
        super().__init__(**kw)
        self.res: bt.Result | None = None
        self.message = "type  NVDA BT  to backtest"

    def show(self, res: bt.Result) -> None:
        self.res, self.message = res, ""
        self.refresh()

    def note(self, msg: str) -> None:
        self.message = msg
        self.refresh()

    def render(self):
        w, h = self.content_size
        if self.message or self.res is None:
            return Text(self.message, style=AMBER_DIM)
        r = self.res
        head = Text(no_wrap=True, overflow="ellipsis")
        head.append(f"{r.symbol} ", style=f"bold black on {AMBER}")
        how = "picked in-sample" if r.optimized else "fixed"
        head.append(f" SMA {r.fast}/{r.slow} ({how})", style=f"bold {AMBER}")
        head.append(f"  fees {bt.FEES:.1%}+slip {bt.SLIPPAGE:.1%} · next-bar open\n", style=AMBER_DIM)
        head.append(f"IS {r.start:%Y-%m}→{r.split:%Y-%m}  OOS {r.split:%Y-%m}→{r.end:%Y-%m} (last {bt.OOS_FRAC:.0%})",
                    style=AMBER_DIM)
        t = Table(box=None, pad_edge=False, padding=(0, 1), show_edge=False, header_style=f"bold {AMBER}")
        t.add_column("", style=AMBER_DIM, no_wrap=True)
        for name in ("RULE IS", "B&H IS", "│", "RULE OOS", "B&H OOS"):
            t.add_column(name, justify="right", no_wrap=True, style=AMBER_DIM if name == "│" else None)

        def cmp(a, b, f, higher=True):
            better = (a > b) if higher else (a < b)
            return Text(f(a), style=f"bold {UP}" if better else WHITE), Text(f(b), style=WHITE)

        rows = [("TOTAL", lambda s: s.total, lambda x: f"{x:+.0%}", True),
                ("CAGR", lambda s: s.cagr, lambda x: f"{x:+.1%}", True),
                ("SHARPE", lambda s: s.sharpe, lambda x: f"{x:.2f}", True),
                ("MAX DD", lambda s: s.maxdd, lambda x: f"{x:.0%}", True),
                ("TRADES", lambda s: s.trades, lambda x: f"{x}", None),
                ("IN MKT", lambda s: s.exposure, lambda x: f"{x:.0%}", None)]
        for label, get, f, higher in rows:
            if higher is None:
                cells = [Text(f(get(s)), style=WHITE) for s in (r.rule_is, r.bh_is, r.rule_oos, r.bh_oos)]
            else:
                cells = [*cmp(get(r.rule_is), get(r.bh_is), f), *cmp(get(r.rule_oos), get(r.bh_oos), f)]
            t.add_row(label, cells[0], cells[1], "│", cells[2], cells[3])
        ok, msg = r.verdict
        verdict = Text(msg, style=f"bold {UP if ok else DOWN}")
        vlines = -(-len(msg) // max(w, 1))
        ch = h - (2 + 7 + vlines + 1)
        parts = [head, t, verdict]
        if ch >= 3:
            legend = Text("EQUITY  ", style=AMBER_DIM).append("⣿ RULE ", style=AMBER).append("⣿ B&H ", style=WHITE)
            legend.append("┊ IS|OOS  log", style=AMBER_DIM)
            parts += [legend, chart.lines([(r.rule_equity, AMBER, "rule"), (r.bh_equity, WHITE, "b&h")],
                                          w, ch, split=r.split)]
        return Group(*parts)


def _fmt_cell(v) -> str:
    if v is None:
        return ""
    if isinstance(v, float):
        return "" if math.isnan(v) else fmt_price(v)
    if isinstance(v, (pd.Timestamp, dt.datetime, dt.date)):
        return str(v)[:10]
    s = str(v)
    return s if len(s) <= 70 else s[:69] + "…"


def fill_table(table: DataTable, df: pd.DataFrame, limit: int = 200) -> None:
    table.clear(columns=True)
    if df is None or df.empty:
        table.add_column("no data")
        return
    for c in df.columns:
        table.add_column(str(c).upper().replace("_", " "), key=str(c))
    for i, (_, row) in enumerate(df.head(limit).iterrows()):
        table.add_row(*[_fmt_cell(v) for v in row.values], key=str(i))


def _r(s: str, style: str = WHITE) -> Text:
    return Text(s, style=style, justify="right")


# ---------------------------------------------------------------------------- app
class AmberApp(App):
    TITLE = "AMBER"
    CSS_PATH = "amber.tcss"
    BINDINGS = [
        Binding("escape", "escape", show=False, priority=True),
        Binding("ctrl+q", "quit", show=False),
        *[Binding(k, f"fkey('{k}')", show=False, priority=True) for k, _, _ in FKEYS],
    ]

    def __init__(self, demo: bool = False, start: str | None = None) -> None:
        super().__init__()
        self.src = DemoData() if demo else LiveData()
        self.demo = demo
        self.start_cmd = start
        self.security: str | None = None
        self.active_fkey = "f3"
        self.hint = ""
        self.quotes: pd.DataFrame | None = None
        self.headlines: list = []
        self._hist_cache: dict[str, tuple[float, pd.DataFrame]] = {}
        self._news_urls: dict[str, str] = {}
        self._updates: dict[str, int] = {}
        self._tns_symbol: str | None = None
        self._tns_rows: list = []
        self._sugg: list[tuple[str, str, str]] = []
        self._sugg_query = ""
        self._sugg_nav = False
        self._names: dict[str, str] = {}
        self._layout_forced: str | None = None

    # ------------------------------------------------------------------ layout
    def compose(self) -> ComposeResult:
        yield Static("", id="titlebar")
        yield Static("", id="fkeys")
        with Horizontal(id="cmdrow"):
            yield Static(">", id="prompt")
            yield CommandLine(id="cmd", placeholder="Search a stock: ticker or company name (apple, NVDA, PTT, bitcoin) then ENTER · HELP")
            yield Static(" GO ", id="go")
            yield Static("", id="hint")
        yield Crawl(id="tape")
        with Container(id="grid"):
            with Panel("MARKET MONITOR", "indices", id="p-mon"):
                yield DataTable(id="mon", cursor_type="row", cell_padding=1)
            with Panel("CHART", id="p-chart"):
                yield ChartView(id="chart")
            with Panel("MOST ACTIVE", "watchlist by volume", id="p-active"):
                with Vertical():
                    yield DataTable(id="active", cursor_type="row", cell_padding=1)
                    yield Static("", id="tns-title")
                    yield DataTable(id="tns", cursor_type="none", cell_padding=1, show_header=False)
            with Panel("TOP NEWS", id="p-news"):
                with ContentSwitcher(initial="news", id="sw-news"):
                    yield DataTable(id="news", cursor_type="row", cell_padding=1, show_header=False)
                    yield DataTable(id="fil", cursor_type="row", cell_padding=1)
                    yield DataTable(id="zyca", cursor_type="row", cell_padding=1)
                    yield DataTable(id="pos", cursor_type="row", cell_padding=1)
            with Panel("FX · COMMODITIES · CRYPTO", id="p-tiles"):
                yield Tiles(id="tiles")
            with Panel("US TREASURY CURVE", id="p-rates"):
                with ContentSwitcher(initial="curve", id="sw-rates"):
                    yield CurveView(id="curve")
                    yield DataTable(id="eco", cursor_type="row", cell_padding=1)
                    with VerticalScroll(id="cbwrap"):
                        yield Static("type  CB", id="cb")
            with Panel("OPTIONS CHAIN", id="p-opt"):
                with ContentSwitcher(initial="opt", id="sw-opt"):
                    yield DataTable(id="opt", cursor_type="row", cell_padding=0)
                    yield BacktestView(id="bt")
            with Panel("TEXTUAL DEVTOOLS", "DOM · events", id="p-dev"):
                with Horizontal():
                    yield Static("", id="dom")
                    yield RichLog(id="events", max_lines=300, markup=False, wrap=False)
            with Panel("SECTOR HEATMAP", "S&P 500 sector ETFs", id="p-heat"):
                yield Heatmap(id="heat")
        yield Crawl(prefix=Text(" BREAKING ", style=f"bold black on {DOWN}") + Text("  "), id="breaking")
        yield OptionList(id="suggest")

    def on_mount(self) -> None:
        self.register_theme(AMBER_THEME)
        self.theme = "amber"
        self.set_interval(1, self._tick)
        self.set_interval(0.25, self._scroll)
        if self.demo:
            self.set_interval(1.0, self._demo_ticks)
        self._tick()
        self._render_fkeys()
        self._q("#cmd").focus()
        self.log_event("App mounted", "app")
        self._q("#p-opt").border_subtitle = self.SUBTITLES["opt"]
        self._q("#p-rates").border_subtitle = self.SUBTITLES["curve"]
        self._auto_layout()
        self.boot()

    # ------------------------------------------------------------------ chrome
    @property
    def _base(self):
        """The main screen (queries must not hit the help popup when it is open)."""
        return self.screen_stack[0]

    def _q(self, selector, expect=None):
        return self._base.query_one(selector, expect) if expect else self._base.query_one(selector)

    def _tick(self) -> None:
        utc = dt.datetime.now(dt.timezone.utc)
        where = "textual serve · browser" if self.is_web else "terminal"
        src = "DEMO · SYNTHETIC DATA" if self.demo else "LIVE · free data"
        left = Text()
        for c in ("#ff5f56", "#ffbd2e", "#27c93f"):
            left.append("● ", style=c)
        left.append("ZYCAALGO · AMBER TERMINAL", style=f"bold {AMBER}")
        left.append(" · python -m amber · openbb data · textual ui  ", style=AMBER_DIM)
        left.append(f" {src} ", style=f"bold black on {DOWN if self.demo else UP}")
        right = Text(f"{where} · {utc:%H:%M:%S} UTC ", style=AMBER_DIM)
        pad = max(1, self.size.width - len(left.plain) - len(right.plain))
        self._q("#titlebar", Static).update(left + Text(" " * pad) + right)
        if self.is_running:
            self._render_dom()

    def _render_fkeys(self) -> None:
        t = Text(" ")
        for k, label, _ in FKEYS:
            on = k == self.active_fkey
            look = Style.parse(f"bold black on {AMBER}" if on else f"{AMBER_DIM} on #1f1600")
            t.append(f" {k.upper()} {label} ", style=look + Style.from_meta({"@click": f"app.fkey('{k}')"}))
            t.append(" ")
        simple = self._q("#grid").has_class("simple")
        right = Text()
        right.append(" ▦ FULL VIEW " if simple else " ◧ SIMPLE VIEW ",
                     style=Style.parse(f"bold black on {AMBER_DIM}") + Style.from_meta({"@click": "app.toggle_layout"}))
        right.append("  ESC restore ", style=MUTED)
        pad = max(1, self.size.width - len(t.plain) - len(right.plain))
        self._q("#fkeys", Static).update(t + Text(" " * pad) + right)

    def set_hint(self, s: str) -> None:
        self.hint = s
        self._q("#hint", Static).update(Text(s, style=LINK, justify="right", no_wrap=True,
                                                    overflow="ellipsis"))

    def _scroll(self) -> None:
        self._q("#tape", Crawl).step(1)
        self._q("#breaking", Crawl).step(1)

    def log_event(self, msg: str, kind: str = "ev") -> None:
        colors = {"key": AMBER, "obb": "#3a7bd5", "worker": "#7fbf7f", "err": DOWN, "app": AMBER_DIM, "ev": WHITE}
        line = Text(f"{dt.datetime.now():%H:%M:%S} ", style=MUTED)
        line.append(msg, style=colors.get(kind, WHITE))
        try:
            self._q("#events", RichLog).write(line)
        except Exception:  # noqa: BLE001
            pass

    def bump(self, key: str, n: int = 1) -> None:
        self._updates[key] = self._updates.get(key, 0) + n

    def _render_dom(self) -> None:
        dom = self._q("#dom", Static)
        if dom.size.width < 10:
            return
        names = {"mon": "DataTable #mon", "chart": "ChartView #chart", "active": "DataTable #active",
                 "news": "DataTable #news", "tiles": "Tiles #tiles", "curve": "CurveView #curve",
                 "opt": "DataTable #opt", "bt": "BacktestView #bt", "heat": "Heatmap #heat"}
        t = Text(no_wrap=True, overflow="crop")
        t.append("Screen\n", style=AMBER)
        for lab in ("Static #titlebar", "Static #fkeys", "CommandLine #cmd", "Crawl #tape"):
            t.append(f"├─ {lab}\n", style=AMBER_DIM)
        t.append("├─ Grid #grid\n", style=AMBER_DIM)
        for k, lab in names.items():
            n = self._updates.get(k, 0)
            t.append(f"│  ├─ {lab}", style=AMBER_DIM)
            t.append(f" {n}\n", style=WHITE)
        t.append("└─ Crawl #breaking", style=AMBER_DIM)
        dom.update(t)

    # ------------------------------------------------------------------ layout: simple / full
    def _set_layout(self, simple: bool) -> None:
        grid = self._q("#grid")
        if grid.has_class("simple") != simple:
            grid.set_class(simple, "simple")
            self._render_fkeys()

    def _auto_layout(self) -> None:
        if self._layout_forced is None:
            self._set_layout(self.size.width < 160 or self.size.height < 42)

    def on_resize(self, event) -> None:
        if self.is_running:
            self._auto_layout()
            self._render_fkeys()

    def action_toggle_layout(self) -> None:
        simple = not self._q("#grid").has_class("simple")
        self._layout_forced = "simple" if simple else "full"
        self._set_layout(simple)
        self.call_after_refresh(self._q("#cmd").focus)

    # ------------------------------------------------------------------ search suggestions
    def _suggest_row(self, sym: str, name: str, kind: str) -> Text:
        t = Text(no_wrap=True, overflow="ellipsis")
        t.append(f"{sym:<11}", style=f"bold {AMBER}")
        t.append(f"{name[:40]:<41}", style=WHITE)
        t.append(kind, style=MUTED)
        return t

    def _show_suggestions(self, items: list[tuple[str, str, str]], header: str | None = None) -> None:
        ol = self._q("#suggest", OptionList)
        self._sugg = items
        self._sugg_nav = False
        ol.clear_options()
        if not items and not header:
            ol.display = False
            return
        if header:
            ol.add_option(Option(Text(header, style=f"bold {DOWN}"), disabled=True))
        for sym, name, kind in items:
            self._names.setdefault(sym.upper(), name)
            ol.add_option(Option(self._suggest_row(sym, name, kind), id=sym))
        ol.add_option(Option(Text("↓↑ select · ENTER/TAB load · ESC close · searching Yahoo…" if not self.demo
                                  else "↓↑ select · ENTER/TAB load · ESC close", style=MUTED), disabled=True))
        ol.highlighted = None
        ol.display = True

    def hide_suggestions(self) -> None:
        self._q("#suggest", OptionList).display = False
        self._sugg, self._sugg_nav = [], False

    @on(Input.Changed, "#cmd")
    def cmd_changed(self, ev: Input.Changed) -> None:
        q = ev.value.strip()
        toks = q.upper().split()
        if not q or toks[0] in GLOBAL_VERBS or toks[0] in SECURITY_VERBS or len(toks) > 1 and toks[-1] in SECURITY_VERBS \
                or (len(toks) > 1 and toks[1] in SECURITY_VERBS):
            self.hide_suggestions()
            return
        self._sugg_query = q
        self._show_suggestions(local_search(q, 8))
        if not self.demo and len(q) >= 2:
            self.search_live(q)

    @work(thread=True, exclusive=True, group="search")
    def search_live(self, q: str) -> None:
        time.sleep(0.35)  # debounce: only search once typing pauses
        if q != self._sugg_query:
            return
        try:
            live = self.src.search(q, 10)
        except Exception:  # noqa: BLE001
            live = []
        if q != self._sugg_query:
            return
        merged = list(local_search(q, 8))
        seen = {s.upper() for s, _, _ in merged}
        merged += [x for x in live if x[0].upper() not in seen]
        self.call_from_thread(self._show_live, q, merged[:10])

    def _show_live(self, q: str, items) -> None:
        if q == self._sugg_query and self._q("#suggest", OptionList).display and not self._sugg_nav:
            self._show_suggestions(items)

    def suggest_move(self, step: int) -> bool:
        ol = self._q("#suggest", OptionList)
        if not ol.display or not self._sugg:
            return False
        first = 1 if ol.get_option_at_index(0).disabled else 0
        cur = ol.highlighted
        cur = first if cur is None else max(first, min(first + len(self._sugg) - 1, cur + step))
        ol.highlighted = cur
        self._sugg_nav = True
        return True

    def _highlighted_symbol(self) -> str | None:
        ol = self._q("#suggest", OptionList)
        if ol.display and ol.highlighted is not None:
            opt = ol.get_option_at_index(ol.highlighted)
            return opt.id
        return None

    def suggest_accept(self) -> None:
        sym = self._highlighted_symbol() or (self._sugg[0][0] if self._sugg else None)
        if sym:
            self._load_from_search(sym)

    def _load_from_search(self, sym: str) -> None:
        self.hide_suggestions()
        cmd = f"{sym} GP"
        self._show_cmd(cmd)
        self.execute(cmd)
        self.call_after_refresh(self._q("#cmd").focus)

    @on(OptionList.OptionSelected, "#suggest")
    def suggestion_clicked(self, ev: OptionList.OptionSelected) -> None:
        if ev.option.id:
            self._load_from_search(ev.option.id)

    def _did_you_mean(self, sym: str) -> None:
        self.did_you_mean(sym)

    @work(thread=True, exclusive=True, group="search")
    def did_you_mean(self, sym: str) -> None:
        items = local_search(sym, 8)
        if not self.demo:
            try:
                live = self.src.search(sym, 8)
                seen = {s.upper() for s, _, _ in items}
                items += [x for x in live if x[0].upper() not in seen]
            except Exception:  # noqa: BLE001
                pass
        items = [x for x in items if x[0].upper() != sym.upper()][:8]
        if items:
            self.call_from_thread(self._show_suggestions, items, f"No data for '{sym}'. Did you mean:")

    def action_escape(self) -> None:
        if self._q("#suggest", OptionList).display:
            self.hide_suggestions()
            return
        if isinstance(self.screen, HelpScreen):
            self.pop_screen()
            return
        if self._base.maximized is not None:
            self._base.minimize()
        self.call_after_refresh(self._q("#cmd").focus)

    def action_fkey(self, key: str) -> None:
        label, pid = next((lab, p) for k, lab, p in FKEYS if k == key)
        self.log_event(f"Key(key='{key}')  {label}", "key")
        if isinstance(self.screen, HelpScreen):
            self.pop_screen()
        if key == "f1":
            self.push_screen(HelpScreen())
            return
        self.active_fkey = key
        self._render_fkeys()
        if key == "f4":
            self._q("#sw-news", ContentSwitcher).current = "news"
        elif key == "f11":
            self.execute("ZYCA")
        if key == "f5":
            self.execute("ECO")
        elif key == "f7":
            self._switch("sw-rates", "curve", "p-rates", "US TREASURY CURVE", "today vs 1M ago")
        elif key == "f6":
            self._switch("sw-opt", "opt", "p-opt", "OPTIONS CHAIN", self.security or "")
        elif key == "f10":
            self._switch("sw-opt", "bt", "p-opt", "BACKTEST", "rule vs buy & hold")
        panel = self._q(f"#{pid}")
        if self._base.maximized is panel:
            self._base.minimize()
        else:
            self._base.maximize(panel)
        self.call_after_refresh(self._q("#cmd").focus)  # the command line always takes typing

    SUBTITLES = {"bt": "vectorbt · 0.1% fees + 0.1% slippage · next-bar fills",
                 "opt": "calls ◀ strike ▶ puts · obb.derivatives", "eco": "obb.fred",
                 "cbwrap": "obb.federal_reserve · obb.ecb · obb.imf", "curve": "Fed H.15 · today vs 1M ago"}

    def _switch(self, sw: str, view: str, pid: str, title: str, sub: str = "") -> None:
        self._q(f"#{sw}", ContentSwitcher).current = view
        panel = self._q(f"#{pid}", Panel)
        panel.set_title(title, sub)
        panel.border_subtitle = self.SUBTITLES.get(view, "")

    def status(self, msg: str, err: bool = False) -> None:
        self.log_event(msg, "err" if err else "ev")
        if err:
            self.notify(msg, severity="error", timeout=6)

    # ------------------------------------------------------------------ data helpers
    def _call(self, label: str, fn: Callable):
        """Run a data call in a worker thread, timing it into the devtools event log."""
        t = time.time()
        self.call_from_thread(self.log_event, f"→ {label}", "obb")
        try:
            res = fn()
        except Exception as e:
            self.call_from_thread(self.log_event, f"✗ {label}: {str(e)[:120]}", "err")
            raise
        n = len(res) if hasattr(res, "__len__") else 1
        self.call_from_thread(self.log_event, f"✓ {label}  {n} rows {time.time() - t:.2f}s", "worker")
        return res

    def _history(self, sym: str, years: float) -> pd.DataFrame:
        key = sym.upper()
        hit = self._hist_cache.get(key)
        need_start = pd.Timestamp.today() - pd.DateOffset(days=int(365.25 * years) - 10)
        if hit and time.time() - hit[0] < 300 and hit[1].index[0] <= need_start:
            return hit[1]
        call = (f"ccxt.{'binance'}.fetch_ohlcv('{sym}', '1d')" if is_crypto(sym)
                else f"obb.yfinance.equity.price.historical('{sym}', interval='1d')")
        df = self._call(call, lambda: self.src.history(sym, years))
        self._hist_cache[key] = (time.time(), df)
        return df

    # ------------------------------------------------------------------ boot
    @work(thread=True, group="boot")
    def boot(self) -> None:
        t = time.time()
        try:
            self.src.warm_up()
        except Exception as e:  # noqa: BLE001
            self.call_from_thread(self.status, f"OpenBB failed to load: {e}", True)
            return
        self.call_from_thread(self.log_event, f"data source ready ({time.time() - t:.1f}s)", "app")
        self.call_from_thread(self.load_quotes)
        self.call_from_thread(self.load_news, None)
        self.call_from_thread(self.load_curve)
        first = self.start_cmd or "NVDA US EQUITY GP"
        self.call_from_thread(self._show_cmd, first)
        self.call_from_thread(self.execute, first)
        sym = first.split()[0].upper()
        if sym not in GLOBAL_VERBS:
            self.call_from_thread(self.load_options, sym)
            self.call_from_thread(self.load_tns, sym)
        if not self.demo:
            self.call_from_thread(self.set_interval, 60, self.load_quotes)
            self.call_from_thread(self.set_interval, 60, self._refresh_intraday)
            self.call_from_thread(self.set_interval, 300, lambda: self.load_news(None))

    # ------------------------------------------------------------------ commands
    @on(Input.Submitted, "#cmd")
    def submitted(self, ev: Input.Submitted) -> None:
        raw = ev.value.strip()
        picked = self._highlighted_symbol() if self._sugg_nav else None
        if picked:
            self._load_from_search(picked)
            return
        raw = self._resolve_input(raw)
        self.hide_suggestions()
        cmd: CommandLine = self._q("#cmd", CommandLine)
        cmd.remember(raw)
        if raw:
            cmd.value = raw.upper()
            cmd.cursor_position = len(cmd.value)
            self.execute(raw)

    def _resolve_input(self, raw: str) -> str:
        """'apple' -> 'AAPL GP', 'bank of america bt' -> 'BAC BT', 'ptt' -> 'PTT.BK GP'; commands pass through."""
        toks = raw.split()
        if not toks or toks[0].upper() in GLOBAL_VERBS or toks[0].upper() in SECURITY_VERBS:
            return raw
        cut = next((i for i, t in enumerate(toks) if i > 0 and t.upper() in SECURITY_VERBS), len(toks))
        words = [t for t in toks[:cut] if t.upper() not in NOISE] or toks[:1]
        query, tail = " ".join(words), toks[cut:]
        results = self._sugg if self._sugg and query.lower() == self._sugg_query.lower() else local_search(query, 8)
        sym = resolve(query, results)
        if sym is None:
            if len(words) == 1:
                return raw
            sym = results[0][0] if results else words[0]
        self.log_event(f"search '{query}' → {sym}", "key")
        return " ".join([sym, *(tail or ["GP"])])

    def execute(self, raw: str) -> None:
        toks = [t for i, t in enumerate(raw.upper().split()) if i == 0 or t not in NOISE]
        if not toks:
            return
        head, rest = toks[0], toks[1:]
        if head in GLOBAL_VERBS:
            verb, sym, args = head, None, rest
        elif head in SECURITY_VERBS:
            if not self.security:
                self.status(f"{head}: load a security first, e.g. NVDA {head}", True)
                return
            verb, sym, args = head, self.security, rest
        else:
            sym = head
            verb = rest[0] if rest else "GP"
            args = rest[1:]
        self.log_event(f"Command  {raw.upper()}", "key")

        def fk(k):
            self.active_fkey = k
            self._render_fkeys()

        if verb in ("Q", "QUIT", "EXIT"):
            self.exit()
        elif verb in ("HELP", "H", "?"):
            self.push_screen(HelpScreen())
        elif verb in ("WEI", "MON"):
            fk("f2")
            self.load_quotes()
        elif verb in ("N", "TOP"):
            fk("f4")
            self.load_news(None)
        elif verb in ("ECO", "FRED"):
            fk("f5")
            self._switch("sw-rates", "eco", "p-rates", "MACRO", "FRED")
            self.set_hint(f"obb.fred.economy.fred_series({', '.join(args) or 'DFF,DGS10,…'!r})")
            self.load_macro(args or None)
        elif verb in ("CB", "FED", "ECB", "IMF"):
            fk("f5")
            self._switch("sw-rates", "cbwrap", "p-rates", "CENTRAL BANKS", "Fed · ECB · IMF")
            self.set_hint("obb.federal_reserve.treasury_rates() · obb.ecb.key_interest_rates() · obb.imf.cpi()")
            self.load_cb()
        elif verb in ("RATES", "GC"):
            fk("f7")
            self._switch("sw-rates", "curve", "p-rates", "US TREASURY CURVE", "today vs 1M ago")
            self.set_hint("obb.federal_reserve.treasury_rates()")
            self.load_curve()
        elif verb == "HEAT":
            fk("f8")
            self.load_quotes()
        elif verb == "DEV":
            self.action_fkey("f9")
        elif verb in ("ZYCA", "INS", "SIG"):
            fk("f11")
            self.set_hint("ZycaAlgo data/latest.json  (SEC Form 4 insider-buy scan)")
            self.load_zyca()
        elif verb in ("POS", "PORT"):
            fk("f11")
            self.set_hint("ZycaAlgo data/positions_state.json + live prices")
            self.load_positions()
        elif verb in ("VIEW", "SIMPLE", "FULL"):
            if verb == "VIEW":
                self.action_toggle_layout()
            else:
                self._layout_forced = verb.lower()
                self._set_layout(verb == "SIMPLE")
        elif verb in ("GP", "GIP", "DES"):
            fk("f3")
            self.set_security(sym)
            kind = "GIP" if verb == "GIP" else "GP"
            interval = "1m" if kind == "GIP" else "1d"
            self.set_hint(f"ccxt.binance().fetch_ohlcv('{sym}', '{interval}')" if is_crypto(sym)
                          else f"obb.yfinance.equity.price.historical('{sym}', interval='{interval}')")
            self.load_chart(sym, kind)
            self.load_tns(sym)
            if sym != getattr(self, "_screen_symbol", None):  # whole screen follows the stock
                self._screen_symbol = sym
                self.load_news(sym)
                if not is_crypto(sym) and not sym.endswith("-USD") and "=" not in sym and not sym.startswith("^"):
                    self.load_options(sym)
        elif verb == "BT":
            fk("f10")
            self.set_security(sym)
            nums = [int(a) for a in args if a.isdigit()]
            fast, slow = (nums[0], nums[1]) if len(nums) >= 2 else (None, None)
            if fast is not None and fast >= slow:
                self.status("BT: fast average must be shorter than slow, e.g. NVDA BT 50 200", True)
                return
            self._switch("sw-opt", "bt", "p-opt", "BACKTEST", f"{sym} · rule vs buy & hold")
            self.set_hint("vectorbt.Portfolio.from_signals(close, entries, exits, price=open, "
                          "fees=0.001, slippage=0.001)")
            self.load_backtest(sym, fast, slow)
        elif verb in ("OMON", "OPT"):
            fk("f6")
            if is_crypto(sym):
                self.status("OMON: options are for Yahoo-listed symbols, e.g. NVDA OMON", True)
                return
            self.set_security(sym)
            self.set_hint(f"obb.yfinance.derivatives.options.chains('{sym}')")
            self._switch("sw-opt", "opt", "p-opt", "OPTIONS CHAIN", sym)
            self.load_options(sym)
        elif verb == "CN":
            fk("f4")
            self.set_security(sym)
            self.set_hint(f"obb.news.company('{sym}', provider='yfinance')")
            self.load_news(sym)
        elif verb in ("FIL", "CF"):
            fk("f4")
            if is_crypto(sym):
                self.status("FIL: SEC filings are for US-listed companies", True)
                return
            self.set_security(sym)
            self.set_hint(f"obb.sec.company_filings('{sym}')")
            self._q("#sw-news", ContentSwitcher).current = "fil"
            self._q("#p-news", Panel).set_title("SEC FILINGS", f"{sym} · EDGAR")
            self.load_filings(sym)
        else:
            self.status(f"unknown function '{verb}' — type HELP", True)

    def _show_cmd(self, raw: str) -> None:
        cmd = self._q("#cmd", CommandLine)
        cmd.remember(raw)
        cmd.value = raw.upper()
        cmd.cursor_position = len(cmd.value)

    def set_security(self, sym: str) -> None:
        self.security = sym

    # ------------------------------------------------------------------ chart + time & sales
    @work(thread=True, exclusive=True, group="chart")
    def load_chart(self, sym: str, kind: str = "GP") -> None:
        view = self._q("#chart", ChartView)
        panel = self._q("#p-chart", Panel)
        self.call_from_thread(view.note, f"loading {sym}…")
        try:
            if kind == "GIP":
                df = self._call(f"intraday('{sym}', interval='1m')", lambda: self.src.intraday(sym))
            else:
                df = self._history(sym, 2.0)
        except Exception as e:  # noqa: BLE001
            self.call_from_thread(view.note, f"{e}\n\nCheck the symbol: type part of the company name to search.")
            self.call_from_thread(self.status, f"{kind} {sym}: {e}", True)
            self.call_from_thread(self._did_you_mean, sym)
            return
        mode = "DEMO DATA" if self.demo else ""
        region = "CRYPTO" if is_crypto(sym) or sym.endswith("-USD") else "US"
        label = "INTRADAY · 1m" if kind == "GIP" else "DAILY · SMA 50/200"
        known = lookup(sym)
        name = self._names.get(sym.upper()) or (known[1] if known else "")
        self.call_from_thread(panel.set_title, f"{sym}" + (f"  {name}" if name else f" {region}"), label)
        self.call_from_thread(setattr, panel, "border_subtitle", f"ChartView · {len(df)} bars")
        self.call_from_thread(view.show, sym, df, kind, mode)
        self.call_from_thread(self.bump, "chart")

    def _refresh_intraday(self) -> None:
        view = self._q("#chart", ChartView)
        if view.kind == "GIP" and view.symbol:
            self.load_chart(view.symbol, "GIP")
        if self._tns_symbol:
            self.load_tns(self._tns_symbol)

    @work(thread=True, exclusive=True, group="tns")
    def load_tns(self, sym: str) -> None:
        self._tns_symbol = sym
        try:
            df = self._call(f"intraday('{sym}', interval='1m')", lambda: self.src.intraday(sym))
        except Exception:  # noqa: BLE001
            return
        self.call_from_thread(self._fill_tns, sym, df.tail(40))

    def _fill_tns(self, sym: str, df: pd.DataFrame) -> None:
        self._q("#tns-title", Static).update(
            Text(f"TIME & SALES · {sym}", style=f"bold {AMBER}") + Text("  1-min bars · price · size", style=MUTED))
        rows, prev = [], None
        for ts, r in df.iterrows():
            rows.append((ts, float(r["close"]), float(r["volume"]), prev))
            prev = float(r["close"])
        self._tns_rows = rows[::-1][:40]  # newest first
        self._draw_tns()

    def _draw_tns(self) -> None:
        t = self._q("#tns", DataTable)
        t.clear(columns=True)
        t.add_column("t", width=8)
        t.add_column("px", width=10)
        t.add_column("sz", width=7)
        for ts, px, sz, prev in self._tns_rows:
            up = prev is None or px >= prev
            bg = GREEN_BG if up else RED_BG
            t.add_row(Text(f"{ts:%H:%M:%S}", style=f"{MUTED} on {bg}"),
                      _r(fmt_price(px), f"{UP if up else DOWN} on {bg}"),
                      _r(chart._human(sz), f"{WHITE} on {bg}"))
        self.bump("active", 3 * len(self._tns_rows))

    # ------------------------------------------------------------------ backtest
    @work(thread=True, exclusive=True, group="bt")
    def load_backtest(self, sym: str, fast: int | None, slow: int | None) -> None:
        view = self._q("#bt", BacktestView)
        self.call_from_thread(view.note, f"backtesting {sym}… (first run compiles vectorbt, ~20s)")
        try:
            df = self._history(sym, bt.YEARS + 1.2)
            res = self._call("vectorbt backtest + in-sample grid", lambda: bt.run(sym, df, fast, slow,
                                                                                crypto=is_crypto(sym)))
        except Exception as e:  # noqa: BLE001
            self.call_from_thread(view.note, f"BT failed: {e}")
            self.call_from_thread(self.status, f"BT {sym}: {e}", True)
            return
        self.call_from_thread(view.show, res)
        self.call_from_thread(self.bump, "bt")
        self.call_from_thread(self.notify, res.verdict[1], title=f"{sym} BT",
                              severity="information" if res.verdict[0] else "warning", timeout=10)

    # ------------------------------------------------------------------ quotes → monitor, tape, tiles, active, heat
    @work(thread=True, exclusive=True, group="quotes")
    def load_quotes(self) -> None:
        try:
            q = self._call("obb.yfinance.equity.price.historical(<48 symbols>, 60d)", self.src.quotes)
        except Exception as e:  # noqa: BLE001
            for sel in ("#tiles", "#heat"):
                w = self._q(sel)
                if w.q is None:
                    w.message = str(e)
                    self.call_from_thread(w.refresh)
            self.call_from_thread(self.status, str(e), True)
            return
        self.call_from_thread(self._apply_quotes, q)

    def _apply_quotes(self, q: pd.DataFrame) -> None:
        self.quotes = q
        self._fill_monitor()
        self._fill_active()
        tiles = self._q("#tiles", Tiles)
        tiles.q = q
        tiles.refresh()
        heat = self._q("#heat", Heatmap)
        heat.q = q
        heat.refresh()
        self.bump("tiles")
        self.bump("heat")
        self._build_tape()
        now = dt.datetime.now()
        self._q("#p-tiles").border_subtitle = f"tiles · {'1s demo ticks' if self.demo else '60s refresh'}"
        self._q("#p-heat").border_subtitle = f"{now:%H:%M:%S}"

    def _fill_monitor(self) -> None:
        q = self.quotes
        t = self._q("#mon", DataTable)
        first = not t.columns
        if first:
            for name, w, key in (("TICKER", 6, "t"), ("NAME", 13, "n"), ("LAST", 10, "l"), ("NET", 8, "c"),
                                 ("%CHG", 7, "p"), ("TREND", 12, "s")):
                t.add_column(name, width=w, key=key)
        for short, name, sym in MONITOR:
            if sym not in q.index:
                row = (Text(short, style=f"bold {AMBER}"), Text(name, style=AMBER_DIM), _r("n/a", MUTED), "", "", "")
            else:
                x = q.loc[sym]
                up = x["chg"] >= 0
                col = UP if up else DOWN
                row = (Text(short, style=f"bold {AMBER}"), Text(name, style=AMBER_DIM),
                       _r(f"{x['last']:,.1f}", f"bold {WHITE} on {GREEN_BG if up else RED_BG}"),
                       _r(f"{x['chg']:+,.1f}", col), _r(f"{x['pct']:+.2f}%", col),
                       chart.spark(x["spark"], 12, col))
            if first:
                t.add_row(*row, key=sym)
            else:
                for key, val in zip(("t", "n", "l", "c", "p", "s"), row):
                    t.update_cell(sym, key, val)
        self.bump("mon", 6 * len(MONITOR))
        self._q("#p-mon").border_subtitle = f"DataTable · {self._updates['mon']} cell updates"

    def _fill_active(self) -> None:
        q = self.quotes
        t = self._q("#active", DataTable)
        t.clear(columns=True)
        for name, w in (("SYM", 5), ("LAST", 8), ("%CHG", 7), ("VOL", 6), ("M", 6)):
            t.add_column(name, width=w)
        rows = [s for s in ACTIVE if s in q.index]
        rows.sort(key=lambda s: -q.loc[s, "volume"])
        vmax = max((q.loc[s, "volume"] for s in rows), default=1) or 1
        for s in rows[:10]:
            x = q.loc[s]
            col = UP if x["pct"] >= 0 else DOWN
            bar = "█" * max(1, int(x["volume"] / vmax * 6))
            t.add_row(Text(s, style=f"bold {AMBER}"), _r(fmt_price(x["last"])), _r(f"{x['pct']:+.2f}%", col),
                      Text(bar, style="#c07a1a"), _r(f"{x['volume'] / 1e6:.1f}"), key=s)
        self.bump("active", 5 * len(rows))

    def _build_tape(self) -> None:
        q = self.quotes
        t = Text()
        items = [(s, s) for s in ACTIVE] + [(short, sym) for short, _, sym in MONITOR] + list(TILES)
        for label, sym in items:
            if sym not in q.index:
                continue
            x = q.loc[sym]
            up = x["pct"] >= 0
            t.append(f"{label} ", style=f"bold {AMBER}")
            t.append(f"{fmt_price(x['last'])} ", style=WHITE)
            t.append(f"{'▲' if up else '▼'} {x['pct']:+.2f}%", style=UP if up else DOWN)
            t.append("    ")
        self._q("#tape", Crawl).set_content(t)

    def _demo_ticks(self) -> None:
        """Demo mode only: jiggle prices so the screen looks alive. Clearly labelled DEMO."""
        if self.quotes is None:
            return
        q = self.quotes.copy()
        for sym in random.sample(list(q.index), k=min(8, len(q))):
            last = q.at[sym, "last"] * (1 + random.gauss(0, 0.0006))
            prev = q.at[sym, "last"] - q.at[sym, "chg"]
            q.at[sym, "last"], q.at[sym, "chg"] = last, last - prev
            q.at[sym, "pct"] = (last / prev - 1) * 100 if prev else 0
        self._apply_quotes(q)
        rows = getattr(self, "_tns_rows", None)
        if rows:
            last_px = rows[0][1]
            new_px = last_px * random.gauss(1, 0.0005)
            self._tns_rows = [(dt.datetime.now(), new_px, random.lognormvariate(6, 1), last_px)] + rows[:39]
            self._draw_tns()

    @on(DataTable.RowSelected, "#mon")
    @on(DataTable.RowSelected, "#active")
    @on(DataTable.RowSelected, "#zyca")
    @on(DataTable.RowSelected, "#pos")
    def pick_symbol(self, ev: DataTable.RowSelected) -> None:
        key = (ev.row_key.value or "").split("#")[0]
        if key:
            self.execute(f"{key} GP")

    # ------------------------------------------------------------------ news
    @work(thread=True, exclusive=True, group="news")
    def load_news(self, sym: str | None) -> None:
        try:
            items = self._call(f"obb.news.company('{sym or 'SPY,QQQ,DIA'}', provider='yfinance')",
                               lambda: self.src.news(sym))
        except Exception as e:  # noqa: BLE001
            self.call_from_thread(self.status, str(e), True)
            return
        self.call_from_thread(self._fill_news, sym, items)

    def _fill_news(self, sym, items) -> None:
        self._q("#sw-news", ContentSwitcher).current = "news"
        self._q("#p-news", Panel).set_title("TOP NEWS" if not sym else f"NEWS · {sym}",
                                                   "demo feed" if self.demo else "yahoo finance")
        t = self._q("#news", DataTable)
        t.clear(columns=True)
        t.add_column("t", width=5)
        t.add_column("h")
        t.add_column("s", width=4)
        self._news_urls.clear()
        for i, h in enumerate(items):
            when = f"{h.when.astimezone():%H:%M}" if h.when else ""
            src = "".join(w[0] for w in (h.source or "?").split())[:3].upper() if h.source else ""
            t.add_row(Text(when, style=MUTED), Text(h.title, style=WHITE),
                      Text(src, style=MUTED), key=str(i))
            if h.url:
                self._news_urls[str(i)] = h.url
        self._q("#p-news").border_subtitle = f"{len(items)} headlines · obb.news"
        self.bump("news", len(items))
        crawl = Text()
        for h in items[:12]:
            when = f"{h.when.astimezone():%H:%M}" if h.when else ""
            crawl.append(f"{when} ", style=f"bold {AMBER}")
            crawl.append(h.title.upper(), style=WHITE)
            crawl.append("   ■   ", style=DOWN)
        self._q("#breaking", Crawl).set_content(crawl)

    @on(DataTable.RowSelected, "#news")
    def news_pick(self, ev: DataTable.RowSelected) -> None:
        url = self._news_urls.get(ev.row_key.value or "")
        if url:
            self.open_url(url)

    # ------------------------------------------------------------------ options
    @work(thread=True, exclusive=True, group="opt")
    def load_options(self, sym: str) -> None:
        try:
            chain = self._call(f"obb.yfinance.derivatives.options.chains('{sym}')", lambda: self.src.options(sym))
        except Exception as e:  # noqa: BLE001
            self.call_from_thread(self.status, str(e), True)
            return
        self.call_from_thread(self._fill_options, chain)

    def _fill_options(self, c) -> None:
        if self._q("#sw-opt", ContentSwitcher).current == "opt":
            self._q("#p-opt", Panel).set_title(f"OPTIONS CHAIN · {c.symbol}",
                                                      f"exp {c.expiry} · spot {fmt_price(c.spot)}")
        t = self._q("#opt", DataTable)
        t.clear(columns=True)
        for name, w in (("OI", 6), ("IV", 5), ("BID", 8), ("ASK", 8), ("STRIKE", 8), ("BID", 8), ("ASK", 8),
                        ("IV", 5), ("OI", 6)):
            t.add_column(Text(name, justify="right"), width=w)
        tab = c.table

        def num(v, f):
            return f(v) if v is not None and isinstance(v, (int, float)) and math.isfinite(v) else ""

        def px(v):
            return f"{v:,.2f}"

        def strike(v):
            return f"{v:,.0f}" if float(v).is_integer() else f"{v:,.2f}"
        for _, r in tab.iterrows():
            k = r["strike"]
            itm_c, itm_p = k < c.spot, k > c.spot
            cb = "on #1c1400" if itm_c else ""
            pb = "on #1c1400" if itm_p else ""
            t.add_row(_r(num(r["c_oi"], lambda v: f"{v:,.0f}"), f"{WHITE} {cb}"),
                      _r(num(r["c_iv"], lambda v: f"{v * 100:.1f}"), f"{AMBER_DIM} {cb}"),
                      _r(num(r["c_bid"], px), f"{WHITE} {cb}"), _r(num(r["c_ask"], px), f"{WHITE} {cb}"),
                      _r(strike(k), f"bold black on {AMBER}" if abs(k - c.spot) == tab['strike'].sub(c.spot).abs().min()
                         else f"bold {AMBER}"),
                      _r(num(r["p_bid"], px), f"{WHITE} {pb}"), _r(num(r["p_ask"], px), f"{WHITE} {pb}"),
                      _r(num(r["p_iv"], lambda v: f"{v * 100:.1f}"), f"{AMBER_DIM} {pb}"),
                      _r(num(r["p_oi"], lambda v: f"{v:,.0f}"), f"{WHITE} {pb}"))
        self.bump("opt", 9 * len(tab))

    # ------------------------------------------------------------------ rates / macro / cb
    @work(thread=True, exclusive=True, group="curve")
    def load_curve(self) -> None:
        try:
            df = self._call("obb.federal_reserve.treasury_rates()", self.src.curve)
        except Exception as e:  # noqa: BLE001
            view = self._q("#curve", CurveView)
            view.message = str(e)
            self.call_from_thread(view.refresh)
            self.call_from_thread(self.status, str(e), True)
            return
        view = self._q("#curve", CurveView)
        view.df = df
        self.call_from_thread(view.refresh)
        self.call_from_thread(self.bump, "curve")

    @work(thread=True, exclusive=True, group="fil")
    def load_filings(self, sym: str) -> None:
        try:
            df = self._call(f"obb.sec.company_filings('{sym}')", lambda: self.src.filings(sym))
        except Exception as e:  # noqa: BLE001
            self.call_from_thread(self.status, str(e), True)
            return
        self.call_from_thread(fill_table, self._q("#fil", DataTable), df)

    @work(thread=True, exclusive=True, group="eco")
    def load_macro(self, series: list[str] | None) -> None:
        try:
            df = self._call("obb.fred.economy.fred_series()", lambda: self.src.macro(series))
        except Exception as e:  # noqa: BLE001
            self.call_from_thread(self.status, str(e), True)
            return
        self.call_from_thread(fill_table, self._q("#eco", DataTable), df)

    @work(thread=True, exclusive=True, group="cb")
    def load_cb(self) -> None:
        self.call_from_thread(self._q("#cb", Static).update, "loading Fed · ECB · IMF…")
        try:
            blocks = self._call("fed · ecb · imf", self.src.central_banks)
        except Exception as e:  # noqa: BLE001
            self.call_from_thread(self.status, f"central banks: {e}", True)
            return
        tables = []
        for name, df in blocks.items():
            tb = Table(title=name, title_style=f"bold {AMBER}", title_justify="left",
                       header_style=f"bold {AMBER}", border_style=MUTED, expand=True)
            cols = list(df.columns)[:9]
            for c in cols:
                tb.add_column(str(c).upper().replace("_", " "), overflow="fold")
            for _, row in df[cols].iterrows():
                tb.add_row(*[_fmt_cell(v) for v in row.values], style=WHITE)
            tables.append(tb)
        self.call_from_thread(self._q("#cb", Static).update, Group(*tables))

    # ------------------------------------------------------------------ ZycaAlgo
    @work(thread=True, exclusive=True, group="zyca")
    def load_zyca(self) -> None:
        try:
            date, buys, clusters, src = self._call("ZycaAlgo latest.json", lambda: zyca.insider_buys(not self.demo))
        except Exception as e:  # noqa: BLE001
            self.call_from_thread(self.status, str(e), True)
            return
        self.call_from_thread(self._fill_zyca, date, buys, clusters, src)

    def _fill_zyca(self, date: str, buys: pd.DataFrame, clusters: dict, src: str) -> None:
        self._q("#sw-news", ContentSwitcher).current = "zyca"
        panel = self._q("#p-news", Panel)
        panel.set_title("ZYCAALGO · INSIDER BUYS", f"scan {date}")
        panel.border_subtitle = f"{len(buys)} signals · from {src}"
        t = self._q("#zyca", DataTable)
        t.clear(columns=True)
        for name, w in (("TICKER", 7), ("VALUE", 7), ("ROLE", 10), ("COMPANY", 18), ("INSIDER", 16), ("PX", 8), ("FILED", 10)):
            t.add_column(name, width=w)
        if buys.empty:
            t.add_row(Text("no qualifying buys in the latest scan", style=MUTED), "", "", "", "", "", "")
            return
        for i, r in buys.iterrows():
            tk = str(r.get("ticker", ""))
            star = " ★" if tk in clusters else ""
            t.add_row(Text(tk + star, style=f"bold {AMBER}"), _r("$" + chart._human(float(r.get("total") or 0)), UP),
                      Text(str(r.get("title", "")), style=AMBER_DIM), Text(str(r.get("company", "")).title(), style=WHITE),
                      Text(str(r.get("insider", "")).title(), style=MUTED), _r(fmt_price(float(r.get("price") or 0))),
                      Text(str(r.get("date_filed", "")), style=MUTED), key=f"{tk}#{i}")
        if clusters:
            self.notify(f"Cluster buys (2+ insiders): {', '.join(clusters)}", title="ZycaAlgo", timeout=8)

    @work(thread=True, exclusive=True, group="zyca")
    def load_positions(self) -> None:
        try:
            pos, src = self._call("ZycaAlgo positions_state.json", lambda: zyca.positions(not self.demo))
            # demo prices are synthetic, so they'd make the P&L meaningless: show positions without them
            q = self._call("live prices for positions", lambda: self.src.quotes(list(pos["ticker"]))) \
                if not pos.empty and not self.demo else pd.DataFrame()
        except Exception as e:  # noqa: BLE001
            self.call_from_thread(self.status, str(e), True)
            return
        self.call_from_thread(self._fill_positions, pos, q, src)

    def _fill_positions(self, pos: pd.DataFrame, q: pd.DataFrame, src: str) -> None:
        self._q("#sw-news", ContentSwitcher).current = "pos"
        panel = self._q("#p-news", Panel)
        panel.set_title("ZYCAALGO · PAPER POSITIONS", "no live prices in demo mode" if self.demo else "live P&L")
        t = self._q("#pos", DataTable)
        t.clear(columns=True)
        for name, w in (("TICKER", 7), ("P&L", 7), ("LAST", 8), ("ENTRY", 8), ("STOP", 8), ("SINCE", 10), ("QTY", 5), ("MODE", 6)):
            t.add_column(name, width=w)
        total_cost = total_val = 0.0
        for _, r in pos.iterrows():
            tk = str(r["ticker"])
            entry, qty = float(r.get("entry_price") or 0), float(r.get("qty") or 0)
            last = float(q.loc[tk, "last"]) if tk in q.index else float("nan")
            pnl = (last / entry - 1) * 100 if entry and math.isfinite(last) else float("nan")
            if math.isfinite(last):
                total_cost += entry * qty
                total_val += last * qty
            mode = str(r.get("mode", "")).replace("initial_stop", "stop").replace("trailing", "trail")
            t.add_row(Text(tk, style=f"bold {AMBER}"),
                      _r(f"{pnl:+.1f}%" if math.isfinite(pnl) else "–", UP if pnl >= 0 else DOWN),
                      _r(fmt_price(last) if math.isfinite(last) else "–"), _r(fmt_price(entry)),
                      _r(fmt_price(float(r.get("stop_price") or 0)), AMBER_DIM),
                      Text(str(r.get("entry_date", "")), style=MUTED), _r(f"{qty:,.0f}"), Text(mode, style=MUTED), key=tk)
        tot = (total_val / total_cost - 1) * 100 if total_cost else float("nan")
        panel.border_subtitle = (f"{len(pos)} open · {tot:+.1f}% on cost · from {src}" if math.isfinite(tot)
                                 else f"{len(pos)} open · from {src}")
