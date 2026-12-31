# -*- coding: utf-8 -*-
"""تطبیق امضای هندسی مؤلفهٔ مش با SCX/CUT/BOM (§۷) — بدون نام.

امضای SCX (ArcPanel): ابعاد (طول×عرض×ضخامت) + سوراخ‌های صورت بزرگ
(face 5/6) با مختصات محلی + شمار ماشین‌کاری‌های لبه به تفکیک نوع.
امضای مش: OBB + سوراخ‌های استخراج‌شده در مختصات OBB محلی.

تطبیق سوراخ‌ها مستقل از ترتیب است و همهٔ ۸ حالت چرخش/انعکاس صفحهٔ
قطعه (D4) آزموده می‌شود — سوراخ‌ها بی‌نام‌اند و جابه‌جایی/چرخش خروجی
صادرکننده نباید نتیجه را عوض کند.

نمرهٔ ترکیبی (§۷): ابعاد و ضخامت (وزن بیشتر) → سوراخ‌ها → تعداد →
جایگاه جهانی (فقط امتیاز اضافه، هرگز شرط — مدل می‌تواند جدا (exploded)
باشد). هر گام دلیل فارسی برمی‌گرداند تا طراح بفهمد چرا.
"""

from __future__ import annotations

import math

# تلورانس‌های مستند (§۷) — میلی‌متر
DIM_TOL_MM = 1.0          # تطبیق هر بعد قطعه با CUT/BOM (همان EPS کارگاه)
THICK_TOL_MM = 0.5        # ضخامت
HOLE_DIA_TOL_MM = 0.3     # قطر سوراخ مش در برابر SCX
HOLE_POS_TOL_MM = 1.0    # جای سوراخ در صفحهٔ قطعه
HOLE_DEPTH_TOL_MM = 1.5   # عمق سوراخ (کور/عبوری)
MIN_ACCEPT_SCORE = 0.55   # زیر این، کاندید قابل‌پیشنهاد نیست
AMBIGUITY_GAP = 0.03      # اختلاف کمتر از این با رتبهٔ بعد = مبهم

# وزن‌های نمرهٔ ترکیبی (§۴-د مأموریت — قابل تنظیم؛ پیش‌فرض = مقادیر
# آزموده‌شده روی دادهٔ واقعی کارگاه). کلیدهای مجاز GEOMETRY_MATCH_WEIGHTS:
# dims / thickness / holes / count / position — مقادیر نامعتبر نادیده
# گرفته می‌شوند و مجموعِ وزن‌ها به ۱ نرمال می‌شود.
_W_DEFAULTS = {'dims': 0.34, 'thickness': 0.16, 'holes': 0.30,
               'count': 0.10, 'position': 0.10}
_W_KEYS = ('dims', 'thickness', 'holes', 'count', 'position')


def _weights():
    """وزن‌های نمره — پیش‌فرض یا GEOMETRY_MATCH_WEIGHTS (نرمال‌شده)."""
    from django.conf import settings
    raw = dict(_W_DEFAULTS)
    override = getattr(settings, 'GEOMETRY_MATCH_WEIGHTS', None)
    if isinstance(override, dict):
        for k in _W_KEYS:
            try:
                v = float(override[k])
            except (KeyError, TypeError, ValueError):
                continue
            if v >= 0:
                raw[k] = v
    total = sum(raw.values()) or 1.0
    return {k: v / total for k, v in raw.items()}


W_DIMS, W_THICK, W_HOLES, W_COUNT, W_POS = (
    _W_DEFAULTS['dims'], _W_DEFAULTS['thickness'], _W_DEFAULTS['holes'],
    _W_DEFAULTS['count'], _W_DEFAULTS['position'])

# چرخش/انعکاس‌های D4 روی صفحهٔ (u, v): (su, tu, sv, tv) برای
# [u', v'] = [su*u + tu*v, sv*u + tv*v]
D4 = [
    (1, 0, 0, 1), (-1, 0, 0, 1), (1, 0, 0, -1), (-1, 0, 0, -1),
    (0, 1, 1, 0), (0, -1, 1, 0), (0, 1, -1, 0), (0, -1, -1, 0),
]


