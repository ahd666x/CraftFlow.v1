# -*- coding: utf-8 -*-
"""ویژگی‌های هندسی هر مؤلفهٔ فیزیکی (§۵) — بدون هیچ نگاه به نام.

features(component) →
    n_vertices/n_faces، bbox، مساحت، حجم (قضیهٔ واگرایی)، مرکز هندسی،
    نسبت وجه‌های تخت (planarity)، آب‌بندی (هر یال دقیقاً دو وجه)،
    OBB با PCA (فریم محلی + ابعاد مرتب‌شده + مبدأ)، ضخامت، تراکم.

فریم OBB برای مختصات محلی سوراخ‌ها استفاده می‌شود (holes.py) و
چون تطبیق همهٔ چرخش‌های مجاز را می‌آزماید، جهت دلبخواهی محورهای
PCA مشکل نیست — مهم ثبات آن روی هندسه است، نه نام گروه.
"""

from __future__ import annotations

import math


def _dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def _sub(a, b):
    return [x - y for x, y in zip(a, b)]


def _mul(a, s):
    return [x * s for x in a]


def _norm(a):
    n = math.sqrt(sum(x * x for x in a)) or 1.0
    return [x / n for x in a]


def _cross(a, b):
    return [a[1] * b[2] - a[2] * b[1],
            a[2] * b[0] - a[0] * b[2],
            a[0] * b[1] - a[1] * b[0]]


def _tri_area(a, b, c):
    n = _cross(_sub(b, a), _sub(c, a))
    return math.sqrt(sum(x * x for x in n)) / 2.0


def _fan_tris(face):
    """چندضلعی → مثلث‌ها (fan)."""
    return [(face[0], face[i], face[i + 1])
            for i in range(1, len(face) - 1)]


def _face_normal(verts, f):
    n = _cross(_sub(verts[f[1]], verts[f[0]]), _sub(verts[f[2]], verts[f[0]]))
    ln = math.sqrt(sum(x * x for x in n))
    return _norm(n) if ln > 1e-12 else None


def _jacobi_eig(a):
    """مقادیر/بردارهای ویژهٔ ماتریس متقارن ۳×۳ (ژاکوبی NR).

    a ویرایش می‌شود؛ خروجی: (diag, v) — ستون‌های v بردارهای ویژه‌اند و
    diag[i] = a[i][i] مقدار ویژهٔ همان ستون."""
    v = [[1.0 if i == j else 0.0 for j in range(3)] for i in range(3)]
    for _ in range(60):
        off = abs(a[0][1]) + abs(a[0][2]) + abs(a[1][2])
        if off < 1e-13:
            break
        for p in range(3):
            for q in range(p + 1, 3):
                if abs(a[p][q]) < 1e-30:
                    continue
                # NR: چرخشی که a[p][q] را صفر می‌کند
                th = (a[q][q] - a[p][p]) / (2 * a[p][q])
                t = (1.0 if th >= 0 else -1.0) / (
                    abs(th) + math.sqrt(th * th + 1.0))
                c = 1.0 / math.sqrt(t * t + 1.0)
                s = t * c
                app, aqq = a[p][p], a[q][q]
                a[p][p] = app - t * a[p][q]
                a[q][q] = aqq + t * a[p][q]
                a[p][q] = a[q][p] = 0.0
                for k in range(3):
                    if k == p or k == q:
                        continue
                    akp, akq = a[k][p], a[k][q]
                    a[k][p] = a[p][k] = c * akp - s * akq
                    a[k][q] = a[q][k] = s * akp + c * akq
                for k in range(3):
                    vkp, vkq = v[k][p], v[k][q]
                    v[k][p] = c * vkp - s * vkq
                    v[k][q] = s * vkp + c * vkq
    return [a[i][i] for i in range(3)], v


