# Trading overlay on top of stock picking

Materials for a college investing club that does **fundamental analysis**, with a junior member who thinks in **shorter-term trades**.

The point is not to replace research with charts. The point is to pitch a **rules-based 25% satellite** on the *same names the club already picked*, and to **measure** whether trading added dollars versus just holding those picks.

| Piece | Path |
|---|---|
| How to pitch it (read this first) | [docs/pitch-guide.md](docs/pitch-guide.md) |
| Written strategy + kill switch | [docs/strategy-rules.md](docs/strategy-rules.md) |
| Spreadsheet | [spreadsheets/Trading_Overlay_Value_Added.xlsx](spreadsheets/Trading_Overlay_Value_Added.xlsx) |
| Rebuild the workbook | `python3 tools/build_overlay_workbook.py` |

Educational example only. Not investment advice. The sample book is eight liquid US large caps from 3 Jan 2022 to 31 Dec 2025. That window includes 2022’s drawdown and a powerful winner-led tape afterward. A different decade, a different list, or real-world frictions can change the sign of “trading value.”

## Sample scoreboard (teaching copy)

On **$80,000**, 75% buy-and-hold + 25% monthly top-4 / 3-month relative strength, **10 bps** satellite costs:

| Line | Result |
|---|---|
| S&P 500 | +50.9% |
| Stock picking (hold the 8 names) | +113.6% |
| **Picking value** | **~$50,200** |
| Overlay after costs | +134.1% |
| **Trading value** (overlay minus holding the same names) | **~$16,400** |

Picking did most of the work. Trading still has its own signed line. That split is the pitch.

## What the spreadsheet answers

On one Dashboard:

1. **Picking value** — buy-and-hold of the club names minus the S&P 500.  
2. **Trading value** — overlay (75% hold everything + 25% monthly top-4 relative strength) minus that same buy-and-hold.  
3. Combined extra versus the index.

If trading value is negative, the overlay lost *even if the book beat the S&P*. That is the test a fundamental club should insist on.

## Rebuild

```bash
python3 -m pip install -r requirements.txt
python3 tools/build_overlay_workbook.py
```

Prices are cached in `data/sample_prices.csv`. Pass `--download` to refresh from Yahoo Finance.
