"""Canh gia lien tuc trong phien Claude: soi 30 giay/lan, co chuyen thi in MOT dong roi thoat de goi AI day phan doan. Khong gui lenh.
Soi ca tin nong 5 phut/lan: hai nguon tro len cung dua tin moi ve mot ben (chien su, Fed, dau) thi goi AI.

python watch_gold.py [--below GIA] [--above GIA] [--move 20] [--minutes 60]
Moc lay tu lenh dang song trong swing_state.json tren GitHub, nen doi lenh la moc tu doi theo.
"""
import argparse
import json
import logging
import re
import time
import urllib.request
from datetime import datetime

import ai_desk as ad
import hot_news
import swing_bot as sw

PRICE = 'https://api.gold-api.com/price/XAU'
STATE = 'https://api.github.com/repos/tienanh220102-boop/ForexThing/contents/swing_state.json?ref=main'     # ban raw bi luu dem 5 phut, doc nham lenh cu


def get(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0', 'Accept': 'application/vnd.github.raw, application/json'}), timeout=15) as r:
        return json.loads(r.read())


def marks(c):
    """Lenh dang song -> [(moc, True neu cham khi gia LEN, ten[, phut])]; co phut = chi tinh luc nen do vua dong."""
    d, n, out = c['dir'], len(c['fills']), []
    if n < len(c['legs']):
        leg = c['legs'][n]
        turns = [x for x in c['legs'][n:] if x['kind'] == 'turn']
        if turns:
            armed = [x for x in turns if x.get('armed')]
            out += [(x['touch'], d < 0, 'mép vùng cản') for x in turns if not x.get('armed')] + [(ad.trigger(c, x), d > 0, 'mốc xác nhận quay đầu', x.get('close', 15)) for x in armed[-1:]]
            out += [(ad.trigger(c, x) if x.get('close') else x['price'], d > 0, 'mức nhồi/phá mốc', x.get('close')) for x in c['legs'][n:] if (n or not c.get('cancel_above' if d > 0 else 'cancel_below')) and x['kind'] == 'stop'][:1]
        else:
            out.append((ad.trigger(c, leg) if leg.get('close') else leg['price'], (d > 0) == (leg['kind'] == 'stop'), f'mức vào lần {n + 1}', leg.get('close')))
    if n:
        out += [(c['sl'], d < 0, 'SL'), (c['tp'], d > 0, 'TP')] + [(f['sl'], d < 0, 'SL riêng phần nhồi') for f in c['fills'] if 'sl' in f and 'exit' not in f]
    else:
        out += [(c[k], up, 'mức bỏ lệnh') for k, up in (('cancel_below', False), ('cancel_above', True)) if c.get(k)]
    return out


def hit(c, px, start, move, below=None, above=None, now=None):
    """-> ly do goi AI, hoac None."""
    ms = (marks(c) if c else []) + [(below, False, 'mốc AI đặt')] * bool(below) + [(above, True, 'mốc AI đặt')] * bool(above)
    for lvl, up, name, *tf in ms:
        if now and tf and tf[0] and not 5 <= now % (tf[0] * 60) < 60:       # soi 30 giay/lan -> luon co it nhat mot lan trong khung nay
            continue
        if px >= lvl if up else px <= lvl:
            return f'chạm {name} {lvl:,.0f}'
    return f'đi {px - start:+.0f} USD từ lúc bắt đầu canh' if abs(px - start) >= move else None


EVENT = re.compile(r'attack|str(?:ike|uck)|missile|invad|invasion|ceasefire|truce|blockad|nuclear|\bwar\b|retaliat|assassinat|emergency|default|collapse|rate (?:hike|cut)', re.I)
ACTORS = {k: re.compile(v, re.I) for k, v in {
    'Iran/Hormuz': r'iran|tehran|hormuz', 'Houthi/Ả Rập Xê Út': r'houthi|yemen|saudi|aramco|red sea', 'Israel': r'israel|gaza|lebanon', 'Cuba': r'cuba|havana',
    'Nga–Ukraine': r'russia|ukrain|putin|zelensk|nato', 'Trung Quốc–Đài Loan': r'china|taiwan|beijing', 'Fed': r'\bfed\b|federal reserve|powell',
    'dầu/OPEC': r'\bopec|oil', 'ngân hàng/nợ': r'\bbanks?\b|treasury|debt'}.items()}


def news_hit(rows, known):
    """rows = hot_news 'tin'; known = tieu de da thay luc bat dau canh -> cau goi AI, hoac None."""
    for actor, who in ACTORS.items():
        got = [(src.split()[0], title) for _, src, title in rows if title not in known and EVENT.search(title) and who.search(title)]
        if len({s for s, _ in got}) >= 2:
            return f'tin mới về {actor} từ nhiều nguồn: ' + ' | '.join(f'{s}: {x}' for s, x in got[:4])
    return None


def sig(c):
    return c and (c['id'], c['status'], len(c['fills']), sum('exit' in f for f in c['fills']), c['sl'], c['tp'])


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--below', type=float); p.add_argument('--above', type=float)
    p.add_argument('--move', type=float, default=20); p.add_argument('--minutes', type=float, default=60)
    a = p.parse_args()
    for name in (None, *logging.root.manager.loggerDict):     # forex_notifier mo data/decisions.log; giu file thi git tren Windows bi ket
        for h in list(logging.getLogger(name).handlers):
            if isinstance(h, logging.FileHandler):
                logging.getLogger(name).removeHandler(h); h.close()
    t0 = ok = time.time()
    cur = first = start = px = None
    read = read_news = 0
    known = None
    say = lambda why: print(f"[CANH VANG] {sw._vn(time.time())} giá {px:,.1f}: {why}" if px else f'[CANH VANG] {why}', flush=True)
    while True:
        now = time.time()
        if not sw.trading(now):
            return say('thị trường đóng cửa cuối tuần, ngừng canh')
        try:
            if now - read > 300:
                c = (get(STATE).get('ai', {}).get('cycles') or [None])[-1]
                cur = c if c and c['status'] in ('PENDING', 'OPEN') else None
                if read and sig(cur) != first:
                    return say(f'bot vừa ghi nhận lệnh đổi trạng thái: {first} -> {sig(c)}')
                read, first = now, sig(cur)
            q = get(PRICE)
            age = now - datetime.fromisoformat(q['updatedAt'].replace('Z', '+00:00')).timestamp()
            if age < 300:
                px, ok = float(q['price']), now
                start = start or px
                why = hit(cur, px, start, a.move, a.below, a.above, now)
                if why:
                    return say(why)
        except (OSError, ValueError, KeyError):
            pass
        if now - read_news > 300:
            read_news, rows = now, hot_news.collect(now)['tin']     # nguon hong da duoc nuot ben trong
            if known is None:
                known = {r[2] for r in rows} or None
            elif why := news_hit(rows, known):
                return say(why)
        if now - ok > 600:
            return say('mất nguồn giá quá 10 phút, KHÔNG còn canh được')
        if now - t0 > a.minutes * 60:
            return say('đến giờ hẹn xem lại')
        time.sleep(30)


if __name__ == '__main__':
    main()
