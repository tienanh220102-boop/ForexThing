#!/usr/bin/env python3
"""Lenh SWING vang 1-3 ngay, vao 3 phan (nhoi khi dung chieu), bao cao tron chu ky. CHI MO PHONG.

Luat PULLBACK, chon tren du lieu 2020-2023 (workshop/hyp40_swing_direction.py):
- Moi ngay, tu 23:00 UTC (06:00 VN): D1 dong tren EMA50 ma 2 ngay qua giam -> BUY; nguoc lai -> SELL.
- Chi vao khi USD 20 phien ung ho (USD giam -> BUY, tang -> SELL) va VIX <= 30 (hyp44b, hyp45). Thieu so -> khong vao.
- Vao 40% ngay. DUNG CHIEU moi nhoi: 30% khi pha dinh (BUY)/day (SELL) ngay truoc, 30% khi pha dinh/day 5 ngay (hyp46 F).
  Nhoi lan 1 -> SL ve gia vao; nhoi lan 2 -> SL ve gia nhoi lan 1. SL dau 1.5 ATR, TP 2.5 ATR. Het han 72 gio giao dich.
- 1R = khoan lo khi 40% dau cham SL ban dau. Mot chu ky tai mot thoi diem.
KET QUA KIEM CHUNG: chua co loi the co y nghia thong ke -> khong bat tien that.
State: swing_state.json. Nam ngoai configuration_hash cua gold_pa_bot; loi o day khong lam hong cron.
"""
import json, os, time
from pathlib import Path
from datetime import datetime, timezone

import requests

import forex_notifier as fx
import macro_gold as mg
from market_data import parse_twelve, DataQualityError

STATE = Path(__file__).resolve().parent / 'swing_state.json'
SYM = 'XAU/USD'
WEIGHTS = (.4, .3, .3)
SL_ATR, TP_ATR, GAP = 1.5, 2.5, .2   # GAP: khoang cach toi thieu giua hai lan vao, ATR
HOLD_HOURS = 72
COST, SWAP_DAY = .40, .00015        # USD/oz; %/ngay
OPEN_HOUR, WINDOW = 23 * 3600, 3 * 3600
VIX_MAX, MAX_AGE = 30, 5            # MAX_AGE: so ngay toi da cua so USD/VIX


