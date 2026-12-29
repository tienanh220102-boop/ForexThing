"""ai_desk: kiem hop le, khop tung chan, doi SL, huy, sua, gui lai khi loi."""
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import ai_desk as ad  # noqa: E402

T0 = datetime(2026, 12, 28, 2, tzinfo=timezone.utc).timestamp()
iso = lambda t: datetime.fromtimestamp(t, timezone.utc).isoformat()


def bar(k, o, h, l, c):
    return {'t': int(T0 + k * 300), 'o': o, 'h': h, 'l': l, 'c': c, 'closed': True}


def order(**kw):
    return {'id': 'x1', 'decided_at': iso(T0), 'action': 'SELL', 'why': ['ly do'], 'tp': 3535, 'valid_until': iso(T0 + 2 * 86400), 'cancel_below': 3566,
            'legs': [dict(kind='limit', price=3662, w=.4, sl=3724), dict(kind='stop', price=3604, w=.3, sl=3666), dict(kind='stop', price=3566, w=.3, sl=3614)], **kw}


class AiDesk(unittest.TestCase):
    def test_full_path_adds_moves_stop_and_takes_profit(self):
        c = ad.build(order(), 3640, T0)
        self.assertAlmostEqual(c['risk'], .4 * 62)
        ev = ad.advance(c, [bar(0, 3640, 3650, 3639, 3648), bar(1, 3648, 3665, 3646, 3660)])
        self.assertEqual([(k, x['n'], x['sl']) for k, x in ev], [('FILL', 1, 3724)])
        ev = ad.advance(c, [bar(2, 3660, 3661, 3600, 3602), bar(3, 3602, 3603, 3560, 3562), bar(4, 3562, 3563, 3530, 3534)])
        self.assertEqual([k for k, _ in ev], ['FILL', 'FILL', 'CLOSE'])
        self.assertEqual((c['outcome'], c['sl'], c['exit']), ('TP', 3614, 3535))
        self.assertAlmostEqual(c['net_r'], (.4 * 127 + .3 * 69 + .3 * 31) / 24.8, delta=.03)
        self.assertIn('từ lúc xác nhận hướng, giá đi +105.0 USD', ad.close_message(c, ad.stats({'cycles': [c]})))

    def test_first_stop_is_minus_one_r_and_never_adds_before_first_fill(self):
        c = ad.build(order(cancel_below=None), 3640, T0)
        self.assertEqual(ad.advance(c, [bar(0, 3640, 3641, 3590, 3595)]), [])
        ad.advance(c, [bar(1, 3595, 3730, 3594, 3728)])
        self.assertEqual((c['outcome'], len(c['fills'])), ('SL', 1))
        self.assertAlmostEqual(c['net_r'], -1, delta=.02)

    def test_missed_and_expired_are_cancelled_without_score(self):
        a, b = ad.build(order(), 3640, T0), ad.build(order(), 3640, T0)
        self.assertEqual(ad.advance(a, [bar(0, 3640, 3641, 3560, 3565)]), [('CANCEL', None)])
        ad.advance(b, [bar(24 * 12 * 2, 3640, 3670, 3639, 3640)])
        self.assertEqual((a['outcome'], b['outcome'], ad.stats({'cycles': [a, b]})['n']), ('MISSED', 'EXPIRED', 0))

    def test_rejects_bad_orders(self):
        legs = order()['legs']
        for bad in (dict(tp=3700), dict(why=[]), dict(decided_at=iso(T0 - 86400)), dict(valid_until=iso(T0 + 20 * 86400)),
                    dict(legs=[{**legs[0], 'sl': 3650}]), dict(legs=[{**legs[0], 'price': 366.2}]), dict(legs=[{**legs[0], 'price': 3630}]),
                    dict(legs=[legs[0], {**legs[1], 'sl': 3750}]), dict(legs=[{**legs[0], 'w': 1.2}])):
            with self.assertRaises(ValueError, msg=bad):
                ad.build(order(**bad), 3640, T0)

    def test_alert_is_sent_once_and_leaves_live_order_alone(self):
        sent, st = [], {}
        send = lambda text, reply: sent.append(text) or {'ok': True, 'result': {'message_id': 1}}
        bars = [bar(0, 3640, 3641, 3639, 3640), bar(1, 3640, 3641, 3639, 3640)]
        run = lambda o: ad.step(st, T0 + 610, lambda i, n: bars, send, o)
        run(order())
        before = json.dumps(st['ai']['cycles'])
        al = {'id': 'tin-1', 'decided_at': iso(T0), 'action': 'ALERT', 'event': 'Tin A', 'why': ['tac dong']}
        run(al); run(al)
        self.assertEqual(json.loads(before)[0]['legs'], st['ai']['cycles'][0]['legs'])
        self.assertEqual((len(sent), st['ai']['cycles'][0]['status'], len(st['ai']['alerts'])), (2, 'PENDING', 1))
        self.assertIn('TIN LỚN: Tin A', sent[1]); self.assertIn('đang chờ khớp', sent[1])
        run({**al, 'id': 'tin-2', 'event': ''})
        self.assertIn('ALERT thieu', st['ai']['error']); self.assertEqual(len(sent), 2)
        fresh = {}
        ad.step(fresh, T0 + 610, lambda i, n: bars, send, al)
        self.assertIn('không có lệnh vàng nào', sent[-1])

    def test_step_sends_once_retries_updates_and_rejects_loosening(self):
        st, sent, ok, bars = {}, [], [False], [bar(-1, 3640, 3641, 3639, 3640)]
        send = lambda t, r: (sent.append((t, r)), {'ok': ok[0], 'result': {'message_id': 9}})[1]
        run = lambda k, o: ad.step(st, T0 + k * 300 + 10, lambda i, n: bars, send, o)
        run(0, order()); self.assertEqual(st['ai']['cycles'], [])
        ok[0] = True
        run(0, order()); run(0, order())
        self.assertEqual((len(sent), len(st['ai']['cycles'])), (2, 1))
        self.assertIn('AI phán đoán', sent[-1][0])
        bars.append(bar(1, 3655, 3663, 3650, 3652)); run(2, order())
        self.assertIn('đã khớp lần 1', sent[-1][0]); self.assertEqual(sent[-1][1], 9)
        run(2, {'id': 'u1', 'action': 'UPDATE', 'target': 'x1', 'sl': 3800, 'why': ['a']})
        self.assertIn('noi rong', st['ai']['error'])
        run(2, {'id': 'u2', 'action': 'UPDATE', 'target': 'x1', 'sl': 3690, 'why': ['a']})
        self.assertEqual(st['ai']['cycles'][0]['sl'], 3690)
        run(2, {'id': 'u3', 'action': 'UPDATE', 'target': 'x1', 'close': True, 'why': ['a']})
        self.assertIn('AI quyết định đóng', sent[-1][0])
        n = len(sent); run(2, {'id': 'w1', 'action': 'WAIT', 'why': ['chua ro']})
        self.assertEqual((len(sent), st['ai']['note']['action']), (n, 'WAIT'))


if __name__ == '__main__':
    unittest.main()
