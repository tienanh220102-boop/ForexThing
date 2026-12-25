"""swing_bot: huong, khop DCA, SL/TP/het gio, tin nhan, thu lai khi Telegram loi."""
from datetime import datetime, timezone
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import swing_bot as sw  # noqa: E402

T0 = datetime(2026, 10, 13, 23, tzinfo=timezone.utc).timestamp()   # thu Ba


def bar(t, o, h, l, c, closed=True):
    return {'t': int(t), 'o': o, 'h': h, 'l': l, 'c': c, 'closed': closed}


def h1_uptrend_pullback():
    out, t, i = [], T0 - 100 * 86400, 0
    while t <= T0:
        p = 3000 + i * .5 - (max(0, 46 - (T0 - t) / 3600) * 2)
        if sw.trading(t):
            out.append(bar(t, p, p + 5, p - 5, p, t < T0)); i += 1
        t += 3600
    return out


class Swing(unittest.TestCase):
    def test_fill_then_tp(self):
        c = sw.new_cycle(1, 4000., 40., T0, 3900.)
        ev = sw.advance(c, [bar(T0, 4000, 4005, 3979, 3990), bar(T0 + 3600, 3990, 4061, 3989, 4060)], 3600)
        self.assertEqual(ev, [('FILL', 2), ('CLOSE', 'TP')])
        self.assertAlmostEqual(c['exit'], 4060)
        self.assertGreater(c['net_r'], 0)

    def test_full_stop_is_about_minus_one_r_and_sl_wins_ties(self):
        c = sw.new_cycle(-1, 4000., 40., T0, 4100.)
        ev = sw.advance(c, [bar(T0, 4000, 4061, 3930, 4000)], 3600)
        self.assertEqual(ev[-1], ('CLOSE', 'SL'))
        self.assertEqual(c['filled'], 3)
        self.assertAlmostEqual(c['net_r'], -1, delta=.02)

    def test_no_double_count_and_ignores_bars_before_entry(self):
        c = sw.new_cycle(1, 4000., 40., T0, 3900.)
        b = [bar(T0 - 300, 4000, 4000, 3900, 4000), bar(T0, 4000, 4005, 3979, 3990)]
        self.assertEqual(sw.advance(c, b, 300), [('FILL', 2)])
        self.assertEqual(sw.advance(c, b, 300), [])

    def test_time_exit_72_trading_hours_skips_weekend(self):
        c = sw.new_cycle(1, 4000., 40., T0, 3900.)
        b = [bar(T0 + i * 3600, 4000, 4001, 3999, 4000) for i in range(200)]
        self.assertEqual(sw.advance(c, b, 3600), [('CLOSE', 'TIME')])
        self.assertEqual(c['closed_at'], T0 + (72 + 48) * 3600)

    def test_step_opens_once_reports_and_retries(self):
        h1, sent, ok = h1_uptrend_pullback(), [], [False]
        send = lambda text, reply: (sent.append((text, reply)), {'ok': ok[0], 'result': {'message_id': 5}})[1]
        st = {}
        sw.step(st, T0 + 60, lambda i, n: h1, send)
        self.assertEqual(st['cycles'], [])               # gui loi -> chua ghi lenh
        ok[0] = True
        sw.step(st, T0 + 960, lambda i, n: h1, send)
        self.assertEqual(st['cycles'][0]['dir'], 1)
        self.assertIn('TĂNG', sent[-1][0])
        self.assertIn('MÔ PHỎNG', sent[-1][0])
        e, a = st['cycles'][0]['entry'], st['cycles'][0]['atr']
        m5 = [bar(T0 + 1200, e, e + 1, e - .6 * a, e), bar(T0 + 1500, e, e + 2 * a, e, e + 2 * a)]
        ok[0] = False
        sw.step(st, T0 + 1900, lambda i, n: m5, send)
        self.assertEqual(len(st['outbox']), 2)
        ok[0] = True
        k = len(sent)
        sw.step(st, T0 + 2800, lambda i, n: h1, send)
        self.assertIn('Khớp lần 2/3', sent[k][0])
        self.assertIn('KẾT QUẢ BUY', sent[k + 1][0])
        self.assertEqual(sent[k + 1][1], 5)
        self.assertEqual((st['outbox'], len(st['cycles'])), ([], 1))   # khong mo lai trong cung ngay


if __name__ == '__main__':
    unittest.main()