def trading(t):
    """False khi thi truong dong cuoi tuan (T6 22:00 -> CN 22:00 UTC); nguon van tra gia dung im."""
    wd, hr = int(t // 86400 + 3) % 7, int(t % 86400 // 3600)
    return not (wd == 5 or (wd == 4 and hr >= 22) or (wd == 6 and hr < 22))


def daily(h1):
    """H1 da dong -> D1 dong 22:00 UTC."""
    g = {}
    for b in h1:
        if trading(b['t']):
            g.setdefault(int(b['t'] + 7200) // 86400, []).append(b)
    return [{'day': k, 'h': max(b['h'] for b in v), 'l': min(b['l'] for b in v), 'c': v[-1]['c']}
            for k, v in sorted(g.items()) if len(v) >= 12]


def direction(d1):
    """-> (1/-1/0, atr, ema50). Chi dung nen D1 da dong."""
    if len(d1) < 60:
        return 0, None, None
    c = [d['c'] for d in d1]
    ema = c[0]
    for x in c[1:]:
        ema += 2 / 51 * (x - ema)
    tr = [max(d['h'] - d['l'], abs(d['h'] - p['c']), abs(d['l'] - p['c'])) for p, d in zip(d1, d1[1:])]
    trend, move = (c[-1] > ema) - (c[-1] < ema), (c[-1] > c[-3]) - (c[-1] < c[-3])
    return (trend if trend and move == -trend else 0), sum(tr[-14:]) / 14, ema


def gate(d, m, now):
    """-> (co vao khong, ly do). Thieu/cu so lieu thi raise de lan chay sau thu lai."""
    oldest = time.strftime('%Y-%m-%d', time.gmtime(now - MAX_AGE * 86400))
    if any(k not in m for k in ('usd_20d', 'vix')) or min(m['usd_day'], m['vix_day']) < oldest:
        raise DataQualityError('thieu so USD hoac VIX, chua vao lenh')
    u, side = m['usd_20d'], 'BUY' if d > 0 else 'SELL'
    usd = f"USD {'tăng' if u > 0 else 'giảm'} {abs(u):.1f}% trong 20 phiên"
    if m['vix'] > VIX_MAX:
        return False, f"Đứng ngoài: VIX {m['vix']:.0f}, thị trường đang hoảng loạn"
    if u * d >= 0:
        return False, f'Đứng ngoài: có tín hiệu {side} nhưng {usd}, không ủng hộ'
    return True, f'{usd}, cùng ủng hộ {side}'


def new_cycle(d, price, atr, now, ema=None, zones=None):
    """zones = (dinh/day ngay truoc, dinh/day 5 ngay) theo chieu lenh."""
    z1, z5 = zones or (price, price)
    a1 = d * max(d * z1, d * price + GAP * atr)
    a2 = d * max(d * z5, d * a1 + GAP * atr)
    return {'id': int(now), 'dir': d, 'opened_at': now, 'entry': price, 'atr': atr, 'ema50': ema,
            'levels': [price, a1, a2], 'fills': [price], 'adds': {}, 'filled': 1,
            'sl': price - d * SL_ATR * atr, 'tp': price + d * TP_ATR * atr,
            'risk': WEIGHTS[0] * SL_ATR * atr,
            'best': price, 'worst': price, 'hours': 0, 'last_hour': None, 'last_t': None, 'status': 'OPEN'}


def average(c):
    n = c['filled']
    return sum(w * x for w, x in zip(WEIGHTS, c['fills'][:n])) / sum(WEIGHTS[:n])


def net_r(c, px, t):
    nights = max(0, t - c['opened_at']) / 86400
    return sum(w * (c['dir'] * (px - x) - COST - SWAP_DAY * c['entry'] * nights)
               for w, x in zip(WEIGHTS, c['fills'])) / c['risk']


def advance(c, bars, interval):
    """Cham tren nen da dong, bat dau sau luc vao. SL tinh truoc TP trong cung nen. -> su kien."""
    ev, d = [], c['dir']
    for b in bars:
        t = b['t']
        if t < c['opened_at'] or (c['last_t'] is not None and t <= c['last_t']) or not trading(t):
            continue
        c['last_t'] = t
        if t // 3600 != c['last_hour']:
            c['last_hour'] = t // 3600
            c['hours'] += 1
        adv, fav = (b['l'], b['h']) if d > 0 else (b['h'], b['l'])
        px = out = None
        stopped, added = d * (adv - c['sl']) <= 0, False
        while not stopped and c['hours'] <= HOLD_HOURS and c['filled'] < len(WEIGHTS) and \
                d * (fav - c['levels'][c['filled']]) >= 0 and d * (c['tp'] - c['levels'][c['filled']]) > 0:
            n = c['filled']
            c['fills'].append(d * max(d * c['levels'][n], d * b['o']))     # mo cua nhay qua muc -> khop gia mo
            c['sl'], c['filled'], added = d * max(d * c['sl'], d * c['levels'][n - 1]), n + 1, True
            c['adds'][str(n + 1)] = {'price': c['fills'][-1], 'sl': c['sl'], 'avg': average(c)}
            ev.append(('FILL', n + 1))
        if stopped:
            px, out = (b['o'] if d * (b['o'] - c['sl']) < 0 else c['sl']), 'SL'
        elif d * (fav - c['tp']) >= 0:
            px, out = c['tp'], 'TP'
        elif added and d * (b['c'] - c['sl']) <= 0:
            px, out = b['c'], 'SL'
        elif c['hours'] > HOLD_HOURS:
            px, out = b['o'], 'TIME'
        elif c['hours'] == HOLD_HOURS and (t + interval) % 3600 == 0:
            px, out = b['c'], 'TIME'
        # Khi da dong, khong tinh phan gia chay sau diem dong vao "di xa nhat"
        c['worst'] = (min if d > 0 else max)(c['worst'], px if out == 'SL' else adv)
        if out != 'SL':
            c['best'] = (max if d > 0 else min)(c['best'], px if out == 'TP' else fav)
        if out:
            c.update(status='CLOSED', outcome=out, exit=px, closed_at=t + interval, net_r=net_r(c, px, t))
            ev.append(('CLOSE', out))
            break
    return ev


def stats(cycles):
    r = [c['net_r'] for c in cycles if c['status'] == 'CLOSED']
    return {'n': len(r), 'wins': sum(x > 0 for x in r), 'total_r': sum(r)}


def _vn(t):
    return datetime.fromtimestamp(t + 25200, timezone.utc).strftime('%H:%M %d/%m')


def _side(c):
    return ('🟢', 'TĂNG', 'BUY') if c['dir'] > 0 else ('🔴', 'GIẢM', 'SELL')


def open_message(c):
    icon, word, side = _side(c)
    d, (e, a1, a2) = c['dir'], c['levels']
    trend, pull, zone = ('trên', 'giảm', 'đỉnh') if d > 0 else ('dưới', 'tăng', 'đáy')
    rows = [f"1. {side} ngay <b>{e:,.1f}</b> · 0.04 lot · SL <b>{c['sl']:,.1f}</b>"]
    for i, (x, sl, name) in enumerate(((a1, e, 'hôm trước'), (a2, a1, '5 ngày')), 2):
        if d * (c['tp'] - x) > 0:
            rows.append(f"{i}. {side} STOP <b>{x:,.1f}</b> · 0.03 lot (vượt {zone} {name}); khớp thì dời SL tất cả về <b>{sl:,.1f}</b>")
    worst = max(c['risk'], WEIGHTS[1] * d * (a1 - e) if len(rows) > 1 else 0) * 10      # 0.10 lot = 10 oz
    return (f"{icon} <b>{side} VÀNG</b> · giữ 1–3 ngày · MÔ PHỎNG\n\n" + '\n'.join(rows) + '\n\n'
            f"TP tất cả: <b>{c['tp']:,.1f}</b>\nLỗ tối đa dự kiến: ${worst:,.0f}\n"
            f"Chỉ nhồi khi giá đi đúng chiều, không gỡ khi đang lỗ.\n"
            f"Quá {HOLD_HOURS} giờ giao dịch chưa chạm thì đóng, bot sẽ báo.\n\n"
            f"Vì sao {word}: giá {trend} EMA50 ngày, vừa {pull} 2 ngày. {c.get('why', '')}.\n"
            f"⚠ Kiểu nhồi này thua nhỏ nhiều lần, thắng lớn ít lần (thắng 39% ở 2020–2026). Chưa chứng minh có lãi.")


def fill_message(c, n):
    a = c['adds'][str(n)]
    return (f"➕ <b>Đúng chiều, đã nhồi lần {n - 1}</b> tại {a['price']:,.1f}\nGiá vào trung bình: <b>{a['avg']:,.1f}</b>\n"
            f"👉 Dời SL tất cả về <b>{a['sl']:,.1f}</b>. TP giữ {c['tp']:,.1f}.")


def close_message(c, st):
    _, word, side = _side(c)
    why = {'SL': 'chạm SL' + (' đã dời' if c['filled'] > 1 else ''), 'TP': 'chạm TP', 'TIME': f'hết {HOLD_HOURS} giờ giao dịch'}[c['outcome']]
    d, e = c['dir'], c['entry']
    move = d * (c['exit'] - e)
    return (f"{'✅' if c['net_r'] > 0 else '❌'} <b>KẾT QUẢ {side} VÀNG (mô phỏng): {c['net_r']:+.2f}R</b>\nĐóng vì {why}.\n\n"
            f"Xác nhận {word}: {_vn(c['opened_at'])} tại {e:,.1f}\nĐóng: {_vn(c['closed_at'])} tại {c['exit']:,.1f}\n"
            f"Hướng {'ĐÚNG' if move > 0 else 'SAI'}: giá đi {move:+,.1f} USD theo chiều đã chọn\n\n"
            f"Vào {c['filled']}/3 lần, giá trung bình {average(c):,.1f}\n"
            f"Thuận nhất {max(0, d * (c['best'] - e)):,.1f} USD, ngược nhất {max(0, -d * (c['worst'] - e)):,.1f} USD\n"
            f"{('Lúc vào lệnh: ' + mg.bias_text(c['macro'], c['dir']) + chr(10)) if c.get('macro') else ''}Tổng 0,10 lot: khoảng {'+' if c['net_r'] > 0 else '-'}${abs(c['net_r'] * c['risk'] * 10):,.0f} sau phí ước tính\n\n"
            f"Luỹ kế: {st['n']} lệnh, thắng {st['wins']}, tổng {st['total_r']:+.2f}R")


def watch_shocks(state, cur, now, fetch_px, send):
    """Dang co lenh: moi gio soi dau va USD, moi ma bao toi da 1 lan/phien."""
    if now - state.get('shock_check', 0) < 3300:
        return
    state['shock_check'] = now
    seen = state.setdefault('shocks_sent', {})
    for k, x in mg.shocks(fetch_px()).items():
        if x['day'] >= time.strftime('%Y-%m-%d', time.gmtime(cur['opened_at'])) and seen.get(k) != x['day'] and \
                send(mg.shock_message(k, x['pct'], cur['dir']), cur.get('message_id')).get('ok'):
            seen[k] = x['day']


def step(state, now, fetch, send, macro=dict):
    """Mot lan chay. fetch(interval, n) -> nen; send(text, reply_to) -> dict Telegram."""
    cycles, outbox = state.setdefault('cycles', []), state.setdefault('outbox', [])
    cur = cycles[-1] if cycles and cycles[-1]['status'] == 'OPEN' else None
    if cur and trading(now):
        bars = [b for b in fetch('5min', 1000) if b['closed']]
        for kind, x in advance(cur, bars, 300):
            if kind == 'FILL':
                text = fill_message(cur, x)
            else:
                text = close_message(cur, stats(cycles))
            outbox.append({'text': text, 'reply_to': cur.get('message_id')})
        if cur['status'] == 'CLOSED':
            cur = None
    while outbox:                                   # gui loi -> giu lai, lan sau gui tiep dung thu tu
        if not send(outbox[0]['text'], outbox[0]['reply_to']).get('ok'):
            break
        outbox.pop(0)
    today = int(now + 7200) // 86400                # ngay D1 dang chay
    if cur or outbox or state.get('last_day') == today or not trading(now) or \
            not 0 <= (now - OPEN_HOUR) % 86400 < WINDOW:
        return
    h1 = fetch('1h', 5000)
    if not h1 or now - h1[-1]['t'] >= 5400:
        raise DataQualityError('H1 cu, chua xet huong')
    d1 = [d for d in daily([b for b in h1 if b['closed']]) if d['day'] < today]
    if not d1 or today - d1[-1]['day'] > 4:
        raise DataQualityError('thieu nen D1 gan nhat')
    price, (lo, hi) = h1[-1]['c'], fx.PRICE_SANITY[SYM]
    if not lo <= price <= hi:
        raise DataQualityError('gia ngoai vung hop le')
    d, atr, ema = direction(d1)
    state['last_view'] = {'at': now, 'dir': d, 'atr': atr, 'ema50': ema, 'close': d1[-1]['c'], 'price': price}
    m = state['macro'] = macro()
    ok, why = gate(d, m, now) if d else (False, 'Đứng ngoài: giá chưa hồi ngược xu hướng')
    state['last_view'].update(ok=ok, why=why)
    if ok:
        last = [(x['h'] if d > 0 else x['l']) for x in d1[-5:]]
        c = new_cycle(d, price, atr, now, ema, (last[-1], max(last) if d > 0 else min(last)))
        c['macro'], c['why'] = m, why
        r = send(open_message(c), None)
        if not r.get('ok'):
            return                                  # chua ghi lenh; lan chay sau thu lai
        c['message_id'] = (r.get('result') or {}).get('message_id')
        cycles.append(c)
    state['last_day'] = today


def fetch_bars(interval, n):
    params = {'symbol': SYM, 'interval': interval, 'outputsize': n, 'apikey': fx.TWELVE_DATA_KEY,
              'timezone': 'UTC', 'order': 'asc'}
    try:
        data = requests.get('https://api.twelvedata.com/time_series', params=params, timeout=30).json()
    except (requests.RequestException, ValueError):
        raise DataQualityError('loi ket noi nguon gia') from None    # khong in URL: co API key
    if 'values' not in data:
        raise DataQualityError(f"nguon khong tra nen (code={data.get('code')})")
    return parse_twelve(data, time.time(), interval={'5min': 300, '1h': 3600}[interval], requested_timezone='UTC')


def main():
    if not (fx.TELEGRAM_TOKEN and fx.TELEGRAM_CHAT and fx.TWELVE_DATA_KEY):
        print('[SWING] thieu TELEGRAM/TWELVE key'); return
    # File co ma hong thi DUNG (loi JSON), khong ghi de lam mat lenh dang mo
    state = json.loads(STATE.read_text(encoding='utf-8')) if STATE.exists() else {}
    now = time.time()

    def send(text, reply_to):
        try:
            r = fx.send_telegram(text, reply_to=reply_to)
            return r if r.get('ok') or not reply_to else fx.send_telegram(text)
        except (requests.RequestException, ValueError):
            print('[SWING] gui Telegram loi'); return {'ok': False}
    cache = {}

    def fetch(interval, n):                         # AI va luat doi chung dung chung nen, khong ton them luot API
        if (interval, n) not in cache:
            cache[interval, n] = fetch_bars(interval, n)
        return cache[interval, n]
    try:                                            # tin nong cho AI doc; hong thi giu ban cu, khong anh huong lenh
        import hot_news
        fresh = hot_news.collect(now)
        if fresh['tin']:
            state['news'] = fresh
        print(f"[TIN] {len(fresh['tin'])} tieu de, loi={fresh['loi']}")
    except Exception as e:                          # noqa: BLE001
        print(f'[TIN] loi: {type(e).__name__}')
    import ai_desk
    try:
        ai_desk.step(state, now, fetch, send, ai_desk.read_order())
        import ai_brain
        order = ai_brain.think(state, now, fetch)
        if order:
            state['ai']['queued'] = order
            ai_desk.step(state, now, fetch, send, None)
        if trading(now) and now - state.get('tape_at', 0) > 3300:
            state['tape'], state['tape_at'] = ai_desk.tape(fetch('1h', 1000)), now
        state['ai_error'] = None
    except (DataQualityError, ValueError, OSError) as e:
        state['ai_error'] = str(e)
        print(f'[AI] {type(e).__name__}: {e}')
    try:                                            # luat co dinh chay ngam lam doi chung, KHONG gui Telegram
        step(state, now, fetch, lambda text, reply_to: {'ok': True}, mg.load)
        state['error'] = None
    except DataQualityError as e:
        state['error'] = str(e)
        print(f'[SWING] du lieu: {e}')
    if now - state.get('macro_at', 0) > 20 * 3600:  # dashboard: lam moi bang vi mo moi ngay
        state['macro'], state['macro_at'] = mg.load(), now
    seen = (state.get('last_view') or {}).get('why')
    state['macro_lines'] = ([f"• Lần xét lệnh {_vn(state['last_view']['at'])}: {seen}"] if seen else []) + mg.lines(state.get('macro') or {}) + [mg.bias_text(state.get('macro') or {})]
    cur = ((state.get('ai') or {}).get('cycles') or [None])[-1]
    if cur and cur['status'] == 'OPEN' and trading(now):
        try:
            before = dict(state.get('shocks_sent', {}))
            watch_shocks(state, cur, now, mg._yahoo, send)
            if state.get('shocks_sent', {}) != before:      # dau/USD soc -> lan chay sau goi AI xem lai kem tim tin
                state['ai'].setdefault('brain', {})['shock'] = 'Dầu hoặc USD vừa biến động mạnh khi đang có lệnh'
        except Exception as e:                      # noqa: BLE001 - canh bao phu, khong duoc lam mat state
            print(f'[SWING] soi soc loi: {type(e).__name__}')
    state.update(updated_at=now, stats=stats(state.get('cycles', [])), mode='paper')
    tmp = STATE.with_suffix('.tmp')
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=1, allow_nan=False), encoding='utf-8')
    os.replace(tmp, STATE)
    last = state['cycles'][-1] if state.get('cycles') else {}
    ai = state.get('ai') or {}
    print(f"[AI] lenh={(ai.get('cycles') or [{}])[-1].get('status')} da_xu_ly={ai.get('seen')} cho_gui={len(ai.get('outbox', []))} loi={ai.get('error') or state.get('ai_error')}")
    print(f"[SWING] lenh={last.get('status')} huong={state.get('last_view', {}).get('dir')} cho_gui={len(state.get('outbox', []))}")


if __name__ == '__main__':
    main()
