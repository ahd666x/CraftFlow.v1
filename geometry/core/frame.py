# -*- coding: utf-8 -*-
"""فریم جهانی قطعه — نگاشت یک‌دستی مختصات محلی scx به فضای جهانی.

انتقال‌یافته از product/drill_studio.py (r58) تا هستهٔ هندسی بدون وابستگی به
Django به آن دسترسی داشته باشد؛ drill_studio این نام‌ها را دوباره صادر
می‌کند و importهای قدیمی (drill_archive و تست‌ها) دست‌نخورده می‌مانند.

مبنا: گوشهٔ پایین-عقب بدنه؛ x به راست (پهنا)، y به بالا (ارتفاع)،
z به جلو (عمق) — همان نمای سه‌بعدی فعلی.

نکتهٔ چهره‌ها (face) در scx — عین چیدمان کارگاه: ۵/۶ دو صورت بزرگ
(۶ در جهت +n6)، ۳/۴ تهِ طول (۴ سر u=0)، ۱/۲ تهِ پهنا (۲ سر v=0).
همهٔ مقادیر میلی‌متر.
"""

from __future__ import annotations

# فاصلهٔ مجاز جفت‌شدن اتصال (میلی‌متر)؛ فایل‌های واقعی کارگاه خودشان ~۱میلی‌متر
# لقی دارند (پایهٔ پاسنگ جلو ۹میلی مقابل کانال ۸میلی) — عمداً مستند در r53.
PASS_TOL_MM = 1.5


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
        کاربرد دارد: جای محور کانال روی صفحهٔ لبه، در جهت ضخامت قطعه.
        برای صورت‌های لبه (۱..۴) مختصات u/v خودِ جای لبه را می‌دهد؛ فقط
        آفست ضخامت اضافه می‌شود — جابه‌جایی دوبارهٔ L/2 نشتِ r53 بود."""
        p = self._at(u, v)
        t = self.t
        off = (z_off - t / 2) if z_off is not None else 0.0
        if face == '6':
            for i in range(3):
                p[i] += self.n6[i] * (t / 2)
        elif face == '5':
            for i in range(3):
                p[i] -= self.n6[i] * (t / 2)
        elif face == '3':      # سر u=L — نقطه روی همین لبه
            for i in range(3):
                p[i] += self.n6[i] * off
        elif face == '4':      # سر u=0
            for i in range(3):
                p[i] += self.n6[i] * off
        elif face == '1':      # سر v=Wd
            for i in range(3):
                p[i] += self.n6[i] * off
        elif face == '2':      # سر v=0
            for i in range(3):
                p[i] += self.n6[i] * off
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

    def point(self, u, v):
        """نقطهٔ میانی-ضخامتِ مختصات محلی (u, v) در فضای جهانی."""
        return self._at(u, v)

    def inv_project(self, world_pt):
        """وارونهٔ point(): نقطهٔ جهانی → مختصات محلی (u, v) روی صفحهٔ میانی.
        سازوکار مشترک قواعد joint و part_ref: مختصات جهانیِ هدف (مثلاً خط
        اتصال) به مختصات محلی سوراخ بازمی‌گردد."""
        d = [world_pt[i] - self.pos[i] for i in range(3)]
        u = self.L / 2 + sum(d[i] * self.u_hat[i] for i in range(3))
        v = self.Wd / 2 + sum(d[i] * self.v_hat[i] for i in range(3))
        return u, v

    def as_dict(self):
        return {'name': self.name, 'pos': [round(v, 1) for v in self.pos],
                'size': [round(v, 1) for v in self.size],
                'u_hat': [round(v, 3) for v in self.u_hat],
                'v_hat': [round(v, 3) for v in self.v_hat],
                'n6': [round(v, 3) for v in self.n6]}


def box_size(u_hat, lu, v_hat, lv, n6, t):
    """اندازهٔ جعبهٔ جهانی از امتداد هر محور — همان _box سابق drill_archive."""
    size = [0.0, 0.0, 0.0]
    for hat, d in ((u_hat, lu), (v_hat, lv), (n6, t)):
        k = max(range(3), key=lambda i: abs(hat[i]))
        size[k] = d
    return tuple(size)


def hole_world(frame: Frame, h) -> dict:
    """نقطهٔ ورود + جهت محور + عمق یک سوراخ scx در فضای جهانی.

    h هر شیئی با صفات kind/face/x/y/dia/depth/z/width/end_x/end_y/tag است —
    ArcHole آرشیو، Hole دایان۳۲ و سوراخ حل‌شدهٔ نقشه همه با همین کار می‌کنند."""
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


def point_line_dist(pt, base, direction):
    """فاصلهٔ نقطه از خط (نقطهٔ base با جهت direction) — سنجش جفت‌شدن اتصال."""
    d = _unit(*direction)
    v = [pt[i] - base[i] for i in range(3)]
    cross = [v[1] * d[2] - v[2] * d[1],
             v[2] * d[0] - v[0] * d[2],
             v[0] * d[1] - v[1] * d[0]]
    return (cross[0] ** 2 + cross[1] ** 2 + cross[2] ** 2) ** 0.5


# نام قدیمی (drill_archive همین را import می‌کرد)
_point_line_dist = point_line_dist
