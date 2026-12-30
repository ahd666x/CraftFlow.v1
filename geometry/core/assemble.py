# -*- coding: utf-8 -*-
"""بوت‌استرپ نقشه از تحلیل آرشیو سوراخکاری (فاز ۲ — سند §۵).

ورودی: خروجی product.drill_archive.analyze (همان موتور r55).
خروجی: سند پیش‌نویس اسکیمای v1 — solve آن باید همان هندسهٔ r55 را بازتولید
کند (تست برابری frameبهframe در geometry/dbtests).

قواعد تبدیل (مرز «تأییدشده / پیشنهاد» — مأموریت §۴ و §۶):
- تطبیق بارکدِ دقیق (matched_by='barcode') → قطعه و سوراخ‌هایش approved؛
  **فقط همین مسیر تأیید خودکار است.**
- خانوادهٔ بارکد (matched_by='barcode_family' — پیشوند/پسوند، مثل
  L.NEW/R.NEW) → فقط proposed + کاندیداهای همان خانواده؛ نسخهٔ فیزیکی
  از داده قابل تصمیم نیست.
- تطبیق ابعادی (matched_by='size') → فقط proposed + فهرست کاندیداهای
  هم‌اندازه در meta؛ **هرگز بدون تأیید طراح قطعی نمی‌شود.**
- خانوادهٔ بارکدِ اشباع‌شده (matched_by='family' — مثل R.NEW وقتی ردیف
  پیشوندش قبلاً توسط L.NEW مصرف شده) → proposed + کاندیداها؛ تعیین این
  که کدام ردیف BOM است از داده قابل تصمیم نیست.
- قطعهٔ BOM بدون فایل (پشت‌کار ۳میلی، matched_by='bom') → approved؛
  عضویت در BOM قطعی است، حدس هندسی نیست.
- قطعهٔ بی‌تطبیق (فایل بدون قطعهٔ BOM) → proposed با هشدار.
- اتصال: approved فقط وقتی هر دو طرف approved و فاصله ≤ PASS_TOL_MM؛
  وگرنه proposed (معیوب = proposed که طراح می‌بیند و اصلاح می‌کند).

استخراج قواعد پارامتریک (anchor بر پایه عبارت، وضعیت‌های edge/param/joint)
کار فاز ۳ است؛ این‌جا همهٔ سوراخ‌ها fixed و همهٔ لنگرها مطلق‌اند — مونتاژ
دقیقاً همان جای r55 را بازتولید می‌کند و پارامتری‌سازی بعداً روی همین
پیش‌نویس سوار می‌شود.
"""

from __future__ import annotations

import re

_ID_SANITIZE = re.compile(r'[^a-zA-Z0-9]+')


def _pid_for(key, used: set) -> str:
    """شناسهٔ پایدار از بارکد/نام فایل: فقط [a-z0-9_]، یکتا در نقشه."""
    base = _ID_SANITIZE.sub('_', str(key or '')).strip('_').lower()
    pid = f'p_{base}'[:64] if base else 'p_part'
    if not re.match(r'^[a-z]', pid):
        pid = 'p_' + pid
    out, n = pid, 1
    while out in used:
        n += 1
        out = f'{pid[:60]}_{n}'
    used.add(out)
    return out


def _holes_doc(pn, status):
    """سوراخ‌های scx → سوراخ‌های fixed سند (عین مختصات محلی کارگاه).

    وضعیت هر سوراخ از وضعیت قطعه می‌آید: تطبیق بارکد → سوراخ‌ها هم
    تأییدشده؛ تطبیق ابعادی → پیشنهادی (کاربر باید ببیند و تأیید کند)."""
    out = []
    for idx, h in enumerate(pn.holes, 1):
        out.append({
            'k': f'h{idx}', 'kind': h.kind, 'face': str(h.face),
            'x': float(h.x or 0), 'y': float(h.y or 0),
            'dia': float(h.dia) if h.dia is not None else None,
            'depth': float(h.depth) if h.depth is not None else None,
            'z': float(h.z) if h.z is not None else None,
            'width': float(h.width) if h.width is not None else None,
            'end_x': float(h.end_x) if h.end_x is not None else None,
            'end_y': float(h.end_y) if h.end_y is not None else None,
            'rule': 'fixed',
            'status': status,
            'origin': 'auto',
        })
    return out


