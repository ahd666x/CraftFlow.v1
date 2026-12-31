# -*- coding: utf-8 -*-
"""مولد نقشهٔ پارامتریک از مدل سه‌بعدی (فاز D — قلب مأموریت §۴).

«Geometric Reconstruction → Parametric Blueprint Generator»: نتیجهٔ تطبیق
هندسی + گراف مونتاژ را به یک Blueprint پارامتریک معتبر تبدیل می‌کند —
بدون نیاز به طراحی دستی اولیه:

    OBJ/GLB/DXF ──(meshio/segment/features/holes)──▶ مؤلفه‌های فیزیکی
    آرشیو SCX + BOM/CUT ──(drill_archive.analyze)──▶ پنل‌ها + نقش + چیدمان r55
                         ──(matching + assignment)──▶ تخصیص مؤلفه↔پنل
    فریم هر پنل از «موقعیت واقعی مدل» ساخته می‌شود (جایگزین حدس‌های
    چیدمان r55) و اتصال‌ها دوباره از هم‌راستایی سوراخ‌ها بازسازی می‌شوند.
    سپس همان خط لولهٔ بوت‌استرپ: blueprint_from_analysis +
    parametrize_blueprint — موتور موجود بازنویسی نمی‌شود.

دو مسیر:
- با آرشیو: پنل‌ها از SCX (هویت بارکدی + سوراخ‌های ماشین‌کاری)؛ فریم
  از مدل؛ اتصال‌ها از هم‌راستایی سوراخ‌های واقعی مدل.
- بدون آرشیو (BOM/CUT فقط): پنل‌ها از ردیف‌های BOM (ابعاد) + سوراخ‌ها
  از مش (پیشنهادی — هرگز خودکار تأیید نمی‌شوند).

قواعد صداقت (§۱۱ مأموریت):
- مدل جدا (exploded) یا نامتراز → جای‌گذاری از آرشیو نگه داشته می‌شود
  و صادقانه گزارش می‌شود؛ امضای قطعه‌ها همچنان معتبر است.
- مؤلفهٔ بی‌تطبیق هرگز به قطعه‌ای «فرض» نمی‌شود — گزارش می‌شود.
- پنلی که در مدل نیست «بی‌تصویر» گزارش می‌شود، نه حذف.
- چرخش آزاد قطعه (خارج از محورهای جهان) قابل‌بیان در اسکیمای v1
  نیست → همان قطعه فریم آرشیو می‌گیرد و گزارش می‌شود.
- هیچ فایل غیرمالک این محصول (P0) هرگز وارد تحلیل نمی‌شود (مالکیت
  در drill_archive.analyze با resolve_product_archive_files اعمال می‌شود).
"""

from __future__ import annotations

import hashlib
import math

from . import matching as matching_mod
from .service import (
    GeometricImportError,
    _apply_m,
    _assign_with_overrides,
    _comp_center,
    _extract_mesh_components,
)

_AXIS_SNAP_DOT = 0.986        # ~۹٫۵ درجه؛ بیشتر = چرخش آزاد
_EXTENT_TOL_MM = 60.0         # ناهمخوانی کل گستره ↔ ابعاد بدنه (W+H+D)


def _snap_axis(vec):
    """بردار → محور جهان ±e؛ None اگر چرخش آزاد (بیرون قابلیت اسکیما)."""
    k = max(range(3), key=lambda i: abs(vec[i]))
    if abs(vec[k]) < _AXIS_SNAP_DOT:
        return None
    out = [0.0, 0.0, 0.0]
    out[k] = 1.0 if vec[k] > 0 else -1.0
    return out


def _cross(a, b):
    return [a[1] * b[2] - a[2] * b[1],
            a[2] * b[0] - a[0] * b[2],
            a[0] * b[1] - a[1] * b[0]]


def _transform(P, t, p):
    q = _apply_m(P, p)
    return [q[r] + t[r] for r in range(3)]


# ── تراز جهان مدل → جهان موتور (بدون آرشیو) ─────────────────────────────

