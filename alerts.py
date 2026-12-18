"""Sound alert when Nifty touches R1, TC, BC or S1.

Levels come from the previous trading day. Checks the price every few seconds
during market hours. A level counts as touched when the running 5-minute candle's
high-low range reaches it, so quick spikes between checks are not missed. Each
level alerts at most once per 15 minutes. The tone rises when price came to the
level from below and falls when it came from above.

Usage:
    python alerts.py                 # live, until 15:30
    python alerts.py --poll 10       # check every 10 seconds
    python alerts.py --test-sound    # play both alert sounds and exit
    python alerts.py --replay 2026-10-19 --mute   # replay a past day's 5-minute candles
    python alerts.py --service       # run forever on a server, every weekday session

Phone notifications go out automatically when Telegram or ntfy is set up in .env
(see notify.py). Each alert and each morning's levels are sent.
"""
import argparse
import time as time_mod
from datetime import date, datetime, time, timedelta

import notify
from data import daily_candle, fetch_yahoo, group_by_day
from paper import merge_live_tick, now_ist
from strategy import Candle
from strategy2 import day_levels

try:
    import winsound
except ImportError:  # not on Windows
    winsound = None

MARKET_OPEN = time(9, 14)
MARKET_CLOSE = time(15, 30)
NO_SESSION_AFTER = time(10, 0)   # no candle by then means the market is closed today
DATA_DOWN_WARNING = timedelta(minutes=5)   # tell the phone when prices fail for this long
SPLIT_AT = time(12, 0)       # --split: a run started before this is the morning half...
MORNING_END = time(12, 45)   # ...and stops here, after the afternoon half has taken over
REPEAT_AFTER = timedelta(minutes=15)   # each level alerts at most once per 15 minutes
WATCHED = ("R1", "TC", "BC", "S1")


def levels_for(prev_day: list) -> dict[str, float]:
    # Prefer the official daily high, low and close so levels match broker charts.
    try:
        official = daily_candle(prev_day[0].ts.date())
    except Exception:  # fall back to the 5-minute candles if the daily fetch fails
        official = None
    lv = day_levels([official] if official else prev_day)
    return {"R1": lv.r1, "TC": lv.cpr.tc, "BC": lv.cpr.bc, "S1": lv.s1}


def crossings(before: float, after: float, levels: dict[str, float]) -> list[tuple[str, str]]:
    """Levels passed when price moves from `before` to `after`, in the order they were crossed."""
    if after > before:
        hit = [(n, v) for n, v in levels.items() if before < v <= after]
        return [(n, "UP") for n, _ in sorted(hit, key=lambda x: x[1])]
    if after < before:
        hit = [(n, v) for n, v in levels.items() if after <= v < before]
        return [(n, "DOWN") for n, _ in sorted(hit, key=lambda x: -x[1])]
    return []


def play(direction: str, mute: bool = False) -> None:
    if mute:
        return
    if winsound is None:
        print("\a", end="", flush=True)
        return
    tones = (800, 1100, 1500) if direction == "UP" else (1500, 1100, 800)
    for hz in tones:
        winsound.Beep(hz, 180)


def where(price: float, levels: dict[str, float]) -> str:
    above = [n for n, v in levels.items() if price > v]
    below = [n for n, v in levels.items() if price <= v]
    if not above:
        return "below S1"
    if not below:
        return "above R1"
    return f"between {min(above, key=lambda n: price - levels[n])} and {min(below, key=lambda n: levels[n] - price)}"


class Watcher:
    def __init__(self, levels: dict[str, float], mute: bool = False, notify=None):
        self.levels = levels
        self.mute = mute
        self.notify = notify   # optional callable(text) for phone notifications
        self.last_price: float | None = None
        self.last_alert: dict[str, datetime] = {}
        self.seen: set[tuple[datetime, str]] = set()   # (candle start, level) already handled

    def update(self, candle: Candle, at: datetime) -> list[tuple[str, str]]:
        """Check the running candle; returns [(level, "UP"/"DOWN")] for alerts fired."""
        price = candle.close
        touched = {n for n, v in self.levels.items() if candle.low <= v <= candle.high}
        if self.last_price is not None:
            touched |= {n for n, _ in crossings(self.last_price, price, self.levels)}
        came_from = self.last_price if self.last_price is not None else candle.open
        first = self.last_price is None
        fired = []
        for name in sorted(touched, key=lambda n: -self.levels[n]):
            if (candle.ts, name) in self.seen:
                continue
            self.seen.add((candle.ts, name))
            # A touch already in the candle when watching starts is history, not an alert.
            if first:
                continue
            prev = self.last_alert.get(name)
            if prev and at - prev < REPEAT_AFTER:
                continue
            self.last_alert[name] = at
            direction = "UP" if came_from < self.levels[name] else "DOWN"
            fired.append((name, direction))
            side = "from below" if direction == "UP" else "from above"
            message = f"Nifty {price:,.2f} touched {name} {self.levels[name]:,.2f} {side} at {at:%H:%M}"
            print(f"[{at:%H:%M:%S}] {message}", flush=True)
            play(direction, self.mute)
            if self.notify:
                self.notify(message)
        self.last_price = price
        return fired


def print_levels(day: date, levels: dict[str, float], price: float | None) -> None:
    text = "  ".join(f"{n} {levels[n]:,.2f}" for n in WATCHED)
    print(f"Alerts for {day}: {text}", flush=True)
    if price is not None:
        print(f"Nifty now {price:,.2f}, {where(price, levels)}", flush=True)


