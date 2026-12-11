"""AMBER terminal — Textual app."""
from __future__ import annotations

import datetime as dt
import math
import time

import pandas as pd
from rich.console import Group
from rich.table import Table
from rich.text import Text
from textual import on, work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Container, Horizontal, VerticalScroll
from textual.theme import Theme
from textual.widget import Widget
from textual.widgets import DataTable, Input, Static, TabbedContent, TabPane

from . import backtest as bt
from . import chart
from .chart import AMBER, AMBER_DIM, DOWN, UP, WHITE, fmt_price
from .data import WORLD, DataError, DemoData, LiveData, is_crypto

AMBER_THEME = Theme(
    name="amber", primary="#ffb000", secondary="#ff8c00", accent="#ffb000",
    foreground="#ffb000", background="#000000", surface="#000000", panel="#140e00",
    boost="#1a1200", warning="#ffd75f", error=DOWN, success=UP, dark=True,
)

SECURITY_VERBS = {"GP", "BT", "CN", "FIL", "CF", "DES"}
GLOBAL_VERBS = {"WEI", "N", "TOP", "ECO", "FRED", "CB", "FED", "ECB", "IMF", "HELP", "H", "?",
                "Q", "QUIT", "EXIT"}
NOISE = {"US", "EQUITY", "<GO>", "GO", "CURNCY", "INDEX"}

HELP = """[b]COMMANDS[/b]  (type, then ENTER — case-insensitive)

  [b]NVDA GP[/b]            price chart: daily candles + 50 / 200-day averages
  [b]NVDA[/b]               same as NVDA GP
  [b]NVDA BT[/b]            backtest SMA-cross rule vs buy & hold, 10y
                       params picked in-sample, scored out-of-sample (last 30%)
  [b]NVDA BT 50 200[/b]     backtest with fixed fast/slow averages
  [b]NVDA CN[/b]            company news
  [b]NVDA FIL[/b]  / CF     SEC EDGAR filings
  [b]BTC/USDT GP[/b]        crypto via Binance (ccxt) — any CCY/CCY pair; BT works too
  [b]^GSPC GP[/b]           indices, FX (EURUSD=X), futures (GC=F) — Yahoo symbols
  [b]GP · BT · CN · FIL[/b]   alone = apply to the loaded security
  [b]WEI[/b]                refresh world markets
  [b]N[/b] / TOP            market news
  [b]ECO[/b] [SERIES …]     FRED macro (needs FRED_API_KEY) e.g. ECO DGS2 DGS10 M2SL
  [b]CB[/b]                 central banks: Fed, ECB, IMF
  [b]HELP[/b]               this screen      [b]Q[/b] quit

[b]KEYS[/b]  ↑/↓ command history · ESC back to command line · TAB move between panels
       ENTER on a world-markets row charts it · ENTER on a headline opens it
"""


class CommandLine(Input):
    BINDINGS = [Binding("up", "hist(-1)", show=False), Binding("down", "hist(1)", show=False)]

    def __init__(self, **kw) -> None:
        super().__init__(**kw)
        self.history: list[str] = []
        self.pos = 0

    def remember(self, cmd: str) -> None:
        if cmd and (not self.history or self.history[-1] != cmd):
            self.history.append(cmd)
        self.pos = len(self.history)

    def action_hist(self, step: int) -> None:
        if not self.history:
            return
        self.pos = max(0, min(len(self.history), self.pos + step))
        self.value = self.history[self.pos] if self.pos < len(self.history) else ""
        self.cursor_position = len(self.value)


