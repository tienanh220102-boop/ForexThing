"""Lenh vang do AI (Claude) phan doan. AI ghi ai_order.json; file nay CHI kiem hop le, gui, theo doi khop, cham diem. CHI MO PHONG.

ai_order.json:
 {"id", "decided_at", "action": "BUY|SELL|WAIT|UPDATE", "why": [..], "change_mind": "...",
  "legs": [{"kind": "market|limit|stop", "price", "w", "sl"}],   # sl = SL chung SAU KHI chan nay khop; khop lan luot
           # cac chan dau con co kieu "turn": {"kind": "turn", "touch": mep vung can, "price": moc xac nhan, "w", "sl"}
           # = gia toi mep vung roi nen 15 phut dong nguoc lai qua "price" thi vao theo gia luc bot thay; vuot SL truoc do thi bo
           # nhieu "turn" = can be truoc, can lon sau. Vao can be roi ma gia len can lon va quay dau thi them; xuyen thang can be thi don ty trong vao can lon
           # "touched_at": gio gia da cham can be truoc khi ra lenh (bot tu doi chieu nen that)
           # SL can be dat TRUOC can lon = hai lenh rieng: can be dinh SL nho thi tu chuyen sang cho can lon
           # "close": 5|15 = doi nen bao nhieu phut DONG qua "price". "turn" mac dinh 15. "stop" co "close" thi cham khong tinh, phai dong nen (LUON dat)
           # "own": true tren chan nhoi = SL RIENG: SL cua chan nay chi cat phan nhoi, lenh goc giu nguyen SL cu. Khong co "own" thi SL ca lenh doi theo
           # "slack" (cap lenh, mac dinh 0.1): chap nhan dong nen lech moc 10% quang duong tu moc toi TP; "turn" con phai lui khoi dinh it nhat chung do
  "tp", "valid_until", "hold_hours", "cancel_below"|"cancel_above"}  # huy neu cham moc nay ma chua khop
 ALERT: {"event": tin lon, "why": [tac dong toi vang, lenh giu hay doi]}: chi bao Telegram, khong dung vao lenh.
 UPDATE lenh CHUA khop: {"target", "legs": [...], "tp"?, "valid_until"?, "cancel_below"?, "why"}: chinh vung vao, giu nguyen lenh. DUNG CACH NAY thay vi dong roi ra lenh moi.
 Khong dat cancel_below (SELL) / cancel_above (BUY): gia pha moc "stop" truoc khi toi can thi vao luon.
 UPDATE: {"target": id lenh, "sl"?, "tp"?, "close"?: true}. SL chi duoc siet, khong duoc noi.
Moc gio: ISO co mui gio. Gia do AI chon theo tinh huong; o day khong co cong thuc nao sinh ra gia.
"""
import json
from datetime import datetime
from pathlib import Path

import swing_bot as sw
from market_data import DataQualityError

ORDER = Path(__file__).resolve().parent / 'ai_order.json'
MAX_AGE, MAX_VALID, MAX_DIST = 12 * 3600, 8 * 86400, .06    # chan loi go nham, khong phai luat vao lenh


def _ts(s):
    t = datetime.fromisoformat(s)
    if t.tzinfo is None:
        raise ValueError('thieu mui gio')
    return t.timestamp()


def worst_loss(d, legs):
    """Lo lon nhat neu lan luot khop 1..k chan roi cham SL cua luc do (USD/oz x ty trong)."""
    own = lambda i: bool(i and legs[i].get('own'))
    base = lambda k: next(legs[i]['sl'] for i in range(k, -1, -1) if not own(i))
    return max(sum(x['w'] * d * (x['price'] - (x['sl'] if own(i) else base(k))) for i, x in enumerate(legs[:k + 1])) for k in range(len(legs)))


def rr(d, x, tp):
    """Loi/lo cua rieng mot lan vao."""
    return d * (tp - x['price']) / (d * (x['price'] - x['sl']))


def slack(c, x):
    """Do lech chap nhan quanh moc xac nhan (USD) = ty le 'slack' x quang duong tu moc toi TP."""
    return c.get('slack', 0) * c['dir'] * (c['tp'] - x['price'])


def trigger(c, x):
    """Gia dong nen can toi, da tinh do lech."""
    return x['price'] - c['dir'] * slack(c, x)


def zones(d, legs):
    """Tach chan: (vung dau + nhoi, phan de danh cho can lon). Tach khi SL can be nam TRUOC can lon: can be dinh SL nho roi moi cho can lon."""
    if len(legs) > 1 and legs[0]['kind'] == legs[1]['kind'] == 'turn' and d * (legs[0]['sl'] - legs[1]['touch']) > 0:
        return [legs[0]] + [x for x in legs if x['kind'] != 'turn'], [dict(x) for x in legs[1:]]
    return legs, []


