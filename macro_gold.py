"""Bang vi mo cho lenh swing vang: USD, lai suat thuc, dau, kho dau My, rui ro dia chinh tri.

CHI la boi canh + canh bao + nhan de do ve sau. KHONG doi huong/diem vao: workshop/hyp41_macro_drivers.py
cho thay cac yeu to nay giai thich duoc vang cung luc, nhung chua du bao duoc 1-3 ngay toi (ca 5 gia thuyet truot).
Moi nguon loi rieng -> bo dong do, khong chan lenh.
"""
import io
import math
from datetime import datetime, timedelta, timezone

import pandas as pd
import requests

EIA = 'https://www.eia.gov/dnav/pet/hist_xls/{}w.xls'
FRED = 'https://fred.stlouisfed.org/graph/fredgraph.csv?id={}&cosd={}'
TIC = 'https://ticdata.treasury.gov/resource-center/data-chart-center/tic/Documents/slt_table3.txt'
TIC_ROWS = {'China, Mainland': 'cn', 'Japan': 'jp', 'Grand Total': 'all'}
GPR = 'https://www.matteoiacoviello.com/gpr_files/data_gpr_daily_recent.xls'
SHOCK = {'BZ=F': ('Dầu Brent', 4.0), 'DX-Y.NYB': ('Chỉ số USD', .7)}     # % so voi phien truoc


def _get(url):
    r = requests.get(url, timeout=30)
    r.raise_for_status()
    return r.content


def _yahoo():
    import yfinance as yf
    return yf.download(['DX-Y.NYB', 'BZ=F', 'GLD', '^VIX'], period='6mo', progress=False, auto_adjust=False)['Close']


def _fred(code):
    since = (datetime.now(timezone.utc) - timedelta(days=60)).strftime('%Y-%m-%d')
    s = pd.read_csv(io.BytesIO(_get(FRED.format(code, since))), index_col=0, parse_dates=True).iloc[:, 0]
    return pd.to_numeric(s, errors='coerce').dropna()


def _tic():
    """Mua (+)/ban (-) rong trai phieu My cua nuoc ngoai, ty USD, thang moi nhat. Da tach khoi thay doi do gia."""
    out = {}
    for row in _get(TIC).decode('utf-8', 'replace').splitlines():
        c = row.split('\t')
        k = TIC_ROWS.get(c[0].strip())
        if k and len(c) > 4 and c[2] > out.get('month', '') or k and len(c) > 4 and c[2] == out.get('month'):
            if c[2] != out.get('month'):
                out = {'month': c[2]}
            out[k] = float(c[4]) / 1000
    return out


def _eia(code):
    x = pd.read_excel(io.BytesIO(_get(EIA.format(code))), sheet_name='Data 1', skiprows=2)
    return pd.Series(x.iloc[:, 1].values, pd.to_datetime(x.iloc[:, 0])).dropna() / 1000      # trieu thung


def _gpr():
    x = pd.read_excel(io.BytesIO(_get(GPR)))
    return pd.Series(x['GPRD'].values, pd.to_datetime(x['date'])).dropna().rolling(7).mean().dropna()


