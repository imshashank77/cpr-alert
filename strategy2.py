"""Strategy 2: two-day CPR relationship with breakouts of TC/BC, R1 and S1, both sides.

Traded only on relationship days:
    Higher value day (today's CPR entirely above yesterday's) -> key level is TC
    Lower value day  (today's CPR entirely below yesterday's) -> key level is BC

Entries (same confirmation for all four):
    a candle tests a level and closes beyond it, and the next candle breaks that
    candle's high (for a buy) or low (for a sell).
    Buy  (SELL PUT)  : close above the key level, or close above R1
    Sell (SELL CALL) : close below the key level, or close below S1

Risk:reward is 1:2 in premium rupees. Premium is estimated as delta x spot move.

Usage:
    python strategy2.py --csv nifty_5min_3years.csv
    python strategy2.py --csv nifty_5min_3years.csv --stop 20
"""
import argparse
from collections import defaultdict
from dataclasses import dataclass, replace
from datetime import date

from backtest import Trade, simulate_exit, summarize
from cpr import CPR, compute_cpr
from data import group_by_day, load_csv
from strategy import Candle, Config, Signal

SPLIT = date(2025, 4, 11)
SETUPS = ("KEY_UP", "R1_UP", "KEY_DOWN", "S1_DOWN")


@dataclass(frozen=True)
class Levels:
    cpr: CPR
    r1: float
    s1: float


def day_levels(prev: list[Candle]) -> Levels:
    high, low = max(c.high for c in prev), min(c.low for c in prev)
    cpr = compute_cpr(high, low, prev[-1].close)
    return Levels(cpr=cpr, r1=2 * cpr.pivot - low, s1=2 * cpr.pivot - high)


def relationship(today: CPR, yesterday: CPR) -> str | None:
    if today.bc > yesterday.tc:
        return "HIGHER"
    if today.tc < yesterday.bc:
        return "LOWER"
    return None


def find_signal(candles: list[Candle], lv: Levels, bias: str, cfg: Config, start: int) -> tuple[str, Signal] | None:
    """First (setup name, signal) whose entry candle is at or after `start`."""
    key = lv.cpr.tc if bias == "HIGHER" else lv.cpr.bc
    ups = (("KEY_UP", key), ("R1_UP", lv.r1))
    downs = (("KEY_DOWN", key), ("S1_DOWN", lv.s1))
    for i in range(max(start, 1), len(candles)):
        brk, c = candles[i - 1], candles[i]
        if c.ts.time() > cfg.no_entry_after:
            break
        for name, level in ups:
            if brk.low <= level < brk.close and c.high > brk.high:
                return name, Signal(c.ts, i, "SELL_PUT", max(brk.high, c.open))
        for name, level in downs:
            if brk.high >= level > brk.close and c.low < brk.low:
                return name, Signal(c.ts, i, "SELL_CALL", min(brk.low, c.open))
    return None


def run(days: dict, cfg: Config, delta: float) -> tuple[list[tuple[str, str, Trade]], dict]:
    """Returns [(bias, setup, trade)] and a count of days by relationship."""
    dates = sorted(days)
    out: list[tuple[str, str, Trade]] = []
    day_count: dict = defaultdict(int)
    for d2, d1, d in zip(dates, dates[1:], dates[2:]):
        lv = day_levels(days[d1])
        bias = relationship(lv.cpr, day_levels(days[d2]).cpr)
        day_count[bias or "NONE"] += 1
        if not bias:
            continue
        today = days[d]
        start = taken = 0
        while cfg.max_trades_per_day is None or taken < cfg.max_trades_per_day:
            hit = find_signal(today, lv, bias, cfg, start)
            if not hit:
                break
            setup, sig = hit
            trade = simulate_exit(today, sig, cfg, delta)
            out.append((bias, setup, trade))
            taken += 1
            start = next(i for i, c in enumerate(today) if c.ts == trade.exit_ts) + 1
    return out, day_count


def line(label: str, trades: list[Trade], lot: int, cost: float) -> str:
    s = summarize(trades)
    gross = s["net"] * lot
    return (f"{label:<26}{s['trades']:>7}{s['win_rate']:>6.1f}{s['targets']:>5}{s['stops']:>5}{s['time_exits']:>5}"
            f"{gross:>11,.0f}{gross - cost * s['trades']:>12,.0f}{s['max_drawdown'] * lot:>10,.0f}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--csv", required=True)
    ap.add_argument("--delta", type=float, default=0.4)
    ap.add_argument("--stop", type=float, default=10.0, help="stop in premium Rs; target is 2x")
    ap.add_argument("--lot", type=int, default=65)
    ap.add_argument("--cost", type=float, default=40.0, help="Rs per trade")
    args = ap.parse_args()

    cfg = replace(Config(), stop_loss=args.stop, target=2 * args.stop)
    rows, day_count = run(group_by_day(load_csv(args.csv)), cfg, args.delta)
    trades = [t for _, _, t in rows]

    print(f"Days: higher value {day_count['HIGHER']}, lower value {day_count['LOWER']}, "
          f"no relationship {day_count['NONE']}")
    print(f"{'':<26}{'Trades':>7}{'Win%':>6}{'Tgt':>5}{'Stop':>5}{'Time':>5}{'Gross Rs':>11}{'After cost':>12}{'MaxDD Rs':>10}")
    print(line("All trades", trades, args.lot, args.cost))
    for bias in ("HIGHER", "LOWER"):
        for setup in SETUPS:
            sub = [t for b, s, t in rows if b == bias and s == setup]
            print(line(f"{bias.title()} {setup}", sub, args.lot, args.cost))
    print(line(f"Before {SPLIT}", [t for t in trades if t.entry_ts.date() < SPLIT], args.lot, args.cost))
    print(line(f"From {SPLIT}", [t for t in trades if t.entry_ts.date() >= SPLIT], args.lot, args.cost))
    for year in sorted({t.entry_ts.year for t in trades}):
        print(line(str(year), [t for t in trades if t.entry_ts.year == year], args.lot, args.cost))
    print(f"\nStop {cfg.stop_loss:.0f} / target {cfg.target:.0f} Rs premium, 1 lot = {args.lot}, "
          f"cost {args.cost:.0f} Rs per trade, premium estimated as {args.delta} x spot move.")


if __name__ == "__main__":
    main()
