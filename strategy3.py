"""Strategy 3: breakouts of TC, R1 (long) and BC, S1 (short), stop at the breakout candle.

Entry (same confirmation for all four levels):
    a candle tests the level and closes beyond it, and the next candle breaks that
    candle's high (long) or low (short).
    Long  : close above TC or above R1
    Short : close below BC or below S1
Stop : the breakout candle's low (long) or high (short). The trade is skipped when
       that stop is more than 20 spot points from the entry.
Exit : stop, target of 2x the stop distance (1:2), or square-off at 15:15.
After any exit, no new entry is taken for 30 minutes.

P&L is reported in Nifty spot points.

Usage:
    python strategy3.py --csv nifty_5m.csv --month 2026-08
    python strategy3.py --csv nifty_5min_3years.csv
"""
import argparse
from dataclasses import replace
from datetime import timedelta

from backtest import Trade, simulate_exit, summarize
from data import group_by_day, load_csv
from strategy import Candle, Config, Signal
from strategy2 import Levels, day_levels


def find_signal(candles: list[Candle], lv: Levels, cfg: Config, start: int, max_risk: float,
                next_level: bool = False) -> tuple[str, Signal, float, float | None] | None:
    """First (level name, signal, stop distance, target distance) at or after `start`.

    Target distance is None unless `next_level` is set, in which case it is the
    distance to the next level out (TC -> R1 -> R2, BC -> S1 -> S2) and entries
    already beyond that level are skipped.
    """
    span = lv.r1 - lv.s1   # previous day's range
    r2, s2 = lv.cpr.pivot + span, lv.cpr.pivot - span
    longs = (("TC", lv.cpr.tc, lv.r1), ("R1", lv.r1, r2))
    shorts = (("BC", lv.cpr.bc, lv.s1), ("S1", lv.s1, s2))
    for i in range(max(start, 1), len(candles)):
        brk, c = candles[i - 1], candles[i]
        if c.ts.time() > cfg.no_entry_after:
            break
        for name, level, objective in longs:
            if brk.low <= level < brk.close and c.high > brk.high:
                entry = max(brk.high, c.open)
                reward = objective - entry
                if entry - brk.low <= max_risk and (not next_level or reward > 0):
                    return name, Signal(c.ts, i, "SELL_PUT", entry), entry - brk.low, reward if next_level else None
        for name, level, objective in shorts:
            if brk.high >= level > brk.close and c.low < brk.low:
                entry = min(brk.low, c.open)
                reward = entry - objective
                if brk.high - entry <= max_risk and (not next_level or reward > 0):
                    return name, Signal(c.ts, i, "SELL_CALL", entry), brk.high - entry, reward if next_level else None
    return None


def run(days: dict, cfg: Config, month: str | None, max_risk: float, cooldown: int = 30,
        rr: float = 2.0, next_level: bool = False) -> list[tuple[str, Levels, Trade]]:
    """`cooldown` is the minutes to wait after an exit; `rr` is target as a multiple of the stop."""
    wait = timedelta(minutes=cooldown)
    dates = sorted(days)
    out = []
    for prev_date, d in zip(dates, dates[1:]):
        if month and d.strftime("%Y-%m") != month:
            continue
        lv, today = day_levels(days[prev_date]), days[d]
        start = 0
        while True:
            hit = find_signal(today, lv, cfg, start, max_risk, next_level)
            if not hit:
                break
            target = hit[3] if next_level else rr * hit[2]
            # delta 1.0 makes stop, target and P&L plain spot points
            trade = simulate_exit(today, hit[1], replace(cfg, stop_loss=hit[2], target=target), 1.0)
            out.append((hit[0], lv, trade))
            resume = trade.exit_ts + wait
            start = max(sum(c.ts < resume for c in today),
                        next(i for i, c in enumerate(today) if c.ts == trade.exit_ts) + 1)
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--csv", required=True)
    ap.add_argument("--month", help="YYYY-MM; default is the whole file")
    ap.add_argument("--start", help="first date to include, YYYY-MM-DD")
    ap.add_argument("--end", help="last date to include, YYYY-MM-DD")
    ap.add_argument("--max-risk", type=float, default=20.0,
                    help="skip trades whose candle stop is more than this many points away")
    ap.add_argument("--cooldown", type=int, default=30, help="minutes to wait after an exit before re-entering")
    ap.add_argument("--rr", type=float, default=2.0, help="target as a multiple of the stop distance")
    ap.add_argument("--next-level", action="store_true",
                    help="target the next level (TC->R1->R2, BC->S1->S2) instead of a multiple of the stop")
    ap.add_argument("--quiet", action="store_true", help="summary only")
    args = ap.parse_args()

    rows = run(group_by_day(load_csv(args.csv)), Config(), args.month, args.max_risk, args.cooldown, args.rr,
               args.next_level)
    if args.start:
        rows = [r for r in rows if r[2].entry_ts.date().isoformat() >= args.start]
    if args.end:
        rows = [r for r in rows if r[2].entry_ts.date().isoformat() <= args.end]

    if not args.quiet:
        print(f"{'Date':<11}{'Level':<6}{'Side':<6}{'In':>6}{'Entry':>10}{'Out':>7}{'Exit':>10}{'Points':>8}  Result")
        for name, lv, t in rows:
            side = "LONG" if t.side == "SELL_PUT" else "SHORT"
            print(f"{t.entry_ts:%Y-%m-%d} {name:<6}{side:<6}{t.entry_ts:%H:%M} {t.spot_entry:>10.1f}"
                  f"  {t.exit_ts:%H:%M}{t.spot_exit:>10.1f}{t.pnl:>8.1f}  {t.reason}")
        print()
    print(f"{'':<8}{'Trades':>7}{'Wins':>6}{'Win%':>6}{'Tgt':>5}{'Stop':>5}{'Time':>5}"
          f"{'Gained':>9}{'Lost':>9}{'Net pts':>9}{'MaxDD pts':>10}")
    for label in ("All", "TC", "R1", "BC", "S1"):
        trades = [t for n, _, t in rows if label in ("All", n)]
        s = summarize(trades)
        gained = sum(t.pnl for t in trades if t.pnl > 0)
        print(f"{label:<8}{s['trades']:>7}{s['wins']:>6}{s['win_rate']:>6.1f}{s['targets']:>5}{s['stops']:>5}"
              f"{s['time_exits']:>5}{gained:>9.1f}{s['net'] - gained:>9.1f}{s['net']:>9.1f}{s['max_drawdown']:>10.1f}")


if __name__ == "__main__":
    main()
