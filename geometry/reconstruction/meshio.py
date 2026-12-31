# -*- coding: utf-8 -*-
"""تجزیهٔ OBJ/DXF/GLB — خواندن کامل، بدون وابستگی به نام گروه‌ها.

قرارداد خروجی (مشترک برای OBJ و DXF و GLB — بعد از Normalize):
    {
      'name': str,                      # نام نمایشی (فقط گزارش/ردیابی)
      'groups': [str, …],                # نام گروه/لایه‌ای که مؤلفه در آن بود
      'vertices': [(x, y, z), …],        # مختصات جهانی (میلی‌متر)
      'faces': [[i, j, …], …],          # اندیس رأس‌ها (چندضلعی مجاز)
      'polylines': [[i, j, …], …],      # حلقهٔ بسته (دایرهٔ سوراخ ABF)
      'errors': [str, …],                # خطاهای تجزیهٔ این مؤلفه
    }
    + 'parse_report': {…} در سطح فایل

مهم (P0 مأموریت §۴): نام گروه فقط اطلاعات جانبی است. تشخیص قطعه از
هندسه انجام می‌شود (segment/features). اندیس‌های OBJ سراسری‌اند؛ face که
به رأس گروه دیگر اشاره کند معتبر است و هیچ face معتبری حذف نمی‌شود.
"""

from __future__ import annotations

import json
import math
import struct

MAX_FILE_BYTES = 8 * 1024 * 1024


# ── OBJ ───────────────────────────────────────────────────────────────

