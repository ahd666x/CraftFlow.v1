"""تست‌های فاز ۳ (r40) — CMS سبک: صفحات سایت، منوها و سئو.

پوشش:
  ۱. صفحات محتوایی SitePage: مسیر عمومی، ریدایرکت اسلاگ‌های رزروشده،
     جایگزینی محتوای صفحات حقوقی، ۴۰۴ برای غیرفعال.
  ۲. منوهای MenuItem: نشانی از نام مسیر یا URL، رندر در هدر/فوتر با
     فالبک به منوی پیش‌فرض وقتی هیچ آیتمی نیست، مخفی‌شدن از ناشناس‌ها.
  ۳. سئو: فیلدهای متای محصول/دسته در title و description، سایت‌مپ صفحات.
"""
from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse

from product.models import Product, ProductCategory
from storefront.models import MenuItem, SitePage


class SitePageTests(TestCase):
    """صفحات محتوایی CMS و سیم‌کشی اسلاگ‌های رزروشده."""

    def setUp(self):
        cache.clear()

    def test_custom_page_renders_under_pages_url(self):
        SitePage.objects.create(
            title='سوالات پرتکرار',
            slug='faq',
            content='<p>ساعت کاری <strong>۹ تا ۱۸</strong></p>',
            meta_description='پاسخ پرسش‌های رایج مشتریان',
        )
        response = self.client.get('/shop/pages/faq/')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'سوالات پرتکرار')
        self.assertContains(response, '<strong>۹ تا ۱۸</strong>')
        self.assertContains(response, 'پاسخ پرسش‌های رایج مشتریان')

    def test_inactive_page_returns_404(self):
        SitePage.objects.create(
            title='پیش‌نویس', slug='draft', content='x', is_active=False,
        )
        response = self.client.get('/shop/pages/draft/')
        self.assertEqual(response.status_code, 404)

    def test_reserved_slug_redirects_to_fixed_route(self):
        # محتوای تکراری برای سئو نسازیم: /shop/pages/about → /shop/about
        response = self.client.get('/shop/pages/about/')
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response['Location'], reverse('storefront:about'))

    def test_legal_route_uses_cms_page_when_present(self):
        SitePage.objects.create(
            title='قوانین مرجوعی',
            slug='return-policy',
            content='<p>مرجوعی تا ۷ روز، فقط با بسته‌بندی سالم.</p>',
        )
        response = self.client.get(reverse('storefront:return_policy'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'مرجوعی تا ۷ روز')
        self.assertTemplateUsed(response, 'storefront/site_page.html')

    def test_legal_route_falls_back_to_legacy_template(self):
        # بدون صفحهٔ CMS همان رفتار قبلی: قالب پیش‌فرض خودش رندر می‌شود.
        response = self.client.get(reverse('storefront:return_policy'))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'storefront/return_policy.html')

    def test_sitemap_lists_active_pages(self):
        SitePage.objects.create(title='راهنما', slug='guide', content='x')
        SitePage.objects.create(
            title='مخفی', slug='hidden', content='x', show_in_sitemap=False,
        )
        response = self.client.get('/sitemap.xml')
        self.assertContains(response, '/shop/pages/guide/')
        self.assertNotContains(response, '/shop/pages/hidden/')

    def test_reserved_slug_in_sitemap_uses_fixed_route(self):
        SitePage.objects.create(
            title='درباره ما', slug='about', content='x',
        )
        response = self.client.get('/sitemap.xml')
        self.assertContains(response, '/shop/about/')
        self.assertNotContains(response, '/shop/pages/about/')


