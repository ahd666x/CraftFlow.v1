"""r43 — ایمپورت فایل برش (CUT): ساخت مستقیم قطعات محصول از فایل اره.

قرارداد نام‌گذاری با خروجی r42 و ایمپورت موجود یکی است:
**نام فایل = نام متریال** (مثلا melamin.CUT ← متریال melamin). یک یا چند
فایل .CUT (یا بستهٔ ZIP حاوی آن‌ها) هنگام ثبت/ویرایش محصول آپلود می‌شود
و قطعات همان‌جا ساخته می‌شوند — بدون واسطهٔ دستی.

نگاشت فیلدهای Shape (هم‌خوان با import_products و FieldLabels نمونهٔ
کارگاه):
    X/Y → طول/عرض، Count → تعداد در BOM، Turn → چرخش مجاز،
    F2 → نام فنی قطعه، F3 → بارکد، F4/F5/F26/F18 → نوارهای لبه،
    F19 → مسیر تولید. Order در خروجی خودمان (r42) «نام قطعه» است و در
    نمونهٔ کارگاه «نام محصول»؛ برای همین نام نمایشی قطعه از Order و در
    نبودش از F2 خوانده می‌شود و pname همیشه نام محصول جاری است.
    دستهٔ قطعه از دستهٔ خود محصول می‌آید؛ Grain فایل خوانده نمی‌شود.
"""
import io
import os
import re
import zipfile
import xml.etree.ElementTree as ET
from decimal import Decimal, InvalidOperation

# محدودیت‌های فیلدهای مدل Part/Material (CharField) — دادهٔ طولانی ورکشاپ
# نباید باعث ۵۰۰ شود؛ بریده می‌شود.
_SHORT = 100
_ROUTING = 255
# ضخامت پیش‌فرض متریال تازه — همان قرارداد import_products
DEFAULT_THICKNESS = Decimal('16')
_MAX_THICKNESS = Decimal('9999.9')


class CutImportError(Exception):
    """خطای قابل‌نمایش به کاربر — پیام فارسی، بدون نیاز به traceback."""


def _localname(tag):
    """«{ns}Data» یا «Data» → «Data» — فایل‌های ورکشاپ گاهی بدون namespace‌اند."""
    return tag.rsplit('}', 1)[-1] if isinstance(tag, str) else ''


def _children(element, name):
    return [child for child in element if _localname(child.tag) == name]


def _decimal(value):
    try:
        return Decimal(str(value).strip())
    except (InvalidOperation, ValueError, TypeError, AttributeError):
        return None


def _truncate(value, limit):
    return (str(value or '').strip())[:limit]


def _cut_stem(filename):
    """«melamin.CUT» → «melamin» — نام متریال از نام فایل."""
    base = os.path.basename(filename or '')
    if '.' in base:
        base = base.rsplit('.', 1)[0]
    return base.strip()


_THICK_NAME_RE = re.compile(r'^\s*(\d+(?:\.\d+)?)\s*(?:mm|میل|میلی)?\b', re.IGNORECASE)


def _thickness_from_name(name):
    """ضخامتِ کدشده در نام متریال («3mm»، «16 mm»، «18میل») → Decimal یا None.

    فایل‌های CUT کارگاه Ply را برای همهٔ متریال‌ها ۱۰ می‌نویسند، پس برای
    متریال نازک (پشت‌کار ۳میل) فقط نام فایل ضخامت واقعی را می‌گوید."""
    m = _THICK_NAME_RE.match(name or '')
    if not m:
        return None
    try:
        v = Decimal(m.group(1))
    except InvalidOperation:
        return None
    return v if 0 < v <= _MAX_THICKNESS else None


