from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.contrib.sitemaps.views import sitemap
from django.urls import path, include, re_path
from django.views.generic import TemplateView

from storefront.sitemaps import (
    StaticViewSitemap,
    ProductSitemap,
    CategorySitemap,
    SitePageSitemap,
)
from storefront.views import protected_media

# Error handlers
handler404 = 'storefront.views.custom_404'
handler500 = 'storefront.views.custom_500'

sitemaps = {
    'static': StaticViewSitemap,
    'products': ProductSitemap,
    'categories': CategorySitemap,
    'pages': SitePageSitemap,
}

urlpatterns = [
    path('admin/', admin.site.urls),
    path('accounts/', include('accounts.urls')),
    path(
        'logout/',
        auth_views.LogoutView.as_view(),
        name='logout'
    ),
    # رسانه‌ها: پیشوندهای عمومی فروشگاه بی‌درنگ؛ بقیهٔ فایل‌های تولیدی پشت ورود.
    re_path(
        r'^media/(?P<path>.*)$',
        protected_media,
        name='protected_media'
    ),
    path('', include('product.urls')),
    path('inventory/', include('inventory.urls')),
    path('cutting/', include('cutting.urls')),
    path('craftflow-ai/', include('craftflow_ai.urls')),
    # ابزار تغییر طول قطعه CNC
    path('cnc/', include('cnc_resizer.urls')),
    # دستورالعمل‌های تولید (سند دستور تولید محصول)
    path('instructions/', include('instructions.urls')),
    # فروشگاه روی پیشوند /shop سوار می‌شود تا با پنل تولید قاطی نشود.
    # قالب‌های فروشگاه هم namespace مستقل `storefront/` دارند.
    path('shop/', include('storefront.urls')),
    path('cart/', include('cart.urls')),
    path('discounts/', include('discounts.urls')),
    path('payments/', include('payments.urls')),
    path('sitemap.xml', sitemap, {'sitemaps': sitemaps}, name='django.contrib.sitemaps.views.sitemap'),
    path('robots.txt', TemplateView.as_view(template_name='robots.txt', content_type='text/plain')),
]
