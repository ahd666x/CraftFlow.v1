# -*- coding: utf-8 -*-
"""سرویس تشخیص هندسی جامع (§۲) — خط لولهٔ OBJ/GLB → قطعه → SCX/CUT →
مونتاژ، مستقل از نام گروه‌ها.

مراحل:
    ۱) تجزیهٔ OBJ/GLB (meshio) — مختصات جهانی، اندیس سراسری
    ۲) تفکیک مؤلفه‌های فیزیکی (segment) — رأس مشترک، نه نام گروه
    ۳) ویژگی‌ها + سوراخ‌های هر مؤلفه (features/holes) — OBB، حجم،
       سوراخ‌ها در مختصات محلی قطعه
    ۴) نمونه‌های موتور (solve بازنگری نمایش) + پنل‌های SCXِ دارای
       مالکیت included (resolve_product_archive_files — P0 مالکیت)
    ۵) نمرهٔ تطبیق هر مؤلفه با هر نمونه (matching) و تخصیص سراسری
       بهینه (assignment)
    ۶) بازسازی اتصال از هم‌راستایی سوراخ‌ها + مقایسه با نقشه (assembly)
    ۷) ذخیرهٔ «پیشنهاد» در ProductDefinition.visual_map.geometric —
       بازنگری‌های تأییدشده هرگز تغییر نمی‌کنند؛ تصمیم نهایی با طراح است

صادقانه: مش بدون هندسهٔ سوراخ → has_hole_geometry=False و تطبیق
سوراخ انجام نمی‌شود (فقط ابعاد/ضخامت) — Hole Signature جعل نمی‌شود.
"""

from __future__ import annotations

import math

from . import assignment as assignment_mod
from . import matching as matching_mod
from . import meshio, segment as segment_mod
from .assembly import build_assembly_graph, reconstruct as reconstruct_assembly
from .features import features as compute_features
from .holes import detect_holes

# سقف اندازهٔ فایل — همان سیاست ایمپورت قبلی
MAX_OBJ_BYTES = 2 * 1024 * 1024
MAX_GLB_BYTES = 8 * 1024 * 1024
MAX_DXF_BYTES = 8 * 1024 * 1024
# مقیاس: glTF رسماً متر است؛ مبلمان کوچک‌تر از ۲۰ واحد = متر
GLB_METERS_MAX_DIAG = 20.0


class GeometricImportError(ValueError):
    """خطای قابل‌نمایش به کارتر — پیام فارسی."""


# ── تراز خودکار جهان OBJ → جهان موتور (§۹ — دادهٔ واقعی کارگاه) ────────
# خروجی SketchUp مدل را در دستگاه مختصات اتاق می‌گذارد (مثلاً z منفی)؛
# موتور مبدأ را گوشهٔ کابینت می‌گذارد (x راست، y بالا، z جلو). بدون تراز،
# امتیاز جایگاه بی‌معناست و قطعات هم‌بعد (وادار چپ/راست، طبقه‌ها) که در
# نبودِ سوراخ قابل‌تفکیک نیستند، همیشه «مبهم» می‌مانند.
#
# روش: همهٔ ۴۸ چینش محور (جایگشت × علامت، با بازتاب) + انتقال بهینه از
# لنگرهای هم‌بعد؛ بهترین چینش با فاصلهٔ تخصیص بهینهٔ مراکز به نمونه‌ها
# انتخاب می‌شود. فقط صلب — مقیاس واحد میلی‌متر است (قرارداد صادرات).

def _signed_permutations():
    """۴۸ ماتریس جایگشت علامت‌دار ۳×۳ (چرخش‌ها + بازتاب‌ها)."""
    import itertools
    out = []
    for perm in itertools.permutations(range(3)):
        for signs in itertools.product((1, -1), repeat=3):
            m = [[0.0] * 3 for _ in range(3)]
            for r in range(3):
                m[r][perm[r]] = float(signs[r])
            out.append(m)
    return out


def _apply_m(m, p):
    return [sum(m[r][k] * p[k] for k in range(3)) for r in range(3)]


def _alignment_report_fields(align, align_report, fallback_reason=None):
    """گزارش صادقانهٔ تراز (سخت‌سازی §۵) — فیلدهای استاندارد.

    applied فقط وقتی True است که تبدیل واقعاً ساخته و استفاده شده؛
    fallback صریح گزارش می‌شود، نه پنهان."""
    ok = bool(align is not None and (align_report or {}).get('ok'))
    return {
        'attempted': True,
        'applied': ok,
        'success': ok,
        'method': (align_report or {}).get('method') if ok else None,
        'source_coordinate_system': 'model',
        'target_coordinate_system': 'engine',
        'residual_error': (align_report or {}).get('residual_mm'),
        'fallback_used': bool(fallback_reason and not ok),
        'fallback_reason': (fallback_reason if not ok else None),
        'detail': align_report,
    }