class MenuItemTests(TestCase):
    """منوهای داینامیک هدر/فوتر با فالبک به منوی پیش‌فرض."""

    def setUp(self):
        cache.clear()

    def test_href_prefers_url_name(self):
        item = MenuItem.objects.create(
            title='محصولات', url_name='storefront:product_list', url='/irrelevant/',
        )
        self.assertEqual(item.href, reverse('storefront:product_list'))

    def test_href_falls_back_to_raw_url(self):
        item = MenuItem.objects.create(title='خارجی', url='https://example.com/x/')
        self.assertEqual(item.href, 'https://example.com/x/')

    def test_href_with_broken_url_name_and_no_url(self):
        item = MenuItem.objects.create(title='خراب', url_name='no:such:route')
        self.assertEqual(item.href, '/')

    def test_header_renders_dynamic_items(self):
        MenuItem.objects.create(
            title='تست منوی هدر', url_name='storefront:about',
            group=MenuItem.GROUP_HEADER, order=1,
        )
        response = self.client.get(reverse('storefront:home'))
        self.assertContains(response, 'تست منوی هدر')
        self.assertContains(response, reverse('storefront:about'))

    def test_header_falls_back_without_items(self):
        response = self.client.get(reverse('storefront:home'))
        self.assertContains(response, 'محصولات')

    def test_footer_renders_dynamic_items(self):
        MenuItem.objects.create(
            title='لینک فوتر تستی', url='/x/', group=MenuItem.GROUP_FOOTER,
        )
        response = self.client.get(reverse('storefront:home'))
        self.assertContains(response, 'لینک فوتر تستی')
        self.assertNotContains(response, 'قوانین مرجوعی')

    def test_footer_fallback_contains_legal_links(self):
        # اینماد: لینک‌های حقوقی در فوتر پیش‌فرض باید باشند.
        response = self.client.get(reverse('storefront:home'))
        self.assertContains(response, 'قوانین مرجوعی')
        self.assertContains(response, 'شرایط استفاده')
        self.assertContains(response, 'تمام حقوق محفوظ است')

    def test_require_login_hidden_from_anonymous(self):
        MenuItem.objects.create(
            title='پیگیری سفارش', url_name='storefront:order_list',
            group=MenuItem.GROUP_HEADER, require_login=True,
        )
        response = self.client.get(reverse('storefront:home'))
        self.assertNotContains(response, 'پیگیری سفارش')

    def test_require_login_visible_after_login(self):
        from django.contrib.auth.models import User
        MenuItem.objects.create(
            title='پیگیری سفارش', url_name='storefront:order_list',
            group=MenuItem.GROUP_HEADER, require_login=True,
        )
        User.objects.create_user('menu_user', password='pass')
        self.client.login(username='menu_user', password='pass')
        response = self.client.get(reverse('storefront:home'))
        self.assertContains(response, 'پیگیری سفارش')

    def test_saving_item_busts_menu_cache(self):
        cache.set(MenuItem.MENU_CACHE_KEY, ['stale'])
        MenuItem.objects.create(title='کش', url='/c/')
        self.assertIsNone(cache.get(MenuItem.MENU_CACHE_KEY))


class SeoMetaTests(TestCase):
    """فیلدهای متای محصول/دسته و سایت‌مپ."""

    def setUp(self):
        cache.clear()
        self.category = ProductCategory.objects.create(name='مبل راحتی')
        self.product = Product.objects.create(
            category=self.category, name='کاناپه آتن', base_price=1000,
        )

    def test_product_meta_fields_render(self):
        self.product.meta_title = 'خرید کاناپه آتن با ابعاد دلخواه'
        self.product.meta_description = 'کاناپه آتن؛ چوب راش با ضمانت ۲ ساله.'
        self.product.save()
        response = self.client.get(
            reverse('storefront:product_detail', kwargs={'slug': self.product.slug})
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'خرید کاناپه آتن با ابعاد دلخواه')
        self.assertContains(response, 'کاناپه آتن؛ چوب راش با ضمانت ۲ ساله.')

    def test_product_without_meta_keeps_old_title(self):
        response = self.client.get(
            reverse('storefront:product_detail', kwargs={'slug': self.product.slug})
        )
        self.assertContains(response, 'کاناپه آتن')

    def test_category_meta_fields_render(self):
        self.category.meta_title = 'مبل راحتی دکارو'
        self.category.meta_description = 'مجموعه مبل‌های راحتی با پارچهٔ ضد لک.'
        self.category.save()
        response = self.client.get(
            reverse('storefront:category_detail', kwargs={'slug': self.category.slug})
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'مبل راحتی دکارو')
        self.assertContains(response, 'مجموعه مبل‌های راحتی با پارچهٔ ضد لک.')

    def test_category_without_meta_keeps_old_title(self):
        response = self.client.get(
            reverse('storefront:category_detail', kwargs={'slug': self.category.slug})
        )
        self.assertContains(response, 'مبل راحتی')

    def test_static_sitemap_lists_legal_pages(self):
        # سایت‌مپ تک‌صفحه است؛ همهٔ بخش‌ها در همان /sitemap.xml می‌آیند.
        response = self.client.get('/sitemap.xml')
        self.assertContains(response, '/shop/return-policy/')
        self.assertContains(response, '/shop/terms-of-service/')
