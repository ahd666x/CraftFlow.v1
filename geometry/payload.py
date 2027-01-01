# -*- coding: utf-8 -*-
"""تبدیل خروجی solve به پیلود استودیو اسمبل (فاز ۲ — اتصال موتور به صفحه).

اسکیمای خروجی عین drill_studio/archive است تا drillstudio.js بدون هیچ
تغییری صحنه را رندر کند؛ چیزی که فرق دارد منبع داده است: این پیلود از
نسخهٔ بازنگری‌شدهٔ نقشه می‌آید، نه از تحلیل لحظه‌ای آرشیو.
"""

from __future__ import annotations

from product.drill_archive import ROLE_FA
from product.models import M3D_ROLE_CODES


def build_blueprint_payload(product, solved: dict, revision,
                            get_price=True) -> dict | None:
    """خروجی solve → پیلود نمایش مشتری (فاز ۴ — سند §۸-۱).

    همان شکل build_studio_payload (mode=recipe) تا model3d.js بدون هیچ
    تغییر و اسلایدرهای پارامتر همان‌جا کار کنند. سوراخ ارسال نمی‌شود —
    مشتری باکس‌ها می‌بیند؛ یک منبع حقیقت: هندسه از همان نقشهٔ نسخه‌دار.

    هر نمونه (الزام §۵ مأموریت) علاوه بر فیلدهای رندر، اطلاعات کامل
    هویت را حمل می‌کند: شناسهٔ یکتا (iid)، شناسهٔ قطعه (part)، شناسهٔ
    BOM (bom)، متریال، شاخص/تعداد نمونه (i/n)، ابعاد واقعی قطعه (lwd)
    و بردارهای جهت‌گیری (axes) — «name» فقط عنوان نمایشی است و هرگز
    کلید یکتا نیست.

    دربارهٔ rot: در اسکیمای v1 جهت‌گیری فقط هم‌راستای محورهای جهان
    مجاز است (schema._axis_unit)؛ پس size همان جعبهٔ مرزیِ دقیق قطعهٔ
    چرخیده است و rot=[0,0,0] هندسهٔ درستی می‌دهد. axes برای رندرهای
    آینده (سوراخ/درب واقعی) هم ارسال می‌شود."""
    if not solved or not solved.get('instances'):
        return None
    mat_map, tex_map = _materials_map(solved)
    parts = []
    legend = {}
    area_mm2 = 0.0
    for it in solved['instances']:
        # هندسهٔ سوراخ‌ها (§۷ مأموریت): مختصات محلی مبناست (x/y روی
        # u×v قطعه، صورت ۱..۶)؛ مشتری با axes/lwd همین قاب را به جهان
        # تبدیل می‌کند. فقط دادهٔ هندسی — وضعیت تأیید/منشأ/BOM داخلیِ
        # کارگاه به فروشگاه نمی‌رسد.
        holes = [{
            'k': h.get('k'), 'kind': h.get('kind'),
            'face': str(h.get('face')),
            'x': h.get('x'), 'y': h.get('y'),
            'dia': h.get('dia'), 'depth': h.get('depth'),
            'through': h.get('through'),
            'width': h.get('width'),
            'end_x': h.get('end_x'), 'end_y': h.get('end_y'),
        } for h in it['holes']]
        parts.append({
            'name': it['name'], 'kind': it['role'], 'qty': 1,
            'pos': it['pos'], 'size': it['size'], 'rot': [0, 0, 0],
            # هویت پایدار نمونه (r71: کلید = id، نه نام نمایشی)
            'iid': it['id'], 'part': it['part'],
            'bom': it.get('bom_part_id'),
            'mat': mat_map.get(it.get('bom_part_id')),
            'i': it['i'], 'n': it['n'],
            # جهت‌گیری و ابعاد واقعی قطعه (میلی‌متر)
            'axes': {'u': it['u_hat'], 'v': it['v_hat'], 'n6': it['n6']},
            'lwd': [it['L'], it['Wd'], it['T']],
            'holes': holes,
            # درب فرم‌رفتگی (مأموریت درب): فقط اعداد حل‌شده برای رندر
            # مشتری — متن CNC تولیدی هرگز به فروشگاه نمی‌رود.
            'profile': it.get('profile') or None,
        })
        legend[it['role']] = legend.get(it['role'], 0) + 1
        dims = sorted((it['size'][0], it['size'][1], it['size'][2]))
        area_mm2 += dims[1] * dims[2]

    # تعریف اسلایدرها: فقط پارامترهای visible؛ کمینه/بیشینهٔ عبارتی با
    # مقادیر فعلی عددی می‌شوند (اسلایدر عدد می‌خواهد)
    params_def = []
    bp_params = {p.get('key'): p for p in _doc_params(revision)}
    for key, val in solved['params'].items():
        p = bp_params.get(key)
        if p is None or not p.get('visible', True):
            continue
        mn, mx = _eval_bounds(p, solved['params'])
        if mn is None or mx is None or not mx > mn:
            continue
        params_def.append({
            'key': key, 'label': p.get('label') or key,
            'min': mn, 'max': mx,
            # P0 (§۱۶): پارامترهای بدنه با گام ۱۰میلی‌متر — مقدار انتخابی
            # مشتری همیشه در فیلد سانتی‌متری فرم سفارش قابل بازنمایی است
            # (mm مضرب ۱۰) و نمایش پیکربندی‌گر با سفارش یکی می‌مانَد
            'step': p.get('step', 10 if p.get('body') else 1),
            'unit': p.get('unit', ''), 'default': val, 'value': val,
            # پیکربندی‌گر صفحهٔ محصول با این نگاشت، پارامترهای بدنه را با
            # فیلدهای ابعاد فرم (طول/عرض/ارتفاع سانتی‌متر) هم‌گام می‌کند
            'body': p.get('body'),
        })

    price = None
    if get_price and product.base_price:
        from storefront.pricing import calculate_dimension_price
        b = solved['bounds']
        price = calculate_dimension_price(
            product.base_price,
            product.length, product.width, product.height,
            product.length_editable, product.width_editable,
            product.height_editable,
            length=max(1, round((b.get('w') or 0) / 10)),
            width=max(1, round((b.get('d') or 0) / 10)),
            height=max(1, round((b.get('h') or 0) / 10)),
            dimension_fee=product.dimension_fee,
            length_percent=product.length_price_percent,
            width_percent=product.width_price_percent,
            height_percent=product.height_price_percent,
        )

    return {
        'ok': True,
        'units': 'mm',
        'mode': 'recipe',
        'source': 'blueprint',
        'family': 'blueprint',
        'revision': getattr(revision, 'number', None),
        'product': {
            'name': product.name,
            'code': product.code or '',
            'default_size': product.default_size_display or '',
        },
        'bounds': solved['bounds'],
        'params': solved['params'],
        'param_defs': params_def,
        'parts': parts,
        # بافت متریال‌ها (فاز ۴ §۱۱): نام متریال → آدرس عکس آپلودی.
        # کلید همان مقداری است که هر قطعه در «mat» می‌برد — model3d.js
        # با data.tex[mat] آن را برمی‌دارد؛ مقدار None = بافت پیش‌فرض چوب.
        'tex': tex_map,
        'legend': [
            {'kind': k, 'label': M3D_ROLE_CODES.get(k, ROLE_FA.get(k, k)),
             'count': v}
            for k, v in sorted(legend.items())
        ],
        'area_m2': round(area_mm2 / 1e6, 2),
        'price': price,
    }