def _hull2d(points):
    """پوش محدب دوبعدی (زنجیرهٔ مونوتون اندرو)."""
    pts = sorted(set(points))
    if len(pts) <= 2:
        return pts

    def cr(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    lower = []
    for p in pts:
        while len(lower) >= 2 and cr(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)
    upper = []
    for p in reversed(pts):
        while len(upper) >= 2 and cr(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)
    return lower[:-1] + upper[:-1]


def _refine_pair(verts, axes, i, j):
    """بهترین چرخش صفحهٔ (محور i، محور j) — کمینهٔ مساحت طرح‌وارثه.

    جستجوی زاویه روی پوش محدب (گام درشت ۰.۵° + دوبخشی تا ۰.۰۰۱°)؛ قاب
    را روی لبه‌های واقعی قطعه قفل می‌کند تا PCA در ابعاد نزدیک‌به‌هم
    (۴۰۰×۳۸۴) ناآرام نکند."""
    ai, aj = axes[i], axes[j]
    p2 = [(_dot(v, ai), _dot(v, aj)) for v in verts]
    hull = _hull2d([(round(x, 3), round(y, 3)) for x, y in p2])
    if len(hull) < 3:
        return list(axes)

    def area(theta):
        c, s = math.cos(theta), math.sin(theta)
        xs = [x * c + y * s for x, y in hull]
        ys = [-x * s + y * c for x, y in hull]
        return (max(xs) - min(xs)) * (max(ys) - min(ys))

    best_deg, best_a = 0.0, area(0.0)
    for deg in range(0, 900, 5):          # ۰..۹۰ درجه، گام ۰.۵
        a = area(math.radians(deg / 10.0))
        if a < best_a:
            best_a, best_deg = a, deg / 10.0
    lo, hi = best_deg - 0.5, best_deg + 0.5
    for _ in range(40):                    # دوبخشی تا ~۰.۰۰۱°
        m1 = lo + (hi - lo) / 3
        m2 = hi - (hi - lo) / 3
        if area(math.radians(m1)) <= area(math.radians(m2)):
            hi = m2
        else:
            lo = m1
    th = math.radians((lo + hi) / 2)
    c, s = math.cos(th), math.sin(th)
    out = list(axes)
    out[i] = _norm([ai[k] * c + aj[k] * s for k in range(3)])
    out[j] = _norm([-ai[k] * s + aj[k] * c for k in range(3)])
    return out


def _refine_axes(verts, axes):
    """فرود مختصات چرخش‌های کالیپر حول هر سه محور (دو دور).

    هر گام، چرخشِ صفحهٔ هر جفت محور را حول محور سوم بهینه می‌کند تا
    حجم OBB کمینه شود؛ برای تخته‌های جعبه‌ای به قابِ دقیق هم‌می‌شود."""
    ax = list(axes)
    for _ in range(2):
        for i, j in ((0, 1), (1, 2), (0, 2)):
            ax = _refine_pair(verts, ax, i, j)
    # متعامدسازی نهایی
    a0 = _norm(ax[0])
    a1 = _norm(_sub(ax[1], _mul(a0, _dot(ax[1], a0))))
    a2 = _cross(a0, a1)
    return [a0, a1, a2]


def _pca_axes(vertices):
    """محورهای اصلی ابر نقاط — ژاکوبی روی کوواریانس.

    خروجی: سه بردار یکه متعامد به ترتیب بیشترین پراکندگی؛ برای صفحه‌های
    متقارن (تختهٔ مربعی) محور داخل صفحه دلبخواهی است — تطبیق بعدی همهٔ
    چرخش‌های D4 را می‌آزماید، پس ثباتِ روی هندسه کافی است."""
    n = len(vertices)
    if n < 3:
        return None
    c = [sum(v[i] for v in vertices) / n for i in range(3)]
    a = [[0.0] * 3 for _ in range(3)]
    for v in vertices:
        d = [v[i] - c[i] for i in range(3)]
        for i in range(3):
            for j in range(3):
                a[i][j] += d[i] * d[j]
    for i in range(3):
        for j in range(3):
            a[i][j] /= n
    eig, vecs = _jacobi_eig(a)
    order = sorted(range(3), key=lambda i: -eig[i])
    axes = [[vecs[r][i] for r in range(3)] for i in order]
    a0 = _norm(axes[0])
    a1 = _norm(_sub(axes[1], _mul(a0, _dot(axes[1], a0))))
    a2 = _cross(a0, a1)
    return [a0, a1, a2]


def features(component: dict) -> dict:
    """ویژگی‌های هندسی یک مؤلفه (فریم محلی + ابعاد + حجم/مساحت)."""
    verts = component['vertices']
    faces = component['faces']
    out = {
        'n_vertices': len(verts), 'n_faces': len(faces),
        'bbox': _bbox(verts), 'area': 0.0, 'volume': 0.0,
        'centroid': [sum(v[i] for v in verts) / len(verts)
                     for i in range(3)] if verts else [0.0, 0.0, 0.0],
        'planarity': 0.0, 'thickness': 0.0, 'dims_mm': [0.0, 0.0, 0.0],
        'orient': None, 'obb': None, 'watertight': False,
    }
    area = 0.0
    vol = 0.0
    for f in faces:
        for a, b, c in _fan_tris(f):
            area += _tri_area(verts[a], verts[b], verts[c])
            va, vb, vc = verts[a], verts[b], verts[c]
            vol += (va[0] * (vb[1] * vc[2] - vb[2] * vc[1])
                    - va[1] * (vb[0] * vc[2] - vb[2] * vc[0])
                    + va[2] * (vb[0] * vc[1] - vb[1] * vc[0])) / 6.0
    out['area'] = round(area, 3)
    out['volume'] = round(abs(vol), 3)

    # وجه تخت: همهٔ مثلث‌های fan با نرمال وجه هم‌راستا
    if faces:
        n_flat = 0
        for f in faces:
            fn = _face_normal(verts, f)
            if fn is None:
                continue
            same = True
            for a, b, c in _fan_tris(f):
                n2 = _face_normal(verts, [a, b, c])
                if n2 is None or abs(_dot(n2, fn)) < 0.98:
                    same = False
                    break
            if same:
                n_flat += 1
        out['planarity'] = round(n_flat / len(faces), 3)

    # آب‌بندی: هر یال دقیقاً دو وجه
    if faces:
        edges = {}
        for f in faces:
            for i in range(len(f)):
                k = (min(f[i], f[(i + 1) % len(f)]),
                     max(f[i], f[(i + 1) % len(f)]))
                edges[k] = edges.get(k, 0) + 1
        out['watertight'] = all(v == 2 for v in edges.values())

    # OBB با PCA + قفل کالیپر روی لبه‌ها (ابعاد نزدیک‌به‌هم)
    if len(verts) >= 3:
        try:
            axes = _pca_axes(verts)
            if axes and len(verts) >= 4:
                axes = _refine_axes(verts, axes)
        except Exception:
            axes = None
        if axes:
            proj = [[_dot(v, ax) for v in verts] for ax in axes]
            ext = [(min(p), max(p)) for p in proj]
            dims_axes = [hi - lo for lo, hi in ext]
            mids = [(lo + hi) / 2 for lo, hi in ext]
            origin = [sum(axes[k][i] * mids[k] for k in range(3))
                      for i in range(3)]
            out['obb'] = {
                'axes': [[round(c, 6) for c in ax] for ax in axes],
                'origin': [round(c, 4) for c in origin],
                'extents': [round(d, 3) for d in dims_axes],
            }
            dims = sorted((round(d, 3) for d in dims_axes), reverse=True)
            out['dims_mm'] = dims
            out['thickness'] = dims[2]
            out['orient'] = out['obb']['axes']
            obb_vol = dims[0] * dims[1] * dims[2]
            out['obb_fill'] = round(out['volume'] / obb_vol, 3) \
                if obb_vol > 0 else 0.0
    return out


def _bbox(verts):
    if not verts:
        return None
    lo = [min(v[i] for v in verts) for i in range(3)]
    hi = [max(v[i] for v in verts) for i in range(3)]
    return {
        'lo': [round(v, 2) for v in lo],
        'hi': [round(v, 2) for v in hi],
        'size': [round(hi[i] - lo[i], 2) for i in range(3)],
        'pos': [round((lo[i] + hi[i]) / 2, 2) for i in range(3)],
    }