def _heuristic_alignment(comp_infos):
    """تراز اکتشافی در نبود آرشیو: رأی‌گیری محورِ ضخامت قطعه‌ها.

    در مبلمان، صفحه‌های افقی (کف/سقف/طبقه) بیش از وادارها هستند و محور
    نازکشان «بالا» است؛ رأی اکثریت محور y (ارتفاع) را می‌دهد. از دو محور
    باقی‌مانده، بزرگ‌تر = x (پهنا) و کوچک‌تر = z (عمق). سپس گوشهٔ کمینه
    به مبدأ موتور می‌نشیند. فرض‌ها صادقانه گزارش می‌شوند — نه اینکه
    بی‌سروصدا اجرا شوند."""
    votes = [0, 0, 0]
    lo_all = hi_all = None
    for info in comp_infos:
        obb = (info['feat'].get('obb') or {})
        axes, ext = obb.get('axes'), obb.get('extents')
        if axes and ext:
            thin = min(range(3), key=lambda k: ext[k])
            ax = _snap_axis(axes[thin])
            if ax is not None:
                votes[max(range(3), key=lambda i: abs(ax[i]))] += 1
        bbox = info['feat'].get('bbox')
        if bbox:
            lo, hi = bbox['lo'], bbox['hi']
            lo_all = lo if lo_all is None else \
                [min(lo_all[i], lo[i]) for i in range(3)]
            hi_all = hi if hi_all is None else \
                [max(hi_all[i], hi[i]) for i in range(3)]
    if lo_all is None:
        return None, {'ok': False,
                      'reason': 'مدل بدون هندسهٔ قابل‌اندازه‌گیری است'}
    up = max(range(3), key=lambda i: votes[i])
    rest = [i for i in range(3) if i != up]
    ext = [hi_all[i] - lo_all[i] for i in range(3)]
    x_ax = rest[0] if ext[rest[0]] >= ext[rest[1]] else rest[1]
    z_ax = next(i for i in rest if i != x_ax)
    perm = {x_ax: 0, up: 1, z_ax: 2}       # محور مدل → محور موتور
    P = [[0.0] * 3 for _ in range(3)]
    for model_ax, engine_ax in perm.items():
        P[engine_ax][model_ax] = 1.0
    t = [-v for v in _apply_m(P, lo_all)]
    return {'P': P, 't': t}, {
        'ok': True, 'residual_mm': None, 'method': 'heuristic',
        'n_anchors': 0, 'votes': votes,
        'assumption': ('محور ارتفاع از رأی‌گیری صفحه‌های افقی و پهنا از '
                       'بزرگ‌ترین امتداد باقی‌مانده گرفته شد — آرشیو برای '
                       'تراز قطعی در دسترس نبود؛ در صورت آینه/چرخش بودن '
                       'مدل، ویرایشگر جهت‌ها را اصلاح می‌کند')}


def _extent_alignment(model_bounds, an):
    """قرارداد محورها از تطبیق گسترهٔ مدل با ابعاد بدنهٔ آرشیو.

    مدلِ مونتاژ واقعی است: امتداد هر محورش ≈ بعد متناظر بدنه (W/H/D —
    از خود قطعه‌ها، مستقل از جهت‌گیری‌های فریم r55 که گاهی پیش‌فرض
    نادرست دارد). جایگشتِ با کمینهٔ ناهمخوانی؛ علامت‌ها مثبت و انتقال
    از گوشهٔ کمینه (قرارداد کارگاه: مبدأ = پایین-عقب-چپ)."""
    import itertools
    ext = list(model_bounds['size'])
    dims = [float(an['W']), float(an['H']), float(an['D'])]
    if any(e <= 0 for e in ext):
        return None, {'ok': False,
                      'reason': 'مدل بدون گسترهٔ قابل‌اندازه‌گیری است'}
    best = None
    for perm in itertools.permutations(range(3)):
        mism = sum(abs(ext[i] - dims[perm[i]]) for i in range(3))
        if best is None or mism < best[0]:
            best = (mism, perm)
    mism, perm = best
    if mism > _EXTENT_TOL_MM:
        return None, {
            'ok': False,
            'reason': (f'گسترهٔ مدل ({ext[0]:g}×{ext[1]:g}×{ext[2]:g}) با '
                       f'ابعاد بدنهٔ آرشیو ({dims[0]:g}×{dims[1]:g}×'
                       f'{dims[2]:g}) نمی‌خواند — اختلاف {mism:.0f}میلی')}
    P = [[0.0] * 3 for _ in range(3)]
    for i, k in enumerate(perm):        # محور مدل i → محور موتور k
        P[k][i] = 1.0
    t = [-v for v in _apply_m(P, model_bounds['lo'])]
    return {'P': P, 't': t}, {
        'ok': True, 'method': 'extents', 'residual_mm': round(mism, 2),
        'mismatch_mm': round(mism, 2), 'n_anchors': 3}


# ── انتخاب جهت‌گیری D4 با سازگاری ابعاد ─────────────────────────────────

