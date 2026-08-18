# Stock Screener

A Streamlit-based screener for the Nifty 500 or S&P 500. This starter configuration screens the first 50 symbols alphabetically from the selected universe.

## Features
- Select market: India or US
- Filter by:
  - P/E < 20
  - Latest-session volume > 2x the prior 20-session average
  - RSI > 50
- Sort top-ranked candidates by volume breakout and momentum
- Display results in a simple UI

## Setup
```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python -m streamlit run app.py --server.port 8501
```

## Notes
- Open http://localhost:8501 after starting the server.
- The UI refreshes at least 90 seconds apart. Use **Refresh now** to clear the short-lived screen cache.
- Symbol universes are cached daily. Price history is downloaded in batches of 40, and P/E metadata is queried only after technical filters pass (at most 50 lookups, 250 ms apart).
- If the Nifty Indices host is blocked by a network policy, the app automatically screens its bundled 50-stock Nifty fallback and displays a warning.
- Yahoo Finance data availability and exchange delay vary; the app is near-real-time, not a guaranteed real-time feed.
