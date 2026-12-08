#!/usr/bin/env python3
"""XAUUSD bot: kiểm tra vùng chờ, vùng cuối sóng, mức vô hiệu theo plan.json và báo Telegram.

Chạy trên GitHub Actions theo lịch. Không đặt lệnh, không đụng tài khoản giao dịch.
Chỉ gửi tin khi có tín hiệu; không có thì chỉ in "Không có tín hiệu".

Biến môi trường (GitHub Secrets):
  TWELVEDATA_API_KEY, TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID
Dùng khi chạy thử:
  DRY_RUN=1       in tin nhắn ra màn hình thay vì gửi Telegram
  FIXTURE_DIR=... đọc nến từ <dir>/5min.json, 15min.json, 1day.json thay vì gọi API
  NOW_VN="2026-12-07 09:30"  giả lập giờ Việt Nam
"""
import html
import json
import os
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

VN = timezone(timedelta(hours=7))
ROOT = os.path.dirname(os.path.abspath(__file__))
PLAN = os.path.join(ROOT, 'plan.json')
STATE = os.path.join(ROOT, 'state.json')

SL_BUF = 3.0          # SL cách đáy c / đỉnh c bao nhiêu giá
REPEAT_HOURS = 2      # chống báo lặp: cùng loại + vùng + trạng thái (cả số bước) trong 2 giờ thì không báo lại
PLAN_MAX_AGE_H = 26   # kế hoạch cũ hơn thế thì không kiểm tra, báo nhắc 1 lần
LOOK = 48             # số nến 5m gần nhất để tìm sóng điều chỉnh (4 giờ)
PLAN_SEND_AT = (7, 0)   # gửi tin kế hoạch trong ngày từ giờ này (VN); plan về muộn hơn hoặc đổi trong ngày thì gửi khi plan về
FOOT = 'Phân tích tham khảo, không phải khuyến nghị đầu tư.'


# ---------- thời gian ----------
def now_vn():
    s = os.environ.get('NOW_VN')
    if s:
        return datetime.strptime(s, '%Y-%m-%d %H:%M').replace(tzinfo=VN)
    return datetime.now(VN)


def in_hours(t):
    if t.weekday() >= 5:
        return False
    m = t.hour * 60 + t.minute
    return 6 * 60 + 45 <= m <= 23 * 60


def parse_vn(s):
    """Nhận cả "07/12/2026 08:35 ..." và "2026-12-07 08:35"."""
    for fmt_ in ('%d/%m/%Y %H:%M', '%Y-%m-%d %H:%M'):
        try:
            return datetime.strptime(s.strip()[:16], fmt_).replace(tzinfo=VN)
        except ValueError:
            pass
    raise ValueError(f'updated không đúng định dạng: {s!r}')


def bar_time(b):
    return datetime.strptime(b['t'][:16], '%Y-%m-%d %H:%M').replace(tzinfo=VN)


# ---------- dữ liệu ----------
def fetch(interval, size):
    fx = os.environ.get('FIXTURE_DIR')
    if fx:
        with open(os.path.join(fx, f'{interval}.json'), encoding='utf8') as f:
            bars = json.load(f)
    else:
        q = urllib.parse.urlencode({
            'symbol': 'XAU/USD', 'interval': interval, 'outputsize': size,
            'timezone': 'Asia/Ho_Chi_Minh', 'apikey': os.environ['TWELVEDATA_API_KEY']})
        with urllib.request.urlopen('https://api.twelvedata.com/time_series?' + q, timeout=20) as r:
            d = json.load(r)
        if d.get('status') != 'ok':
            raise RuntimeError(d.get('message', 'Twelve Data lỗi'))
        bars = [{'t': v['datetime'], 'o': float(v['open']), 'h': float(v['high']),
                 'l': float(v['low']), 'c': float(v['close'])} for v in d['values']]
    bars.sort(key=lambda b: b['t'])
    return bars


def closed(bars, minutes, now):
    """Bỏ nến đang chạy (chưa đóng cửa)."""
    if bars and bar_time(bars[-1]) + timedelta(minutes=minutes) > now:
        return bars[:-1]
    return bars


# ---------- chỉ báo ----------
def ema(xs, n):
    k = 2 / (n + 1)
    out = []
    for x in xs:
        out.append(x if not out else x * k + out[-1] * (1 - k))
    return out