def _scx_bigface_holes(panel):
    """سوراخ‌های صورت بزرگ (5/6) پنل SCX → [(dia, depth, u, v)] مرکز‌مبنا.

    مختصات SCX گوشه‌مبناست (x از ۰ تا L)؛ به مرکز قطعه منتقل می‌شود تا
    با مختصات محلی OBB مش (که مرکز قطعه مبدأ است) یکسان باشد.
    depth=None در SCX یعنی عبوری → با عمق کامل ضخامت جایگزین می‌شود."""
    out = []
    half_l = float(panel.length or 0) / 2
    half_w = float(panel.width or 0) / 2
    for h in panel.holes:
        face = str(h.face)
        if face not in ('5', '6'):
            continue
        if h.kind != 'drill':
            continue
        depth = h.depth if h.depth is not None else panel.thickness
        out.append((float(h.dia or 0), float(depth),
                    float(h.x or 0) - half_l, float(h.y or 0) - half_w))
    return out


def _scx_kind_counts(panel):
    """شمار ماشین‌کاری‌های غیر-دريل (شیار/کانال/جیب) — ویژگی درشت."""
    counts = {}
    for h in panel.holes:
        if h.kind == 'drill' and str(h.face) in ('5', '6'):
            continue
        key = h.kind if h.kind != 'drill' else 'edge_drill'
        counts[key] = counts.get(key, 0) + 1
    return counts


def mesh_signature(component: dict, feat: dict, holes: list) -> dict:
    """امضای مش برای مقایسه: ابعاد مرتب + سوراخ‌های صفحهٔ بزرگ.

    «صورت بزرگ» = صفحه‌های بزرگ قطعه (عمود بر محور نازک OBB)؛ سوراخی
    که محورش هم‌راستای ضخامت است (دایرهٔ ABF روی صورت پنل یا سیلندر
    مش) با سوراخ‌های صورت بزرگ SCX مقایسه می‌شود. سوراخ لبه (محور در
    صفحهٔ پنل، مثل مینی‌فیکس/سوراخ لبه‌ای) فقط در شمار درشت می‌آید —
    در SCX هم اینها face 5/6 نیستند، پس مقایسهٔ تک‌به‌تک معنا ندارد."""
    axes = (feat.get('obb') or {}).get('axes')
    if axes:
        thin = axes[2]

        def _bigface(h):
            a = h.get('axis') or ()
            return (len(a) == 3
                    and abs(sum(a[r] * thin[r] for r in range(3))) >= 0.85)
    else:
        def _bigface(h):
            return h.get('face') in ('z', '-z')
    big = [h for h in holes
           if h.get('local_position') is not None and h['type'] == 'drill'
           and _bigface(h)]
    return {
        'dims': feat['dims_mm'],                      # [بزرگ، متوسط، نازک]
        'bigface_holes': [                            # (dia, depth|None, u, v)
            (h['diameter'],
             None if h.get('depth_unknown') else
             (h['depth'] if h['depth'] is not None else feat['dims_mm'][2]),
             h['local_position'][0], h['local_position'][1])
            for h in big],
        'n_holes_total': len(holes),
        'bbox': feat['bbox'],
        'centroid': feat['centroid'],
    }


