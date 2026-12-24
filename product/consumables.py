"""
ذخیرهٔ مواد مصرفی محصول از فرم پنل — r38.

فرم ویرایش/ایجاد محصول، ردیف‌های «مواد مصرفی (یراق‌آلات)» را به‌شکل JSON
در فیلد مخفی ``consumables_json`` می‌فرستد. این ماژول تنها نقطهٔ تجزیه و
ذخیرهٔ آن است تا ویوهای create/edit منطق تکراری نداشته باشند.

هر ردیف معتبر: {"raw_material_id": int, "consumption_per_unit": str, "note": str}
"""
import json
from decimal import Decimal, InvalidOperation

from .models import ProductMaterialRequirement


def parse_consumables_json(raw):
    """
    JSON ارسالی فرم را اعتبارسنجی و پاک‌سازی می‌کند.

    خروجی: (rows, error)
        rows  — لیست ردیف‌های معتبر (تکراری‌ها نادیده گرفته می‌شوند)
        error — None یا پیام خطای قابل نمایش به کاربر
    """
    if not raw:
        return [], None
    try:
        data = json.loads(raw)
        if not isinstance(data, list):
            raise ValueError
    except Exception:
        return None, 'ساختار دادهٔ مواد مصرفی نامعتبر است؛ صفحه را رفرش کنید و دوباره تلاش کنید.'

    rows = []
    seen = set()
    for item in data:
        if not isinstance(item, dict):
            continue
        try:
            material_id = int(item.get('raw_material_id'))
        except (TypeError, ValueError):
            return None, 'یکی از ردیف‌های مواد مصرفی مادهٔ اولیهٔ نامعتبر دارد.'
        if material_id in seen:
            continue
        seen.add(material_id)
        try:
            consumption = Decimal(str(item.get('consumption_per_unit') or '0'))
        except (InvalidOperation, ValueError):
            return None, 'مقدار مصرف مواد باید عددی باشد.'
        if consumption < 0:
            return None, 'مقدار مصرف نمی‌تواند منفی باشد.'
        note = str(item.get('note') or '')[:200]
        rows.append({
            'raw_material_id': material_id,
            'consumption_per_unit': consumption,
            'note': note,
        })
    return rows, None


def apply_consumables(product, rows):
    """
    ذخیرهٔ هم‌زمان مواد مصرفی محصول.

    ردیف‌های حذف‌شدهٔ فرم پاک می‌شوند، بقیه بروزرسانی/افزوده می‌شوند.
    فراخوانی داخل یک تراکنش اتمی در ویو انجام می‌شود.
    """
    valid_ids = {r['raw_material_id'] for r in rows}
    existing = {req.raw_material_id: req for req in product.material_requirements.all()}

    for row in rows:
        req = existing.get(row['raw_material_id'])
        if req is None:
            ProductMaterialRequirement.objects.create(product=product, **row)
        else:
            req.consumption_per_unit = row['consumption_per_unit']
            req.note = row['note']
            req.save(update_fields=['consumption_per_unit', 'note'])

    for material_id, req in existing.items():
        if material_id not in valid_ids:
            req.delete()


def consumables_initial(product):
    """دادهٔ اولیهٔ ردیف‌ها برای مقداردهی صفحه در حالت ویرایش (لیست پایتونی)."""
    return [
        {
            'raw_material_id': req.raw_material_id,
            'consumption_per_unit': str(req.consumption_per_unit),
            'note': req.note,
        }
        for req in product.material_requirements.select_related('raw_material')
    ]