def _comp_center(info):
    """مرکز قابل‌اتکای مؤلفه — مرکز OBB یا میانگین رئوس.

    میانگین رئوس با تراکم رئوس دور سوراخ‌ها سوگیرانه است؛ مرکز OBB
    مرکز هندسی واقعی تخته است (در تست مصنوعی اختلاف تا ~۲۰۰میلی)."""
    obb = (info['feat'].get('obb') or {})
    return obb.get('origin') or info['feat']['centroid']


def estimate_world_alignment(comp_infos, instances, proper_only=False):
    """مراکز مؤلفه‌های OBJ → جهان موتور؛ خروجی (تبدیل، گزارش).

    تبدیل = (P، t): q = P·p + t. لنگر = جفت مؤلفه↔نمونه هم‌بعد؛ برای هر
    چینش محور، انتقال از لنگر و نمره از فاصلهٔ تخصیص مراکز همهٔ
    مؤلفه‌ها به نمونه‌ها (مجارستانی) می‌آید. مقیاس=۱ (mm). مرکز مؤلفه =
    مرکز OBB — سوگیریِ میانگین رئوس را ندارد.
    proper_only=True فقط چرخش‌های راست‌دست (det=+1) را می‌آزماید — برای
    مولد نقشه که آینه‌کردن مدل هرگز درست نیست (چیرالیتی مدل واقعی است)."""
    import math as _m
    from .assignment import hungarian
    comps = [i for i in comp_infos if _comp_center(i)]
    if not comps or not instances:
        return None, {'ok': False, 'reason': 'مؤلفه/نمونه‌ای برای تراز نیست'}
    inst_pos = [i['pos'] for i in instances]

    def dims_of(inst):
        return sorted((float(inst['L'] or 0), float(inst['Wd'] or 0),
                       float(inst['T'] or 0)), reverse=True)

    # جفت‌های لنگر هم‌بعد (±۱mm) — در نبود سوراخ، ابعاد تنها پیوند است
    anchors = []
    for ci, info in enumerate(comps):
        for j, inst in enumerate(instances):
            dd = max(abs(a - b) for a, b in
                     zip(info['feat']['dims_mm'], dims_of(inst)))
            if dd <= 1.0:
                anchors.append((ci, j))
    if not anchors:
        return None, {'ok': False, 'reason': 'هیچ جفت هم‌بعدی برای لنگر نیست'}

    def assignment_cost(P, t):
        rows = [[_m.dist([P[r][0] * _comp_center(c)[0]
                          + P[r][1] * _comp_center(c)[1]
                          + P[r][2] * _comp_center(c)[2] + t[r]
                          for r in range(3)], ip)
                 for ip in inst_pos] for c in comps]
        size = max(len(rows), len(inst_pos))
        cost = [[(rows[i][j] if i < len(rows) and j < len(inst_pos)
                  else 0.0) for j in range(size)] for i in range(size)]
        for i in range(len(rows), size):
            cost[i] = [0.0] * size
        col = hungarian(cost)
        total = sum(rows[i][col[i]] for i in range(len(rows))
                     if col[i] < len(inst_pos))
        return total / len(comps)

    # جستجو: برای هر چینش محور و هر لنگر، انتقال تکی + امتیاز ارزان
    # (کمینهٔ فاصله هر مرکز به نزدیک‌ترین نمونه — بدون تخصیص)؛ فقط
    # برندهٔ نهایی با مجارستانی داوری می‌شود (سرعت + دقت)
    def cheap_score(P, t):
        s = 0.0
        for c in comps:
            q = [P[r][0] * _comp_center(c)[0]
                 + P[r][1] * _comp_center(c)[1]
                 + P[r][2] * _comp_center(c)[2] + t[r]
                 for r in range(3)]
            s += min(_m.dist(q, ip) for ip in inst_pos)
        return s / len(comps)

    best = None
    for P in (_signed_permutations() if not proper_only
              else [m for m in _signed_permutations()
                    if (m[0][0] * (m[1][1] * m[2][2] - m[1][2] * m[2][1])
                        - m[0][1] * (m[1][0] * m[2][2] - m[1][2] * m[2][0])
                        + m[0][2] * (m[1][0] * m[2][1] - m[1][1] * m[2][0]))
                    > 0]):
        for ci, j in anchors:
            c0 = _comp_center(comps[ci])
            m0 = inst_pos[j]
            t = [m0[r] - _apply_m(P, c0)[r] for r in range(3)]
            score = cheap_score(P, t)
            if best is None or score < best['score']:
                best = {'P': P, 't': t, 'score': score}
    # داوری نهایی + بهبود انتقال: میانگین جفت‌های تخصیص‌یافته
    final = assignment_cost(best['P'], best['t'])
    return {'P': best['P'], 't': best['t'], 'score': final}, {
        'ok': True,
        'residual_mm': round(final, 2),
        'n_anchors': len(anchors)}


