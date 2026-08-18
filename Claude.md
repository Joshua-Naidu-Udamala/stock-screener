# Claude Project Guide

## Project goal
Build a local Streamlit stock-screener UI for either the Nifty 500 or S&P 500. It uses Yahoo Finance price data and applies three strict filters:
- trailing P/E below 20
- latest-session volume above 2x the prior 20-session average
- RSI(14) above 50

## Implementation rules
- Nifty 500 symbols come from Nifty Indices' constituent CSV and get the `.NS` Yahoo suffix.
- S&P 500 symbols come from its current constituent table. Convert Yahoo's dotted share-class notation to a hyphen (for example, `BRK.B` to `BRK-B`).
- Sort every universe alphabetically and screen only its first 50 symbols until this limit is deliberately changed.
- If the Nifty constituent host is blocked, screen the bundled 50-symbol NSE fallback and show a visible warning rather than failing the app.
- Cache symbol universes for 24 hours.
- Download price history in batches of 40, with no concurrent download threads.
- Cache each screen pass for 90 seconds or longer. Do not lower the UI refresh floor below 90 seconds.
- Request individual Yahoo metadata only after technical filters pass; cap this at 50 names and pause 250 ms between calls.
- Do not promise real-time exchange quotes. Yahoo's intraday/session availability can be delayed.

## UI contract
- Market selector: `India (Nifty 500)` or `US (S&P 500)`.
- A manual refresh button and 90-600 second auto-refresh selector.
- Ranked table with ticker, current price, trailing P/E, volume ratio, and RSI.

## Local run command
```powershell
.\.venv\Scripts\python.exe -m streamlit run app.py --server.port 8501
```

## Verification checklist
- Install from `requirements.txt`.
- `python -m py_compile app.py` succeeds.
- Select each universe and verify its source loads.
- Confirm ranking is descending by volume ratio then RSI.