def summarize(px=None, ry=None, spr=None, com=None, gpr=None, y2=None, y10=None, tp=None, tic=None):
    """Chuoi so lieu -> dict gon (ghi vao state). Thieu chuoi nao thi thieu khoa do."""
    m = {}
    if px is not None:
        usd, oil = px['DX-Y.NYB'].dropna(), px['BZ=F'].dropna()
        m['usd'], m['usd_5d'] = float(usd.iloc[-1]), float(100 * (usd.iloc[-1] / usd.iloc[-6] - 1))
        m['oil'], m['oil_5d'] = float(oil.iloc[-1]), float(100 * (oil.iloc[-1] / oil.iloc[-6] - 1))
        if len(usd) > 20:
            m['usd_20d'], m['usd_day'] = float(100 * (usd.iloc[-1] / usd.iloc[-21] - 1)), str(usd.index[-1].date())
        vix = px['^VIX'].dropna() if '^VIX' in px else []
        if len(vix):
            m['vix'], m['vix_day'] = float(vix.iloc[-1]), str(vix.index[-1].date())
        r = px[['GLD', 'BZ=F']].dropna().pct_change(3).tail(60)
        m['oil_corr'] = float(r['GLD'].corr(r['BZ=F']))
    if ry is not None:
        m['ry'], m['ry_5d_bp'] = float(ry.iloc[-1]), float(100 * (ry.iloc[-1] - ry.iloc[-6]))
    for k, s in (('y2', y2), ('y10', y10), ('tp', tp)):
        if s is not None:
            m[k], m[k + '_20d_bp'] = float(s.iloc[-1]), float(100 * (s.iloc[-1] - s.iloc[-21]))
    if tic:
        m['tic'] = {k: v for k, v in tic.items() if k == 'month' or math.isfinite(v)}
    if spr is not None:
        m['spr'], m['spr_4w'], m['spr_date'] = float(spr.iloc[-1]), float(spr.iloc[-1] - spr.iloc[-5]), str(spr.index[-1].date())
    if com is not None:
        m['com'], m['com_4w'] = float(com.iloc[-1]), float(com.iloc[-1] - com.iloc[-5])
    if gpr is not None:
        y = gpr.tail(365)
        m['gpr_pct'], m['gpr_date'] = float(100 * (y <= y.iloc[-1]).mean()), str(y.index[-1].date())
    if 'usd_5d' in m and 'ry_5d_bp' in m:
        # Nhich duoi nguong nay coi nhu dung yen
        u = 0 if abs(m['usd_5d']) < .2 else 1 if m['usd_5d'] > 0 else -1
        y = 0 if abs(m['ry_5d_bp']) < 3 else 1 if m['ry_5d_bp'] > 0 else -1
        m['bias'] = -u if u == y else 0
    return {k: v for k, v in m.items() if not isinstance(v, float) or math.isfinite(v)}   # NaN khong ghi duoc JSON


def load():
    parts, errors = {}, []
    for name, f in (('px', _yahoo), ('ry', lambda: _fred('DFII10')), ('y2', lambda: _fred('DGS2')),
                    ('y10', lambda: _fred('DGS10')), ('tp', lambda: _fred('THREEFYTP10')), ('tic', _tic), ('spr', lambda: _eia('WCSSTUS1')),
                    ('com', lambda: _eia('WCESTUS1')), ('gpr', _gpr)):
        try:
            v = f()
            summarize(**{name: v})                  # chuoi ngan/hong -> loai ngay nguon do
            parts[name] = v
        except Exception as e:                      # noqa: BLE001 - moi nguon hong rieng
            errors.append(name)
            print(f'[MACRO] {name} loi: {type(e).__name__}')
    m = summarize(**parts)
    m['errors'] = errors
    return m


def _date(s):
    return f'{s[8:10]}/{s[5:7]}'