def plan_loss(d, legs):
    """Lo lon nhat ca ke hoach: thua can be roi thua tiep can lon, hoac don het vao can lon roi thua."""
    head, rest = zones(d, legs)
    if not rest:
        return worst_loss(d, legs)
    return max(worst_loss(d, head) + plan_loss(d, rest), plan_loss(d, [{**rest[0], 'w': rest[0]['w'] + legs[0]['w']}] + rest[1:]))


def build(o, price, now):
    """ai_order -> chu ky. Sai thi raise ValueError, khong gui lenh."""
    d = {'BUY': 1, 'SELL': -1}[o['action']]
    at, until, legs = _ts(o['decided_at']), _ts(o['valid_until']), [dict(x) for x in o['legs']]
    if not -600 <= now - at <= MAX_AGE:
        raise ValueError('quyet dinh qua cu')
    if not now < until <= at + MAX_VALID:
        raise ValueError('han lenh khong hop le')
    if not 1 <= len(legs) <= 4 or min(x['w'] for x in legs) <= 0 or sum(x['w'] for x in legs) > 1.0001:
        raise ValueError('ty trong khong hop le')
    sl = None
    turns = [x for x in legs if x['kind'] == 'turn']
    if any(d * (b['touch'] - a['touch']) >= 0 or d * (b['price'] - a['price']) >= 0 for a, b in zip(turns, turns[1:])):
        raise ValueError('vung can phai xep tu be (gan) toi lon (xa)')
    for i, x in enumerate(legs):
        if x['kind'] == 'market':
            if i:
                raise ValueError('chi chan dau duoc vao ngay')
            x['price'] = price
        if x['kind'] == 'turn' and (any(y['kind'] != 'turn' for y in legs[:i]) or not d * (x['price'] - x['touch']) > 0 or not d * (x['touch'] - x['sl']) > 0 or d * (price - (x['sl'] if x.get('touched_at') else x['touch'])) <= 0):
            raise ValueError('turn phai dung dau, dung thu tu SL - mep vung - moc xac nhan, va gia chua toi vung')
        if x.get('close') not in (None, 5, 15):
            raise ValueError('close chi nhan 5 hoac 15 (phut)')
        if x['kind'] not in ('market', 'limit', 'stop', 'turn') or any(abs(v / price - 1) > MAX_DIST for v in (x['price'], x['sl'])):
            raise ValueError('gia xa bat thuong')
        if d * (x['price'] - x['sl']) <= 0 or d * (o['tp'] - x['price']) <= 0:
            raise ValueError('SL/TP sai phia')
        if x['kind'] == 'turn' and rr(d, x, o['tp']) < 1.5:
            raise ValueError(f"lan vao {i + 1}: loi chi {rr(d, x, o['tp']):.1f} lan lo, SL qua xa so voi TP")
        apart = x['kind'] == 'turn' and i and d * (sl - x['touch']) > 0       # can lon la lenh rieng sau khi can be da dinh SL
        if sl is not None and not apart and d * (x['sl'] - sl) < 0:
            raise ValueError('SL bi noi rong')
        if x.get('own') and (not i or x['kind'] != 'stop'):
            raise ValueError('own chi dung cho chan nhoi "stop"')
        sl = sl if x.get('own') else x['sl']
        if x['kind'] in ('limit', 'stop') and (d * (price - x['price']) > 0) != (x['kind'] == 'limit') and i == 0:
            raise ValueError('limit/stop sai phia so voi gia hien tai')
    if turns and not o.get('cancel_above' if d > 0 else 'cancel_below'):
        for x in legs:
            if x['kind'] == 'stop' and rr(d, x, o['tp']) < 1.5:
                raise ValueError(f"vao khi pha day/dinh: loi chi {rr(d, x, o['tp']):.1f} lan lo")
    if abs(o['tp'] / price - 1) > MAX_DIST * 2 or not o.get('why'):
        raise ValueError('TP xa bat thuong hoac thieu ly do')
    if not 0 <= o.get('slack', .1) <= .2:
        raise ValueError('slack ngoai 0-0.2')
    return {'id': o['id'], 'slack': o.get('slack', .1), 'dir': d, 'created_at': now, 'valid_until': until, 'legs': legs, 'fills': [], 'sl': legs[0]['sl'],
            'tp': o['tp'], 'risk': plan_loss(d, legs), 'hold': o.get('hold_hours', 72), 'cancel_below': o.get('cancel_below'),
            'cancel_above': o.get('cancel_above'), 'why': o['why'], 'change_mind': o.get('change_mind', ''), 'ref': price,
            'hours': 0, 'last_hour': None, 'last_t': None, 'status': 'PENDING'}