def _extract_mesh_components(obj_text: str, glb_data: bytes,
                             dxf_text: str) -> tuple:
    """مرحلهٔ مشترک خط لولهٔ هندسی: تجزیهٔ OBJ/GLB/DXF + تفکیک مؤلفه‌ها +
    ویژگی‌ها + سوراخ‌ها + دایره‌های polyline.

    خروجی: (comp_infos، فرمت، یادداشت مقیاس، گزارش تجزیه، یادداشت‌های
    تفکیک+دایره). هر comp_info = {'id','index','groups','feat','holes',
    'hole_notes','has_hole_geometry','component'} — مبنای مشترک تحلیل
    نقشهٔ موجود (service.analyze_visual_geometry) و مولد نقشه از مدل
    (blueprint_gen.generate_from_model)."""
    has_obj = bool(obj_text and obj_text.strip())
    has_glb = bool(glb_data)
    has_dxf = bool(dxf_text and dxf_text.strip())
    if sum(1 for x in (has_obj, has_glb, has_dxf) if x) != 1:
        raise GeometricImportError(
            'دقیقاً یکی از فایل‌های OBJ، GLB یا DXF لازم است')
    if has_glb:
        if len(glb_data) > MAX_GLB_BYTES:
            raise GeometricImportError(
                f'فایل GLB بزرگ‌تر از سقف {MAX_GLB_BYTES // 1024}KB است')
        parsed = meshio.parse_glb(glb_data)
        fmt = 'glb'
    elif has_dxf:
        if len(dxf_text.encode('utf-8')) > MAX_DXF_BYTES:
            raise GeometricImportError(
                f'فایل DXF بزرگ‌تر از سقف {MAX_DXF_BYTES // 1024}KB است')
        parsed = meshio.parse_dxf(dxf_text)
        fmt = 'dxf'
    else:
        if not isinstance(obj_text, str) or not obj_text.strip():
            raise GeometricImportError('متن فایل OBJ خالی است')
        if len(obj_text.encode('utf-8')) > MAX_OBJ_BYTES:
            raise GeometricImportError(
                f'فایل OBJ بزرگ‌تر از سقف {MAX_OBJ_BYTES // 1024}KB است')
        parsed = meshio.parse_obj(obj_text)
        fmt = 'obj'

    scale_note = _normalize_scale(parsed['components'])
    segmented = segment_mod.segment(parsed)
    components = segmented['components']
    if not components:
        raise GeometricImportError('در فایل هیچ مؤلفهٔ مش‌داری نیست')

    # ویژگی‌ها + سوراخ‌های هر مؤلفهٔ فیزیکی
    comp_infos = []
    for ci, comp in enumerate(components):
        feat = compute_features(comp)
        hd = detect_holes(comp, feat)
        comp_infos.append({
            'id': f'c{ci}', 'index': ci,
            'groups': comp.get('groups') or [],
            'feat': feat, 'holes': hd['holes'], 'hole_notes': hd['notes'],
            'has_hole_geometry': hd['has_hole_geometry'],
            'component': comp,
        })
    # دایره‌های دوبعدی (سوراخ ABF به‌شکل polyline) → قطعهٔ میزبان
    circle_notes, comp_infos = _attach_polyline_circles(comp_infos)
    # حامل‌های فقط-دایره حذف شدند → شماره‌گذاری ردیف‌ها تازه می‌شود؛
    # ماتریس نمره/تخصیص/مونتاژ همه با همین شماره‌ها کار می‌کنند
    for row, info in enumerate(comp_infos):
        info['index'] = row
    for info in comp_infos:
        if info['holes']:
            info['has_hole_geometry'] = True
    segment_notes = (segmented['parse_report'].get('segment_notes')
                     or []) + circle_notes
    return comp_infos, fmt, scale_note, parsed['parse_report'], segment_notes


class _DimOnlyPanel:
    """شبیهٔ ArcPanel برای نمونه‌های بدون فایل SCX — فقط ابعاد."""
    def __init__(self, inst):
        self.file_id = (inst.get('source') or {}).get('file') or ''
        self.length = float(inst.get('L') or 0)
        self.width = float(inst.get('Wd') or 0)
        self.thickness = float(inst.get('T') or 0)
        self.holes = []


