# -*- coding: utf-8 -*-
"""تجزیهٔ OBJ/GLB — خواندن کامل، بدون وابستگی به نام گروه‌ها.

قرارداد خروجی (مشترک برای OBJ و GLB — بعد از Normalize):
    {
      'name': str,                      # نام نمایشی (فقط گزارش/ردیابی)
      'groups': [str, …],                # نام گروه(های) OBJ که مؤلفه در آن‌ها بود
      'vertices': [(x, y, z), …],        # مختصات جهانی (میلی‌متر)
      'faces': [[i, j, …], …],          # اندیس رأس‌ها (چندضلعی مجاز)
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

    محدودیت صریح (گزارش می‌شود): فقط buffer 0؛ POSITION باید
    FLOAT/VEC3 باشد؛ اندیس uint16/uint32؛ mode فقط مثلث (۴)."""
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
            prim_errors = []
            for prim in (mesh.get('primitives') or []):
                if prim.get('mode', 4) != 4:
                    prim_errors.append('فقط primitive مثلثی (mode 4)')
                    continue
                pv, err = _read_positions(prim)
                if err:
                    prim_errors.append(err)
                    continue
                idx, err2 = _read_indices(prim, len(pv))
                if err2:
                    prim_errors.append(err2)
                    continue
                base = len(verts)
                verts.extend(_apply(m, v) for v in pv)
                faces.extend(
                    [idx[i] + base, idx[i + 1] + base, idx[i + 2] + base]
                    for i in range(0, len(idx) - 2, 3))
            if verts and faces:
                components.append({
                    'name': node.get('name') or f'(node {node_i})',
                    'groups': list(path),
                    'vertices': verts, 'faces': faces,
                    'materials': sorted({
                        (mesh.get('primitives') or [{}])[0].get(
                            'material') or ''}) if False else [],
                    'errors': prim_errors,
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
            'errors': errors[:20],
        },
    }
