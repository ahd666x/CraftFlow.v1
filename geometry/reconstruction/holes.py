# -*- coding: utf-8 -*-
"""استخراج سوراخ از مش واقعی قطعه (§۶) — قلب تشخیص هندسی.

دو روش مکمل:
  ۱. حلقهٔ مرزی داخلی (مش باز/تختهٔ تخت): لبهٔ بی‌همتا = مرز؛ حلقهٔ
     مساحت‌بیشینه = مرز بیرونی تخته، حلقه‌های داخل آن = سوراخ.
     برازش دایره روی رئوس حلقه → قطر/مرکز/محور (عمود بر صفحه).
  ۲. وجه‌های استوانه‌ای (مش آب‌بند با سوراخ مُدل‌شده): وجه‌های دیواره
     که نرمال‌شان ⊥ یک محور مشترک است و همهٔ رئوسشان هم‌فاصله از آن
     محور → برازش استوانه → قطر/عمق/محور/عبوری-کور.

صادقانه (§۱۱): مش بدون هیچ هندسهٔ سوراخ (مثل خروجی سادهٔ SketchUp)
→ هیچ Hole Signature ساخته نمی‌شود؛ فقدان داده گزارش و تطبیق سوراخ
با SCX انجام نمی‌شود.
"""

from __future__ import annotations

import math

from .features import _cross, _norm, _sub, _dot

COPLANAR_DOT = 0.985          # لبهٔ هم‌سطح → نرمال مشترک
AXIS_PERP_DOT = 0.15          # نرمال وجه ⊥ محور استوانه
MIN_CYL_EDGES = 6             # استوانهٔ واقعی یال‌های چرخشی زیادی دارد
RADIUS_TOL_MM = 0.35          # حداکثر پراکندگی شعاع برای پذیرش استوانه


# ── برازش دایره (Kåsa) روی نقاط دقیق روی محیط ─────────────────────────

def _fit_circle(pts2d):
    """برازش دایرهٔ کمینهٔ مربعات → (cx, cy, r) یا None."""
    n = len(pts2d)
    if n < 3:
        return None
    sx = sum(p[0] for p in pts2d)
    sy = sum(p[1] for p in pts2d)
    sxx = sum(p[0] ** 2 for p in pts2d)
    syy = sum(p[1] ** 2 for p in pts2d)
    sxy = sum(p[0] * p[1] for p in pts2d)
    sxz = sum(p[0] * (p[0] ** 2 + p[1] ** 2) for p in pts2d)
    syz = sum(p[1] * (p[0] ** 2 + p[1] ** 2) for p in pts2d)
    sz = sum(p[0] ** 2 + p[1] ** 2 for p in pts2d)
    m = [[sxx, sxy, sx, -sxz],
         [sxy, syy, sy, -syz],
         [sx, sy, float(n), -sz]]
    for i in range(3):                       # حذف گاوسی ۳×۳
        p = max(range(i, 3), key=lambda r: abs(m[r][i]))
        if abs(m[p][i]) < 1e-12:
            return None
        m[i], m[p] = m[p], m[i]
        for r in range(3):
            if r != i:
                fac = m[r][i] / m[i][i]
                for c in range(i, 4):
                    m[r][c] -= fac * m[i][c]
    if abs(m[2][2]) < 1e-12:
        return None
    c0 = m[2][3] / m[2][2]
    if abs(m[1][1]) < 1e-12:
        return None
    b = (m[1][3] - m[1][2] * c0) / m[1][1]
    if abs(m[0][0]) < 1e-12:
        return None
    a = (m[0][3] - m[0][2] * c0 - m[0][1] * b) / m[0][0]
    # x² + y² + a x + b y + c0 = 0
    cx, cy = -a / 2, -b / 2
    r2 = cx * cx + cy * cy - c0
    if r2 <= 0:
        return None
    return cx, cy, math.sqrt(r2)


