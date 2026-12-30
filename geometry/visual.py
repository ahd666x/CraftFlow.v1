# -*- coding: utf-8 -*-
"""لایهٔ نگاشت هندسهٔ ظاهری (SketchUp → نقشهٔ موتور) — مرحلهٔ سوم ممیزی.

زنجیرهٔ نگاشت (الزام ممیزی):
    مؤلفهٔ SketchUp ↔ bom_part_id ↔ شناسهٔ نمونه ↔ فایل SCX ↔ سوراخ/اتصال

موتور حل‌کننده منبع حقیقت می‌ماند؛ این لایه فقط آینهٔ ظاهری را به
تعریف محصول وصل می‌کند و ناهم‌خوانی را صادقانه گزارش می‌دهد — چیزی را
بازطراحی یا بازنویسی نمی‌کند.

وضعیت دادهٔ واقعی (گزارش صریح ممیزی): در مخزن هیچ فایل/ارجاعی به
SketchUp نیست؛ تنها دادهٔ واقعی کارگاه، دو مجموعهٔ آرشیو SCX
(dayan32/laundry) است که حل‌کننده و بوت‌استرپ مصرف می‌کنند. تا وقتی
مدل واقعی SketchUp از کارگاه نرسد، اعتبارسنجی سرتاسری این لایه با
دادهٔ واقعی ممکن نیست — تست‌ها خروجی «OBJ صوری» از خود solve می‌سازند.

قرارداد فرمت تبادلی (پیشنهاد ممیزی — OBJ + نام‌گذاری):
  - خروجی مدل از SketchUp (با افزونه/مبدل ساده) به OBJ با واحد میلی‌متر
    و مبدأ گوشهٔ پایین-چپ-عقب بدنه؛ محورها مثل موتور (x راست، y بالا،
    z جلو).
  - هر مؤلفه = یک گروه OBJ (g) با نام طبق قرارداد:
      cf__inst__<شناسهٔ نمونه>   مثل cf__inst__p_side_l#2
      cf__part__<شناسهٔ قطعه>    مثل cf__part__p_side_l (نخستین نمونه)
      وگرنه نام نمایشی نمونه     مثل «وادار چپ» (تطبیق ضعیف = هشدار)
  - گروه بدون تطبیق = «نقشه‌نشده» گزارش می‌شود؛ نمونهٔ بدون گروه =
    «بی-تصویر». هیچ‌کدام خطا نیستند — درِ گفتگو میان طراح و موتور.

ذخیره: ProductDefinition.visual_map (JSON) — گزارش پوشش + دریفت هر
نمونه؛ خود فایل OBJ ذخیره نمی‌شود (مدل در SketchUp می‌ماند؛ این‌جا فقط
نگاشت و راستی‌آزمایی است).
"""

from __future__ import annotations

from .core.solve import solve
from .models import ProductDefinition
from .services import approved_revision, draft_revision

# آستانه‌های راستی‌آزمایی دریفت (mm) — هشدار، نه خطا
DRIFT_WARN_MM = 2.0
DRIFT_BAD_MM = 50.0
MAX_OBJ_BYTES = 2 * 1024 * 1024     # سقف متن OBJ — نگاشت است، نه انبار

INST_PREFIX = 'cf__inst__'
PART_PREFIX = 'cf__part__'


class VisualMapError(ValueError):
    """خطای قابل‌نمایش به کاربر."""


# ── تجزیهٔ OBJ (حداقلی و امن — فقط آنچه نگاشت لازم دارد) ───────────────

def parse_obj_groups(text: str) -> list[dict]:
    """OBJ → فهرست گروه‌ها: [{name, vertices: [(x,y,z), …]}].

    فقط خط‌های v (رأس) و g (گروه) خوانده می‌شوند؛ f/vn/vt و بقیه نادیده
    گرفته می‌شوند — این تجزیه‌گر برای «نگاشت» است نه رندر.
    رأس‌های قبل از اولین گروه در گروه بی‌نام می‌افتند و گزارش می‌شوند.
    """
    groups: list[dict] = []
    cur_name, cur_v = None, []
    n_v = 0

    def flush():
        nonlocal cur_name, cur_v
        if cur_v:
            groups.append({'name': cur_name, 'vertices': cur_v})
        cur_name, cur_v = None, []

    for ln in (text or '').splitlines():
        s = ln.strip()
        if not s or s[0] == '#':
            continue
        parts = s.split()
        if parts[0] == 'v' and len(parts) >= 4:
            try:
                cur_v.append((float(parts[1]), float(parts[2]),
                              float(parts[3])))
            except ValueError:
                continue
            n_v += 1
        elif parts[0] == 'g':
            flush()
            cur_name = ' '.join(parts[1:]) or None
        elif parts[0] == 'o':
            # برخی مبدل‌ها به‌جای g از o استفاده می‌کنند — همان رفتار
            flush()
            cur_name = ' '.join(parts[1:]) or None
    flush()
    if n_v == 0:
        raise VisualMapError('در فایل OBJ رئسی (خط v) پیدا نشد')
    return groups


