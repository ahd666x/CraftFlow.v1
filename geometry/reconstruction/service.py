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
from .assembly import reconstruct as reconstruct_assembly
from .features import features as compute_features
from .holes import detect_holes

# سقف اندازهٔ فایل — همان سیاست ایمپورت قبلی
MAX_OBJ_BYTES = 2 * 1024 * 1024
MAX_GLB_BYTES = 8 * 1024 * 1024
# مقیاس: glTF رسماً متر است؛ مبلمان کوچک‌تر از ۲۰ واحد = متر
GLB_METERS_MAX_DIAG = 20.0


class GeometricImportError(ValueError):
    """خطای قابل‌نمایش به کارتر — پیام فارسی."""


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


def analyze_visual_geometry(product, obj_text: str = '',
                            glb_data: bytes = b'',
                            user=None) -> dict:
    """خط لولهٔ کامل تحلیل هندسی → پیشنهاد (هیچ بازنگری‌ای تغییر نمی‌کند)."""
    from geometry.models import ProductDefinition
    from geometry.services import approved_revision, draft_revision
    from geometry.core.solve import solve
    from geometry.visual import _wireframe

    if bool(obj_text and obj_text.strip()) == bool(glb_data):
        raise GeometricImportError('دقیقاً یکی از فایل OBJ یا GLB لازم است')
    if glb_data:
        if len(glb_data) > MAX_GLB_BYTES:
            raise GeometricImportError(
                f'فایل GLB بزرگ‌تر از سقف {MAX_GLB_BYTES // 1024}KB است')
        parsed = meshio.parse_glb(glb_data)
        fmt = 'glb'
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

    # ماتریس نمره: مؤلفه (سطر) × نمونه (ستون)
    score_rows = []
    for info in comp_infos:
        row = []
        for inst in instances:
            panel = panel_for_inst[inst['id']]
            res = matching_mod.compare_component_scx(
                info['component'], info['feat'], info['holes'], panel,
                world_pos=inst['pos'])
            row.append(res['score'])
        score_rows.append(row)
    result = assignment_mod.assign_optimal(score_rows)
    inst_by_idx = instances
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
            'hole_notes': info['hole_notes'],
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
                panel_for_inst[inst['id']], world_pos=inst['pos'])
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
        + ('؛ مدل جدا (exploded) است' if assembly['exploded'] else ''))

    proposal = {
        'mode': 'geometric', 'version': 2, 'format': fmt,
        'revision': rev.number,
        'imported_by': getattr(user, 'username', None),
        'scale_note': scale_note,
        'parse_report': parsed['parse_report'],
        'segment_notes': segmented['parse_report'].get('segment_notes') or [],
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
