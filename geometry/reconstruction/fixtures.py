# -*- coding: utf-8 -*-
"""سازنده‌های فیکسچر سه‌بعدی برای تست‌های تشخیص هندسی (§۱۸).

هیچ وابستگی به جنگو ندارد — خروجی همان قرارداد مش (vertices/faces) یا
متن OBJ است. این‌ها «مدل‌های آزمایشی» اند:
  - box_mesh: جعبهٔ آب‌بند (تخته بدون سوراخ)
  - flange: دیسک گرد با سوراخ عبوری/کور (تست ریاضی استوانه)
  - panel_with_holes: تختهٔ مستطیلی با سوراخ‌های دایره‌ای واقعی —
    رویه‌ها چندضلعیِ پل‌دار (نمایش استاندارد polygon-with-hole در
    OBJ) و دیوارهٔ سوراخ‌ها استوانهٔ n-ضلعی؛ آب‌بند در مفهوم اویلری
  - obj_text: گروه‌ها → متن OBJ (اندیس سراسری ۱-مبنا)
  - rename_groups: تغییر نام گروه‌ها بدون تغییر هندسه — آزمون
    بی‌وابستگی به نام (§۱۸-A)
"""

from __future__ import annotations

import math


def box_mesh(x0, y0, z0, dx, dy, dz):
    """جعبهٔ آب‌بند: ۸ رأس + ۶ وجه چهارضلعی."""
    v = [(x0, y0, z0), (x0 + dx, y0, z0), (x0 + dx, y0 + dy, z0),
         (x0, y0 + dy, z0), (x0, y0, z0 + dz), (x0 + dx, y0, z0 + dz),
         (x0 + dx, y0 + dy, z0 + dz), (x0, y0 + dy, z0 + dz)]
    f = [(0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (2, 3, 7, 6),
         (0, 4, 7, 3), (1, 2, 6, 5)]
    return v, f


def flange(outer_r, hole_r, t, seg=16, hole_bottom_y=None):
    """دیسک گرد با سوراخ از روی (y=t). hole_bottom_y=0 → عبوری.

    حلقه‌ها: ot/ob بیرونی بالا/پایین، ht دهانه روی، hb ته سوراخ."""
    if hole_bottom_y is None:
        hole_bottom_y = 0.0
    v, f = [], []
    ot, ob, ht, hb = [], [], [], []
    for k in range(seg):
        a = 2 * math.pi * k / seg
        c, s = math.cos(a), math.sin(a)
        ot.append(len(v)); v.append((outer_r * c, t, outer_r * s))
        ob.append(len(v)); v.append((outer_r * c, 0, outer_r * s))
        ht.append(len(v)); v.append((hole_r * c, t, hole_r * s))
        hb.append(len(v)); v.append((hole_r * c, hole_bottom_y, hole_r * s))
    for k in range(seg):
        k2 = (k + 1) % seg
        f.append([ob[k], ob[k2], ot[k2], ot[k]])           # دیوارهٔ بیرونی
        f.append([hb[k2], hb[k], ht[k], ht[k2]])           # دیوارهٔ سوراخ
        f.append([ot[k], ot[k2], ht[k2], ht[k]])           # روی
        if hole_bottom_y <= 0:
            f.append([ob[k2], ob[k], hb[k], hb[k2]])       # زیرِ عبوری
    if hole_bottom_y > 0:
        for k in range(1, seg - 1):                        # زیرِ بسته
            f.append([ob[0], ob[k], ob[k + 1]])
        for k in range(1, seg - 1):                        # تهِ سوراخ
            f.append([hb[0], hb[k], hb[k + 1]])
    return v, f


def panel_with_holes(L, W, t, holes, seg=16):
    """تختهٔ مستطیلی (L×W در صفحهٔ xz، ضخامت t در y) با سوراخ‌های دایره‌ای.

    holes: [(u, v, dia, depth)] — u در طول (۰..L)، v در عرض (۰..W)،
    depth≥t عبوری؛ depth<t کور از روی (y=t). سوراخ‌ها از لبه فاصله
    دارند و با هم هم‌پوشانی ندارند.

    رویهٔ بالا: چندضلعی پل‌دار (مستطیل + حلقهٔ همهٔ سوراخ‌ها).
    رویهٔ پایین: فقط سوراخ‌های عبوری باز است. دیواره‌های سوراخ:
    استوانهٔ n-ضلعی؛ سوراخ کور با fan بسته می‌شود. پل‌ها یال مرزی
    باقی می‌گذارند (در تحلیل، حلقهٔ مرزی فقط برای مش باز معتبر است)."""
    holes = list(holes or [])
    v = []
    rt_idx = [len(v) + i for i in range(4)]
    v += [(0, t, 0), (0, t, W), (L, t, W), (L, t, 0)]
    rb_idx = [len(v) + i for i in range(4)]
    v += [(0, 0, 0), (L, 0, 0), (L, 0, W), (0, 0, W)]
    tops, bots, through = [], [], []
    for (u, w_, dia, depth) in holes:
        r = dia / 2.0
        d = min(float(depth), float(t))
        thr = d >= t - 1e-9
        through.append(thr)
        top_ring, bot_ring = [], []
        for k in range(seg):
            a = 2 * math.pi * k / seg
            c, s = math.cos(a), math.sin(a)
            top_ring.append(len(v))
            v.append((u + r * c, t, w_ + r * s))
            bot_ring.append(len(v))
            v.append((u + r * c, t - d, w_ + r * s))
        tops.append(top_ring)
        bots.append(bot_ring)
    f = []
    # رویهٔ بالا: همهٔ سوراخ‌ها باز
    top_poly = list(rt_idx)
    for top_ring in tops:
        top_poly.extend(top_ring[seg - 1::-1])
    f.append(top_poly)
    # رویهٔ پایین: فقط عبوری‌ها (پل به حلقهٔ زیرِ سوراخ عبوری)
    bot_poly = [rb_idx[3], rb_idx[2], rb_idx[1], rb_idx[0]]
    for ti in range(len(holes)):
        if through[ti]:
            bot_poly.extend(list(bots[ti]))
    f.append(bot_poly)
    # دیواره‌های بیرونی
    for a, b in ((0, 1), (1, 2), (2, 3), (3, 0)):
        f.append([rt_idx[a], rt_idx[b], rb_idx[b], rb_idx[a]])
    # دیواره‌ها و تهِ سوراخ‌ها
    for ti in range(len(holes)):
        top_ring, bot_ring = tops[ti], bots[ti]
        for k in range(seg):
            k2 = (k + 1) % seg
            f.append([bot_ring[k2], bot_ring[k], top_ring[k], top_ring[k2]])
        if not through[ti]:
            for k in range(1, seg - 1):
                f.append([bot_ring[0], bot_ring[k], bot_ring[k + 1]])
    return v, f


def obj_text(groups, comments=()):
    """groups: [(name, verts, faces)] → متن OBJ با اندیس سراسری ۱-مبنا."""
    lines = [f'# {c}' for c in comments]
    offset = 0
    for name, vv, ff in groups:
        lines.append(f'g {name}')
        for p in vv:
            lines.append(f'v {p[0]:.6f} {p[1]:.6f} {p[2]:.6f}')
        for face in ff:
            lines.append('f ' + ' '.join(str(i + offset + 1) for i in face))
        offset += len(vv)
    return '\n'.join(lines) + '\n'


def rename_groups(text, mapping):
    """تغییر نام گروه‌های OBJ بدون دست‌زدن به هندسه — آزمون A (§۱۸).

    mapping: {قدیم: جدید}؛ گروه بدون نگاشت دست‌نخورده می‌ماند."""
    out = []
    for ln in text.splitlines():
        s = ln.strip()
        if s.startswith('g '):
            name = s[2:].strip()
            if name in mapping:
                out.append(f'g {mapping[name]}')
                continue
        out.append(ln)
    return '\n'.join(out) + '\n'


def reorder_groups(text):
    """ترتیب معکوس بلوک‌های گروه OBJ با بازنویسی اندیس سراسری.

    هندسهٔ هر گروه عیناً ثابت می‌ماند؛ فقط ترتیب بلوک‌ها و شمارهٔ
    رئوس تازه — آزمون بی‌وابستگی به ترتیب (§۱۸-A2)."""
    blocks, cur = [], None
    for ln in text.splitlines():
        s = ln.strip()
        if s.startswith('g '):
            cur = {'name': s[2:].strip(), 'v': [], 'f': []}
            blocks.append(cur)
        elif cur is None:
            continue
        elif s.startswith('v '):
            cur['v'].append(s)
        elif s.startswith('f '):
            cur['f'].append([int(t.split('/')[0]) for t in s.split()[1:]])
    if not blocks:
        return text
    # رئوس OBJ سراسری‌اند؛ بلوک nام رئوس [start_n+1 .. start_n+len] دارد.
    # با معکوس‌کردن ترتیب بلوک‌ها، شمارهٔ سراسری هر رأس جابه‌جا می‌شود:
    # شروعِ تازهٔ هر بلوک = جمع طول بلوک‌هایی که در چیدمانِ جدید قبلش‌اند.
    starts, total = [], 0
    for b in blocks:
        starts.append(total)
        total += len(b['v'])
    new_start = {}                  # بلوک → شروع در چیدمان معکوس
    acc = 0
    for b in reversed(blocks):
        new_start[id(b)] = acc
        acc += len(b['v'])
    old2new = {}
    for bi in range(len(blocks)):
        for k in range(len(blocks[bi]['v'])):
            old2new[starts[bi] + k + 1] = new_start[id(blocks[bi])] + k + 1
    out = []
    for b in reversed(blocks):
        out.append(f'g {b["name"]}')
        out.extend(b['v'])
        for face in b['f']:
            out.append('f ' + ' '.join(str(old2new[i]) for i in face))
    return '\n'.join(out) + '\n'