def _choose_d4(mesh_sig, panel, snap=None, ref_frame=None):
    """بهترین D4 — آبشار تصمیم (§۴ مأموریت):

    ۱. امتیاز سوراخ‌های صورت بزرگ (وزن دو برابر) — قوی‌ترین سیگنال.
    ۲. سازگاری با جهت‌گیری r55 همان پنل (u/v در جهان موتور) — پنل‌های
       بدون سوراخ صورت بزرگ (تسمه پشت/پشت‌کار) فقط با این تفکیک می‌شوند؛
       علامت هم مهم است: u معکوس، لبهٔ scx=0 را به سر مقابل می‌برد و
       کانال‌های لبه از اتصال می‌افتند (اثبات: ۴ کانال باز dayan32).
    ۳. سازگاری امتداد u با طول پنل — پشتیبان نبودِ مرجع."""
    from .matching import D4, DIM_TOL_MM, _match_holes, _scx_bigface_holes
    scx_h = _scx_bigface_holes(panel)
    ext = list(mesh_sig.get('obb_ext') or [0.0, 0.0, 0.0])
    best = None
    for d4 in D4:
        su, tu, sv, tv = d4
        hole_score, n, _m = _match_holes(mesh_sig['bigface_holes'], scx_h,
                                         su, tu, sv, tv)
        ext_u = abs(su) * ext[0] + abs(tu) * ext[1]
        ext_v = abs(sv) * ext[0] + abs(tv) * ext[1]
        dims_ok = (abs(ext_u - float(panel.length)) <= DIM_TOL_MM
                   and abs(ext_v - float(panel.width)) <= DIM_TOL_MM)
        orient_bonus = 0.0
        if snap is not None and ref_frame is not None:
            u_w = [su * snap[0][k] + tu * snap[1][k] for k in range(3)]
            v_w = [sv * snap[0][k] + tv * snap[1][k] for k in range(3)]
            orient_bonus = (
                sum(u_w[k] * ref_frame.u_hat[k] for k in range(3))
                + sum(v_w[k] * ref_frame.v_hat[k] for k in range(3)))
        total = (2.0 * hole_score + (1.0 if dims_ok else 0.0)
                 + 0.5 * orient_bonus)
        if best is None or total > best[0]:
            best = (total, d4, hole_score, n, dims_ok)
    return {'d4': best[1], 'hole_score': best[2], 'n_matched': best[3],
            'dims_ok': best[4]}


def _engine_snap(obb, P):
    """محورهای OBB در جهان موتور + قفل به محورهای جهان (±e).

    خروجی: ([e0,e1,e2] | None) — None یعنی چرخش آزاد (قابل‌بیان نیست)."""
    e_axes = [[sum(P[r][k] * obb['axes'][j][k] for k in range(3))
               for r in range(3)] for j in range(3)]
    snap = [_snap_axis(a) for a in e_axes]
    if any(s is None for s in snap):
        return None
    return snap


def _synth_frame(comp_info, panel, P, t):
    """فریم پنل از هندسهٔ واقعی مدل (§۳-۴) — جای‌گذاری، نه حدس.

    OBB مؤلفه → محورهای جهان؛ جهت‌گیری u/v از D4ِ تطبیق سوراخ/ابعاد؛
    مرکز از OBB مدل. خروجی: (Frame, orient) یا (None, دلیل)."""
    from geometry.core.frame import Frame, box_size
    feat = comp_info['feat']
    obb = feat.get('obb')
    if not obb:
        return None, 'بدون OBB — هندسهٔ قابل‌اندازه‌گیری نیست'
    snap = _engine_snap(obb, P)
    if snap is None:
        return None, ('چرخش آزاد قطعه بیرون محورهای جهان — در اسکیمای '
                      'v1 قابل‌بیان نیست؛ فریم آرشیو نگه داشته شد')
    mesh_sig = matching_mod.mesh_signature(
        comp_info['component'], feat, comp_info['holes'])
    mesh_sig['obb_ext'] = obb.get('extents') or [0.0, 0.0, 0.0]
    # مرجع جهت‌گیری r55 — قبل از بازنویسی فریم خوانده می‌شود
    orient = _choose_d4(mesh_sig, panel, snap=snap, ref_frame=panel.frame)
    su, tu, sv, tv = orient['d4']
    u_hat = [su * snap[0][i] + tu * snap[1][i] for i in range(3)]
    v_hat = [sv * snap[0][i] + tv * snap[1][i] for i in range(3)]
    n6 = _cross(u_hat, v_hat)
    pos = _transform(P, t, obb['origin'])
    size = box_size(u_hat, float(panel.length), v_hat, float(panel.width),
                    n6, float(panel.thickness))
    return (Frame(panel.name, pos, size, u_hat, v_hat, n6), orient)


# ── سوراخ مش → ArcHole (مسیر بدون آرشیو) ────────────────────────────────