def _match_holes(mesh_h, scx_h, su, tu, sv, tv):
    """تطبیق مستقل از ترتیب دو مجموعهٔ سوراخ در یک جهت‌گیری D4.

    خروجی: (نمره ۰..۱، شمار جفت‌شده، [ردیف دلیل]) — جفت‌شدن حریصانه روی
    زوج‌های مجاز، سپس نمره = جفت‌شده / بیشینهٔ دو اندازه."""
    if not mesh_h and not scx_h:
        return 1.0, 0, ['هر دو بدون سوراخ صورت بزرگ']
    if not mesh_h or not scx_h:
        return 0.0, 0, [
            f'سوراخ صورت بزرگ: مش {len(mesh_h)}، SCX {len(scx_h)}']
    pairs = []
    for i, (d1, p1, u1, v1) in enumerate(mesh_h):
        u1t = su * u1 + tu * v1
        v1t = sv * u1 + tv * v1
        for j, (d2, p2, u2, v2) in enumerate(scx_h):
            if abs(d1 - d2) > HOLE_DIA_TOL_MM:
                continue
            pos_err = math.hypot(u1t - u2, v1t - v2)
            if pos_err > HOLE_POS_TOL_MM:
                continue
            # عمق دوبعدی (دایرهٔ ABF) معلوم نیست — قطر و جایگاه داوری
            # می‌کنند، نه عمق
            if p1 is not None and p2 is not None:
                depth_err = abs(p1 - p2)
                if depth_err > HOLE_DEPTH_TOL_MM:
                    continue
                pairs.append((pos_err + 0.1 * depth_err, i, j))
            else:
                pairs.append((pos_err + 0.5, i, j))
    pairs.sort()
    used_m, used_s, matched = set(), set(), []
    for err, i, j in pairs:
        if i in used_m or j in used_s:
            continue
        used_m.add(i)
        used_s.add(j)
        matched.append((i, j, err))
    denom = max(len(mesh_h), len(scx_h))
    return matched and len(matched) / denom or 0.0, len(matched), matched


def best_orientation(mesh_sig: dict, panel) -> dict:
    """بهترین جهت‌گیری D4 برای تطبیق سوراخ‌های مش با SCX."""
    scx_h = _scx_bigface_holes(panel)
    best = None
    for d4 in D4:
        score, n, matched = _match_holes(mesh_sig['bigface_holes'], scx_h, *d4)
        if best is None or score > best['hole_score']:
            best = {'d4': d4, 'hole_score': score, 'n_matched': n,
                    'matched': matched}
    return best