def lines(m):
    out = []
    if 'usd' in m:
        more = f", {m['usd_20d']:+.1f}% / 20 phiên" if 'usd_20d' in m else ''
        out.append(f"• USD {m['usd']:.1f} ({m['usd_5d']:+.1f}% / 5 phiên{more})")
    if 'vix' in m:
        out.append(f"• VIX {m['vix']:.1f}: {'thị trường hoảng loạn, bot đứng ngoài' if m['vix'] > 30 else 'chưa hoảng loạn'}")
    if 'ry' in m:
        out.append(f"• Lãi suất thực Mỹ 10 năm {m['ry']:.2f}% ({m['ry_5d_bp']:+.0f} điểm cơ bản / 5 phiên)")
    if 'y2' in m and 'y10' in m:
        out.append(f"• Lợi suất Mỹ 2 năm {m['y2']:.2f}% ({m['y2_20d_bp']:+.0f} điểm / 20 phiên), 10 năm {m['y10']:.2f}% ({m['y10_20d_bp']:+.0f})")
    if 'tp' in m:
        out.append(f"• Phần bù rủi ro nợ dài hạn {m['tp']:.2f}% ({m['tp_20d_bp']:+.0f} điểm / 20 phiên)")
    t = m.get('tic') or {}
    if all(k in t for k in TIC_ROWS.values()):
        out.append(f"• Mua bán ròng trái phiếu Mỹ tháng {t['month'][5:]}/{t['month'][:4]} (tỷ USD): "
                   f"nước ngoài {t['all']:+.0f}, Trung Quốc {t['cn']:+.0f}, Nhật {t['jp']:+.0f}")
    if 'oil' in m:
        c = m.get('oil_corr', 0)
        rel = 'dầu và vàng gần đây ngược chiều' if c < -.2 else 'dầu và vàng gần đây cùng chiều' if c > .2 else 'gần đây ít liên quan tới vàng'
        out.append(f"• Brent {m['oil']:.1f} USD ({m['oil_5d']:+.1f}% / 5 phiên), {rel}")
    if 'spr' in m:
        w = m['spr_4w']
        act = 'đang xả kho' if w < -2 else 'đang mua lại' if w > 2 else 'gần như đứng yên'
        out.append(f"• Kho dầu chiến lược Mỹ {m['spr']:.0f} triệu thùng ({w:+.1f} / 4 tuần): {act}, số đến {_date(m['spr_date'])}")
    if 'com' in m:
        out.append(f"• Kho dầu thương mại Mỹ {m['com']:.0f} triệu thùng ({m['com_4w']:+.1f} / 4 tuần)")
    if 'gpr_pct' in m:
        p = m['gpr_pct']
        out.append(f"• Tin chiến sự, địa chính trị: {'rất căng' if p >= 90 else 'căng hơn thường lệ' if p >= 70 else 'mức thường trong năm qua' if p >= 30 else 'dịu'} (số đến {_date(m['gpr_date'])})")
    return out


def bias_text(m, d=None):
    b = m.get('bias')
    if b is None:
        return 'Chưa đủ số liệu để đánh giá USD và lãi suất.'
    s = {1: 'USD và lãi suất thực cùng giảm: nền có lợi cho vàng', -1: 'USD và lãi suất thực cùng tăng: nền bất lợi cho vàng',
         0: 'USD và lãi suất thực chưa cùng chiều: nền chưa rõ'}[b]
    return s + ('' if not d or not b else ', THUẬN với lệnh này' if b == d else ', NGƯỢC với lệnh này') + '.'


def block(m, d=None):
    ls = lines(m or {})
    return '🌍 <b>Bối cảnh vĩ mô</b>\n' + ('\n'.join(ls) + '\n' + bias_text(m, d) if ls else 'Lần này chưa lấy được số liệu.')


def shocks(px):
    """-> {ma: %} bien dong vuot nguong so voi phien truoc."""
    out = {}
    for k, (_, lim) in SHOCK.items():
        s = px[k].dropna()
        ch = float(100 * (s.iloc[-1] / s.iloc[-2] - 1))
        if abs(ch) >= lim:
            out[k] = {'pct': ch, 'day': str(s.index[-1].date())}
    return out


def shock_message(k, pct, d):
    name = SHOCK[k][0]
    side = 'BUY' if d > 0 else 'SELL'
    note = ('USD thường đi ngược vàng.' if k == 'DX-Y.NYB' else
            'Dầu tác động hai chiều: tăng do chiến sự có thể kéo lãi suất lên và đè vàng, hoặc kéo tiền vào vàng.')
    return (f"⚠ <b>{name} {pct:+.1f}% trong phiên</b> khi đang có lệnh {side} vàng (mô phỏng).\n{note}\n"
            f"Giữ đúng SL, TP và các mức nhồi đã gửi, đừng vào thêm ngoài kế hoạch.")
