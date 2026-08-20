#!/usr/bin/env python3
"""Build the club overlay workbook: picking value vs trading value."""

from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
import pandas as pd
import xlsxwriter

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
OUT = ROOT / "spreadsheets"
PRICE_CSV = DATA / "sample_prices.csv"
XLSX = OUT / "Trading_Overlay_Value_Added.xlsx"

TICKERS = ["AAPL", "MSFT", "NVDA", "JNJ", "XOM", "META", "JPM", "UNH"]
BENCHMARK = "SPY"
PICK_DATE = pd.Timestamp("2022-01-03")
END_DATE = pd.Timestamp("2025-12-31")
LOOKBACK = 63
TOP_N = 4
CORE_W = 0.75
TAC_W = 0.25
COST_BPS = 10
STARTING_CAPITAL = 80_000.0
STAGED_DIP = 0.06
STAGED_WAIT = 15

NAVY = "#1B365D"
BLUE = "#2E75B6"
GREEN = "#548235"
ORANGE = "#C45911"
GOLD = "#BF8F00"
GRAY = "#7F7F7F"
RED = "#C00000"
LIGHT = "#F4F6F8"
WHITE = "#FFFFFF"


def download_prices() -> pd.DataFrame:
    import yfinance as yf

    tickers = TICKERS + [BENCHMARK]
    raw = yf.download(
        tickers,
        start="2021-06-01",
        end="2026-01-02",
        auto_adjust=True,
        progress=False,
    )
    close = raw["Close"].copy()
    close.columns.name = None
    close.index.name = "Date"
    close = close[tickers]
    close = close.dropna(how="any")
    DATA.mkdir(parents=True, exist_ok=True)
    close.to_csv(PRICE_CSV)
    return close


def load_prices(force_download: bool) -> pd.DataFrame:
    if force_download or not PRICE_CSV.exists():
        return download_prices()
    df = pd.read_csv(PRICE_CSV, parse_dates=["Date"], index_col="Date")
    return df.sort_index()


def max_drawdown(r: pd.Series) -> float:
    eq = (1 + r).cumprod()
    return float((eq / eq.cummax() - 1).min())


def perf_stats(r: pd.Series) -> dict:
    r = r.dropna()
    eq = (1 + r).cumprod()
    n = len(r)
    total = float(eq.iloc[-1] - 1)
    cagr = float(eq.iloc[-1] ** (252 / n) - 1) if n else np.nan
    vol = float(r.std() * np.sqrt(252)) if n > 1 else np.nan
    sharpe = float(r.mean() * 252 / vol) if vol else np.nan
    dd = max_drawdown(r)
    calmar = float(cagr / abs(dd)) if dd else np.nan
    return {
        "total": total,
        "cagr": cagr,
        "vol": vol,
        "sharpe": sharpe,
        "maxdd": dd,
        "calmar": calmar,
        "equity": eq,
        "end_mult": float(eq.iloc[-1]),
    }


def month_rebalance_mask(index: pd.DatetimeIndex) -> pd.Series:
    months = pd.Series(index.month, index=index)
    years = pd.Series(index.year, index=index)
    key = years * 100 + months
    mask = key != key.shift(1)
    mask.iloc[0] = True
    return mask


def week_rebalance_mask(index: pd.DatetimeIndex) -> pd.Series:
    iso = index.isocalendar()
    key = iso.year.astype(int) * 100 + iso.week.astype(int)
    key = pd.Series(key, index=index)
    mask = key != key.shift(1)
    mask.iloc[0] = True
    return mask


def relative_strength_weights(
    px: pd.DataFrame, lookback: int, top_n: int, freq: str
) -> tuple[pd.DataFrame, pd.DataFrame, list[pd.Timestamp]]:
    mom = px.pct_change(lookback)
    mask = month_rebalance_mask(px.index) if freq == "M" else week_rebalance_mask(px.index)
    ranks = mom.rank(axis=1, ascending=False, method="min")
    weights = pd.DataFrame(0.0, index=px.index, columns=px.columns)
    rank_hist = pd.DataFrame(index=px.index, columns=px.columns, dtype=float)
    current: list[str] | None = None
    reb_dates: list[pd.Timestamp] = []
    for dt in px.index:
        if bool(mask.loc[dt]):
            row = ranks.loc[dt]
            if row.notna().sum() >= top_n:
                current = list(row.nsmallest(top_n).index)
                reb_dates.append(dt)
                rank_hist.loc[dt] = row
        if current is not None:
            weights.loc[dt, current] = 1.0 / top_n
    return weights, rank_hist, reb_dates


def apply_cost(asset_ret: pd.Series, weights: pd.DataFrame, bps: float) -> pd.Series:
    turnover_one_way = weights.diff().abs().sum(axis=1) / 2.0
    cost = turnover_one_way.fillna(0.0) * (bps / 10_000.0)
    return asset_ret - cost


def staged_core_exposure(px: pd.DataFrame, dip: float, wait: int) -> tuple[pd.DataFrame, dict]:
    exp = pd.DataFrame(index=px.index, columns=px.columns, dtype=float)
    fills = {}
    p0 = px.iloc[0]
    for t in px.columns:
        limit = float(p0[t]) * (1 - dip)
        filled = False
        fill_px = None
        col = []
        for i, dt in enumerate(px.index):
            if i == 0:
                col.append(0.5)
                continue
            if not filled and (float(px.loc[dt, t]) <= limit or i >= wait):
                filled = True
                fill_px = float(px.loc[dt, t])
                col.append(1.0)
            elif filled:
                col.append(1.0)
            else:
                col.append(0.5)
        exp[t] = col
        avg = 0.5 * float(p0[t]) + 0.5 * fill_px
        fills[t] = {
            "pick": float(p0[t]),
            "second": fill_px,
            "avg": avg,
            "improvement": avg / float(p0[t]) - 1.0,
            "filled_on_dip": fill_px <= limit + 1e-9,
        }
    return exp, fills


