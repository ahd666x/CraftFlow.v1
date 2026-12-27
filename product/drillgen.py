# -*- coding: utf-8 -*-
"""مولد پارامتریک فایل‌های سوراخ‌کاری کمد دایان ۳۲ — scx + CUT + مانیفست اتصال‌ها.

منبع حقایق: DXF ارسالی شما (32.60.200.dxf)، فایل‌های scx تولیدی اسکریپت
dr-cut.py، لیست برش (melamin.CUT و 3mm.CUT) و قواعد کارگاهی خودتان:

* پشت کار ۳میلی داخل شیار ۳میلی می‌نشیند؛ شیار در ۱۶میلی‌متری لبهٔ پشت است
  (عمق شیار ۸) — پس صفحهٔ پشت از ۱۶ تا ۱۹ میلی‌متر از لبهٔ پشت قرار می‌گیرد.
* پشت‌بند ۳ قطعهٔ ۱۶میلی چسبیده به لبهٔ پشت؛ هر سر با ۲ پیچ الیت (فاصلهٔ ۱۵۰).
* اتصال پیچ الیت = ۳ سوراخ: ۲ سوراخ روی یک قطعه (سوراخ سر ۱۵ و چوب‌پن ۸ در
  لبه) + ۱ سوراخ روی قطعهٔ عمود (۱۰ عمق ۱۲). هر اتصال شماره دارد (J۱، J۲…)
  و «هر سه سوراخِ یک شماره به هم تعلق دارند».
* طبقه‌ها از جلو ترازند و ته‌شان تا دیوارهٔ جلوی شیار می‌رسد (عمق = D − ۱۹).
* پاسنگ‌های ۶۰میلی جلو و عقب در زون پایین (ارتفاع پاسنگ از فاصلهٔ درب تا بام).

هر اتصال در «مانیفست اتصال‌ها» (connections.json) با مختصات محلی هر قطعه ثبت
می‌شود؛ چون هر دو قطعه از یک مشخصهٔ مشترک سوراخ می‌خورند، با تغییر ابعاد هم
اتصال‌ها خودبه‌خود روی هم می‌مانند. مانیفست قابل ویرایش است و می‌توانید آن را
برای اصلاح الگوریتم تشخیص اسمبل بفرستید.

فرمت scx/CUT عیناً همان خروجی dr-cut.py است (Root Cad="BuiltInCad" و AutoCUT
با کدگذاری UTF-16) تا مستقیم در دستگاه شما باز شود.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field

FA_DIGITS = '۰۱۲۳۴۵۶۷۸۹'


def fa_num(n) -> str:
    s = str(n)
    return s.translate(str.maketrans('0123456789.', '۰۱۲۳۴۵۶۷۸۹٫'))


def fnum(v) -> str:
    """عدد تمیز برای XML: بدون صفرهای اضافه."""
    v = round(float(v), 2)
    if v == int(v):
        return str(int(v))
    return ('%.2f' % v).rstrip('0').rstrip('.')


@dataclass
class Dayan32Params:
    """ابعاد و قواعد کمد دایان ۳۲ (میلی‌متر)."""

    W: float = 320.0            # پهنای جلو
    H: float = 2000.0           # ارتفاع
    D: float = 600.0            # عمق
    t: float = 16.0             # ضخامت ورق ۱۶میلی
    t_back: float = 3.0         # ضخامت پشت کار
    plinth: float = 60.0        # ارتفاع پاسنگ
    n_shelves: int = 4
    n_strips: int = 3

    groove_off: float = 16.0    # فاصلهٔ شیار پشت کار از لبهٔ پشت
    groove_w: float = 3.0
    groove_d: float = 8.0

    # پیچ الیت
    head_dia: float = 15.0      # سوراخ سر روی قطعهٔ افقی
    head_depth: float = 14.0
    pilot_dia: float = 10.0     # سوراخ روی قطعهٔ عمود
    pilot_depth: float = 12.0
    dowel_dia: float = 8.0      # چوب‌پن در لبهٔ قطعهٔ افقی
    dowel_depth: float = 35.0
    pin_dia: float = 5.0        # پایهٔ طبقه
    pin_depth: float = 10.0

    end_inset: float = 35.0     # فاصلهٔ سوراخ سر از هر ته قطعه
    row_front: float = 50.0     # ردیف اول اتصال از جلو
    row_back: float = 50.0      # ردیف آخر از عقب
    strip_screw_off: tuple = (50.0, 200.0)   # ارتفاع دو پیچ در نوار ۲۵۰
    hinge_edge: float = 19.5    # مرکز کاسه از لبهٔ لولا
    hinge_heights: tuple = (100.0, 970.0, 1840.0)
    hinge_screw_dx: float = 23.9

    fixed_shelf_y: float = 484.0   # ارتفاع طبقهٔ ثابت (وسط سوراخ روی وادار)
    pin_start: float = 669.5       # شروع ستون پایهٔ طبقه
    pin_step: float = 100.0
    pin_count: int = 12
    pin_depths: tuple = (37.0, 56.0)  # فاصله از جلو/عقب


class Dayan32Geometry:
    """هندسهٔ مشترک کمد؛ همهٔ قطعات و اتصال‌ها از همین‌جا می‌آیند."""

    def __init__(self, p: Dayan32Params):
        self.p = p
        p = self.p
        self.bottom_y0 = p.plinth                     # ۶۰
        self.bottom_y1 = p.plinth + p.t               # ۷۶
        self.top_y0 = p.H - p.t                       # ۱۹۸۴
        # شیار پشت کار: از ۱۶ تا ۱۹ میلی‌متر از لبهٔ پشت
        self.groove_z0 = p.groove_off                 # ۱۶
        self.groove_z1 = p.groove_off + p.groove_w    # ۱۹
        # عمق شیار عمودی وادارها: از بالای کفه منهای عمق شیار تا زیر سقف + عمق
        self.groove_y0 = self.bottom_y1 - p.groove_d  # ۶۸
        self.groove_y1 = self.top_y0 + p.groove_d     # ۱۹۹۲
        self.strip_h = 250.0
        self.inner_w = p.W - 2 * p.t                  # ۲۸۸
        self.shelf_depth = p.D - self.groove_z1       # ۵۸۱
        self.door_h = p.H - p.plinth                  # ۱۹۴۰
        self.door_w = p.W                             # ۳۲۰

    # ── ردیف‌های اتصال روی عمق ──
    def joint_rows(self):
        """فاصلهٔ ردیف‌های پیچ از لبهٔ جلو: جلو، وسطِ عمق، عقب."""
        p = self.p
        return tuple({p.row_front, p.D / 2, p.D - p.row_back})

    def strip_centers(self):
        """مرکز ارتفاعی پشت‌بندها: اولی روی کفه، آخری زیر سقف، بقیه پخش مساوی."""
        lo, hi = self.bottom_y1, self.top_y0
        n = self.p.n_strips
        if n <= 1:
            return [(lo + hi) / 2]
        step = (hi - lo - self.strip_h) / (n - 1)
        return [lo + self.strip_h / 2 + i * step for i in range(n)]

    def shelf_centers(self):
        """مرکز طبقه‌های شناور: پخش یکنواخت بین کفه و سقف (مثل نمای سه‌بعدی)."""
        p = self.p
        lo, hi = self.bottom_y1, self.top_y0
        n = p.n_shelves
        gap = (hi - lo - n * p.t) / (n + 1)
        return [lo + (i + 1) * gap + i * p.t + p.t / 2 for i in range(n)]


@dataclass
class Hole:
    kind: str            # drill / pocket / groove
    face: str
    x: float = 0.0
    y: float = 0.0
    z: float | None = None
    dia: float | None = None
    depth: float | None = None
    end_x: float | None = None
    end_y: float | None = None
    width: float | None = None
    tag: str = ''        # شمارهٔ اتصال (J۱…) یا ویژگی


@dataclass
class Panel:
    name: str
    length: float
    width: float
    thickness: float
    holes: list = field(default_factory=list)
    edges: tuple = (0, 0, 0, 0)   # نوار لبهٔ ۴ ضلع (برای CUT)


def build_panels(g: Dayan32Geometry):
    """همهٔ ۱۵ قطعهٔ دایان۳۲ با سوراخ‌های پارامتریک."""
    p = g.p
    rows = g.joint_rows()
    panels = {}

    def add(name, length, width, t, holes, edges=(0, 0, 0, 0)):
        panels[name] = Panel(name, round(length, 2), round(width, 2), t,
                             holes, edges)

    # ── وادار چپ/راست: Length=عمق، Width=ارتفاع؛ X از لبهٔ پشت، Y از کف ──
    for side, wname in (('L', 'وادار چپ'), ('R', 'وادار راست')):
        h = []
        # شیار پشت کار (Type4) — ۱۶میلی‌متر از لبهٔ پشت، عمق ۸
        h.append(Hole('groove', '5', x=g.groove_z0 + p.groove_w / 2,
                      y=g.groove_y0, end_x=g.groove_z0 + p.groove_w / 2,
                      end_y=g.groove_y1, width=p.groove_w, depth=p.groove_d,
                      tag='شیار پشت کار'))
        # اتصال کفه: ۳ ردیف در ارتفاعِ میانِ لبهٔ کفه
        y_bot_j = g.bottom_y0 + p.t / 2            # ۶۸
        for i, r in enumerate(rows):
            xr = p.D - r                            # از لبهٔ پشت
            h.append(Hole('drill', '5', x=xr, y=y_bot_j, dia=p.pilot_dia,
                          depth=p.pilot_depth, tag=f'J-c{3 - 2 * i}'))
        # اتصال سقف
        y_top_j = g.top_y0 + p.t / 2               # ۱۹۹۲
        for i, r in enumerate(rows):
            xr = p.D - r
            h.append(Hole('drill', '5', x=xr, y=y_top_j, dia=p.pilot_dia,
                          depth=p.pilot_depth, tag=f'J-s{3 - 2 * i}'))
        # اتصال طبقهٔ ثابت
        for i, r in enumerate(rows):
            xr = p.D - r
            h.append(Hole('drill', '5', x=xr, y=p.fixed_shelf_y,
                          dia=p.pilot_dia, depth=p.pilot_depth,
                          tag=f'J-f{3 - 2 * i}'))
        # اتصال پشت‌بندها: هر نوار ۲ پیچ در هر سر (۸میلی‌متر از لبهٔ پشت)
        for k, yc in enumerate(g.strip_centers(), 1):
            for off in p.strip_screw_off:
                h.append(Hole('drill', '5', x=p.D - p.t / 2,
                              y=yc - g.strip_h / 2 + off, dia=p.pilot_dia,
                              depth=p.pilot_depth, tag=f'J-p{k}'))
        # ستون پایهٔ طبقه (۲ ردیف: جلو/عقب)
        for dy in p.pin_depths:
            for i in range(p.pin_count):
                h.append(Hole('drill', '5', x=p.D - dy,
                              y=p.pin_start + i * p.pin_step, dia=p.pin_dia,
                              depth=p.pin_depth, tag='پایهٔ طبقه'))
        # سوراخ صفحهٔ لولا (سمت لولا) — ۳ لولا × ۲ پیچ
        for hy in p.hinge_heights:
            for dy in (-p.hinge_screw_dx, p.hinge_screw_dx):
                h.append(Hole('drill', '5', x=p.D - 26.0 if side == 'L'
                              else 26.0, y=hy + dy, dia=5.0, depth=13.0,
                              tag='لولا'))
        add(wname, p.D, p.H, p.t, h)

    # ── کفه و سقف: Length=عمق، Width=پهنای داخلی؛ X از جلو، Y پهنا ──
    for bname, y0 in (('کفه', g.bottom_y0), ('سقف', g.top_y0)):
        h = []
        # شیار پشت کار روی سطح داخلی
        h.append(Hole('groove', '5', x=p.D - (g.groove_z0 + p.groove_w / 2),
                      y=0, end_x=p.D - (g.groove_z0 + p.groove_w / 2),
                      end_y=g.inner_w, width=p.groove_w, depth=p.groove_d,
                      tag='شیار پشت کار'))
        for i, r in enumerate(rows):
            for yy in (p.end_inset, g.inner_w - p.end_inset):
                h.append(Hole('drill', '5', x=r, y=yy, dia=p.head_dia,
                              depth=p.head_depth, tag=''))
            # چوب‌پن در لبهٔ ۲۸۸ (دو سر)
            h.append(Hole('pocket', '1', x=r, y=g.inner_w, z=p.t / 2,
                          dia=p.dowel_dia, depth=p.dowel_depth, tag=''))
            h.append(Hole('pocket', '2', x=r, y=0, z=p.t / 2,
                          dia=p.dowel_dia, depth=p.dowel_depth, tag=''))
        add(bname, p.D, g.inner_w, p.t, h)

    # ── طبقه‌ها ×۴: Length=پهنا، Width=عمق؛ X پهنا، Y از جلو ──
    for i in range(1, p.n_shelves + 1):
        h = []
        for r in (37.0, (g.shelf_depth - 74.0) / 2 + 37.0, g.shelf_depth - 37.0):
            for xx in (p.end_inset, g.inner_w - p.end_inset):
                h.append(Hole('drill', '5', x=xx, y=r, dia=p.head_dia,
                              depth=p.head_depth, tag=''))
            h.append(Hole('pocket', '3', x=0, y=r, z=p.t / 2,
                          dia=p.dowel_dia, depth=p.dowel_depth, tag=''))
            h.append(Hole('pocket', '4', x=g.inner_w, y=r, z=p.t / 2,
                          dia=p.dowel_dia, depth=p.dowel_depth, tag=''))
        add(f'طبقه {fa_num(i)}', g.inner_w, g.shelf_depth, p.t, h)

    # ── پشت‌بند ×۳: Length=بلندی نوار، Width=پهنا؛ X ارتفاع در نوار، Y پهنا ──
    for k in range(1, p.n_strips + 1):
        h = []
        for off in p.strip_screw_off:
            for yy in (p.end_inset, g.inner_w - p.end_inset):
                h.append(Hole('drill', '5', x=off, y=yy, dia=p.head_dia,
                              depth=p.head_depth, tag=''))
            h.append(Hole('pocket', '1', x=off, y=g.inner_w, z=p.t / 2,
                          dia=p.dowel_dia, depth=p.dowel_depth, tag=''))
            h.append(Hole('pocket', '2', x=off, y=0, z=p.t / 2,
                          dia=p.dowel_dia, depth=p.dowel_depth, tag=''))
        add(f'پشت\u200cبند {fa_num(k)}', g.strip_h, g.inner_w, p.t, h)

    # ── پاسنگ ×۲: Length=۶۰، Width=پهنا ──
    for k, rname in ((1, 'پاسنگ جلو'), (2, 'پاسنگ عقب')):
        h = []
        for yy in (70.0, g.inner_w - 70.0):
            h.append(Hole('drill', '5', x=30.0, y=yy, dia=p.head_dia,
                          depth=p.head_depth, tag=''))
            h.append(Hole('pocket', '1', x=30.0, y=g.inner_w, z=p.t / 2,
                          dia=p.dowel_dia, depth=p.dowel_depth, tag=''))
            h.append(Hole('pocket', '2', x=30.0, y=0, z=p.t / 2,
                          dia=p.dowel_dia, depth=p.dowel_depth, tag=''))
        add(rname, p.plinth, g.inner_w, p.t, h)

    # ── درب ۱: Length=۱۹۴۰، Width=۳۲۰؛ X ارتفاع، Y پهنا ──
    h = []
    for hy in p.hinge_heights:
        h.append(Hole('drill', '5', x=hy, y=p.hinge_edge, dia=35.0,
                      depth=14.0, tag='کاسهٔ لولا'))
        for dy in (-p.hinge_screw_dx, p.hinge_screw_dx):
            h.append(Hole('drill', '5', x=hy + dy, y=26.0, dia=5.0,
                          depth=13.0, tag='پیچ لولا'))
    add('درب ۱', g.door_h, g.door_w, p.t, h)

    # ── پشت کار ۳میلی (بدون سوراخ — داخل شیار می‌لغزد) ──
    # طول = طولِ شیار عمودی (۶۸ تا ۱۹۹۲ = ۱۹۲۴)؛ پهنا = ۲۸۸ + ۸ + ۸ = ۳۰۴
    add('پشت کار', g.groove_y1 - g.groove_y0,
        g.inner_w + 2 * p.groove_d, p.t_back, [])

    return panels


def build_connections(g: Dayan32Geometry, panels):
    """مانیفست اتصال‌ها: هر اتصال = ۳ سوراخ (۲ روی یک قطعه + ۱ روی عمود).

    برای هر اتصال فقط سوراخ‌های «همان سر» قطعهٔ افقی ثبت می‌شود (سوراخ سر
    ۱۵ + چوب‌پن لبهٔ ۸) تا قاعدهٔ ۲+۱ رعایت شود و دو طرف اتصال با تغییر
    ابعاد روی هم فیکس بمانند. مختصات در فریم scx همان قطعه است."""
    p = g.p
    rows = sorted(g.joint_rows())
    conns = []

    def conn(cid, desc, part_a, holes_a, part_b, holes_b):
        conns.append({
            'id': cid, 'kind': 'confirmat', 'desc': desc,
            'part_a': {'name': part_a, 'holes': holes_a},
            'part_b': {'name': part_b, 'holes': holes_b},
        })

    def ha(x, y, dia, depth, kind='drill', face='5'):
        return {'x': round(x, 2), 'y': round(y, 2), 'dia': dia,
                'depth': depth, 'kind': kind, 'face': face}

    # سوراخ‌های «یک سر» قطعهٔ افقی: چپ = کنار Y=۰، راست = کنار Y=پهنا
    def joint_a(r, side):
        if side == 'چپ':
            return [ha(r, p.end_inset, p.head_dia, p.head_depth),
                    ha(r, 0, p.dowel_dia, p.dowel_depth, 'pocket', '2')]
        return [ha(r, g.inner_w - p.end_inset, p.head_dia, p.head_depth),
                ha(r, g.inner_w, p.dowel_dia, p.dowel_depth, 'pocket', '1')]

    # کفه/سقف/طبقهٔ ثابت ↔ وادارها
    y_bot_j = g.bottom_y0 + p.t / 2
    y_top_j = g.top_y0 + p.t / 2
    for i, r in enumerate(rows, 1):
        for s, wname in (('چپ', 'وادار چپ'), ('راست', 'وادار راست')):
            conn(f'J-c{i}{s[0]}', f'کفه ↔ {wname} — ردیف {fa_num(i)}',
                 'کفه', joint_a(r, s),
                 wname, [ha(p.D - r, y_bot_j, p.pilot_dia, p.pilot_depth)])
            conn(f'J-s{i}{s[0]}', f'سقف ↔ {wname} — ردیف {fa_num(i)}',
                 'سقف', joint_a(r, s),
                 wname, [ha(p.D - r, y_top_j, p.pilot_dia, p.pilot_depth)])
            conn(f'J-f{i}{s[0]}',
                 f'طبقهٔ ثابت ↔ {wname} — ردیف {fa_num(i)}',
                 'طبقه ۱', joint_a(r, s),
                 wname, [ha(p.D - r, p.fixed_shelf_y, p.pilot_dia,
                            p.pilot_depth)])
    # پشت‌بند ↔ وادارها (هر سر ۲ پیچ؛ هر پیچ یک اتصال ۲+۱)
    for k, yc in enumerate(g.strip_centers(), 1):
        for s, wname in (('چپ', 'وادار چپ'), ('راست', 'وادار راست')):
            for off in p.strip_screw_off:
                yy = p.end_inset if s == 'چپ' else g.inner_w - p.end_inset
                pocket = (ha(off, 0, p.dowel_dia, p.dowel_depth,
                             'pocket', '2') if s == 'چپ' else
                          ha(off, g.inner_w, p.dowel_dia, p.dowel_depth,
                             'pocket', '1'))
                conn(f'J-p{k}{s[0]}{int(off)}',
                     f'پشت\u200cبند {fa_num(k)} ↔ {wname} — پیچ در '
                     f'{fa_num(int(off))} میلی‌متری نوار',
                     f'پشت\u200cبند {fa_num(k)}',
                     [ha(off, yy, p.head_dia, p.head_depth), pocket],
                     wname,
                     [ha(p.D - p.t / 2, yc - g.strip_h / 2 + off,
                         p.pilot_dia, p.pilot_depth)])
    # پاسنگ ↔ وادارها
    for rname, cid0, xb in (('پاسنگ جلو', 'J-g1', p.D - 30.0),
                            ('پاسنگ عقب', 'J-g2', 30.0)):
        for s, wname in (('چپ', 'وادار چپ'), ('راست', 'وادار راست')):
            yy = p.end_inset if s == 'چپ' else g.inner_w - p.end_inset
            pocket = (ha(30.0, 0, p.dowel_dia, p.dowel_depth,
                         'pocket', '2') if s == 'چپ' else
                      ha(30.0, g.inner_w, p.dowel_dia, p.dowel_depth,
                         'pocket', '1'))
            conn(f'{cid0}{s[0]}', f'{rname} ↔ {wname}', rname,
                 [ha(30.0, yy, p.head_dia, p.head_depth), pocket],
                 wname, [ha(xb, p.plinth / 2, p.pilot_dia, p.pilot_depth)])
    return conns


# ── نویسنده‌های XML (همان قالب dr-cut.py) ─────────────────────────────

N = '\n            '


def machining_xml(holes):
    out = ''
    for h in holes:
        if h.kind == 'drill':
            out += (f'<Machining Type="2" IsGenCode="2" Face="{h.face}" '
                    f'X="{fnum(h.x)}" Y="{fnum(h.y)}" '
                    f'Diameter="{fnum(h.dia)}" Depth="{fnum(h.depth)}" />{N}')
        elif h.kind == 'pocket':
            out += (f'<Machining Type="1" IsGenCode="2" Face="{h.face}" '
                    f'X="{fnum(h.x)}" Y="{fnum(h.y)}" Z="{fnum(h.z)}" '
                    f'Diameter="{fnum(h.dia)}" Depth="{fnum(h.depth)}" />{N}')
        elif h.kind == 'groove':
            out += (f'<Machining Type="4" IsGenCode="2" Face="{h.face}" '
                    f'X="{fnum(h.x)}" Y="{fnum(h.y)}" Z="16" '
                    f'EndX="{fnum(h.end_x)}" EndY="{fnum(h.end_y)}" '
                    f'EndZ="16" Width="{fnum(h.width)}" '
                    f'Depth="{fnum(h.depth)}" ToolOffset="中"/>{N}')
    return out


def panel_scx(panel: Panel, fid: str, idx: int) -> str:
    ident = f'{fid}.{fnum(panel.length)}x{fnum(panel.width)}.{idx}'
    points = (
        f'<Point X="{fnum(panel.length)}" Y="{fnum(panel.width)}" />{N}'
        f'<Point X="0" Y="{fnum(panel.width)}" />{N}'
        f'<Point X="0" Y="0" />{N}'
        f'<Point X="{fnum(panel.length)}" Y="0" />'
    )
    return f"""<?xml version="1.0" encoding="utf-8"?>
