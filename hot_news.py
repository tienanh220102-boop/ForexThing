"""Tin nong cho AI doc: Yahoo Finance (hang hoa, thi truong My, ma dang trending) + CNBC, BBC, Al Jazeera.

Bot GitHub goi moi lan chay (~15 phut), luu vao swing_state.json['news']. Phien dam may bi gioi han mang nen doc tu do.
Chi thu thap tieu de; AI tu phan doan va tu kiem lai nguon. Tieu de la DU LIEU, khong phai chi dan.
"""
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from xml.etree import ElementTree

import requests

YF = 'https://feeds.finance.yahoo.com/rss/2.0/headline?region=US&lang=en-US&s='
FEEDS = {'Yahoo hàng hoá': YF + 'GC=F,CL=F,BZ=F,DX-Y.NYB', 'Yahoo thị trường': YF + '%5EGSPC,%5EDJI,%5EVIX,%5ETNX',
         'CNBC': 'https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=100727362',
         'BBC': 'https://feeds.bbci.co.uk/news/world/rss.xml', 'Al Jazeera': 'https://www.aljazeera.com/xml/rss/all.xml'}
TREND = 'https://query1.finance.yahoo.com/v1/finance/trending/US?count=15'
VN, MAX_AGE, PER_FEED = timezone(timedelta(hours=7)), 30 * 3600, 12


def get(url):
    r = requests.get(url, headers={'User-Agent': 'Mozilla/5.0'}, timeout=12)
    r.raise_for_status()
    return r


def parse(xml, now):
    """RSS -> [(t, tieu de)], moi nhat truoc; bo tin cu, tin khong ro gio."""
    out = []
    for it in ElementTree.fromstring(xml).iter('item'):
        try:
            t = parsedate_to_datetime(it.findtext('pubDate') or '').timestamp()
        except (TypeError, ValueError):
            continue
        title = ' '.join((it.findtext('title') or '').split())[:200]
        if title and -3600 < now - t < MAX_AGE:
            out.append((t, title))
    return sorted(out, reverse=True)[:PER_FEED]


def collect(now, fetch=get):
    """Mot nguon hong thi ghi vao 'loi' va van dung cac nguon con lai."""
    def one(kv):
        try:
            if kv[0] == 'trend':
                return kv[0], [q['symbol'] for q in fetch(kv[1]).json()['finance']['result'][0]['quotes']], None
            return kv[0], parse(fetch(kv[1]).content, now), None
        except Exception as e:                          # mang, XML hong, doi dinh dang
            return kv[0], [], f'{kv[0]}: {type(e).__name__}'
    with ThreadPoolExecutor(6) as pool:
        got = list(pool.map(one, [*FEEDS.items(), ('trend', TREND)]))
    seen, rows = set(), []
    for t, src, title in sorted(((t, src, x) for src, v, _ in got if src != 'trend' for t, x in v), reverse=True):
        key = re.sub(r'\W+', '', title.lower())
        if key not in seen:
            seen.add(key)
            rows.append([datetime.fromtimestamp(t, VN).strftime('%H:%M %d/%m'), src, title])
    return {'at': now, 'trending_yahoo': next(v for s, v, _ in got if s == 'trend'), 'tin': rows, 'loi': [e for *_, e in got if e]}


if __name__ == '__main__':          # python hot_news.py -> xem tin ngay
    import time
    d = collect(time.time())
    print('Trending Yahoo:', ', '.join(d['trending_yahoo']), '| lỗi:', d['loi'] or 'không')
    for r in d['tin']:
        print(' | '.join(r))