def _normalize_scale(components: list[dict]) -> str | None:
    """تشخیص مقیاس واحد (متر در برابر میلی‌متر) از قطر کل مدل.

    مبلمان واقعی ۲۰۰ تا ۳۰۰۰ میلی‌متر است؛ قطر زیر ۲۰ واحد = متر →
    همهٔ رئوس ×۱۰۰۰. گزارش صادقانه برمی‌گردد."""
    xs, ys, zs = [], [], []
    for c in components:
        for v in c['vertices']:
            xs.append(v[0])
            ys.append(v[1])
            zs.append(v[2])
    if not xs:
        return None
    diag = math.dist((min(xs), min(ys), min(zs)), (max(xs), max(ys), max(zs)))
    if diag > 0.5 and diag < GLB_METERS_MAX_DIAG:
        for c in components:
            c['vertices'] = [(v[0] * 1000.0, v[1] * 1000.0, v[2] * 1000.0)
                              for v in c['vertices']]
        return (f'قطر مدل {diag:.2f} واحد بود — مقیاس glTF (متر) به '
                'میلی‌متر تبدیل شد (×۱۰۰۰)')
    return None


def _allowed_scx_panels(product):
    """پنل‌های SCX دارای مالکیت included برای «این» محصول (P0).

    فایل‌های مالکِ محصولات دیگر هرگز وارد تحلیل نمی‌شوند — حتی اگر
    از نظر ابعاد مشابه باشند."""
    from product.drill_archive import list_scx, parse_scx
    from product.ownership import resolve_product_archive_files

    paths = list_scx()
    if not paths:
        return {}, {'summary': {'total': 0, 'included': 0},
                    'files': [], 'allowed': []}
    panels = {}
    corrupt = []
    for p in paths:
        try:
            pn = parse_scx(p)
        except (ValueError, OSError):
            corrupt.append(p.stem)
            continue
        panels[pn.file_id] = pn
    own = resolve_product_archive_files(product, panels=list(panels.values()))
    allowed_ids = own['allowed']
    allowed = {fid: pn for fid, pn in panels.items() if fid in allowed_ids}
    report = {
        'summary': own['summary'],
        'files': own['files'],
        'allowed': sorted(allowed_ids),
        'corrupt': corrupt,
    }
    return allowed, report


def _find_host_panel(circle: dict, hosts: list) -> dict | None:
    """دایرهٔ دوبعدی → قطعهٔ میزبان: مرکز روی یکی از صفحه‌های OBB و
    محور دایره هم‌راستا با همان محور."""
    from .features import _dot, _sub
    c = circle['center']
    for h in hosts:
        obb = h['feat'].get('obb') or {}
        if not obb:
            continue
        ax, org, ext = obb['axes'], obb['origin'], obb['extents']
        rel = _sub(c, org)
        d = [_dot(rel, ax[k]) for k in range(3)]
        # مرکز باید داخل جعبهٔ میزبان باشد (۰٫۶mm تلورانس)
        if any(abs(d[k]) > ext[k] / 2 + 0.6 for k in range(3)):
            continue
        # و روی یکی از صفحه‌های OBB بنشیند؛ محور دایره هم‌راستای همان محور
        for k in range(3):
            on_face = abs(abs(d[k]) - ext[k] / 2) <= 0.6
            axn = abs(sum(circle['axis'][r] * ax[k][r] for r in range(3)))
            if on_face and axn >= 0.9:
                circle['local_position'] = [
                    round(d[0], 2), round(d[1], 2), round(d[2], 2)]
                circle['axis'] = [round(x, 4) for x in ax[k]]
                circle['face'] = ('-' if d[k] < 0 else '') + 'xyz'[k]
                circle['depth'] = None
                return h
    return None


def _attach_polyline_circles(comp_infos: list) -> list:
    """دایره‌های دوبعدی polyline (سوراخ ABF) را به قطعهٔ میزبان بچسبان.

    مؤلفهٔ حامل (گروهِ فقط-polyline، بدون face) پس برداشتِ دایره‌ها از
    فهرست مؤلفه‌ها حذف می‌شود — قطعهٔ فیزیکی نیست، نشانهٔ سوراخ است."""
    from .holes import circles_from_polylines
    notes = []
    carriers = set()
    carriers_with_circles = 0
    circles = []
    for info in comp_infos:
        comp = info['component']
        circs = circles_from_polylines(comp)
        if circs:
            circles.extend(circs)
        if not comp['faces'] and comp.get('polylines'):
            carriers.add(info['id'])
            if circs:
                carriers_with_circles += 1
    hosts = [i for i in comp_infos if i['id'] not in carriers]
    n_ok = 0
    for circ in circles:
        host = _find_host_panel(circ, hosts)
        if host is not None:
            host['holes'].append(circ)
            host['has_hole_geometry'] = True
            n_ok += 1
    for info in hosts:
        info['holes'].sort(key=lambda h: (h.get('local_position') or [0]))
    if circles:
        notes.append(
            f'{len(circles)} دایرهٔ دوبعدی (سوراخِ polyline) در خروجی بود؛ '
            f'{n_ok} تا روی قطعهٔ میزبان نشست'
            + (f' و {len(circles) - n_ok} تا میزبان نداشت (بی‌صاحب گزارش شد)'
               if n_ok < len(circles) else ''))
    if carriers:
        notes.append(
            f'{len(carriers)} گروهِ فقط-خط/دایره (بدون face) — '
            f'{carriers_with_circles} تا حامل سوراخ دوبعدی بودند و بقیه '
            'حاشیه (متن/نشانگر)؛ هیچ‌کدام قطعهٔ فیزیکی حساب نمی‌شوند')
    return notes, [i for i in comp_infos if i['id'] not in carriers]


