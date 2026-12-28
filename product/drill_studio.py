# -*- coding: utf-8 -*-
"""استودیو اسمبل سوراخ‌کاری — بارگذاری محصول واقعی و اصلاح شمارهٔ سوراخ‌ها.

صفحهٔ استودیو اسمبل برای محصولی که خانوادهٔ سوراخ‌کاری دارد، به‌جای رسپیِ
از-صفر، قطعه‌ها و سوراخ‌ها و شمارهٔ اتصال‌های همان محصول را لود می‌کند تا
طراح فقط سوراخ‌های اشتباه‌شماره‌گذاری‌شده را اصلاح کند.

هر قطعه یک «فریم جهانی» دارد: مکان و اندازهٔ باکس در فضای کابینت (مبنا
گوشهٔ پایین-عقب؛ x به راست، y به بالا، z به جلو — همان نمای سه‌بعدی) به‌همراه
جهت محورهای u/v همان قطعه در فایل scx. با همین فریم، هر سوراخ scx به نقطهٔ
ورود و جهت محور در فضای جهانی تبدیل می‌شود و درستی جفت‌شدن دو سر اتصال
(کانال لبهٔ قطعهٔ اول ↔ پایهٔ قطعهٔ عمود) عددها می‌شود: فاصلهٔ میلی‌متری
نقطهٔ ورود پایه از خط محور کانال. اتصال هم‌راستا ≈ صفر؛ سوراخ
اشتباه‌شماره‌گذاری‌شده فاصلهٔ بزرگ می‌گیرد و در استودیو علامت می‌خورد.

نکتهٔ چهره‌ها (face) در scx — عین چیدمان کارگاه: ۵/۶ دو صورت بزرگ، ۳/۴ تهِ
طول (۴ سر u=0)، ۱/۲ تهِ پهنا (۲ سر v=0). نگاشت به جهت جهانی در PANEL_FRAMES
برای هر قطعه صریح است؛ فقط برای نمایش و سنجش جفت‌شدن است و در فایل scx
هیچ تأثیری ندارد (خروجی scx همان r53 می‌ماند).
"""

from __future__ import annotations

from .drill_store import (DRILL_FAMILY_DAYAN32, dims_for, fid_for,
                          params_for)
from .drillgen import (ConnPlan, Dayan32Geometry, Dayan32Params,
                       apply_connection_overrides, build_connection_plan,
                       build_panels, fa_num)

# فاصلهٔ مجاز جفت‌شدن (میلی‌متر)؛ فایل‌های واقعی کارگاه خودشان ~۱میلی‌متر
# لقی دارند (پایهٔ پاسنگ جلو ۹میلی مقابل کانال ۸میلی) — عمداً مستند در r53.
PASS_TOL_MM = 1.5


def _vec(a, b):
    return [round(a, 1), round(b, 1)]


def _unit(dx, dy, dz):
    n = (dx * dx + dy * dy + dz * dz) ** 0.5 or 1.0
    return [dx / n, dy / n, dz / n]