def macd(closes):
    m = [a - b for a, b in zip(ema(closes, 12), ema(closes, 26))]
    return m, ema(m, 9)


def pivots(bars, k=2):
    hi, lo = [], []
    for i in range(k, len(bars) - k):
        w = bars[i - k:i + k + 1]
        if bars[i]['h'] == max(b['h'] for b in w):
            hi.append(i)
        if bars[i]['l'] == min(b['l'] for b in w):
            lo.append(i)
    return hi, lo


def macd_state(bars, tf):
    m, s = macd([b['c'] for b in bars])
    above = m[-1] > s[-1]
    cross = (m[-2] > s[-2]) != above or (m[-3] > s[-3]) != above
    txt = f'MACD {tf} {"trên" if above else "dưới"} tín hiệu'
    if cross:
        txt += f' (vừa cắt {"lên" if above else "xuống"})'
    return txt


def divergence(bars, top):
    """top=True: phân kỳ giảm ở đỉnh (giá đỉnh cao hơn, MACD thấp hơn). False: phân kỳ tăng ở đáy."""
    m, _ = macd([b['c'] for b in bars])
    ph, pl = pivots(bars)
    idx = [i for i in (ph if top else pl) if i >= len(bars) - 60]
    if len(idx) < 2:
        return False
    i1, i2 = idx[-2], idx[-1]
    if top:
        return bars[i2]['h'] > bars[i1]['h'] and m[i2] < m[i1]
    return bars[i2]['l'] < bars[i1]['l'] and m[i2] > m[i1]


# ---------- 3 bước tín hiệu ----------
def mirror(bars):
    return [{'t': b['t'], 'o': -b['o'], 'h': -b['l'], 'l': -b['h'], 'c': -b['c']} for b in bars]


BUYW = {'reach': 'giá chưa xuống tới vùng', 'past': 'đã thủng vùng', 'c': 'đáy c', 'b': 'đỉnh b',
        'move': 'nhịp tăng', 'hl': 'đáy cao hơn', 'lead': 'đỉnh tiên phong', 'x': 'vượt', 'xl': 'vượt lại'}
SELLW = {'reach': 'giá chưa lên tới vùng', 'past': 'đã vượt vùng', 'c': 'đỉnh c', 'b': 'đáy b',
         'move': 'nhịp giảm', 'hl': 'đỉnh thấp hơn', 'lead': 'đáy tiên phong', 'x': 'thủng', 'xl': 'thủng lại'}


def steps_buy(bars, lo, hi, near, sg=1):
    """Kiểm tra 3 bước cho lệnh Buy trên nến 5m đã đóng.
    Sell: truyền mirror(bars), vùng đảo dấu và sg=-1 (chỉ để viết chữ/số cho đúng chiều)."""
    W = BUYW if sg == 1 else SELLW
    f = lambda x: fmt(sg * x)
    n = len(bars)
    start = max(0, n - LOOK)
    m, s = macd([b['c'] for b in bars])
    ph, pl = pivots(bars)
    ic = min(range(start, n), key=lambda i: bars[i]['l'])
    c = bars[ic]['l']
    r = {'step': 0, 'c': c, 'ic': ic}
    if c > hi + near:
        r['need'] = W['reach']
        return r
    if c < lo - near:
        r['need'] = f"{W['c']} {f(c)} {W['past']}, chờ vùng khác"
        return r
    # Bước 1: trước c có đỉnh đầu > đỉnh b, đáy a > c (đủ a-b-c)
    hs = [i for i in ph if start - 24 <= i < ic]
    ls = [i for i in pl if start - 24 <= i < ic]
    ib = None
    for j in reversed(hs):
        la = [i for i in ls if i < j and bars[i]['l'] > c]
        if la and any(i < la[-1] and bars[i]['h'] > bars[j]['h'] for i in hs):
            ib = j
            r['ia'] = la[-1]
            break
    if ib is None:
        r['need'] = 'sóng điều chỉnh đủ a-b-c'
        return r
    if ic > n - 3:
        r['need'] = f"{W['c']} {f(c)} được xác nhận"
        return r
    b = bars[ib]['h']
    r.update(step=1, b=b, ib=ib)
    # Bước 2: sóng tiên phong phá b, MACD 5m đã cắt theo chiều lệnh sau c
    brk = next((i for i in range(ic + 1, n) if bars[i]['h'] > b), None)
    if brk is None or not any(m[i] > s[i] for i in range(ic, n)):
        r['need'] = f"{W['move']} 5 sóng nhỏ {W['x']} {W['b']} {f(b)}"
        return r
    hl = next((i for i in pl if i > brk and bars[i]['l'] > c), None)
    it = max(range(ic + 1, hl if hl is not None else n), key=lambda i: bars[i]['h'])
    top = bars[it]['h']
    r.update(step=2, top=top, it=it)
    if hl is None:
        r['need'] = f"hồi tạo {W['hl']} {f(c)} rồi {W['x']} {f(top)}"
        return r
    # Bước 3: c cao hơn, nến xác nhận đóng qua đỉnh tiên phong, MACD 5m theo chiều lệnh
    r['hl'], r['ihl'] = bars[hl]['l'], hl
    for i in range(hl + 1, n):
        bb, pv = bars[i], bars[i - 1]
        if bb['c'] <= top:
            continue
        body, rng = bb['c'] - bb['o'], (bb['h'] - bb['l']) or 1e-9
        engulf = pv['c'] < pv['o'] and bb['c'] >= pv['o'] and bb['o'] <= pv['c']
        if body > 0 and (body >= 0.5 * rng or engulf) and m[i] > s[i]:
            r.update(step=3, entry=bb['c'], sl=c - SL_BUF, at=bb['t'], age=n - 1 - i, ient=i)
            return r
    r['need'] = f"{W['xl']} {W['lead']} {f(top)} với nến xác nhận"
    return r