def _assign_with_overrides(score_rows, comp_infos, instances, overrides):
    """تخصیص بهینهٔ سراسری + جفت‌های اجباری کاربر (§۷ و سخت‌سازی §۲).

    هویت هندسی (امضا) از هویت «نمونه» (uid) تفکیک شده است:
    - Override با «uid» پین می‌شود — شناسهٔ پایدار نمونه که برای قطعات
      تکراری/قرینه متمایز است (امضا + جایگاه در مدل) و به نام/ترتیب
      گروه‌ها وابسته نیست؛ سطر/ستونِ پین‌شده از ماتریس خارج می‌شود تا
      مجارستانی روی بقیهٔ آزاد بهینه بماند.
    - سازگاری عقب‌رو: Overrideهای قدیمیِ فقط-امضا فقط وقتی اعمال می‌شوند
      که امضا در مدل «یکتا» باشد؛ امضای مشترک بین چند مؤلفه = ابهام
      واقعی → نادیده با دلیل صریح، هرگز rows[0] تصادفی.
    - هدفِ تکراری (دو Override روی یک نمونه) = نادیده با دلیل.
    جفت پین‌شده آستانهٔ پذیرش را دور می‌زند (تصمیم صریح کاربر است) ولی
    در گزارش «override» علامت می‌خورد تا صادقانه دیده شود.
    خروجی: (نتیجهٔ تخصیص، گزارش applied/ignored، امضاها، uidها)."""
    n_comp = len(comp_infos)
    n_inst = len(instances)
    sigs = [matching_mod.component_signature(i['feat'], i['holes'])
            for i in comp_infos]
    uids = [matching_mod.component_uid(i) for i in comp_infos]
    if not score_rows:
        empty = {'pairs': [], 'unassigned': [], 'ambiguous': [],
                 'total': 0.0}
        return (empty, {'applied': [], 'ignored': [], 'n_pinned': 0,
                       'pinned': []}, sigs, uids)
    inst_cols = {inst['id']: k for k, inst in enumerate(instances)}
    pinned, applied, ignored = [], [], []
    drop_rows, drop_cols = set(), set()
    for o in overrides or []:
        if not isinstance(o, dict):
            continue
        uid = str(o.get('uid') or '')
        sig = str(o.get('sig') or '')
        target = o.get('inst') or o.get('target')
        col = inst_cols.get(target)
        if col is None or col in drop_cols:
            ignored.append({
                'uid': uid or None, 'sig': sig or None, 'target': target,
                'reason': ('هدف در این اندازه وجود ندارد یا قبلاً توسط '
                           'اصلاح دیگری مصرف شده است')})
            continue
        if uid:
            rows = [r for r in range(n_comp)
                    if uids[r] == uid and r not in drop_rows]
            if not rows:
                ignored.append({
                    'uid': uid, 'sig': sig or None, 'target': target,
                    'reason': ('نمونهٔ موردنظر در مدل فعلی نیست — قطعه '
                               'جابه‌جا/حذف شده یا فایل عوض شده است')})
                continue
        elif sig:
            rows = [r for r in range(n_comp)
                    if sigs[r] == sig and r not in drop_rows]
            if not rows:
                ignored.append({
                    'uid': None, 'sig': sig, 'target': target,
                    'reason': 'امضای هندسی این مؤلفه در مدل نیست'})
                continue
            if len(rows) > 1:
                ignored.append({
                    'uid': None, 'sig': sig, 'target': target,
                    'reason': (f'امضای هندسی بین {len(rows)} مؤلفهٔ '
                               'تکراری مشترک است و مشخص نیست اصلاح برای '
                               'کدام است — با uid نمونه تکرار کنید؛ '
                               'تصادفی اعمال نمی‌شود')})
                continue
        else:
            ignored.append({
                'uid': None, 'sig': None, 'target': target,
                'reason': 'اصلاح بدون شناسهٔ نمونه (uid) یا امضا است'})
            continue
        pinned.append((rows[0], col))
        drop_rows.add(rows[0])
        drop_cols.add(col)
        applied.append({'uid': uids[rows[0]], 'sig': sigs[rows[0]],
                        'inst': target})
    keep_rows = [r for r in range(n_comp) if r not in drop_rows]
    keep_cols = [c for c in range(n_inst) if c not in drop_cols]
    sub = [[score_rows[r][c] for c in keep_cols] for r in keep_rows]
    sub_result = assignment_mod.assign_optimal(sub)
    row_of = {sr: r for sr, r in enumerate(keep_rows)}
    col_of = {sc: c for sc, c in enumerate(keep_cols)}
    pairs = [(row_of[i], col_of[j], s) for i, j, s in sub_result['pairs']]
    unassigned = [row_of[i] for i in sub_result['unassigned']]
    ambiguous = []
    for a in sub_result['ambiguous']:
        a2 = dict(a)
        a2['component'] = row_of[a['component']]
        if a.get('instance') in col_of:
            a2['instance'] = col_of[a['instance']]
        ambiguous.append(a2)
    for r, c in pinned:
        pairs.append((r, c, score_rows[r][c]))
    total = round(sum(p[2] for p in pairs), 4)
    return ({'pairs': pairs, 'unassigned': unassigned,
             'ambiguous': ambiguous, 'total': total},
            {'applied': applied, 'ignored': ignored,
             'n_pinned': len(pinned),
             'pinned': [{'comp_row': r, 'inst_col': c,
                         'comp': f'c{r}', 'uid': uids[r],
                         'inst': instances[c]['id'] if instances else None}
                        for r, c in pinned]},
            sigs, uids)