class Frame:
    """فریم جهانی یک قطعه: باکس + محورهای u/v + نرمال صورت ۶.

    entry(u, v, face, z_off) نقطهٔ ورود سوراخ و axis(face) جهت محور ماشین‌کاری
    (به داخل قطعه) را در فضای جهانی می‌دهد."""

    def __init__(self, name, pos, size, u_hat, v_hat, n6):
        self.name = name
        self.pos = list(pos)
        self.size = list(size)
        self.u_hat = list(u_hat)
        self.v_hat = list(v_hat)
        self.n6 = list(n6)

    @property
    def L(self):
        return self.size[0] * abs(self.u_hat[0]) + self.size[1] * abs(self.u_hat[1]) \
            + self.size[2] * abs(self.u_hat[2])

    @property
    def Wd(self):
        return self.size[0] * abs(self.v_hat[0]) + self.size[1] * abs(self.v_hat[1]) \
            + self.size[2] * abs(self.v_hat[2])

    @property
    def t(self):
        return self.size[0] * abs(self.n6[0]) + self.size[1] * abs(self.n6[1]) \
            + self.size[2] * abs(self.n6[2])

    def _at(self, u, v):
        L, Wd = self.L, self.Wd
        return [self.pos[i] + (u - L / 2) * self.u_hat[i]
                + (v - Wd / 2) * self.v_hat[i] for i in range(3)]

    def entry(self, u, v, face, z_off=None):
        """نقطهٔ ورود سوراخ روی صورت مشخص‌شده.

        off (اختلاف z_off از وسط ضخامت) فقط برای سوراخ‌های لبه‌ای (۱..۴)
        کاربرد دارد: جای محور کانال روی صفحهٔ لبه، در جهت ضخامت قطعه."""
        p = self._at(u, v)
        t = self.t
        off = (z_off - t / 2) if z_off is not None else 0.0
        if face == '6':
            for i in range(3):
                p[i] += self.n6[i] * (t / 2)
        elif face == '5':
            for i in range(3):
                p[i] -= self.n6[i] * (t / 2)
        elif face == '3':      # سر u=L
            for i in range(3):
                p[i] += self.u_hat[i] * (self.L / 2) + self.n6[i] * off
        elif face == '4':      # سر u=0
            for i in range(3):
                p[i] += self.u_hat[i] * (-self.L / 2) + self.n6[i] * off
        elif face == '1':      # سر v=Wd
            for i in range(3):
                p[i] += self.v_hat[i] * (self.Wd / 2) + self.n6[i] * off
        elif face == '2':      # سر v=0
            for i in range(3):
                p[i] += self.v_hat[i] * (-self.Wd / 2) + self.n6[i] * off
        return [round(x, 2) for x in p]

    def axis(self, face):
        """جهت محور ماشین‌کاری (به داخل قطعه) برای هر شمارهٔ صورت."""
        if face == '6':
            return [-c for c in self.n6]
        if face == '5':
            return list(self.n6)
        if face == '3':
            return [-c for c in self.u_hat]
        if face == '4':
            return list(self.u_hat)
        if face == '1':
            return [-c for c in self.v_hat]
        if face == '2':
            return list(self.v_hat)
        return [0.0, 1.0, 0.0]

    def as_dict(self):
        return {'name': self.name, 'pos': [round(v, 1) for v in self.pos],
                'size': [round(v, 1) for v in self.size],
                'u_hat': [round(v, 3) for v in self.u_hat],
                'v_hat': [round(v, 3) for v in self.v_hat],
                'n6': [round(v, 3) for v in self.n6]}


