"""Built-in symbol list for instant search suggestions (Yahoo Finance symbols).

Live search through OpenBB/Yahoo adds anything that isn't here; this list just makes the
common names appear immediately and work offline.
"""
from __future__ import annotations

import re

# (symbol, name, kind)
SYMBOLS: list[tuple[str, str, str]] = [
    # --- US mega / large caps
    ("AAPL", "Apple Inc.", "US equity"), ("MSFT", "Microsoft Corp.", "US equity"),
    ("NVDA", "NVIDIA Corp.", "US equity"), ("AMZN", "Amazon.com Inc.", "US equity"),
    ("GOOGL", "Alphabet Inc. Class A", "US equity"), ("GOOG", "Alphabet Inc. Class C", "US equity"),
    ("META", "Meta Platforms Inc.", "US equity"), ("TSLA", "Tesla Inc.", "US equity"),
    ("BRK-B", "Berkshire Hathaway Class B", "US equity"), ("AVGO", "Broadcom Inc.", "US equity"),
    ("LLY", "Eli Lilly and Co.", "US equity"), ("JPM", "JPMorgan Chase & Co.", "US equity"),
    ("V", "Visa Inc.", "US equity"), ("MA", "Mastercard Inc.", "US equity"),
    ("UNH", "UnitedHealth Group", "US equity"), ("XOM", "Exxon Mobil Corp.", "US equity"),
    ("WMT", "Walmart Inc.", "US equity"), ("JNJ", "Johnson & Johnson", "US equity"),
    ("PG", "Procter & Gamble Co.", "US equity"), ("HD", "Home Depot Inc.", "US equity"),
    ("COST", "Costco Wholesale Corp.", "US equity"), ("ORCL", "Oracle Corp.", "US equity"),
    ("NFLX", "Netflix Inc.", "US equity"), ("ABBV", "AbbVie Inc.", "US equity"),
    ("BAC", "Bank of America Corp.", "US equity"), ("KO", "Coca-Cola Co.", "US equity"),
    ("PEP", "PepsiCo Inc.", "US equity"), ("CRM", "Salesforce Inc.", "US equity"),
    ("AMD", "Advanced Micro Devices", "US equity"), ("ADBE", "Adobe Inc.", "US equity"),
    ("CVX", "Chevron Corp.", "US equity"), ("MRK", "Merck & Co.", "US equity"),
    ("TMO", "Thermo Fisher Scientific", "US equity"), ("CSCO", "Cisco Systems Inc.", "US equity"),
    ("ACN", "Accenture plc", "US equity"), ("MCD", "McDonald's Corp.", "US equity"),
    ("ABT", "Abbott Laboratories", "US equity"), ("LIN", "Linde plc", "US equity"),
    ("WFC", "Wells Fargo & Co.", "US equity"), ("DIS", "Walt Disney Co.", "US equity"),
    ("INTU", "Intuit Inc.", "US equity"), ("IBM", "International Business Machines", "US equity"),
    ("QCOM", "Qualcomm Inc.", "US equity"), ("TXN", "Texas Instruments", "US equity"),
    ("GE", "GE Aerospace", "US equity"), ("CAT", "Caterpillar Inc.", "US equity"),
    ("NOW", "ServiceNow Inc.", "US equity"), ("AMAT", "Applied Materials", "US equity"),
    ("PM", "Philip Morris International", "US equity"), ("VZ", "Verizon Communications", "US equity"),
    ("T", "AT&T Inc.", "US equity"), ("PFE", "Pfizer Inc.", "US equity"),
    ("ISRG", "Intuitive Surgical", "US equity"), ("GS", "Goldman Sachs Group", "US equity"),
    ("MS", "Morgan Stanley", "US equity"), ("C", "Citigroup Inc.", "US equity"),
    ("AXP", "American Express Co.", "US equity"), ("BLK", "BlackRock Inc.", "US equity"),
    ("SCHW", "Charles Schwab Corp.", "US equity"), ("UBER", "Uber Technologies", "US equity"),
    ("ABNB", "Airbnb Inc.", "US equity"), ("BKNG", "Booking Holdings", "US equity"),
    ("NKE", "Nike Inc.", "US equity"), ("SBUX", "Starbucks Corp.", "US equity"),
    ("BA", "Boeing Co.", "US equity"), ("LMT", "Lockheed Martin", "US equity"),
    ("RTX", "RTX Corp.", "US equity"), ("HON", "Honeywell International", "US equity"),
    ("UPS", "United Parcel Service", "US equity"), ("F", "Ford Motor Co.", "US equity"),
    ("GM", "General Motors Co.", "US equity"), ("RIVN", "Rivian Automotive", "US equity"),
    ("LCID", "Lucid Group", "US equity"), ("INTC", "Intel Corp.", "US equity"),
    ("MU", "Micron Technology", "US equity"), ("LRCX", "Lam Research", "US equity"),
    ("KLAC", "KLA Corp.", "US equity"), ("ARM", "Arm Holdings plc", "US equity"),
    ("SMCI", "Super Micro Computer", "US equity"), ("MRVL", "Marvell Technology", "US equity"),
    ("ASML", "ASML Holding N.V.", "US equity"), ("TSM", "Taiwan Semiconductor (ADR)", "US equity"),
    ("PLTR", "Palantir Technologies", "US equity"), ("SNOW", "Snowflake Inc.", "US equity"),
    ("CRWD", "CrowdStrike Holdings", "US equity"), ("PANW", "Palo Alto Networks", "US equity"),
    ("NET", "Cloudflare Inc.", "US equity"), ("DDOG", "Datadog Inc.", "US equity"),
    ("SHOP", "Shopify Inc.", "US equity"), ("SQ", "Block Inc.", "US equity"),
    ("PYPL", "PayPal Holdings", "US equity"), ("COIN", "Coinbase Global", "US equity"),
    ("HOOD", "Robinhood Markets", "US equity"), ("SOFI", "SoFi Technologies", "US equity"),
    ("MSTR", "MicroStrategy (Strategy)", "US equity"), ("SPOT", "Spotify Technology", "US equity"),
    ("RBLX", "Roblox Corp.", "US equity"), ("DASH", "DoorDash Inc.", "US equity"),
    ("ZM", "Zoom Communications", "US equity"), ("BABA", "Alibaba Group (ADR)", "US equity"),
    ("PDD", "PDD Holdings (Temu)", "US equity"), ("JD", "JD.com (ADR)", "US equity"),
    ("BIDU", "Baidu (ADR)", "US equity"), ("NIO", "NIO Inc. (ADR)", "US equity"),
    ("SONY", "Sony Group (ADR)", "US equity"), ("TM", "Toyota Motor (ADR)", "US equity"),
    ("NVO", "Novo Nordisk (ADR)", "US equity"), ("SAP", "SAP SE (ADR)", "US equity"),
    ("MRNA", "Moderna Inc.", "US equity"), ("GILD", "Gilead Sciences", "US equity"),
    ("AMGN", "Amgen Inc.", "US equity"), ("CVS", "CVS Health Corp.", "US equity"),
    ("TGT", "Target Corp.", "US equity"), ("LOW", "Lowe's Companies", "US equity"),
    ("DE", "Deere & Co.", "US equity"), ("NEE", "NextEra Energy", "US equity"),
    ("OXY", "Occidental Petroleum", "US equity"), ("COP", "ConocoPhillips", "US equity"),
    ("GME", "GameStop Corp.", "US equity"), ("AMC", "AMC Entertainment", "US equity"),
    # --- ETFs
    ("SPY", "SPDR S&P 500 ETF", "ETF"), ("VOO", "Vanguard S&P 500 ETF", "ETF"),
    ("QQQ", "Invesco QQQ (Nasdaq 100) ETF", "ETF"), ("DIA", "SPDR Dow Jones ETF", "ETF"),
    ("IWM", "iShares Russell 2000 ETF", "ETF"), ("VTI", "Vanguard Total Stock Market ETF", "ETF"),
    ("TLT", "iShares 20+ Year Treasury ETF", "ETF"), ("GLD", "SPDR Gold Shares", "ETF"),
    ("SLV", "iShares Silver Trust", "ETF"), ("USO", "United States Oil Fund", "ETF"),
    ("ARKK", "ARK Innovation ETF", "ETF"), ("SOXX", "iShares Semiconductor ETF", "ETF"),
    ("SMH", "VanEck Semiconductor ETF", "ETF"), ("EEM", "iShares MSCI Emerging Markets ETF", "ETF"),
    ("IBIT", "iShares Bitcoin Trust", "ETF"), ("TQQQ", "ProShares UltraPro QQQ", "ETF"),
    ("XLK", "Technology Select Sector SPDR", "ETF"), ("XLF", "Financial Select Sector SPDR", "ETF"),
    ("XLE", "Energy Select Sector SPDR", "ETF"), ("XLV", "Health Care Select Sector SPDR", "ETF"),
    # --- indices
    ("^GSPC", "S&P 500 Index", "index"), ("^NDX", "Nasdaq 100 Index", "index"),
    ("^IXIC", "Nasdaq Composite", "index"), ("^DJI", "Dow Jones Industrial Average", "index"),
    ("^RUT", "Russell 2000 Index", "index"), ("^VIX", "CBOE Volatility Index (VIX)", "index"),
    ("^STOXX50E", "Euro Stoxx 50", "index"), ("^FTSE", "FTSE 100", "index"),
    ("^GDAXI", "DAX", "index"), ("^FCHI", "CAC 40", "index"), ("^N225", "Nikkei 225", "index"),
    ("^HSI", "Hang Seng Index", "index"), ("000001.SS", "Shanghai Composite", "index"),
    ("^KS11", "KOSPI", "index"), ("^SET.BK", "SET Index (Thailand)", "index"),
    ("^BSESN", "BSE Sensex (India)", "index"), ("^AXJO", "S&P/ASX 200", "index"),
    ("^TNX", "US 10-Year Treasury Yield", "index"),
    # --- Thailand (SET)
    ("PTT.BK", "PTT Public Co.", "Thai equity"), ("PTTEP.BK", "PTT Exploration and Production", "Thai equity"),
    ("AOT.BK", "Airports of Thailand", "Thai equity"), ("CPALL.BK", "CP All (7-Eleven Thailand)", "Thai equity"),
    ("ADVANC.BK", "Advanced Info Service (AIS)", "Thai equity"), ("KBANK.BK", "Kasikornbank", "Thai equity"),
    ("SCB.BK", "SCB X", "Thai equity"), ("BBL.BK", "Bangkok Bank", "Thai equity"),
    ("KTB.BK", "Krung Thai Bank", "Thai equity"), ("DELTA.BK", "Delta Electronics (Thailand)", "Thai equity"),
    ("GULF.BK", "Gulf Development", "Thai equity"), ("BDMS.BK", "Bangkok Dusit Medical Services", "Thai equity"),
    ("SCC.BK", "Siam Cement Group", "Thai equity"), ("CPN.BK", "Central Pattana", "Thai equity"),
    ("TRUE.BK", "True Corp.", "Thai equity"), ("MINT.BK", "Minor International", "Thai equity"),
    ("CRC.BK", "Central Retail Corp.", "Thai equity"), ("BH.BK", "Bumrungrad Hospital", "Thai equity"),
    ("IVL.BK", "Indorama Ventures", "Thai equity"), ("TOP.BK", "Thai Oil", "Thai equity"),
    # --- other Asia
    ("7203.T", "Toyota Motor (Tokyo)", "JP equity"), ("6758.T", "Sony Group (Tokyo)", "JP equity"),
    ("9984.T", "SoftBank Group (Tokyo)", "JP equity"), ("0700.HK", "Tencent Holdings (HK)", "HK equity"),
    ("9988.HK", "Alibaba Group (HK)", "HK equity"), ("2330.TW", "TSMC (Taiwan)", "TW equity"),
    ("005930.KS", "Samsung Electronics (Korea)", "KR equity"), ("D05.SI", "DBS Group (Singapore)", "SG equity"),
    # --- FX, commodities
    ("EURUSD=X", "Euro / US Dollar", "FX"), ("JPY=X", "US Dollar / Japanese Yen", "FX"),
    ("GBPUSD=X", "British Pound / US Dollar", "FX"), ("THB=X", "US Dollar / Thai Baht", "FX"),
    ("CNY=X", "US Dollar / Chinese Yuan", "FX"), ("DX-Y.NYB", "US Dollar Index (DXY)", "FX"),
    ("GC=F", "Gold futures", "commodity"), ("SI=F", "Silver futures", "commodity"),
    ("CL=F", "WTI crude oil futures", "commodity"), ("BZ=F", "Brent crude oil futures", "commodity"),
    ("NG=F", "Natural gas futures", "commodity"), ("HG=F", "Copper futures", "commodity"),
    # --- crypto
    ("BTC-USD", "Bitcoin (Yahoo)", "crypto"), ("ETH-USD", "Ethereum (Yahoo)", "crypto"),
    ("SOL-USD", "Solana (Yahoo)", "crypto"), ("XRP-USD", "XRP (Yahoo)", "crypto"),
    ("DOGE-USD", "Dogecoin (Yahoo)", "crypto"), ("BTC/USDT", "Bitcoin / Tether (Binance)", "crypto"),
    ("ETH/USDT", "Ethereum / Tether (Binance)", "crypto"), ("SOL/USDT", "Solana / Tether (Binance)", "crypto"),
]

