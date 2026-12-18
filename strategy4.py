"""Strategy 4: Ochoa candlestick reversal setups at pivot levels.

Levels : TC, Pivot, BC, R1, S1 (from the previous day).
Setups : (definitions follow "Secrets of a Pivot Boss")
    WICK    - wick at least 2x the body, close within 35% of the far end of the bar
    EXTREME - bar 1 is at least 2x the average bar with a body of 50%+ of its range,
              bar 2 closes the opposite way
    OUTSIDE - bar 2 takes out bar 1's low and closes above bar 1's high (bullish),
              and is at least 1.2x the average bar; mirrored for bearish
    DOJI    - body within 10% of range, stretched beyond the 10-bar average close,
              then a close beyond the doji's high/low within the next 2 bars
A setup counts only "at a level": a bullish one must dip to the level (within
`TOLERANCE` points) and close above it; a bearish one must reach it and close below.

Entry : the next candle breaks the setup candle's high (long) or low (short).
Stop  : the setup candle's low (long) or high (short); skipped if over 20 points away.
Target: 2x the stop distance. Square-off 15:15. 30-minute break after any exit.

P&L is reported in Nifty spot points.

Usage:
    python strategy4.py --csv nifty_5m.csv --month 2026-08
    python strategy4.py --csv nifty_5min_3years.csv --quiet
"""
import argparse
from dataclasses import replace
from datetime import timedelta

from backtest import Trade, simulate_exit, summarize
from data import group_by_day, load_csv
from strategy import Candle, Config, Signal
from strategy2 import Levels, day_levels

TOLERANCE = 5.0    # points a bar may stop short of a level and still count as testing it
LOOKBACK = 10      # bars for the average range and average close
PATTERNS = ("WICK", "EXTREME", "OUTSIDE", "DOJI")
LEVELS = ("R1", "TC", "PIVOT", "BC", "S1")


def _rng(c: Candle) -> float:
    return c.high - c.low


def _body(c: Candle) -> float:
    return abs(c.close - c.open)


def find_pattern(bars: list[Candle], i: int) -> tuple[str, int, float, float] | None:
    """Setup completing on bars[i]: (name, +1 bullish / -1 bearish, setup low, setup high)."""
    if i < LOOKBACK + 2:
        return None
    c, p = bars[i], bars[i - 1]
    past = bars[i - LOOKBACK:i]
    avg_range = sum(_rng(b) for b in past) / LOOKBACK
    avg_close = sum(b.close for b in past) / LOOKBACK
    rng, body = _rng(c), _body(c)
    if rng <= 0 or avg_range <= 0:
        return None

    lower, upper = min(c.open, c.close) - c.low, c.high - max(c.open, c.close)
    if lower >= 2 * body and lower > 0 and c.high - c.close <= 0.35 * rng:
        return "WICK", 1, c.low, c.high
    if upper >= 2 * body and upper > 0 and c.close - c.low <= 0.35 * rng:
        return "WICK", -1, c.low, c.high

    if _rng(p) >= 2 * avg_range and _body(p) >= 0.5 * _rng(p):
        if p.close < p.open and c.close > c.open:
            return "EXTREME", 1, min(p.low, c.low), max(p.high, c.high)
        if p.close > p.open and c.close < c.open:
            return "EXTREME", -1, min(p.low, c.low), max(p.high, c.high)

    if rng >= 1.2 * avg_range:
        if c.low < p.low and c.close > p.high:
            return "OUTSIDE", 1, c.low, c.high
        if c.high > p.high and c.close < p.low:
            return "OUTSIDE", -1, c.low, c.high

    for back in (1, 2):   # doji followed by a confirming close within 2 bars
        d = bars[i - back]
        if _rng(d) <= 0 or _body(d) > 0.1 * _rng(d):
            continue
        between = bars[i - back + 1:i]
        low = min([d.low, c.low] + [b.low for b in between])
        high = max([d.high, c.high] + [b.high for b in between])
        if d.low < avg_close and c.close > d.high and all(b.close <= d.high for b in between):
            return "DOJI", 1, low, high
        if d.high > avg_close and c.close < d.low and all(b.close >= d.low for b in between):
            return "DOJI", -1, low, high
    return None


def level_tested(lv: Levels, direction: int, low: float, high: float, close: float,
                 allowed: tuple[str, ...] = LEVELS) -> str | None:
    values = {"R1": lv.r1, "TC": lv.cpr.tc, "PIVOT": lv.cpr.pivot, "BC": lv.cpr.bc, "S1": lv.s1}
    order = [n for n in LEVELS if n in allowed]
    for name in order if direction < 0 else reversed(order):
        level = values[name]
        if direction > 0 and low <= level + TOLERANCE and close > level:
            return name
        if direction < 0 and high >= level - TOLERANCE and close < level:
            return name
    return None


