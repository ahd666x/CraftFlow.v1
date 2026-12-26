"""
موتور محاسبهٔ هزینهٔ مواد هر محصول — r38 + اصلاح مصرف ابعادی.

این ماژول تنها مبنای «قیمت تولید (مواد)» است؛ هیچ ویو یا قالبی حق ندارد
مستقیم از مدل‌ها هزینه جمع بزند تا همه‌جا یک عدد دیده شود.

منبع قیمت هر مادهٔ اولیه (ترکیبی، به انتخاب کاربر):
    ۱. قیمت دستی حسابدار  — ``RawMaterial.manual_unit_price`` اگر پر شده باشد
    ۲. میانگین موزون حواله‌های خریدِ قیمت‌دار (StockMovement.unit_price)
    ۳. هیچ‌کدام موجود نبود → قیمت Unknown و آن ردیف با هشدار نمایش داده می‌شود

چهار گروه هزینه که در صفحهٔ حسابدار با هم دیده می‌شوند:
    * ورق MDF (متر مربع) — از فرمول ساخت (BOM): مساحت هر قطعه
      (طول × عرض بر حسب متر) × تعداد؛ همهٔ قطعات یک نوع ورق جمع می‌شود
      و در قیمت هر متر مربع ضرب می‌شود.
    * چوب (متر مکعب) — قطعاتی که مادهٔ اولیهٔ متصلشان واحد «متر مکعب» دارد:
      حجم هر قطعه (طول × عرض × ضخامت بر حسب متر) × تعداد؛ جمع همهٔ قطعات
      در قیمت هر متر مکعب ضرب می‌شود.
    * مواد نقاشی — از فرمول‌های مصرف مواد نقاشی (PaintingMaterialRequirement)
    * یراق‌آلات — از مواد مصرفی محصول (ProductMaterialRequirement)

فیلد قدیمی ``Material.consumption_per_unit`` در محاسبهٔ هزینه نقشی ندارد؛
مصرف ورق/چوب فقط از ابعاد واقعی قطعات به دست می‌آید.

این ماژول فقط «محاسبه» است: انبار را تغییر نمی‌دهد و به صف روزانهٔ مواد کاری ندارد.
"""
from decimal import Decimal, ROUND_HALF_UP

from django.db.models import F, Sum, ExpressionWrapper, DecimalField

from inventory.models import RawMaterial

_ONE = Decimal('1')

#: تبدیل میلی‌متر مربع به متر مربع
_MM2_PER_M2 = Decimal('1000000')
#: تبدیل میلی‌متر مکعب به متر مکعب
_MM3_PER_M3 = Decimal('1000000000')

SHEET_UNIT_LABEL = 'متر مربع'
WOOD_UNIT_LABEL = 'متر مکعب'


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


def _part_area_m2(part):
    """مساحت قطعه بر حسب متر مربع — ابعاد قطعه در میلی‌متر ذخیره شده‌اند."""
    return (_dec(part.length) * _dec(part.width)) / _MM2_PER_M2


def _is_wood_material(material):
    """
    متریالِ «چوب» است؟

    ملاک، واحد مادهٔ اولیهٔ انباریِ متصل به نوع ورق است: واحد «متر مکعب»
    یعنی چوب (قیمت‌گذاری حجمی)؛ هر چیز دیگر (متر مربع/عدد/…) ورق MDF
    با قیمت‌گذاری مساحتی است.
    """
    raw = getattr(material, 'raw_material', None)
    return raw is not None and raw.unit == 'm3'