def parse_cutlist(filename, payload):
    """پارس یک فایل .CUT (بایت‌های XML AutoCUT؛ utf-16 یا utf-8).

    خروجی: دیکشنریِ {material_name, thickness, shapes:[…]} یا
    CutImportError با پیام فارسی.
    """
    try:
        root = ET.fromstring(payload)
    except (ET.ParseError, ValueError):
        raise CutImportError(
            f'فایل «{filename}» فایل برش معتبری نیست (XML قابل خواندن نیست).'
        )

    # Shapeهای فقط Objective خوانده می‌شوند — Shapeهای Condition/Solutionsِ
    # «برنامهٔ برشِ» کامل اره نادیده گرفته می‌شوند تا ورق‌ها قطعه حساب نشوند.
    datas = [el for el in root.iter() if _localname(el.tag) == 'Data']
    if not datas:
        raise CutImportError(f'فایل «{filename}» هیچ متریالی (Data) ندارد.')

    stem = _cut_stem(filename)
    results = []
    for index, data in enumerate(datas, start=1):
        if len(datas) == 1 and stem:
            material_name = stem
        else:
            material_name = (
                _truncate(data.attrib.get('Type'), _SHORT)
                or (stem if len(datas) == 1 else f'متریال {index}')
            )
        if not material_name:
            raise CutImportError(f'نام متریال فایل «{filename}» معلوم نیست.')

        ply = _decimal(data.attrib.get('Ply'))
        if data.attrib.get('Ply') and ply is None:
            raise CutImportError(
                f'ضخامت متریال «{material_name}» در فایل «{filename}» عدد معتبر نیست.'
            )
        if ply is not None and not (Decimal('0') < ply <= _MAX_THICKNESS):
            raise CutImportError(
                f'ضخامت متریال «{material_name}» در فایل «{filename}» خارج از بازهٔ مجاز است.'
            )

        shapes = []
        for objective in _children(data, 'Objective'):
            for shape in _children(objective, 'Shape'):
                order = _truncate(shape.attrib.get('Order'), _SHORT)
                f2 = _truncate(shape.attrib.get('F2'), _SHORT)
                length = _decimal(shape.attrib.get('X'))
                width = _decimal(shape.attrib.get('Y'))
                label = order or f2 or 'بی‌نام'
                if length is None or width is None or length <= 0 or width <= 0:
                    raise CutImportError(
                        f'در فایل «{filename}» قطعهٔ «{label}» طول/عرض (X/Y) معتبر ندارد.'
                    )
                try:
                    count = int(Decimal(str(shape.attrib.get('Count', '1') or '1')))
                except (InvalidOperation, ValueError, TypeError):
                    count = 1
                shapes.append({
                    'name': order or f2 or '',
                    'f2': f2,
                    'f3': _truncate(shape.attrib.get('F3'), _SHORT),
                    'length': length.quantize(Decimal('0.1')),
                    'width': width.quantize(Decimal('0.1')),
                    'turn': (shape.attrib.get('Turn') or 'true').strip().lower() != 'false',
                    'grain': _truncate(shape.attrib.get('Grain'), _SHORT),
                    'f4': _truncate(shape.attrib.get('F4'), _SHORT),
                    'f5': _truncate(shape.attrib.get('F5'), _SHORT),
                    'f26': _truncate(shape.attrib.get('F26'), _SHORT),
                    'f18': _truncate(shape.attrib.get('F18'), _SHORT),
                    'routing': _truncate(shape.attrib.get('F19'), _ROUTING),
                    'count': max(1, count),
                })
        if shapes:
            results.append({
                'material_name': material_name,
                'thickness': ply,
                'shapes': shapes,
            })

    if not results:
        raise CutImportError(f'فایل «{filename}» هیچ قطعه‌ای (Objective/Shape) ندارد.')
    return results


def collect_cut_uploads(request):
    """فایل‌های «cut_files» فرم محصول را می‌خواند.

    .CUT تکی یا بستهٔ ZIP از چند فایل .CUT. خروجی:
    (cutlists, errors) — cutlists فهرستِ تختِ نتایج پارس، errors پیام‌های
    فارسی برای add_error. خطای یک فایل بقیه را نمی‌سوزاند.
    """
    cutlists, errors = [], []
    for upload in request.FILES.getlist('cut_files'):
        name = upload.name or ''
        try:
            if name.lower().endswith('.zip'):
                with zipfile.ZipFile(io.BytesIO(upload.read())) as archive:
                    found = False
                    for entry in archive.namelist():
                        if entry.endswith('/') or not entry.lower().endswith('.cut'):
                            continue
                        found = True
                        cutlists.extend(parse_cutlist(
                            os.path.basename(entry), archive.read(entry),
                        ))
                    if not found:
                        errors.append(f'در بستهٔ ZIP «{name}» هیچ فایل CUT پیدا نشد.')
            elif name.lower().endswith('.cut'):
                cutlists.extend(parse_cutlist(name, upload.read()))
            else:
                errors.append(
                    f'فرمت فایل «{name}» پشتیبانی نمی‌شود؛ فقط .CUT یا بستهٔ ZIP.'
                )
        except CutImportError as exc:
            errors.append(str(exc))
        except zipfile.BadZipFile:
            errors.append(f'بستهٔ ZIP «{name}» خراب است.')
        except Exception:  # noqa: BLE001 — هر خطای پیش‌بینی‌نشده هم پیام فارسی بدهد
            errors.append(f'خواندن فایل «{name}» ممکن نشد.')
    return cutlists, errors


