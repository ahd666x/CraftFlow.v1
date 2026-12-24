"""
موتور محاسبهٔ هزینهٔ مواد هر محصول — r38.

این ماژول تنها مبنای «قیمت تولید (مواد)» است؛ هیچ ویو یا قالبی حق ندارد
مستقیم از مدل‌ها هزینه جمع بزند تا همه‌جا یک عدد دیده شود.

منبع قیمت هر مادهٔ اولیه (ترکیبی، به انتخاب کاربر):
    ۱. قیمت دستی حسابدار  — ``RawMaterial.manual_unit_price`` اگر پر شده باشد
    ۲. میانگین موزون حواله‌های خریدِ قیمت‌دار (StockMovement.unit_price)
    ۳. هیچ‌کدام موجود نبود → قیمت Unknown و آن ردیف با هشدار نمایش داده می‌شود

سه گروه هزینه که در صفحهٔ حسابدار با هم دیده می‌شوند:
    * ورق MDF     — از فرمول ساخت (BOM) و مقدار مصرف هر نوع ورق
    * رنگ         — از فرمول‌های مصرف مواد نقاشی (PaintingMaterialRequirement)
    * یراق‌آلات   — از مواد مصرفی محصول (ProductMaterialRequirement)

این ماژول فقط «محاسبه» است: انبار را تغییر نمی‌دهد و به صف روزانهٔ مواد کاری ندارد.
"""
from decimal import Decimal, ROUND_HALF_UP

from django.db.models import F, Sum, ExpressionWrapper, DecimalField

from inventory.models import RawMaterial

_ONE = Decimal('1')


def _rial(value):
    """گرد کردن به ریال صحیح — هم‌راستا با RoundHalfUp موتور قیمت فروشگاه (r37)."""
    return Decimal(value).quantize(_ONE, rounding=ROUND_HALF_UP)


def _dec(value, default='0'):
    if value in (None, ''):
        return Decimal(default)
    return Decimal(value)


def purchase_weighted_average(raw_material):
    """
    میانگین موزون قیمت واحد از حواله‌های خریدِ قیمت‌دار.

    Σ(مقدار × قیمت واحد) ÷ Σ(مقدار) فقط روی حرکت‌های purchase که قیمت دارند.
    در نبودِ هر دادهٔ قیمت‌دار None برمی‌گردد.
    """
    agg = raw_material.movements.filter(
        movement_type='purchase',
        unit_price__isnull=False,
    ).aggregate(
        total_qty=Sum('quantity'),
        total_value=Sum(
            ExpressionWrapper(
                F('quantity') * F('unit_price'),
                output_field=DecimalField(max_digits=20, decimal_places=2),
            )
        ),
    )
    total_qty = agg['total_qty']
    total_value = agg['total_value']
    if total_qty is None or total_qty <= 0 or total_value is None:
        return None
    return _rial(Decimal(total_value) / Decimal(total_qty))


def material_unit_cost(raw_material):
    """
    قیمت واحد یک مادهٔ اولیه — ترکیبی:
    قیمت دستی حسابدار ملاک است؛ اگر خالی باشد میانگین خریدها استفاده می‌شود.
    در نبودِ هر دو None برمی‌گردد (تماس‌گیرنده باید هشدار بدهد).
    """
    if raw_material is None:
        return None
    manual = raw_material.manual_unit_price
    if manual is not None:
        return _rial(manual)
    return purchase_weighted_average(raw_material)


def unit_cost_map(raw_materials):
    """قیمت واحد چند ماده را یک‌جا می‌سازد تا صفحه‌ها N+1 نگیرند."""
    return {m.id: material_unit_cost(m) for m in raw_materials}


def _build_line(raw_material, consumption, unit_cost, source, note=''):
    consumption = _dec(consumption)
    line = {
        'raw_material': raw_material,
        'unit': raw_material.get_unit_display() if raw_material else '—',
        'consumption': consumption,
        'unit_cost': unit_cost,
        'note': note or '',
        'source': source,
    }
    if unit_cost is None:
        line['line_cost'] = None
    else:
        line['line_cost'] = _rial(consumption * unit_cost)
    return line


def _sum_lines(lines):
    """جمع هزینهٔ خطوط محاسبه‌پذیر + شمارش خطوطِ بدون قیمت."""
    total = Decimal('0')
    missing = 0
    for line in lines:
        if line['line_cost'] is None:
            missing += 1
        else:
            total += line['line_cost']
    return total, missing


def _sheet_lines(product, costs):
    """
    هزینهٔ ورق MDF محصول از فرمول ساخت.

    هر ردیف BOM به نوع ورق (Material) وصل است؛ مصرف هر نوع ورق
    (تعداد × consumption_per_unit قطعه) جمع‌بندی می‌شود و قیمت واحد از
    مادهٔ انباریِ همان ورق گرفته می‌شود.
    """
    warnings = []
    aggregated = {}
    bom = product.bom.select_related('part', 'part__material', 'part__material__raw_material')
    for bom_row in bom:
        part = bom_row.part
        material = getattr(part, 'material', None)
        if material is None:
            warnings.append(f'قطعهٔ «{part.name}» به هیچ نوع ورقی متصل نیست.')
            continue
        consumption = _dec(bom_row.quantity) * _dec(material.consumption_per_unit, default='0')
        entry = aggregated.setdefault(
            material.id,
            {'material': material, 'consumption': Decimal('0')},
        )
        entry['consumption'] += consumption

    rows = []
    for entry in aggregated.values():
        material = entry['material']
        raw = material.raw_material
        if raw is None:
            warnings.append(
                f'نوع ورق «{material.name}» به مادهٔ اولیهٔ انبار متصل نیست؛ هزینهٔ آن محاسبه نمی‌شود.'
            )
            rows.append(_build_line(None, entry['consumption'], None, None,
                                    note=f'ورق: {material.name} — بدون اتصال انبار'))
            continue
        unit_cost = costs.get(raw.id)
        source = 'manual' if raw.manual_unit_price is not None else 'purchase_avg'
        rows.append(_build_line(raw, entry['consumption'], unit_cost, source,
                                note=f'ورق: {material.name}'))
    return rows, warnings