# ---------- vùng sóng C ----------
C_TP = (0.618, 1.0)   # TP1 và TP cuối của sóng C = cuối B + hệ số × độ dài A (C = A)


def c_info(z):
    """Vùng "wave": "C": trả (gốc A, độ dài A); không phải hoặc thiếu/sai chiều thì None.
    Sóng A cùng chiều sóng C: Buy C thì A tăng (gốc < cuối), Sell C thì A giảm."""
    if str(z.get('wave', '')).upper() != 'C':
        return None
    try:
        a_s, a_e = float(z['a_start']), float(z['a_end'])
    except (KeyError, TypeError, ValueError):
        return None
    sg = 1 if z['side'].upper() == 'BUY' else -1
    if (a_e - a_s) * sg <= 0:
        return None
    return a_s, abs(a_e - a_s)


def c_dead(z, m15, since):
    """Từ lúc có plan, nến 15m đã đóng qua gốc sóng A (sóng B vượt gốc A) thì bỏ vùng."""
    ci = c_info(z)
    if not ci:
        return False
    sg = 1 if z['side'].upper() == 'BUY' else -1
    return any((b['c'] - ci[0]) * sg < 0 for b in m15 if bar_time(b) >= since)


def c_tps(z, r):
    """TP cho tín hiệu vùng sóng C: TP của plan + đích 0.618A, 1.0A tính từ cuối B (= r['c']),
    chỉ giữ mức phía trước điểm vào, gần trước xa sau."""
    a_s, a_len = c_info(z)
    sg = 1 if z['side'].upper() == 'BUY' else -1
    tps = list(z.get('tp', [])) + [r['c'] + sg * k * a_len for k in C_TP]
    tps = {round(x, 1) for x in tps if (x - r['entry']) * sg > 0}
    return sorted(tps, key=lambda x: (x - r['entry']) * sg)


def steps(bars, zone, near):
    if zone['side'].upper() == 'BUY':
        return steps_buy(bars, zone['lo'], zone['hi'], near)
    r = steps_buy(mirror(bars), -zone['hi'], -zone['lo'], near, sg=-1)
    for k in ('c', 'b', 'top', 'hl', 'entry', 'sl'):
        if k in r:
            r[k] = -r[k]
    return r


# ---------- trạng thái / chống lặp ----------
def load(path, default):
    try:
        with open(path, encoding='utf8') as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def repeated(state, typ, zone, st, price, now, hours=REPEAT_HOURS):
    for a in state.get('history', []):
        if a['type'] == typ and a['zone'] == zone and a.get('state') == st:
            age = now - datetime.fromisoformat(a['iso'])
            if age < timedelta(hours=hours):
                return True
    return False


