"""CPR breakout signals on Nifty spot candles.

Long setup  : a candle tests the CPR (low touches TC or below) and closes above TC.
              If the very next candle trades above that candle's high -> SELL PUT.
Short setup : a candle tests the CPR (high touches BC or above) and closes below BC.
              If the very next candle trades below that candle's low -> SELL CALL.
"""
from dataclasses import dataclass
from datetime import datetime, time

from cpr import CPR


@dataclass(frozen=True)
class Candle:
    ts: datetime
    open: float
    high: float
    low: float
    close: float


@dataclass(frozen=True)
class Signal:
    ts: datetime          # candle on which the entry triggered
    index: int            # position of that candle in the day's list
    side: str             # "SELL_PUT" (bullish) or "SELL_CALL" (bearish)
    spot_entry: float     # spot level that triggered the entry


@dataclass(frozen=True)
class Config:
    target_premium: float = 120.0   # sell the option whose premium is nearest this
    stop_loss: float = 10.0         # rupees of premium
    target: float = 20.0            # rupees of premium
    max_trades_per_day: int | None = None   # None = no limit, re-enter after each exit
    no_entry_after: time = time(14, 45)
    square_off: time = time(15, 15)


def is_long_breakout(c: Candle, cpr: CPR) -> bool:
    return c.low <= cpr.tc and c.close > cpr.tc


def is_short_breakout(c: Candle, cpr: CPR) -> bool:
    return c.high >= cpr.bc and c.close < cpr.bc


def entry_on_next_candle(breakout: Candle, nxt: Candle, cpr: CPR) -> tuple[str, float] | None:
    """Return (side, spot entry level) if `nxt` confirms `breakout`, else None."""
    if is_long_breakout(breakout, cpr) and nxt.high > breakout.high:
        # A gap above the trigger fills at the open, not at the trigger.
        return "SELL_PUT", max(breakout.high, nxt.open)
    if is_short_breakout(breakout, cpr) and nxt.low < breakout.low:
        return "SELL_CALL", min(breakout.low, nxt.open)
    return None


def find_signals(candles: list[Candle], cpr: CPR, cfg: Config, start: int = 0) -> Signal | None:
    """First signal in one day's candles at or after index `start`."""
    for i in range(max(start, 0), len(candles) - 1):
        nxt = candles[i + 1]
        if nxt.ts.time() > cfg.no_entry_after:
            break
        hit = entry_on_next_candle(candles[i], nxt, cpr)
        if hit:
            return Signal(ts=nxt.ts, index=i + 1, side=hit[0], spot_entry=hit[1])
    return None
