"""watch_gold: moc goi AI theo trang thai lenh."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import watch_gold as w  # noqa: E402

C = {'id': 'a', 'status': 'PENDING', 'dir': -1, 'fills': [], 'sl': 3668, 'tp': 3524, 'cancel_below': 3564, 'cancel_above': None,
     'legs': [dict(kind='limit', price=3624, w=.4, sl=3668), dict(kind='stop', price=3564, w=.3, sl=3612)]}
OPEN = {**C, 'status': 'OPEN', 'fills': [{'price': 3624}]}


class Watch(unittest.TestCase):
    def test_pending(self):
        h = lambda px: w.hit(C, px, 3603, 100)
        self.assertIsNone(h(3603)); self.assertIsNone(h(3623.9))
        self.assertIn('vào lần 1', h(3624)); self.assertIn('bỏ lệnh', h(3563))

    def test_open_sell(self):
        h = lambda px: w.hit(OPEN, px, 3620, 200)
        self.assertIsNone(h(3600)); self.assertIn('vào lần 2', h(3564)); self.assertIn('SL', h(3668))
        own = {**OPEN, 'fills': [{'price': 3624}, {'price': 3564, 'sl': 3580}]}
        self.assertIn('riêng phần nhồi', w.hit(own, 3581, 3575, 200)); own['fills'][1]['exit'] = 3580; self.assertIsNone(w.hit(own, 3581, 3575, 200))
        full = {**OPEN, 'fills': [{'price': 3624}, {'price': 3564}], 'sl': 3612}
        self.assertIsNone(w.hit(full, 3560, 3560, 200)); self.assertIn('TP', w.hit(full, 3524, 3560, 200)); self.assertIn('SL', w.hit(full, 3612, 3560, 200))

    def test_buy_mirrors(self):
        b = {**OPEN, 'dir': 1, 'sl': 3560, 'tp': 3700, 'legs': [dict(kind='limit', price=3600), dict(kind='stop', price=3650)]}
        self.assertIsNone(w.hit(b, 3620, 3620, 200)); self.assertIn('vào lần 2', w.hit(b, 3650, 3620, 200)); self.assertIn('SL', w.hit(b, 3560, 3620, 200))

    def test_news_needs_two_sources_and_unseen_titles(self):
        a, b = ['09:00', 'CNBC', 'US strikes Iran sites'], ['09:05', 'BBC', 'Iran vows retaliation after attack']
        y = ['09:06', 'Yahoo hàng hoá', 'Oil jumps on Iran war'], ['09:07', 'Yahoo thị trường', 'Stocks fall on Iran war']
        self.assertIn('Iran/Hormuz', w.news_hit([a, b], set()))
        self.assertIsNone(w.news_hit([a], set())); self.assertIsNone(w.news_hit([a, b], {a[2]})); self.assertIsNone(w.news_hit([*y], set()))
        self.assertIsNone(w.news_hit([['1', 'BBC', 'Iran wins football game'], ['2', 'CNBC', 'Iran film award']], set()))

    def test_turn_marks(self):
        leg = dict(kind='turn', touch=3612, price=3606, w=.5, sl=3640)
        c = {**C, 'legs': [leg]}
        self.assertIsNone(w.hit(c, 3605, 3600, 100)); self.assertIn('mép vùng', w.hit(c, 3612, 3600, 100))
        c = {**C, 'legs': [{**leg, 'armed': 1}]}
        self.assertIsNone(w.hit(c, 3615, 3612, 100)); self.assertIn('xác nhận', w.hit(c, 3605, 3612, 100))

    def test_zone_marks(self):
        a, b = dict(kind='turn', touch=3610, price=3604, w=.2, sl=3650), dict(kind='turn', touch=3625, price=3617, w=.3, sl=3650)
        add = dict(kind='stop', price=3580, w=.3, sl=3630)
        c = {**C, 'sl': 3650, 'legs': [{**a, 'armed': 1}, b, add]}
        self.assertIn('xác nhận', w.hit(c, 3604, 3612, 100)); self.assertIn('mép vùng', w.hit(c, 3625, 3612, 100)); self.assertIsNone(w.hit(c, 3612, 3612, 100))
        c = {**c, 'status': 'OPEN', 'fills': [{'price': 3602}]}
        self.assertIsNone(w.hit(c, 3600, 3602, 100)); self.assertIn('nhồi', w.hit(c, 3579, 3602, 100))

    def test_pending_breakout_mark(self):
        legs = [dict(kind='turn', touch=3610, price=3604, w=.2, sl=3650), dict(kind='stop', price=3580, w=.3, sl=3630)]
        self.assertIn('phá mốc', w.hit({**C, 'cancel_below': None, 'legs': legs}, 3579, 3600, 100))

    def test_close_marks_wait_for_candle_end(self):
        c = {**C, 'cancel_below': None, 'legs': [dict(kind='turn', touch=3610, price=3604, w=.2, sl=3650), dict(kind='stop', price=3580, w=.3, sl=3600, close=5)]}
        self.assertIsNone(w.hit(c, 3579, 3600, 100, now=300 * 7 + 150)); self.assertIn('phá mốc', w.hit(c, 3579, 3600, 100, now=300 * 7 + 20))

    def test_move_and_own_marks(self):
        self.assertIn('-20', w.hit(None, 3600, 3620, 20)); self.assertIn('mốc AI', w.hit(None, 3590, 3595, 20, below=3591)); self.assertIsNone(w.hit(None, 3600, 3605, 20))


if __name__ == '__main__':
    unittest.main()