def _plane_basis(nvec):
    """دو بردار تعامد روی صفحه با نرمال داده‌شده."""
    ref = [1.0, 0.0, 0.0] if abs(nvec[0]) < 0.9 else [0.0, 1.0, 0.0]
    u = _norm(_cross(nvec, ref))
    v = _cross(nvec, u)
    return u, v


def _fit_plane(pts):
    """برازش صفحه (نرمال، d) — از سه رأس با کمترین هم‌پوشانی؛
    فقط اگر همهٔ نقاط روی صفحه باشند (تختهٔ تخت)."""
    n = len(pts)
    if n < 3:
        return None
    c = [sum(p[i] for p in pts) / n for i in range(3)]
    best = None
    for i in range(min(n, 8)):
        for j in range(i + 1, min(n, 8)):
            for k in range(j + 1, min(n, 8)):
                nv = _norm(_cross(_sub(pts[j], pts[i]), _sub(pts[k], pts[i])))
                if nv is None:
                    continue
                d = _dot(nv, c)
                resid = max(abs(_dot(nv, p) - d) for p in pts)
                if best is None or resid < best[2]:
                    best = (nv, d, resid)
    if best is None or best[2] > 0.05:
        return None
    return best[0], best[1]


def _point_in_poly_2d(x, y, poly):
    """آیا نقطه داخل چندضلعی است؟ (ray casting)"""
    inside = False
    n = len(poly)
    j = n - 1
    for i in range(n):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if (yi > y) != (yj > y):
            xc = (xj - xi) * (y - yi) / (yj - yi) + xi
            if x < xc:
                inside = not inside
        j = i
    return inside


# ── روش ۱: حلقه‌های مرزی ───────────────────────────────────────────────

def _boundary_loops_strict(faces):
    """لبه‌های مرزی → (حلقه‌های بسته، مرز منیفلد تمیز؟).

    مرز تمیز = هر رأس مرزی دقیقاً دو لبهٔ مرزی دارد؛ پل‌های
    polygon-with-hole در صادرات OBJ رأس با درجهٔ ۱/۳ می‌سازند و
    حلقه‌سازی روی آن‌ها بی‌معناست — انجام نمی‌شود."""
    edge_faces: dict[tuple, list[int]] = {}
    for fi, f in enumerate(faces):
        for i in range(len(f)):
            a, b = f[i], f[(i + 1) % len(f)]
            k = (min(a, b), max(a, b))
            edge_faces.setdefault(k, []).append(fi)
    boundary = [k for k, fis in edge_faces.items() if len(fis) == 1]
    adj: dict[int, list[int]] = {}
    for a, b in boundary:
        adj.setdefault(a, []).append(b)
        adj.setdefault(b, []).append(a)
    if not all(len(ns) == 2 for ns in adj.values()):
        return [], False
    loops, seen = [], set()
    for start in sorted(adj):
        if start in seen:
            continue
        loop, cur, prev = [start], start, None
        seen.add(start)
        while True:
            nxt = [n for n in adj[cur] if n != prev and n not in seen]
            if len(adj[cur]) != 2 or not nxt:
                break
            prev, cur = cur, nxt[0]
            seen.add(cur)
            loop.append(cur)
        if len(loop) >= 3:
            loops.append(loop)
    return loops, True


