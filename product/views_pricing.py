"""
صفحات قیمت‌گذاری — حسابدار-پسند (r38 + مصرف ابعادی).

سه صفحهٔ ساده بدون هیچ اصطلاح تخصصی برش/انبار:
    * لیست قیمت تولید محصولات     → ``pricing_product_list``
    * جزئیات هزینهٔ یک محصول      → ``pricing_product_detail``
      (ورق MDF + چوب + مواد نقاشی + یراق‌آلات همه در یک صفحه)
    * قیمت مواد اولیه             → ``pricing_material_prices``

دسترسی: همان حساب staff پنل (``@pricing_panel_required``).
منطق محاسبه فقط از ``product.costing`` می‌آید.
"""
from decimal import Decimal

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.shortcuts import get_object_or_404, redirect, render

from inventory.models import RawMaterial

from .costing import product_cost_breakdown
from .decorators import pricing_panel_required
from .models import Product


@login_required
@pricing_panel_required
def pricing_product_list(request):
    """لیست محصولات با هزینهٔ مواد، قیمت فروش و حاشیه."""
    products = Product.objects.select_related('category').order_by('category__name', 'name')

    q = (request.GET.get('q') or '').strip()
    if q:
        products = products.filter(name__icontains=q)

    category_id = request.GET.get('category')
    if category_id:
        products = products.filter(category_id=category_id)

    rows = []
    for product in products:
        breakdown = product_cost_breakdown(product)
        rows.append({
            'product': product,
            'sheets_total': breakdown['sheets_total'],
            'woods_total': breakdown['woods_total'],
            'paint_total': breakdown['paint_total'],
            'hardware_total': breakdown['hardware_total'],
            'total_cost': breakdown['total_cost'],
            'missing_count': breakdown['missing_count'],
            'sale_price': breakdown['sale_price'],
            'margin': breakdown['margin'],
            'margin_percent': breakdown['margin_percent'],
        })

    categories = Product.objects.order_by('category__name').values_list(
        'category_id', 'category__name').distinct()
    seen = set()
    category_choices = []
    for cat_id, cat_name in categories:
        if cat_id in seen:
            continue
        seen.add(cat_id)
        category_choices.append({'id': cat_id, 'name': cat_name})

    context = {
        'rows': rows,
        'q': q,
        'category_choices': category_choices,
        'selected_category': category_id or '',
    }
    return render(request, 'pricing_list.html', context)


@login_required
@pricing_panel_required
def pricing_product_detail(request, product_id):
    """تفکیک کامل هزینهٔ مواد یک محصول — ورق + رنگ + یراق در یک صفحه."""
    product = get_object_or_404(Product, pk=product_id)

    quantity = (request.GET.get('qty') or '1').strip()
    try:
        quantity = Decimal(quantity)
        if quantity < 1:
            quantity = Decimal('1')
    except Exception:
        quantity = Decimal('1')

    breakdown = product_cost_breakdown(product, quantity=quantity)

    groups = [
        {
            'key': 'sheets',
            'title': 'ورق‌های MDF',
            'icon': 'bi-layers',
            'rows': breakdown['sheets'],
            'total': breakdown['sheets_total'],
            'has_pieces': True,
            'empty': 'برای این محصول هنوز قطعه/ورقی در فرمول ساخت تعریف نشده است.',
        },
        {
            'key': 'woods',
            'title': 'چوب‌ها',
            'icon': 'bi-tree',
            'rows': breakdown['woods'],
            'total': breakdown['woods_total'],
            'has_pieces': True,
            'empty': 'قطعهٔ چوبی (مادهٔ اولیهٔ متر مکعبی) در فرمول ساخت این محصول تعریف نشده است.',
        },
        {
            'key': 'hardware',
            'title': 'یراق‌آلات و ملزومات مونتاژ',
            'icon': 'bi-screwdriver',
            'rows': breakdown['hardware'],
            'total': breakdown['hardware_total'],
            'has_pieces': False,
            'empty': 'مواد مصرفی (ریل، لولا، پیچ، چسب و…) برای این محصول ثبت نشده است — از صفحهٔ ویرایش محصول، بخش «مواد مصرفی».',
        },
        {
            'key': 'paint',
            'title': 'مواد نقاشی',
            'icon': 'bi-brush',
            'rows': breakdown['paint'],
            'total': breakdown['paint_total'],
            'has_pieces': False,
            'empty': 'فرمول مصرف مواد نقاشی برای این محصول ثبت نشده است.',
        },
    ]

    context = {
        'product': product,
        'b': breakdown,
        'groups': groups,
        'qty': quantity,
    }
    return render(request, 'pricing_detail.html', context)


@login_required
@pricing_panel_required
def pricing_material_prices(request):
    """
    قیمت مواد اولیه — صفحهٔ نگهداشت قیمت دستی توسط حسابدار.

    قیمت دستی ملاک محاسبهٔ هزینهٔ محصولات است؛ ستون «میانگین خرید» فقط
    راهنمای حسابدار است تا قیمت دستی را آگاهانه انتخاب کند.
    """
    if request.method == 'POST':
        material_id = request.POST.get('material_id')
        price_raw = (request.POST.get('manual_unit_price') or '').strip()
        material = get_object_or_404(RawMaterial, pk=material_id)
        if price_raw == '':
            material.manual_unit_price = None
            material.save(update_fields=['manual_unit_price'])
            messages.success(request, f'قیمت دستی «{material.name}» پاک شد — میانگین خرید ملاک می‌شود.')
        else:
            try:
                price = Decimal(price_raw)
                if price < 0:
                    raise ValueError
            except Exception:
                messages.error(request, 'قیمت باید عددی بزرگ‌تر یا مساوی صفر باشد.')
            else:
                material.manual_unit_price = price
                material.save(update_fields=['manual_unit_price'])
                messages.success(request, f'قیمت «{material.name}» ثبت شد.')

        return redirect('pricing_material_prices')

    materials = RawMaterial.objects.select_related('category').order_by('category__name', 'name')
    q = (request.GET.get('q') or '').strip()
    if q:
        materials = materials.filter(name__icontains=q)

    rows = []
    for material in materials:
        from .costing import purchase_weighted_average
        rows.append({
            'material': material,
            'manual_price': material.manual_unit_price,
            'avg_price': purchase_weighted_average(material),
        })

    paginator = Paginator(rows, 40)
    page = paginator.get_page(request.GET.get('page'))

    context = {
        'page_obj': page,
        'rows': page.object_list,
        'q': q,
    }
    return render(request, 'pricing_materials.html', context)
