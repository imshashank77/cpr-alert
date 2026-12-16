"""Backtest the CPR breakout strategy on Nifty spot candles.

Option premium is NOT real here: there is no historical option data, so the premium
move is estimated as  delta x spot move.  Treat the rupee results as a rough guide to
the signal quality, not as what the option trade would actually have paid.

Usage:
    python backtest.py                 # fetch last 60 days of 5-minute Nifty from Yahoo
    python backtest.py --csv nifty.csv # use your own candles
    python backtest.py --interval 15m --delta 0.45
"""
import argparse
from dataclasses import dataclass
from datetime import datetime

from cpr import compute_cpr
from data import fetch_yahoo, group_by_day, load_csv, save_csv
from strategy import Candle, Config, Signal, find_signals


@dataclass(frozen=True)
class Trade:
    entry_ts: datetime
    exit_ts: datetime
    side: str
    spot_entry: float
    spot_exit: float
    pnl: float      # rupees of premium per unit, positive = profit
    reason: str     # "TARGET", "STOP" or "TIME"


def simulate_exit(candles: list[Candle], sig: Signal, cfg: Config, delta: float) -> Trade:
    """Walk forward from the entry candle until stop, target or square-off time."""
    bullish = sig.side == "SELL_PUT"
    direction = 1 if bullish else -1
    # Spot levels at which the short option would have gained `target` / lost `stop_loss`.
    target_spot = sig.spot_entry + direction * cfg.target / delta
    stop_spot = sig.spot_entry - direction * cfg.stop_loss / delta

    for c in candles[sig.index:]:
        hit_stop = c.low <= stop_spot if bullish else c.high >= stop_spot
        hit_target = c.high >= target_spot if bullish else c.low <= target_spot
        # If both are inside one candle we can't know the order: assume the stop came first.
        if hit_stop:
            return Trade(sig.ts, c.ts, sig.side, sig.spot_entry, stop_spot, -cfg.stop_loss, "STOP")
        if hit_target:
            return Trade(sig.ts, c.ts, sig.side, sig.spot_entry, target_spot, cfg.target, "TARGET")
        if c.ts.time() >= cfg.square_off:
            pnl = direction * (c.close - sig.spot_entry) * delta
            return Trade(sig.ts, c.ts, sig.side, sig.spot_entry, c.close, pnl, "TIME")
    last = candles[-1]
    pnl = direction * (last.close - sig.spot_entry) * delta
    return Trade(sig.ts, last.ts, sig.side, sig.spot_entry, last.close, pnl, "TIME")


def run(candles: list[Candle], cfg: Config, delta: float) -> list[Trade]:
    days = group_by_day(candles)
    dates = sorted(days)
    trades: list[Trade] = []
    for prev_date, date in zip(dates, dates[1:]):
        prev = days[prev_date]
        cpr = compute_cpr(max(c.high for c in prev), min(c.low for c in prev), prev[-1].close)
        today = days[date]
        start = 0
        taken = 0
        while cfg.max_trades_per_day is None or taken < cfg.max_trades_per_day:
            sig = find_signals(today, cpr, cfg, start)
            if not sig:
                break
            trade = simulate_exit(today, sig, cfg, delta)
            trades.append(trade)
            taken += 1
            start = next(i for i, c in enumerate(today) if c.ts == trade.exit_ts) + 1
    return trades


def summarize(trades: list[Trade]) -> dict:
    wins = [t for t in trades if t.pnl > 0]
    equity = peak = max_dd = 0.0
    for t in trades:
        equity += t.pnl
        peak = max(peak, equity)
        max_dd = max(max_dd, peak - equity)
    return {
        "trades": len(trades),
        "wins": len(wins),
        "win_rate": 100 * len(wins) / len(trades) if trades else 0.0,
        "net": equity,
        "max_drawdown": max_dd,
        "targets": sum(t.reason == "TARGET" for t in trades),
        "stops": sum(t.reason == "STOP" for t in trades),
        "time_exits": sum(t.reason == "TIME" for t in trades),
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--csv", help="CSV with datetime,open,high,low,close (IST)")
    ap.add_argument("--interval", default="5m", help="Yahoo candle size: 5m or 15m")
    ap.add_argument("--delta", type=float, default=0.4, help="assumed option delta for premium estimate")
    ap.add_argument("--max-trades", type=int, default=None, help="cap trades per day (default: no limit)")
    ap.add_argument("--save", help="save fetched candles to this CSV")
    args = ap.parse_args()

    candles = load_csv(args.csv) if args.csv else fetch_yahoo(args.interval)
    if args.save:
        save_csv(candles, args.save)
    cfg = Config(max_trades_per_day=args.max_trades)
    trades = run(candles, cfg, args.delta)

    print(f"{'Entry':<17}{'Side':<11}{'Spot in':>10}{'Spot out':>10}{'P&L':>8}  Exit")
    for t in trades:
        print(f"{t.entry_ts:%Y-%m-%d %H:%M} {t.side:<11}{t.spot_entry:>10.1f}{t.spot_exit:>10.1f}{t.pnl:>8.1f}  {t.reason}")
    s = summarize(trades)
    print(f"\nCandles: {candles[0].ts:%Y-%m-%d} to {candles[-1].ts:%Y-%m-%d}, assumed delta {args.delta}")
    print(f"Trades {s['trades']} | wins {s['wins']} ({s['win_rate']:.0f}%) | "
          f"target {s['targets']} / stop {s['stops']} / time {s['time_exits']}")
    print(f"Net {s['net']:.1f} Rs premium per unit | max drawdown {s['max_drawdown']:.1f}")
    print("Premium P&L is estimated from spot (delta x move), before brokerage and slippage.")


if __name__ == "__main__":
    main()