<Root Cad="BuiltInCad" version="2.0">
    <Project>
        <Panels>
            <Panel IsProduce="true" ID="{ident}" Name="Test" Length="{fnum(panel.length)}" Width="{fnum(panel.width)}" Thickness="{fnum(panel.thickness)}" MachiningPoint="1">
                <Outline>
                    {points}
                </Outline>
                <Machines>
                    {machining_xml(panel.holes)}
                </Machines>
                <EdgeGroup X1="0" Y1="0">
                    <Edge Face="2" Thickness="0" Pre_Milling="0" X="0" Y="0" CentralAngle="0" />
                    <Edge Face="1" Thickness="0" Pre_Milling="0" X="0" Y="0" CentralAngle="0" />
                    <Edge Face="4" Thickness="0" Pre_Milling="0" X="0" Y="0" CentralAngle="0" />
                    <Edge Face="3" Thickness="0" Pre_Milling="0" X="0" Y="0" CentralAngle="0" />
                </EdgeGroup>
            </Panel>
        </Panels>
    </Project>
</Root>"""


def cut_xml(items, material_label: str) -> str:
    shapes = ''
    for i, (ln, wd, code) in enumerate(items):
        shapes += (f'\n        <Shape   Name="{i}" X="{fnum(ln)}" '
                   f'Y="{fnum(wd)}" Turn="true" Grain="" Order="" Count="1" '
                   f'F2="{material_label}" F3="{code}" F4="" F5="" F26="" '
                   f'F18="" F19=""/>')
    return f"""<?xml version="1.0" encoding="UTF-16" standalone="yes"?>