def _loops_to_holes(verts, loops):
    """حلقه‌های مرزی یک صفحه → سوراخ‌های دایره‌ای داخل مرز بیرونی."""
    if len(loops) < 2:
        return [], []
    # همهٔ حلقه‌ها باید هم‌صفحه باشند (تختهٔ تخت با برش)
    all_pts = [verts[i] for loop in loops for i in loop]
    plane = _fit_plane(all_pts)
    if plane is None:
        return [], ['حلقه‌های مرزی یک صفحهٔ واحد نسازند (پل‌های صادرات '
                    'polygon-with-hole یا مرز چند صفحه) — تحلیل حلقه‌ای '
                    'صفحه‌ای انجام نشد؛ سوراخ از برازش استوانه می‌آید']
    nvec, d = plane
    u, v = _plane_basis(nvec)
    fitted = []
    for loop in loops:
        p2 = [(_dot(verts[i], u), _dot(verts[i], v)) for i in loop]
        area = 0.0
        for i in range(len(p2)):
            x1, y1 = p2[i]
            x2, y2 = p2[(i + 1) % len(p2)]
            area += x1 * y2 - x2 * y1
        area = abs(area) / 2
        fit = _fit_circle(p2)
        if fit is None:
            fitted.append(None)
            continue
        cx, cy, r = fit
        resid = max(math.hypot(p[0] - cx, p[1] - cy) - r for p in p2)
        fitted.append({
            'area': area, 'r': r, 'resid': resid,
            'center2': (cx, cy),
            'center3': [u[i] * cx + v[i] * cy + nvec[i] * d
                        for i in range(3)],
            'nvec': nvec, 'poly': p2,
        })
    ok = [f for f in fitted if f]
    if len(ok) != len(loops):
        return [], ['برخی حلقه‌های مرزی دایره نیستند — سوراخ غیردایره‌ای '
                    'با روش حلقه تشخیص داده نمی‌شود']
    ok.sort(key=lambda f: -f['area'])
    outer = ok[0]
    holes, notes = [], []
    for f in ok[1:]:
        cx, cy = f['center2']
        if not _point_in_poly_2d(cx, cy, outer['poly']):
            notes.append('یک حلقهٔ مرزی بیرون از مرز تخته بود — نادیده')
            continue
        if f['r'] < 0.8:
            continue                        # سوراخ زیر ۱.۶ میلی‌متر قطر
        if f['resid'] > max(0.3, 0.03 * f['r']):
            notes.append('حلقهٔ مرزی داخلی دایره نیست — احتمالاً شیار؛ '
                         'به‌عنوان سوراخ دایره‌ای گزارش نشد')
            continue
        holes.append({
            'type': 'drill',
            'center': [round(c, 2) for c in f['center3']],
            'axis': [round(c, 4) for c in f['nvec']],
            'diameter': round(2 * f['r'], 2),
            'depth': None, 'through': True, 'face': None,
            'confidence': 0.8, 'method': 'boundary_loop',
        })
    if holes:
        notes.append(f'{len(holes)} سوراخ از حلقهٔ مرزی داخلی تخته '
                     f'(قطرها: {"، ".join(str(h["diameter"]) for h in holes)})')
    return holes, notes


# ── روش ۲: خوشهٔ وجه‌های استوانه‌ای ────────────────────────────────────

