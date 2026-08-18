"""Near-real-time value/momentum stock screener powered by Yahoo Finance."""

from __future__ import annotations

import time
from io import StringIO
from pathlib import Path
from typing import Iterable

import numpy as np
import pandas as pd
import requests
import streamlit as st
import yfinance as yf
from streamlit_autorefresh import st_autorefresh

st.set_page_config(page_title="Stock Screener", page_icon="S", layout="wide")

# yfinance's normal per-user cache can be read-only in a sandboxed Windows process.
YFINANCE_CACHE_DIR = Path(__file__).parent / ".yfinance-cache"
YFINANCE_CACHE_DIR.mkdir(exist_ok=True)
yf.cache.set_cache_location(str(YFINANCE_CACHE_DIR))

NIFTY_500_URL = "https://www.niftyindices.com/IndexConstituent/ind_nifty500list.csv"
SP500_URL = "https://en.wikipedia.org/wiki/List_of_S%26P_500_companies"
REQUEST_TIMEOUT_SECONDS = 20
UNIVERSE_SAMPLE_SIZE = 50
HISTORY_BATCH_SIZE = 40
METADATA_LOOKUP_LIMIT = UNIVERSE_SAMPLE_SIZE
METADATA_PAUSE_SECONDS = 0.25

# Used only when a constituent source is blocked or temporarily unavailable.
FALLBACK_UNIVERSES = {
    "India (Nifty 500)": [
        "ADANIENT.NS", "ADANIPORTS.NS", "APOLLOHOSP.NS", "AXISBANK.NS", "BAJAJ-AUTO.NS",
        "BAJAJFINSV.NS", "BAJFINANCE.NS", "BEL.NS", "BHARTIARTL.NS", "BRITANNIA.NS",
        "CIPLA.NS", "COALINDIA.NS", "DIVISLAB.NS", "DRREDDY.NS", "EICHERMOT.NS",
        "GRASIM.NS", "HAL.NS", "HCLTECH.NS", "HDFCBANK.NS", "HINDALCO.NS",
        "HINDUNILVR.NS", "HEROMOTOCO.NS", "ICICIBANK.NS", "INDUSINDBK.NS", "INFY.NS",
        "ITC.NS", "JIOFIN.NS", "JSWSTEEL.NS", "KOTAKBANK.NS", "LT.NS", "M&M.NS",
        "MARUTI.NS", "NESTLEIND.NS", "NTPC.NS", "ONGC.NS", "POWERGRID.NS", "RELIANCE.NS",
        "SBIN.NS", "SHRIRAMFIN.NS", "SIEMENS.NS", "SUNPHARMA.NS", "TATACONSUM.NS",
        "TATAMOTORS.NS", "TATASTEEL.NS", "TCS.NS", "TECHM.NS", "TITAN.NS", "TRENT.NS",
        "ULTRACEMCO.NS", "WIPRO.NS",
    ],
}


def batches(items: Iterable[str], size: int) -> Iterable[list[str]]:
    items = list(items)
    for start in range(0, len(items), size):
        yield items[start : start + size]


@st.cache_data(ttl=24 * 60 * 60, show_spinner=False)
def load_market_universe(market: str) -> tuple[list[str], bool]:
    """Load a constituent source, falling back to local sample symbols when blocked."""
    try:
        response = requests.get(
            NIFTY_500_URL if market == "India (Nifty 500)" else SP500_URL,
            timeout=REQUEST_TIMEOUT_SECONDS,
            headers={"User-Agent": "Mozilla/5.0 (stock-screener)"},
        )
        response.raise_for_status()
        if market == "India (Nifty 500)":
            constituents = pd.read_csv(StringIO(response.text))
            symbol_column = next((c for c in constituents.columns if c.strip().lower() == "symbol"), None)
            if symbol_column is None:
                raise ValueError("The Nifty 500 constituent file did not contain a Symbol column.")
            symbols = sorted(f"{symbol.strip()}.NS" for symbol in constituents[symbol_column].dropna())
        else:
            constituents = pd.read_html(StringIO(response.text), match="Symbol")[0]
            if "Symbol" not in constituents.columns:
                raise ValueError("The S&P 500 constituent table did not contain a Symbol column.")
            symbols = sorted(constituents["Symbol"].dropna().str.strip().str.replace(".", "-", regex=False))
        return symbols[:UNIVERSE_SAMPLE_SIZE], True
    except (requests.RequestException, ValueError, KeyError):
        fallback = FALLBACK_UNIVERSES.get(market)
        if fallback is None:
            raise
        return fallback[:UNIVERSE_SAMPLE_SIZE], False