def simulate(close: pd.DataFrame) -> dict:
    px_all = close[TICKERS]
    spy_all = close[BENCHMARK]
    hist = px_all.loc[:END_DATE].copy()
    px = hist.loc[hist.index >= PICK_DATE].copy()
    spy = spy_all.reindex(px.index)

    rets = px.pct_change()
    rets.iloc[0] = 0.0
    spy_r = spy.pct_change()
    spy_r.iloc[0] = 0.0
    bh = rets.mean(axis=1)

    # Rank on full history so the first months have a 63-day window.
    w_m_full, rank_m_full, reb_m_full = relative_strength_weights(hist, LOOKBACK, TOP_N, "M")
    w_m = w_m_full.reindex(px.index)
    rank_m = rank_m_full.reindex(px.index)
    reb_m = [d for d in reb_m_full if d >= PICK_DATE]
    w_m_lag = w_m.shift(1)
    # first row: equal weight until a lagged signal exists
    w_m_lag.iloc[0] = 1.0 / len(TICKERS)
    rs_m = (rets * w_m_lag).sum(axis=1)
    rs_m = rs_m.where(w_m_lag.sum(axis=1) > 0, bh)
    rs_m_cost = apply_cost(rs_m, w_m_lag, COST_BPS)
    ov = (1 - TAC_W) * bh + TAC_W * rs_m
    ov_cost = (1 - TAC_W) * bh + TAC_W * rs_m_cost

    w_w_full, _, reb_w_full = relative_strength_weights(hist, 21, TOP_N, "W")
    w_w = w_w_full.reindex(px.index)
    reb_w = [d for d in reb_w_full if d >= PICK_DATE]
    w_w_lag = w_w.shift(1)
    w_w_lag.iloc[0] = 1.0 / len(TICKERS)
    rs_w = (rets * w_w_lag).sum(axis=1)
    rs_w = rs_w.where(w_w_lag.sum(axis=1) > 0, bh)
    rs_w_cost = apply_cost(rs_w, w_w_lag, COST_BPS)
    ov_w_cost = (1 - TAC_W) * bh + TAC_W * rs_w_cost

    staged_exp, staged_fills = staged_core_exposure(px, STAGED_DIP, STAGED_WAIT)
    staged_lag = staged_exp.shift(1)
    staged_lag.iloc[0] = 0.5
    staged_r = (rets * staged_lag).mean(axis=1)
    ov_staged = (1 - TAC_W) * staged_r + TAC_W * rs_m_cost

    stats = {
        "SPY": perf_stats(spy_r),
        "BH": perf_stats(bh),
        "RS": perf_stats(rs_m),
        "RS_cost": perf_stats(rs_m_cost),
        "OV": perf_stats(ov),
        "OV_cost": perf_stats(ov_cost),
        "OV_weekly_cost": perf_stats(ov_w_cost),
        "STAGED": perf_stats(staged_r),
        "OV_staged": perf_stats(ov_staged),
        "RS_weekly_cost": perf_stats(rs_w_cost),
    }

    picking_ret = stats["BH"]["total"] - stats["SPY"]["total"]
    trading_ret = stats["OV_cost"]["total"] - stats["BH"]["total"]
    picking_dollars = STARTING_CAPITAL * picking_ret
    trading_dollars = STARTING_CAPITAL * trading_ret

    mom_hist = hist.pct_change(LOOKBACK)

    # monthly table
    monthly_rows = []
    for dt in reb_m:
        row = rank_m.loc[dt]
        if row.isna().all():
            continue
        top = list(row.nsmallest(TOP_N).index)
        monthly_rows.append(
            {
                "date": dt,
                "ranks": {t: float(row[t]) if pd.notna(row[t]) else np.nan for t in TICKERS},
                "mom": {t: float(mom_hist.loc[dt, t]) for t in TICKERS},
                "top": top,
            }
        )

    # rebalance trade log from lagged weights
    w_use = w_m_lag.copy()
    prev = w_use.iloc[0]
    trades = []
    for dt, cur in w_use.iloc[1:].iterrows():
        if (cur - prev).abs().sum() < 1e-12:
            prev = cur
            continue
        for t in TICKERS:
            dw = float(cur[t] - prev[t])
            if abs(dw) < 1e-12:
                continue
            trades.append(
                {
                    "date": dt,
                    "ticker": t,
                    "old_w": float(prev[t]),
                    "new_w": float(cur[t]),
                    "delta_w": dw,
                    "price": float(px.loc[dt, t]),
                }
            )
        prev = cur

    eq = pd.DataFrame(
        {
            "SPY": stats["SPY"]["equity"] * STARTING_CAPITAL,
            "BuyHold": stats["BH"]["equity"] * STARTING_CAPITAL,
            "Overlay": stats["OV_cost"]["equity"] * STARTING_CAPITAL,
        }
    )
    extra = eq["Overlay"] - eq["BuyHold"]

    name_stats = []
    for t in TICKERS:
        r = rets[t]
        s = perf_stats(r)
        sat_w = float(w_m_lag[t].mean())
        name_stats.append(
            {
                "ticker": t,
                "bh_total": s["total"],
                "cagr": s["cagr"],
                "maxdd": s["maxdd"],
                "avg_satellite_weight": sat_w,
                "days_in_satellite": int((w_m_lag[t] > 0).sum()),
            }
        )

    return {
        "px": px,
        "spy": spy,
        "rets": rets,
        "bh": bh,
        "w": w_m_lag,
        "stats": stats,
        "picking_ret": picking_ret,
        "trading_ret": trading_ret,
        "picking_dollars": picking_dollars,
        "trading_dollars": trading_dollars,
        "monthly_rows": monthly_rows,
        "trades": trades,
        "eq": eq,
        "extra": extra,
        "staged_fills": staged_fills,
        "name_stats": name_stats,
        "reb_m": reb_m,
        "n_weekly_reb": len(reb_w),
    }


def fmt_pct(x: float) -> str:
    return f"{x:.1%}"