def panel_frames(g: Dayan32Geometry):
    """فریم جهانی ۱۵ قطعهٔ دایان۳۲ — مکان عین هندسهٔ همان مولد."""
    p = g.p
    W, H, D, t = p.W, p.H, p.D, p.t
    inner_w = g.inner_w
    y_bot_c = g.bottom_y0 + t / 2          # مرکز کفه
    y_top_c = g.top_y0 + t / 2             # مرکز سقف
    centers = g.strip_centers()

    # وادارها: u به بالا، v از جلو (v=0 → z=D)؛ صورت ۶ = صورت داخلی
    side_u = (0.0, 1.0, 0.0)
    side_v = (0.0, 0.0, -1.0)
    frames = {
        'وادار چپ': Frame('وادار چپ', (t / 2, H / 2, D / 2), (t, H, D),
                          side_u, side_v, (1.0, 0.0, 0.0)),
        'وادار راست': Frame('وادار راست', (W - t / 2, H / 2, D / 2), (t, H, D),
                            side_u, side_v, (-1.0, 0.0, 0.0)),
        # کفه/سقف: u از جلو به عقب (u=0 → z=D)، v از چپ؛ صورت ۶ کفه = بالا،
        # صورت ۶ سقف = پایین (شیار به سمت داخل باز است)
        'کفه': Frame('کفه', (W / 2, y_bot_c, D / 2), (inner_w, t, D),
                     (0.0, 0.0, -1.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)),
        'سقف': Frame('سقف', (W / 2, y_top_c, D / 2), (inner_w, t, D),
                     (0.0, 0.0, -1.0), (1.0, 0.0, 0.0), (0.0, -1.0, 0.0)),
        # طبقهٔ ثابت: u از چپ، v از جلو؛ صورت ۵ = پایین (راننده از زیر)
        'طبقه ۱': Frame('طبقه ۱', (W / 2, p.fixed_shelf_y,
                                   D - g.shelf_depth / 2),
                        (inner_w, t, g.shelf_depth),
                        (1.0, 0.0, 0.0), (0.0, 0.0, -1.0), (0.0, 1.0, 0.0)),
        # پشت‌بندها: u به بالا از کف نوار، v از چپ؛ صورت ۵ = رو به داخل
        **{f'پشت\u200cبند {fa_num(k)}': Frame(
            f'پشت\u200cبند {fa_num(k)}', (W / 2, centers[k - 1], t / 2),
            (inner_w, g.strip_h, t),
            (0.0, 1.0, 0.0), (1.0, 0.0, 0.0), (0.0, 0.0, -1.0))
            for k in range(1, p.n_strips + 1)},
        # پاسنگ‌ها: u از بام (کانال لبهٔ بالا)، v از چپ؛ صورت ۵ پاسنگ جلو =
        # صورت جلو (راننده از بیرون)، پاسنگ عقب = صورت پشت
        'پاسنگ جلو': Frame('پاسنگ جلو', (W / 2, p.plinth / 2, D - t / 2),
                           (inner_w, p.plinth, t),
                           (0.0, -1.0, 0.0), (1.0, 0.0, 0.0),
                           (0.0, 0.0, -1.0)),
        'پاسنگ عقب': Frame('پاسنگ عقب', (W / 2, p.plinth / 2, t / 2),
                           (inner_w, p.plinth, t),
                           (0.0, -1.0, 0.0), (1.0, 0.0, 0.0),
                           (0.0, 0.0, 1.0)),
        # درب: u به بالا، v از لبهٔ لولا (چپ)؛ صورت ۵ = صورت جلو
        'درب ۱': Frame('درب ۱', (W / 2, p.plinth + g.door_h / 2, D + t / 2),
                       (W, g.door_h, t),
                       (0.0, 1.0, 0.0), (1.0, 0.0, 0.0), (0.0, 0.0, -1.0)),
        # پشت کار: بدون سوراخ؛ فقط برای نمایش
        'پشت کار': Frame('پشت کار',
                         (W / 2, (g.groove_y0 + g.groove_y1) / 2,
                          g.groove_z0 + p.t_back / 2),
                         (inner_w + 2 * p.back_entry,
                          g.groove_y1 - g.groove_y0, p.t_back),
                         (1.0, 0.0, 0.0), (0.0, 1.0, 0.0),
                         (0.0, 0.0, 1.0)),
    }
    # طبقه‌های شناور: روی پایه‌ها؛ فقط نمایش (سوراخی ندارند)
    pins = g.pin_heights()
    float_rows = [pins[2], pins[5], pins[-1]][:max(p.n_shelves - 1, 0)]
    for i in range(2, p.n_shelves + 1):
        y = float_rows[i - 2] + 8.0 if i - 2 < len(float_rows) else \
            g.shelf_centers()[i - 1]
        frames[f'طبقه {fa_num(i)}'] = Frame(
            f'طبقه {fa_num(i)}', (W / 2, y, D - g.shelf_depth / 2),
            (inner_w, t, g.shelf_depth),
            (1.0, 0.0, 0.0), (0.0, 0.0, -1.0), (0.0, 1.0, 0.0))
    return frames


def hole_world(frame: Frame, h) -> dict:
    """نقطهٔ ورود + جهت محور + عمق یک سوراخ scx در فضای جهانی."""
    z_off = getattr(h, 'z', None)
    if z_off is None and getattr(h, 'kind', '') == 'pocket':
        z_off = frame.t / 2
    entry = frame.entry(h.x, h.y, str(h.face), z_off)
    return {'x': round(h.x, 2), 'y': round(h.y, 2),
            'face': str(h.face), 'kind': h.kind,
            'dia': round(h.dia, 2) if h.dia is not None else None,
            'depth': round(h.depth, 2) if h.depth is not None else None,
            'z': round(z_off, 2) if z_off is not None else None,
            'width': round(h.width, 2) if h.width is not None else None,
            'end_x': round(h.end_x, 2) if h.end_x is not None else None,
            'end_y': round(h.end_y, 2) if h.end_y is not None else None,
            'tag': getattr(h, 'tag', ''),
            'world': entry, 'dir': frame.axis(str(h.face))}


def _point_line_dist(pt, base, direction):
    d = _unit(*direction)
    v = [pt[i] - base[i] for i in range(3)]
    cross = [v[1] * d[2] - v[2] * d[1],
             v[2] * d[0] - v[0] * d[2],
             v[0] * d[1] - v[1] * d[0]]
    return (cross[0] ** 2 + cross[1] ** 2 + cross[2] ** 2) ** 0.5


