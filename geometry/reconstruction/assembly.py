# -*- coding: utf-8 -*-
"""بازسازی اتصال/مونتاژ از هم‌راستایی سوراخ‌ها (§۹).

با تخصیصِ مؤلفه‌ها به نمونه‌های موتور، اتصال‌های مش از جفت سوراخ‌های
هم‌محور بازسازی می‌شوند (سوراخ پایه در یک قطعه روی خط محور کانال قطعهٔ
دیگر). سپس با اتصال‌های حل‌شدهٔ نقشه مقایسه می‌شود: هر اتصال موتور در
مش دیده شد یا نه، و هر اتصال مش که در نقشه نیست پیشنهاد است — نه
داده قطعی.

مدل «جدا» (exploded) صادقانه تشخیص داده می‌شود: اگر تقریباً هیچ جفت
سوراخی هم‌محور نباشد، بازسازی اتصال از روی جایگاه انجام نمی‌شود و
گزارش می‌شود؛ امضای قطعه‌ها همچنان معتبر است.
"""

from __future__ import annotations

import math

COAXIAL_TOL_MM = 2.5        # تلورانس هم‌محوری سوراخ‌های دو قطعه در مش
AXIS_PAR_DOT = 0.85         # محورهای دو سوراخ اتصال تقریباً هم‌خط‌اند
                            # (جهت علامت‌شده از صادرکننده قابل‌اتکا نیست؛
                            # هم‌راستا و متضاد هر دو = یک خط سوراخ)
EXPLODED_RATIO = 0.25       # کمتر از این نسبت هم‌محور = مدل جدا


def _unit(v):
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / n for x in v]


def _line_dist(pt, base, direction):
    d = _unit(direction)
    v = [pt[i] - base[i] for i in range(3)]
    cr = [v[1] * d[2] - v[2] * d[1], v[2] * d[0] - v[0] * d[2],
          v[0] * d[1] - v[1] * d[0]]
    return math.sqrt(sum(x * x for x in cr))


def mesh_joints(comp_holes: dict) -> list[dict]:
    """جفت سوراخ‌های هم‌محور بین مؤلفه‌های مختلف.

    comp_holes: {comp_id: [{'center','axis','diameter', …}, …]}
    خروجی: [{'a': comp_a, 'b': comp_b, 'hole_a': idx, 'hole_b': idx,
             'dist_mm': d, 'dia_a', 'dia_b'}]"""
    ids = list(comp_holes)
    out = []
    for ai in range(len(ids)):
        for bi in range(ai + 1, len(ids)):
            ca, cb = ids[ai], ids[bi]
            for ia, ha in enumerate(comp_holes[ca]):
                for ib, hb in enumerate(comp_holes[cb]):
                    dot = abs(sum(ha['axis'][k] * hb['axis'][k]
                                  for k in range(3)))
                    if dot < AXIS_PAR_DOT:       # باید تقریباً هم‌خط باشند
                        continue
                    d = _line_dist(hb['center'], ha['center'], ha['axis'])
                    if d > COAXIAL_TOL_MM:
                        continue
                    out.append({
                        'a': ca, 'b': cb, 'hole_a': ia, 'hole_b': ib,
                        'dist_mm': round(d, 2),
                        'dia_a': ha.get('diameter'),
                        'dia_b': hb.get('diameter'),
                    })
    return out


def detect_exploded(comp_holes: dict, joints: list) -> bool:
    """آیا مدل جدا (exploded) است؟ نسبت جفت‌های قابل‌اتصال به همهٔ جفت‌ها."""
    ids = list(comp_holes)
    total = sum(len(comp_holes[c]) for c in ids)
    if total < 2:
        return False
    n_with_holes = len([c for c in ids if comp_holes[c]])
    if n_with_holes < 2:
        return False
    # اگر سوراخ‌های عبوریِ قطعات مختلف تقریباً هیچ هم‌محور نباشند
    return len(joints) == 0


# ── گراف مونتاژ (§۵ مأموریت) ────────────────────────────────────────────
_AXIS_NAME = ('x', 'y', 'z')


def _dominant_axis(vec) -> str:
    """محور جهانِ غالب یک بردار (جهت اتصال برای گزارش)."""
    k = max(range(3), key=lambda i: abs(vec[i]))
    return _AXIS_NAME[k]