def build_book(sim: dict) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    wb = xlsxwriter.Workbook(str(XLSX))

    f_title = wb.add_format(
        {"bold": True, "font_size": 22, "font_color": WHITE, "bg_color": NAVY, "valign": "vcenter"}
    )
    f_sub = wb.add_format(
        {"italic": True, "font_size": 11, "font_color": WHITE, "bg_color": NAVY, "valign": "vcenter"}
    )
    f_h = wb.add_format({"bold": True, "font_size": 13, "font_color": NAVY, "bottom": 2, "bottom_color": NAVY})
    f_label = wb.add_format({"bold": True, "font_color": NAVY})
    f_text = wb.add_format({"text_wrap": True, "valign": "top", "font_size": 11})
    f_text_g = wb.add_format({"text_wrap": True, "valign": "top", "font_size": 11, "bg_color": LIGHT})
    f_kpi_l = wb.add_format(
        {"bold": True, "font_size": 10, "font_color": WHITE, "bg_color": NAVY, "align": "center"}
    )
    f_kpi_pick = wb.add_format(
        {
            "bold": True,
            "font_size": 18,
            "font_color": WHITE,
            "bg_color": BLUE,
            "align": "center",
            "num_format": '"$"#,##0',
        }
    )
    f_kpi_trade = wb.add_format(
        {
            "bold": True,
            "font_size": 18,
            "font_color": WHITE,
            "bg_color": GREEN,
            "align": "center",
            "num_format": '"$"#,##0',
        }
    )
    f_kpi_tot = wb.add_format(
        {
            "bold": True,
            "font_size": 18,
            "font_color": WHITE,
            "bg_color": ORANGE,
            "align": "center",
            "num_format": '"$"#,##0',
        }
    )
    f_kpi_sub = wb.add_format({"italic": True, "font_size": 9, "align": "center", "font_color": GRAY})
    f_th = wb.add_format(
        {"bold": True, "font_color": WHITE, "bg_color": NAVY, "align": "center", "valign": "vcenter", "text_wrap": True}
    )
    f_td = wb.add_format({"align": "center", "valign": "vcenter"})
    f_td_l = wb.add_format({"align": "left", "valign": "vcenter"})
    f_money = wb.add_format({"num_format": "$#,##0", "align": "center"})
    f_money2 = wb.add_format({"num_format": "$#,##0.00", "align": "center"})
    f_pct = wb.add_format({"num_format": "0.0%", "align": "center"})
    f_pct2 = wb.add_format({"num_format": "0.00%", "align": "center"})
    f_num = wb.add_format({"num_format": "0.00", "align": "center"})
    f_date = wb.add_format({"num_format": "yyyy-mm-dd", "align": "center"})
    f_int = wb.add_format({"num_format": "0", "align": "center"})
    f_input = wb.add_format(
        {"num_format": "0.0%", "bg_color": "#FFF2CC", "border": 1, "align": "center", "bold": True}
    )
    f_input_m = wb.add_format(
        {"num_format": "$#,##0", "bg_color": "#FFF2CC", "border": 1, "align": "center", "bold": True}
    )
    f_input_n = wb.add_format({"bg_color": "#FFF2CC", "border": 1, "align": "center", "bold": True})
    f_out = wb.add_format({"num_format": "$#,##0", "bg_color": "#E2EFDA", "border": 1, "align": "center", "bold": True})
    f_out_pct = wb.add_format(
        {"num_format": "0.0%", "bg_color": "#E2EFDA", "border": 1, "align": "center", "bold": True}
    )
    f_warn = wb.add_format({"italic": True, "font_color": RED, "text_wrap": True})
    f_yes = wb.add_format({"bold": True, "font_color": GREEN, "align": "center"})
    f_no = wb.add_format({"font_color": GRAY, "align": "center"})
    f_note = wb.add_format({"italic": True, "font_size": 9, "font_color": GRAY, "text_wrap": True})
    f_step = wb.add_format({"bold": True, "bg_color": LIGHT, "font_color": NAVY})

    stats = sim["stats"]
    eq = sim["eq"]
    px = sim["px"]

    # ------------------------------------------------------------------ Cover
    cover = wb.add_worksheet("Cover")
    cover.hide_gridlines(2)
    cover.set_column("A:A", 3)
    cover.set_column("B:B", 92)
    cover.set_row(1, 32)
    cover.set_row(2, 20)
    cover.write("B2", "Same names, better mix", f_title)
    cover.write(
        "B3",
        "A rules-based trading overlay that sits on top of a fundamental investing club’s stock picks",
        f_sub,
    )
    cover.set_row(2, 22)
    cover.write(
        "B5",
        "This workbook is a meeting tool. It splits a portfolio’s extra return into two numbers a treasurer can argue about separately: (1) stock-picking value versus a benchmark, and (2) additional value from trading versus simply holding those same picks. A junior member who likes short-term trading can bring this instead of a personality.",
        f_text,
    )
    cover.set_row(5, 48)
    bullets = [
        "Core 75% — equal-weight buy-and-hold of the club’s researched names. Fundamentals still run the book.",
        "Tactical 25% — once a month, own the top 4 of those same names by 63-trading-day return. No new tickers, no shorts, no leverage.",
        "Trading value = overlay − buy-and-hold of the same names. If this line is negative, trading failed even if the book beat the S&P 500.",
        "Costs — 10 basis points of satellite turnover are subtracted. Weekly churn is shown as a cautionary variant.",
        "Kill switch — after one semester, sunset the live sleeve if trading value < −3 percentage points and drawdown is not clearly better.",
        "Not investment advice. Sample tape: 3 Jan 2022 – 31 Dec 2025, eight US large caps. Different regimes can flip the sign.",
    ]
    for i, b in enumerate(bullets):
        cover.write(6 + i, 1, f"•  {b}", f_text if i % 2 == 0 else f_text_g)
        cover.set_row(6 + i, 36)
    cover.write("B14", "Read the Pitch tab before the Dashboard if you are presenting to the club.", f_label)
    cover.write(
        "B16",
        "Tabs: Pitch · Dashboard · Rules · Parameters · Ranking (live) · Calculator (live) · Blotter (live) · Monthly holdings · Name stats · Rebalance log · Equity curve data · Prices",
        f_note,
    )

    # ------------------------------------------------------------------ Pitch
    pitch = wb.add_worksheet("Pitch")
    pitch.hide_gridlines(2)
    pitch.set_column("A:A", 3)
    pitch.set_column("B:B", 28)
    pitch.set_column("C:C", 78)
    pitch.merge_range("B2:C2", "3-minute pitch card  —  do not improvise the ask", f_title)
    pitch.set_row(1, 28)
    rows = [
        ("0:00  Shared goal", "Keep the club’s identity: own researched businesses. You are not here to retire DCF."),
        (
            "0:20  Proposal",
            "75% stays buy-and-hold of our names. 25% is a written satellite: monthly, top 4 of the same list by 3-month return. No discretion.",
        ),
        (
            "1:00  Why it is not gambling",
            "Fundamentals choose the pond. The overlay only ranks the fish. A laggard we love still sits in the core. We refuse to overweight it with satellite cash until it is in gear.",
        ),
        (
            "1:40  Scoreboard",
            "Picking value = our buy-and-hold − SPY. Trading value = overlay − our buy-and-hold. I want trading value as a signed line in the minutes, not a vibe.",
        ),
        (
            "2:20  The ask",
            "Paper-trade the 25% sleeve on the club’s real holdings for one semester. I run the sheet. Two people sign the monthly ranking. Hard sunset if trading value < −3 pp and drawdown is not better.",
        ),
        (
            "If they say you lack experience",
            "Agree immediately. That is why there is no gut. If it is not on the Ranking tab, it is not a trade.",
        ),
        (
            "If they say “market timing”",
            "Timing is in/out of the market. This is relative ranking inside names we already voted on. Core stays invested.",
        ),
        (
            "If they say “just scalp”",
            "Not in v1. Discretionary scalps are how inexperience becomes a hole. Use the Blotter later, after the satellite is green.",
        ),
    ]
    pitch.write(3, 1, "Clock / objection", f_th)
    pitch.write(3, 2, "Say this", f_th)
    for i, (a, b) in enumerate(rows):
        pitch.write(4 + i, 1, a, f_step)
        pitch.write(4 + i, 2, b, f_text)
        pitch.set_row(4 + i, 42)
    pitch.write(
        13,
        1,
        "Full script and objection table: docs/pitch-guide.md in this repo.",
        f_note,
    )

    # ------------------------------------------------------------------ Dashboard
    dash = wb.add_worksheet("Dashboard")
    dash.hide_gridlines(2)
    dash.set_column("A:A", 3)
    dash.set_column("B:B", 22)
    dash.set_column("C:G", 16)
    dash.set_column("H:N", 14)
    dash.merge_range("B2:G2", "Value added: stock picking vs trading overlay", f_title)
    dash.set_row(1, 28)
    dash.merge_range(
        "B3:G3",
        f"Sample book {', '.join(TICKERS)}  ·  {PICK_DATE.date()} → {px.index[-1].date()}  ·  ${STARTING_CAPITAL:,.0f} start  ·  75/25 split  ·  10 bps satellite costs",
        f_sub,
    )
    dash.set_row(2, 20)

    dash.write("B5", "Picking value vs SPY", f_kpi_l)
    dash.write("D5", "Trading value vs holding our picks", f_kpi_l)
    dash.write("F5", "Combined extra vs SPY", f_kpi_l)
    dash.merge_range("B6:C6", sim["picking_dollars"], f_kpi_pick)
    dash.merge_range("D6:E6", sim["trading_dollars"], f_kpi_trade)
    dash.merge_range("F6:G6", sim["picking_dollars"] + sim["trading_dollars"], f_kpi_tot)
    dash.merge_range("B7:C7", "Research edge: same names, buy-and-hold, minus S&P 500", f_kpi_sub)
    dash.merge_range("D7:E7", "Overlay minus buy-and-hold of the SAME names (this is the trading test)", f_kpi_sub)
    dash.merge_range("F7:G7", "What the whole process added versus just owning the index", f_kpi_sub)
    dash.set_row(5, 28)

    headers = ["Book", "End value", "Total return", "CAGR", "Vol (ann.)", "Sharpe", "Max drawdown"]
    for i, h in enumerate(headers):
        dash.write(9, 1 + i, h, f_th)
    rows_s = [
        ("S&P 500 (SPY)", stats["SPY"]),
        ("Stock picking (buy & hold 8 names)", stats["BH"]),
        ("Tactical sleeve only (top 4, after costs)", stats["RS_cost"]),
        ("Overlay 75/25 after costs  ← headline", stats["OV_cost"]),
        ("Overlay 75/25 before costs", stats["OV"]),
        ("More-active weekly overlay after costs", stats["OV_weekly_cost"]),
        ("Core with two-ticket staged entry only", stats["STAGED"]),
    ]
    for r, (name, s) in enumerate(rows_s):
        dash.write(10 + r, 1, name, f_td_l)
        dash.write(10 + r, 2, STARTING_CAPITAL * s["end_mult"], f_money)
        dash.write(10 + r, 3, s["total"], f_pct)
        dash.write(10 + r, 4, s["cagr"], f_pct)
        dash.write(10 + r, 5, s["vol"], f_pct)
        dash.write(10 + r, 6, s["sharpe"], f_num)
        dash.write(10 + r, 7, s["maxdd"], f_pct)

    dash.write("B19", "How to read this in a club meeting", f_h)
    dash.write(
        "B20",
        "The green KPI is the only number that answers “did trading help?” It can be small, or negative, even when picking value is huge. That is the point: do not take credit for research you did not do, and do not hide a bad sleeve inside a good book. On this sample tape, winners ran for months, so monthly relative strength inside the book added dollars after a 10 bps cost haircut. The weekly variant works harder for less leftover value — useful if someone wants to overtrade.",
        f_text,
    )
    dash.set_row(19, 64)
    dash.write(
        "B22",
        "Past sample, not a forecast. 2023–2025 rewarded holding strong names. A choppy rotation regime can make trading value negative. That is what the kill switch is for.",
        f_warn,
    )
    dash.set_row(21, 32)

    # equity data lives on hidden-ish sheet; chart here
    eq_sheet = wb.add_worksheet("EquityData")
    eq_sheet.write_row(0, 0, ["Date", "SPY $", "BuyHold $", "Overlay $", "Trading extra $"])
    for i, (dt, row) in enumerate(eq.iterrows(), start=1):
        eq_sheet.write_datetime(i, 0, dt.to_pydatetime(), f_date)
        eq_sheet.write(i, 1, float(row["SPY"]), f_money2)
        eq_sheet.write(i, 2, float(row["BuyHold"]), f_money2)
        eq_sheet.write(i, 3, float(row["Overlay"]), f_money2)
        eq_sheet.write(i, 4, float(sim["extra"].iloc[i - 1]), f_money2)
    last = len(eq)

    chart = wb.add_chart({"type": "line"})
    chart.add_series(
        {
            "name": "S&P 500",
            "categories": ["EquityData", 1, 0, last, 0],
            "values": ["EquityData", 1, 1, last, 1],
            "line": {"color": GRAY, "width": 1.5},
        }
    )
    chart.add_series(
        {
            "name": "Stock picking (buy & hold)",
            "categories": ["EquityData", 1, 0, last, 0],
            "values": ["EquityData", 1, 2, last, 2],
            "line": {"color": BLUE, "width": 2},
        }
    )
    chart.add_series(
        {
            "name": "Overlay (picking + trading)",
            "categories": ["EquityData", 1, 0, last, 0],
            "values": ["EquityData", 1, 3, last, 3],
            "line": {"color": GREEN, "width": 2.25},
        }
    )
    chart.set_title({"name": "Growth of $80,000 — index vs picking vs overlay"})
    chart.set_x_axis({"name": None, "date_axis": True, "num_format": "yyyy"})
    chart.set_y_axis({"name": "Portfolio value", "num_format": "$#,##0"})
    chart.set_size({"width": 720, "height": 320})
    chart.set_legend({"position": "bottom"})
    dash.insert_chart("B24", chart)

    extra_chart = wb.add_chart({"type": "area"})
    extra_chart.add_series(
        {
            "name": "Cumulative trading extra $",
            "categories": ["EquityData", 1, 0, last, 0],
            "values": ["EquityData", 1, 4, last, 4],
            "fill": {"color": GREEN, "transparency": 40},
            "line": {"color": GREEN, "width": 1.25},
        }
    )
    extra_chart.set_title({"name": "Additional value from trading (overlay − buy-and-hold of the same names)"})
    extra_chart.set_y_axis({"num_format": "$#,##0"})
    extra_chart.set_size({"width": 720, "height": 240})
    extra_chart.set_legend({"none": True})
    dash.insert_chart("B42", extra_chart)

    # decomposition helper table for column chart
    dash.write("B55", "Return decomposition (total % over the sample)", f_h)
    dash.write_row(55, 1, ["Piece", "Total return"], f_th) if False else None
    dash.write(56, 1, "Piece", f_th)
    dash.write(56, 2, "Total return", f_th)
    dash.write(57, 1, "S&P 500", f_td_l)
    dash.write(57, 2, stats["SPY"]["total"], f_pct)
    dash.write(58, 1, "+ Picking extra", f_td_l)
    dash.write(58, 2, sim["picking_ret"], f_pct)
    dash.write(59, 1, "+ Trading extra", f_td_l)
    dash.write(59, 2, sim["trading_ret"], f_pct)
    dash.write(60, 1, "= Overlay total", f_td_l)
    dash.write(60, 2, stats["OV_cost"]["total"], f_pct)

    col = wb.add_chart({"type": "column"})
    col.add_series(
        {
            "name": "Return pieces",
            "categories": ["Dashboard", 57, 1, 59, 1],
            "values": ["Dashboard", 57, 2, 59, 2],
            "fill": {"color": BLUE},
            "points": [
                {"fill": {"color": GRAY}},
                {"fill": {"color": BLUE}},
                {"fill": {"color": GREEN}},
            ],
        }
    )
    col.set_title({"name": "Who did the work: market, picking, trading"})
    col.set_y_axis({"num_format": "0%"})
    col.set_size({"width": 480, "height": 240})
    col.set_legend({"none": True})
    dash.insert_chart("D55", col)

    eq_sheet.hide()

    # ------------------------------------------------------------------ Rules
    rules = wb.add_worksheet("Rules")
    rules.hide_gridlines(2)
    rules.set_column("A:A", 3)
    rules.set_column("B:B", 26)
    rules.set_column("C:C", 80)
    rules.merge_range("B2:C2", "Written rules — if it is not here, do not trade it", f_title)
    rules.set_row(1, 28)
    rule_rows = [
        ("Universe", "Only names the club has approved. Sample list is illustrative, not a recommended book."),
        ("Core 75%", "Equal-weight buy-and-hold every approved name. Thesis changes are a research vote, not a chart."),
        ("Satellite 25%", "Equal-weight the top 4 names by 63-trading-day total return. Rebalance first session after month-end ranking."),
        ("Lookback", "63 trading days (~3 months). Same window for every name. No fiddling after the fact."),
        ("Costs", "Subtract 10 bps of two-way satellite turnover at each rebalance. Raise this if the club is small or taxable."),
        ("Leverage / shorts / options", "None in v1."),
        ("Discretion", "Zero. A name the president “really likes this week” does not get satellite cash unless it ranks top 4."),
        ("Two-ticket entry (optional)", "New core buys only: 50% at approval close, 50% at −6% or after 15 sessions. See staged-entry rows on Dashboard."),
        ("Weekly variant", "21-day lookback, weekly rebalance, still top 4. Paper only until costs are proven."),
        ("Kill switch", "After one semester: if trading value < −3 percentage points AND max drawdown is not clearly better, sunset the live sleeve."),
        ("Operations", "Two members sign the Ranking tab printout. Treasurer can halt the sleeve. Log every rotation on Rebalance log."),
    ]
    rules.write(3, 1, "Item", f_th)
    rules.write(3, 2, "Rule", f_th)
    for i, (k, v) in enumerate(rule_rows):
        rules.write(4 + i, 1, k, f_step)
        rules.write(4 + i, 2, v, f_text)
        rules.set_row(4 + i, 32)
    rules.write(16, 1, "Full spec: docs/strategy-rules.md", f_note)

    # ------------------------------------------------------------------ Parameters
    par = wb.add_worksheet("Parameters")
    par.hide_gridlines(2)
    par.set_column("A:A", 3)
    par.set_column("B:B", 36)
    par.set_column("C:C", 18)
    par.set_column("D:D", 62)
    par.merge_range("B2:D2", "Parameters (yellow cells feed the live Calculator and Ranking tabs)", f_title)
    par.set_row(1, 28)
    par.write(3, 1, "Parameter", f_th)
    par.write(3, 2, "Value", f_th)
    par.write(3, 3, "Notes", f_th)

    param_rows = [
        ("Starting capital", STARTING_CAPITAL, f_input_m, "Club paper or live sleeve notionally. Change me."),
        ("Core weight", CORE_W, f_input, "Buy-and-hold of all researched names."),
        ("Tactical weight", TAC_W, f_input, "Must equal 1 − core. Ranking tab uses this."),
        ("Top N in satellite", TOP_N, f_input_n, "On an 8-name book, 4 = own the stronger half."),
        ("Momentum lookback (trading days)", LOOKBACK, f_input_n, "63 ≈ 3 months. Weekly variant uses 21."),
        ("Cost per rebalance (bps, one-way haircut model)", COST_BPS, f_input_n, "Dashboard already applied 10 bps to the sample."),
        ("Kill switch: min trading extra (pp)", -0.03, f_input, "Semester review. See Rules."),
        ("Names in universe (N)", len(TICKERS), f_input_n, "Update Ranking tab list if the club book changes."),
    ]
    for i, (lab, val, fmt, note) in enumerate(param_rows):
        par.write(4 + i, 1, lab, f_label)
        par.write(4 + i, 2, val, fmt)
        par.write(4 + i, 3, note, f_note)
    par.write_formula("C6", "=1-C5", f_input)
    # Wait, I already wrote TAC_W into C6. Let me not overwrite with formula that might confuse - actually
    # C5 is core, C6 is tactical. A formula C6=1-C5 is better. Let me fix: I wrote TAC_W to C6 then would overwrite.
    # I'll leave C6 as input and add a check.
    par.write(4 + 8, 1, "Weights check (should be 100%)", f_label)
    par.write_formula(4 + 8, 2, "=C5+C6", f_out_pct)
    par.write(4 + 8, 3, "If this is not 100%, fix core / tactical.", f_warn)

    par.write("B15", "Sample-period locked stats (from the backtest engine, not live formulas)", f_h)
    par.write("B16", "Buy-and-hold total return", f_label)
    par.write("C16", stats["BH"]["total"], f_pct)
    par.write("B17", "SPY total return", f_label)
    par.write("C17", stats["SPY"]["total"], f_pct)
    par.write("B18", "Satellite total return after costs", f_label)
    par.write("C18", stats["RS_cost"]["total"], f_pct)
    par.write("B19", "Overlay total return after costs", f_label)
    par.write("C19", stats["OV_cost"]["total"], f_pct)
    par.write(
        "B21",
        "Yellow cells are for the Calculator / Ranking. Changing them does not rebuild the historical Dashboard; rerun python3 tools/build_overlay_workbook.py after editing tools/build_overlay_workbook.py constants, or type hypothetical returns into Calculator.",
        f_note,
    )
    par.set_row(20, 36)

    # named ranges conceptually via absolute refs: Parameters!C4 capital, C5 core, C6 tac, C7 topn, C11 N

    # ------------------------------------------------------------------ Ranking live
    rank = wb.add_worksheet("Ranking")
    rank.hide_gridlines(2)
    rank.set_column("A:A", 3)
    rank.set_column("B:B", 14)
    rank.set_column("C:I", 16)
    rank.set_column("J:J", 42)
    rank.merge_range("B2:I2", "This month’s ranking — paste prices, print, two signatures", f_title)
    rank.set_row(1, 28)
    rank.write(
        "B3",
        "Paste closing prices. 63-day-ago price is the close from 63 trading sessions back (use the Prices tab or Yahoo). Rank 1 = strongest. Satellite names get equal tactical weight. Core always owns every name.",
        f_text,
    )
    rank.set_row(2, 32)

    rheaders = [
        "Ticker",
        "Price today",
        "Price 63d ago",
        "63d return",
        "Rank",
        "In satellite?",
        "Satellite weight",
        "Core weight",
        "Total weight",
        "Club note (optional)",
    ]
    for i, h in enumerate(rheaders):
        rank.write(4, 1 + i, h, f_th)

    last_px = px.iloc[-1]
    px_63 = px.iloc[-1 - LOOKBACK] if len(px) > LOOKBACK else px.iloc[0]
    notes = {
        "AAPL": "Quality compounder / buybacks",
        "MSFT": "Cloud + installed base",
        "NVDA": "AI infrastructure (high vol)",
        "JNJ": "Defensive healthcare",
        "XOM": "Energy FCF / cycle",
        "META": "Platform ads + buybacks",
        "JPM": "Money-center bank",
        "UNH": "Managed care compounder",
    }
    n = len(TICKERS)
    for i, t in enumerate(TICKERS):
        row = 5 + i
        rank.write(row, 1, t, f_label)
        rank.write(row, 2, float(last_px[t]), f_input_m)
        rank.write(row, 3, float(px_63[t]), f_input_m)
        rank.write_formula(row, 4, f"=IF(D{row+1}=0,\"\",C{row+1}/D{row+1}-1)", f_pct)
        rank.write_formula(row, 5, f"=IF(E{row+1}=\"\",\"\",RANK(E{row+1},$E$6:$E${5+n}))", f_int)
        rank.write_formula(row, 6, f'=IF(F{row+1}="","",IF(F{row+1}<=Parameters!$C$7,"YES","no"))', f_td)
        rank.write_formula(
            row,
            7,
            f'=IF(G{row+1}="YES",Parameters!$C$6/Parameters!$C$7,0)',
            f_pct,
        )
        rank.write_formula(row, 8, f"=Parameters!$C$5/Parameters!$C$11", f_pct)
        rank.write_formula(row, 9, f"=H{row+1}+I{row+1}", f_pct)
        rank.write(row, 10, notes[t], f_note)

    rank.write(5 + n + 1, 1, "Check: weights sum", f_label)
    rank.write_formula(5 + n + 1, 7, f"=SUM(H6:H{5+n})", f_out_pct)
    rank.write_formula(5 + n + 1, 8, f"=SUM(I6:I{5+n})", f_out_pct)
    rank.write_formula(5 + n + 1, 9, f"=SUM(J6:J{5+n})", f_out_pct)
    rank.write(5 + n + 3, 1, "Prepared by:", f_label)
    rank.write(5 + n + 3, 2, "", f_input_n)
    rank.write(5 + n + 4, 1, "Second signature:", f_label)
    rank.write(5 + n + 4, 2, "", f_input_n)
    rank.write(5 + n + 5, 1, "Date:", f_label)
    rank.write(5 + n + 5, 2, "", f_input_n)
    rank.write(
        5 + n + 7,
        1,
        "Pre-filled with the last sample session so the sheet is not blank in a meeting. Replace yellow-adjacent price columns with the club’s actual book before you vote.",
        f_note,
    )
    rank.conditional_format(f"G6:G{5+n}", {"type": "text", "criteria": "containing", "value": "YES", "format": f_yes})
    rank.conditional_format(f"G6:G{5+n}", {"type": "text", "criteria": "containing", "value": "no", "format": f_no})

    # ------------------------------------------------------------------ Calculator live
    calc = wb.add_worksheet("Calculator")
    calc.hide_gridlines(2)
    calc.set_column("A:A", 3)
    calc.set_column("B:B", 44)
    calc.set_column("C:C", 18)
    calc.set_column("D:D", 62)
    calc.merge_range("B2:D2", "Live value-added calculator — type hypothetical or paper results here", f_title)
    calc.set_row(1, 28)
    calc.write(
        "B3",
        "This tab is independent of the historical Dashboard. Use it in a meeting: “if our picks did X and the sleeve did Y, here is picking value and trading value.” Yellow = inputs. Green = outputs.",
        f_text,
    )
    calc.set_row(2, 32)

    calc.write(4, 1, "Inputs", f_h)
    calc.write(5, 1, "Starting capital", f_label)
    calc.write_formula(5, 2, "=Parameters!C4", f_input_m)
    calc.write(5, 3, "Pulled from Parameters. Override by typing a number here if you prefer.", f_note)
    # Actually formula in input format still works; if they type they break the link which is OK.

    calc.write(6, 1, "Benchmark total return (e.g. SPY)", f_label)
    calc.write(6, 2, stats["SPY"]["total"], f_input)
    calc.write(6, 3, "Sample default filled. Replace with this semester’s SPY return.", f_note)
    calc.write(7, 1, "Buy-and-hold return of club picks", f_label)
    calc.write(7, 2, stats["BH"]["total"], f_input)
    calc.write(7, 3, "Equal-weight (or official club weights) of the researched book.", f_note)
    calc.write(8, 1, "Tactical sleeve return (after costs)", f_label)
    calc.write(8, 2, stats["RS_cost"]["total"], f_input)
    calc.write(8, 3, "Paper-trade this. Do not paste a fantasy number in the minutes.", f_note)
    calc.write(9, 1, "Tactical weight", f_label)
    calc.write_formula(9, 2, "=Parameters!C6", f_input)
    calc.write(10, 1, "Extra cost drag not already in sleeve return", f_label)
    calc.write(10, 2, 0.0, f_input)
    calc.write(10, 3, "e.g. extra commissions, bid-ask, or a tax haircut.", f_note)

    calc.write(12, 1, "Outputs — additional value", f_h)
    calc.write(13, 1, "Overlay return", f_label)
    calc.write_formula(13, 2, "=(1-C10)*C8+C10*(C9-C11)", f_out_pct)
    calc.write(13, 3, "(1 − tactical) × pick BH + tactical × (sleeve − extra drag)", f_note)
    calc.write(14, 1, "Picking value $", f_label)
    calc.write_formula(14, 2, "=C6*(C8-C7)", f_out)
    calc.write(14, 3, "Capital × (buy-and-hold picks − benchmark). Research credit.", f_note)
    calc.write(15, 1, "Trading value $", f_label)
    calc.write_formula(15, 2, "=C6*((C14)-C8)", f_out)
    calc.write(15, 3, "Capital × (overlay − buy-and-hold picks). The only trading scoreboard.", f_note)
    calc.write(16, 1, "Combined extra vs benchmark $", f_label)
    calc.write_formula(16, 2, "=C15+C16", f_out)
    calc.write(17, 1, "Trading extra in percentage points", f_label)
    calc.write_formula(17, 2, "=C14-C8", f_out_pct)
    calc.write(18, 1, "Kill-switch flag", f_label)
    calc.write_formula(
        18,
        2,
        '=IF(C18<Parameters!C10,"REVIEW / SUNSET","OK to continue test")',
        f_out,
    )
    calc.write(18, 3, "Compares trading extra pp to Parameters kill-switch. Drawdown still needs a human look.", f_note)

    calc.write(20, 1, "Sanity example (do the arithmetic out loud)", f_h)
    calc.write(
        21,
        1,
        "If capital is $80,000, picks are +20%, SPY is +10%, sleeve is +32%, tactical weight is 25%: picking value = $8,000; trading value = $80,000 × 0.25 × (32%−20%) = $2,400. If the sleeve is only +12%, trading value is −$1,600 and you say so first.",
        f_text,
    )
    calc.set_row(21, 48)

    # ------------------------------------------------------------------ Blotter
    blot = wb.add_worksheet("Blotter")
    blot.hide_gridlines(2)
    blot.set_column("A:A", 3)
    blot.set_column("B:B", 14)
    blot.set_column("C:C", 12)
    blot.set_column("D:D", 16)
    blot.set_column("E:G", 14)
    blot.set_column("H:H", 18)
    blot.set_column("I:I", 18)
    blot.set_column("J:J", 42)
    blot.merge_range("B2:J2", "Optional swing blotter — extra trades ON TOP of the 75/25 overlay", f_title)
    blot.set_row(1, 28)
    blot.write(
        "B3",
        "Use only after the satellite is approved, or as a paper diary. Each row is a closed (or marked) round-trip around a name the club already owns. This is how a short-term trader proves additional value without mixing it into research P&L.",
        f_text,
    )
    blot.set_row(2, 36)
    bheaders = [
        "Pair ID",
        "Ticker",
        "Type",
        "Shares",
        "Entry price",
        "Exit price",
        "Value added $",
        "Still open? (Y/N)",
        "Note",
    ]
    for i, h in enumerate(bheaders):
        blot.write(7, 1 + i, h, f_th)
    blot.write(
        4,
        1,
        "Type = DIP_ADD (bought extra, sold later) or TRIM_REBUY (sold high, bought back). Value added: DIP_ADD = (Exit−Entry)×Shares. TRIM_REBUY = (Entry−Exit)×Shares because entry is the trim sale. Leave Exit blank while a trade is open.",
        f_note,
    )
    blot.merge_range("B6:J6", "Yellow cells are inputs. Column H is calculated. Delete the example row before a real meeting.", f_note)

    for r in range(8, 20):
        for c in range(1, 7):
            blot.write(r, c, "", f_input_n)
        excel_row = r + 1
        blot.write_formula(
            r,
            7,
            f'=IF(OR(E{excel_row}="",F{excel_row}="",G{excel_row}=""),"",'
            f'IF(UPPER(D{excel_row})="TRIM_REBUY",(F{excel_row}-G{excel_row})*E{excel_row},'
            f'(G{excel_row}-F{excel_row})*E{excel_row}))',
            f_money2,
        )
        blot.write(r, 8, "", f_input_n)
        blot.write(r, 9, "", f_input_n)

    blot.write(21, 1, "Sum of closed / logged value added $", f_label)
    blot.write_formula(21, 7, "=SUM(H9:H20)", f_out)
    blot.write(22, 1, "Add this to Dashboard trading value only if these trades were NOT already in the satellite.", f_warn)
    # sample row so they see a formula work
    blot.write(8, 1, "P-001", f_input_n)
    blot.write(8, 2, "MSFT", f_input_n)
    blot.write(8, 3, "DIP_ADD", f_input_n)
    blot.write(8, 4, 10, f_input_n)
    blot.write(8, 5, 400, f_input_n)
    blot.write(8, 6, 412, f_input_n)
    blot.write(8, 8, "N", f_input_n)
    blot.write(8, 9, "Example: bought a dip in a core name, sold the extra into strength. Delete me.", f_note)

    # ------------------------------------------------------------------ Monthly holdings
    mh = wb.add_worksheet("Monthly holdings")
    mh.set_column("A:A", 14)
    headers = ["Rebalance date"] + TICKERS + ["Top 4"]
    for i, h in enumerate(headers):
        mh.write(0, i, h, f_th)
    for r, rec in enumerate(sim["monthly_rows"], start=1):
        mh.write_datetime(r, 0, rec["date"].to_pydatetime(), f_date)
        for c, t in enumerate(TICKERS):
            mom = rec["mom"][t]
            in_top = t in rec["top"]
            fmt = wb.add_format(
                {
                    "num_format": "0.0%",
                    "align": "center",
                    "bg_color": "#C6EFCE" if in_top else WHITE,
                    "bold": in_top,
                }
            )
            mh.write(r, 1 + c, mom, fmt)
        mh.write(r, 1 + len(TICKERS), ", ".join(rec["top"]), f_td_l)

    # ------------------------------------------------------------------ Name stats
    ns = wb.add_worksheet("Name stats")
    ns.set_column("A:A", 12)
    ns.set_column("B:F", 18)
    ns.set_column("G:G", 48)
    ns.write_row(
        0,
        0,
        ["Ticker", "Buy-hold total", "CAGR", "Max drawdown", "Days in satellite", "Avg satellite weight", "Role in sample book"],
        f_th,
    )
    for i, rec in enumerate(sim["name_stats"], start=1):
        ns.write(i, 0, rec["ticker"], f_label)
        ns.write(i, 1, rec["bh_total"], f_pct)
        ns.write(i, 2, rec["cagr"], f_pct)
        ns.write(i, 3, rec["maxdd"], f_pct)
        ns.write(i, 4, rec["days_in_satellite"], f_int)
        ns.write(i, 5, rec["avg_satellite_weight"], f_pct)
        ns.write(i, 6, notes[rec["ticker"]], f_note)

    ns.write(10, 0, "Staged two-ticket entry vs day-1 lump sum (core add-on)", f_h)
    ns.write_row(11, 0, ["Ticker", "Pick price", "2nd fill", "Average cost", "vs lump-sum", "Filled on 6% dip?"], f_th)
    for i, t in enumerate(TICKERS):
        f = sim["staged_fills"][t]
        ns.write(12 + i, 0, t, f_label)
        ns.write(12 + i, 1, f["pick"], f_money2)
        ns.write(12 + i, 2, f["second"], f_money2)
        ns.write(12 + i, 3, f["avg"], f_money2)
        ns.write(12 + i, 4, f["improvement"], f_pct)
        ns.write(12 + i, 5, "Yes" if f["filled_on_dip"] else "Timed out — chased", f_td)
    ns.write(
        21,
        0,
        "Negative “vs lump-sum” is a better (lower) average buy. XOM in this sample ripped higher and the timeout fill was worse — show that row when someone claims staging always helps.",
        f_note,
    )

    # ------------------------------------------------------------------ Rebalance log
    lg = wb.add_worksheet("Rebalance log")
    lg.set_column("A:A", 14)
    lg.set_column("B:B", 12)
    lg.set_column("C:F", 16)
    lg.write_row(0, 0, ["Date", "Ticker", "Old satellite wt", "New satellite wt", "Delta weight", "Price"], f_th)
    for i, tr in enumerate(sim["trades"], start=1):
        lg.write_datetime(i, 0, tr["date"].to_pydatetime(), f_date)
        lg.write(i, 1, tr["ticker"], f_td)
        lg.write(i, 2, tr["old_w"], f_pct2)
        lg.write(i, 3, tr["new_w"], f_pct2)
        lg.write(i, 4, tr["delta_w"], f_pct2)
        lg.write(i, 5, tr["price"], f_money2)

    # ------------------------------------------------------------------ Prices
    pr = wb.add_worksheet("Prices")
    pr.write(0, 0, "Date", f_th)
    pr.write(0, 1, "SPY", f_th)
    for i, t in enumerate(TICKERS):
        pr.write(0, 2 + i, t, f_th)
    spy = sim["spy"]
    for r, dt in enumerate(px.index, start=1):
        pr.write_datetime(r, 0, dt.to_pydatetime(), f_date)
        pr.write(r, 1, float(spy.loc[dt]), f_money2)
        for c, t in enumerate(TICKERS):
            pr.write(r, 2 + c, float(px.loc[dt, t]), f_money2)

    # ------------------------------------------------------------------ How to
    how = wb.add_worksheet("How to use")
    how.hide_gridlines(2)
    how.set_column("A:A", 3)
    how.set_column("B:B", 92)
    how.write("B2", "How a student actually runs this", f_title)
    how.set_row(1, 28)
    steps = [
        "Week 0 — Read Pitch and Rules. Do not customize lookbacks to make the Dashboard prettier. That is the fastest way to lose the room.",
        "Week 1 — Copy the club’s real holdings onto the Ranking tab. Get 63-trading-day-ago closes from the Prices tab method or Yahoo. Print. Two signatures.",
        "Week 1 — Ask for a paper satellite, not live cash. Shadow the 25% sleeve beside the real book.",
        "Each month-end — Update Ranking. Rebalance the paper sleeve. Copy rotations onto Rebalance log. Update Calculator with semester-to-date returns.",
        "Each month meeting — Dashboard story: picking value, trading value, costs, kill-switch status. Three minutes. Sit down.",
        "Optional — If you still want short-term trades, log them on Blotter as DIP_ADD or TRIM_REBUY around names you already own. Sum that line separately. Never hide it inside research P&L.",
        "Rebuild history — python3 tools/build_overlay_workbook.py --download   (needs yfinance). Constants are at the top of that file.",
        "Do not present weekly overlay as the main ask. It is the “this is what overtrading looks like after costs” exhibit.",
    ]
    for i, s in enumerate(steps):
        how.write(3 + i, 1, f"{i+1}.  {s}", f_text)
        how.set_row(3 + i, 36)
    how.write(12, 1, "Not investment advice. Do not trade money you cannot explain to a faculty advisor.", f_warn)

    # freeze panes
    for ws in (dash, rank, mh, lg, pr, ns):
        ws.freeze_panes(1, 0)
    dash.freeze_panes(4, 2)
    rank.freeze_panes(5, 2)

    wb.close()


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--download", action="store_true", help="Refresh Yahoo prices")
    args = p.parse_args()
    close = load_prices(force_download=args.download)
    sim = simulate(close)
    build_book(sim)
    s = sim["stats"]
    print("Wrote", XLSX)
    print(f"SPY           {s['SPY']['total']*100:7.1f}%")
    print(f"BH picks      {s['BH']['total']*100:7.1f}%")
    print(f"Overlay cost  {s['OV_cost']['total']*100:7.1f}%")
    print(f"Picking $     {sim['picking_dollars']:,.0f}")
    print(f"Trading $     {sim['trading_dollars']:,.0f}")
    print(f"Start {STARTING_CAPITAL:,.0f}  end overlay {STARTING_CAPITAL * s['OV_cost']['end_mult']:,.0f}")


if __name__ == "__main__":
    main()