def _orient_doc(fr):
    """فریم r55 → جهت‌گیری سند (سه بردار ±1 هم‌راستای محورهای جهان)."""
    return {'u': list(fr.u_hat), 'v': list(fr.v_hat), 'n6': list(fr.n6)}


def _anchor_doc(pn, W):
    """لنگر سند: وادار=side (قاعده)، بقیه مطلق با مختصات همان فریم r55."""
    if pn.role == 'panel_v':
        return {'kind': 'side',
                'side': 'left' if fr_x(pn) < W / 2 else 'right'}
    if pn.anchor == 'loose':
        return {'kind': 'loose'}
    fr = pn.frame
    return {'kind': 'absolute',
            'pos': {'x': float(fr.pos[0]), 'y': float(fr.pos[1]),
                    'z': float(fr.pos[2])}}


def fr_x(pn):
    return pn.frame.pos[0]


def _part_status(pn):
    if pn.matched_by in ('barcode', 'bom'):
        return 'approved', 'auto'
    return 'proposed', 'auto'


def _size_candidates(pn, entries):
    """کاندیداهای هم‌اندازهٔ BOM برای قطعهٔ تطبیق‌ابعادی (±۱میلی‌متر)."""
    from product.drill_archive import _part_dims
    out = []
    for i, part in entries:
        if i == pn.bom_index:
            continue
        L, Wd = _part_dims(part)
        if not L or not Wd:
            continue
        if ((abs(L - pn.length) <= 1 and abs(Wd - pn.width) <= 1)
                or (abs(Wd - pn.length) <= 1 and abs(L - pn.width) <= 1)):
            out.append({'barcode': (getattr(part, 'f3', '') or '').strip(),
                        'name': (getattr(part, 'f2', '') or part.name or '').strip(),
                        'size': f'{L:g}×{Wd:g}'})
    return out


def _family_candidates(pn, entries):
    """کاندیداهای خانوادهٔ بارکد — ردیف‌های BOM که فایل، پیشوند/پسوندِ
    بارکدشان است (نسخه‌ها: L.NEW/R.NEW). انتخاب از داده قابل تصمیم نیست؛
    فقط فهرست می‌شوند تا طراح تأیید کند (مأموریت §۶)."""
    out = []
    seen = set()
    for i, part in entries:
        f3 = (getattr(part, 'f3', '') or '').strip()
        if not f3 or f3 in seen:
            continue
        if pn.file_id.startswith(f3 + '.') or f3.endswith(pn.file_id):
            seen.add(f3)
            from product.drill_archive import _part_dims
            L, Wd = _part_dims(part)
            out.append({'barcode': f3,
                        'name': (getattr(part, 'f2', '') or part.name
                                 or '').strip(),
                        'size': (f'{L:g}×{Wd:g}' if L and Wd else '')})
    return out


def _joint_axis_and_coord(conn):
    """محور/مقدار مختصات مشترک اتصال: از نقاط ورود دو سر.

    محورهای عمود بر جهت کانال که دو سر در آن‌ها هم‌مکان‌اند (تلورانس ۰٫۱)
    کانداد‌اند؛ اولویت y (ارتفاع طبقه/نوار) بعد x بعد z — قطعی و مستند.
    اتصال بی‌محور (بی‌هم‌مکانایی) → محور خالی؛ coord صرفاً اطلاعاتی."""
    a = conn['part_a']['holes'][0]
    b = conn['part_b']['holes'][0]
    for axis, key in (('y', 1), ('x', 0), ('z', 2)):
        ax_dir = abs(a['dir'][key])
        if ax_dir > 0.5:
            continue                     # محورِ خودِ پیچ — مختصات مشترک نیست
        if abs(a['world'][key] - b['world'][key]) <= 0.1:
            return axis, round(a['world'][key], 2)
    return '', round(a['world'][1], 2)


# ── اورراید قدیمی طراح (r88 — ایراد دادهٔ بازبینی) ────────────────────