def build_assembly_graph(comp_holes: dict, pairs: list,
                         engine_joints: list,
                         inst_labels: dict | None = None) -> dict:
    """گراف مونتاژ از تخصیص مؤلفه↔نمونه و هم‌راستایی سوراخ‌ها (§۵).

    Node = نمونهٔ قطعه (id پایدار موتور)؛ Edge = رابطهٔ اتصال با همهٔ
    اطلاعات موردنیاز مأموریت:
      - دو قطعه (a/b) و سوراخ‌های مرتبط هر طرف
      - نوع اتصال و جهت (محور جهان غالب محور سوراخ)
      - موقعیت اتصال (مرکز سوراخ پایه در جهان)
      - فاصلهٔ انحراف + تلورانس جفت‌شدن
      - میزان اطمینان و منشأ اطلاعات (mesh / blueprint / هر دو)
      - وضعیت = همیشه «پیشنهاد» — تأیید با گره‌های چرخهٔ نسخه است

    edges هم‌راستا فقط بین دو «قطعهٔ متفاوت» ساخته می‌شوند؛ سوراخ‌های
    مستقل (تنها، بی‌جفت) در nodes گزارش می‌شوند تا کاربر بداند چه چیز
    اتصال نیست. ورودی همان خروجی‌های خط لوله است؛ هیچ حدسی زده نمی‌شود.
    """
    comp_to_inst = {i: j for i, j, _s in pairs}
    inst_labels = inst_labels or {}

    def _label(iid):
        return inst_labels.get(iid) or {'inst': iid, 'name': str(iid)}

    # سوراخ‌های هر نمونه (از مؤلفه‌های تخصیص‌یافته)
    inst_hole_count = {}
    for ci, holes in (comp_holes or {}).items():
        iid = comp_to_inst.get(ci)
        if iid is not None:
            inst_hole_count[iid] = inst_hole_count.get(iid, 0) + len(holes)

    mj = mesh_joints(comp_holes)
    mesh_edges = {}
    for jt in mj:
        ia, ib = comp_to_inst.get(jt['a']), comp_to_inst.get(jt['b'])
        if ia is None or ib is None or ia == ib:
            continue
        key = tuple(sorted((str(ia), str(ib))))
        mesh_edges.setdefault(key, []).append(jt)
    engine_edges = {}
    for j in engine_joints or []:
        ia = (j.get('a') or {}).get('inst')
        ib = (j.get('b') or {}).get('inst')
        if not ia or not ib or ia == ib:
            continue
        key = tuple(sorted((str(ia), str(ib))))
        engine_edges.setdefault(key, []).append(j)

    nodes = []
    seen = set()
    for iid in (list(inst_labels) + [k for key in
               list(mesh_edges) + list(engine_edges)
               for k in [key[0], key[1]]]):
        if iid in seen:
            continue
        seen.add(iid)
        lbl = _label(iid)
        nodes.append({
            'inst': iid,
            'name': lbl.get('name') or str(iid),
            'part': lbl.get('part'),
            'role': lbl.get('role'),
            'n_holes': inst_hole_count.get(iid, lbl.get('n_holes') or 0),
            'connected': iid in {k for key in list(mesh_edges)
                                 + list(engine_edges)
                                 for k in (key[0], key[1])},
        })

    edges = []
    for key in sorted(set(mesh_edges) | set(engine_edges)):
        mjs = mesh_edges.get(key) or []
        ejs = engine_edges.get(key) or []
        # سوراخ‌های درگیر هر طرف (از جفت‌های هم‌راستای مش) — چینش بر
        # اساس نمونهٔ متناظر هر سر؛ بدون جفت مش، فهرست تهی است
        ha_out, hb_out = [], []
        for jt in mjs:
            side = {'comp': jt['a'], 'hole': jt['hole_a'],
                    'dia': jt.get('dia_a')}
            other = {'comp': jt['b'], 'hole': jt['hole_b'],
                     'dia': jt.get('dia_b')}
            if str(comp_to_inst.get(jt['a'])) == key[0]:
                ha_out.append(side)
                hb_out.append(other)
            else:                    # سر a مؤلفه، نمونهٔ key[1] است
                ha_out.append(other)
                hb_out.append(side)
        # جهت و موقعیت: از جفت هم‌راستای نخست مش (اگر هست) وگرنه اتصال نقشه
        ref = mjs[0] if mjs else None
        axis_vec = None
        position = None
        dist_mm = None
        if ref is not None:
            ha = comp_holes[ref['a']][ref['hole_a']]
            hb = comp_holes[ref['b']][ref['hole_b']]
            axis_vec = ha.get('axis')
            position = ha.get('center')
            dist_mm = ref['dist_mm']
        ej = ejs[0] if ejs else None
        if ej is not None:
            axis_vec = axis_vec or ej['a'].get('dir')
            position = position or ej['a'].get('world')
            dist_mm = dist_mm if dist_mm is not None else ej.get('dist_mm')
        edges.append({
            'a': key[0], 'b': key[1],
            'a_name': _label(key[0]).get('name') or key[0],
            'b_name': _label(key[1]).get('name') or key[1],
            'n_mesh_pairs': len(mjs),
            'holes_a': ha_out, 'holes_b': hb_out,
            'kind': (ejs[0].get('kind') if ejs else 'coaxial'),
            'axis': _dominant_axis(axis_vec) if axis_vec else '',
            'position_mm': [round(c, 2) for c in position]
            if position else None,
            'dist_mm': dist_mm,
            'tolerance_mm': COAXIAL_TOL_MM,
            'confidence': ('high' if (mjs and ejs)
                           else ('med' if mjs else 'low')),
            'origin': ('mesh+blueprint' if (mjs and ejs)
                       else ('mesh' if mjs else 'blueprint')),
            'status': 'proposed',
        })

    n_independent = sum(1 for iid in inst_hole_count
                        if iid not in {k for key in
                                       list(mesh_edges) + list(engine_edges)
                                       for k in (key[0], key[1])}
                        and inst_hole_count[iid] > 0)
    return {
        'nodes': nodes,
        'edges': edges,
        'n_edges': len(edges),
        'n_independent_hole_parts': n_independent,
        'notes': ([] if edges else
                  ['هیچ جفت سوراخ هم‌محوری بین قطعات یافت نشد — گراف '
                   'اتصال تهی است (مدل جدا یا بدون هندسهٔ سوراخ)']),
    }