def _cylinder_clusters(verts, faces):
    """وجه‌های استوانه‌ای → برازش استوانه (محور/شعاع/امتداد).

    محور کاندید = ضرب نرمال دو وجه مجاور غیرهم‌سطح (جهت چرخش دیواره).
    سپس وجه‌های ⊥ محور با اتصال توپولوژیک → یک استوانه؛ برازش دایره
    روی رئوس (رئوس دقیقاً روی دایره‌اند، نه مراکز وجه)."""
    normals, centroids = [], []
    for f in faces:
        a, b, c = verts[f[0]], verts[f[1]], verts[f[2]]
        nv = _norm(_cross(_sub(b, a), _sub(c, a)))
        normals.append(nv)
        centroids.append([sum(verts[i][k] for i in f) / len(f)
                          for k in range(3)])
    edge_faces: dict[tuple, list[int]] = {}
    for fi, f in enumerate(faces):
        for i in range(len(f)):
            a, b = f[i], f[(i + 1) % len(f)]
            k = (min(a, b), max(a, b))
            edge_faces.setdefault(k, []).append(fi)

    # آرا برای جهت‌های محور (کمّی‌شده به ۰.۰۵)
    votes: dict[tuple, int] = {}
    for fis in edge_faces.values():
        if len(fis) != 2:
            continue
        n1, n2 = normals[fis[0]], normals[fis[1]]
        if n1 is None or n2 is None or abs(_dot(n1, n2)) > COPLANAR_DOT:
            continue
        ax = _norm(_cross(n1, n2))
        if ax is None:
            continue
        key = tuple(round(abs(c) / 0.05) * 0.05 for c in ax)   # جهت ± یکسان
        votes[key] = votes.get(key, 0) + 1
    out = []
    used_faces = set()
    for axis_key, nvotes in sorted(votes.items(), key=lambda kv: -kv[1]):
        if nvotes < MIN_CYL_EDGES:
            continue
        axis = list(axis_key)
        # وجه‌های دیواره: نرمال ⊥ محور
        walls = [fi for fi in range(len(faces))
                 if normals[fi] is not None
                 and abs(_dot(normals[fi], axis)) < AXIS_PERP_DOT
                 and fi not in used_faces]
        if len(walls) < MIN_CYL_EDGES:
            continue
        # خوشه‌بندی اتصالی روی وجه‌های دیواره (سوراخ‌های موازی جدا می‌شوند)
        wall_set = set(walls)
        taken = set()               # وجه‌های خوشه‌شده در همین پاس
        clusters = []
        for fi in walls:
            if fi in used_faces or fi in taken:
                continue
            stack, cl = [fi], []
            seen = {fi}
            while stack:
                cur = stack.pop()
                cl.append(cur)
                f = faces[cur]
                for i in range(len(f)):
                    a, b = f[i], f[(i + 1) % len(f)]
                    for nb in edge_faces.get((min(a, b), max(a, b)), []):
                        if (nb in wall_set and nb not in seen
                                and nb not in taken):
                            seen.add(nb)
                            stack.append(nb)
            taken.update(cl)
            if len(cl) >= MIN_CYL_EDGES:
                clusters.append(cl)
        for cl in clusters:
            cyl = _fit_cylinder(verts, faces, cl, normals, centroids, axis)
            if cyl:
                used_faces.update(cl)
                out.append(cyl)
    return out


def _fit_cylinder(verts, faces, face_ids, normals, centroids, axis):
    u, v = _plane_basis(axis)
    # رئوس منحصربه‌فرد وجه‌های دیواره — روی دایرهٔ واقعی‌اند
    vset = {}
    for fi in face_ids:
        for i in faces[fi]:
            p = verts[i]
            vset[(round(p[0], 4), round(p[1], 4), round(p[2], 4))] = p
    pts = list(vset.values())
    p2 = [(_dot(p, u), _dot(p, v)) for p in pts]
    fit = _fit_circle(p2)
    if fit is None:
        return None
    cx, cy, r = fit
    resid = max(abs(math.hypot(p[0] - cx, p[1] - cy) - r) for p in p2)
    if resid > RADIUS_TOL_MM:
        return None                          # هم‌محور اما نه استوانه
    ts = [_dot(p, axis) for p in pts]
    t0, t1 = min(ts), max(ts)
    tmid = (t0 + t1) / 2
    center = [u[i] * cx + v[i] * cy + axis[i] * tmid for i in range(3)]
    return {
        'axis': axis, 'center': center, 'radius': r,
        'extent': (t0, t1), 'depth': t1 - t0,
        'n_faces': len(face_ids), 'resid': resid,
    }


def _through_hole(cyl, verts, axis):
    """عبوری یا کور؟ امتداد سوراخ در برابر امتداد کل قطعه روی محور."""
    ts = [_dot(p, axis) for p in verts]
    p0, p1 = min(ts), max(ts)
    part_len = p1 - p0
    hole_len = cyl['extent'][1] - cyl['extent'][0]
    if part_len <= 0:
        return False
    return hole_len >= 0.92 * part_len