def apply_legacy_override(an, override):
    """drill_connections قدیمی → اتصال‌های با ارجاع پایدار برای نقشه.

    پیش از این بوت‌استرپ اورراید ذخیره‌شدهٔ طراح را نادیده می‌گرفت — نسخهٔ
    ویرایش‌شده در پیش‌نویس گم می‌شد (گزارشِ archive_override_ignored).

    قرارداد: هر سوراخِ هر سمتِ اتصالِ اورراید باید روی سوراخِ واقعیِ همان
    قطعه بنشیند (تطبیق مختصات جهانی با تلورانس ۰٫۲میلی)؛ چون اوررایدِ
    قدیمی فقط جابه‌جایی «کدام سوراخ‌ها به هم وصل‌اند» را ذخیره می‌کند، نه
    مختصات جدید. سوراخِ تطبیق‌نشده = ویرایشِ مختصات که در اسکیمای نقشه
    معنا ندارد → صادقانه گزارش می‌شود (override_unmapped) تا طراح در
    ویرایشگر جدید بازسازی کند؛ حدس زدن ممنوع.
    خروجی: (فهرست اتصال‌های بازساخته با _ia/_ja/_ib، گزارش)."""
    from product.drill_archive import (PASS_TOL_MM, _point_line_dist,
                                        hole_world)
    panels = [pn for pn in an['panels'] if pn.role != 'alt']
    by_name = {pn.name: pn for pn in panels}
    world_of = {id(pn): [hole_world(pn.frame, h) for h in pn.holes]
                for pn in panels}
    unmapped, out = [], []
    if not isinstance(override, list):
        return None, {'error': 'connections باید آرایه باشد'}
    for pos, c in enumerate(override, 1):
        if not isinstance(c, dict):
            unmapped.append({'pos': pos, 'reason': 'اتصال آبجکت نیست'})
            continue
        cid = str(c.get('id') or pos)
        pa = by_name.get(str((c.get('part_a') or {}).get('name') or ''))
        pb = by_name.get(str((c.get('part_b') or {}).get('name') or ''))
        if pa is None or pb is None or not pa.frame or not pb.frame:
            unmapped.append({'id': cid, 'reason': 'قطعهٔ اورراید در آرشیو نیست'})
            continue

        # تطبیق سوراخ‌های هر سمت با سوراخ‌های واقعی همان قطعه: مختصاتِ
        # اورراید محلیِ scx است → با hole_world به جهان می‌رود بعد با
        # سوراخ‌های قطعه مقایسه می‌شود (۰٫۲میلی)
        def _side_idx(pn, side, n_needed):
            from product.drill_archive import ArcHole
            hs = (c.get(side) or {}).get('holes') or []
            idx = []
            for h in hs[:n_needed]:
                try:
                    oh = ArcHole(h.get('kind') or 'drill',
                                 h.get('face') or '5',
                                 float(h.get('x')), float(h.get('y')),
                                 dia=h.get('dia'), depth=h.get('depth'),
                                 z=h.get('z'), width=h.get('width'),
                                 end_x=h.get('end_x'), end_y=h.get('end_y'))
                except (TypeError, ValueError):
                    return None, 'سوراخ اورراید مختصات عددی ندارد'
                hw = hole_world(pn.frame, oh)
                best, bd = None, None
                for i, wh in enumerate(world_of[id(pn)]):
                    d = sum(abs(hw['world'][k] - wh['world'][k])
                            for k in range(3))
                    if bd is None or d < bd:
                        best, bd = i, d
                if bd is None or bd > 0.2:
                    return None, ('سوراخ اورراید روی سوراخ واقعی قطعه '
                                  'نمی‌نشیند (ویرایش مختصات؟)')
                idx.append(best)
            return idx, None

        # سمت کانال: اول = کانال، دوم = سر (r84)
        idx_a, err = _side_idx(pa, 'part_a', 2)
        if err is None:
            idx_b, err = _side_idx(pb, 'part_b', 1)
        if err is not None:
            unmapped.append({'id': cid, 'reason': err})
            continue
        # وضعیت جفت‌شدن از خودِ سوراخ‌های واقعی محاسبه می‌شود (نه متن
        # اورراید) — همان معیار آرشیو
        ch = world_of[id(pa)][idx_a[0]]
        ph = world_of[id(pb)][idx_b[0]]
        d = _point_line_dist(ph['world'], ch['world'], ch['dir'])
        # سوراخ‌های جهانی برای استخراج محور/مختصات مشترک در تبدیل
        # (عین ساختار build_connections)
        out.append({
            'id': cid,
            'kind': c.get('kind') or 'confirmat',
            'desc': str(c.get('desc') or ''),
            'part_a': {'name': pa.name, 'holes': [world_of[id(pa)][i]
                                                   for i in idx_a]},
            'part_b': {'name': pb.name, 'holes': [world_of[id(pb)][i]
                                                  for i in idx_b]},
            'status': {'dist_mm': round(d, 2), 'ok': d <= PASS_TOL_MM},
            '_files': (pa.file_id, pb.file_id),
            '_ia': idx_a[0],
            '_ja': idx_a[1] if len(idx_a) > 1 else None,
            '_ib': idx_b[0],
        })
    return out, {'n_applied': len(out), 'unmapped': unmapped}


