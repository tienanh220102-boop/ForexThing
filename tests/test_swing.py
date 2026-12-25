"""swing_bot: huong, khop DCA, SL/TP/het gio, tin nhan, thu lai khi Telegram loi."""
from datetime import datetime, timezone
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import swing_bot as sw  # noqa: E402
import macro_gold as mg  # noqa: E402
import pandas as pd  # noqa: E402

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


def good(usd=-1.5, vix=15., t=T0):
    day = datetime.fromtimestamp(t, timezone.utc).strftime('%Y-%m-%d')
    return {'usd_20d': usd, 'usd_day': day, 'vix': vix, 'vix_day': day}


class Swing(unittest.TestCase):
    def test_gate_usd_vix_and_missing_data(self):
        self.assertEqual([sw.gate(d, good(u, v), T0)[0] for d, u, v in
                          ((1, -1, 15), (1, 1, 15), (-1, 1, 15), (-1, -1, 15), (1, -1, 31), (1, 0, 15))],
                         [True, False, True, False, False, False])
        for bad in ({}, {'usd_20d': 1.}, good(t=T0 - 9 * 86400)):
            with self.assertRaises(sw.DataQualityError):
                sw.gate(1, bad, T0)

    def test_blocked_signal_is_silent_and_missing_data_retries(self):
        h1, sent, st = h1_uptrend_pullback(), [], {}
        send = lambda x, r: (sent.append(x), {'ok': True, 'result': {'message_id': 1}})[1]
        with self.assertRaises(sw.DataQualityError):
            sw.step(st, T0 + 60, lambda i, n: h1, send, dict)
        self.assertNotIn('last_day', st)                                 # thu lai o lan chay sau
        sw.step(st, T0 + 960, lambda i, n: h1, send, lambda: good(2.))
        self.assertEqual((sent, st['cycles']), ([], []))
        self.assertIn('không ủng hộ', st['last_view']['why'])
        self.assertIn('last_day', st)

    def test_adds_only_in_profit_then_tp(self):
        c = sw.new_cycle(1, 4000., 40., T0, 3900., (4015., 4030.))
        self.assertEqual((c['levels'], c['sl'], c['tp']), ([4000., 4015., 4030.], 3940., 4100.))
        self.assertEqual(sw.advance(c, [bar(T0, 4000, 4005, 3950, 3990)], 3600), [])          # nguoc chieu: khong vao them
        self.assertEqual(sw.advance(c, [bar(T0 + 3600, 3990, 4016, 3989, 4014)], 3600), [('FILL', 2)])
        self.assertEqual(c['sl'], 4000.)                                                       # ve gia vao
        ev = sw.advance(c, [bar(T0 + 7200, 4020, 4101, 4018, 4100)], 3600)
        self.assertEqual(ev, [('FILL', 3), ('CLOSE', 'TP')])
        self.assertAlmostEqual(c['net_r'], (.4 * 100 + .3 * 85 + .3 * 70) / 24, delta=.03)
        self.assertIn('Dời SL tất cả về <b>4,015.0', sw.fill_message(c, 3))

    def test_first_stop_is_minus_one_r_and_sl_wins_ties(self):
        c = sw.new_cycle(-1, 4000., 40., T0, 4100., (3990., 3980.))
        ev = sw.advance(c, [bar(T0, 4000, 4061, 3880, 4000)], 3600)
        self.assertEqual((ev, c['filled']), ([('CLOSE', 'SL')], 1))
        self.assertAlmostEqual(c['net_r'], -1, delta=.02)

    def test_moved_stop_gap_fill_and_min_gap(self):
        c = sw.new_cycle(-1, 4000., 40., T0, 4100., (4050., 3995.))                            # vung nam sai phia -> cach toi thieu
        self.assertEqual(c['levels'], [4000., 3992., 3984.])
        sw.advance(c, [bar(T0, 3990, 3991, 3988, 3989)], 3600)
        self.assertEqual((c['fills'], c['sl']), ([4000., 3990.], 4000.))                       # mo cua nhay qua -> khop gia mo
        self.assertEqual(sw.advance(c, [bar(T0 + 3600, 3989, 4001, 3988, 4000)], 3600), [('CLOSE', 'SL')])
        self.assertIn('chạm SL đã dời', sw.close_message(c, sw.stats([c])))
        far = sw.new_cycle(1, 4000., 40., T0, 3900., (4110., 4120.))                           # vung xa hon TP -> khong nhoi
        self.assertNotIn('STOP', sw.open_message(far))

    def test_no_double_count_and_ignores_bars_before_entry(self):
        c = sw.new_cycle(1, 4000., 40., T0, 3900., (4015., 4030.))
        b = [bar(T0 - 300, 4000, 4090, 3999, 4000), bar(T0, 4000, 4016, 3999, 4014)]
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
        sw.step(st, T0 + 60, lambda i, n: h1, send, good)
        self.assertEqual(st['cycles'], [])               # gui loi -> chua ghi lenh
        ok[0] = True
        sw.step(st, T0 + 960, lambda i, n: h1, send, good)
        self.assertEqual(st['cycles'][0]['dir'], 1)
        self.assertIn('cùng ủng hộ BUY', sent[-1][0])
        self.assertIn('BUY VÀNG', sent[-1][0])
        self.assertIn('MÔ PHỎNG', sent[-1][0])
        e, (_, a1, a2), tp = (st['cycles'][0][k] for k in ('entry', 'levels', 'tp'))
        self.assertIn('BUY STOP', sent[-1][0])
        m5 = [bar(T0 + 1200, e, a1 + 1, e - 1, a1 + .5), bar(T0 + 1500, a1 + .5, a2 - 1, e + 1, a2 - 1), bar(T0 + 1800, a2 - 1, tp + 1, a2 - 2, tp)]
        ok[0] = False
        sw.step(st, T0 + 2200, lambda i, n: m5, send)
        self.assertGreaterEqual(a2, tp)                  # vung 5 ngay xa hon TP -> chi nhoi mot lan
        self.assertEqual(len(st['outbox']), 2)
        ok[0] = True
        k = len(sent)
        sw.step(st, T0 + 2800, lambda i, n: h1, send)
        self.assertIn('đã nhồi lần 1', sent[k][0])
        self.assertIn('KẾT QUẢ BUY', sent[k + 1][0])
        self.assertEqual(sent[k + 1][1], 5)
        self.assertEqual((st['outbox'], len(st['cycles'])), ([], 1))   # khong mo lai trong cung ngay