def net_r(c, px, t):
    nights = max(0, t - c['opened_at']) / 86400
    return sum(f['w'] * (c['dir'] * (f.get('exit', px) - f['price']) - sw.COST - sw.SWAP_DAY * f['price'] * nights) for f in c['fills']) / c['risk']


def _fill(c, px, t):
    leg = c['legs'][len(c['fills'])]
    own = bool(c['fills'] and leg.get('own'))               # nhoi SL rieng: khong keo SL lenh goc theo
    c['fills'].append({'price': px, 'w': leg['w'], 't': t, **({'sl': leg['sl']} if own else {})})
    if not own:
        c['sl'] = c['dir'] * max(c['dir'] * c['sl'], c['dir'] * leg['sl'])
    if len(c['fills']) == 1:
        c.update(status='OPEN', opened_at=t, best=px, worst=px)
    return 'FILL', {'n': len(c['fills']), 'price': px, 'sl': c['sl']}


def _close(c, px, t, out):
    c.update(status='CLOSED', outcome=out, exit=px, closed_at=t, net_r=net_r(c, px, t))
    return 'CLOSE', None


def breakout_cancelled(c):
    return c.get('cancel_above' if c['dir'] > 0 else 'cancel_below')


def _broke(c, b, t, interval, last, fav, x):
    """Chan "stop" co "close" (phut): chi vao khi nen DONG qua moc, cham roi rut lai khong tinh. Vao theo gia luc bot thay; da chay qua xa thi khong duoi."""
    d = c['dir']
    if (t + interval) % (x['close'] * 60) == 0:
        x['ok'] = d * (b['c'] - trigger(c, x)) >= 0
    return bool(x.get('ok') and last and d * (b['c'] - trigger(c, x)) >= 0 and d * (fav - c['tp']) < 0 and rr(d, {**x, 'price': b['c']}, c['tp']) >= 1)


def _turns(c, b, t, interval, bars, adv, fav, ev):
    """Cac vung can cho quay dau, be truoc lon sau. Vung XA NHAT da cham lam chu: xuyen can be thi doi can lon xac nhan. -> True neu xong nen nay."""
    d, legs, n, last = c['dir'], c['legs'], len(c['fills']), b is bars[-1]
    turns = [x for x in legs[n:] if x['kind'] == 'turn']
    add = next((x for x in legs[n:] if x['kind'] == 'stop'), None)
    if not n and add and not add.get('close') and not breakout_cancelled(c) and d * (fav - add['price']) >= 0:
        c['legs'] = [x for x in legs if x['kind'] != 'turn']    # pha day/dinh truoc khi hoi toi can: muc nhoi thanh lan vao dau, khong huy
        c['risk'] = worst_loss(d, c['legs'])
        return False
    if n:
        if d * (adv - c['sl']) <= 0 or d * (fav - c['tp']) >= 0:
            return False                                    # SL/TP xu ly o duoi
        if add and not add.get('close') and d * (fav - add['price']) >= 0:           # da di dung chieu toi muc nhoi: thoi cho can lon
            c['legs'] = legs[:n] + [x for x in legs[n:] if x['kind'] != 'turn']
            return False
    if add and add.get('close') and (n or not breakout_cancelled(c)) and _broke(c, b, t, interval, last, fav, add):
        c['legs'], add['price'] = legs[:n] + [x for x in legs[n:] if x['kind'] != 'turn'], b['c']
        if not n:
            c['risk'] = worst_loss(d, c['legs'])
        ev.append(_fill(c, b['c'], t))
        return True
    ready = next((x for x in turns if x.get('ok')), None)
    if not n and not ready and d * (adv - turns[-1]['sl']) <= 0:
        c.update(status='CANCELLED', outcome='BROKEN', closed_at=t); ev.append(('CANCEL', None)); return True
    for x in turns:
        if not x.get('armed') and d * (adv - x['touch']) <= 0:
            x['armed'] = t
    lead = next((x for x in reversed(turns) if x.get('armed')), None)
    if lead and (t + interval) % (lead.get('close', 15) * 60) == 0 and d * (b['c'] - trigger(c, lead)) >= 0:
        far = [y['l'] if d > 0 else y['h'] for y in bars if lead['armed'] <= y['t'] <= t] or [adv]
        if d * (b['c'] - d * min(d * y for y in far)) >= slack(c, lead):    # da lui that su khoi dinh/day cua vung, khong phai dang dung yen
            lead['ok'] = t
    if not (lead and lead.get('ok') and last):              # vao theo gia luc nguoi dung nhan duoc tin, khong theo gia dep luc xac nhan
        return False
    if d * (b['c'] - lead['sl']) <= 0 or d * (c['tp'] - b['c']) <= 0:
        if n:
            return False
        c.update(status='CANCELLED', outcome='MISSED', closed_at=t); ev.append(('CANCEL', None)); return True
    if rr(d, {**lead, 'price': b['c']}, c['tp']) < 1:       # xac nhan tre, gia da chay: khong vao khi lo lon hon loi
        lead['ok'] = None
        return False
    passed = turns[:turns.index(lead)]                      # can be bi xuyen ma chua vao: don ty trong vao can lon
    lead.update(price=b['c'], w=lead['w'] + sum(x['w'] for x in passed))
    c['legs'] = [x for x in legs if not any(x is p for p in passed)]
    if not n:
        c['legs'], c['next'] = zones(d, c['legs'])
    c['risk'] = worst_loss(d, c['legs'])
    ev.append(_fill(c, b['c'], t))
    return True


