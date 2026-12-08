"""Vẽ biểu đồ 5m gửi kèm tin Telegram: nến, vùng chờ, a-b-c, sóng tiên phong, Vào/SL/TP, MACD."""
import matplotlib

matplotlib.use('Agg')
import matplotlib.pyplot as plt  # noqa: E402

UP, DOWN = '#1a9e6a', '#d64545'
BUYZ, SELLZ, REVZ = '#1a9e6a', '#d64545', '#e0a020'
INK, MUTED = '#222831', '#7d8796'
SHOW = 72  # số nến 5m hiển thị (6 giờ)


def draw(bars, m, s, path, title, zone=None, r=None, rev=None):
    """bars: nến 5m đã đóng; m, s: MACD và đường tín hiệu cùng độ dài.
    zone: vùng chờ trong plan; r: kết quả 3 bước (chỉ số theo bars); rev: vùng cuối sóng."""
    n = len(bars)
    o = max(0, n - SHOW)
    B = bars[o:]
    x = range(len(B))
    fig, (ax, am) = plt.subplots(2, 1, figsize=(9, 6), dpi=110, sharex=True,
                                 gridspec_kw={'height_ratios': [3.2, 1], 'hspace': 0.05})
    for a in (ax, am):
        a.set_facecolor('white')
        a.grid(color='#eceff3', lw=0.6)
        for sp in a.spines.values():
            sp.set_color('#d5dae1')
        a.tick_params(colors=MUTED, labelsize=8)

    # nến
    for i, b in enumerate(B):
        col = UP if b['c'] >= b['o'] else DOWN
        ax.vlines(i, b['l'], b['h'], color=col, lw=0.8)
        ax.add_patch(plt.Rectangle((i - 0.32, min(b['o'], b['c'])), 0.64,
                                   max(abs(b['c'] - b['o']), 0.05), color=col))
    lo = min(b['l'] for b in B)
    hi = max(b['h'] for b in B)
    pad = (hi - lo) * 0.12 + 1
    ys = [lo - pad, hi + pad]
    for z in (zone, rev):
        if z and lo - 30 < z['lo'] and z['hi'] < hi + 30:
            ys += [z['lo'] - 2, z['hi'] + 2]
    if r and r.get('step') == 3:
        ys += [r['sl'] - 2, r['sl'] + 2]
    y0, y1 = min(ys), max(ys)
    ax.set_ylim(y0, y1)
    off_chart = []

    def band(z, col, label):
        ax.axhspan(z['lo'], z['hi'], color=col, alpha=0.13, lw=0)
        ax.text(1, z['hi'], f" {label} {z['lo']:g}–{z['hi']:g}", color=col, fontsize=8,
                va='bottom', fontweight='bold')

    if zone:
        band(zone, BUYZ if zone['side'].upper() == 'BUY' else SELLZ, 'Vùng chờ')
    if rev:
        band(rev, REVZ, 'Cuối sóng')

    used = []

    def hline(p, col, label, dash='--'):
        if not (y0 < p < y1):
            off_chart.append(f'{label} {p:g}')
            return
        ax.axhline(p, color=col, lw=0.9, ls=dash)
        yt = p
        while any(abs(yt - u) < (y1 - y0) * 0.035 for u in used):  # tránh chữ chồng nhau
            yt -= (y1 - y0) * 0.04
        used.append(yt)
        ax.text(len(B) - 1, yt, f'{label} {p:.1f}', color=col, fontsize=8, va='center', ha='right',
                fontweight='bold', bbox=dict(boxstyle='round,pad=0.15', fc='white', ec='none', alpha=0.85))

    def mark(idx, key, label, col):
        if idx is None or idx < o:
            return
        b = bars[idx]
        sell = zone and zone['side'].upper() == 'SELL'
        low_pt = (key == 'l') != bool(sell)  # Sell: đổi đáy/đỉnh
        p = b['l'] if low_pt else b['h']
        off = -(hi - lo) * 0.04 if low_pt else (hi - lo) * 0.04
        ax.annotate(label, (idx - o, p), (idx - o, p + off), ha='center',
                    va='top' if low_pt else 'bottom', color=col, fontsize=10, fontweight='bold')

    if r:
        sell = zone and zone['side'].upper() == 'SELL'
        mark(r.get('ia'), 'l', 'a', INK)
        mark(r.get('ib'), 'h', 'b', INK)
        mark(r.get('ic'), 'l', 'c', INK)
        if 'b' in r:
            hline(r['b'], MUTED, 'đáy b' if sell else 'đỉnh b', ':')
        if 'top' in r:
            hline(r['top'], '#2a7a9b', 'đáy tiên phong' if sell else 'đỉnh tiên phong')
            mark(r.get('it'), 'h', '①', '#2a7a9b')
        if 'ihl' in r:
            mark(r['ihl'], 'l', '②', '#2a7a9b')
        if r.get('step') == 3:
            hline(r['entry'], INK, 'Vào', '-')
            hline(r['sl'], DOWN, 'SL', '-')
            for k, tp in enumerate((zone or {}).get('tp', [])[:2]):
                hline(tp, UP, f'TP{k + 1}', '-')
    if not (r and r.get('step') == 3):
        hline(B[-1]['c'], INK, 'Giá', (0, (1, 2)))
    if off_chart:
        ax.text(0.99, 0.98, 'Ngoài khung: ' + ' · '.join(off_chart), transform=ax.transAxes,
                ha='right', va='top', fontsize=8, color=MUTED)
    ax.set_xlim(-1, len(B) + 0.5)
    ax.yaxis.tick_right()
    ax.set_title(title, loc='left', fontsize=11, color=INK, fontweight='bold')

    # MACD
    M, S = m[o:], s[o:]
    H = [a - b for a, b in zip(M, S)]
    am.bar(list(x), H, color=[UP if h >= 0 else DOWN for h in H], width=0.7, alpha=0.6)
    am.plot(list(x), M, color='#2a7a9b', lw=1)
    am.plot(list(x), S, color='#e0a020', lw=1)
    am.axhline(0, color='#c3c9d1', lw=0.6)
    am.yaxis.tick_right()
    am.text(0, max(max(M), max(S)), ' MACD 5m (12,26,9)', fontsize=8, color=MUTED, va='top')
    ticks = [i for i in x if B[i]['t'][14:16] == '00']
    am.set_xticks(ticks)
    am.set_xticklabels([B[i]['t'][11:16] for i in ticks])
    fig.savefig(path, bbox_inches='tight', facecolor='white')
    plt.close(fig)
    return path


