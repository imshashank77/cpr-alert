"""How often does Nifty stay inside S1-R1 and S2-R2 from 9:30 to the close?

This is the spot-side question behind an intraday short strangle with strikes at
those levels. It uses no option prices.

Usage:
    python range_study.py --csv nifty_5min_3years.csv
"""
import argparse
import statistics
from datetime import time

from cpr import compute_cpr
from data import group_by_day, load_csv

ENTRY = time(9, 30)


def study(days: dict) -> list[dict]:
    dates = sorted(days)
    rows = []
    for p, k in zip(dates, dates[1:]):
        prev, today = days[p], days[k]
        if len(today) < 70:   # skip short sessions
            continue
        high, low = max(c.high for c in prev), min(c.low for c in prev)
        cpr = compute_cpr(high, low, prev[-1].close)
        r1, s1 = 2 * cpr.pivot - low, 2 * cpr.pivot - high
        r2, s2 = cpr.pivot + (high - low), cpr.pivot - (high - low)
        after = [c for c in today if c.ts.time() >= ENTRY]
        start, close = after[0].open, today[-1].close
        hi, lo = max(c.high for c in after), min(c.low for c in after)
        rows.append({
            "width": 100 * (cpr.tc - cpr.bc) / cpr.pivot,
            "in1": s1 < start < r1, "touch1": hi >= r1 or lo <= s1, "close1": s1 < close < r1,
            "in2": s2 < start < r2, "touch2": hi >= r2 or lo <= s2, "close2": s2 < close < r2,
            "span1": 100 * (r1 - s1) / cpr.pivot, "span2": 100 * (r2 - s2) / cpr.pivot,
        })
    return rows


def report(name: str, rows: list[dict]) -> None:
    out = f"{name:<12}{len(rows):>5}"
    for n in ("1", "2"):
        inside = [r for r in rows if r["in" + n]]
        untouched = 100 * sum(not r["touch" + n] for r in inside) / len(inside)
        closed = 100 * sum(r["close" + n] for r in inside) / len(inside)
        out += f"{len(inside):>8}{untouched:>10.1f}{closed:>9.1f}"
    print(out)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", required=True)
    args = ap.parse_args()
    rows = study(group_by_day(load_csv(args.csv)))
    widths = sorted(r["width"] for r in rows)
    q1, q2 = widths[len(widths) // 3], widths[2 * len(widths) // 3]

    print(f"{'':<12}{'Days':>5}{'In S1-R1':>8}{'Untouched%':>10}{'ClosedIn%':>9}"
          f"{'In S2-R2':>8}{'Untouched%':>10}{'ClosedIn%':>9}")
    report("All days", rows)
    report("Narrow CPR", [r for r in rows if r["width"] < q1])
    report("Medium CPR", [r for r in rows if q1 <= r["width"] < q2])
    report("Wide CPR", [r for r in rows if r["width"] >= q2])
    print(f"\nCPR width cut-offs: narrow < {q1:.3f}% of pivot, wide >= {q2:.3f}%")
    print(f"Median distance S1 to R1: {statistics.median(r['span1'] for r in rows):.2f}% of Nifty, "
          f"S2 to R2: {statistics.median(r['span2'] for r in rows):.2f}%")


if __name__ == "__main__":
    main()
