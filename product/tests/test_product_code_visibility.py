# -*- coding: utf-8 -*-
"""r25 — کد محصول (مثل k.33) فقط برای ادمین است.

دستور کاربر: کد محصول به نماینده‌ها و کاربرهای عادی نمایش داده نشود.
فیلد کد فقط در فرم ادمین (product_create/product_edit) رندر می‌شود؛ این
تست‌ها نشتی کد به فروشگاه، پنل نماینده و AJAX سفارش نماینده را قفل می‌کنند.
همچنین: دکمهٔ «مستندات» در صفحهٔ ویرایش باید باشد و «دستورالعمل‌ها» نباید.
"""
from django.contrib.auth.models import Group, User
from django.test import TestCase
from django.urls import reverse

from product.models import Product, ProductCategory


class ProductCodeVisibilityTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.category = ProductCategory.objects.create(name='دستهٔ کد')
        cls.product = Product.objects.create(
            category=cls.category, name='مبل کلاسیک کد', code='k.33', base_price=15000)

        rep_group, _ = Group.objects.get_or_create(name='نماینده')
        cls.representative = User.objects.create_user('rep', password='testpass')
        cls.representative.groups.add(rep_group)

        cls.retail_user = User.objects.create_user('retail', password='testpass')
        cls.superuser = User.objects.create_superuser('boss', password='testpass')

    # ---- فروشگاه: مهمان و کاربر عادی ----
    def test_storefront_home_hides_code(self):
        response = self.client.get(reverse('storefront:home'))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, 'k.33')

    def test_storefront_product_list_hides_code(self):
        self.client.login(username='retail', password='testpass')
        response = self.client.get(reverse('storefront:product_list'))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, 'k.33')

    def test_storefront_product_detail_hides_code(self):
        response = self.client.get(
            reverse('storefront:product_detail', kwargs={'slug': self.product.slug}))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, 'k.33')

    # ---- پنل نماینده ----
    def test_representative_order_form_hides_code(self):
        self.client.login(username='rep', password='testpass')
        response = self.client.get(reverse('customer_create_order'))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, 'k.33')

    def test_representative_ajax_products_hide_code(self):
        self.client.login(username='rep', password='testpass')
        response = self.client.get(
            reverse('ajax_load_products'), {'category': self.category.pk})
        self.assertEqual(response.status_code, 200)
        self.assertNotIn('k.33', response.content.decode('utf-8'))
        for item in response.json():
            self.assertNotIn('code', item)

    def test_representative_blocked_from_product_edit(self):
        self.client.login(username='rep', password='testpass')
        response = self.client.get(reverse('product_edit', args=[self.product.pk]))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, '/orderlist/')

    # ---- ادمین: کد و دکمهٔ مستندات دیده می‌شود ----
    def test_admin_edit_page_shows_code_field(self):
        self.client.login(username='boss', password='testpass')
        response = self.client.get(reverse('product_edit', args=[self.product.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'k.33')

    def test_edit_page_has_docs_button_without_manuals(self):
        self.client.login(username='boss', password='testpass')
        response = self.client.get(reverse('product_edit', args=[self.product.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'مستندات')
        self.assertNotContains(response, 'دستورالعمل‌ها')

    def test_create_page_has_no_docs_button(self):
        """دکمهٔ مستندات فقط در حالت ویرایش معنا دارد؛ در ایجاد محصول نیست."""
        self.client.login(username='boss', password='testpass')
        response = self.client.get(reverse('product_create'))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, 'مستندات')