def analyze_visual_geometry(product, obj_text: str = '',
                            glb_data: bytes = b'',
                            dxf_text: str = '',
                            user=None,
                            overrides: list | None = None) -> dict:
    """خط لولهٔ کامل تحلیل هندسی → پیشنهاد (هیچ بازنگری‌ای تغییر نمی‌کند).

    overrides (§۷ مأموریت — اصلاح کاربر): [{'sig': امضای هندسی مؤلفه,
    'inst': شناسهٔ نمونه}] — جفت‌های اجباری پیش از تخصیص سراسری پین
    می‌شوند؛ امضا هندسی است نه شمارهٔ ردیف، پس با تغییر ترتیب گروه‌ها
    یا اجرای مجدد تشخیص، اصلاح کاربر از بین نمی‌رود. Overrideهای اعمال
    و نادیده‌شده در پیشنهاد و در visual_map ذخیره می‌شوند."""
    from geometry.models import ProductDefinition
    from geometry.services import approved_revision, draft_revision
    from geometry.core.solve import solve
    from geometry.visual import _wireframe

    comp_infos, fmt, scale_note, parse_report, segment_notes = \
        _extract_mesh_components(obj_text, glb_data, dxf_text)

    # نمونه‌های موتور — بازنگری در حال نمایش (پیش‌نویس اگر هست)
    rev = draft_revision(product) or approved_revision(product)
    if rev is None:
        raise GeometricImportError('این محصول هنوز نقشهٔ هندسی ندارد')
    solved = solve(rev.data)
    if not solved['ok']:
        raise GeometricImportError(
            'نقشهٔ فعلی در solve خطا دارد؛ پیش از تحلیل هندسی اصلاحش کنید: '
            + '؛ '.join(e['message'] for e in solved['errors'][:3]))
    instances = solved['instances']

    # پنل‌های SCX مالکِ این محصول + اتصال به نمونه‌ها از source.file
    allowed_panels, ownership_report = _allowed_scx_panels(product)
    panel_for_inst = {}
    for inst in instances:
        fid = (inst.get('source') or {}).get('file')
        panel_for_inst[inst['id']] = (
            allowed_panels.get(fid) if fid else None) or _DimOnlyPanel(inst)
    n_scx_inst = sum(1 for i in instances
                     if (i.get('source') or {}).get('file')
                     and panel_for_inst[i['id']].__class__.__name__
                     == 'ArcPanel')

    # تراز خودکار جهان OBJ → موتور (در نبود سوراخ، جایگاه تنها سیگنال
    # تفکیک قطعات هم‌بعد است؛ بدون تراز همهٔ مؤلفه‌ها «مبهم» می‌مانند).
    # مرکز مؤلفه = مرکز OBB (سخت‌سازی §۲) — میانگین رئوس با تراکم رئوس
    # دور سوراخ‌ها سوگیرانه است و جایگاه را ضعیف می‌کند
    align, align_report = estimate_world_alignment(comp_infos, instances)
    if align:
        for info in comp_infos:
            info['centroid_engine'] = _apply_m(
                align['P'], _comp_center(info))
            for r in range(3):
                info['centroid_engine'][r] += align['t'][r]
            info['centroid_engine'] = [round(c, 2)
                                       for c in info['centroid_engine']]
    else:
        for info in comp_infos:
            info['centroid_engine'] = _comp_center(info)

    # ماتریس نمره: مؤلفه (سطر) × نمونه (ستون) — جایگاه با مرکزِ ترازشده
    score_rows = []
    for info in comp_infos:
        row = []
        for inst in instances:
            panel = panel_for_inst[inst['id']]
            res = matching_mod.compare_component_scx(
                info['component'], info['feat'], info['holes'], panel,
                world_pos=inst['pos'],
                centroid=info.get('centroid_engine'))
            row.append(res['score'])
        score_rows.append(row)

    # Override کاربر (§۷): جفت‌های اجباری پیش از تخصیص پین می‌شوند؛
    # ذخیره‌شده‌های قبلی visual_map با ورودی تازه ادغام می‌شوند تا اصلاح
    # با اجرای مجدد تشخیص از بین نرود
    from geometry.models import ProductDefinition as _PD
    # پرس‌وجوی تازه: نوشتنِ فراخوان قبل روی نمونهٔ دیگری از سطر بوده و
    # کش رابطهٔ Django ممکن است کهنه باشد (تست‌ها/فرایند درون‌حافظه‌ای)
    _defn = _PD.objects.filter(product=product).first()
    stored_ovs = []
    if _defn is not None:
        stored_ovs = ((_defn.visual_map or {}).get('geometric')
                      or {}).get('overrides') or []
    # کلید = uid نمونه (متمایز برای تکراری‌ها)؛ عقب‌رو: sig
    merged_ovs = {str(o.get('uid') or o.get('sig')): o for o in stored_ovs
                  if isinstance(o, dict) and (o.get('uid') or o.get('sig'))}
    for o in overrides or []:
        if isinstance(o, dict) and (o.get('uid') or o.get('sig')):
            merged_ovs[str(o.get('uid') or o.get('sig'))] = o
    merged_ovs = list(merged_ovs.values())

    result, ov_report, sigs, uids = _assign_with_overrides(
        score_rows, comp_infos, instances, merged_ovs)
    inst_by_idx = instances
    pinned_pairs = {(p['comp_row'], p['inst_col'])
                    for p in ov_report['pinned']}
    pair_inst = {i: j for i, j, _ in result['pairs']}
    ambiguous_by_comp = {a['component']: a for a in result['ambiguous']}

    # جدول مؤلفه‌ها برای UI (§۱۲) + وایرفریم برای هایلایت نمایشگر
    comp_out = []
    wire_budget = 16000
    for info in comp_infos:
        ci = info['index']
        matched_j = pair_inst.get(ci)
        entry = {
            'id': info['id'],
            'groups': info['groups'],
            'n_vertices': info['feat']['n_vertices'],
            'n_faces': info['feat']['n_faces'],
            'dims_mm': info['feat']['dims_mm'],
            'thickness': info['feat']['thickness'],
            'volume_mm3': info['feat']['volume'],
            'area_mm2': info['feat']['area'],
            'watertight': info['feat']['watertight'],
            'bbox': info['feat']['bbox'],
            'n_holes': len(info['holes']),
            'has_hole_geometry': info['has_hole_geometry'],
            # یادداشتِ «سوراخ در مش نیست» فقط وقتی می‌ماند که هیچ
            # سوراخی (سیلندر یا دایرهٔ دوبعدی) به این قطعه نچسبیده باشد
            'hole_notes': [n for n in info['hole_notes']
                          if not (info['holes'] and n.startswith(
                              'هیچ هندسهٔ سوراخ‌کاری در مش'))],
            'sig': sigs[info['index']],
            'uid': uids[info['index']],
        }
        wire = _wireframe(info['component']['vertices'],
                          info['component']['faces'])
        if wire is not None and len(wire['v']) <= wire_budget:
            wire_budget -= len(wire['v'])
            entry['wire'] = wire
        if matched_j is None:
            entry['match'] = {
                'status': 'unmatched',
                'reason': 'هیچ کاندید بالای آستانهٔ پذیرش نبود',
            }
        else:
            inst = inst_by_idx[matched_j]
            cmp_res = matching_mod.compare_component_scx(
                info['component'], info['feat'], info['holes'],
                panel_for_inst[inst['id']], world_pos=inst['pos'],
                centroid=info.get('centroid_engine'))
            top = sorted(
                ((score_rows[ci][k], inst_by_idx[k]) for k in range(len(instances))),
                key=lambda t: -t[0])[:3]
            amb = ambiguous_by_comp.get(ci)
            entry['match'] = {
                'status': 'ambiguous' if amb else 'matched',
                'inst': inst['id'], 'inst_name': inst['name'],
                'part': inst['part'], 'role': inst.get('role'),
                'scx': (inst.get('source') or {}).get('file') or None,
                'score': round(score_rows[ci][matched_j], 4),
                'score_details': cmp_res['score_details'],
                'reasons': cmp_res['reasons'],
                'd4': cmp_res['d4'],
                'n_holes_matched': cmp_res['n_holes_matched'],
                'override': (ci, matched_j) in pinned_pairs,
                'candidates': [
                    {'inst': t[1]['id'], 'name': t[1]['name'],
                     'score': round(t[0], 4)} for t in top],
            }
        comp_out.append(entry)

    # بازسازی مونتاژ — سوراخ‌های مؤلفه‌های تخصیص‌یافته در مختصات جهانی
    comp_holes = {}
    for info in comp_infos:
        comp_holes[info['index']] = info['holes']
    assembly = reconstruct_assembly(
        comp_holes,
        [(i, instances[j]['id'], s) for i, j, s in result['pairs']],
        solved.get('joints') or [])
    # گراف مونتاژ (§۵ مأموریت): node = نمونه، edge = رابطهٔ اتصال با
    # سوراخ‌ها/نوع/جهت/موقعیت/فاصله/اطمینان/منشأ — همه «پیشنهاد»
    inst_labels = {i['id']: {'name': i['name'], 'part': i['part'],
                             'role': i.get('role')}
                   for i in instances}
    assembly_graph = build_assembly_graph(
        comp_holes, result['pairs'], solved.get('joints') or [],
        inst_labels)

    matched_ids = {c['match'].get('inst') for c in comp_out
                   if c['match']['status'] != 'unmatched'}
    missing = [{'inst': i['id'], 'name': i['name']}
               for i in instances if i['id'] not in matched_ids]
    n_amb = sum(1 for c in comp_out if c['match']['status'] == 'ambiguous')
    n_un = sum(1 for c in comp_out if c['match']['status'] == 'unmatched')
    n_holes = sum(len(i['holes']) for i in comp_infos)
    has_hole = any(i['has_hole_geometry'] for i in comp_infos)
    summary = (
        f'{len(comp_out)} مؤلفهٔ فیزیکی؛ '
        f'{len(comp_out) - n_un - n_amb} تطبیق‌شده، {n_amb} مبهم، '
        f'{n_un} بی‌تطبیق؛ {len(missing)} نمونهٔ بی‌تصویر'
        + (f'؛ {n_holes} سوراخ استخراج شد'
           if has_hole else
           '؛ هیچ هندسهٔ سوراخی در مش نیست — تطبیق سوراخ با SCX انجام '
           'نشد (§۱۱)')
        + (f'؛ تراز خودکار مختصات (خطای {align_report["residual_mm"]}mm)'
           if align_report.get('ok') else '')
        + ('؛ مدل جدا (exploded) است' if assembly['exploded'] else ''))

    proposal = {
        'mode': 'geometric', 'version': 2, 'format': fmt,
        'revision': rev.number,
        'imported_by': getattr(user, 'username', None),
        'scale_note': scale_note,
        'parse_report': parse_report,
        'segment_notes': segment_notes,
        'world_alignment': _alignment_report_fields(
            align, align_report,
            'بدون لنگرِ معتبر، مراکز در دستگاه موتور تراز نشدند — '
            'امتیاز جایگاه معنای مطلق ندارد و ابهام صادقانه می‌ماند'),
        'ownership': ownership_report,
        'components': comp_out,
        'assignment': {
            'n_pairs': len(result['pairs']),
            'total_score': result['total'],
            'unassigned': [comp_out[i]['id']
                           for i in result['unassigned']],
            'n_ambiguous': len(result['ambiguous']),
        },
        'assembly': assembly,
        'assembly_graph': assembly_graph,
        'overrides': merged_ovs,
        'override_report': {
            'applied': ov_report['applied'], 'ignored': ov_report['ignored'],
            'n_pinned': ov_report['n_pinned'],
        },
        'missing': missing,
        'report': {
            'n_components': len(comp_out),
            'n_instances': len(instances),
            'n_matched': len(comp_out) - n_un - n_amb,
            'n_ambiguous': n_amb,
            'n_unmatched': n_un,
            'n_missing': len(missing),
            'n_holes_found': n_holes,
            'has_hole_geometry': has_hole,
            'n_scx_matched_instances': n_scx_inst,
            'exploded': assembly['exploded'],
            'summary': summary,
        },
    }

    # ذخیرهٔ پیشنهاد — بازنگری/نقشه دست‌نخورده؛ فقط آینهٔ visual_map
    defn = ProductDefinition.objects.get(product=product)
    vm = dict(defn.visual_map or {})
    vm['geometric'] = proposal
    defn.visual_map = vm
    defn.save(update_fields=['visual_map', 'updated_at'])
    return proposal
