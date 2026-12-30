# -*- coding: utf-8 -*-
"""تولید فایل‌های ماشین‌کاری از خروجی solve (فاز ۴ — سند §۸-۳).

هر اندازهٔ دلخواه: scx هر قطعه از «مختصات محلی همان قطعه» (سوراخ‌های
fixed/edge عین فایل کارگاه؛ وابسته‌ها طبق قاعده تازه) + CUT از ابعاد solve
+ connections.json (مختصات محلی + وضعیت جفت‌شدن). فایل آرشیو فقط خوانده
می‌شود و هرگز نوشته نمی‌شود (سناریوی ۱۵).

قالب‌ها همان خروجی کارگاه‌اند و از یک منبع می‌آیند: نویسنده‌های XML در
product.drillgen (machining_xml/panel_scx/cut_xml/panel_id) — مثل assemble
که موتور r55 را می‌خواند، این‌جا هم قالبِ دریل‌میل از drillgen خوانده
می‌شود تا دو نسخهٔ قالب پیدا نشود.
"""

from __future__ import annotations

from types import SimpleNamespace

from product.drillgen import cut_xml, fnum, panel_id, panel_scx

# نام پیش‌فرض متریال وقتی قطعه به BOM وصل نیست (fallback بر پایهٔ ضخامت)
_MAT_DEFAULT_THICK = 'melamin'
_MAT_DEFAULT_THIN = '3mm'


def _fid_of(solved: dict) -> str:
    """شناسهٔ محصول مثل فایل واقعی کارگاه: 32.60.200 = پهنا.عمق.ارتفاع (cm)."""
    b = solved['bounds']
    return f'{b["w"] / 10:g}.{b["d"] / 10:g}.{b["h"] / 10:g}'


def _hole_ns(h: dict):
    return SimpleNamespace(
        kind=h.get('kind'), face=str(h.get('face')),
        x=h.get('x'), y=h.get('y'), dia=h.get('dia'),
        depth=h.get('depth'), z=h.get('z'), width=h.get('width'),
        end_x=h.get('end_x'), end_y=h.get('end_y'),
    )


def _holes_local(inst: dict, joint_side: dict, solved: dict):
    """سوراخ‌های محلیِ یک سر اتصال برای مانیفست — همان شکل
    plan_to_connections (قابل ویرایش با قرارداد کارگاه).

    r84 (ایراد ۳ بازبینی): همهٔ سوراخ‌های سر اتصال (فهرست holes) —
    پیچ الیت = کانال + سر روی یک قطعه؛ فقط سوراخ اصلی، برابری خروجی
    با مسیر قدیمی (۲ سوراخ در part_a) را می‌شکند."""
    wanted = list(joint_side.get('holes') or [])
    hole = joint_side.get('hole')
    if hole and hole not in wanted:
        wanted = [hole] + wanted
    if not wanted:
        wanted = [hole]
    holes = []
    for k in wanted:
        h = next((x for x in inst['holes'] if x.get('k') == k), None)
        if h is None:
            continue
        d = {'x': h['x'], 'y': h['y'], 'kind': h['kind'],
             'face': h['face']}
        for f in ('dia', 'depth', 'z', 'end_x', 'end_y', 'width'):
            if h.get(f) is not None:
                d[f] = h[f]
        # DrillFeature §۵: وضعیت عبوری/کور و منبع استخراج در مانیفست
        if h.get('through') is not None:
            d['through'] = h['through']
        if h.get('src'):
            d['src'] = h['src']
        holes.append(d)
    return holes


def machine_files(solved: dict, revision, materials_map=None,
                  label: str = ''):
    """خروجی solve → (فایل‌ها، مانیفست). solved باید ok باشد.

    materials_map: bom_part_id → نام متریال (برای نام‌گذاری CUTها).
    """
    materials_map = materials_map or {}
    fid = _fid_of(solved)
    files = {}
    panels_manifest = {}
    cut_groups = {}          # نام متریال → [(ln, wd, name, code)]
    dims_counter = {}        # (L,Wd) → شمارندهٔ فایل (شناسهٔ یکتا)

    for inst in solved['instances']:
        L, Wd, T = inst['L'], inst['Wd'], inst['T']
        key = (round(L, 1), round(Wd, 1))
        idx = dims_counter.get(key, 0)
        dims_counter[key] = idx + 1
        shim = SimpleNamespace(length=L, width=Wd, thickness=T,
                               cut_len=L, cut_w=Wd,
                               holes=[_hole_ns(h) for h in inst['holes']])
        ident = panel_id(shim, fid, idx)
        files[f'{ident}.scx'] = panel_scx(shim, fid, idx)
        mat = materials_map.get(inst.get('bom_part_id')) \
            or (_MAT_DEFAULT_THICK if T > 6 else _MAT_DEFAULT_THIN)
        cut_groups.setdefault(mat, []).append((L, Wd, inst['name'], ident))
        # r71 (ایراد ممیزی ۶): کلید مانیفست = شناسهٔ پایدار نمونه، نه نام
        # نمایشی — قطعه‌های چندنمونه‌ای با نام همسان دیگر داده را بازنویسی
        # نمی‌کنند (اثبات ممیزی: qty=2 → یک ورودی به‌جای دو)
        panels_manifest[inst['id']] = {
            'id': inst['id'], 'name': inst['name'],
            'part': inst['part'], 'length': L, 'width': Wd, 'thickness': T,
            'holes': len(inst['holes']), 'file': ident,
            'barcode': ident, 'role': inst['role'],
            'bom_part_id': inst.get('bom_part_id'),
        }
    for mat, items in sorted(cut_groups.items()):
        files[f'{mat}.CUT'] = cut_xml(items, mat)

    conns = []
    inst_by_id = {it['id']: it for it in solved['instances']}
    for j in solved['joints']:
        ia = inst_by_id.get(j['a']['inst'])
        ib = inst_by_id.get(j['b']['inst'])
        if ia is None or ib is None:
            continue
        conns.append({
            'id': j['id'], 'kind': j['kind'], 'desc': j['desc'],
            'status': {'dist_mm': j['dist_mm'], 'ok': j['ok']},
            'part_a': {'name': ia['name'], 'inst': ia['id'],
                       'file': panels_manifest[ia['id']]['file'],
                       'holes': _holes_local(ia, j['a'], solved)},
            'part_b': {'name': ib['name'], 'inst': ib['id'],
                       'file': panels_manifest[ib['id']]['file'],
                       'holes': _holes_local(ib, j['b'], solved)},
        })

    manifest = {
        'family': 'blueprint',
        'fid': fid,
        'revision': getattr(revision, 'number', None),
        'params': solved['params'],
        'bounds': solved['bounds'],
        'rule': 'هر اتصال = ۳ سوراخ: ۲ روی یک قطعه + ۱ روی قطعهٔ عمود '
                '(پیچ الیت) — مختصات محلی، از نقشهٔ نسخه‌دار',
        'connections': conns,
        'panels': panels_manifest,
        'overridden': False,
        'warnings': solved.get('warnings', []),
    }
    if label:
        manifest['product'] = label
    return files, manifest