def parse_obj(text: str) -> dict:
    """OBJ کامل → {'components', 'parse_report'}.

    پشتیبانی: v/vn/vt، f با v، v/vt، v/vt/vn و v//vn؛ اندیس مثبت (سراسری
    ۱-مبنا) و منفی (نسبی از آخر)؛ g و o (هر دو مرز گروه — برخی مبدل‌ها
    فقط o می‌نویسند)؛ usemtl (گزارش می‌شود؛ متریال مرز قطعه نیست)؛
    faceهای چندضلعی (عین خودشان حفظ می‌شوند).

    رأس‌ها یک جدول سراسری‌اند؛ faceها به اندیس سراسری اشاره می‌کنند؛
    «رأس مشترک بین گروه‌ها» یعنی تماس هندسی — در segment از همان
    جوش‌خوردگی استفاده می‌شود (§۴-۲). face با اندیس نامعتبر → در
    گزارش خطا، face حذف نمی‌شود مگر واقعاً نامعتبر باشد.

    عناصر l (polyline) هم خوانده می‌شوند — ابزارهای چوب/CNC (مثل
    ABF) سوراخ‌ها را به‌شکل دایرهٔ دوبعدیِ لبه‌ای صادر می‌کنند؛ این
    خطوط face نیستند و صادرکنندهٔ استاندارد SketchUp آنها را نمی‌آورد،
    اما اگر باشند (خروجی‌های mtl/curve یا پلاگین) در
    component.polylines ذخیره می‌شوند تا holes.py دایره‌های بسته را
    به‌عنوان نشانگر سوراخ بخواند (§۶ — سوراخ دوبعدی ABF)."""
    if not isinstance(text, str) or not text.strip():
        raise ValueError('متن فایل OBJ خالی است')
    verts: list[tuple[float, float, float]] = []
    faces: list[list[int]] = []          # اندیس سراسری ۰-مبنا
    face_group: list[int] = []           # اندیس گروهِ هر face
    group_names: list[str] = []
    materials: list[str] = []            # usemtl فعال هر face
    face_mat: list[str] = []
    polylines: list[list[int]] = []      # l — اندیس سراسری ۰-مبنا
    polyline_group: list[int] = []
    cur_group = -1                        # -1 = قبل از اولین g/o
    cur_mat = ''
    errors: list[str] = []

    def _face_index(tok: str, n_v: int) -> int | None:
        """توکن v/vt/vn → اندیس سراسری ۰-مبنا؛ منفی = نسبی."""
        raw = tok.split('/')[0]
        try:
            i = int(raw)
        except ValueError:
            return None
        if i > 0:
            return i - 1
        if i < 0:
            return n_v + i               # -1 = آخرین رأس
        return None                      # 0 در OBJ نامعتبر است

    for ln_no, ln in enumerate(text.splitlines(), 1):
        s = ln.strip()
        if not s or s.startswith('#'):
            continue
        parts = s.split()
        key = parts[0]
        if key == 'v' and len(parts) >= 4:
            try:
                verts.append((float(parts[1]), float(parts[2]),
                             float(parts[3])))
            except ValueError:
                errors.append(f'خط {ln_no}: رأس با مختصات نامعتبر — نادیده')
        elif key in ('g', 'o'):
            cur_group = len(group_names)
            group_names.append(' '.join(parts[1:]) or f'({key} بی‌نام)')
        elif key == 'usemtl':
            cur_mat = ' '.join(parts[1:])
        elif key == 'f' and len(parts) >= 4:
            idx = []
            for tok in parts[1:]:
                i = _face_index(tok, len(verts))
                if i is None:
                    errors.append(
                        f'خط {ln_no}: اندیس رأس نامعتبر «{tok}» در face')
                    idx = []
                    break
                idx.append(i)
            if not idx:
                continue
            bad = [i for i in idx if not (0 <= i < len(verts))]
            if bad:
                errors.append(
                    f'خط {ln_no}: face به رأس ناموجود {bad[:2]} اشاره می‌کند')
                continue
            faces.append(idx)
            face_group.append(cur_group)
            face_mat.append(cur_mat)
        elif key == 'l' and len(parts) >= 3:
            idx = []
            for tok in parts[1:]:
                i = _face_index(tok, len(verts))
                if i is None or not (0 <= i < len(verts)):
                    errors.append(f'خط {ln_no}: اندیس polyline نامعتبر')
                    idx = []
                    break
                idx.append(i)
            if idx:
                polylines.append(idx)
                polyline_group.append(cur_group)
    if not verts:
        raise ValueError('در فایل OBJ رئسی (خط v) پیدا نشد')

    # مؤلفهٔ خروجی: هر گروه یک «چانک» با faceها (و polylineهای خودش)؛
    # رأس‌ها سراسری می‌مانند (اشتراک بین گروه‌ها حفظ می‌شود). گروهِ
    # فقط-polyline (مثل دایرهٔ دوبعدی ABF) هم چانک خودش را می‌گیرد.
    chunks: list[dict] = []
    by_group: dict[int, dict] = {}
    for fi, g_idx in enumerate(face_group):
        c = by_group.get(g_idx)
        if c is None:
            c = {'name': group_names[g_idx] if g_idx >= 0 else '(بی‌گروه)',
                 'group_idx': g_idx, 'face_idx': [], 'poly_idx': [],
                 'materials': set()}
            by_group[g_idx] = c
            chunks.append(c)
        c['face_idx'].append(fi)
        if face_mat[fi]:
            c['materials'].add(face_mat[fi])
    for pi, g_idx in enumerate(polyline_group):
        c = by_group.get(g_idx)
        if c is None:
            c = {'name': group_names[g_idx] if g_idx >= 0 else '(بی‌گروه)',
                 'group_idx': g_idx, 'face_idx': [], 'poly_idx': [],
                 'materials': set()}
            by_group[g_idx] = c
            chunks.append(c)
        c['poly_idx'].append(pi)
    components = []
    for c in chunks:
        used = sorted({i for f in c['face_idx'] for i in faces[f]}
                      | {i for p in c['poly_idx'] for i in polylines[p]})
        remap = {gi: local for local, gi in enumerate(used)}
        components.append({
            'name': c['name'],
            'groups': [c['name']],
            'vertices': [verts[gi] for gi in used],
            'faces': [[remap[i] for i in faces[fi]] for fi in c['face_idx']],
            'polylines': [[remap[i] for i in polylines[pi]]
                          for pi in c['poly_idx']],
            'global_vertex_ids': used,
            'materials': sorted(c['materials']),
            'errors': [],
        })
    # رأس‌های بی-face در گروه (واحد/آزاد) — گزارش می‌شوند، حذف نه
    n_used = {i for c in components for i in c['global_vertex_ids']}
    unused = len(verts) - len(n_used)
    return {
        'vertices': verts, 'faces': faces,
        'components': components,
        'parse_report': {
            'format': 'obj', 'n_vertices': len(verts),
            'n_faces': len(faces), 'n_groups': len(group_names),
            'n_polylines': len(polylines),
            'n_faces_before_first_group': face_group.count(-1),
            'n_materials': len({m for m in face_mat if m}),
            'n_unused_vertices': unused,
            'n_invalid_faces': len([e for e in errors
                                    if 'رأس ناموجود' in e]),
            'errors': errors[:20],
        },
    }


# ── دوختن یال‌های مجزا → حلقه (مشترک DXF و GLB) ─────────────────────