def _mesh_holes_to_arc(comp_info, panel, P, frame, d4):
    """سوراخ‌های استخراج‌شده از مش → ArcHole در مختصات محلی پنل.

    فاقدِ فایل SCX: هویت قطعه از BOM می‌آید؛ سوراخ‌ها «پیشنهاد»اند و
    باید در استودیو تأیید شوند (§۶ — سوراخ بدون فایل هرگز approved
    نمی‌شود). مختصات (u,v) با D4ِ فریم به مختصات گوشه‌مبنای پنل
    می‌روند؛ صورت ۵/۶ از سمتِ فیزیکی سوراخ در مدل."""
    from product.drill_archive import ArcHole
    obb = comp_info['feat'].get('obb') or {}
    snap = _engine_snap(obb, P)
    if snap is None:
        return []
    s_n6 = 1.0 if sum(snap[2][i] * frame.n6[i] for i in range(3)) > 0 else -1.0
    su, tu, sv, tv = d4
    out = []
    for h in comp_info['holes']:
        lp = h.get('local_position')
        if not lp or h.get('type') != 'drill':
            continue
        u, v, lz = float(lp[0]), float(lp[1]), float(lp[2])
        face = '6' if lz * s_n6 > 0 else '5'
        depth = h.get('depth')
        if depth is None and h.get('through') is True:
            depth = float(panel.thickness)
        out.append(ArcHole(
            'drill', face,
            round(su * u + tu * v + float(panel.length) / 2, 2),
            round(sv * u + tv * v + float(panel.width) / 2, 2),
            dia=round(float(h.get('diameter') or 0), 2),
            depth=round(float(depth), 2) if depth is not None else None))
    return out


# ── مولد اصلی ───────────────────────────────────────────────────────────

