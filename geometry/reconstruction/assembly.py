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