def stitch_loops(segs, tol=1e-3):
    """یال‌های مجزا → حلقه‌های پیوسته؛ خروجی ([(نقاط, بسته)], شمار یال باز).

    سرهای یال‌ها با خوشه‌بندی تلرانسی (شبکهٔ مکانی با خانهٔ tol) یکی
    می‌شوند — مختصات صادرات واقعی همیشه بیتی-یکسان نیست. هر یال دقیقاً
    یک‌بار مصرف می‌شود؛ پیمایش حریصانه است (در دادهٔ دایره‌ای ABF درجهٔ
    هر رأس ۲ است و ابهامی ندارد). حلقهٔ بسته = گشت کامل تا نقطهٔ آغاز."""
    reps: list[tuple[float, float, float]] = []
    grid: dict[tuple, list[int]] = {}

    def _cluster(p):
        cx, cy, cz = (int(math.floor(v / tol)) for v in p)
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for dz in (-1, 0, 1):
                    for ci in grid.get((cx + dx, cy + dy, cz + dz), ()):
                        q = reps[ci]
                        if (abs(p[0] - q[0]) <= tol
                                and abs(p[1] - q[1]) <= tol
                                and abs(p[2] - q[2]) <= tol):
                            return ci
        reps.append(p)
        grid.setdefault((cx, cy, cz), []).append(len(reps) - 1)
        return len(reps) - 1

    edges = [(_cluster(a), _cluster(b)) for a, b in segs]
    adj: dict[int, list[int]] = {}
    for i, (a, b) in enumerate(edges):
        adj.setdefault(a, []).append(i)
        adj.setdefault(b, []).append(i)
    used = [False] * len(edges)
    loops = []
    n_open_edges = 0
    for start_e in range(len(edges)):
        if used[start_e]:
            continue
        a, b = edges[start_e]
        used[start_e] = True
        pts = [a, b]
        prev, cur = a, b
        while True:
            nxt_e, nxt_v = None, None
            for ei in adj.get(cur, ()):
                if used[ei]:
                    continue
                x, y = edges[ei]
                other = y if x == cur else x
                if other != prev:
                    nxt_e, nxt_v = ei, other
                    break
            if nxt_e is None:
                break
            used[nxt_e] = True
            prev, cur = cur, nxt_v
            pts.append(cur)
        closed = pts[0] == pts[-1]
        if closed:
            pts = pts[:-1]               # نقطهٔ آغاز تکراری حذف
        else:
            n_open_edges += len(pts) - 1
        loops.append(([reps[i] for i in pts], closed))
    return loops, n_open_edges


# ── DXF (خروجی ABF/SketchUp — پنل + دایره‌های سوراخ) ──────────────────

def _dxf_pairs(text: str) -> list[tuple[str, str]]:
    """متن DXF → جفت‌های (کد، مقدار)؛ ترتیب خطوط جفت‌بندی ساده است."""
    lines = text.splitlines()
    if len(lines) < 4:
        raise ValueError('فایل DXF خیلی کوتاه است')
    out = []
    for i in range(0, len(lines) - 1, 2):
        code = lines[i].strip()
        if not code.lstrip('-').isdigit():
            raise ValueError('ساختار جفت کد/مقدار DXF معتبر نیست')
        out.append((code, lines[i + 1]))
    return out


def _dxf_entities(pairs: list[tuple[str, str]]):
    """جفت‌ها → موجودیت‌های بخش ENTITIES [(type, {کد: مقدار})].

    فقط بخش ENTITIES خوانده می‌شود (BLOCKS/TABLES نادیده — INSERT
    پشتیبانی نمی‌شود). فایل‌های «فقط-ENTITIES» بدون نشان SECTION هم
    قبول‌اند: در آن حالت همهٔ موجودیت‌ها خوانده می‌شوند."""
    start = None
    for i in range(len(pairs) - 1):
        if (pairs[i] == ('0', 'SECTION') and pairs[i + 1][0] == '2'
                and pairs[i + 1][1].strip() == 'ENTITIES'):
            start = i + 2
            break
    body = pairs if start is None else pairs[start:]
    ents: list[tuple[str, dict]] = []
    cur = None
    for code, val in body:
        if code == '0':
            if cur is not None:
                ents.append(cur)
            cur = (val.strip(), {})
        elif cur is not None:
            cur[1][code] = val
        if code == '0' and val.strip() == 'ENDSEC' and start is not None:
            break
    if cur is not None:
        ents.append(cur)
    return ents


