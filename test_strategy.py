import unittest
from datetime import datetime

from backtest import simulate_exit, run
from cpr import CPR, compute_cpr
from strategy import Candle, Config, find_signals


def c(hhmm: str, o, h, l, cl, day=2) -> Candle:
    hh, mm = map(int, hhmm.split(":"))
    return Candle(datetime(2026, 1, day, hh, mm), o, h, l, cl)


CPR_ = CPR(pivot=100, bc=95, tc=105)
CFG = Config()


class CprTest(unittest.TestCase):
    def test_levels(self):
        cpr = compute_cpr(110, 90, 106)
        self.assertAlmostEqual(cpr.pivot, 102)
        self.assertAlmostEqual(cpr.bc, 100)
        self.assertAlmostEqual(cpr.tc, 104)

    def test_tc_always_on_top(self):
        cpr = compute_cpr(110, 90, 91)
        self.assertGreater(cpr.tc, cpr.bc)


class SignalTest(unittest.TestCase):
    def test_long_entry_when_next_candle_breaks_high(self):
        day = [c("09:30", 103, 108, 102, 107), c("09:35", 107, 109, 106, 108)]
        sig = find_signals(day, CPR_, CFG)
        self.assertEqual(sig.side, "SELL_PUT")
        self.assertEqual(sig.spot_entry, 108)
        self.assertEqual(sig.index, 1)

    def test_no_entry_if_next_candle_stays_below_high(self):
        day = [c("09:30", 103, 108, 102, 107), c("09:35", 107, 108, 106, 107.5)]
        self.assertIsNone(find_signals(day, CPR_, CFG))

    def test_no_long_if_candle_never_touched_cpr(self):
        day = [c("09:30", 110, 113, 109, 112), c("09:35", 112, 115, 111, 114)]
        self.assertIsNone(find_signals(day, CPR_, CFG))

    def test_short_entry_when_next_candle_breaks_low(self):
        day = [c("09:30", 97, 98, 92, 93), c("09:35", 93, 94, 90, 91)]
        sig = find_signals(day, CPR_, CFG)
        self.assertEqual(sig.side, "SELL_CALL")
        self.assertEqual(sig.spot_entry, 92)

    def test_no_entry_after_cutoff(self):
        day = [c("14:45", 103, 108, 102, 107), c("14:50", 107, 109, 106, 108)]
        self.assertIsNone(find_signals(day, CPR_, CFG))


class ExitTest(unittest.TestCase):
    def setUp(self):
        self.entry = [c("09:30", 103, 108, 102, 107), c("09:35", 107, 109, 106, 108)]

    def trade(self, later):
        day = self.entry + later
        return simulate_exit(day, find_signals(day, CPR_, CFG), CFG, delta=0.5)

    def test_target(self):
        # delta 0.5: 20 Rs target = 40 spot points up from 108
        t = self.trade([c("09:40", 108, 149, 107, 148)])
        self.assertEqual((t.reason, t.pnl), ("TARGET", 20))

    def test_stop(self):
        # delta 0.5: 10 Rs stop = 20 spot points down from 108
        t = self.trade([c("09:40", 108, 109, 87, 88)])
        self.assertEqual((t.reason, t.pnl), ("STOP", -10))

    def test_stop_wins_when_both_hit_in_one_candle(self):
        t = self.trade([c("09:40", 108, 150, 80, 120)])
        self.assertEqual(t.reason, "STOP")

    def test_time_exit(self):
        t = self.trade([c("15:15", 108, 114, 107, 112)])
        self.assertEqual(t.reason, "TIME")
        self.assertAlmostEqual(t.pnl, 2.0)


class RunTest(unittest.TestCase):
    def test_uses_previous_day_for_cpr(self):
        # Day 1: H110 L90 C106 -> TC 104, BC 100
        day1 = [c("09:15", 100, 110, 90, 106, day=1)]
        day2 = [c("09:30", 103, 106, 102, 105, day=2), c("09:35", 105, 107, 104, 106, day=2),
                c("09:40", 106, 160, 105, 158, day=2)]
        trades = run(day1 + day2, CFG, delta=0.5)
        self.assertEqual(len(trades), 1)
        self.assertEqual(trades[0].reason, "TARGET")


if __name__ == "__main__":
    unittest.main()
