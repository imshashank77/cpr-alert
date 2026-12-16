"""Nifty spot candles: fetch from Yahoo Finance (last ~60 days of intraday) or load a CSV."""
import csv
import json
import urllib.request
from datetime import datetime, timedelta, timezone

from strategy import Candle

IST = timezone(timedelta(hours=5, minutes=30))
YAHOO_URL = "https://query1.finance.yahoo.com/v8/finance/chart/%5ENSEI?interval={interval}&range={range}"


def fetch_yahoo(interval: str = "5m", range_: str = "60d") -> list[Candle]:
    req = urllib.request.Request(
        YAHOO_URL.format(interval=interval, range=range_),
        headers={"User-Agent": "Mozilla/5.0"},
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        result = json.load(resp)["chart"]["result"][0]
    quote = result["indicators"]["quote"][0]
    candles = []
    for ts, o, h, l, c in zip(result["timestamp"], quote["open"], quote["high"], quote["low"], quote["close"]):
        if None in (o, h, l, c):
            continue
        candles.append(Candle(datetime.fromtimestamp(ts, IST).replace(tzinfo=None), o, h, l, c))
    return candles


def daily_candle(day) -> Candle | None:
    """Yahoo's daily candle for `day`. Its close is NSE's official close, which is a
    weighted average of the last 30 minutes and differs from the last 5-minute close."""
    for c in fetch_yahoo("1d", "1mo"):
        if c.ts.date() == day:
            return c
    return None


def save_csv(candles: list[Candle], path: str) -> None:
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["datetime", "open", "high", "low", "close"])
        for c in candles:
            w.writerow([c.ts.isoformat(sep=" "), c.open, c.high, c.low, c.close])


def _parse_ts(s: str) -> datetime:
    # ISO (2026-01-02 09:15:00) or day-first (02-01-2026 09:15)
    for fmt in ("%d-%m-%Y %H:%M", "%d-%m-%Y %H:%M:%S"):
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            pass
    return datetime.fromisoformat(s)


def load_csv(path: str) -> list[Candle]:
    with open(path, newline="") as f:
        rows = [{k.strip().lower(): v for k, v in r.items()} for r in csv.DictReader(f)]
    candles = [
        Candle(_parse_ts(r["datetime"].strip()), float(r["open"]), float(r["high"]),
               float(r["low"]), float(r["close"]))
        for r in rows
    ]
    return sorted(candles, key=lambda c: c.ts)


def group_by_day(candles: list[Candle]) -> dict:
    days: dict = {}
    for c in candles:
        days.setdefault(c.ts.date(), []).append(c)
    return days
