"""ai_brain: khi nao goi AI, ngan sach, vong hoi dap, doi quyet dinh thanh lenh. AI gia lap, khong goi mang."""
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace as NS
import os
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import ai_brain as br  # noqa: E402
import ai_desk as ad  # noqa: E402

T = datetime(2026, 12, 28, 6, tzinfo=timezone.utc).timestamp()      # 13:00 VN thu Hai, ngoai khung xem tin


def q(action='HOLD', **kw):
    return {'action': action, 'why': ['ly do'], 'change_mind': 'x', 'legs': [], 'tp': None, 'valid_hours': None, 'hold_hours': None, 'cancel_below': None,
            'cancel_above': None, 'sl': None, 'close': False, 'drop_adds': False, 'wake_below': None, 'wake_above': None, 'next_check_minutes': 60, **kw}


class Fake:
    """Gia lap client.beta.messages.stream."""
    def __init__(self, *turns):
        self.turns, self.calls = list(turns), []
        self.beta = NS(messages=NS(stream=self._stream))

    def _stream(self, **kw):
        self.calls.append({**kw, 'messages': list(kw['messages'])})
        x = self.turns.pop(0)
        stop, content = ('tool_use', [NS(type='tool_use', name='quyet_dinh', input=x)]) if isinstance(x, dict) else (x, [NS(type='text', text='...')])
        msg = NS(stop_reason=stop, content=content, container=None,
                 usage=NS(input_tokens=10000, output_tokens=1000, cache_read_input_tokens=0, cache_creation_input_tokens=0, server_tool_use=NS(web_search_requests=2)))

        class Ctx:
            def __enter__(s): return NS(get_final_message=lambda: msg)
            def __exit__(s, *a): return False
        return Ctx()


def world(px=3640, t=T, status=None):
    m5 = [{'t': int(t - 300 * k), 'o': px, 'h': px + 1, 'l': px - 1, 'c': px, 'closed': True} for k in range(40, 0, -1)]
    st = {'ai': {'cycles': [], 'outbox': [], 'seen': None}}
    if status:
        st['ai']['cycles'].append({'id': 'x1', 'dir': -1, 'status': status, 'created_at': t - 9000, 'opened_at': t - 600, 'valid_until': t + 9e4, 'last_t': t - 300, 'ref': px,
                                   'legs': [dict(kind='limit', price=3662, w=.4, sl=3724), dict(kind='stop', price=3604, w=.3, sl=3666)], 'message_id': 7,
                                   'fills': [{'price': 3662, 'w': .4, 't': t - 600}] if status == 'OPEN' else [], 'sl': 3724, 'tp': 3535, 'risk': 24.8, 'hold': 72,
                                   'hours': 1, 'last_hour': None, 'cancel_below': None, 'cancel_above': None, 'best': px, 'worst': 3662, 'why': ['a'], 'change_mind': ''})
    return st, lambda i, n: m5


class Brain(unittest.TestCase):
    def test_silent_without_key_or_reason(self):
        old = os.environ.pop('ANTHROPIC_API_KEY', None)
        try:
            st, f = world(status='OPEN')
            self.assertIsNone(br.think(st, T, f)); self.assertNotIn('brain', st['ai'])
        finally:
            if old:
                os.environ['ANTHROPIC_API_KEY'] = old
        st, f = world(); c = Fake()
        self.assertIsNone(br.think(st, T, f, c)); self.assertEqual(c.calls, [])

    def test_wakes_on_fill_then_on_its_own_level_and_timer(self):
        st, f = world(status='OPEN'); c = Fake(q(wake_below=3610, next_check_minutes=60), q(next_check_minutes=5), q())
        self.assertIsNone(br.think(st, T, f, c))
        self.assertIn('vừa khớp lần 1', c.calls[0]['messages'][0]['content'])
        self.assertFalse(any('web_search' in str(t.get('type')) for t in c.calls[0]['tools']))
        br.think(st, T + 900, world(t=T + 900)[1], c); self.assertEqual(len(c.calls), 1)           # chua co gi moi
        br.think(st, T + 1800, world(3608, T + 1800)[1], c)
        self.assertIn('3610', c.calls[1]['messages'][0]['content'])
        self.assertEqual(st['ai']['brain']['next'], T + 1800 + 15 * 60 - 60)                       # khong cho hen duoi 15 phut
        br.think(st, T + 2700, world(3608, T + 2700)[1], c); self.assertEqual(len(c.calls), 3)

    def test_news_slot_once_and_places_order_end_to_end(self):
        t = T + 6.6 * 3600; st, f = world(t=t); sent = []
        c = Fake('pause_turn', 'end_turn', q('SELL', tp=3535, valid_hours=48, legs=[dict(kind='limit', price=3662, w=1, sl=3724)]))
        o = br.think(st, t, f, c)
        self.assertEqual(len(c.calls), 3); self.assertEqual(c.calls[0]['tools'][0]['name'], 'web_search')
        self.assertAlmostEqual(st['ai']['brain']['usd'], 3 * (.04 + .02 + .02))
        st['ai']['queued'] = o; ok = [False]
        send = lambda x, r: (sent.append(x), {'ok': ok[0], 'result': {'message_id': 1}})[1]
        ad.step(st, t, f, send, None); self.assertEqual(st['ai']['cycles'], [])
        ok[0] = True; ad.step(st, t, f, send, None)                                                # Telegram loi -> gui lai
        self.assertEqual((st['ai']['cycles'][0]['status'], st['ai']['queued']), ('PENDING', None))
        self.assertIsNone(br.think(st, t + 900, world(t=t + 900)[1], c))

    def test_update_from_brain_tightens_and_drops_adds(self):
        st, f = world(status='OPEN'); sent = []
        st['ai']['queued'] = br.think(st, T, f, Fake(q('UPDATE', sl=3680, drop_adds=True)))
        ad.step(st, T, f, lambda x, r: (sent.append(x), {'ok': True})[1], {'id': 'cu', 'action': 'WAIT', 'why': ['a']})
        c = st['ai']['cycles'][0]
        self.assertEqual((c['sl'], len(c['legs'])), (3680, 1)); self.assertIn('bỏ các lần nhồi', sent[0])

    def test_budget_errors_and_opposite_order_are_safe(self):
        st, f = world(status='OPEN'); st['ai']['brain'] = {'usd': 30., 'month': '2026-12'}; c = Fake(q())
        self.assertIsNone(br.think(st, T, f, c)); self.assertEqual(c.calls, [])
        st, f = world(status='OPEN'); self.assertIsNone(br.think(st, T, f, Fake()))                # AI loi -> khong nem ngoai le
        self.assertEqual(st['ai']['brain']['error'], 'IndexError')
        self.assertIsNone(br.to_order(q('BUY'), T, st['ai']['cycles'][0]))
        self.assertIsNone(br.ask(Fake('refusal'), 'x', False)[0])


if __name__ == '__main__':
    unittest.main()