def replay(day: date, mute: bool) -> None:
    days = group_by_day(merge_live_tick(fetch_yahoo("5m", "60d")))
    prev = [d for d in sorted(days) if d < day]
    if day not in days or not prev:
        raise SystemExit(f"No data for {day} and the day before it in the last 60 days")
    levels = levels_for(days[prev[-1]])
    print_levels(day, levels, days[day][0].open)
    w = Watcher(levels, mute)
    first = days[day][0]
    w.update(Candle(first.ts - timedelta(minutes=5), first.open, first.open, first.open, first.open), first.ts)
    for c in days[day]:
        w.update(c, c.ts + timedelta(minutes=5))


def levels_message(day: date, levels: dict[str, float]) -> str:
    return f"CPR levels {day:%d %b}\n" + "\n".join(f"{n}: {levels[n]:,.2f}" for n in WATCHED)


def live(poll: int, mute: bool, notify=None, start_at: time | None = None,
         stop_at: time = MARKET_CLOSE) -> None:
    """Watch today's session from `start_at` (default: now) until `stop_at`."""
    today = now_ist().date()
    if start_at and now_ist().time() < start_at:
        wait = datetime.combine(today, start_at) - now_ist()
        print(f"[{now_ist():%H:%M:%S}] waiting until {start_at:%H:%M}", flush=True)
        time_mod.sleep(wait.total_seconds())
    watcher: Watcher | None = None
    failing_since: datetime | None = None
    warned = False
    while now_ist().time() < stop_at:
        try:
            days = group_by_day(merge_live_tick(fetch_yahoo("5m", "5d")))
        except Exception as e:  # keep watching through network hiccups
            print(f"[{now_ist():%H:%M:%S}] data fetch failed ({e}); retrying", flush=True)
            failing_since = failing_since or now_ist()
            # On a server nobody watches the log, so say so on the phone once.
            if notify and not warned and now_ist() - failing_since >= DATA_DOWN_WARNING:
                notify(f"Alerts are not getting Nifty prices since {failing_since:%H:%M} ({e}). Still retrying.")
                warned = True
            time_mod.sleep(poll)
            continue
        if warned and notify:
            notify("Nifty prices are coming through again; alerts are back on.")
        failing_since, warned = None, False
        if today in days:
            candle = days[today][-1]
            if watcher is None:
                prev = [d for d in sorted(days) if d < today]
                watcher = Watcher(levels_for(days[prev[-1]]), mute, notify)
                print_levels(today, watcher.levels, candle.close)
                # Only the morning start sends the day's levels, not a later restart.
                if notify and now_ist().time() < NO_SESSION_AFTER:
                    notify(levels_message(today, watcher.levels))
            watcher.update(candle, now_ist())
        elif watcher is None:
            if now_ist().time() >= NO_SESSION_AFTER:
                print(f"[{now_ist():%H:%M:%S}] no trading today (holiday?), stopping", flush=True)
                return
            print(f"[{now_ist():%H:%M:%S}] waiting for today's first candle", flush=True)
        time_mod.sleep(poll)
    print(f"[{now_ist():%H:%M:%S}] stopped at {stop_at:%H:%M}", flush=True)


def service(poll: int, mute: bool, notify=None) -> None:
    """Run forever: watch each weekday's session, sleep in between (for a server)."""
    while True:
        now = now_ist()
        if now.weekday() < 5 and now.time() < MARKET_CLOSE:
            start = datetime.combine(now.date(), MARKET_OPEN)
            if now < start:
                print(f"[{now:%Y-%m-%d %H:%M}] sleeping until {MARKET_OPEN:%H:%M}", flush=True)
                time_mod.sleep((start - now).total_seconds())
            live(poll, mute, notify)
        now = now_ist()
        tomorrow = datetime.combine(now.date() + timedelta(days=1), time(0, 1))
        time_mod.sleep(max(60.0, (tomorrow - now).total_seconds()))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--poll", type=int, default=15, help="seconds between price checks")
    ap.add_argument("--mute", action="store_true", help="print alerts without sound")
    ap.add_argument("--test-sound", action="store_true")
    ap.add_argument("--replay", help="YYYY-MM-DD: replay that day's 5-minute candles")
    ap.add_argument("--service", action="store_true",
                    help="run forever, every weekday session (for a server); implies --mute")
    ap.add_argument("--no-notify", action="store_true", help="don't send phone notifications")
    ap.add_argument("--start-at", type=time.fromisoformat, help="HH:MM IST to start watching (default now)")
    ap.add_argument("--stop-at", type=time.fromisoformat, default=MARKET_CLOSE, help="HH:MM IST to stop")
    ap.add_argument("--split", action="store_true",
                    help=f"for 6-hour job limits: started before {SPLIT_AT:%H:%M}, stop at {MORNING_END:%H:%M}; "
                         "started later, run to the close")
    args = ap.parse_args()
    if args.split and now_ist().time() < SPLIT_AT:
        args.stop_at = MORNING_END

    notify.load_env()
    send = None
    if not args.no_notify and notify.channels():
        send = notify.send
        print("Phone notifications on:", ", ".join(notify.channels()), flush=True)

    if args.test_sound:
        print("UP alert")
        play("UP")
        time_mod.sleep(0.5)
        print("DOWN alert")
        play("DOWN")
    elif args.replay:
        replay(date.fromisoformat(args.replay), args.mute)
    elif args.service:
        service(args.poll, True, send)
    else:
        live(args.poll, args.mute, send, args.start_at, args.stop_at)


if __name__ == "__main__":
    main()