def arm(c, bars):
    """Chan dau co "touched_at": gia da cham can truoc khi ra lenh. Chi tin khi nen that xac nhan, va chi trong 1 gio."""
    x, d = c['legs'][0], c['dir']
    at = x.pop('touched_at', None)
    if at and x['kind'] == 'turn':
        since = max(_ts(at) - 300, c['created_at'] - 3600)
        hit = [b['t'] for b in bars if b['t'] >= since and d * ((b['l'] if d > 0 else b['h']) - x['touch']) <= 0]
        if hit:
            x['armed'] = hit[0]


def next_zone(c):
    """Can be dinh SL -> chu ky moi cho can lon, hoac None."""
    if c['outcome'] != 'SL' or not c.get('next') or c['closed_at'] >= c['valid_until']:
        return None
    legs = [dict(x) for x in c['next']]
    return {**c, 'id': c['id'] + '-can-lon', 'created_at': c['closed_at'], 'legs': legs, 'fills': [], 'sl': legs[0]['sl'], 'risk': plan_loss(c['dir'], legs),
            'ref': c['exit'], 'hours': 0, 'last_hour': None, 'last_t': None, 'status': 'PENDING', 'outcome': None, 'exit': None, 'closed_at': None,
            'net_r': None, 'opened_at': None, 'best': None, 'worst': None, 'next': []}


def zone_message(c):
    x, up = c['legs'][0], c['dir'] < 0
    return (f"⏳ <b>Còn chờ {_side(c)[1]} ở cản lớn (mô phỏng)</b>: giá {'lên' if up else 'xuống'} tới <b>{x['touch']:,.1f}</b>, rồi nến {x.get('close', 15)} phút đóng {'dưới' if up else 'trên'} "
            f"<b>{trigger(c, x):,.1f}</b> · {x['w'] / 10:.2f} lot · SL <b>{x['sl']:,.1f}</b> · TP <b>{c['tp']:,.1f}</b>.")


def advance(c, bars, interval=300):
    """Nen da dong, sau luc ra lenh. Trong mot nen: chan nguoc chieu -> SL -> chan thuan chieu -> TP (xau truoc)."""
    ev, d = [], c['dir']
    for b in bars:
        t = b['t']
        if c['status'] in ('CLOSED', 'CANCELLED'):
            break
        if t < c['created_at'] or (c['last_t'] is not None and t <= c['last_t']) or not sw.trading(t):
            continue
        c['last_t'] = t
        adv, fav = (b['l'], b['h']) if d > 0 else (b['h'], b['l'])
        nxt = lambda kind: len(c['fills']) < len(c['legs']) and c['legs'][len(c['fills'])]['kind'] == kind
        lvl = lambda: c['legs'][len(c['fills'])]['price']
        if c['status'] == 'PENDING' and t >= c['valid_until']:
            c.update(status='CANCELLED', outcome='EXPIRED', closed_at=t); ev.append(('CANCEL', None)); break
        if nxt('turn') and _turns(c, b, t, interval, bars, adv, fav, ev):
            break
        fresh = not c['fills']
        if nxt('market'):
            ev.append(_fill(c, b['o'], t))
        while nxt('limit') and d * (adv - lvl()) <= 0:
            ev.append(_fill(c, lvl(), t))
        if c['fills']:
            if t // 3600 != c['last_hour']:
                c['last_hour'], c['hours'] = t // 3600, c['hours'] + 1
            for f in c['fills']:                            # phan nhoi co SL rieng: cat rieng no, lenh goc chay tiep
                if 'sl' in f and 'exit' not in f and f['t'] < t and d * (adv - f['sl']) <= 0:
                    f['exit'] = d * min(d * b['o'], d * f['sl'])
                    ev.append(('PART', {'price': f['price'], 'w': f['w'], 'exit': f['exit']}))
            if d * (adv - c['sl']) <= 0:
                ev.append(_close(c, b['o'] if not fresh and d * (b['o'] - c['sl']) < 0 else c['sl'], t, 'SL'))
        moved = False
        while c['status'] != 'CLOSED' and nxt('stop') and not c['legs'][len(c['fills'])].get('close') and d * (fav - lvl()) >= 0:
            ev.append(_fill(c, d * max(d * lvl(), d * b['o']), t)); moved = True
        if c['status'] != 'CLOSED' and nxt('stop') and c['legs'][len(c['fills'])].get('close'):
            leg = c['legs'][len(c['fills'])]
            if _broke(c, b, t, interval, b is bars[-1], fav, leg):
                leg['price'] = b['c']
                if fresh:
                    c['risk'] = worst_loss(d, c['legs'])
                ev.append(_fill(c, b['c'], t))
        if c['status'] == 'OPEN':
            c['best'], c['worst'] = d * max(d * c['best'], d * fav), d * min(d * c['worst'], d * adv)
            if not fresh and d * (fav - c['tp']) >= 0:
                ev.append(_close(c, c['tp'], t, 'TP'))
            elif moved and d * (b['c'] - c['sl']) <= 0:
                ev.append(_close(c, b['c'], t, 'SL'))
            elif c['hours'] > c['hold'] or c['hours'] == c['hold'] and (t + interval) % 3600 == 0:
                ev.append(_close(c, b['c'], t, 'TIME'))
        elif c['status'] == 'PENDING' and (c['cancel_below'] and b['l'] <= c['cancel_below'] or c['cancel_above'] and b['h'] >= c['cancel_above']):
            c.update(status='CANCELLED', outcome='MISSED', closed_at=t); ev.append(('CANCEL', None))
    return ev


