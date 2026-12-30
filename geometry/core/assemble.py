# -*- coding: utf-8 -*-
"""بوت‌استرپ نقشه از تحلیل آرشیو سوراخکاری (فاز ۲ — سند §۵).

ورودی: خروجی product.drill_archive.analyze (همان موتور r55).
خروجی: سند پیش‌نویس اسکیمای v1 — solve آن باید همان هندسهٔ r55 را بازتولید
کند (تست برابری frameبهframe در geometry/dbtests).

قواعد تبدیل (مرز «تأییدشده / پیشنهاد» — مأموریت §۴):
- تطبیق بارکد (matched_by='barcode') → قطعه و سوراخ‌هایش approved.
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
        if pn.matched_by in ('size', 'family'):
            part_doc['needs_confirmation'] = True
            cands = _size_candidates(pn, an['entries'])
            if pn.matched_by == 'family':
                # خودش ردیف آزاد ندارد؛ کاندید = ردیف‌های هم‌اندازهٔ BOM
                cands = [{'barcode': pn.barcode, 'name': 'خانوادهٔ بارکد',
                          'size': f'{pn.length:g}×{pn.width:g}'}] + cands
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
        'archive_override_ignored': True,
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