# ── ورودی اصلی ─────────────────────────────────────────────────────────

def circles_from_polylines(component: dict) -> list[dict]:
    """دایره‌های دوبعدیِ polyline بسته → نشانگر سوراخ (§۶ — ABF).

    ابزار CNC مثل ABF سوراخ را به‌شکل دایرهٔ دوبعدی روی صفحهٔ قطعه
    می‌کشد؛ در صادراتی که این لبه‌ها را می‌آورد (l) هر حلقهٔ بستهٔ
    هم‌صفحه که روی دایره می‌نشیند (≥۶ رأس، خطای شعاع ≤۲٪) یک سوراخِ
    «فقط-قطر و جایگاه» است — عمق/عبوری در دوبعدی معنا ندارد و
    depth_unknown=True می‌ماند تا تطبیق، عمق را با SCX سخت نگیرد."""
    out = []
    for pl in component.get('polylines') or []:
        pts = [component['vertices'][i] for i in pl]
        if len(pts) < 6:
            continue
        plane = _fit_plane(pts)
        if plane is None:
            continue
        nvec, d = plane
        u, v = _plane_basis(nvec)
        p2 = [(_dot(p, u), _dot(p, v)) for p in pts]
        fit = _fit_circle(p2)
        if fit is None:
            continue
        cx, cy, r = fit
        if r < 0.8:
            continue                      # قطر زیر ۱٫۶ میلی‌متر
        resid = max(abs(math.hypot(p[0] - cx, p[1] - cy) - r)
                    for p in p2)
        if resid > max(0.3, 0.02 * r):
            continue                      # دایره نیست (مستطیل/شکل آزاد)
        center3 = [u[i] * cx + v[i] * cy + nvec[i] * d
                   for i in range(3)]
        out.append({
            'type': 'drill',
            'center': [round(c, 2) for c in center3],
            'axis': [round(c, 4) for c in nvec],
            'diameter': round(2 * r, 2),
            'depth': None, 'through': None, 'face': None,
            'local_position': None,
            'depth_unknown': True,
            'confidence': 0.7, 'method': 'polyline_circle',
        })
    return out


