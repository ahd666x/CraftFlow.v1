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


def _iid_for(pid: str, k: int, used: set) -> str:
    """شناسهٔ نمونهٔ kامِ قطعه — از خود pid مشتق، بدون پیشوند دوباره."""
    out = f'{pid[:56]}_i{k}'
    n = k
    while out in used:
        n += 1
        out = f'{pid[:54]}_i{n}'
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
    if pn.matched_by in ('barcode', 'bom', 'manifest'):
        # مانیفست = اعلان صریح طراح؛ مثل بارکد دقیق قابل تأیید خودکار است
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

    P0 (اختلاط محصولات): اورراید فقط روی «مجموعهٔ مجاز» همین محصول اعمال
    می‌شود — دو سر هر اتصال باید قطعه‌ای مالکِ همین محصول باشند. قطعهٔ
    اورراید که در مجموعهٔ مجاز نیست (مثلاً نامِ قطعهٔ محصول دیگر) صریحاً
    رد می‌شود (rejected) و هرگز بی‌صدا با اتصال خودکار دیگری جایگزین
    نمی‌شود. تطبیق اولویت دارد با شناسهٔ پایدار «فایل» (اگر اورراید
    داشته باشد) و بعد با نامِ یکتا — نام تکراری = رد، نه انتخاب شانسی.

    قرارداد: هر سوراخِ هر سمتِ اتصالِ اورراید باید روی سوراخِ واقعیِ همان
    قطعه بنشیند (تطبیق مختصات جهانی با تلورانس ۰٫۲میلی)؛ چون اوررایدِ
    قدیمی فقط جابه‌جایی «کدام سوراخ‌ها به هم وصل‌اند» را ذخیره می‌کند، نه
    مختصات جدید. سوراخِ تطبیق‌نشده = ویرایشِ مختصات که در اسکیمای نقشه
    معنا ندارد → صادقانه گزارش می‌شود (override_unmapped) تا طراح در
    ویرایشگر جدید بازسازی کند؛ حدس زدن ممنوع.
    خروجی: (فهرست اتصال‌های بازساخته با _ia/_ja/_ib، گزارش)."""
    from product.drill_archive import (PASS_TOL_MM, _point_line_dist,
                                        hole_world)
    panels = [pn for pn in an['panels']
              if pn.role != 'alt'
              and getattr(pn, 'ownership_status', 'included') == 'included']
    by_name = {}
    dup_names = set()
    for pn in panels:
        if pn.name in by_name:
            dup_names.add(pn.name)      # نام مبهم — هیچ اتصالی با آن گره نمی‌خورد
        else:
            by_name[pn.name] = pn
    by_file = {pn.file_id: pn for pn in panels if pn.file_id}
    world_of = {id(pn): [hole_world(pn.frame, h) for h in pn.holes]
                for pn in panels}
    unmapped, out = [], []
    if not isinstance(override, list):
        return None, {'error': 'connections باید آرایه باشد'}

    def _find_side(side):
        """قطعهٔ سمت اورراید در مجموعهٔ مجاز — اول شناسهٔ فایل، بعد نام یکتا.

        خروجی: (پنل | None، دلیل رد | None)"""
        s = (c.get(side) or {})
        fid = str(s.get('file') or '').strip()
        if fid:
            pn = by_file.get(fid)
            if pn is None:
                return None, (f'فایل «{fid}» در مجموعهٔ مجاز این محصول '
                              'نیست (مالکیت ثابت نیست)')
            return pn, None
        name = str(s.get('name') or '')
        if name in dup_names:
            return None, (f'نام قطعهٔ «{name}» در مجموعهٔ مجاز یکتا '
                          'نیست — اتصال رد شد تا انتخاب شانسی نشود')
        pn = by_name.get(name)
        if pn is None:
            return None, ('قطعهٔ اورراید در مجموعهٔ مجاز این محصول نیست — '
                          'فایل مالک این محصول نیست یا ابهام مالکیت دارد')
        return pn, None

    for pos, c in enumerate(override, 1):
        if not isinstance(c, dict):
            unmapped.append({'pos': pos, 'reason': 'اتصال آبجکت نیست'})
            continue
        cid = str(c.get('id') or pos)
        pa, err_a = _find_side('part_a')
        pb = None
        if err_a is None:
            pb, err_b = _find_side('part_b')
            err_a = err_b
        if err_a is not None:
            unmapped.append({'id': cid, 'reason': err_a})
            continue
        if not pa.frame or not pb.frame:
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


def blueprint_from_analysis(an, sha256_map=None, bom_row_map=None,
                            panel_map=None):
    """تحلیل r55 → سند پیش‌نویس. خروجی: (doc، گزارش بوت‌استرپ).

    sha256_map: file_id → sha256 فایل مبدأ (فایل آرشیو فقط خوانده می‌شود؛
    اثر انگشت در سند ثبت می‌شود — سناریوی ۱۵).
    bom_row_map: part_id → شناسهٔ ردیف ProductBOM.
    panel_map: اگر دیکشنری بدهد، نگاشت id(پنل) → (شناسهٔ Part در سند،
    شناسهٔ Instance یا None) در آن پر می‌شود — برای پارامتری‌سازی.

    اصلاح حیاتی ۱ (مأموریت §۴) — Part != ProductPartInstance:
    - فایل‌های هم‌بایتِ یک قطعهٔ BOM → یک Part با چند Instance صریح
      (instances[]؛ لنگر/جهت‌گیری هر نمونه از فریم خودش).
    - ردیف BOM با quantity بیشتر از فایل‌های تطبیق‌خورده → نمونه‌های
      اضافی روی همان Part: status=proposed + لنگر loose + گزارش
      (extra_instances) — نمونه دیگر گم نمی‌شود؛ جای‌گذاری با طراح است.
    - گروه تک‌نمونه‌ای بدون مازاد → همان شکل v1 (anchor روی قطعه) تا
      ویرایشگر فعلی و اسناد موجود بدون تغییر بمانند.
    """
    panels = [pn for pn in an['panels'] if pn.role != 'alt']
    W, H, D, T = an['W'], an['H'], an['D'], an['T']
    sha256_map = sha256_map or {}
    bom_row_map = bom_row_map or {}
    panel_map = panel_map if panel_map is not None else {}

    # ── گروه‌بندی پنل‌ها → Part ─────────────────────────────────────
    # گروه = (قطعهٔ BOM، اثر انگشت فایل). فایل‌های هم‌بایتِ یک قطعه
    # هندسهٔ یکسان دارند → یک Part با چند Instance. پنلِ بدون قطعهٔ BOM
    # گروه خودش را می‌گیرد (بدون ادعای اشتراک).
    groups = []
    by_key = {}
    for pn in panels:
        if pn.part is not None and getattr(pn.part, 'pk', None) is not None:
            sha = sha256_map.get(pn.file_id, '') if pn.file_id else ''
            key = ('part', pn.part.pk, sha) if sha else \
                  ('part-file', pn.part.pk, pn.file_id)
        else:
            key = ('loose', pn.file_id or pn.name)
        if key not in by_key:
            by_key[key] = {'panels': [], 'part': pn.part, 'key': key}
            groups.append(by_key[key])
        by_key[key]['panels'].append(pn)

    # ── مازادِ quantity: هر ردیف BOM به تعداد quantity نمونه می‌خواهد ──
    from collections import Counter
    qty_of = Counter()
    for _i, part in an['entries']:
        if getattr(part, 'pk', None) is not None:
            qty_of[part.pk] += 1
    matched_of = Counter()
    for g in groups:
        if g['part'] is not None and getattr(g['part'], 'pk', None) is not None:
            matched_of[g['part'].pk] += len(g['panels'])

    used_ids = set()
    parts_doc, ambiguity, unmatched_files, extra_report = [], [], [], []
    pid_of = {}
    # برای هر گروه: inst_id هر پنل (پس از تصمیم v1/v2)
    inst_id_of = {}          # id(pn) → instance id یا None (تک‌نمونه v1)
    part_of_pn = {}          # id(pn) → pid
    surplus_specs = []        # [(group, surplus_count)]
    for g in groups:
        pns = g['panels']
        first = pns[0]
        pid = _pid_for(first.file_id or first.barcode
                       or first.part_name or first.role, used_ids)
        pid_of[id(first)] = pid
        surplus = 0
        pk = getattr(g['part'], 'pk', None)
        if pk is not None:
            surplus = max(0, qty_of.get(pk, 0) - matched_of.get(pk, 0))
        multi = len(pns) + surplus > 1
        surplus_specs.append((g, surplus))

        status, origin = _part_status(first)
        part_doc = {
            'id': pid,
            'name': first.name,
            'role': first.role,
            # ابعاد از خود فریم r55 (نه ابعاد خام قطعه): پشت‌کار را r55 در
            # شیار برش/سقف می‌کند؛ فریم ملاک بازتولید است
            'size': {'L': float(first.frame.L), 'Wd': float(first.frame.Wd),
                     'T': float(first.frame.t)},
            'holes': _holes_doc(first, status),
            'status': status,
            'origin': origin,
            'barcode': first.barcode,
        }
        if first.file_id:
            part_doc['source'] = {'kind': 'scx', 'file': first.file_id,
                                  'sha256': sha256_map.get(first.file_id, '')}
            if first.matched_by == '':
                unmatched_files.append(first.file_id)
        else:
            part_doc['source'] = {'kind': 'bom'}
        if g['part'] is not None and getattr(g['part'], 'pk', None):
            part_doc['bom_part_id'] = g['part'].pk
            row = bom_row_map.get(g['part'].pk)
            if row is not None:
                part_doc['bom_row_id'] = row
        if first.matched_by in ('family', 'barcode_family'):
            # (P0: 'size' حذف شد — تطبیق ابعادی دیگر وجود ندارد؛ فقط
            #  روابط بارکدی به قطعه می‌چسبند و ابهام خانوادگی گزارش می‌شود)
            part_doc['needs_confirmation'] = True
            if first.matched_by == 'barcode_family':
                # پیشوند/پسوند بارکد — فقط پیشنهاد؛ کاندید = ردیف‌های
                # همان خانوادهٔ بارکد (مأموریت §۶: انتخاب با طراح است)
                cands = _family_candidates(first, an['entries']) or [
                    {'barcode': first.barcode, 'name': 'خانوادهٔ بارکد',
                     'size': f'{first.length:g}×{first.width:g}'}]
            else:
                # خودش ردیف آزاد ندارد؛ کاندید = ردیف‌های هم‌اندازهٔ BOM
                cands = _size_candidates(first, an['entries'])
                cands = [{'barcode': first.barcode, 'name': 'خانوادهٔ بارکد',
                          'size': f'{first.length:g}×{first.width:g}'}] + cands
            ambiguity.append({'part': pid, 'name': first.name,
                              'file': first.file_id,
                              'kind': first.matched_by,
                              'candidates': cands})

        if multi:
            # ── v2: نمونه‌های صریح — لنگر/جهت‌گیری مالِ هر نمونه است
            part_doc['instances'] = []
            for k, pn in enumerate(pns, 1):
                iid = _iid_for(pid, k, used_ids)
                inst_id_of[id(pn)] = iid
                part_doc['instances'].append({
                    'id': iid,
                    'anchor': _anchor_doc(pn, W),
                    'orient': _orient_doc(pn.frame),
                })
            if surplus:
                extra_report.append({
                    'part': pid, 'name': first.name,
                    'barcode': first.barcode,
                    'count': surplus,
                    'note': f'ردیف BOM {qty_of[pk]} نمونه می‌خواهد ولی فقط '
                            f'{len(pns)} فایل تطبیق خورد؛ {surplus} نمونهٔ '
                            'اضافی ساخته می‌شود (جزئیات جای‌گذاری در '
                            'placements) — تا تأیید طراح تولید نمی‌گیرد',
                })
        else:
            part_doc['qty'] = 1
            part_doc['orient'] = _orient_doc(first.frame)
            part_doc['anchor'] = _anchor_doc(first, W)
        for pn in pns:
            part_of_pn[id(pn)] = pid
            pid_of[id(pn)] = pid
        parts_doc.append(part_doc)

    # نمونه‌های مازاد (پس از ساخت همهٔ specها — surplus روی گروه همان قطعه)
    # جای‌گذاری: اگر تحلیل، ردیف پایهٔ آزاد وادارها دارد (free_rows)، نمونهٔ
    # مازادِ طبقه‌دار به‌صورت «پیشنهادی» روی نزدیک‌ترین ردیف آزاد می‌نشیند؛
    # نبود ردیف = loose کنار بدنه. هر دو حالت needs_confirmation دارند —
    # جای‌گذاری از داده قابل اثبات نیست، پیشنهاد است (مأموریت §۶).
    by_pid = {p['id']: p for p in parts_doc}
    free_rows = [dict(r) for r in (an.get('free_rows') or [])]
    for g, surplus in surplus_specs:
        if not surplus:
            continue
        pns = g['panels']
        first = pns[0]
        pid = part_of_pn[id(first)]
        part_doc = by_pid[pid]
        base_y = float(pns[0].frame.pos[1]) if pns[0].frame else None
        n0 = len(part_doc.get('instances') or [])
        for k in range(surplus):
            iid = _iid_for(pid, n0 + k + 1, used_ids)
            anchor = {'kind': 'loose'}
            note = 'بدون جای‌گذاری (loose)'
            if first.role == 'shelf' and free_rows and base_y is not None:
                row = min(free_rows,
                          key=lambda r: abs(r['y'] - base_y)) \
                    if free_rows else None
                if row is not None:
                    anchor = {'kind': 'absolute',
                              'pos': {'x': float(pns[0].frame.pos[0]),
                                      'y': row['y'],
                                      'z': float(pns[0].frame.pos[2])}}
                    note = f"پیشنهاد روی ردیف پایهٔ آزاد y={row['y']:g}"
                    free_rows.remove(row)
            inst_doc = {
                'id': iid,
                'anchor': anchor,
                'status': 'proposed',
                'origin': 'auto',
            }
            # جهت‌گیری = همان قطعهٔ پایه (پنل آرشیو) — لنگر absolute بدون
            # جهت‌گیری در اسکیما خطاست
            if anchor.get('kind') != 'loose':
                inst_doc['orient'] = _orient_doc(pns[0].frame)
            part_doc['instances'].append(inst_doc)
            group_entry = next(e for e in extra_report
                               if e.get('part') == pid and 'count' in e)
            group_entry.setdefault('placements', []).append(
                {'inst': iid, 'note': note})

    for pn in panels:
        panel_map[id(pn)] = (part_of_pn[id(pn)], inst_id_of.get(id(pn)))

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

        def side(pid, pn, idx):
            """سر اتصال با ارجاع نمونه (v2) یا قطعه (v1)."""
            s = {'part': pid, 'hole': f'h{idx + 1}'}
            iid = inst_id_of.get(id(pn))
            if iid is not None:
                s['inst'] = iid
            return s

        # r84 (ایراد ۳ بازبینی): هر دو سوراخِ سمتِ کانال در اتصال می‌مانند —
        # پیچ الیت = کانال + سر روی یک قطعه؛ پیش از این _ja (سر) دور ریخته
        # می‌شد و جابه‌جایی/حذف آن اتصال را در خروجی نمی‌شکست.
        ja = conn.get('_ja')
        a_holes = [f'h{a_idx + 1}'] + ([f'h{ja + 1}'] if ja is not None else [])
        b_holes = [f'h{b_idx + 1}']
        joints_doc.append({
            'id': f'j{len(joints_doc) + 1}',
            'kind': conn.get('kind', 'confirmat'),
            'a': {**side(pid_of[id(pa)], pa, a_idx), 'holes': a_holes},
            'b': {**side(pid_of[id(pb)], pb, b_idx), 'holes': b_holes},
            'coord': {'expr': coord},
            'axis': axis,
            'desc': conn['desc'],
            'status': status,
            'origin': 'auto',
            'confidence': 'high' if conn['status']['ok'] else
                          ('med' if conn['status']['dist_mm'] is not None
                           and conn['status']['dist_mm'] <= 25 else 'low'),
        })

    n_instances = sum(len(p.get('instances') or []) for p in parts_doc)

    # ── بازهٔ پارامترهای بدنه (r88 — بازتولید مشکل کاربر) ─────────────
    # پیش از این min=100/max=8000 هاردکد بود؛ کمد واقعی در W=100 حل
    # نمی‌شود (سوراخ بیرون بدنه) و گرهٔ مرزی r87 تأیید را می‌بست — کاربر
    # واقعی با پیام «تأیید ممکن نیست» بی‌راهنما رها می‌شد. بازهٔ ایمن از
    # نیازهای خود سند: برای هر بعد بدنه، بیشینهٔ مختصات سوراخ/ابعاد قطعه
    # در راستای همان بعد + حاشیه، ملاک «کمینه» است؛ بیشینه = مقدار فعلی
    # ×۲ (سقف معقول سفارش)؛ اگر سند کوچک‌تر از آن شد، همین مقدار فعلی.
    def _safe_ranges(W, H, D):
        import math as _m

        def rng(cur, need):
            # need = بیشینهٔ نیازِ قطعه/سوراخ در این بعد (یا None)
            lo = None
            try:
                cur = float(cur)
            except (TypeError, ValueError):
                return (100, 8000)
            if need is not None and need > 0:
                # نیاز واقعی + ۴۰٪ حاشیه؛ هرگز کمتر از نصف اندازهٔ فعلی
                lo = max(need * 1.4, cur * 0.5)
                lo = _m.ceil(lo / 10.0) * 10      # رُند به ده
                lo = min(lo, cur)                 # از اندازهٔ فعلی بیشتر نه
            if not lo or lo <= 0:
                lo = max(100.0, _m.ceil(cur * 0.6 / 10.0) * 10)
            # بیشینه: حداقل دو برابر فعلی + سرِ کافی برای سفارش‌های
            # بزرگ‌تر (تست §۱۲: W=۶۵۰ روی بدنهٔ ۶۰۰ باید آزاد باشد)؛
            # سقف مطلق ۸۰۰۰ همیشه رعایت شود (عادت کارگاه)
            hi = _m.ceil(max(cur * 2.0, cur + 600.0) / 10.0) * 10
            hi = min(hi, 8000)
            hi = max(hi, lo + 100)                # همیشه بازهٔ معتبر
            return (int(lo), int(hi))
        needs = {'W': None, 'H': None, 'D': None}
        for p in parts_doc:
            sz = p.get('size') or {}
            orient = p.get('orient') or {}
            u = orient.get('u') or [0, 0, 0]
            v = orient.get('v') or [0, 0, 0]
            # نگاشت ابعاد محلی → محور جهانی: L در راستای u، Wd در راستای v
            # (فریم‌های کارگاه ممکن است ترانه باشند — مثل خودِ نقشه)
            def _dim_axis(uv):
                return max(range(3), key=lambda i: abs(uv[i])) if any(uv) else None
            L_ax, Wd_ax = _dim_axis(u), _dim_axis(v)
            # نیازِ هر بعد بدنه = بیشینهٔ «مختصات سوراخ/بُعدِ قطعه» که در
            # راستای همان محور جهانی است؛ سوراخ خامِ بالا (شبیه ۱۷۸۵ روی
            # وادار Wd=H) نیاز H را بالا می‌برد تا در کمینهٔ بازه بیرون نزند
            for h in (p.get('holes') or []):
                for fld, ax in (('x', L_ax), ('y', Wd_ax)):
                    if ax is None:
                        continue
                    val = h.get(fld)
                    try:
                        val = float(val)
                    except (TypeError, ValueError):
                        continue
                    key = ('W', 'H', 'D')[ax]
                    needs[key] = max(needs[key] or 0, val)
            for fld, ax in (('L', L_ax), ('Wd', Wd_ax)):
                if ax is None:
                    continue
                val = sz.get(fld)
                try:
                    val = float(val)
                except (TypeError, ValueError):
                    continue
                key = ('W', 'H', 'D')[ax]
                needs[key] = max(needs[key] or 0, val)
        return {'W': rng(W, needs['W']), 'H': rng(H, needs['H']),
                'D': rng(D, needs['D'])}

    r = _safe_ranges(W, H, D)
    report = {
        'source': 'bootstrap',
        'bounds': {'w': W, 'h': H, 'd': D, 't': T},
        'param_ranges': r,
        'n_parts': len(parts_doc),
        'n_instances': len(panels) + sum(s for _g, s in surplus_specs),
        'n_explicit_instances': n_instances,
        'n_approved_parts': sum(1 for p in parts_doc if p['status'] == 'approved'),
        'n_joints': len(joints_doc),
        'n_approved_joints': sum(1 for j in joints_doc if j['status'] == 'approved'),
        'ambiguity': ambiguity,
        'extra_instances': extra_report,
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
            {'key': 'W', 'label': 'پهنا', 'expr': float(W),
             'min': r['W'][0], 'max': r['W'][1], 'body': 'W'},
            {'key': 'H', 'label': 'ارتفاع', 'expr': float(H),
             'min': r['H'][0], 'max': r['H'][1], 'body': 'H'},
            {'key': 'D', 'label': 'عمق', 'expr': float(D),
             'min': r['D'][0], 'max': r['D'][1], 'body': 'D'},
            {'key': 'thick', 'label': 'ضخامت ورق', 'expr': float(T),
             'min': 6, 'max': 30},
        ],
        'parts': parts_doc,
        'joints': joints_doc,
        'constraints': [],
        'meta': {'bootstrap': report},
    }
    return doc, report


# ── تعمیر بازهٔ پارامترهای بدنه در اسناد موجود (r90 — «باز هم انتشار
# پیدا نمی‌کند») ────────────────────────────────────────────────────────
# اصلاح r88 بازهٔ ایمن را فقط برای بوت‌استرپ‌های «تازه» ساخت؛ پیش‌نویس‌های
# قدیمی (مثل نسخهٔ ۴۵ کاربر با min=100/max=8000) همچنان در گرهٔ مرزی r87
# گیر می‌کنند — کمد واقعی در W=100 حل نمی‌شود. این تابع همان منطق
# _safe_ranges را برای سند موجود اجرا می‌کند: کمینهٔ هر بعدِ بدنه را تا
# «نیازِ واقعی سند» بالا می‌برد (سوراخ/بُعد قطعه در همان راستا) و بیشینه
# را فقط در صورت بی‌اعتباری باز می‌کند. بازه هیچ‌وقت تنگ‌تر نمی‌شود —
# تصمیم طراح برای دامنهٔ کوچکتر محترم است؛ فقط دامنهٔ ناممکن اصلاح می‌شود.
def repair_body_param_ranges(doc):
    """بازهٔ پارامترهای W/H/D سند موجود → (سندِ تعمیرشده، فهرست تغییرات).

    خروجی (None, []) یعنی چیزی برای تعمیر نیست (بازه‌ها از قبل سالم‌اند).
    تغییری روی ورودی اعمال نمی‌شود — یک کپی تازه برگردانده می‌شود."""
    import copy
    import math as _m

    parts = doc.get('parts') or []
    if not parts:
        return None, []
    # نیاز هر بعدِ بدنه از خود سند: جهت‌گیری یا سطح قطعه (v1) یا نمونه‌ها
    # (v2) + سوراخ‌های خام همان سطح. سوراخ‌های نمونه (extra_holes) هم
    # محلی‌اند و همین‌جا دیده می‌شوند. قطعهٔ side-anchored بدون orient
    # صریح، همان جهت‌گیری پیش‌فرض solve را دارد (_SIDE_ORIENT). قطعهٔ
    # loose بیرون بدنه می‌نشیند (loose_cursor) — در نیازِ ابعاد حساب نیست.
    def _orients_of(p):
        kind = (p.get('anchor') or {}).get('kind')
        if kind == 'loose' and not p.get('instances'):
            return []
        if p.get('instances'):
            out = [it.get('orient') for it in p['instances'] if it.get('orient')]
        else:
            out = [p.get('orient')] if p.get('orient') else []
        if out:
            return out
        if kind == 'side':
            from .solve import _SIDE_ORIENT
            o = _SIDE_ORIENT.get((p.get('anchor') or {}).get('side'))
            return [o] if o else []
        return []

    def _dim_axis(uv):
        return max(range(3), key=lambda i: abs(uv[i])) if any(uv) else None

    needs = {'W': None, 'H': None, 'D': None}
    for p in parts:
        holes = list(p.get('holes') or [])
        for it in p.get('instances') or []:
            holes += list(it.get('extra_holes') or [])
        for orient in _orients_of(p):
            u = orient.get('u') or [0, 0, 0]
            v = orient.get('v') or [0, 0, 0]
            L_ax, Wd_ax = _dim_axis(u), _dim_axis(v)
            for h in holes:
                for fld, ax in (('x', L_ax), ('y', Wd_ax)):
                    if ax is None:
                        continue
                    try:
                        val = float(h.get(fld))
                    except (TypeError, ValueError):
                        continue
                    key = ('W', 'H', 'D')[ax]
                    needs[key] = max(needs[key] or 0, val)
            sz = p.get('size') or {}
            for fld, ax in (('L', L_ax), ('Wd', Wd_ax)):
                if ax is None:
                    continue
                try:
                    val = float(sz.get(fld))
                except (TypeError, ValueError):
                    continue
                key = ('W', 'H', 'D')[ax]
                needs[key] = max(needs[key] or 0, val)

    changes = []
    new_doc = copy.deepcopy(doc)
    for prm in new_doc.get('params') or []:
        body = prm.get('body')
        if not body or body not in needs:
            continue
        try:
            cur = float(prm.get('expr'))
            cur_min = float(prm.get('min'))
            cur_max = float(prm.get('max'))
        except (TypeError, ValueError):
            continue                     # عبارتی/غیرعددی — دست نمی‌زنیم
        need = needs.get(body)
        # همان فرمول r88: نیاز واقعی + ۴۰٪ حاشیه، نه بیشتر از اندازهٔ فعلی
        lo = None
        if need is not None and need > 0:
            lo = max(need * 1.4, cur * 0.5)
            lo = _m.ceil(lo / 10.0) * 10
            lo = min(lo, cur)
        if not lo or lo <= 0:
            lo = max(100.0, _m.ceil(cur * 0.6 / 10.0) * 10)
        hi = _m.ceil(max(cur * 2.0, cur + 600.0) / 10.0) * 10
        hi = min(hi, 8000)
        # فقط «باز کردن» دامنهٔ ناممکن: کمینه را بالا می‌بریم اگر سند در
        # کمینهٔ فعلی حل نمی‌شود؛ بیشینه فقط اگر از اندازهٔ فعلی کوچکتر
        # است (دامنهٔ بی‌معنا) باز می‌شود. بازهٔ سالم طراح دست‌نخورده می‌ماند.
        new_min = int(max(cur_min, lo)) if cur_min < lo else cur_min
        new_max = int(max(cur_max, max(hi, new_min + 100))) \
            if cur_max < cur else max(cur_max, new_min + 100)
        if (new_min, new_max) != (cur_min, cur_max):
            changes.append({
                'param': prm.get('key'), 'body': body,
                'was': [cur_min, cur_max], 'now': [new_min, new_max],
                'need': round(need, 1) if need else None,
            })
            prm['min'] = new_min
            prm['max'] = new_max
    if not changes:
        return None, []
    return new_doc, changes