def calculate_rsi(closes: pd.Series, period: int = 14) -> float:
    changes = closes.diff()
    average_gain = changes.clip(lower=0).ewm(alpha=1 / period, adjust=False, min_periods=period).mean()
    average_loss = (-changes.clip(upper=0)).ewm(alpha=1 / period, adjust=False, min_periods=period).mean()
    if average_loss.iloc[-1] == 0:
        return 100.0 if average_gain.iloc[-1] > 0 else np.nan
    relative_strength = average_gain.iloc[-1] / average_loss.iloc[-1]
    return float(100 - (100 / (1 + relative_strength)))


def ticker_history(download: pd.DataFrame, ticker: str, batch_size: int) -> pd.DataFrame:
    if download.empty:
        return pd.DataFrame()
    if isinstance(download.columns, pd.MultiIndex):
        if ticker not in download.columns.get_level_values(0):
            return pd.DataFrame()
        frame = download[ticker].copy()
    elif batch_size == 1:
        frame = download.copy()
    else:
        return pd.DataFrame()
    frame.columns = [str(column).lower() for column in frame.columns]
    return frame.dropna(how="all")


def technical_candidates(symbols: list[str]) -> tuple[list[dict[str, float | str]], dict[str, int]]:
    candidates: list[dict[str, float | str]] = []
    diagnostics = {"history_available": 0, "download_failures": 0, "technical_matches": 0}
    for _, batch in enumerate(batches(symbols, HISTORY_BATCH_SIZE), start=1):
        try:
            download = yf.download(batch, period="4mo", interval="1d", group_by="ticker", auto_adjust=False,
                                   progress=False, threads=False, timeout=REQUEST_TIMEOUT_SECONDS)
        except Exception:
            diagnostics["download_failures"] += len(batch)
            continue
        for ticker in batch:
            history = ticker_history(download, ticker, len(batch))
            if not {"close", "volume"}.issubset(history.columns):
                continue
            closes = pd.to_numeric(history["close"], errors="coerce").dropna()
            volumes = pd.to_numeric(history["volume"], errors="coerce").dropna()
            if len(closes) < 30 or len(volumes) < 21:
                continue
            diagnostics["history_available"] += 1
            average_volume = float(volumes.iloc[-21:-1].mean())
            volume_ratio = float(volumes.iloc[-1]) / average_volume if average_volume > 0 else 0.0
            rsi = calculate_rsi(closes)
            if volume_ratio > 2 and pd.notna(rsi) and rsi > 50:
                candidates.append({"Ticker": ticker, "Current Price": float(closes.iloc[-1]),
                                   "Volume Ratio": volume_ratio, "RSI": rsi})
    diagnostics["technical_matches"] = len(candidates)
    return candidates, diagnostics


def company_metadata(ticker: str) -> tuple[float, str]:
    try:
        info = yf.Ticker(ticker).get_info()
        value = info.get("trailingPE")
        name = info.get("longName") or info.get("shortName") or ticker
        return (float(value) if value is not None else np.nan), str(name)
    except Exception:
        return np.nan, ticker


@st.cache_data(ttl=90, show_spinner=False)
def screen_symbols(symbols: tuple[str, ...]) -> tuple[pd.DataFrame, pd.DataFrame, dict[str, int]]:
    technical, diagnostics = technical_candidates(list(symbols))
    technical.sort(key=lambda row: (float(row["Volume Ratio"]), float(row["RSI"])), reverse=True)
    results = []
    technical_details = []
    for candidate in technical[:METADATA_LOOKUP_LIMIT]:
        pe, company_name = company_metadata(str(candidate["Ticker"]))
        candidate = candidate.copy()
        candidate["Name"] = company_name
        candidate["P/E"] = pe
        technical_details.append(candidate)
        if pd.notna(pe) and pe < 20:
            results.append(candidate)
        time.sleep(METADATA_PAUSE_SECONDS)
    diagnostics["pe_checked"] = min(len(technical), METADATA_LOOKUP_LIMIT)
    detail_columns = ["Ticker", "Name", "Current Price", "P/E", "Volume Ratio", "RSI"]
    technical_frame = pd.DataFrame(technical_details, columns=detail_columns)
    if not results:
        return pd.DataFrame(columns=["Rank", *detail_columns]), technical_frame, diagnostics
    frame = pd.DataFrame(results).sort_values(["Volume Ratio", "RSI"], ascending=False).reset_index(drop=True)
    frame.insert(0, "Rank", frame.index + 1)
    return frame[["Rank", *detail_columns]], technical_frame, diagnostics


