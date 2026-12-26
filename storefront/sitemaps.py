from django.contrib.sitemaps import Sitemap
from django.urls import reverse

from product.models import Product, ProductCategory
from storefront.models import SitePage


class StaticViewSitemap(Sitemap):
    priority = 0.5
    changefreq = 'daily'

    def items(self):
        return [
            'storefront:home',
            'storefront:product_list',
            'storefront:category_list',
            'storefront:about',
            'storefront:return_policy',
            'storefront:terms_of_service',
            'accounts:login',
            'accounts:register',
        ]

    def location(self, item):
        return reverse(item)


class ProductSitemap(Sitemap):
    changefreq = 'weekly'
    priority = 0.8

    def items(self):
        return Product.active_objects.all()

    def location(self, obj):
        return reverse('storefront:product_detail', kwargs={'slug': obj.slug})


class CategorySitemap(Sitemap):
    changefreq = 'weekly'
    priority = 0.7

    def items(self):
        return ProductCategory.objects.filter(is_active=True)

    def location(self, obj):
        return reverse('storefront:category_detail', kwargs={'slug': obj.slug})


class SitePageSitemap(Sitemap):
    """صفحات محتوایی CMS؛ اسلاگ‌های رزروشده روی مسیر ثابت خودشان می‌نشینند."""

    changefreq = 'monthly'
    priority = 0.4

    def items(self):
        return SitePage.objects.filter(is_active=True, show_in_sitemap=True)

    def location(self, obj):
        return obj.get_absolute_url()
