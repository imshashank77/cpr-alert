"""Compare filter and stop/target variants of the CPR strategy on one CSV.

Each variant is scored separately on an early period (to pick ideas) and a later
period it was not tuned on (to check they hold up).

Usage:
    python experiments.py --csv nifty_5min_3years.csv
"""
import argparse
from dataclasses import replace
from datetime import date, time

from backtest import Trade, simulate_exit, summarize
from cpr import compute_cpr
from data import group_by_day, load_csv
from strategy import Config, find_signals

SPLIT = date(2025, 4, 11)   # before = in-sample, on/after = out-of-sample
COST = 2.0                  # assumed Rs premium per trade for brokerage, taxes, slippage


def run_filtered(days: dict, cfg: Config, delta: float, keep) -> list[Trade]:
    dates = sorted(days)
    trades: list[Trade] = []
    for prev_date, d in zip(dates, dates[1:]):
        prev, today = days[prev_date], days[d]
        cpr = compute_cpr(max(c.high for c in prev), min(c.low for c in prev), prev[-1].close)
        ctx = {"cpr": cpr, "prev_close": prev[-1].close, "open": today[0].open,
               "width_pct": 100 * (cpr.tc - cpr.bc) / cpr.pivot}
        start = taken = 0
        while cfg.max_trades_per_day is None or taken < cfg.max_trades_per_day:
            sig = find_signals(today, cpr, cfg, start)
            if not sig:
                break
            if not keep(sig, today[sig.index - 1], ctx):
                start = sig.index
                continue
            trade = simulate_exit(today, sig, cfg, delta)
            trades.append(trade)
            taken += 1
            start = next(i for i, c in enumerate(today) if c.ts == trade.exit_ts) + 1
    return trades


def bullish(sig) -> bool:
    return sig.side == "SELL_PUT"


def with_trend(sig, brk, ctx) -> bool:
    return sig.spot_entry > ctx["prev_close"] if bullish(sig) else sig.spot_entry < ctx["prev_close"]


def with_open(sig, brk, ctx) -> bool:
    return ctx["open"] > ctx["cpr"].tc if bullish(sig) else ctx["open"] < ctx["cpr"].bc


def true_cross(sig, brk, ctx) -> bool:
    return brk.open <= ctx["cpr"].tc if bullish(sig) else brk.open >= ctx["cpr"].bc


BASE = Config()
ANY = lambda sig, brk, ctx: True
VARIANTS = [
    ("Baseline (your rules)", BASE, ANY),
    ("Narrow CPR < 0.10%", BASE, lambda s, b, x: x["width_pct"] < 0.10),
    ("Narrow CPR < 0.20%", BASE, lambda s, b, x: x["width_pct"] < 0.20),
    ("Wide CPR >= 0.20%", BASE, lambda s, b, x: x["width_pct"] >= 0.20),
    ("With trend (vs prev close)", BASE, with_trend),
    ("With day open side of CPR", BASE, with_open),
    ("Breakout candle opens inside", BASE, true_cross),
    ("Long only (sell put)", BASE, lambda s, b, x: bullish(s)),
    ("Short only (sell call)", BASE, lambda s, b, x: not bullish(s)),
    ("Max 1 trade/day", replace(BASE, max_trades_per_day=1), ANY),
    ("Max 2 trades/day", replace(BASE, max_trades_per_day=2), ANY),
    ("Entries before 11:30", replace(BASE, no_entry_after=time(11, 30)), ANY),
    ("Entries after 10:00", BASE, lambda s, b, x: s.ts.time() >= time(10, 0)),
    ("SL 10 / target 30", replace(BASE, target=30), ANY),
    ("SL 15 / target 30", replace(BASE, stop_loss=15, target=30), ANY),
    ("SL 20 / target 40", replace(BASE, stop_loss=20, target=40), ANY),
    ("SL 20 / target 20", replace(BASE, stop_loss=20), ANY),
    ("SL 30 / target 60", replace(BASE, stop_loss=30, target=60), ANY),
]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", required=True)
    ap.add_argument("--delta", type=float, default=0.4)
    args = ap.parse_args()
    days = group_by_day(load_csv(args.csv))

    print(f"{'Variant':<30}{'Trades':>7}{'Win%':>6}{'Net early':>10}{'Net late':>9}"
          f"{'Net all':>9}{'After cost':>11}{'MaxDD':>7}")
    for name, cfg, keep in VARIANTS:
        trades = run_filtered(days, cfg, args.delta, keep)
        s = summarize(trades)
        early = sum(t.pnl for t in trades if t.entry_ts.date() < SPLIT)
        late = s["net"] - early
        print(f"{name:<30}{s['trades']:>7}{s['win_rate']:>6.1f}{early:>10.0f}{late:>9.0f}"
              f"{s['net']:>9.0f}{s['net'] - COST * s['trades']:>11.0f}{s['max_drawdown']:>7.0f}")
    print(f"\nEarly = before {SPLIT}, late = from {SPLIT}. Rs premium per unit, premium estimated "
          f"as {args.delta} x spot move.\nAfter cost assumes {COST} Rs per trade.")


if __name__ == "__main__":
    main()
