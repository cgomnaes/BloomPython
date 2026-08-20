# Strategy: same names, better mix

**Name:** Fundamental-first relative-strength overlay  
**Job:** Measure extra value from *trading* on top of *stock picking*, without changing the club’s research universe.

Educational example. Not a recommendation to buy or sell anything. The sample period (Jan 2022–Dec 2025) includes a bear year and a very strong mega-cap / AI tape. Results can flip in a different regime.

---

## Capital split

| Sleeve | Weight | Owner | What it does |
|---|---|---|---|
| Core | 75% | Club research | Equal-weight buy-and-hold of every approved name |
| Tactical | 25% | Written overlay | Once a month, equal-weight the **top 4** names in that same list by **63-trading-day total return** |
| Cash | residual | Rules | Only idle cash inside the tactical sleeve if a ranking cannot be computed; core stays invested |

No shorts. No leverage. No names outside the researched book.

On an $80,000 illustration book (eight $10,000 core ideas conceptually, then 75/25 at portfolio level):

- $60,000 stays in “own all the picks.”
- $20,000 rotates monthly among the four strongest picks.

---

## Why this is a trading overlay, not a new stock-picking process

Stock picking answers “is this business worth a slot in the book?”  
The overlay answers “of the businesses we already like, which ones are in gear *this month*?”

If the club loves Johnson & Johnson and it is a laggard, the core still holds it. The satellite simply does not overweight it until relative strength returns. That is the political and intellectual compromise.

---

## Tactical sleeve rules (the actual strategy)

**Universe:** the club’s current long ideas. In the sample workbook: AAPL, MSFT, NVDA, JNJ, XOM, META, JPM, UNH.

**Signal (computed after the close of the last session of each month):**

1. For each name, compute total return over the prior **63 trading days** (~3 months).  
2. Rank descending.  
3. Next session, the 25% sleeve is equal-weight the **top 4**.  
4. Names ranked 5–8 get **zero** satellite weight (they still sit in the 75% core).  
5. Hold until the next monthly rebalance. No intra-month discretion.

**Costs:** subtract **10 basis points** of the sleeve’s two-way turnover at each rebalance (conservative for a liquid US large-cap list). The dashboard shows results with and without this haircut.

**Ties:** if two names print the same 63-day return, keep the existing holding if it is one of them; otherwise take alphabetical ticker as a boring tie-break so nobody “picks.”

**New initiation / graduation:** when the club adds or drops a name, the core equal-weights the new list immediately; the satellite uses the new list at the *next* monthly date (no emergency reshuffle unless the name is delisted).

---

## Optional add-on A — two-ticket core entry

For **new** buys only (not the whole book every day):

- Buy **50%** of the intended core line at the next close after approval.
- Place a limit for the other **50%** at **6% below** the approval price, good for **15 trading days**.
- If unfilled, buy the remainder at the close on day 15.

This is execution, not a view. It often improves average cost when a name dips after a pitch. It *hurts* when a name gaps up and never looks back (see XOM in the sample). Report both.

---

## Optional add-on B — more active weekly sleeve (paper only at first)

Same idea, shorter clock:

- Rank by **21-trading-day** return.
- Rebalance **weekly**.
- Still top 4 of the club list, 25% sleeve.

This scratches a short-term itch. Costs bite harder. The sample workbook shows that after a 10 bps haircut, weekly extra value shrinks a lot versus monthly. That is the lesson, not a bug.

---

## What we explicitly do *not* do in v1

- Day trading, options, or leverage  
- Shorting names the club researched as longs  
- Averaging down on a broken thesis with satellite cash  
- Changing weights because of a tweet, a chart pattern, or a hunch  
- Using the overlay to sneak in tickers that failed the research vote

---

## How “additional value from trading” is defined

This is the whole point of the spreadsheet.

Let  
- \(R_{\text{BH}}\) = equal-weight buy-and-hold return of the club picks  
- \(R_{\text{SPY}}\) = S&P 500 (or the club’s official benchmark)  
- \(R_{\text{RS}}\) = tactical sleeve return after costs  
- \(w\) = tactical weight (0.25)  
- \(R_{\text{OV}} = (1-w)\,R_{\text{BH}} + w\,R_{\text{RS}}\)

Then, in dollars on starting capital \(C\):

| Line | Formula | Meaning |
|---|---|---|
| Picking value | \(C \times (R_{\text{BH}} - R_{\text{SPY}})\) | Research edge versus the index |
| Trading value | \(C \times (R_{\text{OV}} - R_{\text{BH}})\) which equals \(C \times w \times (R_{\text{RS}} - R_{\text{BH}})\) | Extra (or lost) value from the overlay |
| Combined vs index | Picking value + trading value | What a treasurer actually feels |

If trading value is negative, the overlay failed *even if the whole book beat the S&P*. That is the intellectually honest test. Beating SPY can hide a sleeve that only rode the club’s picks.

---

## Sample illustration (not a live result)

Starting capital **$80,000**, 8 large-cap names, **2022-01-03 → 2025-12-31**, monthly top-4 / 63-day overlay, 10 bps sleeve turnover cost, 75/25 split.

These figures are rebuilt by `tools/build_overlay_workbook.py` from Yahoo-adjusted prices. They will move if data vendors revise prints. Treat them as a teaching copy.

Typical shape of that rebuilt sample (Yahoo split-adjusted closes; treat as a teaching copy, not a live track record):

- S&P 500 (SPY): **+50.9%** → $80,000 grows to about **$120,700**
- Stock picking (equal-weight 8 names, buy-and-hold): **+113.6%** → about **$170,900**
- **Picking value: about $50,200** (research vs the index)
- Overlay 75/25 after 10 bps satellite costs: **+134.1%** → about **$187,300**
- **Trading value: about $16,400** (overlay vs holding the same picks)

Drawdowns remain real; this is not a hedge. A weekly 21-day version added less after costs — activity is not a virtue. Open the Dashboard tab for the exact rebuilt dollars.

---

## Risk, kill switch, operations

**Risk**

- Concentration: the satellite is 4 names, not 8. Core caps how painful that is.  
- Regime risk: momentum looks smart in trends and dumb in sharp rotations (value jumps, factor flips).  
- Single-name risk: a top-ranked name can still gap down. No overlay removes that.

**Kill switch (write into club minutes)**

Sunset the live sleeve if, after one full semester:

- trading value &lt; **−3 percentage points**, **and**  
- overlay max drawdown is not at least somewhat better than buy-and-hold,

**or** if anyone places a discretionary satellite trade that is not on the ranking sheet.

**Operations**

1. Last session of the month: snapshot 63-day returns (Ranking tab).  
2. Two members sign the ranking printout.  
3. Next open: rebalance the 25% sleeve toward 6.25% × 4 names (25%/4).  
4. Log turnover and estimated commissions on the Blotter tab.  
5. Dashboard is the only slide in the monthly review.

---

## Worked intuition (so the room can sanity-check you)

Suppose over a year the equal-weight book is **+20%** and SPY is **+10%**.

Picking value on $80,000 = \(80{,}000 \times 10\% = \$8{,}000\).

If the satellite does **+32%** after costs, trading value = \(80{,}000 \times 0.25 \times (32\%-20\%) = \$2{,}400\).

If the satellite only does **+12%**, trading value = **−$1,600**. You report the loss and you shrink or stop. That is the whole culture change: trading is a line item, not a personality.