def pair_distance(conn: ConnPlan, frames) -> float | None:
    """فاصلهٔ جفت‌شدن اتصال کامل ۲+۱: ورود پایهٔ قطعهٔ دوم تا خط محور
    کانال لبهٔ قطعهٔ اول. kind='edge' یا بدون کانال → None (سنجش ندارد)."""
    if conn.kind != 'confirmat' or not conn.a_name or not conn.b_name:
        return None
    channel = next((h for h in conn.a_holes if h.kind == 'pocket'), None)
    pilot = next((h for h in conn.b_holes if h.kind == 'drill'
                  and h.dia and h.dia < 13.0), None)
    if channel is None or pilot is None:
        return None
    fa = frames.get(conn.a_name)
    fb = frames.get(conn.b_name)
    if fa is None or fb is None:
        return None
    z_a = channel.z if channel.z is not None else fa.t / 2
    base = fa.entry(channel.x, channel.y, str(channel.face), z_a)
    pb = hole_world(fb, pilot)
    return round(_point_line_dist(pb['world'], base, fa.axis(str(channel.face))), 2)


def connection_status(plan, frames) -> dict:
    """شناسهٔ اتصال → وضعیت جفت‌شدن (فاصلهٔ میلی‌متری + تیک/هشدار)."""
    out = {}
    for c in plan:
        d = pair_distance(c, frames)
        if d is None:
            out[c.id] = {'dist_mm': None, 'ok': True}
        else:
            out[c.id] = {'dist_mm': d, 'ok': d <= PASS_TOL_MM}
    return out


def studio_payload(product) -> dict:
    """پیلود کامل استودیو برای محصول واقعی: قطعه‌ها با فریم و سوراخ‌های
    جهانی + اتصال‌ها با وضعیت جفت‌شدن. ویرایش ذخیره‌شده (درصدد وجود) اعمال
    می‌شود؛ خطاهای آن هم در پیلود می‌آید تا صفحه صادقانه هشدار بدهد."""
    params, errors = params_for(product)
    if errors:
        return {'ok': False, 'errors': errors}
    W_cm, D_cm, H_cm, _ = dims_for(product)
    g = Dayan32Geometry(params)
    plan = build_connection_plan(g)
    panels = build_panels(g, plan)
    override = (product.drill_connections
                if isinstance(product.drill_connections, list) else None)
    override_errors = []
    if override:
        plan, override_errors = apply_connection_overrides(panels, plan, override)
    frames = panel_frames(g)

    status = connection_status(plan, frames)
    conns = []
    for c in plan:
        conns.append({
            'id': c.id, 'kind': c.kind, 'desc': c.desc,
            'part_a': {'name': c.a_name,
                       'holes': [hole_world(frames[c.a_name], h)
                                 for h in c.a_holes if c.a_name in frames]},
            'part_b': {'name': c.b_name,
                       'holes': [hole_world(frames[c.b_name], h)
                                 for h in c.b_holes if c.b_name in frames]},
            'status': status.get(c.id, {'dist_mm': None, 'ok': True}),
        })

    panel_list = []
    for name, pn in panels.items():
        fr = frames.get(name)
        holes = [hole_world(fr, h) for h in pn.holes] if fr else []
        panel_list.append({
            'name': name,
            'length': pn.length, 'width': pn.width, 'thickness': pn.thickness,
            'pos': fr.pos if fr else [0, 0, 0],
            'size': fr.size if fr else [pn.length, pn.width, pn.thickness],
            'u_hat': fr.u_hat if fr else [1, 0, 0],
            'v_hat': fr.v_hat if fr else [0, 1, 0],
            'n6': fr.n6 if fr else [0, 0, 1],
            'holes': holes,
        })

    bad = [cid for cid, s in status.items() if not s['ok']]
    return {
        'ok': True,
        'family': DRILL_FAMILY_DAYAN32,
        'fid': fid_for(W_cm, D_cm, H_cm),
        'bounds': {'w': g.p.W, 'h': g.p.H, 'd': g.p.D},
        'panels': panel_list,
        'connections': conns,
        'status': {'total': len(conns),
                   'bad': bad,
                   'bad_count': len(bad)},
        'overridden': bool(override),
        'override_errors': override_errors,
    }
