# -*- coding: utf-8 -*-
"""r26 — مودال قطعه و ردیف BOM.

- ساخت قطعهٔ جدید بدون «مسیر تولید» باید موفق شود (قبلاً required بود و
  کل ثبت قطعه شکست می‌خورد — باگ «قطعه اضافه نمیشه»).
- نام محصول (pname) خالی → نام قطعه.
- تعداد ردیف BOM خالی → ۱.
- صفحهٔ ویرایش محصول بدون متن راهنما (placeholder) رندر می‌شود — اصل کاربر.
"""
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from product.models import Material, Part, Product, ProductBOM, ProductCategory


class PartModalAjaxTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.superuser = User.objects.create_superuser('boss26', password='testpass')
        cls.category = ProductCategory.objects.create(name='دستهٔ r26')
        cls.material = Material.objects.create(name='متریال r26', thickness=16)

    def setUp(self):
        self.client.login(username='boss26', password='testpass')

    def _part_payload(self, **extra):
        data = {
            'name': 'قطعهٔ تست',
            'material': self.material.pk,
            'length': '1920',
            'width': '470',
            'grain': '',
            'pname': '',
            'turn': 'off',
            'f26': '', 'f18': '', 'f4': '', 'f5': '',
            'f3': 'k.33.1920x470',
            'routing_code': '',
            'base_part': '',
        }
        data.update(extra)
        return data

    def test_create_part_without_routing_code(self):
        """مسیر تولید خالی نباید ثبت قطعه را بشکند (باگ r24)."""
        response = self.client.post(reverse('ajax_create_part'), self._part_payload())
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertTrue(data['success'], data)
        part = Part.objects.get(pk=data['id'])
        self.assertEqual(part.routing_code, '')

    def test_create_part_pname_falls_back_to_name(self):
        response = self.client.post(reverse('ajax_create_part'), self._part_payload())
        data = response.json()
        self.assertTrue(data['success'], data)
        part = Part.objects.get(pk=data['id'])
        self.assertEqual(part.pname, 'قطعهٔ تست')
        self.assertEqual(part.f2, 'قطعهٔ تست')

    def test_edit_part_without_routing_code(self):
        part = Part.objects.create(
            material=self.material, name='قطعهٔ قدیمی', pname='محصول',
            length=Decimal('100.0'), width=Decimal('50.0'), routing_code='cut')
        response = self.client.post(
            reverse('ajax_edit_part', args=[part.pk]),
            self._part_payload(name='قطعهٔ ویرایش', routing_code=''))
        data = response.json()
        self.assertTrue(data['success'], data)
        part.refresh_from_db()
        self.assertEqual(part.routing_code, '')
        self.assertEqual(part.name, 'قطعهٔ ویرایش')


class BOMQuantityDefaultTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.superuser = User.objects.create_superuser('boss26b', password='testpass')
        cls.category = ProductCategory.objects.create(name='دستهٔ تعداد')
        cls.material = Material.objects.create(name='متریال تعداد', thickness=16)
        cls.product = Product.objects.create(
            category=cls.category, name='محصول تعداد', code='k.33',
            base_price=100000, length=1900, width=460)
        cls.part = Part.objects.create(
            material=cls.material, name='قطعهٔ تعداد', pname='محصول تعداد',
            length=Decimal('500.0'), width=Decimal('300.0'), routing_code='cut')

    def setUp(self):
        self.client.login(username='boss26b', password='testpass')

    def _edit_payload(self, bom_quantity):
        return {
            'category': self.category.pk,
            'name': self.product.name,
            'code': 'k.33',
            'base_price': '100000',
            'length': '1900', 'width': '460', 'height': '',
            'length_editable': 'on', 'width_editable': 'on', 'height_editable': 'on',
            'length_price_percent': '0', 'width_price_percent': '0', 'height_price_percent': '0',
            'bom-TOTAL_FORMS': '1', 'bom-INITIAL_FORMS': '0',
            'bom-MIN_NUM_FORMS': '0', 'bom-MAX_NUM_FORMS': '1000',
            'bom-0-part': str(self.part.pk),
            'bom-0-quantity': bom_quantity,
            'bom-0-color_part': '',
            'bom-0-size_adjustment_rule': '',
            'bom-0-color_material_map': '',
        }

    def test_empty_quantity_saved_as_one(self):
        response = self.client.post(
            reverse('product_edit', args=[self.product.pk]), self._edit_payload(''))
        self.assertEqual(response.status_code, 302)
        bom = ProductBOM.objects.get(product=self.product)
        self.assertEqual(bom.quantity, 1)

    def test_zero_quantity_rejected(self):
        response = self.client.post(
            reverse('product_edit', args=[self.product.pk]), self._edit_payload('0'))
        self.assertEqual(response.status_code, 200)  # فرم رد می‌شود
        self.assertFalse(ProductBOM.objects.filter(product=self.product).exists())


class NoHelpTextTests(TestCase):
    """اصل کاربر: درون هیچ فیلدی متن راهنما نباشد."""

    @classmethod
    def setUpTestData(cls):
        cls.superuser = User.objects.create_superuser('boss26c', password='testpass')
        cls.category = ProductCategory.objects.create(name='دستهٔ راهنما')
        cls.product = Product.objects.create(
            category=cls.category, name='محصول راهنما', code='k.33', base_price=100000)

    def setUp(self):
        self.client.login(username='boss26c', password='testpass')

    def test_product_code_has_no_help_text(self):
        self.assertFalse(Product._meta.get_field('code').help_text)
        self.assertFalse(ProductBOM._meta.get_field('size_adjustment_rule').help_text)

    def test_edit_page_has_no_placeholder(self):
        response = self.client.get(reverse('product_edit', args=[self.product.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertNotIn('placeholder=', response.content.decode('utf-8'))

    def test_create_page_has_no_placeholder(self):
        response = self.client.get(reverse('product_create'))
        self.assertEqual(response.status_code, 200)
        self.assertNotIn('placeholder=', response.content.decode('utf-8'))