def remember(st, now, **kw):
    kw['iso'] = now.isoformat()
    kw['time'] = now.strftime('%H:%M %d/%m')
    hist = [x for x in st.get('history', [])
            if now - datetime.fromisoformat(x['iso']) < timedelta(hours=24)]
    hist.append(kw)
    st['history'] = hist
    st['last_alert'] = kw


# ---------- gửi tin ----------
def send(lines, photo=None):
    """Gửi tin; có ảnh thì chữ làm chú thích. Chữ dài hơn giới hạn chú thích của Telegram (1024)
    thì ảnh mang dòng đầu, toàn bộ chữ gửi tiếp thành tin riêng."""
    text = '\n'.join(lines + [FOOT])
    caption = text if len(text) <= 1000 else lines[0]
    if os.environ.get('DRY_RUN'):
        if photo and caption != text:
            print(f'[ảnh: {photo}] {caption}')
            print(text)
        else:
            print(text + (f'\n[ảnh: {photo}]' if photo else ''))
        return
    api = f"https://api.telegram.org/bot{os.environ['TELEGRAM_BOT_TOKEN']}"
    fields = {'chat_id': os.environ['TELEGRAM_CHAT_ID'], 'parse_mode': 'HTML'}
    if photo:
        try:
            fields['caption'] = caption
            bnd = '----xauusdbot'
            body = b''
            for k, v in fields.items():
                body += f'--{bnd}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
            with open(photo, 'rb') as f:
                body += (f'--{bnd}\r\nContent-Disposition: form-data; name="photo"; filename="chart.png"\r\n'
                         'Content-Type: image/png\r\n\r\n').encode() + f.read() + f'\r\n--{bnd}--\r\n'.encode()
            req = urllib.request.Request(api + '/sendPhoto', body,
                                         {'Content-Type': f'multipart/form-data; boundary={bnd}'})
            urllib.request.urlopen(req, timeout=30).read()
            if caption == text:
                return
            fields.pop('caption', None)
        except Exception as ex:  # ảnh lỗi thì vẫn gửi chữ
            print('Gửi ảnh lỗi:', ex)
            fields.pop('caption', None)
    fields['text'] = text
    urllib.request.urlopen(api + '/sendMessage', urllib.parse.urlencode(fields).encode(), timeout=20).read()


def make_chart(m5, title, zone=None, r=None, rev=None):
    """Vẽ ảnh; thiếu matplotlib hoặc lỗi vẽ thì trả None (vẫn gửi chữ)."""
    try:
        import chart
        m, s = macd([b['c'] for b in m5])
        return chart.draw(m5, m, s, os.path.join(ROOT, 'chart.png'), title, zone=zone, r=r, rev=rev)
    except Exception as ex:
        print('Vẽ ảnh lỗi:', ex)
        return None


def fmt(x):
    return f'{x:.1f}'.rstrip('0').rstrip('.')


def tp_text(tp):
    return ' / '.join(fmt(x) for x in tp) if tp else 'theo kế hoạch'


def strip_tags(s):
    out, inside = [], False
    for ch in s:
        if ch == '<':
            inside = True
        elif ch == '>' and inside:
            inside = False
        elif not inside:
            out.append(ch)
    return ''.join(out)


def plan_lines(plan, t, changed=False):
    """Tin kế hoạch trong ngày: tóm tắt, vùng chờ, vùng cuối sóng, mức vô hiệu.
    changed=True: kế hoạch được lập lại trong ngày (đã gửi bản khác hôm nay)."""
    e = html.escape
    chk = plan.get('check') or {}
    head = '🔄 <b>Kế hoạch XAUUSD ĐÃ THAY ĐỔI' if changed else '📋 <b>Kế hoạch XAUUSD'
    lines = [f'{head} {t:%d/%m}</b> (phân tích lúc {t:%H:%M})']
    if plan.get('sum'):
        lines.append(e(strip_tags(plan['sum'])))
    for z in chk.get('zones', []):
        buy = z['side'].upper() == 'BUY'
        tag = ' · sóng C' if c_info(z) else ''
        lines.append(f'{"🟢" if buy else "🔴"} {e(z["name"])}: {"BUY" if buy else "SELL"} '
                     f'{fmt(z["lo"])}–{fmt(z["hi"])}{tag} | TP {tp_text(z.get("tp"))}')
    for rv in chk.get('reversal', []):
        lines.append(f'⚠️ Cuối sóng: {e(rv["name"])} {fmt(rv["lo"])}–{fmt(rv["hi"])}')
    for iv in chk.get('invalid', []):
        lines.append(f'❌ Vô hiệu: {e(iv.get("y_nghia") or fmt(iv["level"]))}')
    lines.append('Bot chỉ vào lệnh khi đủ 3 bước trong vùng chờ.')
    return lines


