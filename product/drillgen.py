# -*- coding: utf-8 -*-
"""مولد پارامتریک فایل‌های سوراخ‌کاری کمد دایان ۳۲ — scx + CUT + مانیفست اتصال‌ها.

منبع حقایق: فایل‌های واقعی کارگاه شما (پوشهٔ drill/ از 32.rar تولید dr-cut.py)،
DXF ارسالی (32.60.200.dxf)، لیست برش (melamin.CUT و 3mm.CUT) و قواعد کارگاهی:

* پشت کار ۳میلی داخل شیار می‌نشیند؛ شیار در ۱۶ تا ۲۰ میلی‌متری لبهٔ پشت است
  (پهنا ۴، عمق ۱۰ روی همهٔ قطعه‌ها — عین فایل‌های نهایی L.NEW/R.NEW و
  کفه/سقف شما) — صفحهٔ پشت از ۱۶ تا ۱۹ از پشت.
* پشت‌بند ۳ قطعهٔ ۱۶میلی چسبیده به لبهٔ پشت؛ نوار اول روی کفه، آخر زیر سقف و
  نوار میانی دقیقاً وسط ارتفاع (۱۰۰۰ در کمد ۲۰۰۰ — عین فایل واقعی شما).
* قاعدهٔ پیچ الیت: هر اتصال = ۳ سوراخ شماره‌دار (J…): «سوراخ دسترسی» ۱۵×۱۴ در
  انتهای کانال + کانال ۸×۳۵ در لبهٔ قطعهٔ اول + پایهٔ ۱۰×۱۲ روی قطعهٔ عمود.
  عین الگوی فایل‌های واقعی؛ پیچ از پیش در کانال می‌نشیند و بعد از چسباندن
  قطعه‌ها از سوراخ دسترسی رانده می‌شود.
* طبقهٔ ثابت (طبقه ۱) با پیچ الیت به وادارها بسته می‌شود؛ سه طبقهٔ دیگر فقط
  روی پایه می‌نشینند و سوراخی ندارند (عین فایل‌های واقعی).
* پاسنگ‌ها یک سر به وادار و یک سر از پایین به کفه بسته می‌شوند؛ علائم Ø2×2
  جای صفحهٔ لولا روی وادار و درب (عین فایل واقعی).

هر اتصال در «مانیفست اتصال‌ها» (connections.json) با مختصات محلی هر قطعه ثبت
می‌شود؛ چون هر دو قطعه از یک مشخصهٔ مشترک سوراخ می‌خورند، با تغییر ابعاد هم
اتصال‌ها خودبه‌خود روی هم می‌مانند. مانیفست قابل ویرایش است
(apply_connection_overrides) و ویرایش شما مستقیم به scxها می‌رود.

فرمت scx/CUT عیناً همان خروجی dr-cut.py است (Root Cad="BuiltInCad" و AutoCUT
با کدگذاری UTF-16) تا مستقیم در دستگاه شما باز شود.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field

FA_DIGITS = '۰۱۲۳۴۵۶۷۸۹'


def fa_num(n) -> str:
    # منبع واحد در هستهٔ موتور (r71) — رفتار عین قبل
    from geometry.core.fa import fa_num as _fa
    return _fa(n)


def fnum(v) -> str:
    """عدد تمیز برای XML: بدون صفرهای اضافه."""
    v = round(float(v), 2)
    if v == int(v):
        return str(int(v))
    return ('%.2f' % v).rstrip('0').rstrip('.')


@dataclass
class Dayan32Params:
    """ابعاد و قواعد کمد دایان ۳۲ (میلی‌متر) — عین فایل‌های واقعی کارگاه."""

    W: float = 320.0            # پهنای جلو
    H: float = 2000.0           # ارتفاع
    D: float = 600.0            # عمق
    t: float = 16.0             # ضخامت ورق ۱۶میلی
    t_back: float = 3.0         # ضخامت پشت کار
    plinth: float = 60.0        # ارتفاع پاسنگ
    n_shelves: int = 4
    n_strips: int = 3

    groove_off: float = 16.0    # لبهٔ داخلی شیار پشت کار از لبهٔ پشت
    groove_w: float = 4.0       # پهنای شیار (فایل واقعی: ۴)
    groove_d: float = 10.0      # عمق شیار روی همهٔ قطعه‌ها (فایل نهایی: ۱۰)
    back_end_off: float = 8.0   # شیار از بالای کفه/زیر سقف چقدر بیرون‌تر
    back_entry: float = 8.0     # لبهٔ پشت کار در هر شیار چقدر فرو می‌رود

    # پیچ الیت
    head_dia: float = 15.0      # سوراخ دسترسی روی قطعهٔ اول
    head_depth: float = 14.0
    pilot_dia: float = 10.0     # پایه روی قطعهٔ عمود
    pilot_depth: float = 12.0
    dowel_dia: float = 8.0      # کانال در لبهٔ قطعهٔ اول
    dowel_depth: float = 35.0
    pin_dia: float = 5.0        # پایهٔ طبقه
    pin_depth: float = 10.0

    end_inset: float = 35.0     # فاصلهٔ سوراخ از هر ته قطعه (لبهٔ ۲۸۸)
    row_bottom: float = 50.0    # ردیف اتصال کفه از جلو/عقب
    row_top: float = 37.0       # ردیف اتصال سقف از جلو/عقب (فایل واقعی)
    strip_screw_off: tuple = (50.0, 200.0)   # ارتفاع دو پیچ در نوار ۲۵۰
    hinge_edge: float = 19.5    # مرکز کاسه از لبهٔ لولا
    hinge_heights: tuple = (100.0, 970.0, 1840.0)
    hinge_screw_dx: float = 23.9
    hinge_mark_dy: tuple = (20.0, 33.0)   # فاصلهٔ علائم Ø2 از لبهٔ جلو
    hinge_mark_dx: float = 15.85          # ± فاصلهٔ علائم از مرکز لولا+۶۰

    fixed_shelf_y: float = 484.0   # ارتفاع طبقهٔ ثابت (وسط سوراخ روی وادار)
    pin_start: float = 669.5       # شروع ستون پایهٔ طبقه
    pin_step: float = 100.0
    pin_count: int = 12
    pin_last_from_top: float = 214.5   # ردیف آخر پایه از بام (عین فایل واقعی)
    pin_front: float = 37.0        # ستون جلو از جلو (هم‌ردیف طبقه)
    pin_back: float = 56.0         # ستون عقب از عقب

    plinth_pilot_front: float = 9.0    # پایهٔ پاسنگ جلو روی وادار/کفه
    plinth_pilot_back: float = 8.0     # پایهٔ پاسنگ عقب از لبهٔ پشت
    plinth_joint_x: float = 30.0       # ارتفاع پیچ پاسنگ↔وادار
    plinth_joint2_x: float = 35.0      # ارتفاع پیچ پاسنگ↔کفه
    plinth_inset2: float = 70.0        # فاصلهٔ جفت پیچ عمودی پاسنگ از کنار
    strip_pilot_y: float = 8.0         # پایهٔ پشت‌بند روی وادار از لبهٔ پشت


class Dayan32Geometry:
    """هندسهٔ مشترک کمد؛ همهٔ قطعات و اتصال‌ها از همین‌جا می‌آیند."""

    def __init__(self, p: Dayan32Params):
        self.p = p
        p = self.p
        self.bottom_y0 = p.plinth                     # ۶۰
        self.bottom_y1 = p.plinth + p.t               # ۷۶
        self.top_y0 = p.H - p.t                       # ۱۹۸۴
        # شیار پشت کار: ۱۶ تا ۲۰ میلی‌متر از لبهٔ پشت
        self.groove_z0 = p.groove_off                 # ۱۶
        self.groove_z1 = p.groove_off + p.groove_w    # ۲۰
        # طول شیار عمودی وادارها = طول پشت کار: از بالای کفه تا زیر سقف
        # (۶۸ تا ۱۹۹۲ — عین فایل واقعی) مستقل از عمق شیار
        self.groove_y0 = self.bottom_y1 - p.back_end_off  # ۶۸
        self.groove_y1 = self.top_y0 + p.back_end_off     # ۱۹۹۲
        self.strip_h = 250.0
        self.inner_w = p.W - 2 * p.t                  # ۲۸۸
        # عمق طبقه تا صورتِ پشت کار (۱۶+۳=۱۹ از پشت) — مستقل از پهنای شیار
        self.shelf_depth = p.D - (p.groove_off + p.t_back)   # ۵۸۱
        self.door_h = p.H - p.plinth                  # ۱۹۴۰
        self.door_w = p.W                             # ۳۲۰

    # ── ردیف‌های اتصال روی عمق (از لبهٔ جلو) ──
    def bottom_rows(self):
        """ردیف‌های پیچ کفه↔وادار: جلو، وسطِ عمق، عقب (۵۰/۳۰۰/۵۵۰)."""
        p = self.p
        return tuple({p.row_bottom, p.D / 2, p.D - p.row_bottom})

    def top_rows(self):
        """ردیف‌های پیچ سقف↔وادار (۳۷/۳۰۰/۵۶۳ — عین فایل واقعی)."""
        p = self.p
        return tuple({p.row_top, p.D / 2, p.D - p.row_top})

    def shelf_rows(self):
        """ردیف‌های پیچ طبقهٔ ثابت روی عمق طبقه: ۳۷/۲۹۰٫۵/۵۴۴."""
        d = self.shelf_depth
        return (37.0, (d - 74.0) / 2 + 37.0, d - 37.0)

    def strip_centers(self):
        """مرکز ارتفاعی پشت‌بندها: اولی روی کفه، آخری زیر سقف و نوارهای
        میانی، ارتفاع کل را قسمت مساوی می‌کنند (وسط = ۱۰۰۰ در کمد ۲۰۰۰)."""
        lo, hi = self.bottom_y1, self.top_y0
        p = self.p
        n = p.n_strips
        if n <= 1:
            return [(lo + hi) / 2]
        if n == 2:
            return [lo + self.strip_h / 2, hi - self.strip_h / 2]
        mids = [p.H * k / (n - 1) for k in range(1, n - 1)]
        return ([lo + self.strip_h / 2] + mids
                + [hi - self.strip_h / 2])

    def shelf_centers(self):
        """مرکز طبقه‌های شناور: پخش یکنواخت بین کفه و سقف (مثل نمای سه‌بعدی)."""
        p = self.p
        lo, hi = self.bottom_y1, self.top_y0
        n = p.n_shelves
        gap = (hi - lo - n * p.t) / (n + 1)
        return [lo + (i + 1) * gap + i * p.t + p.t / 2 for i in range(n)]

    def pin_heights(self):
        """ارتفاع ستون پایهٔ طبقه روی وادار: ۱۱ ردیف گام ۱۰۰ + ردیف آخر
        نزدیک بام (عین فایل واقعی: ۱۷۸۵٫۵ در کمد ۲۰۰۰)."""
        p = self.p
        rows = [p.pin_start + i * p.pin_step for i in range(p.pin_count - 1)]
        last = p.H - p.pin_last_from_top
        if last > rows[-1]:
            rows.append(last)
        return rows


# ── مشخصهٔ سوراخ در فریم scx همان قطعه ─────────────────────────────────

@dataclass
class HoleSpec:
    x: float
    y: float
    dia: float
    depth: float
    kind: str = 'drill'        # drill / pocket / groove
    face: str = '6'
    z: float | None = None
    end_x: float | None = None
    end_y: float | None = None
    width: float | None = None


@dataclass
class ConnPlan:
    """یک اتصال شماره‌دار: ۲ سوراخ روی قطعهٔ اول + ۱ روی قطعهٔ عمود.

    kind='confirmat' یعنی الگوی کامل ۲+۱ پیچ الیت؛ kind='edge' یعنی پیچی که
    سرش روی لبهٔ قطعهٔ عمودی می‌نشیند و قطعهٔ اول سوراخ ماشین‌کاری ندارد
    (فایل واقعی شما هم برای این اتصال‌ها روی نوار سوراخی ندارد)."""
    id: str
    kind: str
    desc: str
    a_name: str
    b_name: str
    a_holes: list = field(default_factory=list)
    b_holes: list = field(default_factory=list)


def build_connection_plan(g: Dayan32Geometry):
    """همهٔ اتصال‌های شماره‌دار کمد — منبع مشترک scx و مانیفست تا برچسب هر
    سوراخ روی قطعه عیناً همان شناسهٔ اتصال در مانیفست باشد."""
    p = g.p
    W = 'وادار چپ'
    WR = 'وادار راست'
    plan = []

    def pilot(x, y):
        return HoleSpec(x=x, y=y, dia=p.pilot_dia, depth=p.pilot_depth)

    def head(x, y, face='5'):
        return HoleSpec(x=x, y=y, dia=p.head_dia, depth=p.head_depth,
                        face=face)

    def dowel(x, y, face, z=None):
        return HoleSpec(x=x, y=y, dia=p.dowel_dia, depth=p.dowel_depth,
                        kind='pocket', face=face, z=z if z is not None else p.t / 2)

    def add(cid, kind, desc, a_name, a_holes, b_name, b_holes):
        plan.append(ConnPlan(cid, kind, desc, a_name=a_name, b_name=b_name,
                             a_holes=a_holes, b_holes=b_holes))

    # ── کفه/سقف/طبقهٔ ثابت ↔ وادارها ──
    y_bot = g.bottom_y0 + p.t / 2            # ۶۸
    y_top = g.top_y0 + p.t / 2               # ۱۹۹۲
    for i, r in enumerate(sorted(g.bottom_rows()), 1):
        for s, wname, inset, edge, face in (
                ('چ', W, p.end_inset, 0.0, '2'),
                ('ر', WR, g.inner_w - p.end_inset, g.inner_w, '1')):
            add(f'J-c{i}{s}', 'confirmat',
                f'کفه ↔ {wname} — ردیف {fa_num(i)}',
                'کفه',
                [head(r, inset), dowel(r, edge, face)],
                wname, [pilot(y_bot, r)])
    for i, r in enumerate(sorted(g.top_rows()), 1):
        for s, wname, inset, edge, face in (
                ('چ', W, p.end_inset, 0.0, '2'),
                ('ر', WR, g.inner_w - p.end_inset, g.inner_w, '1')):
            add(f'J-s{i}{s}', 'confirmat',
                f'سقف ↔ {wname} — ردیف {fa_num(i)}',
                'سقف',
                [head(r, inset), dowel(r, edge, face)],
                wname, [pilot(y_top, r)])
    shelf_rows = sorted(g.shelf_rows())
    for i, r in enumerate(shelf_rows, 1):
        for s, wname, hx, edge, face in (
                ('چ', W, p.end_inset, 0.0, '4'),
                ('ر', WR, g.inner_w - p.end_inset, g.inner_w, '3')):
            add(f'J-f{i}{s}', 'confirmat',
                f'طبقهٔ ثابت ↔ {wname} — ردیف {fa_num(i)}',
                'طبقه ۱',
                [head(hx, r), dowel(edge, r, face)],
                wname, [pilot(p.fixed_shelf_y, r)])

    # ── پشت‌بند ↔ وادارها (هر سر ۲ پیچ؛ هر پیچ یک اتصال ۲+۱) ──
    strip_pilot_y = p.D - p.strip_pilot_y       # ۵۹۲ = ۸میلی از لبهٔ پشت
    for k, yc in enumerate(g.strip_centers(), 1):
        for s, wname, inset, edge, face in (
                ('چ', W, p.end_inset, 0.0, '2'),
                ('ر', WR, g.inner_w - p.end_inset, g.inner_w, '1')):
            for off in p.strip_screw_off:
                add(f'J-p{k}{s}{int(off)}', 'confirmat',
                    f'پشت\u200cبند {fa_num(k)} ↔ {wname} — پیچ در '
                    f'{fa_num(int(off))} میلی‌متری نوار',
                    f'پشت\u200cبند {fa_num(k)}',
                    [head(off, inset), dowel(off, edge, face)],
                    wname,
                    [pilot(yc - g.strip_h / 2 + off, strip_pilot_y)])

    # ── پاسنگ ↔ وادارها (پایهٔ روی وادار: جلو ۹میلی، عقب ۸میلی از پشت) ──
    for gname, gx, cid in (('پاسنگ جلو', p.plinth_pilot_front, 'J-g1'),
                           ('پاسنگ عقب', p.D - p.plinth_pilot_back, 'J-g2')):
        for s, wname, inset, edge, face in (
                ('چ', W, p.end_inset, 0.0, '2'),
                ('ر', WR, g.inner_w - p.end_inset, g.inner_w, '1')):
            add(f'{cid}{s}', 'confirmat',
                f'{gname} ↔ {wname}',
                gname,
                [head(p.plinth_joint_x, inset), dowel(p.plinth_joint_x, edge, face)],
                wname, [pilot(p.plinth_joint_x, gx)])

    # ── پاسنگ ↔ کفه (پیچ عمودی از لبهٔ بالای پاسنگ؛ پایه روی کفه) ──
    # عین فایل واقعی: دسترسی ۱۵ در (۳۵، ۷۰/۲۱۸) + کانال ۸ در لبهٔ بالایی +
    # پایهٔ ۱۰ روی کفه (جلو ۹میلی از جلو، عقب ۸میلی از پشت).
    for gname, gx, cid in (('پاسنگ جلو', p.plinth_pilot_front, 'J-g1k'),
                           ('پاسنگ عقب', p.D - p.plinth_pilot_back, 'J-g2k')):
        for s, yy in (('چ', p.plinth_inset2),
                      ('ر', g.inner_w - p.plinth_inset2)):
            add(f'{cid}{s}', 'confirmat',
                f'{gname} ↔ کفه — پیچ عمودی در {fa_num(int(yy))} میلی‌متری',
                gname,
                [head(p.plinth_joint2_x, yy, face='5'),
                 HoleSpec(x=0.0, y=yy, dia=p.dowel_dia, depth=p.dowel_depth,
                          kind='pocket', face='4', z=p.t / 2)],
                'کفه', [HoleSpec(x=gx, y=yy, dia=p.pilot_dia,
                                 depth=p.pilot_depth, face='5')])

    # ── پشت‌بند ۱ ↔ کفه و پشت‌بند آخر ↔ سقف (سر پیچ روی لبهٔ نوار) ──
    # فایل واقعی روی نوار برای این پیچ‌ها سوراخی ندارد؛ فقط پایهٔ روی
    # کفه/سقف ماشین‌کاری می‌شود.
    for cid, strip_name, hname, hy in (
            ('J-p1k', 'پشت\u200cبند ۱', 'کفه', p.D - p.strip_pilot_y),
            (f'J-p{p.n_strips}k', f'پشت\u200cبند {fa_num(p.n_strips)}',
             'سقف', p.D - p.strip_pilot_y)):
        for s, yy in (('چ', 50.0), ('ر', g.inner_w - 50.0)):
            add(f'{cid}{s}', 'edge',
                f'{strip_name} ↔ {hname} — پیچ از لبهٔ نوار در '
                f'{fa_num(int(yy))} میلی‌متری',
                strip_name, [],
                hname,
                [HoleSpec(x=hy, y=yy, dia=p.pilot_dia, depth=p.pilot_depth,
                          face='6')])
    # شناسهٔ اتصال‌ها فقط عددی (۱، ۲، …) — به درخواست کارگاه تا برچسب
    # سوراخ‌ها در استودیو و روی فایل‌ها ساده و خوانا بماند.
    for i, c in enumerate(plan, 1):
        c.id = str(i)
    return plan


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
    tag: str = ''        # شناسهٔ اتصال (J…) یا ویژگی


@dataclass
class Panel:
    name: str
    length: float
    width: float
    thickness: float
    holes: list = field(default_factory=list)
    edges: tuple = (0, 0, 0, 0)   # نوار لبهٔ ۴ ضلع (برای CUT)
    cut_len: float | None = None  # ابعاد در لیست برش (BOM)؛ خالی = همان طول
    cut_w: float | None = None    # مثلاً طبقه در CUT شما ۵۸۱×۲۸۸ است ولی
                                  # روی دستگاه ۲۸۸×۵۸۱ چیده می‌شود


def build_panels(g: Dayan32Geometry, plan=None):
    """همهٔ ۱۵ قطعهٔ دایان۳۲؛ سوراخ‌های اتصال از طرح مشترک با برچسب
    شناسهٔ اتصال می‌آیند تا scx و مانیفست هیچ‌وقت از هم جدا نشوند."""
    p = g.p
    if plan is None:
        plan = build_connection_plan(g)
    panels = {}

    def add(name, length, width, t, fixed, cut=None):
        """قطعه با سوراخ‌های ثابت + سوراخ اتصال‌های همان قطعه (به ترتیب طرح)."""
        h = list(fixed)
        for c in plan:
            if c.a_name == name:
                for spec in c.a_holes:
                    h.append(_spec_to_hole(spec, c.id))
            if c.b_name == name:
                for spec in c.b_holes:
                    h.append(_spec_to_hole(spec, c.id))
        cl, cw = cut or (length, width)
        panels[name] = Panel(name, round(length, 2), round(width, 2), t, h,
                             cut_len=round(cl, 2), cut_w=round(cw, 2))

    # ترتیب قطعات = ترتیب فایل CUT واقعی شما (کفه ۰، وادار ۱ و ۲، درب ۳، …)
    # ── کفه: Length=عمق از جلو، Width=پهنا ──
    gr = Hole('groove', '6', x=p.D - (g.groove_z0 + p.groove_w / 2), y=g.inner_w,
              end_x=p.D - (g.groove_z0 + p.groove_w / 2), end_y=0,
              width=p.groove_w, depth=p.groove_d, tag='شیار پشت کار')
    add('کفه', p.D, g.inner_w, p.t, [gr])
    # ── وادار چپ/راست: Length=ارتفاع، Width=عمق از جلو (عین فایل واقعی) ──
    for wname in (W := 'وادار چپ', WR := 'وادار راست'):
        fixed = [
            # شیار پشت کار: عمودی، از ۶۸ تا ۱۹۹۲ در ۱۸میلی‌متری لبهٔ پشت
            Hole('groove', '6', x=g.groove_y1, y=p.D - (g.groove_z0 + p.groove_w / 2),
                 end_x=g.groove_y0,
                 end_y=p.D - (g.groove_z0 + p.groove_w / 2),
                 width=p.groove_w, depth=p.groove_d, tag='شیار پشت کار'),
        ]
        # ستون پایهٔ طبقه: جلو هم‌ردیف طبقه (۳۷)، عقب ۵۶میلی از پشت
        for hy in g.pin_heights():
            for py in (p.pin_front, p.D - p.pin_back):
                fixed.append(Hole('drill', '6', x=hy, y=py, dia=p.pin_dia,
                                  depth=p.pin_depth, tag='پایهٔ طبقه'))
        # علائم Ø2×2 صفحهٔ لولا: ۶۰میلی بالای هر لولا، ۲۰/۳۳میلی از جلو
        for hy in p.hinge_heights:
            for dx in (-p.hinge_mark_dx, p.hinge_mark_dx):
                for my in p.hinge_mark_dy:
                    fixed.append(Hole('drill', '6', x=hy + 60.0 + dx, y=my,
                                      dia=2.0, depth=2.0, tag='علامت لولا'))
        add(wname, p.H, p.D, p.t, fixed)
    # ── درب ۱: Length=ارتفاع، Width=پهنا ──
    fixed = []
    for hy in p.hinge_heights:
        fixed.append(Hole('drill', '5', x=hy, y=p.hinge_edge, dia=35.0,
                          depth=14.0, tag='کاسهٔ لولا'))
        for dx in (-p.hinge_screw_dx, p.hinge_screw_dx):
            fixed.append(Hole('drill', '5', x=hy + dx, y=26.0, dia=2.0,
                              depth=2.0, tag='علامت لولا'))
    add('درب ۱', g.door_h, g.door_w, p.t, fixed)
    # ── سقف: مثل کفه با ردیف‌های ۳۷/۳۰۰/۵۶۳ ──
    gr_t = Hole('groove', '6', x=p.D - (g.groove_z0 + p.groove_w / 2), y=g.inner_w,
                end_x=p.D - (g.groove_z0 + p.groove_w / 2), end_y=0,
                width=p.groove_w, depth=p.groove_d, tag='شیار پشت کار')
    add('سقف', p.D, g.inner_w, p.t, [gr_t])
    # ── طبقه‌ها: فقط طبقهٔ ثابت سوراخ دارد (عین فایل واقعی) ──
    add('طبقه ۱', g.inner_w, g.shelf_depth, p.t, [],
        cut=(g.shelf_depth, g.inner_w))
    for i in range(2, p.n_shelves + 1):
        add(f'طبقه {fa_num(i)}', g.inner_w, g.shelf_depth, p.t, [],
            cut=(g.shelf_depth, g.inner_w))
    # ── پشت‌بند ×۳ ──
    for k in range(1, p.n_strips + 1):
        add(f'پشت\u200cبند {fa_num(k)}', g.strip_h, g.inner_w, p.t, [],
            cut=(g.inner_w, g.strip_h))
    # ── پاسنگ ×۲ ──
    add('پاسنگ جلو', p.plinth, g.inner_w, p.t, [],
        cut=(g.inner_w, p.plinth))
    add('پاسنگ عقب', p.plinth, g.inner_w, p.t, [],
        cut=(g.inner_w, p.plinth))
    # ── پشت کار ۳میلی (بدون سوراخ — داخل شیار می‌لغزد) ──
    add('پشت کار', g.groove_y1 - g.groove_y0,
        g.inner_w + 2 * p.back_entry, p.t_back, [])
    return panels


def _spec_to_hole(spec: HoleSpec, tag: str) -> Hole:
    return Hole(kind=spec.kind, face=spec.face, x=spec.x, y=spec.y,
                z=spec.z, dia=spec.dia, depth=spec.depth, end_x=spec.end_x,
                end_y=spec.end_y, width=spec.width, tag=tag)


# ── ویرایش دستی مانیفست ───────────────────────────────────────────────

def _coerce_hole(d, where, errors):
    """سوراخِ ویرایش‌شدهٔ JSON → HoleSpec؛ خطاها کوتاه و فارسی."""
    if not isinstance(d, dict):
        errors.append(f'{where}: سوراخ باید آبجکت باشد')
        return None
    try:
        kind = d.get('kind') or 'drill'
        if kind not in ('drill', 'pocket', 'groove'):
            errors.append(f"{where}: kind نامعتبر «{kind}»")
            return None
        spec = HoleSpec(
            x=float(d.get('x', 0)), y=float(d.get('y', 0)),
            dia=float(d.get('dia', 0)), depth=float(d.get('depth', 0)),
            kind=kind, face=str(d.get('face') or '6'),
        )
        if d.get('z') is not None:
            spec.z = float(d['z'])
        if d.get('end_x') is not None:
            spec.end_x = float(d['end_x'])
        if d.get('end_y') is not None:
            spec.end_y = float(d['end_y'])
        if d.get('width') is not None:
            spec.width = float(d['width'])
        return spec
    except (TypeError, ValueError):
        errors.append(f'{where}: عدد نامعتبر در سوراخ')
        return None


def apply_connection_overrides(panels, plan, override):
    """ویرایش دستی مانیفست را روی طرح و قطعه‌ها اعمال می‌کند.

    override = فهرست اتصال‌ها (همان آرایهٔ connections مانیفست). هر شناسهٔ
    موجود جایگزین می‌شود؛ شناسهٔ تازه اضافه و غایب حذف می‌شود و سوراخ‌های
    scx با tag=شناسه از نو چیده می‌شوند. خروجی: (plan تازه، فهرست خطاها).
    """
    errors = []
    if not isinstance(override, list):
        return plan, ['connections باید آرایه باشد']
    known_parts = set(panels)
    seen = set()
    new_plan = []
    for idx, c in enumerate(override, 1):
        if not isinstance(c, dict):
            errors.append(f'اتصال {idx}: باید آبجکت باشد')
            continue
        cid = str(c.get('id') or '').strip()
        if not cid:
            errors.append(f'اتصال {idx}: بدون شناسه')
            continue
        if cid in seen:
            errors.append(f'{cid}: شناسه تکراری')
            continue
        seen.add(cid)
        kind = c.get('kind') or 'confirmat'
        if kind not in ('confirmat', 'edge'):
            errors.append(f'{cid}: kind نامعتبر')
            continue
        pa = c.get('part_a') or {}
        pb = c.get('part_b') or {}
        a_name = str(pa.get('name') or '').strip()
        b_name = str(pb.get('name') or '').strip()
        if a_name and a_name not in known_parts:
            errors.append(f'{cid}: قطعهٔ ناشناخته «{a_name}»')
            continue
        if b_name and b_name not in known_parts:
            errors.append(f'{cid}: قطعهٔ ناشناخته «{b_name}»')
            continue
        a_holes = [_coerce_hole(d, f'{cid}/part_a', errors)
                   for d in (pa.get('holes') or [])]
        b_holes = [_coerce_hole(d, f'{cid}/part_b', errors)
                   for d in (pb.get('holes') or [])]
        if any(h is None for h in a_holes + b_holes):
            continue
        new_plan.append(ConnPlan(cid, kind, str(c.get('desc') or ''),
                                 a_name=a_name, b_name=b_name,
                                 a_holes=[h for h in a_holes if h],
                                 b_holes=[h for h in b_holes if h]))
    if errors:
        return plan, errors
    # بازچینی سوراخ‌های اتصال روی قطعه‌ها؛ سوراخ‌های ثابت (شیار/پایه/علامت)
    # دست‌نخورده می‌مانند. سوراخ اتصال با تگِ شناسهٔ اتصال شناخته می‌شود —
    # هم شناسه‌های طرح قدیم و هم شناسه‌های ویرایش تازه حذف و از نو چیده
    # می‌شوند (شناسه‌ها عددی‌اند؛ به پیشوند واژه‌ای تکیه نمی‌کنیم).
    conn_tags = {c.id for c in plan} | seen
    for panel in panels.values():
        panel.holes = [h for h in panel.holes if h.tag not in conn_tags]
    for c in new_plan:
        for spec in c.a_holes:
            if c.a_name:
                panels[c.a_name].holes.append(_spec_to_hole(spec, c.id))
        for spec in c.b_holes:
            if c.b_name:
                panels[c.b_name].holes.append(_spec_to_hole(spec, c.id))
    return new_plan, []


def plan_to_connections(plan):
    """مانیفست اتصال‌ها از طرح مشترک؛ همان شکلی که شما ویرایش می‌کنید."""
    conns = []

    def holes_out(specs):
        out = []
        for s in specs:
            d = {'x': round(s.x, 2), 'y': round(s.y, 2),
                 'dia': round(s.dia, 2), 'depth': round(s.depth, 2),
                 'kind': s.kind, 'face': s.face}
            if s.kind == 'pocket' and s.z is not None:
                d['z'] = round(s.z, 2)
            if s.kind == 'groove':
                if s.end_x is not None:
                    d['end_x'] = round(s.end_x, 2)
                if s.end_y is not None:
                    d['end_y'] = round(s.end_y, 2)
                if s.width is not None:
                    d['width'] = round(s.width, 2)
            out.append(d)
        return out

    for c in plan:
        conns.append({
            'id': c.id, 'kind': c.kind, 'desc': c.desc,
            'part_a': {'name': c.a_name, 'holes': holes_out(c.a_holes)},
            'part_b': {'name': c.b_name, 'holes': holes_out(c.b_holes)},
        })
    return conns


# ── نویسنده‌های XML (همان قالب dr-cut.py) ─────────────────────────────

N = '\n            '


def machining_xml(holes):
    out = ''
    for h in holes:
        # صفت‌های غایب (قطر/عمق/انتها) عین فایل مبدأ حذف می‌شوند — رفع
        # از r64: سوراخ‌های آرشیو می‌توانند صفت نداشته باشند
        if h.kind == 'drill':
            dia = f' Diameter="{fnum(h.dia)}"' if h.dia is not None else ''
            dep = f' Depth="{fnum(h.depth)}"' if h.depth is not None else ''
            out += (f'<Machining Type="2" IsGenCode="2" Face="{h.face}" '
                    f'X="{fnum(h.x)}" Y="{fnum(h.y)}"{dia}{dep} />{N}')
        elif h.kind == 'pocket':
            z = f' Z="{fnum(h.z)}"' if h.z is not None else ''
            dia = f' Diameter="{fnum(h.dia)}"' if h.dia is not None else ''
            dep = f' Depth="{fnum(h.depth)}"' if h.depth is not None else ''
            out += (f'<Machining Type="1" IsGenCode="2" Face="{h.face}" '
                    f'X="{fnum(h.x)}" Y="{fnum(h.y)}"{z}{dia}{dep} />{N}')
        elif h.kind == 'groove':
            endx = f' EndX="{fnum(h.end_x)}"' if h.end_x is not None else ''
            endy = f' EndY="{fnum(h.end_y)}"' if h.end_y is not None else ''
            wid = f' Width="{fnum(h.width)}"' if h.width is not None else ''
            dep = f' Depth="{fnum(h.depth)}"' if h.depth is not None else ''
            out += (f'<Machining Type="4" IsGenCode="2" Face="{h.face}" '
                    f'X="{fnum(h.x)}" Y="{fnum(h.y)}" Z="0"'
                    f'{endx}{endy} EndZ="0"{wid}{dep} ToolOffset="中"/>{N}')
    return out


def panel_id(panel: Panel, fid: str, idx: int) -> str:
    """شناسهٔ قطعه مثل فایل واقعی: 32.60.200.600.0x288.0.0 (یک اعشار) —
    بر پایهٔ ابعاد لیست برش (BOM)."""
    return f'{fid}.{panel.cut_len:.1f}x{panel.cut_w:.1f}.{idx}'


def panel_scx(panel: Panel, fid: str, idx: int) -> str:
    ident = panel_id(panel, fid, idx)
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
    for i, (ln, wd, name, code) in enumerate(items):
        shapes += (f'\n        <Shape   Name="{i}" X="{ln:.1f}" '
                   f'Y="{wd:.1f}" Turn="true" Grain="" Order="" Count="1" '
                   f'F2="{name}" F3="{code}" F4="" F5="" F26="" '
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


def generate_dayan32(params: Dayan32Params | None = None, fid: str = '32.60.200',
                     override_connections=None):
    """تولید کامل: دیکشنری فایل‌ها (نام → متن) + مانیفست اتصال‌ها.

    override_connections = ویرایش دستی شما (آرایهٔ connections)؛ خطاهای
    اعتبارسنجی در manifest['override_errors'] می‌آیند و فایل‌ها بدون اورراید
    تولید می‌شوند."""
    g = Dayan32Geometry(params or Dayan32Params())
    plan = build_connection_plan(g)
    panels = build_panels(g, plan)
    overridden = False
    override_errors = []
    if override_connections:
        plan, override_errors = apply_connection_overrides(
            panels, plan, override_connections)
        if not override_errors:
            overridden = True

    files = {}
    for i, (name, panel) in enumerate(panels.items()):
        ident = panel_id(panel, fid, i)
        files[f'{ident}.scx'] = panel_scx(panel, fid, i)

    mel = [(pn.cut_len, pn.cut_w, name, panel_id(pn, fid, i))
           for i, (name, pn) in enumerate(panels.items()) if pn.thickness == 16]
    hdf = [(pn.cut_len, pn.cut_w, name, panel_id(pn, fid, i))
           for i, (name, pn) in enumerate(panels.items()) if pn.thickness == 3]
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
            'bottom_rows': sorted(g.bottom_rows()),
            'top_rows': sorted(g.top_rows()),
            'shelf_rows': sorted(g.shelf_rows()),
            'pin_heights': g.pin_heights(),
        },
        'rule': 'هر اتصال = ۳ سوراخ: ۲ روی یک قطعه + ۱ روی قطعهٔ عمود (پیچ الیت)',
        'connections': plan_to_connections(plan),
        'panels': {n_: {'length': pn.length, 'width': pn.width,
                        'thickness': pn.thickness,
                        'holes': len(pn.holes)}
                   for n_, pn in panels.items()},
        'overridden': overridden,
    }
    if override_errors:
        manifest['override_errors'] = override_errors
    return files, manifest


def write_output(out_dir: str, params: Dayan32Params | None = None,
                 fid: str = '32.60.200',
                 override_connections=None) -> str:
    """نوشتن فایل‌ها در پوشه؛ مسیر مانیفست را برمی‌گرداند."""
    files, manifest = generate_dayan32(params, fid, override_connections)
    os.makedirs(out_dir, exist_ok=True)
    for name, text in files.items():
        enc = 'utf-16' if name.endswith('.CUT') else 'utf-8'
        with open(os.path.join(out_dir, name), 'w', encoding=enc) as fh:
            fh.write(text)
    mpath = os.path.join(out_dir, 'connections.json')
    with open(mpath, 'w', encoding='utf-8') as fh:
        json.dump(manifest, fh, ensure_ascii=False, indent=2)
    return mpath
