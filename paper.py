"""Live paper trading of the CPR breakout strategy. No orders are sent anywhere.

Polls Nifty spot candles from Yahoo, prints an alert on every entry and exit, and
writes the day's trades to paper_trades_<date>.csv.

Option premium is still estimated (delta x spot move) until a broker feed is wired in.

Usage:
    python paper.py
    python paper.py --delta 0.45 --poll 15
"""
import argparse
import csv
import time as time_mod
from dataclasses import replace
from datetime import datetime, time

from backtest import Trade, simulate_exit
from cpr import compute_cpr
from data import IST, fetch_yahoo, group_by_day
from strategy import Candle, Config, Signal, find_signals

MARKET_CLOSE = time(15, 30)


def now_ist() -> datetime:
    return datetime.now(IST).replace(tzinfo=None)


def merge_live_tick(candles: list[Candle]) -> list[Candle]:
    """Yahoo appends the running bar with an off-grid timestamp; fold it into its 5-minute bar."""
    out: list[Candle] = []
    for c in candles:
        start = c.ts.replace(minute=c.ts.minute - c.ts.minute % 5, second=0, microsecond=0)
        if out and out[-1].ts == start:
            p = out[-1]
            out[-1] = Candle(start, p.open, max(p.high, c.high), min(p.low, c.low), c.close)
        else:
            out.append(Candle(start, c.open, c.high, c.low, c.close))
    return out


def is_open(trade: Trade, last: Candle, cfg: Config) -> bool:
    return trade.reason == "TIME" and trade.exit_ts == last.ts and last.ts.time() < cfg.square_off


def write_log(path: str, trades: list[Trade], last: Candle, cfg: Config) -> None:
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["entry_time", "side", "spot_entry", "exit_time", "spot_exit", "est_premium_pnl", "status"])
        for t in trades:
            open_ = is_open(t, last, cfg)
            w.writerow([f"{t.entry_ts:%H:%M}", t.side, round(t.spot_entry, 2),
                        "" if open_ else f"{t.exit_ts:%H:%M}", round(t.spot_exit, 2),
                        round(t.pnl, 2), "OPEN" if open_ else t.reason])


def say(msg: str) -> None:
    print(f"\a[{now_ist():%H:%M:%S}] {msg}", flush=True)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--delta", type=float, default=0.4)
    ap.add_argument("--poll", type=int, default=20, help="seconds between data checks")
    args = ap.parse_args()
    cfg = Config()

    today = now_ist().date()
    log_path = f"paper_trades_{today}.csv"
    # Entries and exits are locked the moment they fire, so later revisions of the
    # data feed cannot change a fill that has already been reported.
    closed: list[Trade] = []
    open_sig: Signal | None = None
    resume_after: datetime | None = None   # no new entry until a candle later than this
    cpr = None
    trades: list[Trade] = []

    while True:
        try:
            days = group_by_day(merge_live_tick(fetch_yahoo("5m", "5d")))
        except Exception as e:  # network hiccups should not stop the session
            print(f"[{now_ist():%H:%M:%S}] data fetch failed ({e}); retrying", flush=True)
            time_mod.sleep(args.poll)
            continue

        dates = sorted(days)
        if dates[-1] == today and len(dates) >= 2:
            prev, candles = days[dates[-2]], days[today]
            if cpr is None:
                cpr = compute_cpr(max(c.high for c in prev), min(c.low for c in prev), prev[-1].close)
                say(f"PAPER MODE {today}  TC {cpr.tc:.2f}  Pivot {cpr.pivot:.2f}  BC {cpr.bc:.2f}")
            last = candles[-1]
            index_of = {c.ts: i for i, c in enumerate(candles)}
            current: Trade | None = None
            while True:
                if open_sig is None:
                    start = 0 if resume_after is None else sum(c.ts <= resume_after for c in candles)
                    sig = find_signals(candles, cpr, cfg, start)
                    if not sig:
                        break
                    open_sig = sig
                    opt = "PUT" if sig.side == "SELL_PUT" else "CALL"
                    say(f"ENTRY {sig.ts:%H:%M} sell {opt} near {cfg.target_premium:.0f} premium, "
                        f"spot {sig.spot_entry:.1f}")
                if open_sig.ts not in index_of:   # feed dropped the entry candle; wait for it
                    break
                trade = simulate_exit(candles, replace(open_sig, index=index_of[open_sig.ts]), cfg, args.delta)
                if is_open(trade, last, cfg):
                    current = trade
                    break
                say(f"EXIT  {trade.exit_ts:%H:%M} {trade.reason} spot {trade.spot_exit:.1f}  "
                    f"est. P&L {trade.pnl:+.1f} Rs")
                closed.append(trade)
                resume_after, open_sig = trade.exit_ts, None
            trades = closed + ([current] if current else [])
            write_log(log_path, trades, last, cfg)
        elif cpr is None:
            print(f"[{now_ist():%H:%M:%S}] no candles for {today} yet", flush=True)

        if now_ist().time() >= MARKET_CLOSE:
            break
        time_mod.sleep(args.poll)

    say(f"DAY END  trades {len(trades)}  wins {sum(t.pnl > 0 for t in closed)}  "
        f"est. net {sum(t.pnl for t in closed):+.1f} Rs premium per unit  (log: {log_path})")


if __name__ == "__main__":
    main()