def _paint_lines(product, costs):
    """هزینهٔ مواد نقاشی محصول از فرمول‌های مصرف سطح محصول — جمع‌بندی بر اساس ماده."""
    aggregated = {}
    reqs = product.painting_material_requirements.select_related(
        'raw_material', 'process', 'stage',
    )
    for req in reqs:
        entry = aggregated.setdefault(
            req.raw_material_id,
            {'raw_material': req.raw_material, 'consumption': Decimal('0')},
        )
        entry['consumption'] += _dec(req.consumption_per_unit, default='0')

    rows = []
    for entry in aggregated.values():
        raw = entry['raw_material']
        unit_cost = costs.get(raw.id)
        source = 'manual' if raw.manual_unit_price is not None else 'purchase_avg'
        rows.append(_build_line(raw, entry['consumption'], unit_cost, source,
                                note='مواد نقاشی'))
    return rows


def _hardware_lines(product, costs):
    """هزینهٔ یراق‌آلات و ملزومات مونتاژ از مواد مصرفی تعریف‌شدهٔ محصول."""
    rows = []
    reqs = product.material_requirements.select_related('raw_material')
    for req in reqs:
        raw = req.raw_material
        unit_cost = costs.get(raw.id)
        source = 'manual' if raw.manual_unit_price is not None else 'purchase_avg'
        rows.append(_build_line(raw, req.consumption_per_unit, unit_cost, source,
                                note=req.note))
    return rows


def product_cost_breakdown(product, quantity=1):
    """
    تفکیک کامل هزینهٔ مواد یک محصول برای ``quantity`` واحد.

    خروجی دیکشنری با این کلیدها:
        sheets / paint / hardware — لیست ردیف‌ها
        sheets_total / paint_total / hardware_total — جمع هر گروه
        total_cost — جمع کل هزینه‌های محاسبه‌پذیر
        missing_count — تعداد ردیف‌هایی که قیمت‌شان پیدا نشد
        warnings — هشدارهای داده‌ای (قطعه بی‌ورق، ورق بی‌اتصال انبار)
        sale_price / margin / margin_percent — قیمت فروش و حاشیه
    """
    quantity = max(_dec(quantity), Decimal('0'))

    # همهٔ ماده‌های درگیر یک‌بار قیمت‌گذاری می‌شوند
    involved = set()
    for bom_row in product.bom.select_related('part__material__raw_material'):
        material = getattr(bom_row.part, 'material', None)
        if material is not None and material.raw_material_id:
            involved.add(material.raw_material_id)
    involved.update(
        product.painting_material_requirements.values_list('raw_material_id', flat=True)
    )
    involved.update(
        product.material_requirements.values_list('raw_material_id', flat=True)
    )
    materials = RawMaterial.objects.filter(id__in=involved)
    costs = {m.id: material_unit_cost(m) for m in materials}

    sheet_rows, warnings = _sheet_lines(product, costs)
    paint_rows = _paint_lines(product, costs)
    hardware_rows = _hardware_lines(product, costs)

    # ردیف‌ها همیشه «هر واحد محصول» هستند؛ جمع هر گروه برای تعداد درخواستی
    # در ضریب quantity ضرب می‌شود تا صفحهٔ حسابدار جمع درست را ببیند.
    sheets_total_unit, sheets_missing = _sum_lines(sheet_rows)
    paint_total_unit, paint_missing = _sum_lines(paint_rows)
    hardware_total_unit, hardware_missing = _sum_lines(hardware_rows)

    sheets_total = sheets_total_unit * quantity
    paint_total = paint_total_unit * quantity
    hardware_total = hardware_total_unit * quantity
    total_cost = sheets_total + paint_total + hardware_total
    unit_cost_total = sheets_total_unit + paint_total_unit + hardware_total_unit
    missing_count = sheets_missing + paint_missing + hardware_missing

    sale_price = _rial(_dec(product.base_price) * quantity) if product.base_price else Decimal('0')
    margin = sale_price - total_cost
    margin_percent = None
    if sale_price > 0:
        margin_percent = (margin / sale_price * Decimal('100')).quantize(
            Decimal('0.1'), rounding=ROUND_HALF_UP)

    return {
        'quantity': quantity,
        'sheets': sheet_rows,
        'paint': paint_rows,
        'hardware': hardware_rows,
        'sheets_total': sheets_total,
        'paint_total': paint_total,
        'hardware_total': hardware_total,
        'total_cost': total_cost,
        'unit_cost_total': unit_cost_total,
        'missing_count': missing_count,
        'warnings': warnings,
        'sale_price': sale_price,
        'margin': margin,
        'margin_percent': margin_percent,
    }


def product_material_cost(product, quantity=1):
    """جمع هزینهٔ مواد هر واحد محصول (فقط خطوط محاسبه‌پذیر)."""
    return product_cost_breakdown(product, quantity)['total_cost']