def px(usd=.1, oil=1.0, n=90):
    i = pd.bdate_range('2026-08-01', periods=n)
    return pd.DataFrame({'DX-Y.NYB': [100 + usd * k for k in range(n)], 'BZ=F': [80 + oil * (k % 7) for k in range(n)],
                         'GLD': [330 - (k % 7) for k in range(n)]}, i)


class Macro(unittest.TestCase):
    def test_bias_needs_both_drivers(self):
        ry = pd.Series([2 + .01 * k for k in range(20)], pd.bdate_range('2026-11-01', periods=20))
        self.assertEqual(mg.summarize(px=px(), ry=ry)['bias'], -1)
        self.assertEqual(mg.summarize(px=px(-.1), ry=-ry)['bias'], 1)
        self.assertEqual(mg.summarize(px=px(-.1), ry=ry)['bias'], 0)
        self.assertNotIn('bias', mg.summarize(px=px()))
        self.assertEqual(mg.summarize(px=px(.001), ry=ry)['bias'], 0)          # USD gan nhu dung yen

    def test_tic_uses_latest_month_and_net_not_holdings(self):
        raw = '\n'.join('\t'.join(r) for r in (
            ('Country', 'Country Code', 'Date', 'Holdings', 'Net U.S. Sales'),
            ('China, Mainland', '1', '2026-10', '558694', '-12299'), ('China, Mainland', '1', '2026-09', '563935', '-13123'),
            ('Japan', '2', '2026-10', '1094000', '30000'), ('Japan', '2', '2026-09', '1', '5'), ('Grand Total', '3', '2026-10', '9', '90000')))
        old, mg._get = mg._get, lambda url: raw.encode()
        try:
            t = mg._tic()
        finally:
            mg._get = old
        self.assertEqual(t, {'month': '2026-10', 'cn': -12.299, 'jp': 30.0, 'all': 90.0})
        self.assertIn('Trung Quốc -12', mg.block(mg.summarize(tic=t)))

    def test_nan_is_dropped(self):
        p = px(); p['GLD'] = 330.
        self.assertNotIn('oil_corr', mg.summarize(px=p))
        self.assertIn('ít liên quan', mg.block(mg.summarize(px=p)))

    def test_usd_20d_and_vix_from_prices(self):
        p = px(); p['^VIX'] = 18.
        m = mg.summarize(px=p)
        self.assertAlmostEqual(m['usd_20d'], 100 * (108.9 / 106.9 - 1))
        self.assertEqual((m['vix'], m['usd_day']), (18., str(p.index[-1].date())))
        self.assertNotIn('vix', mg.summarize(px=px()))
        self.assertIn('Chưa đủ số liệu', mg.bias_text({'errors': ['px']}))
        self.assertIn('ngược chiều', mg.block(mg.summarize(px=px()), 1))

    def test_shock_sent_once_per_session(self):
        p = px(oil=0); p.iloc[-1, 1] = 90
        c = sw.new_cycle(1, 4000., 40., p.index[-1].timestamp(), 3900.); sent = []
        send = lambda t, r: (sent.append(t), {'ok': True})[1]
        st = {}
        for k in range(3):
            sw.watch_shocks(st, c, T0 + k * 3600, lambda: p, send)
        self.assertEqual(len(sent), 1)
        self.assertIn('Brent +12.5%', sent[0])

    def test_no_trade_sends_nothing(self):
        t = datetime(2026, 10, 18, 23, 1, tzinfo=timezone.utc).timestamp()
        h1 = [bar(t - 60 - k * 3600, 4000, 4005, 3995, 4000, k > 0) for k in range(2600, -1, -1) if sw.trading(t - 60 - k * 3600)]
        sent, st = [], {}
        sw.step(st, t, lambda i, n: h1, lambda x, r: (sent.append(x), {'ok': True})[1])
        self.assertEqual((sent, st['cycles']), ([], []))          # khong co lenh thi im lang, khong gui ban tin
        self.assertIn('last_day', st)


if __name__ == '__main__':
    unittest.main()