def parse_dxf(text: str) -> dict:
    """DXF کامل → همان قرارداد parse_obj.

    ساختاری که خوانده می‌شود (صادرات واقعی ABF تأیید شده):
      - POLYLINE+VERTEX+SEQEND: کانتور بستهٔ هر وجه قطعه. لایه‌های خارج
        از فضانام «_ABF_*» پنل‌اند — هر لایه یک قطعهٔ فیزیکی است و همهٔ
        کانتورهایش وجه‌های همان قطعه (نمونهٔ واقعی: ۶ کانتور = جعبهٔ
        کامل قطعه). کانتورهای لایهٔ «_ABF_Intersect» (لبهٔ مشترک دو
        قطعه در تقاطع SketchUp) به کوچک‌ترین پنلِ دربرگیرنده می‌چسبند.
      - LINE: خطوط سوراخ ABF. یال‌ها دوخته می‌شوند؛ حلقهٔ بستهٔ دایره‌ای
        → polyline حامل سوراخ (طبقهٔ لایه در نام می‌ماند) و خطوط باز
        (متن لیبل، نشانگر عمق) فقط شمرده می‌شوند — دایره حساب نمی‌شوند.

    برخلاف OBJ، رأس مشترکی بین پنل‌ها فرض نمی‌شود: لایهٔ DXF خودِ
    صادرکننده، مرز فیزیکی قطعه است."""
    if not isinstance(text, str) or not text.strip():
        raise ValueError('متن فایل DXF خالی است')
    if text.startswith('﻿'):            # BOM (صادرات ویندوز)
        text = text[1:]
    pairs = _dxf_pairs(text)
    ents = _dxf_entities(pairs)

    # ── POLYLINE: کانتور وجه‌ها ──
    outlines: dict[str, list[list[tuple]]] = {}   # لایه → [کانتور]
    i = 0
    while i < len(ents):
        etype, props = ents[i]
        if etype != 'POLYLINE':
            i += 1
            continue
        layer = (props.get('8') or '').strip()
        pts: list[tuple[float, float, float]] = []
        j = i + 1
        while j < len(ents) and ents[j][0] not in ('SEQEND', 'POLYLINE'):
            vt, vp = ents[j]
            if vt == 'VERTEX':
                try:
                    pts.append((float(vp.get('10', '0')),
                                float(vp.get('20', '0')),
                                float(vp.get('30', '0'))))
                except ValueError:
                    pass                       # رأس خراب — نادیده
            j += 1
        # حذف رأس‌های پیاپی یکسان (کانتور بستهٔ ABF نقطهٔ آغاز را تکرار می‌کند)
        dedup = []
        for p in pts:
            if not dedup or math.dist(dedup[-1], p) > 1e-6:
                dedup.append(p)
        if len(dedup) >= 4 and math.dist(dedup[0], dedup[-1]) <= 1e-6:
            dedup.pop()
        if len(dedup) >= 3:
            outlines.setdefault(layer, []).append(dedup)
        i = j

    # پنل‌ها = لایه‌های غیر-_ABF؛ کانتورهای _ABF_* (Intersect و مانندش)
    # بعد از ساخت bbox به پنل دربرگیرنده می‌چسبند
    panels: dict[str, dict] = {}
    for layer, contours in outlines.items():
        if layer.startswith('_ABF'):
            continue
        p = {'verts': [], 'faces': [], 'map': {}}
        for pts in contours:
            ids = []
            for q in pts:
                k = (round(q[0], 4), round(q[1], 4), round(q[2], 4))
                if k not in p['map']:
                    p['map'][k] = len(p['verts'])
                    p['verts'].append(q)
                ids.append(p['map'][k])
            p['faces'].append(ids)
        panels[layer] = p

    def _bbox(p):
        xs = [v[0] for v in p['verts']]
        ys = [v[1] for v in p['verts']]
        zs = [v[2] for v in p['verts']]
        return min(xs), max(xs), min(ys), max(ys), min(zs), max(zs)

    merge_notes = []
    for layer, contours in outlines.items():
        if not layer.startswith('_ABF'):
            continue
        hosts = []
        for name, p in panels.items():
            x0, x1, y0, y1, z0, z1 = _bbox(p)
            ok = all(x0 - 0.6 <= q[0] <= x1 + 0.6
                     and y0 - 0.6 <= q[1] <= y1 + 0.6
                     and z0 - 0.6 <= q[2] <= z1 + 0.6
                     for pts in contours for q in pts)
            if ok:
                vol = (x1 - x0) * (y1 - y0) * (z1 - z0)
                hosts.append((vol, name))
        if not hosts:
            merge_notes.append(
                f'لایهٔ «{layer}» ({len(contours)} کانتور) پنل دربرگیرنده '
                'نداشت — خوانده نشد')
            continue
        _, name = min(hosts)
        # این کانتورها لبهٔ مشترک دو قطعه در تقاطع SketchUp‌اند و به‌طور
        # کامل درون جعبهٔ پنل‌اند — هندسهٔ جدیدی اضافه نمی‌کنند. اگر به
        # مش پنل چسبانده شوند، اتصال رأسی ندارند و پنل را در تفکیک
        # مؤلفه‌ها می‌شکنند؛ پس فقط گزارش می‌شوند.
        merge_notes.append(
            f'لایهٔ «{layer}» ({len(contours)} کانتور لبهٔ مشترک) درون '
            f'جعبهٔ پنل «{name}» است — هندسهٔ تکراری؛ فقط گزارش شد')

    # ── LINE: خطوط سوراخ (دایره‌های ABF) ──
    line_layers: dict[str, list] = {}
    for etype, props in ents:
        if etype != 'LINE':
            continue
        try:
            a = (float(props.get('10', '0')), float(props.get('20', '0')),
                 float(props.get('30', '0')))
            b = (float(props.get('11', '0')), float(props.get('21', '0')),
                 float(props.get('31', '0')))
        except ValueError:
            continue
        line_layers.setdefault((props.get('8') or '').strip(), []).append((a, b))

    carriers = []
    layer_stats = {}
    for layer, segs in line_layers.items():
        loops, n_open = stitch_loops(segs, tol=5e-4)
        closed = [pts for pts, closed_ok in loops
                  if closed_ok and len(pts) >= 6]
        layer_stats[layer] = {
            'n_lines': len(segs), 'n_closed_loops': len(closed),
            'n_open_edges': n_open}
        if closed:
            carriers.append({'layer': layer, 'loops': closed})

    if not panels and not carriers:
        raise ValueError('در فایل DXF نه POLYLINE پنل و نه LINE پیدا شد')

    # ── خروجی به قرارداد مشترک (اندیس سراسری برای گزارش) ──
    components = []
    global_verts = []
    gid = 0
    for layer in panels:
        p = panels[layer]
        ids = list(range(gid, gid + len(p['verts'])))
        gid += len(p['verts'])
        global_verts.extend(p['verts'])
        components.append({
            'name': layer, 'groups': [layer],
            'vertices': p['verts'], 'faces': p['faces'],
            'polylines': [],
            'global_vertex_ids': ids,
            'materials': [], 'errors': [],
        })
    for car in carriers:
        verts, polylines = [], []
        for loop in car['loops']:
            base = len(verts)
            verts.extend(loop)
            polylines.append(list(range(base, len(verts))))
        ids = list(range(gid, gid + len(verts)))
        gid += len(verts)
        global_verts.extend(verts)
        components.append({
            'name': car['layer'], 'groups': [car['layer']],
            'vertices': verts, 'faces': [],
            'polylines': polylines,
            'global_vertex_ids': ids,
            'materials': [], 'errors': [],
        })

    return {
        'vertices': global_verts,
        'faces': [f for c in components for f in c['faces']],
        'components': components,
        'parse_report': {
            'format': 'dxf',
            'n_entities': len(ents),
            'n_panel_layers': len(panels),
            'n_polylines': sum(len(v) for v in outlines.values()),
            'n_line_entities': sum(s['n_lines']
                                   for s in layer_stats.values()),
            'layer_stats': layer_stats,
            'n_closed_loops': sum(s['n_closed_loops']
                                  for s in layer_stats.values()),
            'n_components': len(components),
            'n_vertices': len(global_verts),
            'notes': merge_notes,
            'errors': [],
        },
    }