def _bbox(vertices) -> dict | None:
    if not vertices:
        return None
    xs = [v[0] for v in vertices]
    ys = [v[1] for v in vertices]
    zs = [v[2] for v in vertices]
    lo = [min(xs), min(ys), min(zs)]
    hi = [max(xs), max(ys), max(zs)]
    return {
        'lo': [round(v, 2) for v in lo],
        'hi': [round(v, 2) for v in hi],
        'size': [round(hi[i] - lo[i], 2) for i in range(3)],
        'pos': [round((lo[i] + hi[i]) / 2, 2) for i in range(3)],
    }


# ── تجزیهٔ GLB (فرمت تبادلی glTF باینری — الزام §۸ «در صورت امکان») ────
# برای «نگاشت» فقط باکس مرزی هر مؤلفه لازم است — نه مش کامل. در glTF
# هر accessor دارای min/max صریح است؛ بدون رمزگشایی بافر، باکس هر mesh
# از همان فهرست‌ها ساخته می‌شود (سریع و کم‌حافظه). تبدیل مختصات همان
# قرارداد OBJ است: میلی‌متر، مبدأ گوشهٔ پایین-چپ-عقب (x راست، y بالا،
# z جلو) — خروجی SketchUp باید به همین قرارداد Export شود.

import json as _json
import struct as _struct

GLB_MAGIC = 0x46546C67       # b'glTF'
CHUNK_JSON = 0x4E4F534A     # b'JSON'
CHUNK_BIN = 0x004E4942      # b'BIN'
MAX_GLB_BYTES = 2 * 1024 * 1024


def parse_glb_groups(data: bytes) -> list[dict]:
    """GLB → فهرست مؤلفه‌ها: [{name, vertices: [(min), (max)] …}] —

    ساختار خروجی عین parse_obj_groups است ولی هر مؤلفه فقط دو نقطهٔ
    کمینه/بیشینه دارد (برای _bbox کافی است؛ نگاشت است نه رندر).
    محدودیت‌های صریح: فقط node.translation (نه rotation/scale/matrix)؛
    مؤلفهٔ بدون نام/مش گزارش می‌شود نه حذف."""
    if not isinstance(data, (bytes, bytearray)) or len(data) < 12:
        raise VisualMapError('فایل GLB خالی یا ناقص است')
    if len(data) > MAX_GLB_BYTES:
        raise VisualMapError(
            f'فایل GLB بزرگ‌تر از سقف {MAX_GLB_BYTES // 1024}KB است')
    magic, version, length = _struct.unpack_from('<III', data, 0)
    if magic != GLB_MAGIC:
        raise VisualMapError('این فایل GLB نیست (امضای glTF ندارد)')
    if length > len(data):
        raise VisualMapError('فایل GLB ناقص است (طول اعلامی > حجم فایل)')

    chunks, off = {}, 12
    while off + 8 <= len(data):
        clen, ctype = _struct.unpack_from('<II', data, off)
        off += 8
        if off + clen > len(data):
            raise VisualMapError('فایل GLB ناقص است (قطعهٔ ناتمام)')
        if ctype == CHUNK_JSON and 'json' not in chunks:
            chunks['json'] = data[off:off + clen]
        elif ctype == CHUNK_BIN and 'bin' not in chunks:
            chunks['bin'] = data[off:off + clen]
        off += clen
    if 'json' not in chunks:
        raise VisualMapError('در GLB قطعهٔ JSON نیست')
    try:
        gltf = _json.loads(chunks['json'].decode('utf-8'))
    except (ValueError, UnicodeDecodeError):
        raise VisualMapError('قطعهٔ JSON فایل GLB معتبر نیست')

    meshes_def = gltf.get('meshes') or []
    accessors = gltf.get('accessors') or []
    nodes = gltf.get('nodes') or []

    def _mesh_bounds(mesh_idx):
        lo = hi = None
        for prim in (meshes_def[mesh_idx].get('primitives') or []):
            acc_idx = (prim.get('attributes') or {}).get('POSITION')
            if acc_idx is None or acc_idx >= len(accessors):
                continue
            acc = accessors[acc_idx]
            mn, mx = acc.get('min'), acc.get('max')
            if not mn or not mx or len(mn) < 3 or len(mx) < 3:
                continue
            lo = mn if lo is None else [min(lo[i], mn[i]) for i in range(3)]
            hi = mx if hi is None else [max(hi[i], mx[i]) for i in range(3)]
        return lo, hi

    groups, n_meshed = [], 0
    for node in nodes:
        if 'mesh' not in node:
            continue
        lo, hi = _mesh_bounds(node['mesh'])
        if lo is None:
            continue
        n_meshed += 1
        # فقط جابه‌جایی (translation) اعمال می‌شود؛ چرخش/مقیاس/ماتریس =
        # محدودیت صریح (گزارش می‌شود تا Export با جابه‌جایی صادر شود)
        tr = node.get('translation') or [0.0, 0.0, 0.0]
        if len(tr) != 3:
            tr = [0.0, 0.0, 0.0]
        if node.get('rotation') or node.get('scale') or node.get('matrix'):
            raise VisualMapError(
                'مؤلفهٔ GLB دارای چرخش/مقیاس/ماتریس است — خروجی SketchUp '
                'باید با جابه‌جایی خالص (بدون transform) صادر شود')
        groups.append({
            'name': node.get('name') or None,
            # دو گوشهٔ کمینه/بیشینه (برای _bbox کافی است)
            'vertices': [
                (lo[0] + tr[0], lo[1] + tr[1], lo[2] + tr[2]),
                (hi[0] + tr[0], hi[1] + tr[1], hi[2] + tr[2]),
            ],
        })
    if not n_meshed:
        raise VisualMapError('در فایل GLB مؤلفهٔ مش‌داری نیست')
    return groups


