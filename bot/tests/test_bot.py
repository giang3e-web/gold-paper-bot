"""Offline tests with made-up candles. They only check the maths; nothing here is written to the
bot's real data. Run: python -m unittest discover -s bot/tests -t bot"""
import json
import math
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import paper_bot  # noqa: E402
from strategy import H4, M15, atr, crossover_signals, ema, lot_size, resample  # noqa: E402

CFG = json.loads((Path(__file__).resolve().parent.parent / "config.json").read_text(encoding="utf-8"))
CFG["use_session"] = False
CFG.update({"timeframe": "15m", "tf_seconds": 900, "trend_tf_seconds": 14400,
            "max_signal_age_minutes": 50, "max_data_age_minutes": 60})


def make_m15(start, closes, spread=1.0):
    out = []
    prev = closes[0]
    for i, c in enumerate(closes):
        o = prev
        out.append({"t": start + i * M15, "o": o, "h": max(o, c) + spread, "l": min(o, c) - spread, "c": c})
        prev = c
    return out


def make_h4(start, n, base, step):
    return [{"t": start + i * H4, "o": base + i * step, "h": base + i * step + 2,
             "l": base + i * step - 2, "c": base + (i + 1) * step} for i in range(n)]


class StrategyTests(unittest.TestCase):
    def test_ema_constant(self):
        self.assertAlmostEqual(ema([5.0] * 30, 10)[-1], 5.0)

    def test_atr_constant_range(self):
        c = make_m15(0, [100.0] * 40, spread=1.0)
        self.assertAlmostEqual(atr(c, 14)[-1], 2.0)

    def test_cross(self):
        closes = [100 - i * 0.5 for i in range(80)] + [60 + i * 2 for i in range(40)]
        sig = crossover_signals(make_m15(0, closes), 20, 50)
        self.assertIn(1, sig.values())

    def test_lot_size(self):
        # 1% of 10,000 = 100 USD; SL 10 USD * 100 oz -> 0.1 lot
        self.assertAlmostEqual(lot_size(10000, 1.0, 10.0, 100, 0.01, 0.01, 50), 0.10)
        self.assertEqual(lot_size(100, 1.0, 50.0, 100, 0.01, 0.01, 50), 0.0)

    def test_resample(self):
        h1 = [{"t": i * 3600, "o": i, "h": i + 1, "l": i - 1, "c": i + 0.5} for i in range(8)]
        h4 = resample(h1, H4)
        self.assertEqual(len(h4), 2)
        self.assertEqual(h4[0]["o"], 0)
        self.assertEqual(h4[0]["c"], 3.5)


