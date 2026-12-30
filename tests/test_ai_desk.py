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
    return {'id': 'x1', 'decided_at': iso(T0), 'action': 'SELL', 'why': ['ly do'], 'tp': 3535, 'slack': 0, 'valid_until': iso(T0 + 2 * 86400), 'cancel_below': 3566,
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
        self.assertIn('ĐÓNG SELL VÀNG 3,535.0', ad.close_message(c, ad.stats({'cycles': [c]})))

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

    def turn(self, **kw):
        return order(tp=3508, cancel_below=3522, legs=[dict(kind='turn', touch=3612, price=3606, w=.5, sl=3640), dict(kind='stop', price=3570, w=.3, sl=3610)], **kw)

    def test_turn_enters_after_near_touch_and_confirmed_close(self):
        c = ad.build(self.turn(), 3600, T0)
        self.assertEqual(ad.advance(c, [bar(0, 3600, 3611, 3599, 3600), bar(1, 3600, 3611, 3590, 3592), bar(2, 3592, 3600, 3590, 3595)]), [])   # chua toi mep vung
        self.assertEqual(ad.advance(c, [bar(3, 3595, 3623.3, 3594, 3604), bar(4, 3604, 3610, 3603, 3607)]), [])     # toi vung, nen 15 phut chua dong
        ev = ad.advance(c, [bar(5, 3607, 3609, 3602, 3603), bar(6, 3603, 3604, 3598, 3599)])
        self.assertEqual([(k, x['price'], x['sl']) for k, x in ev], [('FILL', 3599, 3640)])                            # gia luc bot thay, khong phai 3603
        self.assertAlmostEqual(c['risk'], .5 * 41)
        self.assertIn('vào SELL ngay', ad.fill_message(c, ev[0][1])); self.assertIn('quay đầu ở cản <b>3,612', ad.open_message(c))
        ad.advance(c, [bar(7, 3599, 3600, 3568, 3569), bar(8, 3569, 3570, 3500, 3505)])
        self.assertEqual((c['outcome'], len(c['fills'])), ('TP', 2))

    def test_turn_is_dropped_when_zone_breaks_or_price_already_ran(self):
        c = ad.build(self.turn(), 3600, T0)
        ad.advance(c, [bar(0, 3600, 3645, 3599, 3644)])
        self.assertEqual((c['status'], c['outcome']), ('CANCELLED', 'BROKEN')); self.assertIn('phá thẳng', ad.cancel_message(c))
        c = ad.build(self.turn(), 3600, T0)
        ad.advance(c, [bar(1, 3600, 3615, 3599, 3614), bar(2, 3614, 3615, 3600, 3601), bar(3, 3601, 3602, 3500, 3505)])
        self.assertEqual((c['status'], c['outcome'], c['fills']), ('CANCELLED', 'MISSED', []))
        for price in (3615, 3612):
            with self.assertRaises(ValueError):
                ad.build(self.turn(), price, T0)

    def zones(self, **kw):
        return order(tp=3508, cancel_below=3522, legs=[dict(kind='turn', touch=3610, price=3604, w=.2, sl=3650), dict(kind='turn', touch=3625, price=3617, w=.3, sl=3650),
                                                       dict(kind='stop', price=3580, w=.3, sl=3630)], **kw)

    def test_zones_small_then_large_then_add(self):
        c = ad.build(self.zones(), 3600, T0)
        self.assertIn('cản bé', ad.open_message(c)); self.assertIn('cản lớn', ad.open_message(c))
        ev = ad.advance(c, [bar(0, 3600, 3612, 3599, 3611), bar(1, 3611, 3612, 3604, 3605), bar(2, 3605, 3606, 3600, 3602)])
        self.assertEqual([(x['price'], len(c['legs'])) for _, x in ev], [(3602, 3)])
        self.assertEqual(ad.advance(c, [bar(3, 3602, 3626, 3601, 3624), bar(4, 3624, 3628, 3618, 3620), bar(5, 3620, 3621, 3617, 3618)]), [])   # toi can lon, chua xac nhan
        ev = ad.advance(c, [bar(6, 3618, 3619, 3615, 3616), bar(7, 3616, 3617, 3612, 3614), bar(8, 3614, 3615, 3610, 3612)])
        self.assertEqual(ev[0][1]['price'], 3612); self.assertIn('thêm SELL ngay', ad.fill_message(c, ev[0][1]))
        ad.advance(c, [bar(9, 3612, 3613, 3578, 3579)])
        self.assertEqual(([f['w'] for f in c['fills']], c['sl']), ([.2, .3, .3], 3630))

    def test_zones_small_filled_then_price_runs_skips_large(self):
        c = ad.build(self.zones(), 3600, T0)
        ad.advance(c, [bar(0, 3600, 3612, 3599, 3611), bar(1, 3611, 3612, 3604, 3605), bar(2, 3605, 3606, 3600, 3602)])
        ad.advance(c, [bar(3, 3602, 3603, 3578, 3579)])
        self.assertEqual(([f['price'] for f in c['fills']], c['sl']), ([3602, 3580], 3630))
        ad.advance(c, [bar(4, 3579, 3631, 3578, 3629)])
        self.assertEqual((c['status'], c['outcome']), ('CLOSED', 'SL'))

    def test_zones_small_blown_through_puts_all_weight_on_large(self):
        c = ad.build(self.zones(), 3600, T0)
        self.assertEqual(ad.advance(c, [bar(0, 3600, 3626, 3599, 3624), bar(1, 3624, 3625, 3619, 3620), bar(2, 3620, 3621, 3618, 3619)]), [])
        ad.advance(c, [bar(3, 3619, 3620, 3616, 3616), bar(4, 3616, 3617, 3614, 3615), bar(5, 3615, 3616, 3613, 3614)])
        self.assertEqual([(f['price'], round(f['w'], 3)) for f in c['fills']], [(3614, .5)]); self.assertEqual(len(c['legs']), 2)
        self.assertAlmostEqual(c['risk'], .5 * 16 + .3 * 50)

    def test_zones_order_and_sl_are_checked(self):
        for bad in (dict(touch=3608), dict(sl=3624)):
            o = self.zones(); o['legs'][1].update(bad); o['legs'][0]['sl'] = o['legs'][1]['sl']
            with self.assertRaises(ValueError):
                ad.build(o, 3600, T0)

    def split(self, **kw):
        return order(tp=3540, cancel_below=3560, legs=[dict(kind='turn', touch=3610, price=3604, w=.3, sl=3618), dict(kind='turn', touch=3625, price=3617, w=.4, sl=3640),
                                                       dict(kind='stop', price=3580, w=.3, sl=3606)], **kw)

    def test_small_zone_has_own_sl_then_large_zone_takes_over(self):
        c = ad.build(self.split(), 3600, T0)
        self.assertAlmostEqual(c['risk'], .3 * 2 + .3 * 26 + .4 * 23)          # can be, nhoi, dinh SL, roi thua tiep can lon
        self.assertIn('cản lớn <b>3,625', ad.open_message(c))
        ad.advance(c, [bar(0, 3600, 3612, 3599, 3611), bar(1, 3611, 3612, 3604, 3605), bar(2, 3605, 3606, 3600, 3602)])
        self.assertEqual((c['sl'], [x['kind'] for x in c['legs']], len(c['next'])), (3618, ['turn', 'stop'], 2)); self.assertAlmostEqual(c['risk'], .3 * 4 + .3 * 26)
        self.assertIsNone(ad.next_zone({**c, 'outcome': 'TP'}))
        ad.advance(c, [bar(3, 3602, 3627, 3601, 3624)])
        self.assertEqual((c['outcome'], c['exit']), ('SL', 3618)); self.assertLess(c['net_r'], 0)
        n = ad.next_zone(c)
        self.assertEqual((n['status'], n['sl'], n['fills'], len(c['fills'])), ('PENDING', 3640, [], 1)); self.assertIn('cản lớn', ad.zone_message(n))
        ev = ad.advance(n, [bar(3, 3602, 3627, 3601, 3624), bar(4, 3624, 3625, 3616, 3618), bar(5, 3618, 3619, 3613, 3614)])
        self.assertEqual((ev[0][1]['price'], n['status'], n['fills'][0]['w']), (3614, 'OPEN', .4))

    def test_touch_before_order_counts_only_if_bars_show_it(self):
        o = self.split(); o['legs'][0]['touched_at'] = iso(T0 - 600)
        c = ad.build(o, 3600, T0); ad.arm(c, [bar(-2, 3600, 3611, 3599, 3605)]); self.assertTrue(c['legs'][0]['armed'])
        c = ad.build(o, 3600, T0); ad.arm(c, [bar(-2, 3600, 3609, 3599, 3605)]); self.assertNotIn('armed', c['legs'][0])

    def test_breakdown_before_zone_enters_instead_of_cancelling(self):
        o = self.split(); o['cancel_below'] = None; o['legs'][2]['sl'] = 3600
        c = ad.build(o, 3600, T0)
        self.assertIn('3. SELL STOP <b>3,580', ad.open_message(c))
        ev = ad.advance(c, [bar(0, 3600, 3601, 3578, 3579)])
        self.assertEqual((ev[0][1]['price'], c['status'], c['sl'], len(c['legs'])), (3580, 'OPEN', 3600, 1)); self.assertAlmostEqual(c['risk'], .3 * 20)
        ad.advance(c, [bar(1, 3579, 3580, 3539, 3541)]); self.assertEqual(c['outcome'], 'TP')
        o['legs'][2]['sl'] = 3612
        with self.assertRaisesRegex(ValueError, 'pha day'):
            ad.build(o, 3600, T0)

    def test_pending_order_is_adjusted_in_place(self):
        c = ad.build(self.split(), 3600, T0)
        o = dict(id='u', decided_at=iso(T0 + 900), action='UPDATE', target=c['id'], cancel_below=None, why=['doi vung'],
                 legs=[dict(kind='turn', touch=3608, price=3602, w=.5, sl=3616), dict(kind='stop', price=3580, w=.3, sl=3600)])
        t = ad.update(c, o, [bar(2, 3600, 3601, 3599, 3600)])
        self.assertIsNone(t); self.assertEqual((c['status'], c['sl'], c['tp'], c['legs'][0]['touch'], c['cancel_below']), ('PENDING', 3616, 3540, 3608, None))
        ad.advance(c, [bar(3, 3600, 3601, 3578, 3579)]); self.assertEqual(c['status'], 'OPEN')
        with self.assertRaisesRegex(ValueError, 'da khop'):
            ad.update(c, o, [bar(4, 3579, 3580, 3578, 3579)])

    def test_breakdown_needs_candle_close(self):
        def make(close):
            o = self.split(); o['cancel_below'] = None; o['legs'][2].update(sl=3600, close=close)
            return ad.build(o, 3600, T0)
        c = make(5)
        self.assertIn('nến 5 phút đóng dưới', ad.open_message(c))
        self.assertEqual(ad.advance(c, [bar(0, 3600, 3601, 3576, 3585)]), []); self.assertEqual(len(c['legs']), 3)        # cham roi rut lai: khong vao, van giu can
        ev = ad.advance(c, [bar(1, 3585, 3586, 3577, 3578)])
        self.assertEqual((ev[0][1]['price'], c['sl'], len(c['legs'])), (3578, 3600, 1)); self.assertIn('đã đóng qua mốc, vào SELL', ad.fill_message(c, ev[0][1]))
        c = make(15)
        self.assertEqual(ad.advance(c, [bar(0, 3600, 3601, 3576, 3578), bar(1, 3578, 3580, 3577, 3579)]), [])              # nen 15 phut chua dong
        self.assertEqual(len(ad.advance(c, [bar(2, 3579, 3580, 3577, 3578)])), 1)
        c = make(5)
        self.assertEqual(ad.advance(c, [bar(0, 3600, 3601, 3560, 3562)]), []); self.assertEqual(c['status'], 'PENDING')   # chay qua xa: khong duoi, khong huy

    def test_add_after_entry_needs_candle_close(self):
        o = self.split(); o['cancel_below'] = None; o['legs'][2].update(sl=3596, close=5)
        c = ad.build(o, 3600, T0)
        ad.advance(c, [bar(0, 3600, 3612, 3599, 3611), bar(1, 3611, 3612, 3604, 3605), bar(2, 3605, 3606, 3600, 3602)])
        self.assertEqual(ad.advance(c, [bar(3, 3602, 3603, 3578, 3584)]), [])
        ev = ad.advance(c, [bar(4, 3584, 3585, 3575, 3577)])
        self.assertEqual(([f['price'] for f in c['fills']], c['sl']), ([3602, 3577], 3596)); self.assertIn('nhồi SELL', ad.fill_message(c, ev[0][1]))

    def test_add_with_own_sl_does_not_drag_base_out(self):
        def make(**kw):
            return ad.build(order(tp=3500, cancel_below=None, legs=[dict(kind='market', w=.4, sl=3620), dict(kind='stop', price=3570, w=.3, sl=3580, close=5, **kw)]), 3600, T0)
        down = [bar(0, 3600, 3601, 3590, 3591), bar(1, 3591, 3592, 3565, 3568)]
        c = make(own=True)
        self.assertAlmostEqual(c['risk'], .4 * 20 + .3 * 10); self.assertIn('SL riêng', ad.open_message(c))
        ev = ad.advance(c, down[:1]) + ad.advance(c, down[1:])
        self.assertEqual((len(c['fills']), c['sl'], c['fills'][1]['sl']), (2, 3620, 3580)); self.assertIn('Lệnh gốc giữ SL <b>3,620.0', ad.fill_message(c, ev[-1][1]))
        ev = ad.advance(c, [bar(2, 3568, 3585, 3567, 3584)])
        self.assertEqual(([k for k, _ in ev], c['status'], c['fills'][1]['exit']), (['PART'], 'OPEN', 3580)); self.assertIn('-$36', ad.part_message(c, ev[0][1]))
        self.assertEqual(ad.advance(c, [bar(3, 3584, 3590, 3560, 3561)]), [])               # khong cat lan hai, khong nhoi lai
        ad.advance(c, [bar(4, 3561, 3562, 3499, 3501)])
        self.assertEqual(c['outcome'], 'TP'); self.assertAlmostEqual(c['net_r'], (.4 * 100 - .3 * 12) / 11, delta=.06)
        c = make(); ad.advance(c, down[:1]); ad.advance(c, down[1:]); ad.advance(c, [bar(2, 3568, 3585, 3567, 3584)])
        self.assertEqual((c['outcome'], c['exit']), ('SL', 3580))                            # khong co own: nhu cu
        c = make(own=True); ad.advance(c, down[:1]); ad.advance(c, down[1:]); ev = ad.advance(c, [bar(2, 3568, 3625, 3567, 3624)])
        self.assertEqual(([k for k, _ in ev], c['exit']), (['PART', 'CLOSE'], 3620))
        with self.assertRaisesRegex(ValueError, 'own'):
            ad.build(order(legs=[dict(kind='market', w=.4, sl=3620, own=True)]), 3600, T0)

    def test_only_level_change_or_flip_is_told(self):
        upd = lambda **kw: dict(id='u', decided_at=iso(T0 + 900), action='UPDATE', target='x1', why=['bi mat'], **kw)
        c = ad.build(order(tp=3535, cancel_below=None, legs=[dict(kind='market', w=.4, sl=3640)]), 3600, T0)
        ad.advance(c, [bar(0, 3600, 3601, 3590, 3591)])
        t = ad.update(c, upd(tp=3480), [bar(1, 3591, 3592, 3590, 3591)])
        self.assertIn('đích 3,535 → 3,480', t); self.assertIn('Gồng tiếp', t); self.assertNotIn('bi mat', t)
        self.assertIn('Chốt sớm hơn', ad.update(c, upd(tp=3520), [bar(2, 3591, 3592, 3590, 3591)]))
        self.assertIn('SL tất cả về', ad.update(c, upd(sl=3620), [bar(3, 3591, 3592, 3590, 3591)]))
        ad._close(c, 3590, T0 + 1500, 'AI')
        now, sent = T0 + 1800, []
        st = {'ai': {'cycles': [c], 'outbox': [], 'seen': None}}
        o = order(id='b', action='BUY', decided_at=iso(now), tp=3680, cancel_below=None, legs=[dict(kind='market', w=.4, sl=3560)])
        ad.step(st, now, lambda *_: [bar(5, 3600, 3601, 3599, 3600)], lambda text, r: sent.append(text) or {'ok': True, 'result': {'message_id': 1}}, o)
        self.assertIn('ĐỔI HƯỚNG: SELL → BUY', sent[0])

    def test_adjust_keeps_touched_zone(self):
        c = ad.build(self.split(), 3600, T0); c['legs'][0]['armed'] = T0
        ad.update(c, dict(id='u', decided_at=iso(T0 + 300), action='UPDATE', target=c['id'], why=['x'], legs=self.split()['legs']), [bar(1, 3600, 3601, 3599, 3600)])
        self.assertEqual(c['legs'][0]['armed'], T0)

    def test_slack_accepts_near_miss_but_needs_real_pullback(self):
        o = self.split(); o['slack'] = .1; o['cancel_below'] = None; o['legs'][2].update(sl=3600, close=5)
        c = ad.build(o, 3600, T0)                                                   # can be 3604 -> 3610.4; pha day 3580 -> 3584
        self.assertAlmostEqual(ad.trigger(c, c['legs'][0]), 3610.4, delta=.01); self.assertIn('Chờ bot báo', ad.open_message(c))
        self.assertEqual(ad.advance(c, [bar(0, 3600, 3611, 3599, 3610), bar(1, 3610, 3611, 3608, 3609), bar(2, 3609, 3610, 3607, 3608)]), [])     # moi lui 3 USD
        ev = ad.advance(c, [bar(2, 3609, 3610, 3607, 3608), bar(3, 3608, 3613, 3607, 3612), bar(4, 3612, 3613, 3606, 3607), bar(5, 3607, 3608, 3605, 3606)])
        self.assertEqual(ev[0][1]['price'], 3606)
        c = ad.build(o, 3600, T0)
        self.assertEqual(ad.advance(c, [bar(0, 3600, 3601, 3578, 3583.5)])[0][1]['price'], 3583.5)
        self.assertEqual(ad.build({k: v for k, v in o.items() if k != 'slack'}, 3600, T0)['slack'], .1)

    def test_bad_reward_is_refused_and_late_confirm_not_chased(self):
        o = self.split(); o['legs'][0]['sl'] = 3650; o['legs'][1]['sl'] = 3650
        with self.assertRaisesRegex(ValueError, 'SL qua xa'):
            ad.build(o, 3600, T0)
        c = ad.build(self.split(), 3600, T0)
        self.assertEqual(ad.advance(c, [bar(0, 3600, 3612, 3599, 3611), bar(1, 3611, 3612, 3604, 3605), bar(2, 3605, 3606, 3570, 3572)]), [])
        self.assertEqual((c['status'], c['fills']), ('PENDING', []))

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
        self.assertIn('SELL VÀNG', sent[-1][0]); self.assertNotIn('ly do', sent[-1][0]); self.assertNotIn('ĐỔI HƯỚNG', sent[-1][0])
        bars.append(bar(1, 3655, 3663, 3650, 3652)); run(2, order())
        self.assertIn('đã khớp lần 1', sent[-1][0]); self.assertEqual(sent[-1][1], 9)
        run(2, {'id': 'u1', 'action': 'UPDATE', 'target': 'x1', 'sl': 3800, 'why': ['a']})
        self.assertIn('noi rong', st['ai']['error'])
        run(2, {'id': 'u2', 'action': 'UPDATE', 'target': 'x1', 'sl': 3690, 'why': ['a']})
        self.assertEqual(st['ai']['cycles'][0]['sl'], 3690)
        run(2, {'id': 'u3', 'action': 'UPDATE', 'target': 'x1', 'close': True, 'why': ['a']})
        self.assertIn('AI đóng', sent[-1][0])
        n = len(sent); run(2, {'id': 'w1', 'action': 'WAIT', 'why': ['chua ro']})
        self.assertEqual((len(sent), st['ai']['note']['action']), (n, 'WAIT'))


if __name__ == '__main__':
    unittest.main()