def compare_component_scx(component: dict, feat: dict, holes: list,
                          panel, world_pos: list | None = None,
                          centroid: list | None = None) -> dict:
    """نمرهٔ تطبیق یک مؤلفهٔ مش با یک پنل SCX + دلایل فارسی.

    panel: ArcPanel (product.drill_archive). world_pos: مرکز جهانی
    نمونهٔ موتور برای امتیاز جایگاه (جدا/مونتاژ هر دو مجاز). centroid:
    مرکز مؤلفه در دستگاه موتور (خروجی تراز خودکار سرویس) — در نبود
    تراز، مرکز خام مش مقایسه می‌شود که معنای فاصله ندارد."""
    reasons = []
    mesh_sig = mesh_signature(component, feat, holes)
    dims = mesh_sig['dims']
    # ضخامت: نازک‌ترین بعد مش در برابر ضخامت SCX
    thick_err = abs(dims[2] - float(panel.thickness or 0))
    thick_ok = thick_err <= THICK_TOL_MM
    reasons.append(
        f'ضخامت: مش {dims[2]:.1f} ↔ SCX {float(panel.thickness or 0):.1f} '
        f'(اختلاف {thick_err:.1f}mm، مجاز ≤ {THICK_TOL_MM})')
    # ابعاد صفحه: دو بعد بزرگ مش در برابر طول×عرض SCX — دو ترتیب مجاز
    scx_l, scx_w = float(panel.length or 0), float(panel.width or 0)
    pair_a = max(abs(dims[0] - scx_l), abs(dims[1] - scx_w))
    pair_b = max(abs(dims[0] - scx_w), abs(dims[1] - scx_l))
    dim_err = min(pair_a, pair_b)
    dim_ok = dim_err <= DIM_TOL_MM
    reasons.append(
        f'ابعاد صفحه: مش {dims[0]:.1f}×{dims[1]:.1f} ↔ SCX '
        f'{scx_l:.1f}×{scx_w:.1f} (اختلاف {dim_err:.1f}mm، مجاز ≤ {DIM_TOL_MM})')

    # سوراخ‌ها در بهترین جهت‌گیری D4
    orient = best_orientation(mesh_sig, panel)
    hole_score = orient['hole_score']
    reasons.append(
        f'سوراخ‌ها: {orient["n_matched"]} جفت در بهترین چرخش/انعکاس '
        f'(نمره {hole_score:.2f})')

    # شمار ماشین‌کاری‌های لبه (درشت) — فقط اگر مش سوراخ لبه‌ای/شیار داشته باشد
    mesh_edge = mesh_sig['n_holes_total'] - len(mesh_sig['bigface_holes'])
    scx_edge = _scx_kind_counts(panel)
    scx_edge_total = sum(scx_edge.values())
    if scx_edge_total or mesh_edge:
        reasons.append(
            f'ماشین‌کاری غیر-صورت بزرگ: مش {mesh_edge}، SCX {scx_edge_total}'
            + (' — تطبیق دقیق این‌ها در این نسخه درشت است' if mesh_edge
               or scx_edge_total else ''))

    dim_score = 1.0 if dim_ok else max(0.0, 1.0 - dim_err / (2 * DIM_TOL_MM))
    thick_score = 1.0 if thick_ok else \
        max(0.0, 1.0 - thick_err / (2 * THICK_TOL_MM))
    count_score = 1.0 if mesh_edge == scx_edge_total or (
        not mesh_edge and not scx_edge_total) else 0.5

    # جایگاه جهانی — فقط امتیاز، هرگز شرط (مدل می‌تواند جدا باشد)
    pos_score = 0.0
    if world_pos is not None:
        c = centroid if centroid is not None else mesh_sig['centroid']
        d = math.dist(c, world_pos)
        pos_score = 1.0 if d < 2.0 else max(0.0, 1.0 - (d - 2.0) / 200.0)
        reasons.append(f'فاصلهٔ مرکز از جایگاه نمونه: {d:.1f}mm')

    w = _weights()
    score = (w['dims'] * dim_score + w['thickness'] * thick_score
             + w['holes'] * hole_score + w['count'] * count_score
             + w['position'] * pos_score)
    # اگر ابعاد نگیرد، امتیاز جایگاه و سوراخِ خوب نباید قطعی کند
    if not dim_ok or not thick_ok:
        score = min(score, 0.49)
        reasons.append('ابعاد/ضخامت خارج تلورانس — کاندید قطعی نیست')
    return {
        'score': round(score, 4),
        'score_details': {
            'dims': round(dim_score, 3), 'thickness': round(thick_score, 3),
            'holes': round(hole_score, 3), 'count': round(count_score, 3),
            'position': round(pos_score, 3),
        },
        'dim_err_mm': round(dim_err, 2),
        'thick_err_mm': round(thick_err, 2),
        'd4': list(orient['d4']),
        'n_holes_matched': orient['n_matched'],
        'reasons': reasons,
        'panel_file': panel.file_id,
    }


def component_signature(feat: dict, holes: list) -> str:
    """امضای هندسی پایدار یک مؤلفه — کلید Override کاربر (§۷ مأموریت).

    مستقل از نام گروه، ترتیب مؤلفه‌ها و دستگاه مختصات صادرکننده:
    - ابعاد مرتب‌شدهٔ OBB
    - تعداد سوراخ + قطرها
    - چندمجموعهٔ فاصله‌های زوجی سوراخ‌ها (ناوردای چرخش/انعکاس D4)

    دو مؤلفهٔ هم‌امضا از نظر هندسه قابل‌تعویض‌اند؛ Override روی یکی از
    آن‌ها معنایش «این هندسه به این هدف» است — نه «این شمارهٔ ردیف»."""
    dims = sorted(round(float(d), 1) for d in (feat.get('dims_mm') or []))
    ds = [h for h in (holes or []) if h.get('type') == 'drill']
    pts, dias = [], []
    for h in ds:
        lp = h.get('local_position')
        if not lp:
            continue
        pts.append((round(float(lp[0]), 1), round(float(lp[1]), 1)))
        dias.append(round(float(h.get('diameter') or 0), 1))
    pair = sorted(
        (dias[i], dias[j],
         round(math.dist(pts[i], pts[j]), 1))
        for i in range(len(pts)) for j in range(i + 1, len(pts)))
    return ('D' + 'x'.join(str(d) for d in dims)
            + f'|H{len(ds)}'
            + '|P' + ';'.join(f'{a}~{b}~{c}' for a, b, c in pair))