def generate_from_model(product, obj_text: str = '',
                         glb_data: bytes = b'',
                         dxf_text: str = '',
                         overrides: list | None = None) -> tuple:
    """مدل سه‌بعدی + آرشیو + BOM → (سند نقشهٔ پارامتریک، گزارش).

    سند خروجی همان اسکیمای blueprint_from_analysis است (قابل solve)؛
    هیچ بازنگری‌ای این‌جا ذخیره نمی‌شود — ذخیره در services است (فاز E).
    گزارش شامل: تطبیق‌ها با امتیاز و دریفت موقعیت، گراف مونتاژ،
    Overrideهای اعمال/نادیده، خلاصهٔ پارامتری‌سازی و کاوش‌ها."""
    from product.drill_archive import analyze as archive_analyze

    comp_infos, fmt, scale_note, parse_report, segment_notes = \
        _extract_mesh_components(obj_text, glb_data, dxf_text)

    an = archive_analyze(product)          # None اگر آرشیو scx خالی باشد
    archive_mode = an is not None

    # ── کاندیدها و تطبیق ─────────────────────────────────────────────
    from product.drill_archive import ArcPanel, _part_dims, _part_thick

    def _bom_panel(part, i):
        """کاندید ابعادی از ردیف BOM بدون فایل scx (منبع اول §۶ مأموریت).

        هویت = عضویت قطعه در BOM؛ هندسه = مش. file_id خالی می‌ماند
        (source اسناد kind=bom می‌گیرد — نه ارجاع فایل جعلی)."""
        L, W = _part_dims(part)
        pn = ArcPanel(
            file_id='', length=float(L), width=float(W),
            thickness=float(_part_thick(part)),
            part_name=(getattr(part, 'f2', '') or part.name or '').strip(),
            part=part, matched_by='bom', role='part')
        pn.name = pn.label = pn.part_name
        pn.cand_key = f'bom:{part.pk}:{i}'
        return pn

    panels = []
    candidates = []
    entries = []
    if archive_mode:
        panels = list(an['panels'])
        candidates = [pn for pn in panels if pn.role != 'alt']
        for pn in candidates:
            pn.cand_key = pn.file_id
        entries = list(an['entries'])
        # ردیف‌های BOM بدون فایل scx و غیر-نازک: کاندید ابعادی — مش
        # هندسه‌اش را می‌دهد؛ عضویت BOM هویتش را (تسمه/تختهٔ بی‌فایل)
        part_pks = {getattr(pn.part, 'pk', None) for pn in panels}
        for i, part in enumerate(an.get('left_parts') or []):
            if getattr(part, 'pk', None) in part_pks:
                continue          # پشت‌کار نازک از قبل panel است
            if _part_thick(part) <= 6:
                continue          # نازک — به‌عنوان back اضافه شده
            L, W = _part_dims(part)
            if not L or not W:
                continue
            candidates.append(_bom_panel(part, i))
    else:
        # بدون آرشیو: کاندید = همهٔ ردیف‌های BOM (ابعاد قطعهٔ ثبت‌شده)
        for i, pb in enumerate(product.bom.all()):
            part = pb.part
            L, W = _part_dims(part)
            if not L or not W:
                continue
            pn = _bom_panel(part, i)
            candidates.append(pn)
            entries.append((i, part))
    for pn in candidates:
        if not getattr(pn, 'cand_key', ''):
            pn.cand_key = pn.file_id or f'bom:{getattr(pn.part, "pk", 0)}'

    # ── تراز جهان مدل → جهان موتور ───────────────────────────────────
    # با آرشیو: تطبیق گسترهٔ مدل با W/H/D آرشیو (مستقل از فریم‌های r55).
    # موفق → مدل «مونتاژِ واقعیِ هم‌خوان با آرشیو» است و موقعیتش ملاک
    # جای‌گذاری است؛ ناکام (مدل جدا/ناهم‌خوان) → چیدمان آرشیو ملاک
    # می‌ماند و صادقانه گزارش می‌شود. بدون آرشیو: اکتشافی + گزارش فرض.
    model_bounds = _model_bounds(comp_infos,
                                 [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0],
                                  [0.0, 0.0, 1.0]], [0.0, 0.0, 0.0])
    align = None
    align_report = {'ok': False, 'reason': 'مرجعی برای تراز نیست'}
    if archive_mode:
        align, align_report = _extent_alignment(model_bounds, an)
    else:
        align, align_report = _heuristic_alignment(comp_infos)
        if align is None:
            raise GeometricImportError(
                'تراز جهان مدل ممکن نشد: '
                + str(align_report.get('reason')))
    use_model_frames = align is not None
    exploded = archive_mode and not use_model_frames
    P = t = None
    if align is not None:
        P, t = align['P'], align['t']

    # ── تطبیق دو-مرحله‌ای مؤلفه ↔ کاندید (§۴) ────────────────────────
    # مرحلهٔ ۱ (همیشه): امضای هندسی — ابعاد/ضخامت/سوراخ‌ها با D4.
    # مرحلهٔ ۲ (تراز شد): جملهٔ جایگاه به ماتریس اضافه می‌شود — مرکز
    # مؤلفه در جهان موتور در برابر جای r55 همان پنل؛ قطعات هم‌بعد با
    # سوراخ متقارن (سقف/کف، طبقه‌ها) فقط با جایگاه از هم تفکیک می‌شوند.
    score_rows = []
    for info in comp_infos:
        row = []
        for pn in candidates:
            res = matching_mod.compare_component_scx(
                info['component'], info['feat'], info['holes'], pn,
                world_pos=(pn.frame.pos
                           if use_model_frames and pn.frame else None),
                centroid=(P and _transform(P, t, _comp_center(info))
                          or None))
            row.append(res['score'])
        score_rows.append(row)

    cand_dicts = [{'id': pn.cand_key} for pn in candidates]
    result, ov_report, sigs = _assign_with_overrides(
        score_rows, comp_infos, cand_dicts, overrides or [])
    pair_cand = {i: j for i, j, _s in result['pairs']}
    matched_cols = set(pair_cand.values())
    # بهترین کاندیدهای هر مؤلفه — برای رابط اصلاح کاربر (§۹)
    top_cands = {}
    for info in comp_infos:
        ci = info['index']
        top_cands[ci] = sorted(
            ((score_rows[ci][k], candidates[k].cand_key,
              candidates[k].part_name or candidates[k].name
              or candidates[k].file_id)
             for k in range(len(candidates))
             if score_rows[ci][k] >= matching_mod.MIN_ACCEPT_SCORE),
            reverse=True)[:3]

    # ── فریم‌ها: مدل ملاک است (مونتاژ باشد)؛ آرشیو fallback جدا/شکست ──
    frame_notes = []
    matched_out = []
    dropped_bom = []      # قطعهٔ بی‌فایل با مدل نامعتبر — گزارش، نه فرض
    drifts = []
    for info in comp_infos:
        ci = info['index']
        j = pair_cand.get(ci)
        if j is None:
            continue
        pn = candidates[j]
        if not use_model_frames:
            # مدل جدا/ناهم‌خوان — جای‌گذاری از آرشیو
            if getattr(pn, 'cand_key', '').startswith('bom:'):
                dropped_bom.append({'file': pn.cand_key,
                                    'name': pn.part_name})
                continue
            matched_out.append(_matched_entry(
                info, pn, ci, j, score_rows, 'archive',
                top_cands=top_cands.get(ci)))
            continue
        frame, orient = _synth_frame(info, pn, P, t)
        if frame is None:
            frame_notes.append(f'{pn.cand_key or pn.name}: {orient}')
            matched_out.append(_matched_entry(
                info, pn, ci, j, score_rows,
                'archive' if archive_mode else 'none',
                top_cands=top_cands.get(ci)))
            continue
        old_pos = pn.frame.pos if (archive_mode and pn.frame) else None
        pn.frame = frame
        drift = round(math.dist(frame.pos, old_pos), 1) if old_pos else None
        if drift is not None:
            drifts.append(drift)
        matched_out.append(_matched_entry(
            info, pn, ci, j, score_rows, 'model', drift_mm=drift,
            orient=orient, top_cands=top_cands.get(ci)))
        if not pn.file_id:
            # کاندید BOM بدون scx: سوراخ‌ها از مش (پیشنهادی — §۶)
            pn.holes = _mesh_holes_to_arc(info, pn, P, frame, orient['d4'])
            pn.holes_from_mesh = True

    # پنل‌های BOM-تنهای تطبیق‌خورده وارد صحنه می‌شوند (قطعه در نقشه می‌آید) —
    # فقط وقتی فریم مدل معتبر است (در حالت جدا، فاقد جای‌گذاری‌اند)
    if archive_mode and use_model_frames:
        for j in sorted(matched_cols):
            pn = candidates[j]
            if not getattr(pn, 'cand_key', '').startswith('bom:'):
                continue
            if pn not in panels:
                panels.append(pn)

    if archive_mode:
        # اتصال‌ها با فریم‌های تازه (موقعیت واقعی مدل) دوباره ساخته می‌شوند
        from product.drill_archive import build_connections
        conns, open_channels, lonely_rows, free_rows = build_connections(
            panels)
        an = dict(an, panels=panels, conns=conns,
                  open_channels=open_channels, lonely_rows=lonely_rows,
                  free_rows=free_rows)
    else:
        # پنل از هر مؤلفهٔ بی‌تطبیق — ابعاد خودش، بدون فرض هویت (§۱۱)
        from product.drill_archive import (
            _body_dims, _loose_frame, build_connections, detect_roles)
        from collections import Counter
        from product.drill_archive import fa_num
        panels = list(candidates)      # پنل‌های تطبیق‌خورده از BOM
        for info in comp_infos:
            ci = info['index']
            if pair_cand.get(ci) is not None:
                continue
            dims = info['feat']['dims_mm']
            pn = ArcPanel(
                file_id='', length=float(dims[0]), width=float(dims[1]),
                thickness=float(dims[2]),
                part_name=(info['groups'][0] if info['groups']
                           else f'قطعه {ci}'),
                matched_by='', role='part')
            pn.cand_key = ''
            frame, orient = _synth_frame(info, pn, P, t)
            if frame is not None:
                pn.frame = frame
                pn.holes = _mesh_holes_to_arc(info, pn, P, frame,
                                              orient['d4'])
                pn.holes_from_mesh = True
            else:
                frame_notes.append(f'{pn.part_name}: {orient}')
            panels.append(pn)
        # نقش‌ها از سیگنال‌های سوراخ/شیار مش
        detect_roles(panels)
        name_count = Counter(pn.part_name or 'قطعه' for pn in panels)
        seen = Counter()
        for pn in panels:
            base = pn.part_name or 'قطعه'
            seen[base] += 1
            pn.name = base if name_count[base] == 1 \
                else f'{base} {fa_num(seen[base])}'
            pn.label = pn.name
        H, D, T, IW, W = _body_dims(panels)
        # W/H/D از خود مدل (frames) — سازگار با لنگرهای side
        an = {
            'files': [], 'panels': panels, 'entries': entries,
            'left_files': [], 'left_parts': [], 'thin_parts': [],
            'version_notes': [], 'ownership': None,
            'W': float(round(model_bounds['size'][0], 1)),
            'H': float(round(model_bounds['size'][1], 1)),
            'D': float(round(model_bounds['size'][2], 1)),
            'T': T, 'IW': IW, 'openings': [],
            'conns': None, 'open_channels': None,
            'lonely_rows': None, 'free_rows': None,
        }
        conns, open_channels, lonely_rows, free_rows = build_connections(
            panels)
        an.update(conns=conns, open_channels=open_channels,
                  lonely_rows=lonely_rows, free_rows=free_rows)

    # ── گراف مونتاژ (§۵) از اتصال‌های بازسازی‌شده ────────────────────
    graph = _graph_from_conns(an, origin='model' if use_model_frames
                              else 'archive')

    # ── سند نقشه از همان خط لولهٔ بوت‌استرپ ───────────────────────────
    from geometry.core.assemble import blueprint_from_analysis
    sha_map = _sha_map(an)
    from geometry.services import _bom_row_map
    row_map = _bom_row_map(product)
    panel_map = {}
    doc, bp_report = blueprint_from_analysis(an, sha256_map=sha_map,
                                              bom_row_map=row_map,
                                              panel_map=panel_map)
    # سوراخ‌های مش (بدون فایل scx) هرگز خودکار تأیید نمی‌شوند (§۶)
    _demote_mesh_holes(doc, an, panel_map)

    # پارامتری‌سازی (فاز ۳ — همان موتور، بدون بازنویسی)
    from geometry.core.parametrize import parametrize_blueprint
    from geometry.core.schema import validate_blueprint
    summary = parametrize_blueprint(an['panels'], doc, panel_map=panel_map)
    bp_report['parametrize'] = summary
    _, perr = validate_blueprint(doc)
    if perr:
        doc, _ = blueprint_from_analysis(an, sha256_map=sha_map,
                                         bom_row_map=row_map,
                                         panel_map=panel_map)
        _demote_mesh_holes(doc, an, panel_map)
        bp_report['parametrize_reverted'] = True
        bp_report['parametrize'] = dict(
            summary, skipped=summary['skipped'] + [
                'استخراج برگشت خورد: خطای اسکیما پس از پارامتری‌سازی'])

    matched_files = {m.get('file') for m in matched_out} | {
        d.get('file') for d in dropped_bom}
    panels_without_model = [
        {'file': ck, 'name': pn.name}
        for pn in an['panels']
        if pn.role != 'alt'
        and (ck := getattr(pn, 'cand_key', '')) and ck not in matched_files]
    panels_without_model += dropped_bom
    panels_without_model += [
        {'file': candidates[j].cand_key, 'name': candidates[j].part_name}
        for j in range(len(candidates))
        if j not in matched_cols and not archive_mode]
    gen_report = {
        'source': 'geometric', 'mode': 'generator', 'version': 1,
        'format': fmt, 'archive_mode': archive_mode,
        'scale_note': scale_note,
        'parse_report': parse_report,
        'segment_notes': segment_notes,
        'n_components': len(comp_infos),
        'matched': matched_out,
        'unmatched_components': [
            {'comp': info['id'], 'dims': info['feat']['dims_mm'],
             'n_holes': len(info['holes'])}
            for info in comp_infos if info['index'] in result['unassigned']],
        'panels_without_model': panels_without_model,
        'body_dims': {'W': an['W'], 'H': an['H'], 'D': an['D'],
                      'source': ('model' if not archive_mode
                                 else 'archive')},
        'model_bounds_mm': model_bounds['size'],
        'world_alignment': {**align_report, 'applied': True},
        'exploded': exploded,
        'frame_notes': frame_notes,
        'position_drift_mm': (round(sum(drifts) / len(drifts), 1)
                              if drifts else None),
        'overrides': {'applied': ov_report['applied'],
                      'ignored': ov_report['ignored'],
                      'n_pinned': ov_report['n_pinned'],
                      'sigs': sigs},
        'assembly_graph': graph,
        'probes': summary.get('probes'),
        'bootstrap_report': bp_report,
        'validation': {'schema_errors': perr},
    }
    doc['meta']['geometric'] = gen_report
    return doc, gen_report