def detect_holes(component: dict, feat: dict | None = None) -> dict:
    """مؤلفهٔ مش → {'holes': [...], 'notes': [...], 'has_hole_geometry': bool}

    hole: {type, center[3], axis[3], diameter, depth, through, face,
           local_position[2]|None, confidence, method}
    center/axis در دستگاه مختصات جهانی مش (میلی‌متر)؛ local_position
    نسبت به دستگاه OBB قطعه اگر feat داده شود (برای تطبیق ناماً-مرتب).
    """
    verts = list(component['vertices'])
    faces = component['faces']
    holes, notes = [], []
    if len(verts) < 8 or not faces:
        return {'holes': [], 'notes': ['مش برای تحلیل سوراخ بسیار کوچک است'],
                'has_hole_geometry': False}

    # روش ۱: حلقهٔ مرزی (مش باز) — فقط مرزهای منیفلد تمیز؛ پل‌های
    # polygon-with-hole صادرات، رأس مرزی با درجهٔ ≠۲ می‌سازند و تحلیل
    # حلقه‌ای رویشان نادرست می‌شود (سوراخ همان‌جا از استوانه می‌آید)
    loops, clean_boundary = _boundary_loops_strict(faces)
    if clean_boundary and len(loops) >= 2:
        lholes, lnotes = _loops_to_holes(verts, loops)
        holes.extend(lholes)
        notes.extend(lnotes)
    elif not clean_boundary:
        notes.append('مرز مش تمیز نیست (پل‌های صادرات چندضلعی) — تحلیل '
                     'حلقهٔ مرزی انجام نشد؛ سوراخ از برازش استوانه')
    elif len(loops) == 1:
        notes.append('یک حلقهٔ مرزی (مرز بیرونی) — سوراخ مرزی داخلی نیست')

    # روش ۲: وجه‌های استوانه‌ای
    cyls = _cylinder_clusters(verts, faces)
    # سطح بیرونیِ خود قطعه (مثل لبهٔ دیسک گرد) سوراخ نیست: استوانه‌ای با
    # قطر ≈ بزرگ‌ترین بعد قطعه کنار گذاشته می‌شود و صادقانه گزارش می‌شود
    if cyls:
        dims = sorted(
            (max(v[i] for v in verts) - min(v[i] for v in verts)
             for i in range(3)), reverse=True)
        big = [c for c in cyls if 2 * c['radius'] >= 0.9 * dims[0]]
        if big:
            notes.append(
                f'{len(big)} سطح استوانه‌ای بزرگ (قطر ≥ ۹۰٪ بزرگ‌ترین '
                'بعد) سطح بیرونی خود قطعه فرض شد، نه سوراخ — اگر سوراخ '
                'واقعی است، در استودیو تصحیح کنید')
        cyls = [c for c in cyls if 2 * c['radius'] < 0.9 * dims[0]]
    for c in cyls:
        holes.append({
            'type': 'drill',
            'center': [round(x, 2) for x in c['center']],
            'axis': [round(x, 4) for x in c['axis']],
            'diameter': round(2 * c['radius'], 2),
            'depth': round(c['depth'], 2),
            'through': _through_hole(c, verts, c['axis']),
            'face': None, 'confidence': 0.9 if c['resid'] < 0.05 else 0.8,
            'method': 'cylinder_fit',
        })
    if cyls:
        notes.append(f'{len(cyls)} سوراخ از برازش وجه‌های استوانه‌ای '
                     f'(بیشینه خطای شعاع {max(c["resid"] for c in cyls):.2f}mm)')

    # حذف دوباره‌گانه: سوراخ عبوریِ مش باز هم حلقه دارد هم دیواره
    dedup = []
    for h in holes:
        dup = False
        for g in dedup:
            if (abs(h['diameter'] - g['diameter']) < 0.6
                    and sum(abs(h['axis'][i] - g['axis'][i])
                            for i in range(3)) < 0.01
                    and math.dist(h['center'], g['center']) < 2.0):
                dup = True
                break
        if not dup:
            dedup.append(h)
    if len(dedup) != len(holes):
        notes.append('سوراخ‌های هم‌مکان از دو روش ادغام شدند')
        holes = dedup

    # مختصات محلی روی OBB (برای تطبیق مستقل از چرخش/جابه‌جایی)
    if feat and holes:
        try:
            ax = feat['obb']['axes']
            org = feat['obb']['origin']
            thick = feat.get('thickness') or 0.0
            for h in holes:
                rel = _sub(h['center'], org)
                lz = _dot(rel, ax[2])
                h['local_position'] = [
                    round(_dot(rel, ax[0]), 2), round(_dot(rel, ax[1]), 2),
                    round(lz, 2)]
                # محور به امتداد ضخامت OBB تراز می‌شود (علامت جهت از
                # صادرکننده قابل‌اتکا نیست؛ بازسازی اتصال با |ضرب‌دربی|
                # محورها کار می‌کند — assembly.py)
                h['axis'] = [round(c, 4) for c in ax[2]]
                h['face'] = 'z'
        except (KeyError, TypeError):
            for h in holes:
                h.setdefault('local_position', None)

    has = bool(holes)
    if not has:
        notes.append(
            'هیچ هندسهٔ سوراخ‌کاری در مش شناسایی نشد — اگر خروجی SketchUp '
            'سوراخ‌ها را مدل نکرده، تطبیق سوراخ با SCX ممکن نیست و «به '
            'فرض» انجام نمی‌شود (§۱۱)')
    return {'holes': holes, 'notes': notes, 'has_hole_geometry': has}