def component_uid(info: dict) -> str:
    """شناسهٔ پایدار «نمونه» — متمایز از امضای هندسی (سخت‌سازی §۲).

    امضا (component_signature) هندسه را توصیف می‌کند و برای قطعات
    تکراری/قرینه یکی است؛ uid علاوه بر آن «جای‌گاه مؤلفه در خود مدل»
    (bbox در دستگاه مختصات فایل) را وارد هش می‌کند — پس:
    - با تغییر نام گروه‌ها یا ترتیب Meshها عوض نمی‌شود؛
    - دو قطعهٔ هم‌امضا در جاهای مختلف مدل، uidهای متفاوت می‌گیرند؛
    - اگر قطعه در فایل بعدی جابه‌جا شده باشد، uid عوض می‌شود و Override
      «قابل اعمال نیست» گزارش می‌شود — نه اینکه روی قطعهٔ اشتباه بنشیند.

    info = comp_info خط لوله (feat/holes) — وابسته به هیچ نامی نیست."""
    import hashlib
    sig = component_signature(info['feat'], info['holes'])
    bbox = (info['feat'] or {}).get('bbox') or {}
    lo = [round(float(v), 1) for v in (bbox.get('lo') or (0, 0, 0))]
    hi = [round(float(v), 1) for v in (bbox.get('hi') or (0, 0, 0))]
    payload = '|'.join([sig,
                        ','.join(f'{v:g}' for v in lo),
                        ','.join(f'{v:g}' for v in hi)])
    return 'u' + hashlib.sha1(payload.encode()).hexdigest()[:16]


def compare_component_cut(feat: dict, cut_shape: dict) -> dict:
    """تطبیق ابعادی با ردیف CUT/BOM (§۷-ب) — تلورانس مستند."""
    dims = sorted((float(cut_shape['length']), float(cut_shape['width'])),
                  reverse=True)
    thick = float(cut_shape.get('thickness') or 0)
    mesh = feat['dims_mm']
    dim_err = max(abs(mesh[0] - dims[0]), abs(mesh[1] - dims[1]))
    thick_err = abs(mesh[2] - thick) if thick else None
    ok = dim_err <= DIM_TOL_MM and (thick_err is None or thick_err <= THICK_TOL_MM)
    reasons = [
        f'ابعاد برش: مش {mesh[0]:.1f}×{mesh[1]:.1f} ↔ CUT '
        f'{dims[0]:.1f}×{dims[1]:.1f} (اختلاف {dim_err:.1f}mm، '
        f'مجاز ≤ {DIM_TOL_MM})',
    ]
    if thick_err is not None:
        reasons.append(
            f'ضخامت: مش {mesh[2]:.1f} ↔ متریال {thick:.1f} '
            f'(اختلاف {thick_err:.1f}mm، مجاز ≤ {THICK_TOL_MM})')
    score = 1.0 if ok else max(
        0.0, 1.0 - dim_err / (2 * DIM_TOL_MM)) * 0.5
    return {'score': round(score, 3), 'ok': ok,
            'dim_err_mm': round(dim_err, 2),
            'thick_err_mm': round(thick_err, 2) if thick_err is not None
            else None,
            'reasons': reasons}