def plan_chart(plan, plan_t, bars):
    """Ảnh kế hoạch trên nến 5m; lỗi hoặc thiếu matplotlib thì None (vẫn gửi chữ)."""
    if not bars:
        return None
    try:
        import chart
        chk = plan.get('check') or {}
        zones = [dict(z, _c=bool(c_info(z))) for z in chk.get('zones', [])]
        return chart.draw_plan(bars, os.path.join(ROOT, 'plan.png'),
                               f'XAUUSD 5m · Kế hoạch {plan_t:%d/%m} (phân tích {plan_t:%H:%M})',
                               zones, chk.get('reversal', []), chk.get('invalid', []))
    except Exception as ex:
        print('Vẽ ảnh kế hoạch lỗi:', ex)
        return None


def send_plan(plan, plan_t, state, now, m5=None):
    """Gửi tin kế hoạch (kèm ảnh 5m) 1 lần cho mỗi bản plan, từ PLAN_SEND_AT trở đi."""
    if (now.hour, now.minute) < PLAN_SEND_AT or state.get('plan_sent') == plan.get('updated'):
        return
    prev = state.get('plan_sent')
    try:
        changed = bool(prev) and parse_vn(prev).date() == plan_t.date()
    except ValueError:
        changed = False
    try:
        send(plan_lines(plan, plan_t, changed), plan_chart(plan, plan_t, m5))
    except Exception as ex:  # lỗi Telegram: lần chạy sau thử lại
        print('Gửi kế hoạch lỗi:', ex)
        return
    state['plan_sent'] = plan.get('updated')
    save(state)


# ---------- chương trình chính ----------
def test_connection(now):
    """Chạy tay với test=true: lấy giá thật và gửi 1 tin thử để kiểm tra Twelve Data + Telegram."""
    try:
        m5 = closed(fetch('5min', 150), 5, now)
        m15 = closed(fetch('15min', 150), 15, now)
    except Exception as ex:
        send([f'<b>XAUUSD {now:%H:%M}</b>', f'⚠️ Chạy thử: Twelve Data lỗi ({html.escape(str(ex))}).'])
        return
    send([f'<b>XAUUSD {now:%H:%M} – giá {fmt(m5[-1]["c"])}</b>',
          f'✅ Chạy thử: kết nối Twelve Data + Telegram OK. Nến 5m cuối: {m5[-1]["t"][:16]}.',
          f'{macd_state(m5, "5m")} · {macd_state(m15, "15m")}'],
         make_chart(m5, 'XAUUSD 5m · ảnh mẫu (chạy thử)'))