def _materials_map(solved: dict):
    """bom_part_id → نام متریال و نام متریال → آدرس بافت (فاز ۴ §۱۱).

    دو خروجی: نگاشتِ مورد استفادهٔ هر قطعه («mat» = نام متریال) و
    نگاشت بافت‌ها («tex» = نام متریال → عکس آپلودی؛ None = بدون عکس).
    کلید tex همان مقدار «mat» قطعات است تا model3d.js با data.tex[mat]
    بی‌واسطه بافت واقعی هر متریال را پیدا کند — همان قرارداد مسیر قدیم،
    این‌بار با نام به‌جای شناسه؛ چون mat در پیلود نقشه نام است نه pk."""
    from product.models import Part
    ids = {it.get('bom_part_id') for it in solved.get('instances') or []
           if it.get('bom_part_id')}
    if not ids:
        return {}, {}
    mat_map, tex_map = {}, {}
    for p in Part.objects.filter(pk__in=ids).select_related('material'):
        name = p.material.name if p.material is not None else None
        mat_map[p.pk] = name
        if p.material is not None and name and name not in tex_map:
            tex_map[name] = (p.material.texture.url
                             if p.material.texture else None)
    return mat_map, tex_map


def _doc_params(revision):
    data = getattr(revision, 'data', None) or {}
    return data.get('params') or []