def _part_key(material_id, shape, pname):
    """کلید یکسان‌سازی قطعهٔ تکراری — ادغام به‌جای انفجار BOM.

    دسته (grain) در کلید نیست: دستهٔ قطعه از محصول می‌آید نه از فایل،
    پس تفاوتش نباید مانع ادغام قطعهٔ واقعاً یکسان شود.
    """
    return (
        material_id,
        shape['name'], shape['f2'], shape['f3'],
        shape['length'], shape['width'],
        shape['f4'], shape['f5'], shape['f26'], shape['f18'],
        shape['routing'], pname, shape['turn'],
    )


def materialize_cutlists(product, cutlists):
    """قطعات فایل‌های برش را روی محصول می‌سازد.

    متریالِ هم‌نام موجود استفاده می‌شود؛ جدید با ضخامت Ply ساخته می‌شود.
    دستهٔ هر قطعه از دستهٔ خودِ محصول می‌آید — نه از فیلد Grain فایل.
    قطعهٔ کاملاً یکسان که قبلاً در BOM محصول هست، به‌جای ساخت ردیف تکراری
    به «تعداد»ش اضافه می‌شود (ادغام) — پس آپلود دوبارهٔ همان فایل، تعدادِ
    همان قطعه را انباشته می‌کند و ردیف BOM تکراری ساخته نمی‌شود.
    """
    from .models import Material, Part, ProductBOM

    stats = {'materials': 0, 'parts': 0, 'merged': 0, 'units': 0, 'cutlists': len(cutlists)}
    grain = _truncate(product.category.name, _SHORT) if product.category_id else ''
    existing = {}
    for bom in product.bom.select_related('part'):
        part = bom.part
        shape = {
            'name': part.name, 'f2': part.f2, 'f3': part.f3,
            'length': part.length, 'width': part.width,
            'f4': part.f4, 'f5': part.f5, 'f26': part.f26, 'f18': part.f18,
            'routing': part.routing_code, 'turn': part.turn,
        }
        existing[_part_key(part.material_id, shape, part.pname)] = bom

    for cutlist in cutlists:
        material, created = Material.objects.get_or_create(
            name=cutlist['material_name'],
            defaults={'thickness': _thickness_from_name(cutlist['material_name'])
                      or cutlist['thickness'] or DEFAULT_THICKNESS},
        )
        if created:
            stats['materials'] += 1
        for shape in cutlist['shapes']:
            pname = (product.name or '')[:_SHORT]
            key = _part_key(material.id, shape, pname)
            stats['units'] += shape['count']
            bom = existing.get(key)
            if bom is not None:
                bom.quantity += shape['count']
                bom.save(update_fields=['quantity'])
                stats['merged'] += 1
                continue
            fallback = f"{material.name} {shape['length']}x{shape['width']}"[:_SHORT]
            part = Part.objects.create(
                material=material,
                name=shape['name'] or shape['f2'] or fallback,
                pname=pname,
                length=shape['length'],
                width=shape['width'],
                turn=shape['turn'],
                grain=grain,
                f2=shape['f2'], f3=shape['f3'],
                f4=shape['f4'], f5=shape['f5'],
                f26=shape['f26'], f18=shape['f18'],
                routing_code=shape['routing'],
            )
            bom = ProductBOM.objects.create(
                product=product, part=part, quantity=shape['count'],
            )
            existing[key] = bom
            stats['parts'] += 1
    return stats


def cut_import_summary(stats):
    """پیام موفقیت فارسی برای messages.success."""
    if not stats:
        return ''
    if stats['merged']:
        return (
            f"از فایل برش {stats['units']} قطعه: "
            f"{stats['parts']} جدید و {stats['merged']} تکراری به تعداد اضافه شد."
        )
    return f"از فایل برش {stats['units']} قطعه ساخته شد."
