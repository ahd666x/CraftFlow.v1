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
    # polylineها هم زنجیرهٔ رأسی‌اند (دایرهٔ دوبعدی ABF: حلقهٔ بسته)
    for pl in component.get('polylines') or []:
        for i in range(1, len(pl)):
            union(pl[0], pl[i])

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
        cpoly = []
        for pl in component.get('polylines') or []:
            if pl and find(pl[0]) == root:
                cpoly.append([remap[i] for i in pl])
        out.append({
            'name': component['name'],
            'groups': component.get('groups') or [component['name']],
            'parent_group': component['name'],
            'vertices': [verts[i] for i in members],
            'faces': cfaces,
            'polylines': cpoly,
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
        # گروهِ فقط-polyline (دایره‌های سوراخ ABF) که به حلقه‌های مجزا
        # می‌شکند = رفتار موردنظر حامل‌ها، نه نقص تفکیک — بی‌یادداشت
        if len(parts) > 1 and comp['faces']:
            notes.append(
                f'گروه «{comp["name"]}» شامل {len(parts)} جسم مجزاست '
                f'({len(comp["vertices"])} رأس → '
                + '، '.join(f'{len(p["vertices"])}' for p in parts)
                + ' رأس) — گروه‌بندی صادرات، مرز فیزیکی نیست')
        physical.extend(parts)
    # گروه‌هایی که از طریق رأس مشترک به هم چسبیده‌اند → یک قطعه
    # (merge مؤلفه‌های همبند بین‌گروهی — فقط جوش واقعی، نه تماس گوشه)
    merged, touch_notes = _merge_touching(physical)
    notes.extend(touch_notes)
    merged.sort(key=lambda c: -len(c['vertices']))
    rep = dict(parsed['parse_report'])
    rep['n_physical'] = len(merged)
    rep['segment_notes'] = notes
    return {'components': merged, 'parse_report': rep}


MERGE_MIN_SHARED_VERTS = 3     # جوش واقعی = تماس چهره‌به‌چهره (≥۳ رأس
                               # مشترک)؛ تماس گوشه/لبه (۱–۲ رأس) بین
                               # «قطعات مجزا» است — خروجی واقعی SketchUp
                               # (ABF_Intersect) این‌گونه لبه‌های مشترک
                               # بین قطعات مختلف می‌گذارد


def _merge_touching(components: list[dict]):
    """ادغام مؤلفه‌هایی که جوش هندسی واقعی دارند → (مؤلفه‌ها، یادداشت‌ها).

    ملاک: تعداد رأس سراسری مشترک ≥ MERGE_MIN_SHARED_VERTS. تماس
    گوشه/لبه (۱–۲ رأس) ادغام نمی‌کند — در دادهٔ واقعی کارگاه (خروجی
    SketchUp با Intersect) درب و وادار رأس مشترک دارند ولی دو قطعهٔ
    مجزایند؛ ادغامشان «کیمرا» می‌ساخت (ابعاد ۲۰۰۰×۶۱۶×۳۲۰ و بی‌تطبیق
    همیشگی). تماس‌های ادغانشده صادقانه گزارش می‌شوند."""
    owner: dict[int, list[int]] = {}
    for ci, c in enumerate(components):
        for gi in c.get('global_vertex_ids') or []:
            owner.setdefault(gi, []).append(ci)
    # union-find روی مؤلفه‌ها
    parent = list(range(len(components)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    # شمارش جفت‌های مؤلفه با رأس مشترک
    from collections import Counter
    pair_shared: Counter = Counter()
    for gi, cis in owner.items():
        uniq = sorted(set(cis))
        for a in range(len(uniq)):
            for b in range(a + 1, len(uniq)):
                pair_shared[(uniq[a], uniq[b])] += 1
    for (a, b), n in pair_shared.items():
        if n >= MERGE_MIN_SHARED_VERTS:
            ra, rb = find(a), find(b)
            if ra != rb:
                parent[rb] = ra
    touch_notes = [
        f'تماس گوشه/لبه ({n} رأس مشترک) بین '
        f'«{components[a]["groups"][0]}» و «{components[b]["groups"][0]}» — '
        'دو قطعهٔ مجزا فرض شد؛ اگر در واقع یک قطعه‌اند، خروجی SketchUp '
        'باید Intersect-with-context بزند'
        for (a, b), n in sorted(pair_shared.items())
        if 0 < n < MERGE_MIN_SHARED_VERTS
    ]
    by_root: dict[int, list[int]] = {}
    for ci in range(len(components)):
        by_root.setdefault(find(ci), []).append(ci)
    out = []
    for members in by_root.values():
        base = components[members[0]]
        if len(members) == 1:
            out.append(base)
            continue
        # یادداشت فقط برای ادغام واقعی — مسیر درخت GLB (چند نام در
        # groups) جوش نیست و نباید این یادداشت را بیاورد
        touch_notes.append(
            'گروه‌های ' + '، '.join(
                f'«{(components[ci].get("groups") or ["?"])[0]}»'
                for ci in members)
            + ' با ' + str(MERGE_MIN_SHARED_VERTS) + '+ رأس مشترک به هم '
              'جوش خورده‌اند و یک قطعهٔ فیزیکی به‌شمار می‌آیند — اگر '
              'قطعات جدا هستند، خروجی SketchUp باید جدا صادر شود')
        verts = list(base['vertices'])
        gvids = list(base.get('global_vertex_ids') or [])
        faces = list(base['faces'])
        polys = list(base.get('polylines') or [])
        groups = list(base.get('groups') or [])
        errors = list(base.get('errors') or [])
        for ci in members[1:]:
            c = components[ci]
            base_len = len(verts)
            verts.extend(c['vertices'])
            gvids.extend(c.get('global_vertex_ids') or [])
            faces.extend([[i + base_len for i in f] for f in c['faces']])
            polys.extend([[i + base_len for i in pl]
                          for pl in (c.get('polylines') or [])])
            for g in (c.get('groups') or []):
                if g not in groups:
                    groups.append(g)
            errors.extend(c.get('errors') or [])
        out.append({**base, 'groups': groups, 'vertices': verts,
                    'faces': faces, 'polylines': polys,
                    'global_vertex_ids': gvids,
                    'errors': errors})
    return out, touch_notes
