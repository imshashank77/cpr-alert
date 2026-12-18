"""List the candlestick reversal setups on one day's Nifty 5-minute candles.

Setups are the four from strategy4.py (wick, extreme, outside, doji reversal). Each
is tagged with the pivot level it formed at, if any.

Usage:
    python patterns.py                 # latest session
    python patterns.py --day 2026-12-16
"""
import argparse
from datetime import date

from data import daily_candle, fetch_yahoo, group_by_day
from paper import merge_live_tick
from strategy2 import day_levels
from strategy4 import find_pattern, level_tested


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--day", type=date.fromisoformat, help="YYYY-MM-DD; default is the latest session")
    args = ap.parse_args()

    days = group_by_day(merge_live_tick(fetch_yahoo("5m", "60d")))
    dates = sorted(days)
    day = args.day or dates[-1]
    if day not in days or dates.index(day) == 0:
        raise SystemExit(f"No 5-minute data for {day} and the day before it")
    prev = days[dates[dates.index(day) - 1]]
    try:
        official = daily_candle(prev[0].ts.date())
    except Exception:
        official = None
    lv = day_levels([official] if official else prev)

    bars = prev + days[day]
    print(f"Patterns on {day}  (R1 {lv.r1:,.1f}  TC {lv.cpr.tc:,.1f}  P {lv.cpr.pivot:,.1f}  "
          f"BC {lv.cpr.bc:,.1f}  S1 {lv.s1:,.1f})")
    print(f"{'Time':<7}{'Setup':<9}{'Side':<9}{'Close':>10}  At level")
    count = 0
    for i in range(len(prev), len(bars)):
        found = find_pattern(bars, i)
        if not found:
            continue
        name, direction, low, high = found
        # Two- and three-bar setups must not lean on yesterday's last candles.
        if name != "WICK" and i - len(prev) < 2:
            continue
        c = bars[i]
        level = level_tested(lv, direction, low, high, c.close) or "-"
        side = "Bullish" if direction > 0 else "Bearish"
        print(f"{c.ts:%H:%M}  {name:<9}{side:<9}{c.close:>10,.1f}  {level}")
        count += 1
    print(f"\n{count} setups on {len(days[day])} candles")


if __name__ == "__main__":
    main()