_BY_SYMBOL = {s: (s, n, k) for s, n, k in SYMBOLS}
TICKER_RE = re.compile(r"^[\^A-Z0-9][A-Z0-9.\-=/^]{0,14}$")


def lookup(symbol: str) -> tuple[str, str, str] | None:
    return _BY_SYMBOL.get(symbol.upper())


def local_search(query: str, limit: int = 8) -> list[tuple[str, str, str]]:
    """Rank built-in symbols: exact ticker, ticker prefix, name word prefix, name substring."""
    q = query.strip().upper()
    if not q:
        return []
    scored = []
    for sym, name, kind in SYMBOLS:
        s, n = sym.upper(), name.upper()
        bare = s.split(".")[0].lstrip("^")
        words = re.split(r"[\s().,/&-]+", n)
        if s == q or bare == q:
            score = 0
        elif s.startswith(q) or bare.startswith(q):
            score = 1 + len(s) / 100
        elif n.startswith(q):
            score = 2
        elif any(w.startswith(q) for w in words):
            score = 3
        elif q in n:
            score = 4
        else:
            continue
        scored.append((score, sym, name, kind))
    scored.sort()
    return [(s, n, k) for _, s, n, k in scored[:limit]]


def resolve(query: str, results: list[tuple[str, str, str]]) -> str | None:
    """What to load when ENTER is pressed on free text. None = run exactly as typed.

    'NVDA' (exact ticker) or an unknown ticker 'ABCD' -> None (as typed)
    'PTT'  -> 'PTT.BK' (same ticker on its home exchange)
    'apple', 'kasikorn', 'bank of america' -> best name match
    """
    q = query.strip().upper()
    if not q or not results:
        return None
    if any(q == s.upper() for s, _, _ in results):
        return None
    for s, _, _ in results:
        if q == s.upper().split(".")[0].lstrip("^"):
            return s
    if any(q in n.upper() for _, n, _ in results):
        return results[0][0]
    return None
