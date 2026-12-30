# -*- coding: utf-8 -*-
"""تعیین مالکیت فایل‌های آرشیو سوراخ‌کاری نسبت به یک محصول (P0 — اختلاط).

قاعدهٔ مرکزی مأموریت: «هیچ قطعه، فایل سوراخ‌کاری، نمونه یا اتصالی متعلق
به محصول دیگر نباید وارد هندسهٔ محصول جاری شود.»

پیش از هر تحلیل هندسی، تعلق هر فایل scx آرشیو به «این» محصول تعیین
می‌شود. فقط روابط «بارکدی/مانیفستی» مالکیت را اثبات می‌کنند؛ تشابه
ابعادی هرگز مالکیت نیست — فقط کاندید تولید می‌کند (Ambiguous) و تصمیم
با طراح است.

روش‌های معتبر مالکیت (به ترتیب اولویت):
  ۱. manifest          اعلان صریح طراح (Product.archive_manifest)
  ۲. barcode           file_id == Part.f3 ردیف BOM همین محصول
  ۳. barcode_version   نسخهٔ معتبر (پیشوند f3 + توکن نسخه، یا پسوند f3)
                        از بارکد مجاز همین محصول — مثل L.NEW/R.NEW
  ۴. (ابعادی)          فقط کاندید → Ambiguous؛ هرگز Included نمی‌شود

سه وضعیت فایل:
  included     مجاز — وارد تحلیل هندسی می‌شود
  ambiguous    مبهم — کاندید ابعادی هست ولی مالکیت ثابت نیست؛ وارد
               هندسه نمی‌شود تا طراح با مانیفست تعیین تکلیف کند
  out_of_scope خارج از محدوده — هیچ رابطهٔ معتبری با BOM این محصول
               ندارد (اگر بارکدش دقیقاً به محصول دیگری تعلق داشته
               باشد، نام آن محصول در دلیل می‌آید — شواهد بارکدی، نه
               پیشوند نام فایل)

فایل خراب (XML نامعتبر) = corrupt؛ گزارش می‌شود و وارد هیچ مسیری
نمی‌شود.

Fail Closed: هر فایلی که مالکیتش ثابت نباشد از هندسه بیرون می‌ماند —
«بهتر است یک فایل مبهم وارد نقشه نشود تا فایل محصول دیگر به اشتباه
وارد هندسه و سپس تولید شود.»
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from pathlib import Path

# توکن‌های مجاز پسوند نسخه: رقم‌ها و نشان‌های چپ/راست/جدید/قدیمی —
# «32.60.200.2000.0x600.0.2.L.NEW» → پسوند «2.L.NEW» = توکن‌های مجاز.
# پسوندِ دلخواه (هر متن دیگری) نسخه محسوب نمی‌شود.
_VERSION_TOKEN_RE = re.compile(r'^(\d+|L|R|NEW|OLD)$', re.IGNORECASE)

# تلورانس کاندید ابعادی — همان تطبیق ابعادی قبلی (±۱میلی‌متر)؛
# فقط برای «گزارش کاندید»، نه مالکیت.
SIZE_TOL_MM = 1.0


@dataclass
class FileOwnership:
    """گزارش مالکیت یک فایل آرشیو نسبت به محصول جاری."""
    file_id: str
    status: str = 'out_of_scope'   # included | ambiguous | out_of_scope |
                                   # corrupt
    method: str = ''       # manifest | barcode | barcode_version |
                           # dimension_candidates | unrelated | corrupt
    reason: str = ''       # دلیل فارسی برای نمایش به طراح
    barcode: str = ''      # بارکد مالک (در صورت وجود)
    part_id: int | None = None      # Part.pk (فقط manifest/barcode)
    bom_row_id: int | None = None   # ProductBOM.pk
    candidates: list = field(default_factory=list)   # کاندیدهای ابعادی
    foreign_products: list = field(default_factory=list)  # صاحبان بارکد
    sha256: str = ''
    length: float = 0.0
    width: float = 0.0

    def as_dict(self) -> dict:
        return {
            'file': self.file_id, 'status': self.status,
            'method': self.method, 'reason': self.reason,
            'barcode': self.barcode, 'part_id': self.part_id,
            'bom_row_id': self.bom_row_id, 'candidates': self.candidates,
            'foreign_products': self.foreign_products,
            'sha256': self.sha256,
            'size': (f'{self.length:g}×{self.width:g}'
                     if self.length and self.width else ''),
        }


def is_valid_version_of(file_id: str, barcode: str) -> bool:
    """فایل، نسخهٔ معتبر بارکد است؟

    دو قرارداد کارگاه (هر دو «بارکدی»اند و مالکیت را اثبات می‌کنند؛
    تشابه ابعاد در کار نیست):
      پیشوند: file_id == barcode + '.' + توکن‌ها (مثل …0.2.L.NEW)
      پسوند:  barcode.endswith(file_id) (نام کوتاه‌شدهٔ همان فایل)
    توکن‌ها فقط رقم / L / R / NEW / OLD هستند — پسوند دلخواه ممنوع."""
    file_id = (file_id or '').strip()
    barcode = (barcode or '').strip()
    if not file_id or not barcode or file_id == barcode:
        return False
    if file_id.startswith(barcode + '.'):
        tail = file_id[len(barcode) + 1:]
        if tail and all(_VERSION_TOKEN_RE.match(t) for t in tail.split('.')):
            return True
    return barcode.endswith(file_id)


def _manifest_entries(product) -> dict:
    """اعلان صریح طراح: {'files': {file_id: {'part_id'|'barcode', 'note'}}}."""
    man = getattr(product, 'archive_manifest', None)
    if not isinstance(man, dict):
        return {}
    files = man.get('files')
    return files if isinstance(files, dict) else {}


def resolve_product_archive_files(product, panels=(), files=()) -> dict:
    """طبقه‌بندی همهٔ فایل‌های آرشیو نسبت به «این» محصول (§۵ مأموریت).

    panels: پنل‌های تجزیه‌شده (ArcPanel) — برای کاندید ابعادی؛
    files:  مسیرهای فایل — برای SHA256 و کشف فایل خراب.
    حداقل یکی باید داده شود؛ فقط files → تجزیهٔ سبک داخلی.

    خروجی:
      files:       [FileOwnership.as_dict()] — گزارش per-file کامل
      allowed:    {file_id} وضعیت included — تنها مجموعهٔ مجاز ورود به
                   مراحل هندسی (detect_roles/_body_dims/_build_frames/
                   build_connections)
      ambiguous / out_of_scope / corrupt: فهرست گزارش
      summary:     شمارش‌ها (کل، included، barcode، نسخه‌ها، مانیفستی،
                   ambiguous، out_of_scope، corrupt)
      barcodes:    بارکدهای مجاز (f3 ردیف‌های BOM این محصول)
      parts_without_file: ردیف‌های BOM قطعیِ بدون فایل مالک (گزارش)
    """
    from .models import Part, ProductBOM

    # بارکدهای مجاز این محصول: f3 ردیف‌های BOM خودش
    rows = list(ProductBOM.objects.filter(product=product)
                .select_related('part'))
    by_barcode: dict[str, list] = {}
    for pb in rows:
        f3 = (getattr(pb.part, 'f3', '') or '').strip()
        if f3:
            by_barcode.setdefault(f3, []).append(pb)
    allowed_barcodes = set(by_barcode)

    # فایل‌های ورودی: از پنل‌ها و/یا مسیرها
    panel_by_id = {pn.file_id: pn for pn in panels}
    sha_by_fid = {}
    if files:
        from .drill_archive import parse_scx
        import xml.etree.ElementTree as ET
        for path in files:
            path = Path(path)
            sha_by_fid[path.stem] = file_sha256(path)
            if path.stem in panel_by_id:
                continue
            try:
                panel_by_id[path.stem] = parse_scx(path)
            except (ValueError, ET.ParseError, OSError):
                panel_by_id[path.stem] = None   # خراب — گزارش می‌شود

    # مالکیت بارکدی «منحصراً محصولات دیگر» — برای دلیلِ گزارش (شواهدی)
    # قطعهٔ مشترک واقعی (همان Part در BOM این محصول هم هست) خارجی نیست.
    own_part_ids = {pb.part_id for pb in rows}
    foreign: dict[str, set] = {}
    for pb in (ProductBOM.objects
               .exclude(part_id__in=own_part_ids)
               .exclude(part__f3='')
               .select_related('product', 'part')):
        f3 = (getattr(pb.part, 'f3', '') or '').strip()
        if f3 and f3 not in allowed_barcodes:
            foreign.setdefault(f3, set()).add(pb.product.name)

    manifest = _manifest_entries(product)

    out: list[FileOwnership] = []
    allowed: set[str] = set()
    for fid in sorted(panel_by_id):
        pn = panel_by_id[fid]
        if pn is None:
            out.append(FileOwnership(
                file_id=fid, status='corrupt', method='corrupt',
                sha256=sha_by_fid.get(fid, ''),
                reason='فایل scx قابل تجزیه نیست (XML خراب)'))
            continue
        fo = _classify(fid, pn, product, rows, by_barcode,
                       allowed_barcodes, manifest, foreign)
        fo.sha256 = sha_by_fid.get(fid, '')
        out.append(fo)
        if fo.status == 'included':
            allowed.add(fid)

    summary = {
        'total': len(out),
        'included': sum(1 for f in out if f.status == 'included'),
        'barcode': sum(1 for f in out if f.method == 'barcode'),
        'barcode_version': sum(1 for f in out
                               if f.method == 'barcode_version'),
        'manifest': sum(1 for f in out if f.method == 'manifest'),
        'ambiguous': sum(1 for f in out if f.status == 'ambiguous'),
        'out_of_scope': sum(1 for f in out
                            if f.status == 'out_of_scope'),
        'corrupt': sum(1 for f in out if f.status == 'corrupt'),
    }
    # ردیف‌های BOM قطعی (بارکددار) که هیچ فایل مالکی ندارند
    matched_barcodes = {f.barcode for f in out if f.status == 'included'
                        and f.barcode}
    parts_without_file = []
    for pb in rows:
        f3 = (getattr(pb.part, 'f3', '') or '').strip()
        if f3 and f3 not in matched_barcodes:
            parts_without_file.append(
                {'part_id': pb.part_id, 'bom_row_id': pb.pk,
                 'barcode': f3,
                 'name': (getattr(pb.part, 'f2', '')
                          or pb.part.name or '').strip()})
    return {
        'files': [f.as_dict() for f in out],
        'allowed': allowed,
        'ambiguous': [f.as_dict() for f in out
                      if f.status == 'ambiguous'],
        'out_of_scope': [f.as_dict() for f in out
                         if f.status == 'out_of_scope'],
        'corrupt': [f.as_dict() for f in out if f.status == 'corrupt'],
        'summary': summary,
        'barcodes': allowed_barcodes,
        'parts_without_file': parts_without_file,
    }


def _classify(fid, pn, product, rows, by_barcode, allowed_barcodes,
              manifest, foreign) -> FileOwnership:
    """طبقه‌بندی یک فایل سالم — به ترتیب اولویت روش‌های مالکیت."""
    from .drill_archive import _part_dims

    fo = FileOwnership(file_id=fid, length=pn.length, width=pn.width)

    # ۱) manifest — اعلان صریح طراح
    entry = manifest.get(fid)
    if isinstance(entry, dict):
        pb = None
        if entry.get('part_id'):
            pb = next((r for r in rows if r.part_id == entry['part_id']),
                      None)
        elif entry.get('barcode'):
            pbs = by_barcode.get(str(entry['barcode']).strip()) or []
            pb = pbs[0] if pbs else None
        if pb is not None:
            fo.status, fo.method = 'included', 'manifest'
            fo.barcode = (getattr(pb.part, 'f3', '') or '').strip()
            fo.part_id, fo.bom_row_id = pb.part_id, pb.pk
            fo.reason = ('اعلان صریح طراح (مانیفست آرشیو) — '
                         + (str(entry.get('note') or '').strip()
                            or 'بدون یادداشت'))
            return fo

    # ۲) بارکد دقیق ردیف BOM همین محصول
    pbs = by_barcode.get(fid)
    if pbs:
        pb = pbs[0]
        fo.status, fo.method = 'included', 'barcode'
        fo.barcode = fid
        fo.part_id, fo.bom_row_id = pb.part_id, pb.pk
        fo.reason = 'بارکد دقیق ردیف BOM این محصول'
        return fo

    # بارکد دقیقِ محصول دیگر؟ (دلیلِ شواهدی برای گزارش — نه ملاک نام)
    fp = sorted(foreign.get(fid) or [])
    if fp:
        fo.status, fo.method = 'out_of_scope', 'unrelated'
        fo.barcode = fid
        fo.foreign_products = fp
        fo.reason = ('بارکد این فایل به محصول دیگر تعلق دارد: '
                    + '، '.join(fp))
        return fo

    # ۳) نسخهٔ معتبر بارکد مجاز این محصول
    for bc in sorted(allowed_barcodes):
        if is_valid_version_of(fid, bc):
            fo.status, fo.method = 'included', 'barcode_version'
            fo.barcode = bc
            fo.reason = f'نسخهٔ معتبر بارکد «{bc}» این محصول'
            return fo

    # ۴) کاندید ابعادی — هرگز مالکیت نیست؛ فقط ابهام گزارش می‌شود
    candidates = []
    for pb in rows:
        L, W = _part_dims(pb.part)
        if not L or not W:
            continue
        if ((abs(L - pn.length) <= SIZE_TOL_MM
                and abs(W - pn.width) <= SIZE_TOL_MM)
                or (abs(L - pn.width) <= SIZE_TOL_MM
                    and abs(W - pn.length) <= SIZE_TOL_MM)):
            bc = (getattr(pb.part, 'f3', '') or '').strip()
            name = (getattr(pb.part, 'f2', '')
                    or pb.part.name or '').strip()
            candidates.append({'barcode': bc, 'name': name,
                               'bom_row_id': pb.pk,
                               'part_id': pb.part_id,
                               'size': f'{L:g}×{W:g}'})
    if candidates:
        fo.status = 'ambiguous'
        fo.method = 'dimension_candidates'
        fo.candidates = candidates
        fo.reason = ('هم‌اندازهٔ ردیف(های) BOM این محصول است ولی هیچ رابطهٔ '
                     'بارکدی/مانیفستی ندارد — تصمیم با طراح است '
                     '(با مانیفست آرشیو تعیین تکلیف کنید)')
        return fo

    fo.status, fo.method = 'out_of_scope', 'unrelated'
    fo.reason = ('هیچ رابطهٔ بارکدی یا مانیفستی با BOM این محصول ندارد و '
                 'هم‌اندازهٔ هیچ ردیفی هم نیست')
    return fo


def file_sha256(path) -> str:
    try:
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()
    except OSError:
        return ''


# ── گرهٔ اعتبارسنجی مالکیت (§۱۱ — مسدودکننده، نه هشدار) ────────────────

def ownership_errors(product, doc) -> list:
    """خطاهای مالکیت سند نقشه نسبت به محصول — خالی یعنی سالم.

    سند فقط وقتی قابل تأیید/انتشار/تولید است که هیچ قطعه‌اش به فایل
    خارج از مجموعهٔ مجاز این محصول ارجاع ندهد و بارکد هیچ قطعه‌اش
    متعلق به BOM محصول دیگری (به‌طور انحصاری) نباشد.

    آرشیو خالی/غایب: اگر DR_SOURCE_DIR هیچ فایلی ندارد، شواهدی برای
    قضاوت مالکیت نیست — گره فعال نمی‌شود (سند‌های دست‌ساز طراح و
    مسیرهای بدون آرشیو بی‌دردسر می‌مانند). به‌محض وجود فایل، گره کامل
    فعال است.

    خروجی: [{'where', 'message'}] — همان ساختار خطاهای دیگر گره."""
    from .models import ProductBOM
    from .drill_archive import list_scx
    if not isinstance(doc, dict):
        return []
    own = resolve_product_archive_files(product, files=list_scx())
    if not own['files']:
        return []            # آرشیو خالی — شاهدی برای مالکیت نیست
    allowed = own['allowed']
    errors = []
    for p in doc.get('parts') or []:
        pid = p.get('id') or ''
        src = p.get('source') or {}
        f = (src.get('file') or '').strip()
        where = f'parts[{pid}]'
        if f and f not in allowed:
            reason = _reason_of(own, f)
            errors.append({'where': where, 'message': (
                f'قطعه «{p.get("name") or pid}» به فایل «{f}» ارجاع '
                f'دارد که در مجموعهٔ مجاز این محصول نیست — {reason}؛ '
                'مالکیت فایل را با مانیفست آرشیو تعیین تکلیف کنید '
                'یا قطعه را از نقشه حذف کنید')})
    if errors:
        return errors
    # بارکد خارج از BOM این محصول — مقایسه روی «رشتهٔ f3» انجام می‌شود،
    # نه pk قطعه: دو محصول می‌توانند کاتالوگ هم‌نام داشته باشند (ردیف‌های
    # مستقل با f3 یکسان). فقط وقتی خطاست که بارکد به‌راستی متعلق به BOM
    # «محصول دیگری» باشد (شواهد قطعی)؛ بارکدی که در هیچ BOM نیست = سند
    # دست‌ساز طراح (بارکد آزاد) — مالکیتِ هیچ محصولی را نقض نمی‌کند.
    allowed_barcodes = own['barcodes']
    for p in doc.get('parts') or []:
        pid = p.get('id') or ''
        bc = (p.get('barcode') or '').strip()
        if not bc or bc in allowed_barcodes:
            continue
        other = (ProductBOM.objects
                 .filter(part__f3=bc).exclude(product=product)
                 .select_related('product').first())
        if other is None:
            continue          # بارکد متعلق به هیچ محصول دیگری نیست
        errors.append({'where': f'parts[{pid}]', 'message': (
            f'بارکد «{bc}» قطعهٔ «{p.get("name") or pid}» در BOM این '
            f'محصول نیست و به محصول «{other.product.name}» تعلق دارد — '
            'قطعهٔ محصول دیگر قابل تأیید نیست')})
    return errors


def _reason_of(own: dict, file_id: str) -> str:
    for f in own['files']:
        if f['file'] == file_id:
            return f['reason']
    return 'فایل در آرشیو سوراخ‌کاری نیست'
