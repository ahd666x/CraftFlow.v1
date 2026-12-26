"""r44 — فرم محصول: فیلدهای «درصد قیمت به طول/عرض/ارتفاع» در ثبت و ویرایش.

این فیلدها در r37 حذف شده بودند و کاربر پنل دیگر راهی برای تنظیم
قیمت‌گذاری درصدیِ ابعاد نداشت؛ این تست تضمین می‌کند که از فرم ثبت/ویرایش
ذخیره و خوانده می‌شوند."""
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import Client, TestCase
from django.urls import reverse

from product.models import Product, ProductCategory


class PercentFieldsFormTests(TestCase):
    def setUp(self):
        self.staff = User.objects.create_user(
            username='staffpct', password='pw', is_staff=True, is_superuser=True)
        self.client = Client()
        self.client.login(username='staffpct', password='pw')
        self.category = ProductCategory.objects.create(name='دسته')

    def test_create_page_shows_percent_fields(self):
        response = self.client.get(reverse('product_create'))
        self.assertContains(response, 'name="length_price_percent"')
        self.assertContains(response, 'name="width_price_percent"')
        self.assertContains(response, 'name="height_price_percent"')
        self.assertContains(response, 'درصد قیمت طول')

    def test_create_saves_percent_fields(self):
        response = self.client.post(reverse('product_create'), {
            'category': self.category.id,
            'name': 'کمد درصدی',
            'base_price': '5000000',
            'length': '100', 'width': '60', 'height': '200',
            'dimension_fee': '0',
            'length_price_percent': '0.5',
            'width_price_percent': '1',
            'height_price_percent': '2.25',
            'bom-TOTAL_FORMS': '0',
            'bom-INITIAL_FORMS': '0',
        })
        self.assertRedirects(response, reverse('admin_product_list'))
        product = Product.objects.get(name='کمد درصدی')
        self.assertEqual(product.length_price_percent, Decimal('0.5'))
        self.assertEqual(product.width_price_percent, Decimal('1'))
        self.assertEqual(product.height_price_percent, Decimal('2.25'))

    def test_edit_saves_percent_fields(self):
        product = Product.objects.create(
            category=self.category, name='کمد ویرایش', base_price=1000,
            length=100, width=60, height=200,
        )
        url = reverse('product_edit', args=[product.id])
        response = self.client.post(url, {
            'category': self.category.id,
            'name': 'کمد ویرایش',
            'base_price': '1000',
            'length': '100', 'width': '60', 'height': '200',
            'dimension_fee': '0',
            'length_price_percent': '0.75',
            'bom-TOTAL_FORMS': '0',
            'bom-INITIAL_FORMS': '0',
        })
        self.assertRedirects(response, reverse('admin_product_list'))
        product.refresh_from_db()
        self.assertEqual(product.length_price_percent, Decimal('0.75'))
        self.assertEqual(product.width_price_percent, Decimal('0'))