def average(c):
    return sum(f['w'] * f['price'] for f in c['fills']) / sum(f['w'] for f in c['fills'])


def _side(c):
    return ('🟢', 'BUY') if c['dir'] > 0 else ('🔴', 'SELL')


def open_message(c):
    icon, side = _side(c)
    rows = []
    for i, x in enumerate(c['legs'], 1):
        kind = {'market': f'{side} ngay', 'limit': f'{side} LIMIT', 'stop': f'{side} STOP', 'turn': ''}[x['kind']]
        if x['kind'] == 'turn':
            up = c['dir'] < 0
            off = f" và đã lùi ít nhất {slack(c, x):.0f} USD từ {'đỉnh' if up else 'đáy'}" if slack(c, x) else ''
            rows.append(f"{i}. {side} khi quay đầu ở cản{(' bé' if i == 1 else ' lớn') if sum(y['kind'] == 'turn' for y in c['legs']) > 1 else ''}: giá {'lên' if up else 'xuống'} tới <b>{x['touch']:,.1f}</b>, rồi nến {x.get('close', 15)} phút đóng "
                        f"{'dưới' if up else 'trên'} <b>{trigger(c, x):,.1f}</b>{off} · {x['w'] / 10:.2f} lot · SL <b>{x['sl']:,.1f}</b> · lời/lỗ {rr(c['dir'], x, c['tp']):.1f}\n   {'Giá đã chạm vùng này. ' if x.get('armed') else ''}Chưa đặt lệnh trên sàn, chờ bot báo xác nhận.")
            continue
        if x.get('close'):
            rows.append(f"{i}. {side} khi nến {x['close']} phút đóng {'dưới' if c['dir'] < 0 else 'trên'} <b>{trigger(c, x):,.1f}</b> · {x['w'] / 10:.2f} lot · SL {'' if i == 1 else 'riêng phần này ' if x.get('own') else 'tất cả về '}<b>{x['sl']:,.1f}</b>{', lệnh gốc nếu đã có thì giữ SL cũ' if x.get('own') else ''}\n"
                        "   Chạm rồi rút lại thì không vào. Chưa đặt lệnh trên sàn, chờ bot báo.")
            continue
        rows.append(f"{i}. {kind} <b>{x['price']:,.1f}</b> · {x['w'] / 10:.2f} lot · SL {'' if i == 1 else 'riêng phần này ' if x.get('own') else 'tất cả về '}<b>{x['sl']:,.1f}</b>")
    cut = [f"{w} {c[k]:,.0f}" for k, w in (('cancel_below', 'dưới'), ('cancel_above', 'trên')) if c.get(k)]
    return (f"{icon} <b>{side} VÀNG</b> · AI phán đoán · MÔ PHỎNG\n\n" + '\n'.join(rows) + '\n\n'
            + ('Giá phá mốc cuối trước khi tới cản: vẫn vào theo mốc đó, không bỏ lệnh.\n' if c['legs'][0]['kind'] == 'turn' and c['legs'][-1]['kind'] == 'stop' and not breakout_cancelled(c) else '') +
            f"TP tất cả: <b>{c['tp']:,.1f}</b>\nLỗ tối đa dự kiến: ${c['risk'] * 10:,.0f}\n"
            f"{'Xuyên thẳng cản bé thì dồn phần đó sang cản lớn. Vào cản bé mà dính SL thì chờ tiếp cản lớn.' if zones(c['dir'], c['legs'])[1] else 'Xuyên thẳng cản bé thì dồn phần đó sang cản lớn. Vào cản bé rồi giá chạy luôn thì bỏ cản lớn, chỉ nhồi.' if sum(y['kind'] == 'turn' for y in c['legs']) > 1 else 'Chỉ vào lần sau khi lần trước đã khớp.'} Bỏ lệnh nếu chưa khớp trước {sw._vn(c['valid_until'])}"
            f"{' hoặc giá đi ' + ' / '.join(cut) + ' trước' if cut else ''}.\n\n"
            '<b>Vì sao:</b>\n' + '\n'.join('• ' + w for w in c['why']) +
            (f"\n\n<b>Tôi sai khi:</b> {c['change_mind']}" if c['change_mind'] else ''))