def reconstruct(comp_holes: dict, pairs: list, engine_joints: list) -> dict:
    """بازسازی اتصال‌ها + مقایسه با نقشه.

    pairs: [(شمارهٔ مؤلفه، شناسهٔ نمونه، نمره)] — تخصیص نهایی.
    engine_joints: اتصال‌های solve با a.inst/b.inst (شناسهٔ نمونه)."""

    # نگاشت مؤلفه ↔ نمونه (از تخصیص)
    comp_to_inst = {}
    for i, j, _s in pairs:
        comp_to_inst[i] = j

    mj = mesh_joints(comp_holes)
    exploded = detect_exploded(comp_holes, mj)

    # اتصال‌های مش به جفت نمونه ترجمه می‌شوند
    mesh_pairs = set()
    for jt in mj:
        ia, ib = comp_to_inst.get(jt['a']), comp_to_inst.get(jt['b'])
        if ia is None or ib is None:
            continue
        mesh_pairs.add(frozenset((ia, ib)))

    engine_pairs = set()
    for j in engine_joints:
        ia = (j.get('a') or {}).get('inst')
        ib = (j.get('b') or {}).get('inst')
        if ia and ib:
            engine_pairs.add(frozenset((ia, ib)))

    confirmed = sorted(
        {'/'.join(sorted(str(x) for x in p)) for p in mesh_pairs & engine_pairs})
    only_mesh = sorted(
        {'/'.join(sorted(str(x) for x in p)) for p in mesh_pairs - engine_pairs})
    only_engine = sorted(
        {'/'.join(sorted(str(x) for x in p)) for p in engine_pairs - mesh_pairs})

    notes = []
    if exploded:
        notes.append(
            'هیچ جفت سوراخ هم‌محوری بین قطعات نیست — مدل احتمالاً جدا '
            '(exploded) است؛ اتصال‌ها از روی جایگاه بازسازی نمی‌شوند و '
            'مقایسهٔ اتصال معتبر نیست (امضای قطعه‌ها مستقل از این است)')
    else:
        notes.append(
            f'{len(confirmed)} جفت قطعهٔ متصل هم در مش و هم در نقشه دیده شد'
            + (f'؛ {len(only_mesh)} فقط در مش (پیشنهاد بازبینی)'
               if only_mesh else '')
            + (f'؛ {len(only_engine)} فقط در نقشه (سوراخ‌ها در مش نیستند '
               'یا تطبیق قطعه برقرار نیست)' if only_engine else ''))

    return {
        'n_mesh_joints': len(mj),
        'mesh_joints': mj[:80],
        'confirmed_instance_pairs': confirmed,
        'mesh_only_pairs': only_mesh,
        'engine_only_pairs': only_engine,
        'exploded': exploded,
        'notes': notes,
    }