def run():
    now = now_vn()
    if os.environ.get('TEST') == 'true':
        test_connection(now)
        return
    if not in_hours(now) and not os.environ.get('FORCE'):
        print('Ngoài giờ kiểm tra')
        return
    plan = load(PLAN, {})
    chk = plan.get('check') or {}
    state = load(STATE, {})
    e = html.escape
    head = None

    # Kế hoạch cũ: không kiểm tra theo vùng cũ, nhắc 1 lần mỗi 12 giờ
    try:
        plan_t = parse_vn(plan['updated'])
        age_h = (now - plan_t).total_seconds() / 3600
    except (KeyError, ValueError):
        age_h = 999
    if age_h > PLAN_MAX_AGE_H:
        if not repeated(state, 'P', 'plan', '', 0, now, hours=12):
            send([f'<b>XAUUSD {now:%H:%M}</b>',
                  f'⚠️ Kế hoạch chưa cập nhật (lần cuối: {e(plan.get("updated", "không rõ"))}). '
                  'Bot tạm dừng kiểm tra vùng. Nhắn Claude "Phân tích" để lập kế hoạch mới.'])
            remember(state, now, type='P', zone='plan', state='', price=0)
            save(state)
        print('Kế hoạch cũ, không kiểm tra')
        return

    try:
        m5 = closed(fetch('5min', 150), 5, now)
        m15 = closed(fetch('15min', 150), 15, now)
    except Exception as ex:  # lỗi API: không bịa số; tin kế hoạch vẫn gửi, không kèm ảnh
        print('Lỗi dữ liệu:', ex)
        send_plan(plan, plan_t, state, now)
        return
    send_plan(plan, plan_t, state, now, m5)
    price = m5[-1]['c']
    near = float(chk.get('near', 5))
    head = f'<b>XAUUSD {now:%H:%M} – giá {fmt(price)}</b>'
    lines = []
    pic = {}  # thông tin để vẽ ảnh: vùng chờ, kết quả 3 bước, vùng cuối sóng

    # C) lệnh đã báo chạm SL / TP
    op = state.get('open')
    if op:
        since = [b for b in m5 if bar_time(b) > datetime.fromisoformat(op['iso'])]
        buy = op['side'] == 'BUY'
        for b in since:
            if (b['l'] <= op['sl']) if buy else (b['h'] >= op['sl']):
                lines.append(f'❌ Lệnh {op["side"]} {fmt(op["entry"])} đã chạm SL {fmt(op["sl"])}.')
                break
            if op.get('tp') and ((b['h'] >= op['tp'][0]) if buy else (b['l'] <= op['tp'][0])):
                lines.append(f'✅ Lệnh {op["side"]} {fmt(op["entry"])} đã chạm TP1 {fmt(op["tp"][0])}: '
                             'chốt bớt, dời SL về hòa vốn.')
                break
        if lines:
            remember(state, now, type='C', zone=op['zone'], state='', price=price)
            state['open'] = None

    # B) chạm mức vô hiệu (nến 15m đóng cửa vượt qua)
    invalid_hit = None
    for iv in chk.get('invalid', []):
        lvl, d = iv['level'], iv['dir']
        if d == 'above_daily_close':
            if price < lvl - 20:
                continue
            try:
                d1 = closed(fetch('1day', 3), 24 * 60, now)
            except Exception as ex:
                print('Lỗi dữ liệu ngày:', ex)
                continue
            hit = d1 and d1[-1]['c'] > lvl
        elif d == 'below':
            hit = any(b['c'] < lvl for b in m15[-2:])
        else:
            hit = any(b['c'] > lvl for b in m15[-2:])
        if hit and not repeated(state, 'B', str(lvl), '❌', price, now, hours=12):
            invalid_hit = iv
            lines.append(f'❌ Kịch bản sai: {e(iv["y_nghia"])}')
            lines.append('Nhắn Claude "Phân tích" để đếm sóng lại và lập kế hoạch mới.')
            remember(state, now, type='B', zone=str(lvl), state='❌', price=price)
            state['open'] = None
            break

    if not invalid_hit:
        # E) gần điểm cuối sóng / vùng đảo chiều
        for rv in chk.get('reversal', []):
            if rv['lo'] - near <= price <= rv['hi'] + near:
                top = price >= (rv['lo'] + rv['hi']) / 2 or price > m5[-13]['c']
                dv = [tf for tf, bs in (('5m', m5), ('15m', m15)) if divergence(bs, top)]
                if not repeated(state, 'E', rv['name'], '⚠️', price, now):
                    dtxt = f'MACD {"/".join(dv)} đã phân kỳ' if dv else 'MACD 5m/15m chưa phân kỳ'
                    lines.append(f'⚠️ Cuối sóng/đảo chiều: {e(rv["name"])} {fmt(rv["lo"])}–{fmt(rv["hi"])}. '
                                 f'{e(rv["canh_bao"])} {dtxt}.')
                    remember(state, now, type='E', zone=rv['name'], state='⚠️', price=price)
                    pic['rev'] = rv
                break

        # A) vào / gần vùng chờ: kiểm tra 3 bước
        recent = m5[-LOOK:]
        lo_rec, hi_rec = min(b['l'] for b in recent), max(b['h'] for b in recent)
        for z in chk.get('zones', []):
            ci = c_info(z)
            if ci and c_dead(z, m15, plan_t):
                if not repeated(state, 'B', z['name'], '❌', price, now, hours=12):
                    buy = z['side'].upper() == 'BUY'
                    lines.append(f'❌ Vùng sóng C {e(z["name"])}: nến 15m đóng {"dưới" if buy else "trên"} '
                                 f'gốc sóng A {fmt(ci[0])}. Sóng B chưa xong hoặc đếm sai, bỏ vùng này.')
                    remember(state, now, type='B', zone=z['name'], state='❌', price=price)
                continue
            # vùng đang "sống": giá hiện tại gần vùng, hoặc trong 4 giờ qua giá đã chạm vùng
            touched = (lo_rec <= z['hi'] + near) if z['side'].upper() == 'BUY' else (hi_rec >= z['lo'] - near)
            if not (z['lo'] - near <= price <= z['hi'] + near) and not touched:
                continue
            r = steps(m5, z, near)
            if r['step'] == 0 and not (z['lo'] - near <= price <= z['hi'] + near):
                continue  # đã rời vùng mà chưa có bước nào: không báo
            st = '🟢' if r['step'] == 3 else '🟡'
            if st == '🟢' and r.get('age', 0) > 6:
                st = '🟡'  # tín hiệu đã qua lâu, không báo vào lệnh muộn
                r['need'] = 'tín hiệu đã chạy qua hơn 30 phút, không đuổi theo'
            if repeated(state, 'A', z['name'], f"{st}{r['step']}", price, now):
                break
            side = ('Buy' if z['side'].upper() == 'BUY' else 'Sell') + (' sóng C' if ci else '')
            if st == '🟢':
                tps = c_tps(z, r) if ci else z.get('tp', [])
                lines.append(f'🟢 Tín hiệu {side}: {e(z["name"])} {fmt(z["lo"])}–{fmt(z["hi"])}')
                lines.append(f'Đủ 3 bước | Vào {fmt(r["entry"])} SL {fmt(r["sl"])} TP {tp_text(tps)}'
                             + (f' (C = A: {fmt(r["c"] + (1 if z["side"].upper() == "BUY" else -1) * ci[1])})'
                                if ci else ''))
                state['open'] = {'side': z['side'].upper(), 'zone': z['name'], 'entry': r['entry'],
                                 'sl': r['sl'], 'tp': tps, 'iso': now.isoformat()}
            else:
                done = {0: 'chưa có bước nào', 1: 'bước 1 đã có', 2: 'bước 1–2 đã có',
                        3: 'đủ 3 bước'}[r['step']]  # 3: tín hiệu đã cũ, hạ xuống 🟡
                lines.append(f'🟡 Giá vào vùng chờ {side} – CHƯA vào lệnh: {e(z["name"])} '
                             f'{fmt(z["lo"])}–{fmt(z["hi"])}')
                lines.append(f'Tín hiệu: {done} / còn chờ {r["need"]} | {macd_state(m5, "5m")}')
            if r['step'] >= 1:  # sắp có / đã có tín hiệu: gửi kèm ảnh
                pic.update(zone=z, r=r, title=f"XAUUSD 5m · {z['name']} · "
                           + ('ĐỦ 3 BƯỚC' if st == '🟢' else f"đã có {r['step']}/3 bước"))
            remember(state, now, type='A', zone=z['name'], state=f"{st}{r['step']}", price=price,
                     entry=r.get('entry'), sl=r.get('sl'))
            break

    if not lines:
        print('Không có tín hiệu')
        save(state)
        return
    photo = None
    if pic:
        title = pic.get('title') or f"XAUUSD 5m · Cuối sóng: {pic['rev']['name']}"
        photo = make_chart(m5, title, zone=pic.get('zone'), r=pic.get('r'), rev=pic.get('rev'))
    send([head] + lines[:3], photo)
    save(state)


def save(state):
    with open(STATE, 'w', encoding='utf8') as f:
        json.dump(state, f, ensure_ascii=False, indent=1)


if __name__ == '__main__':
    for k in ('TWELVEDATA_API_KEY', 'TELEGRAM_BOT_TOKEN', 'TELEGRAM_CHAT_ID'):
        if not os.environ.get(k) and not (os.environ.get('DRY_RUN') or os.environ.get('FIXTURE_DIR')):
            sys.exit(f'Thiếu secret {k}')
    run()