class ChartView(Widget, can_focus=True):
    def __init__(self, **kw) -> None:
        super().__init__(**kw)
        self.df: pd.DataFrame | None = None
        self.symbol = ""
        self.mode = ""
        self.message = "loading…"

    def show(self, symbol: str, df: pd.DataFrame, mode: str) -> None:
        self.symbol, self.df, self.mode, self.message = symbol, df, mode, ""
        self.refresh()

    def note(self, msg: str) -> None:
        self.message = msg
        self.refresh()

    def render(self) -> Text:
        w, h = self.content_size
        if self.message or self.df is None:
            return Text(self.message or "", style=AMBER_DIM)
        return chart.candles(self.df, w, h, self.symbol, self.mode)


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
        head.append(f" {r.symbol} ", style=f"bold black on {AMBER}")
        how = "picked IN-SAMPLE from grid" if r.optimized else "fixed by you"
        head.append(f"  SMA {r.fast}/{r.slow} cross, long/flat ({how})", style=f"bold {AMBER}")
        head.append(f"   fees {bt.FEES:.1%} + slip {bt.SLIPPAGE:.1%} per fill · fills next-bar open\n",
                    style=AMBER_DIM)
        head.append(f" IS  {r.start:%Y-%m-%d} → {r.split:%Y-%m-%d}    "
                    f"OOS {r.split:%Y-%m-%d} → {r.end:%Y-%m-%d}  (last {bt.OOS_FRAC:.0%}, untouched)",
                    style=AMBER_DIM)

        t = Table(box=None, pad_edge=False, padding=(0, 1), show_edge=False, expand=False,
                  header_style=f"bold {AMBER}")
        t.add_column("", style=AMBER_DIM, no_wrap=True)
        for name in ("RULE IS", "B&H IS", "│", "RULE OOS", "B&H OOS"):
            t.add_column(name, justify="right", no_wrap=True,
                         style=AMBER_DIM if name == "│" else None)

        def pct(x):
            return Text(f"{x:+.1%}", style=UP if x >= 0 else DOWN)

        def cmp(a, b, f, higher=True):
            better = (a > b) if higher else (a < b)
            return Text(f(a), style=f"bold {UP}" if better else WHITE), Text(f(b), style=WHITE)

        rows = [
            ("TOTAL RETURN", lambda s: s.total, lambda x: f"{x:+.1%}", True),
            ("CAGR", lambda s: s.cagr, lambda x: f"{x:+.1%}", True),
            ("SHARPE", lambda s: s.sharpe, lambda x: f"{x:.2f}", True),
            ("MAX DRAWDOWN", lambda s: s.maxdd, lambda x: f"{x:.1%}", True),
            ("TRADES", lambda s: s.trades, lambda x: f"{x}", None),
            ("TIME IN MKT", lambda s: s.exposure, lambda x: f"{x:.0%}", None),
        ]
        for label, get, f, higher in rows:
            if higher is None:
                a1, b1 = Text(f(get(r.rule_is)), style=WHITE), Text(f(get(r.bh_is)), style=WHITE)
                a2, b2 = Text(f(get(r.rule_oos)), style=WHITE), Text(f(get(r.bh_oos)), style=WHITE)
            else:
                a1, b1 = cmp(get(r.rule_is), get(r.bh_is), f, higher)
                a2, b2 = cmp(get(r.rule_oos), get(r.bh_oos), f, higher)
            t.add_row(label, a1, b1, "│", a2, b2)

        ok, msg = r.verdict
        verdict = Text(" " + msg, style=f"bold {UP if ok else DOWN}")
        legend = Text(" EQUITY $10k  ", style=AMBER_DIM)
        legend.append("⣿ RULE ", style=AMBER).append("⣿ BUY&HOLD ", style=WHITE)
        legend.append("┊ IS|OOS split   log scale", style=AMBER_DIM)
        verdict_lines = -(-(len(msg) + 1) // max(w, 1))
        used = 2 + 7 + verdict_lines + 1
        ch = max(0, h - used)
        parts = [head, t, verdict]
        if ch >= 3:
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


class AmberApp(App):
    TITLE = "AMBER"
    CSS_PATH = "amber.tcss"
    BINDINGS = [
        Binding("escape", "focus_cmd", "Command line", show=False),
        Binding("f1", "run('HELP')", "Help", show=False),
        Binding("ctrl+q", "quit", "Quit", show=False),
    ]

    def __init__(self, demo: bool = False, start: str | None = None) -> None:
        super().__init__()
        self.src = DemoData() if demo else LiveData()
        self.start_cmd = start
        self.security: str | None = None
        self._hist_cache: dict[str, tuple[float, pd.DataFrame]] = {}
        self._news_urls: dict[str, str] = {}

    # ------------------------------------------------------------------ layout
    def compose(self) -> ComposeResult:
        with Horizontal(id="topbar"):
            yield Static(" AMBER ▸ TERMINAL ", id="brand")
            yield Static("", id="mode")
            yield Static("", id="loaded")
            yield Static("", id="clock")
        yield CommandLine(id="cmd", placeholder="NVDA GP  ·  NVDA BT  ·  BTC/USDT GP  ·  ECO  ·  CB  ·  HELP")
        with Container(id="grid"):
            with Container(id="markets", classes="panel"):
                yield DataTable(id="mkt", cursor_type="row", zebra_stripes=False)
            with Container(id="chartbox", classes="panel"):
                yield ChartView(id="chart")
            with Container(id="infobox", classes="panel"):
                with TabbedContent(id="tabs", initial="t-news"):
                    with TabPane("NEWS", id="t-news"):
                        yield DataTable(id="news", cursor_type="row")
                    with TabPane("FILINGS", id="t-fil"):
                        yield DataTable(id="fil", cursor_type="row")
                    with TabPane("MACRO", id="t-eco"):
                        yield DataTable(id="eco", cursor_type="row")
                    with TabPane("CENTRAL BANKS", id="t-cb"):
                        with VerticalScroll():
                            yield Static("type  CB", id="cb")
                    with TabPane("HELP", id="t-help"):
                        with VerticalScroll():
                            yield Static(HELP, id="help")
            with Container(id="btbox", classes="panel"):
                yield BacktestView(id="bt")
        yield Static("", id="status")

    def on_mount(self) -> None:
        self.register_theme(AMBER_THEME)
        self.theme = "amber"
        demo = isinstance(self.src, DemoData)
        mode = self.query_one("#mode", Static)
        mode.update(Text(" DEMO · SYNTHETIC DATA ", style=f"bold white on {DOWN}") if demo
                     else Text(" LIVE · YAHOO/FRED/SEC/BINANCE/FED/ECB/IMF ", style="bold black on #00d75f"))
        for sel, title in (("#markets", "WORLD MARKETS"), ("#chartbox", "CHART  GP"),
                           ("#infobox", "NEWS · FILINGS · MACRO · CB"), ("#btbox", "BACKTEST  BT")):
            self.query_one(sel).border_title = f" {title} "
        self.set_interval(1, self._tick)
        self._tick()
        self.query_one("#cmd").focus()
        self.status("connecting to data sources…")
        self.boot()

    def _tick(self) -> None:
        now = dt.datetime.now()
        utc = dt.datetime.now(dt.timezone.utc)
        self.query_one("#clock", Static).update(f"{now:%a %d %b %Y  %H:%M:%S}  UTC {utc:%H:%M} ")

    def status(self, msg: str, err: bool = False) -> None:
        self.query_one("#status", Static).update(
            Text(f" {dt.datetime.now():%H:%M:%S}  {msg}", style=f"bold {DOWN}" if err else AMBER))

    def action_focus_cmd(self) -> None:
        self.query_one("#cmd").focus()

    # ------------------------------------------------------------------ boot
    @work(thread=True, group="boot")
    def boot(self) -> None:
        t = time.time()
        try:
            self.src.warm_up()
        except Exception as e:  # noqa: BLE001
            self.call_from_thread(self.status, f"OpenBB failed to load: {e}", True)
            return
        self.call_from_thread(self.status, f"ready ({time.time() - t:.1f}s) · type HELP for commands")
        self.call_from_thread(self.load_markets)
        self.call_from_thread(self.load_news, None)
        first = self.start_cmd or "SPY GP"
        self.call_from_thread(self.execute, first)
        if not self.start_cmd or first.upper().split()[-1] == "GP":
            sym = first.split()[0]
            self.call_from_thread(self.execute, f"{sym} BT")
        if isinstance(self.src, LiveData):
            self.call_from_thread(self.set_interval, 60, self.load_markets)

    # ------------------------------------------------------------------ commands
    @on(Input.Submitted, "#cmd")
    def submitted(self, ev: Input.Submitted) -> None:
        raw = ev.value.strip()
        cmd: CommandLine = self.query_one("#cmd", CommandLine)
        cmd.remember(raw)
        cmd.value = ""
        if raw:
            self.execute(raw)

    def action_run(self, raw: str) -> None:
        self.execute(raw)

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
        self.status(f"> {raw.upper()}")

        if verb in ("Q", "QUIT", "EXIT"):
            self.exit()
        elif verb in ("HELP", "H", "?"):
            self.tab("t-help")
        elif verb == "WEI":
            self.load_markets()
        elif verb in ("N", "TOP"):
            self.tab("t-news")
            self.load_news(None)
        elif verb in ("ECO", "FRED"):
            self.tab("t-eco")
            self.load_macro(args or None)
        elif verb in ("CB", "FED", "ECB", "IMF"):
            self.tab("t-cb")
            self.load_cb()
        elif verb in ("GP", "DES"):
            self.set_security(sym)
            self.load_chart(sym)
        elif verb == "BT":
            self.set_security(sym)
            nums = [int(a) for a in args if a.isdigit()]
            fast, slow = (nums[0], nums[1]) if len(nums) >= 2 else (None, None)
            if fast is not None and fast >= slow:
                self.status("BT: fast average must be shorter than slow, e.g. NVDA BT 50 200", True)
                return
            self.load_backtest(sym, fast, slow)
        elif verb == "CN":
            self.set_security(sym)
            self.tab("t-news")
            self.load_news(sym)
        elif verb in ("FIL", "CF"):
            if is_crypto(sym):
                self.status("FIL: SEC filings are for US-listed companies", True)
                return
            self.set_security(sym)
            self.tab("t-fil")
            self.load_filings(sym)
        else:
            self.status(f"unknown function '{verb}' — type HELP", True)

    def set_security(self, sym: str) -> None:
        self.security = sym
        self.query_one("#loaded", Static).update(Text(f" LOADED: {sym} ", style=f"bold {AMBER}"))

    def tab(self, tid: str) -> None:
        self.query_one("#tabs", TabbedContent).active = tid

    def _history(self, sym: str, years: float) -> pd.DataFrame:
        key = sym.upper()
        hit = self._hist_cache.get(key)
        need_start = pd.Timestamp.today() - pd.DateOffset(days=int(365.25 * years) - 10)
        if hit and time.time() - hit[0] < 300 and hit[1].index[0] <= need_start:
            return hit[1]
        df = self.src.history(sym, years)
        self._hist_cache[key] = (time.time(), df)
        return df

    # ------------------------------------------------------------------ workers
    @work(thread=True, exclusive=True, group="chart")
    def load_chart(self, sym: str) -> None:
        view = self.query_one("#chart", ChartView)
        self.call_from_thread(view.note, f"loading {sym}…")
        try:
            df = self._history(sym, 2.0)
        except Exception as e:  # noqa: BLE001
            self.call_from_thread(view.note, f"{sym}: {e}")
            self.call_from_thread(self.status, f"GP {sym}: {e}", True)
            return
        mode = "DEMO DATA" if isinstance(self.src, DemoData) else ""
        self.call_from_thread(view.show, sym, df, mode)
        self.call_from_thread(self.status, f"{sym} GP · {len(df)} daily bars · last {df.index[-1]:%Y-%m-%d}")

    @work(thread=True, exclusive=True, group="bt")
    def load_backtest(self, sym: str, fast: int | None, slow: int | None) -> None:
        view = self.query_one("#bt", BacktestView)
        self.call_from_thread(view.note, f"backtesting {sym}… (first run compiles vectorbt, ~20s)")
        try:
            df = self._history(sym, bt.YEARS + 1.2)
            res = bt.run(sym, df, fast, slow, crypto=is_crypto(sym))
        except Exception as e:  # noqa: BLE001
            self.call_from_thread(view.note, f"{sym} BT failed: {e}")
            self.call_from_thread(self.status, f"BT {sym}: {e}", True)
            return
        self.call_from_thread(view.show, res)
        self.call_from_thread(self.status, f"{sym} BT done · {res.verdict[1]}")

    @work(thread=True, exclusive=True, group="mkt")
    def load_markets(self) -> None:
        try:
            q = self.src.markets()
        except Exception as e:  # noqa: BLE001
            self.call_from_thread(self.status, f"world markets: {e}", True)
            return
        self.call_from_thread(self._fill_markets, q)

    def _fill_markets(self, q: pd.DataFrame) -> None:
        t = self.query_one("#mkt", DataTable)
        t.clear(columns=True)
        t.add_column("INDEX", key="n", width=14)
        t.add_column("LAST", key="l", width=10)
        t.add_column("NET", key="c", width=9)
        t.add_column("%CHG", key="p", width=7)
        for region, items in WORLD.items():
            t.add_row(Text(region, style=f"bold black on {AMBER_DIM}"), "", "", "", key=f"hdr:{region}")
            for sym, name in items:
                if sym not in q.index:
                    t.add_row(Text(name, style=AMBER), Text("n/a", style=AMBER_DIM), "", "", key=sym)
                    continue
                r = q.loc[sym]
                col = UP if r["chg"] >= 0 else DOWN
                arrow = "▲" if r["chg"] >= 0 else "▼"
                t.add_row(Text(name, style=AMBER), Text(fmt_price(r["last"]), style=WHITE, justify="right"),
                          Text(f"{r['chg']:+,.2f}", style=col, justify="right"),
                          Text(f"{arrow}{abs(r['pct']):.2f}", style=col, justify="right"), key=sym)
        self.query_one("#markets").border_subtitle = f" {dt.datetime.now():%H:%M:%S} "

    @on(DataTable.RowSelected, "#mkt")
    def market_pick(self, ev: DataTable.RowSelected) -> None:
        key = ev.row_key.value
        if key and not key.startswith("hdr:"):
            self.execute(f"{key} GP")

    @work(thread=True, exclusive=True, group="news")
    def load_news(self, sym: str | None) -> None:
        try:
            items = self.src.news(sym)
        except Exception as e:  # noqa: BLE001
            self.call_from_thread(self.status, f"news: {e}", True)
            return
        self.call_from_thread(self._fill_news, sym, items)

    def _fill_news(self, sym, items) -> None:
        t = self.query_one("#news", DataTable)
        t.clear(columns=True)
        t.add_column("TIME", width=11)
        t.add_column("SOURCE", width=14)
        t.add_column("HEADLINE")
        self._news_urls.clear()
        today = dt.datetime.now(dt.timezone.utc).date()
        for i, h in enumerate(items):
            when = ""
            if h.when:
                local = h.when.astimezone()
                when = f"{local:%H:%M}" if local.date() == today else f"{local:%d%b %H:%M}"
            t.add_row(Text(when, style=AMBER_DIM), Text(h.source, style=AMBER_DIM),
                      Text(h.title, style=WHITE), key=str(i))
            if h.url:
                self._news_urls[str(i)] = h.url
        self.query_one("#infobox").border_subtitle = f" news: {sym or 'MARKETS'} "

    @on(DataTable.RowSelected, "#news")
    def news_pick(self, ev: DataTable.RowSelected) -> None:
        url = self._news_urls.get(ev.row_key.value or "")
        if url:
            self.open_url(url)

    @work(thread=True, exclusive=True, group="fil")
    def load_filings(self, sym: str) -> None:
        try:
            df = self.src.filings(sym)
        except Exception as e:  # noqa: BLE001
            self.call_from_thread(self.status, f"filings: {e}", True)
            return
        self.call_from_thread(fill_table, self.query_one("#fil", DataTable), df)
        self.call_from_thread(self.status, f"{sym} FIL · {len(df)} SEC filings")

    @work(thread=True, exclusive=True, group="eco")
    def load_macro(self, series: list[str] | None) -> None:
        try:
            df = self.src.macro(series)
        except Exception as e:  # noqa: BLE001
            self.call_from_thread(self.status, str(e), True)
            return
        self.call_from_thread(fill_table, self.query_one("#eco", DataTable), df)

    @work(thread=True, exclusive=True, group="cb")
    def load_cb(self) -> None:
        self.call_from_thread(self.query_one("#cb", Static).update, "loading Fed · ECB · IMF…")
        try:
            blocks = self.src.central_banks()
        except Exception as e:  # noqa: BLE001
            self.call_from_thread(self.status, f"central banks: {e}", True)
            return
        tables = []
        for name, df in blocks.items():
            tb = Table(title=name, title_style=f"bold black on {AMBER}", title_justify="left",
                       header_style=f"bold {AMBER}", border_style=AMBER_DIM, expand=True)
            cols = list(df.columns)[:9]
            for c in cols:
                tb.add_column(str(c).upper().replace("_", " "), overflow="fold")
            for _, row in df[cols].iterrows():
                tb.add_row(*[_fmt_cell(v) for v in row.values], style=WHITE)
            tables.append(tb)
        self.call_from_thread(self.query_one("#cb", Static).update, Group(*tables))