def find_signal(bars: list[Candle], lv: Levels, cfg: Config, start: int, max_risk: float,
                use_levels: bool = True, allowed: tuple[str, ...] = LEVELS) -> tuple[str, str, Signal, float] | None:
    """First (pattern, level, signal, stop distance) whose entry bar is at or after `start`."""
    for i in range(max(start, 1), len(bars)):
        c, setup = bars[i], bars[i - 1]
        if c.ts.date() != setup.ts.date():
            continue
        if c.ts.time() > cfg.no_entry_after:
            break
        found = find_pattern(bars, i - 1)
        if not found:
            continue
        name, direction, low, high = found
        # Two- and three-bar setups must not lean on the previous day's last candles.
        if name != "WICK" and bars[i - 3].ts.date() != setup.ts.date():
            continue
        level = level_tested(lv, direction, low, high, setup.close, allowed) if use_levels else "ANY"
        if not level:
            continue
        if direction > 0 and c.high > setup.high:
            entry = max(setup.high, c.open)
            if entry - setup.low <= max_risk:
                return name, level, Signal(c.ts, i, "SELL_PUT", entry), entry - setup.low
        if direction < 0 and c.low < setup.low:
            entry = min(setup.low, c.open)
            if setup.high - entry <= max_risk:
                return name, level, Signal(c.ts, i, "SELL_CALL", entry), setup.high - entry
    return None


def run(days: dict, cfg: Config, month: str | None, max_risk: float = 20.0,
        cooldown: int = 30, rr: float = 2.0, use_levels: bool = True,
        allowed: tuple[str, ...] = LEVELS) -> list[tuple[str, str, Trade]]:
    wait = timedelta(minutes=cooldown)
    dates = sorted(days)
    out = []
    for prev_date, d in zip(dates, dates[1:]):
        if month and d.strftime("%Y-%m") != month:
            continue
        lv = day_levels(days[prev_date])
        # Yesterday's bars are kept in front only to feed the lookback averages.
        bars = days[prev_date] + days[d]
        start = len(days[prev_date]) + 1
        while True:
            hit = find_signal(bars, lv, cfg, start, max_risk, use_levels, allowed)
            if not hit:
                break
            name, level, sig, risk = hit
            # delta 1.0 makes stop, target and P&L plain spot points
            trade = simulate_exit(bars, sig, replace(cfg, stop_loss=risk, target=rr * risk), 1.0)
            out.append((name, level, trade))
            resume = trade.exit_ts + wait
            start = max(sum(b.ts < resume for b in bars),
                        next(i for i, b in enumerate(bars) if b.ts == trade.exit_ts) + 1)
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--csv", required=True)
    ap.add_argument("--month", help="YYYY-MM; default is the whole file")
    ap.add_argument("--max-risk", type=float, default=20.0)
    ap.add_argument("--cooldown", type=int, default=30)
    ap.add_argument("--rr", type=float, default=2.0)
    ap.add_argument("--quiet", action="store_true", help="summary only")
    ap.add_argument("--no-levels", action="store_true", help="take the setups anywhere, ignoring pivot levels")
    ap.add_argument("--levels", default=",".join(LEVELS), help="levels to trade, e.g. TC,BC,S1,R1")
    args = ap.parse_args()
    allowed = tuple(s.strip().upper() for s in args.levels.split(","))

    rows = run(group_by_day(load_csv(args.csv)), Config(), args.month, args.max_risk, args.cooldown, args.rr,
               use_levels=not args.no_levels, allowed=allowed)

    if not args.quiet:
        print(f"{'Date':<11}{'Setup':<8}{'Level':<6}{'Side':<6}{'In':<6}{'Entry':>9}  {'Out':<5}{'Exit':>10}{'Points':>8}  Result")
        for name, level, t in rows:
            side = "LONG" if t.side == "SELL_PUT" else "SHORT"
            print(f"{t.entry_ts:%Y-%m-%d} {name:<8}{level:<6}{side:<6}{t.entry_ts:%H:%M} {t.spot_entry:>9.1f}"
                  f"  {t.exit_ts:%H:%M}{t.spot_exit:>10.1f}{t.pnl:>8.1f}  {t.reason}")
        print()
    print(f"{'':<9}{'Trades':>7}{'Wins':>6}{'Win%':>6}{'Tgt':>5}{'Stop':>5}{'Time':>5}{'Net pts':>9}{'MaxDD pts':>10}")

    def line(label: str, trades: list[Trade]) -> None:
        s = summarize(trades)
        print(f"{label:<9}{s['trades']:>7}{s['wins']:>6}{s['win_rate']:>6.1f}{s['targets']:>5}{s['stops']:>5}"
              f"{s['time_exits']:>5}{s['net']:>9.1f}{s['max_drawdown']:>10.1f}")

    line("All", [t for _, _, t in rows])
    for p in PATTERNS:
        line(p, [t for n, _, t in rows if n == p])
    if not args.no_levels:
        for lvl in allowed:
            line(lvl, [t for _, l, t in rows if l == lvl])
    line("Long", [t for _, _, t in rows if t.side == "SELL_PUT"])
    line("Short", [t for _, _, t in rows if t.side == "SELL_CALL"])


if __name__ == "__main__":
    main()