# ── گزارش جفت‌های تطبیق‌شده ─────────────────────────────────────────────

def _model_bounds(comp_infos, P, t):
    """گسترهٔ کل مدل در جهان موتور — از هشت گوشهٔ bbox هر مؤلفه."""
    lo = hi = None
    for info in comp_infos:
        bbox = info['feat'].get('bbox')
        if not bbox:
            continue
        for c in (bbox['lo'], bbox['hi']):
            q = _transform(P, t, c)
            lo = q if lo is None else [min(lo[i], q[i]) for i in range(3)]
            hi = q if hi is None else [max(hi[i], q[i]) for i in range(3)]
    if lo is None:
        return {'size': [0.0, 0.0, 0.0], 'lo': None, 'hi': None}
    return {'size': [round(hi[i] - lo[i], 2) for i in range(3)],
            'lo': [round(v, 2) for v in lo],
            'hi': [round(v, 2) for v in hi]}


def _demote_mesh_holes(doc, an, panel_map):
    """سوراخ‌های آمده از مش (پنل بدون فایل scx) → status=proposed.

    قطعه ممکن است به‌خاطر عضویت قطعی BOM تأیید شود، اما سوراخی که از
    مش استخراج شده هرگز خودکار تأیید نمی‌شود (§۶ مأموریت) — پیش از
    تولید باید طراح ببیند و تأیید کند."""
    part_docs = {p['id']: p for p in doc.get('parts') or []}
    n = 0
    for pn in an.get('panels') or []:
        if not getattr(pn, 'holes_from_mesh', False):
            continue
        pid, _iid = panel_map.get(id(pn), (None, None))
        pd = part_docs.get(pid)
        if pd is None:
            continue
        for h in pd.get('holes') or []:
            if h.get('status') == 'approved':
                h['status'] = 'proposed'
                n += 1
    return n