PLAN_SHOW = 120  # số nến 15m trong ảnh kế hoạch (30 giờ)


def draw_plan(bars, path, title, zones, revs, invalids):
    """Ảnh kế hoạch trong ngày trên nến 15m: vùng chờ (xanh Buy / đỏ Sell),
    vùng cuối sóng (vàng), mức vô hiệu (đường đỏ đứt). Mức quá xa giá ghi ở góc ảnh."""
    B = bars[-PLAN_SHOW:]
    fig, ax = plt.subplots(figsize=(9, 5.4), dpi=110)
    ax.set_facecolor('white')
    ax.grid(color='#eceff3', lw=0.6)
    for sp in ax.spines.values():
        sp.set_color('#d5dae1')
    ax.tick_params(colors=MUTED, labelsize=8)
    for i, b in enumerate(B):
        col = UP if b['c'] >= b['o'] else DOWN
        ax.vlines(i, b['l'], b['h'], color=col, lw=0.8)
        ax.add_patch(plt.Rectangle((i - 0.32, min(b['o'], b['c'])), 0.64,
                                   max(abs(b['c'] - b['o']), 0.05), color=col))
    lo = min(b['l'] for b in B)
    hi = max(b['h'] for b in B)
    rng = hi - lo
    near_lo, near_hi = lo - rng * 0.6, hi + rng * 0.6  # mức trong khoảng này thì kéo khung để vẽ
    ys = [lo - rng * 0.05, hi + rng * 0.05]
    for z in list(zones) + list(revs):
        if z['hi'] > near_lo and z['lo'] < near_hi:
            ys += [max(z['lo'], near_lo), min(z['hi'], near_hi)]
    for iv in invalids:
        if near_lo < iv['level'] < near_hi:
            ys.append(iv['level'])
    y0, y1 = min(ys), max(ys)
    pad = (y1 - y0) * 0.04
    y0, y1 = y0 - pad, y1 + pad
    ax.set_ylim(y0, y1)
    off, used = [], []

    def label_y(p):
        yt = p
        while any(abs(yt - u) < (y1 - y0) * 0.04 for u in used):  # tránh chữ chồng nhau
            yt -= (y1 - y0) * 0.045
        used.append(yt)
        return yt

    def band(z, col, text, hatch=None):
        if z['hi'] < y0 or z['lo'] > y1:
            off.append(f"{text} {z['lo']:g}–{z['hi']:g}")
            return
        ax.axhspan(z['lo'], z['hi'], color=col, alpha=0.14, lw=0, hatch=hatch)
        ax.text(1, label_y(min(z['hi'], y1 - pad)), f" {text} {z['lo']:g}–{z['hi']:g}", color=col,
                fontsize=8, va='top', fontweight='bold',
                bbox=dict(boxstyle='round,pad=0.15', fc='white', ec='none', alpha=0.8))

    for z in revs:
        band(z, REVZ, 'Cuối sóng')
    for z in zones:
        buy = z['side'].upper() == 'BUY'
        band(z, BUYZ if buy else SELLZ, ('Chờ BUY' if buy else 'Chờ SELL') + (' sóng C' if z.get('_c') else ''))
    for iv in invalids:
        p = iv['level']
        if not (y0 < p < y1):
            off.append(f'Vô hiệu {p:g}')
            continue
        ax.axhline(p, color=DOWN, lw=1, ls='--')
        ax.text(len(B) - 1, label_y(p), f'Vô hiệu {p:g}', color=DOWN, fontsize=8, va='center', ha='right',
                fontweight='bold', bbox=dict(boxstyle='round,pad=0.15', fc='white', ec='none', alpha=0.85))
    px = B[-1]['c']
    ax.axhline(px, color=INK, lw=0.8, ls=(0, (1, 2)))
    ax.text(len(B) + 0.5, px, f' {px:.1f}', color=INK, fontsize=8, va='center', fontweight='bold')
    if off:
        ax.text(0.99, 0.985, 'Ngoài khung: ' + ' · '.join(off), transform=ax.transAxes,
                ha='right', va='top', fontsize=8, color=MUTED,
                bbox=dict(boxstyle='round,pad=0.2', fc='white', ec='none', alpha=0.85))
    ax.set_xlim(-1, len(B) + 6)
    ax.yaxis.tick_right()
    ticks = [i for i in range(len(B)) if B[i]['t'][11:16] in ('00:00', '06:00', '12:00', '18:00')]
    ax.set_xticks(ticks)
    ax.set_xticklabels([B[i]['t'][8:10] + '/' + B[i]['t'][5:7] + ' ' + B[i]['t'][11:16] for i in ticks])
    ax.set_title(title, loc='left', fontsize=11, color=INK, fontweight='bold')
    fig.savefig(path, bbox_inches='tight', facecolor='white')
    plt.close(fig)
    return path
