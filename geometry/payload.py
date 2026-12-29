# -*- coding: utf-8 -*-
"""تبدیل خروجی solve به پیلود استودیو اسمبل (فاز ۲ — اتصال موتور به صفحه).

اسکیمای خروجی عین drill_studio/archive است تا drillstudio.js بدون هیچ
تغییری صحنه را رندر کند؛ چیزی که فرق دارد منبع داده است: این پیلود از
نسخهٔ بازنگری‌شدهٔ نقشه می‌آید، نه از تحلیل لحظه‌ای آرشیو.
"""

from __future__ import annotations

from product.drill_archive import ROLE_FA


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
        ha = holes_by_inst.get(j['a']['inst'], {}).get(j['a']['hole'])
        hb = holes_by_inst.get(j['b']['inst'], {}).get(j['b']['hole'])
        if not (j['ok']):
            bad.append(str(i))
        conns.append({
            # شناسهٔ نمایشی عددی (قرارداد کارگاه)؛ شناسهٔ نقشه در bid
            'id': str(i), 'bid': j['id'],
            'kind': j['kind'], 'desc': j['desc'],
            'part_a': {'name': ia['name'] if ia else '?',
                       'holes': [ha] if ha else []},
            'part_b': {'name': ib['name'] if ib else '?',
                       'holes': [hb] if hb else []},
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