def blueprint_from_analysis(an, sha256_map=None, bom_row_map=None):
    """تحلیل r55 → سند پیش‌نویس. خروجی: (doc، گزارش بوت‌استرپ).

    sha256_map: file_id → sha256 فایل مبدأ (فایل آرشیو فقط خوانده می‌شود؛
    اثر انگشت در سند ثبت می‌شود — سناریوی ۱۵).
    bom_row_map: part_id → شناسهٔ ردیف ProductBOM.
    """
    panels = [pn for pn in an['panels'] if pn.role != 'alt']
    W, H, D, T = an['W'], an['H'], an['D'], an['T']
    sha256_map = sha256_map or {}
    bom_row_map = bom_row_map or {}
    used_ids = set()
    pid_of = {}
    parts_doc, ambiguity, unmatched_files = [], [], []
    for pn in panels:
        pid = _pid_for(pn.file_id or pn.barcode or pn.part_name or pn.role,
                       used_ids)
        pid_of[id(pn)] = pid
        status, origin = _part_status(pn)
        part_doc = {
            'id': pid,
            'name': pn.name,
            'role': pn.role,
            'qty': 1,
            # ابعاد از خود فریم r55 (نه ابعاد خام قطعه): پشت‌کار را r55 در
            # شیار برش/سقف می‌کند؛ فریم ملاک بازتولید است
            'size': {'L': float(pn.frame.L), 'Wd': float(pn.frame.Wd),
                     'T': float(pn.frame.t)},
            'holes': _holes_doc(pn, status),
            'orient': _orient_doc(pn.frame),
            'anchor': _anchor_doc(pn, W),
            'status': status,
            'origin': origin,
            'barcode': pn.barcode,
        }
        if pn.file_id:
            part_doc['source'] = {'kind': 'scx', 'file': pn.file_id,
                                  'sha256': sha256_map.get(pn.file_id, '')}
            if pn.matched_by == '':
                unmatched_files.append(pn.file_id)
        else:
            part_doc['source'] = {'kind': 'bom'}
        if pn.part is not None and getattr(pn.part, 'pk', None):
            part_doc['bom_part_id'] = pn.part.pk
            row = bom_row_map.get(pn.part.pk)
            if row is not None:
                part_doc['bom_row_id'] = row
        if pn.matched_by in ('size', 'family', 'barcode_family'):
            part_doc['needs_confirmation'] = True
            if pn.matched_by == 'barcode_family':
                # پیشوند/پسوند بارکد — فقط پیشنهاد؛ کاندید = ردیف‌های
                # همان خانوادهٔ بارکد (مأموریت §۶: انتخاب با طراح است)
                cands = _family_candidates(pn, an['entries']) or [
                    {'barcode': pn.barcode, 'name': 'خانوادهٔ بارکد',
                     'size': f'{pn.length:g}×{pn.width:g}'}]
            elif pn.matched_by == 'family':
                # خودش ردیف آزاد ندارد؛ کاندید = ردیف‌های هم‌اندازهٔ BOM
                cands = _size_candidates(pn, an['entries'])
                cands = [{'barcode': pn.barcode, 'name': 'خانوادهٔ بارکد',
                          'size': f'{pn.length:g}×{pn.width:g}'}] + cands
            else:
                cands = _size_candidates(pn, an['entries'])
            ambiguity.append({'part': pid, 'name': pn.name,
                              'file': pn.file_id, 'kind': pn.matched_by,
                              'candidates': cands})
        parts_doc.append(part_doc)

    joints_doc = []
    for conn in an['conns']:
        pa = next((p for p in panels if p.name == conn['part_a']['name']), None)
        pb = next((p for p in panels if p.name == conn['part_b']['name']), None)
        if pa is None or pb is None:
            continue
        a_idx = conn.get('_ia')
        b_idx = conn.get('_ib')
        if a_idx is None or b_idx is None:
            continue                      # اتصال اوررایدشده بدون اندیس — رها
        status = ('approved'
                  if (pa.matched_by in ('barcode', 'bom')
                      and pb.matched_by in ('barcode', 'bom')
                      and conn['status']['ok'])
                  else 'proposed')
        axis, coord = _joint_axis_and_coord(conn)
        # r84 (ایراد ۳ بازبینی): هر دو سوراخِ سمتِ کانال در اتصال می‌مانند —
        # پیچ الیت = کانال + سر روی یک قطعه؛ پیش از این _ja (سر) دور ریخته
        # می‌شد و جابه‌جایی/حذف آن اتصال را در خروجی نمی‌شکست.
        ja = conn.get('_ja')
        a_holes = [f'h{a_idx + 1}'] + ([f'h{ja + 1}'] if ja is not None else [])
        b_holes = [f'h{b_idx + 1}']
        joints_doc.append({
            'id': f'j{len(joints_doc) + 1}',
            'kind': conn.get('kind', 'confirmat'),
            'a': {'part': pid_of[id(pa)], 'hole': f'h{a_idx + 1}',
                  'holes': a_holes},
            'b': {'part': pid_of[id(pb)], 'hole': f'h{b_idx + 1}',
                  'holes': b_holes},
            'coord': {'expr': coord},
            'axis': axis,
            'desc': conn['desc'],
            'status': status,
            'origin': 'auto',
            'confidence': 'high' if conn['status']['ok'] else
                          ('med' if conn['status']['dist_mm'] is not None
                           and conn['status']['dist_mm'] <= 25 else 'low'),
        })

    report = {
        'source': 'bootstrap',
        'bounds': {'w': W, 'h': H, 'd': D, 't': T},
        'n_parts': len(parts_doc),
        'n_approved_parts': sum(1 for p in parts_doc if p['status'] == 'approved'),
        'n_joints': len(joints_doc),
        'n_approved_joints': sum(1 for j in joints_doc if j['status'] == 'approved'),
        'ambiguity': ambiguity,
        'unmatched_files': unmatched_files,
        'unmatched_parts': [f'{getattr(p, "f2", "") or p.name}'
                            for p in an['left_parts']],
        'alternates': [{'file': pn.file_id, 'of': pn.alt_of}
                       for pn in an['panels'] if pn.role == 'alt'],
        'open_channels': an['open_channels'],
        'lonely_pilots': an['lonely_rows'],
        'version_notes': an['version_notes'],
    }
    doc = {
        'schema_version': 1,
        'units': 'mm',
        'params': [
            {'key': 'W', 'label': 'پهنا', 'expr': float(W), 'min': 100,
             'max': 8000, 'body': 'W'},
            {'key': 'H', 'label': 'ارتفاع', 'expr': float(H), 'min': 100,
             'max': 8000, 'body': 'H'},
            {'key': 'D', 'label': 'عمق', 'expr': float(D), 'min': 100,
             'max': 8000, 'body': 'D'},
            {'key': 'thick', 'label': 'ضخامت ورق', 'expr': float(T),
             'min': 6, 'max': 30},
        ],
        'parts': parts_doc,
        'joints': joints_doc,
        'constraints': [],
        'meta': {'bootstrap': report},
    }
    return doc, report