def _bom_lines(product, costs):
    """
    هزینهٔ ورق و چوب محصول از فرمول ساخت — بر اساس ابعاد واقعی قطعات.

    برای هر ردیف BOM:
        * ورق  — مصرف قطعه = (طول × عرض بر حسب متر) × تعداد
        * چوب  — مصرف قطعه = (طول × عرض × ضخامت بر حسب متر) × تعداد

    مصرف همهٔ قطعاتِ یک نوع ورق جمع می‌شود و در قیمت هر متر مربع
    (یا متر مکعب برای چوب) ضرب می‌شود. جزئیات قطعات هر نوع نیز برای
    نمایش در صفحهٔ حسابدار برگردانده می‌شود.

    خروجی: (sheet_rows, wood_rows, warnings)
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

        is_wood = _is_wood_material(material)
        qty = _dec(bom_row.quantity)
        if is_wood:
            # حجم بر حسب متر مکعب: (mm × mm × mm) ÷ ۱٬۰۰۰٬۰۰۰٬۰۰۰
            piece_measure = (
                _dec(part.length) * _dec(part.width) * _dec(material.thickness)
            ) / _MM3_PER_M3
        else:
            piece_measure = _part_area_m2(part)

        entry = aggregated.setdefault(
            material.id,
            {
                'material': material,
                'consumption': Decimal('0'),
                'pieces': [],
                'is_wood': is_wood,
            },
        )
        entry['consumption'] += piece_measure * qty
        entry['pieces'].append({
            'name': part.name,
            'length': _dec(part.length),
            'width': _dec(part.width),
            'thickness': _dec(material.thickness),
            'qty': qty,
            'qty_total': qty,
            'measure': piece_measure * qty,
        })

    sheet_rows, wood_rows = [], []
    for entry in aggregated.values():
        material = entry['material']
        raw = material.raw_material
        is_wood = entry['is_wood']
        group_label = 'چوب' if is_wood else 'ورق'

        if raw is None:
            warnings.append(
                f'نوع {group_label} «{material.name}» به مادهٔ اولیهٔ انبار متصل نیست؛ هزینهٔ آن محاسبه نمی‌شود.'
            )
            line = _build_line(None, entry['consumption'], None, None,
                               note=f'{group_label}: {material.name} — بدون اتصال انبار')
        else:
            unit_cost = costs.get(raw.id)
            source = 'manual' if raw.manual_unit_price is not None else 'purchase_avg'
            line = _build_line(raw, entry['consumption'], unit_cost, source,
                               note=f'{group_label}: {material.name}')
            if not is_wood and raw.unit != 'm2':
                warnings.append(
                    f'مادهٔ اولیهٔ «{raw.name}» واحدش «{raw.get_unit_display()}» است؛ '
                    'برای قیمت‌گذاری متر مربعیِ ورق، واحد آن را در انبار به «متر مربع» تغییر دهید.'
                )
            if is_wood and _dec(material.thickness) <= 0:
                warnings.append(
                    f'ضخامت چوب «{material.name}» صفر است؛ حجم چوب صفر در نظر گرفته شد — '
                    'ضخامت متریال را در پنل اصلاح کنید تا هزینهٔ چوب درست حساب شود.'
                )

        line['measure_label'] = WOOD_UNIT_LABEL if is_wood else SHEET_UNIT_LABEL
        line['pieces'] = entry['pieces']
        _attach_piece_costs(line)
        (wood_rows if is_wood else sheet_rows).append(line)

    return sheet_rows, wood_rows, warnings


def _attach_piece_costs(line):
    """هزینهٔ هر قطعه را از اندازهٔ همان قطعه در قیمت واحد می‌سازد."""
    unit_cost = line['unit_cost']
    for piece in line.get('pieces', []):
        piece['line_cost'] = (
            None if unit_cost is None
            else _rial(piece['measure'] * unit_cost)
        )
    return line


def _scale_line(line, factor):
    """ضرب مصرف و هزینهٔ یک ردیف (و قطعاتش) در تعداد درخواستی — برای نمایش."""
    if factor == _ONE:
        return line
    line['consumption'] = line['consumption'] * factor
    if line['line_cost'] is not None:
        line['line_cost'] = _rial(line['line_cost'] * factor)
    for piece in line.get('pieces', []):
        piece['measure'] = piece['measure'] * factor
        piece['qty_total'] = piece['qty'] * factor
        if piece.get('line_cost') is not None:
            piece['line_cost'] = _rial(piece['line_cost'] * factor)
    return line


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
        sheets / woods / paint / hardware — لیست ردیف‌ها
        (ردیف‌های ورق و چوب فیلد ``pieces`` هم دارند: جزئیات هر قطعه)
        sheets_total / woods_total / paint_total / hardware_total — جمع هر گروه
        total_cost — جمع کل هزینه‌های محاسبه‌پذیر
        missing_count — تعداد ردیف‌هایی که قیمت‌شان پیدا نشد
        warnings — هشدارهای داده‌ای (قطعه بی‌ورق، ورق بی‌اتصال انبار، واحد ناسازگار)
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

    sheet_rows, wood_rows, warnings = _bom_lines(product, costs)
    paint_rows = _paint_lines(product, costs)
    hardware_rows = _hardware_lines(product, costs)

    sheets_total, sheets_missing = _sum_lines(sheet_rows)
    woods_total, woods_missing = _sum_lines(wood_rows)
    paint_total, paint_missing = _sum_lines(paint_rows)
    hardware_total, hardware_missing = _sum_lines(hardware_rows)
    missing_count = sheets_missing + woods_missing + paint_missing + hardware_missing

    # ردیف‌ها و جزئیات قطعات برای تعداد درخواستی ضرب می‌شوند تا همهٔ
    # اعداد صفحهٔ حسابدار با هم هم‌مقیاس باشند.
    for row in sheet_rows + wood_rows + paint_rows + hardware_rows:
        _scale_line(row, quantity)

    total_cost = (sheets_total + woods_total + paint_total + hardware_total) * quantity
    unit_cost_total = (
        (sheets_total + woods_total + paint_total + hardware_total)
        if quantity > 0 else total_cost
    )

    sale_price = _rial(_dec(product.base_price) * quantity) if product.base_price else Decimal('0')
    margin = sale_price - total_cost
    margin_percent = None
    if sale_price > 0:
        margin_percent = (margin / sale_price * Decimal('100')).quantize(
            Decimal('0.1'), rounding=ROUND_HALF_UP)

    return {
        'quantity': quantity,
        'sheets': sheet_rows,
        'woods': wood_rows,
        'paint': paint_rows,
        'hardware': hardware_rows,
        'sheets_total': sheets_total * quantity,
        'woods_total': woods_total * quantity,
        'paint_total': paint_total * quantity,
        'hardware_total': hardware_total * quantity,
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