def fill_message(c, x):
    side = _side(c)[1]
    left = len(c['legs']) - x['n']
    leg = c['legs'][x['n'] - 1]
    turn = leg['kind'] == 'turn'
    if 'sl' in c['fills'][x['n'] - 1]:
        return (f"✅ <b>Đã phá mốc, nhồi {side} ngay</b> quanh {x['price']:,.1f} · {leg['w'] / 10:.2f} lot (mô phỏng)\nSL riêng phần nhồi <b>{leg['sl']:,.1f}</b>. "
                f"Lệnh gốc giữ SL <b>{x['sl']:,.1f}</b>. TP <b>{c['tp']:,.1f}</b>.")
    if leg.get('close') and not turn:
        return (f"✅ <b>Nến {leg['close']} phút đã đóng qua mốc, {'nhồi' if x['n'] > 1 else 'vào'} {side} ngay</b> quanh {x['price']:,.1f} · {leg['w'] / 10:.2f} lot (mô phỏng)\nSL tất cả <b>{x['sl']:,.1f}</b>. TP <b>{c['tp']:,.1f}</b>.")
    return (f"✅ <b>Đã quay đầu, {'thêm' if x['n'] > 1 else 'vào'} {side} ngay</b> quanh {x['price']:,.1f} · {leg['w'] / 10:.2f} lot (mô phỏng)\nSL tất cả <b>{x['sl']:,.1f}</b>. TP <b>{c['tp']:,.1f}</b>." if turn else f"➕ <b>{side} đã khớp lần {x['n']}</b> tại {x['price']:,.1f}\nSL tất cả: <b>{x['sl']:,.1f}</b>. TP {c['tp']:,.1f}."
            + (f"\nCòn {left} lần vào." if left else ''))


def part_message(c, x):
    usd = x['w'] * 10 * c['dir'] * (x['exit'] - x['price'])
    return (f"✂️ <b>Cắt riêng phần nhồi {_side(c)[1]}</b> {x['w'] / 10:.2f} lot tại {x['exit']:,.1f}, khoảng {'+' if usd > 0 else '-'}${abs(usd):,.0f} chưa trừ phí (mô phỏng)\n"
            f"Lệnh gốc giữ nguyên: SL <b>{c['sl']:,.1f}</b>, TP <b>{c['tp']:,.1f}</b>.")


def close_message(c, st):
    side, d, e = _side(c)[1], c['dir'], c['fills'][0]['price']
    why = {'SL': 'chạm SL', 'TP': 'chạm TP', 'TIME': 'hết thời gian giữ', 'AI': 'AI quyết định đóng'}[c['outcome']]
    usd = c['net_r'] * c['risk'] * 10
    return (f"{'✅' if c['net_r'] > 0 else '❌'} <b>KẾT QUẢ {side} VÀNG (mô phỏng): {c['net_r']:+.2f}R</b>, khoảng {'+' if usd > 0 else '-'}${abs(usd):,.0f}\n"
            f"Đóng vì {why}.\n\nRa lệnh lúc giá {c['ref']:,.1f} ({sw._vn(c['created_at'])}); vào {len(c['fills'])} lần, trung bình {average(c):,.1f}\n"
            f"Đóng {c['exit']:,.1f} ({sw._vn(c['closed_at'])}): từ lúc xác nhận hướng, giá đi {d * (c['exit'] - c['ref']):+,.1f} USD theo chiều đã chọn\n"
            f"Thuận nhất {max(0, d * (c['best'] - e)):,.1f} USD, ngược nhất {max(0, -d * (c['worst'] - e)):,.1f} USD\n\n"
            f"Luỹ kế AI: {st['n']} lệnh, thắng {st['wins']}, tổng {st['total_r']:+.2f}R")


