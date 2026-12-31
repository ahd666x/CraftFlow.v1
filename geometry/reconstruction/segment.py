# -*- coding: utf-8 -*-
"""تفکیک مؤلفه‌های فیزیکی — از اتصال توپولوژیک مش، نه نام گروه (§۴-۲).

گروه OBJ الزاماً قطعه فیزیکی نیست: یک قطعه از چند گروه یا یک گروه از
چند جسم مستقل ساخته می‌شود. ملاک، مؤلفه‌های همبندِ رأسی است — رأس
مشترک = تماس هندسی. اگر قطعاتی کاملاً به هم جوش خورده باشند و هیچ
مرز قابل‌تشخیصی نداشته باشند، جدا نمی‌شوند؛ محدودیت گزارش می‌شود و
روش جداسازی معتبر پیشنهاد می‌شود (§۴-۲)."""

from __future__ import annotations


def connected_components(component: dict) -> list[dict]:
    """مؤلفهٔ یک گروه OBJ → مؤلفه‌های همبند (union-find روی رأس‌ها).

    خروجی هر مؤلفه همان قرارداد ورودی است + 'parent_group'."""
    verts = component['vertices']
    faces = component['faces']
    parent = list(range(len(verts)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    for f in faces:
        for i in range(1, len(f)):
            union(f[0], f[i])

    roots = {}
    for i in range(len(verts)):
        roots.setdefault(find(i), []).append(i)
    out = []
    for root, members in roots.items():
        remap = {gi: local for local, gi in enumerate(members)}
        cfaces = []
        for f in faces:
            if find(f[0]) == root:
                cfaces.append([remap[i] for i in f])
        out.append({
            'name': component['name'],
            'groups': component.get('groups') or [component['name']],
            'parent_group': component['name'],
            'vertices': [verts[i] for i in members],
            'faces': cfaces,
            'global_vertex_ids': [
                component['global_vertex_ids'][i]
                for i in members] if component.get('global_vertex_ids')
            else members,
            'materials': component.get('materials', []),
            'errors': component.get('errors', []),
        })
    # مرتب‌سازی پایدار: بزرگ‌ترین اول (برای گزارش خوانا)
    out.sort(key=lambda c: -len(c['vertices']))
    return out


def segment(parsed: dict) -> dict:
    """کل فایل → مؤلفه‌های فیزیکی + گزارش رابطهٔ گروه↔قطعه.

    اگر گروهی به چند قطعه شکست، یا چند گروه در یک قطعه ادغام شدند
    (رأس مشترک = جوش)، گزارش می‌شود — تصمیم با طراح است."""
    physical = []
    notes = []
    for comp in parsed['components']:
        parts = connected_components(comp)
        if len(parts) > 1:
            notes.append(
                f'گروه «{comp["name"]}» شامل {len(parts)} جسم مجزاست '
                f'({len(comp["vertices"])} رأس → '
                + '، '.join(f'{len(p["vertices"])}' for p in parts)
                + ' رأس) — گروه‌بندی صادرات، مرز فیزیکی نیست')
        physical.extend(parts)
    # گروه‌هایی که از طریق رأس مشترک به هم چسبیده‌اند → یک قطعه
    # (merge مؤلفه‌های همبند بین‌گروهی)
    merged = _merge_touching(physical)
    for c in merged:
        if len(c['groups']) > 1:
            notes.append(
                'گروه‌های ' + '، '.join(f'«{g}»' for g in c['groups'])
                + ' از طریق رأس مشترک به هم چسبیده‌اند و یک قطعهٔ فیزیکی '
                  'به‌شمار می‌آیند — اگر قطعات جدا هستند، خروجی SketchUp '
                  'باید Intersect-with-context بزند یا جدا صادر شود')
    merged.sort(key=lambda c: -len(c['vertices']))
    rep = dict(parsed['parse_report'])
    rep['n_physical'] = len(merged)
    rep['segment_notes'] = notes
    return {'components': merged, 'parse_report': rep}


def _merge_touching(components: list[dict]) -> list[dict]:
    """ادغام مؤلفه‌هایی که رأس سراسری مشترک دارند (جوش هندسی)."""
    owner: dict[int, int] = {}
    for ci, c in enumerate(components):
        for gi in c.get('global_vertex_ids') or []:
            owner.setdefault(gi, ci)
    # union-find روی مؤلفه‌ها
    parent = list(range(len(components)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for ci, c in enumerate(components):
        for gi in c.get('global_vertex_ids') or []:
            root = owner[gi]
            ra, rb = find(ci), find(root)
            if ra != rb:
                parent[rb] = ra
    by_root: dict[int, list[int]] = {}
    for ci in range(len(components)):
        by_root.setdefault(find(ci), []).append(ci)
    out = []
    for members in by_root.values():
        base = components[members[0]]
        if len(members) == 1:
            out.append(base)
            continue
        verts = list(base['vertices'])
        gvids = list(base.get('global_vertex_ids') or [])
        faces = list(base['faces'])
        groups = list(base.get('groups') or [])
        errors = list(base.get('errors') or [])
        for ci in members[1:]:
            c = components[ci]
            base_len = len(verts)
            verts.extend(c['vertices'])
            gvids.extend(c.get('global_vertex_ids') or [])
            faces.extend([[i + base_len for i in f] for f in c['faces']])
            for g in (c.get('groups') or []):
                if g not in groups:
                    groups.append(g)
            errors.extend(c.get('errors') or [])
        out.append({**base, 'groups': groups, 'vertices': verts,
                    'faces': faces, 'global_vertex_ids': gvids,
                    'errors': errors})
    return out
