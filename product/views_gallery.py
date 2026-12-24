"""
مدیریت گالری تصاویر محصول در پنل — r38.

مدل ``ProductGalleryImage`` از قبل وجود داشت و فروشگاه هم گالری را نشان
می‌داد، ولی هیچ رابط مدیریتی برایش نبود. این سه اندپوینت AJAX همان حلقهٔ
گم‌شده را می‌بندد: بارگذاری چندتایی، ویرایش (alt/ترتیب/فعال) و حذف.

دسترسی: همان حساب staff پنل (``@admin_required``).
"""
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import get_object_or_404
from django.views.decorators.http import require_POST

from .decorators import admin_required
from .models import Product, ProductGalleryImage


@login_required
@admin_required
@require_POST
def gallery_upload(request, product_id):
    """بارگذاری یک یا چند تصویر گالری برای محصول."""
    product = get_object_or_404(Product, pk=product_id)
    files = request.FILES.getlist('images')
    if not files:
        return JsonResponse({'ok': False, 'error': 'هیچ فایلی ارسال نشده است.'}, status=400)

    created = []
    last = product.gallery_images.order_by('-sort_order').first()
    next_order = (last.sort_order + 1) if last and last.sort_order is not None else 0

    for f in files:
        img = ProductGalleryImage.objects.create(product=product, image=f, sort_order=next_order)
        next_order += 1
        created.append({
            'id': img.id,
            'url': img.image.url,
            'alt_text': img.alt_text,
            'is_active': img.is_active,
            'sort_order': img.sort_order,
        })

    return JsonResponse({'ok': True, 'created': created})


@login_required
@admin_required
@require_POST
def gallery_update(request, product_id, image_id):
    """ویرایش یک تصویر گالری: متن جایگزین، فعال/غیرفعال، ترتیب."""
    product = get_object_or_404(Product, pk=product_id)
    img = get_object_or_404(ProductGalleryImage, pk=image_id, product=product)

    if 'alt_text' in request.POST:
        img.alt_text = (request.POST.get('alt_text') or '')[:200]
    if 'is_active' in request.POST:
        img.is_active = request.POST.get('is_active') in ('true', 'True', '1', 'on')
    if 'sort_order' in request.POST:
        raw = (request.POST.get('sort_order') or '').strip()
        try:
            img.sort_order = max(int(raw), 0)
        except ValueError:
            pass

    img.save()
    return JsonResponse({
        'ok': True,
        'image': {
            'id': img.id,
            'url': img.image.url,
            'alt_text': img.alt_text,
            'is_active': img.is_active,
            'sort_order': img.sort_order,
        },
    })


@login_required
@admin_required
@require_POST
def gallery_delete(request, product_id, image_id):
    """حذف یک تصویر گالری."""
    product = get_object_or_404(Product, pk=product_id)
    img = get_object_or_404(ProductGalleryImage, pk=image_id, product=product)
    img.image.delete(save=False)
    img.delete()
    return JsonResponse({'ok': True})