class BotTests(unittest.TestCase):
    def run_until_entry(self, d):
        start = 1_700_000_000 - (1_700_000_000 % H4)
        closes = [2000 - i * 0.4 for i in range(120)] + [1952 + i * 1.5 for i in range(60)]
        m15 = make_m15(start, closes)
        h4 = make_h4(start - 260 * H4, 262, 1500, 2)  # strong uptrend
        sigs = crossover_signals(paper_bot.closed_candles(m15, m15[-1]["t"] + M15, M15), 20, 50)
        up = sorted(t for t, v in sigs.items() if v == 1)
        self.assertTrue(up)
        t_cross = up[0]
        # run right after the crossover candle closed, with data up to the next forming candle
        now = t_cross + M15 + 60
        visible = [c for c in m15 if c["t"] <= t_cross + M15]
        return paper_bot.run(d, CFG, now=now, market={"source": "test", "instrument": "test",
                                                       "signal": visible, "trend": h4, "trend_tf": H4}), m15, h4, now

    def test_entry_then_exit(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            res, m15, h4, now = self.run_until_entry(d)
            pos = res["state"]["position"]
            self.assertIsNotNone(pos)
            self.assertEqual(pos["side"], "buy")
            self.assertLess(pos["sl"], pos["entry_price"])
            # price later runs far up -> take profit
            last = m15[-1]
            later = m15 + make_m15(last["t"] + M15, [last["c"] + 5 * (i + 1) for i in range(20)])
            now2 = later[-1]["t"] + 60
            res2 = paper_bot.run(d, CFG, now=now2, market={"source": "test", "instrument": "test", "signal": later, "trend": h4, "trend_tf": H4})
            trades = json.loads((d / "trades.json").read_text())
            self.assertEqual(len(trades), 1)
            self.assertEqual(trades[0]["exit_reason"], "tp")
            self.assertGreater(trades[0]["pnl"], 0)
            self.assertTrue((d / "dashboard.html").exists())
            self.assertIn("window.BOT_DATA = {", (d / "dashboard.html").read_text())

    def test_stale_data_no_entry(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            start = 1_700_000_000
            m15 = make_m15(start, [2000.0] * 100)
            res = paper_bot.run(d, CFG, now=m15[-1]["t"] + 5 * 3600,
                                market={"source": "test", "instrument": "test", "signal": m15, "trend": [], "trend_tf": H4})
            self.assertEqual(res["state"]["status"], "market_closed")
            self.assertIsNone(res["state"]["position"])


if __name__ == "__main__":
    unittest.main()


class OneMinuteTests(unittest.TestCase):
    def test_one_minute_entry(self):
        cfg = dict(CFG)
        cfg.update({"timeframe": "1m", "tf_seconds": 60, "trend_tf_seconds": 900,
                    "max_signal_age_minutes": 3, "max_data_age_minutes": 10})
        start = 1_700_000_000 - (1_700_000_000 % 900)
        closes = [2000 - i * 0.05 for i in range(120)] + [1994 + i * 0.2 for i in range(60)]
        m1 = []
        prev = closes[0]
        for i, c in enumerate(closes):
            m1.append({"t": start + i * 60, "o": prev, "h": max(prev, c) + 0.1, "l": min(prev, c) - 0.1, "c": c})
            prev = c
        trend = [{"t": start - (260 - i) * 900, "o": 1900 + i * 0.3, "h": 1901 + i * 0.3,
                  "l": 1899 + i * 0.3, "c": 1900 + (i + 1) * 0.3} for i in range(260)]
        sigs = crossover_signals(paper_bot.closed_candles(m1, m1[-1]["t"] + 60, 60), 20, 50)
        t_cross = sorted(t for t, v in sigs.items() if v == 1)[0]
        now = t_cross + 60 + 5
        visible = [c for c in m1 if c["t"] <= t_cross + 60]
        with tempfile.TemporaryDirectory() as tmp:
            res = paper_bot.run(Path(tmp), cfg, now=now, market={"source": "test", "instrument": "test",
                                "signal": visible, "trend": trend, "trend_tf": 900})
            self.assertIsNotNone(res["state"]["position"])
            self.assertTrue(res["traded"])
            self.assertTrue((Path(tmp) / "candles_15m.json").exists())


class FiveMinuteTests(unittest.TestCase):
    def test_five_minute_entry_and_15m_candles(self):
        cfg = dict(CFG)
        cfg.update({"timeframe": "5m", "tf_seconds": 300, "trend_tf_seconds": 3600,
                    "max_signal_age_minutes": 12, "max_data_age_minutes": 20})
        start = 1_700_000_000 - (1_700_000_000 % 3600)
        closes = [2000 - i * 0.2 for i in range(120)] + [1976 + i * 0.8 for i in range(60)]
        m5 = []
        prev = closes[0]
        for i, c in enumerate(closes):
            m5.append({"t": start + i * 300, "o": prev, "h": max(prev, c) + 0.3, "l": min(prev, c) - 0.3, "c": c})
            prev = c
        trend = [{"t": start - (260 - i) * 3600, "o": 1800 + i, "h": 1801 + i, "l": 1799 + i, "c": 1801 + i}
                 for i in range(260)]
        sigs = crossover_signals(paper_bot.closed_candles(m5, m5[-1]["t"] + 300, 300), 20, 50)
        t_cross = sorted(t for t, v in sigs.items() if v == 1)[0]
        now = t_cross + 300 + 240   # run 4 minutes after the signal candle closed
        visible = [c for c in m5 if c["t"] <= t_cross + 300]
        with tempfile.TemporaryDirectory() as tmp:
            res = paper_bot.run(Path(tmp), cfg, now=now, market={"source": "test", "instrument": "test",
                                "signal": visible, "trend": trend, "trend_tf": 3600})
            self.assertIsNotNone(res["state"]["position"])
            c15 = json.loads((Path(tmp) / "candles_15m.json").read_text())
            self.assertTrue(all(c["t"] % 900 == 0 for c in c15))