# ── GLB (glTF باینری) ─────────────────────────────────────────────────

GLB_MAGIC = 0x46546C67
CHUNK_JSON = 0x4E4F534A
CHUNK_BIN = 0x004E4942


def _mat_mul(a, b):
    """ضرب ماتریس ۴×۴ (ردیف-اصلی)."""
    return [[sum(a[i][k] * b[k][j] for k in range(4))
             for j in range(4)] for i in range(4)]


def _trs_matrix(node: dict) -> list[list[float]] | None:
    """matrix یا TRS → ماتریس ۴×۴ (ردیف-اصلی)؛ None = تبدیل صریح ندارد.

    glTF ماتریس را ستون-اصلی می‌نویسد (ستون‌های ۴تایی پشت‌سرهم)؛
    این‌جا به ردیف-اصلی پیاده می‌شود."""
    if 'matrix' in node:
        m = [float(v) for v in node['matrix']]
        if len(m) != 16:
            raise ValueError('ماتریس node باید ۱۶ عدد باشد')
        return [[m[0], m[4], m[8], m[12]],
                [m[1], m[5], m[9], m[13]],
                [m[2], m[6], m[10], m[14]],
                [m[3], m[7], m[11], m[15]]]
    t = [float(v) for v in (node.get('translation') or (0, 0, 0))]
    q = [float(v) for v in (node.get('rotation') or (0, 0, 0, 1))]
    s = [float(v) for v in (node.get('scale') or (1, 1, 1))]
    if len(t) != 3 or len(q) != 4 or len(s) != 3:
        raise ValueError('ابعاد translation/rotation/scale نامعتبر است')
    x, y, z, w = q
    n = math.sqrt(x * x + y * y + z * z + w * w) or 1.0
    x, y, z, w = x / n, y / n, z / n, w / n
    # quaternion → ماتریس چرخش ۳×۳
    r = [
        [1 - 2 * (y * y + z * z), 2 * (x * y - z * w),
         2 * (x * z + y * w)],
        [2 * (x * y + z * w), 1 - 2 * (x * x + z * z),
         2 * (y * z - x * w)],
        [2 * (x * z - y * w), 2 * (y * z + x * w),
         1 - 2 * (x * x + y * y)],
    ]
    m = [[r[i][j] * s[j] for j in range(3)] + [t[i]] for i in range(3)]
    m.append([0.0, 0.0, 0.0, 1.0])
    return m