def cancel_message(c):
    return f"⏹ <b>Bỏ lệnh {_side(c)[1]} vàng (mô phỏng)</b>, chưa vào lần nào: " + (
        'hết hạn chờ.' if c['outcome'] == 'EXPIRED' else 'giá đã chạy trước khi tới vùng vào.' if c['outcome'] == 'MISSED' else 'giá phá thẳng qua vùng cản, không quay đầu.' if c['outcome'] == 'BROKEN' else 'AI đổi nhận định.')


def alert_message(o, c):
    if not o.get('event') or not o.get('why'):
        raise ValueError('ALERT thieu event hoac why')
    live = c and c['status'] in ('PENDING', 'OPEN')
    tail = (f"Lệnh {_side(c)[1]} vàng (mô phỏng) vẫn giữ: {'đang chờ khớp' if c['status'] == 'PENDING' else 'đang chạy'}, "
            f"SL <b>{c['sl']:,.1f}</b>, TP <b>{c['tp']:,.1f}</b>.") if live else 'Hiện không có lệnh vàng nào.'
    return f"⚠️ <b>TIN LỚN: {o['event']}</b>\n\n" + '\n'.join('• ' + w for w in o['why']) + '\n\n' + tail


def stats(ai):
    return sw.stats([c for c in ai['cycles'] if c['status'] == 'CLOSED'])


def update(c, o, bars):
    """AI sua lenh dang song -> tin nhan."""
    b, d, say = bars[-1], c['dir'], []
    if 'legs' in o and not o.get('close'):              # chinh vung vao cua lenh CHUA khop, giu nguyen lenh
        if c['status'] != 'PENDING':
            raise ValueError('lenh da khop, khong doi duoc cac lan vao')
        n = build({'action': 'BUY' if d > 0 else 'SELL', 'tp': c['tp'], 'valid_until': datetime.fromtimestamp(c['valid_until']).astimezone().isoformat(), 'hold_hours': c['hold'],
                   'change_mind': c['change_mind'], **{k: v for k, v in o.items() if k not in ('action', 'target')}, 'id': c['id']}, b['c'], _ts(o['decided_at']))
        arm(n, bars)
        for x in n['legs']:                             # vung cu da cham roi thi giu dau da cham
            old = next((y for y in c['legs'] if y['kind'] == x['kind'] == 'turn' and y['touch'] == x['touch'] and y.get('armed')), None)
            if old:
                x.setdefault('armed', old['armed'])
        c.update({k: n[k] for k in ('legs', 'sl', 'tp', 'risk', 'valid_until', 'hold', 'cancel_below', 'cancel_above', 'why', 'change_mind', 'created_at', 'slack')}, next=[], last_t=None)
        return '✏️ <b>Chỉnh vùng vào, vẫn giữ lệnh</b>\n' + open_message(c)
    if o.get('close'):
        if c['status'] == 'OPEN':
            _close(c, b['c'], b['t'], 'AI')
        else:
            c.update(status='CANCELLED', outcome='AI', closed_at=b['t'])
        return None
    if o.get('drop_adds') and len(c['fills']) < len(c['legs']) and c['fills']:
        c['legs'] = c['legs'][:len(c['fills'])]; say.append('bỏ các lần nhồi còn lại')
    if 'sl' in o:
        if d * (o['sl'] - c['sl']) < 0 or d * (b['c'] - o['sl']) <= 0:
            raise ValueError('SL moi bi noi rong hoac sai phia')
        c['sl'] = o['sl']; say.append(f"SL tất cả về <b>{o['sl']:,.1f}</b>")
    if 'tp' in o:
        if d * (o['tp'] - b['c']) <= 0:
            raise ValueError('TP moi sai phia')
        c['tp'] = o['tp']; say.append(f"TP về <b>{o['tp']:,.1f}</b>")
    if not say:
        raise ValueError('khong co gi de sua')
    return f"✏️ <b>Sửa lệnh {_side(c)[1]} vàng (mô phỏng)</b>: {', '.join(say)}\n" + '\n'.join('• ' + w for w in o['why'])