@st.cache_data(ttl=90, show_spinner=False)
def load_chart_history(ticker: str) -> pd.DataFrame:
    """Load a compact chart dataset for a technical-match ticker."""
    try:
        download = yf.download(
            ticker,
            period="4mo",
            interval="1d",
            group_by="ticker",
            auto_adjust=False,
            progress=False,
            threads=False,
            timeout=REQUEST_TIMEOUT_SECONDS,
        )
        history = ticker_history(download, ticker, 1)
        return history[["close", "volume"]].rename(columns={"close": "Close", "volume": "Volume"}).dropna()
    except Exception:
        return pd.DataFrame(columns=["Close", "Volume"])


def format_results(results: pd.DataFrame) -> pd.DataFrame:
    formatted = results.copy()
    for column in ("Current Price", "P/E", "Volume Ratio", "RSI"):
        formatted[column] = formatted[column].map(lambda value: "N/A" if pd.isna(value) else f"{value:,.2f}")
    return formatted


st.title("Momentum Value Stock Screener")
st.caption("Daily data from Yahoo Finance. This starter version screens 50 alphabetical symbols per universe.")
with st.sidebar:
    st.header("Screen settings")
    market = st.radio("Universe", ["India (Nifty 500)", "US (S&P 500)"], index=0)
    refresh_seconds = st.slider("Refresh every (seconds)", 90, 600, 120, 30)
    result_limit = st.slider("Results to display", 5, 50, 20, 5)
    refresh_now = st.button("Refresh now", use_container_width=True)
    st.caption("P/E < 20 | Volume > 2x prior 20-day average | RSI(14) > 50")

if refresh_now:
    screen_symbols.clear()
st_autorefresh(interval=refresh_seconds * 1000, key="screen_refresh")

try:
    with st.spinner(f"Loading {market} symbols..."):
        universe, using_live_universe = load_market_universe(market)
    status = st.status(f"Screening {len(universe):,} symbols", expanded=True)
    with status:
        results, technical_details, diagnostics = screen_symbols(tuple(universe))
    status.update(label=f"Screened {len(universe):,} symbols", state="complete", expanded=False)
except (requests.RequestException, ValueError, KeyError) as error:
    st.error(f"Could not load the {market} universe: {error}")
    st.stop()

if not using_live_universe:
    st.warning("The live Nifty constituent source is unavailable. Screening the bundled 50-stock Nifty sample.")

st.caption(
    f"Price history received: {diagnostics['history_available']}/{len(universe)} | "
    f"Technical matches: {diagnostics['technical_matches']} | "
    f"P/E checks: {diagnostics['pe_checked']}"
)

if results.empty:
    if diagnostics["history_available"] == 0:
        st.error("Yahoo Finance price history could not be downloaded. Check your network policy or firewall, then refresh.")
    else:
        st.info("No current matches met all three conditions. This is normal for a strict screen.")
else:
    left, right = st.columns(2)
    left.metric("Qualifying stocks", len(results))
    right.metric("Universe scanned", f"{len(universe):,}")
    st.dataframe(format_results(results.head(result_limit)), use_container_width=True, hide_index=True)

if not technical_details.empty:
    st.subheader("Technical Matches")
    st.caption("These stocks met the volume and RSI rules. A P/E of 20 or more (or unavailable) kept them out of the final ranked results.")
    st.dataframe(format_results(technical_details), use_container_width=True, hide_index=True)
    chart_ticker = st.selectbox("Chart technical match", technical_details["Ticker"].tolist())
    chart_data = load_chart_history(chart_ticker)
    if chart_data.empty:
        st.warning(f"Price history is unavailable for {chart_ticker}.")
    else:
        price_column, volume_column = st.columns(2)
        with price_column:
            st.caption(f"{chart_ticker} closing price")
            st.line_chart(chart_data, y="Close", height=280)
        with volume_column:
            st.caption(f"{chart_ticker} trading volume")
            st.bar_chart(chart_data, y="Volume", height=280)
st.caption(f"Last checked: {time.strftime('%Y-%m-%d %H:%M:%S')}")