<AutoCUT xmlns="http://www.King-stone.com" ver="500">
  <Project Name="Project" Selected="0" Update="0" DefaultLevel="0" UserFields="F2,F3,F4,F5,F26,F18,F19," FieldLabels="TLGrain=دسته محصول,TLOrder=نام محصول,TLType=fcfffff,F2=نام قطعه,F3=بارکد,F4=نوار طول 1,F5=نوار طول 2,F26=نوار عرض1,F18=نوار عرض 2,F19=تحویل به,">
    <Data Class="3" TotalUnit="1000000" Type="1" Ply="10">
      <Objective Type="Shape" Count="8">{shapes}
      </Objective>
    </Data>
  </Project>
</AutoCUT>
"""


def generate_dayan32(params: Dayan32Params | None = None, fid: str = '32.60.200'):
    """تولید کامل: دیکشنری فایل‌ها (نام → متن) + مانیفست اتصال‌ها."""
    g = Dayan32Geometry(params or Dayan32Params())
    panels = build_panels(g)
    conns = build_connections(g, panels)

    files = {}
    for i, (name, panel) in enumerate(panels.items()):
        ident = f'{fid}.{fnum(panel.length)}x{fnum(panel.width)}.{i}'
        files[f'{ident}.scx'] = panel_scx(panel, fid, i)

    mel = [(pn.length, pn.width, f'{fid}.{fnum(pn.length)}x{fnum(pn.width)}.{i}')
           for i, (n_, pn) in enumerate(panels.items()) if pn.thickness == 16]
    hdf = [(pn.length, pn.width, f'{fid}.{fnum(pn.length)}x{fnum(pn.width)}.{i}')
           for i, (n_, pn) in enumerate(panels.items()) if pn.thickness == 3]
    files['melamin.CUT'] = cut_xml(mel, 'ملامین ۱۶میلی')
    files['3mm.CUT'] = cut_xml(hdf, 'پشت کار ۳میلی')

    manifest = {
        'family': 'dayan32',
        'fid': fid,
        'params': {k: (list(v) if isinstance(v, tuple) else v)
                   for k, v in vars(g.p).items()},
        'bounds': {'w': g.p.W, 'h': g.p.H, 'd': g.p.D},
        'derived': {
            'groove_z0': g.groove_z0, 'groove_z1': g.groove_z1,
            'groove_y0': g.groove_y0, 'groove_y1': g.groove_y1,
            'shelf_depth': g.shelf_depth, 'door_h': g.door_h,
            'strip_centers': g.strip_centers(),
            'shelf_centers': g.shelf_centers(),
            'joint_rows': sorted(g.joint_rows()),
        },
        'rule': 'هر اتصال = ۳ سوراخ: ۲ روی یک قطعه + ۱ روی قطعهٔ عمود (پیچ الیت)',
        'connections': conns,
        'panels': {n_: {'length': pn.length, 'width': pn.width,
                        'thickness': pn.thickness,
                        'holes': len(pn.holes)}
                   for n_, pn in panels.items()},
    }
    return files, manifest


def write_output(out_dir: str, params: Dayan32Params | None = None,
                 fid: str = '32.60.200') -> str:
    """نوشتن فایل‌ها در پوشه؛ مسیر مانیفست را برمی‌گرداند."""
    files, manifest = generate_dayan32(params, fid)
    os.makedirs(out_dir, exist_ok=True)
    for name, text in files.items():
        enc = 'utf-16' if name.endswith('.CUT') else 'utf-8'
        with open(os.path.join(out_dir, name), 'w', encoding=enc) as fh:
            fh.write(text)
    mpath = os.path.join(out_dir, 'connections.json')
    with open(mpath, 'w', encoding='utf-8') as fh:
        json.dump(manifest, fh, ensure_ascii=False, indent=2)
    return mpath