# ── نگاشت گروه → نمونه ────────────────────────────────────────────────

def _match_group(name: str, instances: list[dict]):
    """نام گروه → (نمونه، روش تطبیق). روش‌ها به ترتیب قطعیت:

    inst (شناسهٔ پایدار) > part (نخستین نمونهٔ قطعه) > name (نام نمایشی —
    هشدار). تطبیق نام نمایشی مثل تطبیق خانوادهٔ بوت‌استرپ «پیشنهاد» است
    چون نام‌ها ممکن است تکراری/محلی باشند."""
    by_id = {i['id']: i for i in instances}
    if not name:
        return None, None
    if name.startswith(INST_PREFIX):
        key = name[len(INST_PREFIX):]
        if key in by_id:
            return by_id[key], 'inst'
        return None, 'inst-miss'
    if name.startswith(PART_PREFIX):
        pid = name[len(PART_PREFIX):]
        for i in instances:
            if i['part'] == pid:
                return i, 'part'
        return None, 'part-miss'
    for i in instances:
        if i['name'] == name:
            return i, 'name'
    return None, None


def import_visual_map(product, obj_text: str = '', glb_data: bytes = b'',
                      user=None) -> dict:
    """خروجی ظاهری SketchUp (OBJ یا GLB) → نگاشت روی نمونه‌های نقشه + گزارش.

    فرمت‌ها: obj_text (متن OBJ) یا glb_data (GLB باینری) — دقیقاً یکی.
    مبنای نمونه‌ها: بازنگری در حال نمایش (پیش‌نویس اگر هست وگرنه
    تأییدشده) با پارامترهای پیش‌فرض. خروجی در ProductDefinition.visual_map
    ذخیره می‌شود؛ نقشه/بازنگری هرگز تغییر نمی‌کند.
    """
    if bool(obj_text and obj_text.strip()) == bool(glb_data):
        raise VisualMapError('دقیقاً یکی از فایل OBJ یا GLB لازم است')
    if glb_data:
        fmt = 'glb'
        groups = parse_glb_groups(glb_data)
    else:
        if not isinstance(obj_text, str) or not obj_text.strip():
            raise VisualMapError('متن فایل OBJ خالی است')
        if len(obj_text.encode('utf-8')) > MAX_OBJ_BYTES:
            raise VisualMapError(
                f'فایل OBJ بزرگ‌تر از سقف {MAX_OBJ_BYTES // 1024}KB است')
        fmt = 'obj'
        groups = parse_obj_groups(obj_text)
    rev = draft_revision(product) or approved_revision(product)
    if rev is None:
        raise VisualMapError('این محصول هنوز نقشهٔ هندسی ندارد')
    solved = solve(rev.data)
    if not solved['ok']:
        raise VisualMapError(
            'نقشهٔ فعلی در solve خطا دارد؛ پیش از نگاشت ظاهری اصلاحش کنید: '
            + '؛ '.join(e['message'] for e in solved['errors'][:3]))
    instances = solved['instances']
    inst_by_id = {i['id']: i for i in instances}

    meshes, unmatched = [], []
    matched_ids = set()
    for g in groups:
        box = _bbox(g['vertices'])
        if box is None:
            continue
        inst, how = _match_group(g['name'] or '', instances)
        entry = {'group': g['name'], 'bbox': box, 'match': how}
        if inst is None:
            unmatched.append({**entry,
                              'issue': 'نقشه‌نشده' if how else 'نام شناخته نشد'})
        else:
            entry['inst'] = inst['id']
            drift = _drift(box, inst)
            if drift:
                entry['drift'] = drift
            matched_ids.add(inst['id'])
            meshes.append(entry)
    # نمونه‌های بی‌تصویر
    missing = [{'inst': i['id'], 'name': i['name']}
               for i in instances if i['id'] not in matched_ids]

    # زنجیرهٔ کامل برای هر نمونهٔ نگاشت‌شده: مؤلفه → نمونه → قطعه → BOM → SCX
    chain = []
    for m in meshes:
        inst = inst_by_id[m['inst']]
        chain.append({
            'group': m['group'], 'match': m['match'],
            'inst': inst['id'], 'inst_name': inst['name'],
            'part': inst['part'],
            'bom_part_id': inst.get('bom_part_id'),
            'scx': (inst.get('source') or {}).get('file'),
            'holes': len(inst.get('holes') or []),
            'drift': m.get('drift'),
            # bbox ظاهری برای روکش صحنهٔ ویرایشگر (r75) — mm
            'bbox': m['bbox'],
        })

    weak = [c for c in chain if c['match'] == 'name']
    bad_drift = [c for c in chain
                 if (c.get('drift') or {}).get('worst_mm', 0) > DRIFT_BAD_MM]
    report = {
        'format': fmt, 'version': 1,
        'revision': rev.number,
        'n_groups': len(groups),
        'n_matched': len(meshes),
        'n_instances': len(instances),
        'n_unmatched': len(unmatched),
        'n_missing': len(missing),
        'n_weak_name_match': len(weak),
        'n_bad_drift': len(bad_drift),
        'summary': (
            f'{len(meshes)} از {len(instances)} نمونه نگاشت شد'
            + (f'؛ {len(unmatched)} گروه بی‌تطبیق' if unmatched else '')
            + (f'؛ {len(missing)} نمونه بی‌تصویر' if missing else '')
            + (f'؛ {len(weak)} تطبیقِ فقط-نامی (ضعیف)' if weak else '')
            + (f'؛ {len(bad_drift)} دریفت بزرگ' if bad_drift else '')),
    }
    stored = {
        'format': fmt, 'version': 1,
        'revision': rev.number,
        'imported_by': getattr(user, 'username', None),
        'report': report,
        'chain': chain,
        'unmatched': unmatched,
        'missing': missing,
    }
    defn = ProductDefinition.objects.get(product=product)
    defn.visual_map = stored
    defn.save(update_fields=['visual_map', 'updated_at'])
    return stored


def _drift(box: dict, inst: dict) -> dict:
    """اختلاف bbox ظاهری با باکس موتور (mm) — هشدارِ ناهم‌خوانی."""
    size = inst['size']
    pos = inst['pos']
    size_diff = [abs(box['size'][i] - size[i]) for i in range(3)]
    pos_diff = [abs(box['pos'][i] - pos[i]) for i in range(3)]
    worst = max(size_diff + pos_diff)
    if worst <= DRIFT_WARN_MM:
        return {'worst_mm': round(worst, 2), 'level': 'ok'}
    return {
        'worst_mm': round(worst, 2),
        'level': 'bad' if worst > DRIFT_BAD_MM else 'warn',
        'size_diff': [round(v, 2) for v in size_diff],
        'pos_diff': [round(v, 2) for v in pos_diff],
    }