def _apply(m, v):
    """ماتریس ۴×۴ روی نقطه."""
    return tuple(
        m[i][0] * v[0] + m[i][1] * v[1] + m[i][2] * v[2] + m[i][3]
        for i in range(3))


def parse_glb(data: bytes) -> dict:
    """GLB کامل → همان قرارداد parse_obj (مختصات جهانی با کل زنجیرهٔ
    تبدیل والد: matrix/translation/rotation/scale همه اعمال می‌شوند).

    primitiveهای مثلثی (mode 4) وجه‌های قطعه‌اند؛ primitiveهای خطی
    (mode 1 — صادرات SketchUp) دوخته می‌شوند: حلقهٔ بستهٔ دایره‌ای =
    نشانگر سوراخ ABF (polyline) و خطوط باز (متن/نشانگر عمق) فقط
    گزارش می‌شوند. واحد glTF متر است؛ سرویس مقیاس را نرمال می‌کند.

    محدودیت صریح (گزارش می‌شود): فقط buffer 0؛ POSITION باید
    FLOAT/VEC3 باشد؛ اندیس uint16/uint32."""
    if not isinstance(data, (bytes, bytearray)) or len(data) < 12:
        raise ValueError('فایل GLB خالی یا ناقص است')
    if len(data) > MAX_FILE_BYTES:
        raise ValueError(f'فایل GLB بزرگ‌تر از سقف {MAX_FILE_BYTES // 1024}KB است')
    magic, version, length = struct.unpack_from('<III', data, 0)
    if magic != GLB_MAGIC:
        raise ValueError('این فایل GLB نیست (امضای glTF ندارد)')
    if length > len(data):
        raise ValueError('فایل GLB ناقص است (طول اعلامی > حجم فایل)')
    chunks, off = {}, 12
    while off + 8 <= len(data):
        clen, ctype = struct.unpack_from('<II', data, off)
        off += 8
        if off + clen > len(data):
            raise ValueError('فایل GLB ناقص است (قطعهٔ ناتمام)')
        if ctype == CHUNK_JSON and 'json' not in chunks:
            chunks['json'] = data[off:off + clen]
        elif ctype == CHUNK_BIN and 'bin' not in chunks:
            chunks['bin'] = data[off:off + clen]
        off += clen
    if 'json' not in chunks:
        raise ValueError('در GLB قطعهٔ JSON نیست')
    try:
        gltf = json.loads(chunks['json'].decode('utf-8'))
    except (ValueError, UnicodeDecodeError):
        raise ValueError('قطعهٔ JSON فایل GLB معتبر نیست')
    bin_chunk = chunks.get('bin') or b''
    accessors = gltf.get('accessors') or []
    buffer_views = gltf.get('bufferViews') or []
    meshes_def = gltf.get('meshes') or []
    nodes = gltf.get('nodes') or []

    def _read_positions(prim):
        acc_i = (prim.get('attributes') or {}).get('POSITION')
        if acc_i is None or acc_i >= len(accessors):
            return None, 'POSITION ندارد'
        acc = accessors[acc_i]
        if acc.get('componentType') != 5126 or acc.get('type') != 'VEC3':
            return None, 'POSITION فقط FLOAT/VEC3 پشتیبانی می‌شود'
        bv_i = acc.get('bufferView')
        if bv_i is None or bv_i >= len(buffer_views):
            return None, 'bufferView نامعتبر'
        bv = buffer_views[bv_i]
        if bv.get('buffer', 0) != 0:
            return None, 'فقط buffer 0 پشتیبانی می‌شود'
        base = bv.get('byteOffset', 0) + acc.get('byteOffset', 0)
        stride = bv.get('byteStride') or 12
        count = acc.get('count', 0)
        out = []
        for i in range(count):
            o = base + i * stride
            if o + 12 > len(bin_chunk):
                return None, 'دادهٔ بافر ناقص است'
            out.append(struct.unpack_from('<3f', bin_chunk, o))
        return out, None

    def _read_indices(prim, n_verts):
        idx_i = prim.get('indices')
        if idx_i is None:
            # بدون اندیس: مثلث‌های خطی — mode 4
            return list(range(n_verts)), None
        if idx_i >= len(accessors):
            return None, 'اندیس نامعتبر'
        acc = accessors[idx_i]
        ct = acc.get('componentType')
        if ct not in (5123, 5125) or acc.get('type') != 'SCALAR':
            return None, 'اندیس فقط uint16/uint32'
        bv_i = acc.get('bufferView')
        if bv_i is None or bv_i >= len(buffer_views):
            return None, 'bufferView اندیس نامعتبر'
        bv = buffer_views[bv_i]
        if bv.get('buffer', 0) != 0:
            return None, 'اندیس فقط buffer 0'
        base = bv.get('byteOffset', 0) + acc.get('byteOffset', 0)
        count = acc.get('count', 0)
        size = 2 if ct == 5123 else 4
        stride = bv.get('byteStride') or size
        out = []
        for i in range(count):
            o = base + i * stride
            if o + size > len(bin_chunk):
                return None, 'دادهٔ اندیس ناقص'
            out.append(struct.unpack_from('<H' if ct == 5123 else '<I',
                                          bin_chunk, o)[0])
        return out, None

    # ── پیمایش درخت صحنه با جمع تبدیل‌ها (world transform) ──
    scene = gltf.get('scenes') or [{}]
    roots = (scene[0].get('nodes') if scene else None) or \
        list(range(len(nodes)))
    errors = []
    components = []
    n_mesh_nodes = 0

    def _walk(node_i, parent_m, path):
        nonlocal n_mesh_nodes
        node = nodes[node_i]
        try:
            local = _trs_matrix(node)
        except ValueError as e:
            errors.append(f'node {node_i}: {e}')
            local = None
        m = _mat_mul(parent_m, local) if local is not None else parent_m
        mesh_i = node.get('mesh')
        if mesh_i is not None and 0 <= mesh_i < len(meshes_def):
            n_mesh_nodes += 1
            mesh = meshes_def[mesh_i]
            verts, faces = [], []
            polylines: list[list[int]] = []
            line_segs: list = []
            prim_errors = []
            for prim in (mesh.get('primitives') or []):
                mode = prim.get('mode', 4)
                if mode == 4:
                    pv, err = _read_positions(prim)
                    if err:
                        prim_errors.append(err)
                        continue
                    idx, err2 = _read_indices(prim, len(pv))
                    if err2:
                        prim_errors.append(err2)
                        continue
                    # فقط رأس‌های ارجاع‌شدهٔ اندیس‌ها مؤلفه‌اند — رأس
                    # بلااستفادهٔ accessor جزء هندسه نیست
                    used = sorted({i for i in idx
                                   if isinstance(i, int) and 0 <= i < len(pv)})
                    remap = {g: i for i, g in enumerate(used)}
                    base = len(verts)
                    verts.extend(_apply(m, pv[g]) for g in used)
                    faces.extend(
                        [remap[idx[i]] + base, remap[idx[i + 1]] + base,
                         remap[idx[i + 2]] + base]
                        for i in range(0, len(idx) - 2, 3)
                        if all(0 <= idx[k] < len(pv)
                               for k in (i, i + 1, i + 2)))
                elif mode == 1:
                    # خطوط صادرات SketchUp: دایره‌های دوبعدی سوراخ ABF
                    # (هر node معمولاً یک حلقه) + متن/نشانگر باز
                    pv, err = _read_positions(prim)
                    if err:
                        prim_errors.append(err)
                        continue
                    idx, err2 = _read_indices(prim, len(pv))
                    if err2:
                        prim_errors.append(err2)
                        continue
                    for i in range(0, len(idx) - 1, 2):
                        if 0 <= idx[i] < len(pv) and 0 <= idx[i + 1] < len(pv):
                            line_segs.append((pv[idx[i]], pv[idx[i + 1]]))
                else:
                    prim_errors.append(
                        f'primitive با mode {mode} پشتیبانی نمی‌شود '
                        '(فقط ۱=خط و ۴=مثلث)')
            n_open_edges = 0
            if line_segs:
                # دوختن در مختصات محلی (سرها بیتی-یکسان‌اند)؛ سپس تبدیل جهانی
                loops, n_open_edges = stitch_loops(line_segs, tol=1e-5)
                for lpts, closed in loops:
                    if closed and len(lpts) >= 6:
                        base = len(verts)
                        verts.extend(_apply(m, p) for p in lpts)
                        polylines.append(
                            list(range(base, len(verts))))
            if verts and (faces or polylines):
                components.append({
                    'name': node.get('name') or f'(node {node_i})',
                    'groups': list(path),
                    'vertices': verts, 'faces': faces,
                    'polylines': polylines,
                    'materials': [],
                    'errors': prim_errors + (
                        [f'{n_open_edges} خط باز (متن/نشانگر عمق) — '
                         'دایره حساب نمی‌شود'] if n_open_edges else []),
                })
            elif prim_errors:
                errors.append(f'node {node_i}: ' + '؛ '.join(prim_errors))
        for child in node.get('children') or []:
            _walk(child, m, path + [node.get('name') or f'node{node_i}'])

    identity = [[1.0, 0, 0, 0], [0, 1.0, 0, 0],
                [0, 0, 1.0, 0], [0, 0, 0, 1.0]]
    for root in roots:
        if 0 <= root < len(nodes):
            _walk(root, identity, [])
    if not n_mesh_nodes:
        raise ValueError('در فایل GLB مؤلفهٔ مش‌داری نیست')

    # نوار تختِ درون جعبهٔ قطعهٔ دیگر = لبهٔ مشترک تقاطع SketchUp (در
    # DXF معادلش لایهٔ _ABF_Intersect است) — هندسهٔ تکراری همان قطعه؛
    # به کوچک‌ترین جعبهٔ دربرگیرنده می‌چسبد تا مؤلفهٔ مستقل قلابی نسازد
    def _bbox(c):
        vs = c['vertices']
        return ([min(v[k] for v in vs) for k in range(3)],
                [max(v[k] for v in vs) for k in range(3)])

    def _is_flat(c):
        lo, hi = _bbox(c)
        return any(hi[k] - lo[k] < 1e-4 for k in range(3))

    boxes = [c for c in components if c['faces'] and not _is_flat(c)]
    merge_notes = []
    for f in [c for c in components if c['faces'] and _is_flat(c)]:
        lo, hi = _bbox(f)
        hosts = []
        for b in boxes:
            blo, bhi = _bbox(b)
            if all(lo[k] >= blo[k] - 1e-4 and hi[k] <= bhi[k] + 1e-4
                   for k in range(3)):
                vol = 1.0
                for k in range(3):
                    vol *= max(bhi[k] - blo[k], 1e-6)
                hosts.append((vol, b))
        if not hosts:
            continue
        _, host = min(hosts, key=lambda t: t[0])
        # به‌طور کامل درون جعبهٔ میزبان است (لبهٔ مشترک تقاطع) — هندسهٔ
        # تکراری؛ اگر به مش بچسبد، اتصال رأسی ندارد و در تفکیک مؤلفه‌ها
        # دوباره ورقهٔ مستقل می‌شود. پس فقط گزارش می‌شود.
        components.remove(f)
        merge_notes.append(
            f'قطعهٔ تخت «{f["name"]}» (لبهٔ مشترک تقاطع) درون جعبهٔ '
            f'«{host["name"]}» است — هندسهٔ تکراری؛ فقط گزارش شد')

    # اندیس سراسری: مش‌های glTF رأس مشترک فیزیکی ندارند (هر مش بافر
    # خودش را دارد)؛ شماره‌گذاری ترتیبی یگانه یعنی هیچ ادغام اشتباهی
    # در تفکیک مؤلفه‌ها رخ نمی‌دهد (§۴-۲).
    # جوش رأس‌های تکراری درون مؤلفه: برخلاف OBJ، صادرکنندهٔ glTF هر
    # مثلث را با رأس‌های خودش می‌نویسد — گوشهٔ مشترکِ دو مثلثِ مجاور
    # مقدار یکسان دارد ولی اندیس جدا. بدون جوش، تفکیکِ اتصال رأسی
    # جعبهٔ پنل را به ورقه‌های مجزا می‌شکند (۱۸۸ تکه در دادهٔ واقعی).
    for c in components:
        seen: dict = {}
        remap: list[int] = []
        welded: list = []
        for v in c['vertices']:
            k = (round(v[0], 6), round(v[1], 6), round(v[2], 6))
            j = seen.get(k)
            if j is None:
                j = len(welded)
                seen[k] = j
                welded.append(v)
            remap.append(j)
        if len(welded) != len(c['vertices']):
            c['vertices'] = welded
            c['faces'] = [[remap[i] for i in f] for f in c['faces']]
            c['polylines'] = [[remap[i] for i in pl]
                              for pl in (c.get('polylines') or [])]

    gid = 0
    for c in components:
        c['global_vertex_ids'] = list(range(gid, gid + len(c['vertices'])))
        gid += len(c['vertices'])

    return {
        'vertices': [v for c in components for v in c['vertices']],
        'faces': [f for c in components for f in c['faces']],
        'components': components,
        'parse_report': {
            'format': 'glb', 'n_nodes': len(nodes),
            'n_mesh_nodes': n_mesh_nodes,
            'n_components': len(components),
            'n_vertices': sum(len(c['vertices'])
                              for c in components),
            'n_faces': sum(len(c['faces']) for c in components),
            'n_polylines': sum(len(c.get('polylines') or [])
                               for c in components),
            'n_components_line_only': sum(
                1 for c in components
                if not c['faces'] and c.get('polylines')),
            'notes': merge_notes,
            'errors': errors[:20],
        },
    }