def step(state, now, fetch, send, order):
    """order = dict doc tu ai_order.json (hoac None). Moi id chi xu ly mot lan."""
    ai = state.setdefault('ai', {'cycles': [], 'outbox': [], 'seen': None})
    done = ai.setdefault('done', [ai['seen']] if ai['seen'] else [])
    cur = ai['cycles'][-1] if ai['cycles'] and ai['cycles'][-1]['status'] in ('PENDING', 'OPEN') else None
    order = ai.get('queued') or order               # lenh AI tren GitHub chua gui duoc -> thu lai truoc
    new = order if order and order.get('id') not in done else None
    if (cur or new) and sw.trading(now):
        bars = [b for b in fetch('5min', 1000) if b['closed']]
        if not bars:
            raise DataQualityError('AI: khong co nen M5')
        out = lambda text: text and ai['outbox'].append({'text': text, 'reply_to': cur and cur.get('message_id')})

        def finish(kind):
            out(close_message(cur, stats(ai)) if kind == 'CLOSE' else cancel_message(cur))
        for kind, x in advance(cur, bars) if cur else []:
            out(fill_message(cur, x)) if kind == 'FILL' else out(part_message(cur, x)) if kind == 'PART' else finish(kind)
        after = next_zone(cur) if cur and cur['status'] == 'CLOSED' and not (new and new['action'] in ('BUY', 'SELL')) else None
        if after:
            ai['cycles'].append(after); cur = after
            out(zone_message(after))
        if cur and cur['status'] in ('CLOSED', 'CANCELLED'):
            cur = None if not ai['outbox'] else cur
        live = cur if cur and cur['status'] in ('PENDING', 'OPEN') else None
        if new and now - bars[-1]['t'] < 1800:
            try:
                ai['note'] = {'at': now, 'action': new['action'], 'why': new['why']}
                if new['action'] == 'ALERT':
                    out(alert_message(new, live))
                    ai['alerts'] = (ai.get('alerts', []) + [{'at': now, 'id': new['id'], 'event': new['event']}])[-10:]
                elif new['action'] == 'UPDATE':
                    if not live or new.get('target') != live['id']:
                        raise ValueError('lenh can sua khong con song')
                    out(update(live, new, bars))
                    if live['status'] in ('CLOSED', 'CANCELLED'):
                        finish('CLOSE' if live['status'] == 'CLOSED' else 'CANCEL')
                elif new['action'] != 'WAIT':
                    if live:
                        raise ValueError('dang co lenh song, phai UPDATE dong truoc')
                    c = build(new, bars[-1]['c'], now)
                    arm(c, bars)
                    r = send(open_message(c), None)
                    if not r.get('ok'):
                        return                              # chua ghi lenh; lan chay sau thu lai
                    c['message_id'] = (r.get('result') or {}).get('message_id')
                    ai['cycles'].append(c)
                ai['error'] = None
            except (KeyError, ValueError, TypeError) as e:
                ai['error'] = f'{type(e).__name__}: {e}'
                print('[AI] tu choi quyet dinh:', ai['error'])
            ai['seen'], ai['queued'] = new['id'], None
            ai['done'] = (done + [new['id']])[-50:]
    while ai['outbox'] and send(ai['outbox'][0]['text'], ai['outbox'][0]['reply_to']).get('ok'):
        ai['outbox'].pop(0)
    ai['stats'] = stats(ai)


def read_order():
    return json.loads(ORDER.read_text(encoding='utf-8')) if ORDER.exists() else None


def tape(h1):
    """Bang gia that de AI doc: D1 40 cay, H4 42 cay, H1 30 cay; [gio VN, mo, cao, thap, dong]."""
    b = [x for x in h1 if x['closed'] and sw.trading(x['t'])]

    def agg(sec):
        g = {}
        for x in b:
            g.setdefault((x['t'] + 7200) // sec, []).append(x)
        return [[sw._vn(v[0]['t']), v[0]['o'], max(x['h'] for x in v), min(x['l'] for x in v), v[-1]['c']] for _, v in sorted(g.items())]
    rnd = lambda rows: [[r[0]] + [round(x, 1) for x in r[1:]] for r in rows]
    return {'d1': rnd(agg(86400)[-40:]), 'h4': rnd(agg(14400)[-42:]), 'h1': rnd(agg(3600)[-30:])}


if __name__ == '__main__':          # python ai_desk.py -> kiem ai_order.json truoc khi day len
    import time
    st, o = json.loads(sw.STATE.read_text(encoding='utf-8')), read_order()
    px = (st.get('tape') or {}).get('h1', [[None] * 4 + [None]])[-1][4] or o.get('ref_price')
    if o['action'] in ('BUY', 'SELL'):
        print(open_message(build(o, px, time.time())))
    if o['action'] == 'ALERT':
        print(alert_message(o, (st['ai']['cycles'] or [None])[-1]))
    if o['action'] == 'UPDATE' and 'legs' in o:         # thu tren ban sao, khong ghi
        print(update(json.loads(json.dumps(st['ai']['cycles'][-1])), o, [{'t': time.time() - 300, 'o': px, 'h': px, 'l': px, 'c': px}]))
    print('HOP LE', o['id'], o['action'], 'gia tham chieu', px)