def _eval_bounds(p, values):
    from .core.expr import ExprError, eval_expr
    out = []
    for k in ('min', 'max'):
        try:
            out.append(float(eval_expr(p.get(k, 0), dict(values))))
        except (ExprError, TypeError, ValueError):
            out.append(None)
    return out[0], out[1]


def blueprint_studio_payload(product, solved: dict, revision,
                             shown: str = 'draft') -> dict | None:
    """خروجی solve + بازنگری → پیلود استودیو. solved خراب/خالی → None."""
    if not solved or not solved.get('instances'):
        return None
    panels = []
    holes_by_inst = {}
    for it in solved['instances']:
        holes_by_inst[it['id']] = {h.get('k'): h for h in it['holes']}
        src = it.get('source') or {}
        panels.append({
            'name': it['name'], 'label': it['name'],
            'bid': it['id'],                       # شناسهٔ پایدار (r71)
            'file': src.get('file', ''),
            'role': it['role'],
            'role_fa': ROLE_FA.get(it['role'], it['role']),
            'length': it['L'], 'width': it['Wd'], 'thickness': it['T'],
            'pos': it['pos'], 'size': it['size'],
            'u_hat': it['u_hat'], 'v_hat': it['v_hat'], 'n6': it['n6'],
            'holes': it['holes'],
            'status': it.get('status', 'proposed'),
        })
    inst_by_id = {it['id']: it for it in solved['instances']}
    conns, bad = [], []
    for i, j in enumerate(solved['joints'], 1):
        ia = inst_by_id.get(j['a']['inst'])
        ib = inst_by_id.get(j['b']['inst'])

        def side_holes(j_side, inst):
            """همهٔ سوراخ‌های سر اتصال (r84 — ایراد ۳ بازبینی): فهرست
            holes کنار hole اصلی؛ هم‌تراز با مانیفست ماشین."""
            ks = list(j_side.get('holes') or [])
            if j_side.get('hole') and j_side['hole'] not in ks:
                ks = [j_side['hole']] + ks
            return [h for h in (holes_by_inst.get(
                inst['id'], {}).get(k) for k in ks) if h]
        ha = holes_by_inst.get(j['a']['inst'], {}).get(j['a']['hole'])
        hb = holes_by_inst.get(j['b']['inst'], {}).get(j['b']['hole'])
        if not (j['ok']):
            bad.append(str(i))
        conns.append({
            # شناسهٔ نمایشی عددی (قرارداد کارگاه)؛ شناسهٔ نقشه در bid
            'id': str(i), 'bid': j['id'],
            'kind': j['kind'], 'desc': j['desc'],
            'part_a': {'name': ia['name'] if ia else '?',
                       'holes': (side_holes(j['a'], ia) if ia
                                 else ([ha] if ha else []))},
            'part_b': {'name': ib['name'] if ib else '?',
                       'holes': (side_holes(j['b'], ib) if ib
                                 else ([hb] if hb else []))},
            'status': {'dist_mm': j['dist_mm'], 'ok': j['ok']},
            'status_bp': j['status'], 'origin': j['origin'],
        })
    proposed_parts = sum(1 for p in panels if p['status'] == 'proposed')
    proposed_joints = sum(1 for c in conns if c['status_bp'] == 'proposed')
    b = solved.get('bounds') or {}
    return {
        'ok': True,
        'family': 'blueprint',
        'fid': f'blueprint-{product.pk}',
        'bounds': {'w': b.get('w') or 0, 'h': b.get('h') or 0,
                   'd': b.get('d') or 0},
        'panels': panels,
        'connections': conns,
        'status': {'total': len(conns), 'bad': bad, 'bad_count': len(bad)},
        'overridden': False,
        'override_errors': [],
        'warnings': solved.get('warnings', []),
        'report': {
            'source': 'blueprint',
            'shown': shown,
            'revision': revision.number,
            'n_parts': len(panels),
            'proposed_parts': proposed_parts,
            'n_joints': len(conns),
            'proposed_joints': proposed_joints,
            'errors': solved.get('errors', []),
        },
    }
