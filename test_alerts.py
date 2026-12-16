import contextlib
import io
import unittest
from datetime import datetime, timedelta

from alerts import Watcher, crossings
from strategy import Candle

LEVELS = {"R1": 120.0, "TC": 105.0, "BC": 95.0, "S1": 80.0}
T0 = datetime(2026, 10, 22, 9, 30)


def bar(minute: int, o, h, l, c) -> Candle:
    return Candle(T0 + timedelta(minutes=minute), o, h, l, c)


class CrossingTest(unittest.TestCase):
    def test_up_through_one_level(self):
        self.assertEqual(crossings(100, 106, LEVELS), [("TC", "UP")])

    def test_down_through_several_levels_in_order(self):
        self.assertEqual(crossings(110, 79, LEVELS), [("TC", "DOWN"), ("BC", "DOWN"), ("S1", "DOWN")])

    def test_no_cross_inside_range(self):
        self.assertEqual(crossings(96, 104, LEVELS), [])


class WatcherTest(unittest.TestCase):
    def setUp(self):
        self.w = Watcher(LEVELS, mute=True)
        self.quiet = contextlib.redirect_stdout(io.StringIO())
        self.quiet.__enter__()

    def tearDown(self):
        self.quiet.__exit__(None, None, None)

    def test_touch_by_candle_high_without_close_beyond(self):
        self.w.update(bar(0, 100, 101, 99, 100), T0)
        # Spiked to 105.5 and came back to 103: a touch even though no check saw a price above TC.
        self.assertEqual(self.w.update(bar(0, 100, 105.5, 99, 103), T0 + timedelta(minutes=1)), [("TC", "UP")])

    def test_touch_from_above_is_down(self):
        self.w.update(bar(0, 100, 101, 99, 100), T0)
        self.assertEqual(self.w.update(bar(0, 100, 101, 94.5, 97), T0 + timedelta(minutes=1)), [("BC", "DOWN")])

    def test_touch_already_in_first_candle_is_not_alerted(self):
        self.assertEqual(self.w.update(bar(0, 104, 106, 103, 104), T0), [])
        self.assertEqual(self.w.update(bar(0, 104, 106, 103, 104.5), T0 + timedelta(minutes=1)), [])

    def test_one_alert_per_level_per_15_minutes(self):
        self.w.update(bar(0, 100, 101, 99, 100), T0)
        self.assertEqual(len(self.w.update(bar(0, 100, 106, 99, 104), T0 + timedelta(minutes=1))), 1)
        # New candles keep touching TC: muted until 15 minutes after the alert.
        self.assertEqual(self.w.update(bar(5, 104, 106, 103, 104), T0 + timedelta(minutes=6)), [])
        self.assertEqual(self.w.update(bar(10, 104, 106, 103, 104), T0 + timedelta(minutes=11)), [])
        self.assertEqual(len(self.w.update(bar(15, 104, 106, 103, 104), T0 + timedelta(minutes=16))), 1)

    def test_alert_is_sent_to_notifier(self):
        sent = []
        w = Watcher(LEVELS, mute=True, notify=sent.append)
        w.update(bar(0, 100, 101, 99, 100), T0)
        w.update(bar(0, 100, 106, 99, 104), T0 + timedelta(minutes=1))
        self.assertEqual(len(sent), 1)
        self.assertIn("touched TC 105.00 from below", sent[0])

    def test_different_levels_alert_independently(self):
        self.w.update(bar(0, 100, 101, 99, 100), T0)
        self.w.update(bar(0, 100, 106, 99, 104), T0 + timedelta(minutes=1))
        self.assertEqual(self.w.update(bar(5, 104, 104, 94, 96), T0 + timedelta(minutes=6)), [("BC", "DOWN")])


if __name__ == "__main__":
    unittest.main()
