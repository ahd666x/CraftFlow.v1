"""Context processor اختصاصی فروشگاه.

`site_settings` را در همه‌ی قالب‌های فروشگاه (هدر، فوتر،
صفحه‌ی اصلی و ...) در دسترس می‌گذارد تا نام سایت، لوگو،
عکس کاور و متن‌ها از پنل مدیریت قابل ویرایش باشند.
"""
from django.core.cache import cache

from .models import MenuItem, SiteSettings
from .permissions import can_see_prices as _can_see_prices


def site_settings(request):
    # کش ۶۰ ثانیه‌ای: یکی‌شدن کوئری تنظیمات در همهٔ درخواست‌ها.
    # SiteSettings.save() کش را باطل می‌کند؛ ردیف خالی کش نمی‌شود تا
    # تست‌ها و صفحه‌های قبل از migrate دچار مقدار None نگه‌داشته نشوند.
    settings_obj = cache.get('site_settings')
    if settings_obj is None:
        try:
            settings_obj = SiteSettings.objects.first()
        except Exception:
            # جدول هنوز مایگریت نشده (مثلاً هنگام migrate)
            return {'site_settings': None}
        if settings_obj is not None:
            cache.set('site_settings', settings_obj, 60)
    return {'site_settings': settings_obj}


def storefront_menus(request):
    """آیتم‌های منوی هدر/فوتر از دیتابیس؛ خالی = منوی پیش‌فرض قالب.

    کش ۶۰ ثانیه‌ای؛ MenuItem.save()/delete() کش را باطل می‌کنند.
    اگر جدول هنوز migrate نشده باشد (یا خطا دهد) مقدار None
    برمی‌گردد و قالب به منوی هاردکد خودش برمی‌گردد.
    """
    try:
        items = cache.get(MenuItem.MENU_CACHE_KEY)
        if items is None:
            items = list(MenuItem.objects.filter(is_active=True))
            cache.set(MenuItem.MENU_CACHE_KEY, items, 60)
    except Exception:
        items = None

    if not items:
        return {'header_menu_items': None, 'footer_menu_items': None}

    user = getattr(request, 'user', None)
    authed = bool(user and user.is_authenticated)
    visible = lambda i: not i.require_login or authed  # noqa: E731
    return {
        'header_menu_items': [i for i in items if i.group == MenuItem.GROUP_HEADER and visible(i)],
        'footer_menu_items': [i for i in items if i.group == MenuItem.GROUP_FOOTER and visible(i)],
    }


def is_home(request):
    """چک می‌کند که آیا صفحه جاری home است یا خیر."""
    try:
        return {'is_home': request.resolver_match and request.resolver_match.url_name == 'home'}
    except Exception:
        return {'is_home': False}


def price_visibility(request):
    """آیا کاربر قیمت‌ها را ببیند؟ — برای مخفی کردن قیمت در فروشگاه."""
    user = getattr(request, 'user', None)
    if user is None:
        return {'can_see_prices': False}
    if not hasattr(request, '_can_see_prices'):
        request._can_see_prices = _can_see_prices(user)
    return {'can_see_prices': request._can_see_prices}