def _matched_entry(info, pn, ci, j, score_rows, frame_src,
                   drift_mm=None, orient=None, top_cands=None):
    return {
        'comp': info['id'],
        'file': getattr(pn, 'cand_key', '') or None,
        'name': getattr(pn, 'name', '') or getattr(pn, 'part_name', ''),
        'role': getattr(pn, 'role', 'part'),
        'score': round(score_rows[ci][j], 4)
        if j is not None and score_rows else None,
        'n_holes': len(info['holes']),
        'n_holes_matched': (orient or {}).get('n_matched'),
        'frame': frame_src,                   # model | archive | none
        'drift_mm': drift_mm,
        'sig': matching_mod.component_signature(info['feat'], info['holes']),
        'candidates': [{'file': k, 'name': n, 'score': round(s, 4)}
                       for s, k, n in (top_cands or [])],
    }


def _graph_from_conns(an, origin='model'):
    """اتصال‌های بازسازی‌شده → گراف مونتاژ (§۵) با اطلاعات کامل هر یال.

    Node = پنل (شناسهٔ پایدار فایل)؛ هر یال: دو قطعه، سوراخ‌های مرتبط،
    نوع، محور، موقعیت، فاصله + تلورانس، اطمینان، منشأ، وضعیت پیشنهاد.
    سوراخ‌های بی‌جفت (کانال باز/پایهٔ تنها) به‌عنوان موارد مستقل گزارش
    می‌شوند — نه اینکه به اتصالی وصل فرض شوند."""
    panels = [pn for pn in an['panels'] if pn.role != 'alt']
    by_file = {pn.file_id: pn for pn in panels if pn.file_id}
    by_name = {pn.name: pn for pn in panels}
    nodes = [{'inst': (pn.file_id or pn.name), 'name': pn.name,
              'role': pn.role, 'n_holes': len(pn.holes)} for pn in panels]
    edges = []
    for conn in an['conns']:
        files = conn.get('_files') or (None, None)
        pa = by_file.get(files[0]) or by_name.get(
            conn['part_a']['name'])
        pb = by_file.get(files[-1]) or by_name.get(conn['part_b']['name'])
        ch = (conn['part_a']['holes'] or [{}])[0]
        ph = (conn['part_b']['holes'] or [{}])[0]
        edges.append({
            'a': pa.name if pa else conn['part_a']['name'],
            'b': pb.name if pb else conn['part_b']['name'],
            'kind': conn.get('kind', 'confirmat'),
            'holes_a': [h.get('world') for h in conn['part_a']['holes']],
            'holes_b': [h.get('world') for h in conn['part_b']['holes']],
            'axis': _conn_axis(ch, ph),
            'dist_mm': conn['status']['dist_mm'],
            'tolerance_mm': 1.5,
            'confidence': ('high' if conn['status']['ok']
                           else ('med' if (conn['status']['dist_mm'] or 1e9)
                                 <= 25 else 'low')),
            'origin': origin,
            'status': 'proposed',
        })
    return {
        'nodes': nodes, 'edges': edges, 'n_edges': len(edges),
        'independent': {
            'open_channels': len(an.get('open_channels') or []),
            'lonely_rows': len(an.get('lonely_rows') or []),
        },
        'notes': ([] if edges else
                  ['هیچ اتصالی از هم‌راستایی سوراخ‌ها بازسازی نشد']),
    }


def _conn_axis(ha, hb):
    d = (ha.get('dir') or [0, 1, 0])
    k = max(range(3), key=lambda i: abs(d[i]))
    return ('x', 'y', 'z')[k]


def _sha_map(an):
    """اثر انگشت فایل‌های مبدأ (فقط خواندنی — سناریوی ۱۵)."""
    from product.drill_archive import archive_dir
    out = {}
    d = archive_dir()
    for pn in an.get('panels') or []:
        fid = getattr(pn, 'file_id', '')
        if not fid or fid in out or fid.startswith('bom:'):
            continue
        p = d / f'{fid}.scx'
        if p.exists():
            out[fid] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out
