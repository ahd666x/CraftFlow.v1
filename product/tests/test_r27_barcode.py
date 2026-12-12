# -*- coding: utf-8 -*-
"""r27 — بارکد خودکار قطعه و سربرگ «مستندات دسته + نام محصول».

- ساخت قطعه بدون بارکد: سرور با الگوی «کد محصول.طولxعرض» می‌سازد (k.33.1920x470).
- ذخیرهٔ محصول: قطعات بدون بارکد خودترمیمی می‌شوند.
- سند محصول: سربرگ همهٔ صفحه‌ها ترکیب دسته + نام است و خط «دسته:/ابعاد/ایستگاه» حذف شده؛
  جدول فرمول ساخت ستون بارکد دارد (HTML و Word).
"""
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from product.models import (
    Material, Part, Product, ProductBOM, ProductCategory,
)
from product.utils import build_part_barcode, fill_missing_barcodes


class BuildBarcodeUnitTests(TestCase):
    def test_with_product_code(self):
        self.assertEqual(build_part_barcode('k.33', '1920', '470'), 'k.33.1920x470')

    def test_without_product_code(self):
        self.assertEqual(build_part_barcode('', '1920', '470'), '1920x470')

    def test_decimal_trailing_zero(self):
        # quantize(0.1) — هم‌خوان با update_barcode_size سمت سرور
        self.assertEqual(build_part_barcode('k.1', Decimal('1200.0'), Decimal('350.06')), 'k.1.1200x350.1')
        self.assertEqual(build_part_barcode('k.1', Decimal('1200.0'), Decimal('350.05')), 'k.1.1200x350')

    def test_missing_dimension(self):
        self.assertEqual(build_part_barcode('k.33', '1920', ''), '')


class AjaxPartBarcodeTests(TestCase):
    """ساخت قطعه از مودال — اگر بارکد خالی بماند سرور می‌سازد."""

    @classmethod
    def setUpTestData(cls):
        cls.superuser = User.objects.create_superuser('boss27', password='testpass')
        cls.category = ProductCategory.objects.create(name='دستهٔ r27')
        cls.material = Material.objects.create(name='متریال r27', thickness=16)
        cls.product = Product.objects.create(
            category=cls.category, name='محصول r27', code='k.44',
            base_price=1000, length=190, width=45, height=40,
        )

    def setUp(self):
        self.client.login(username='boss27', password='testpass')

    def _payload(self, **extra):
        data = {
            'name': 'قطعهٔ r27', 'material': self.material.pk,
            'length': '1920', 'width': '470', 'grain': '', 'pname': '',
            'turn': 'off', 'f26': '', 'f18': '', 'f4': '', 'f5': '',
            'f3': '', 'routing_code': '', 'base_part': '',
        }
        data.update(extra)
        return data

    def test_create_without_f3_uses_product_code(self):
        """بارکد خالی + product_pk → «کد محصول.طولxعرض»."""
        response = self.client.post(reverse('ajax_create_part'), self._payload(product_pk=self.product.pk))
        data = response.json()
        self.assertTrue(data['success'], data)
        part = Part.objects.get(pk=data['id'])
        self.assertEqual(part.f3, 'k.44.1920x470')
        self.assertEqual(data['f3'], 'k.44.1920x470')

    def test_create_without_f3_and_without_product_pk(self):
        """بدون product_pk فقط اندازه در بارکد می‌آید."""
        response = self.client.post(reverse('ajax_create_part'), self._payload())
        data = response.json()
        self.assertTrue(data['success'], data)
        part = Part.objects.get(pk=data['id'])
        self.assertEqual(part.f3, '1920x470')

    def test_create_manual_f3_not_overwritten(self):
        """بارکد دستی کاربر دست‌نخورده می‌ماند."""
        response = self.client.post(reverse('ajax_create_part'), self._payload(f3='MY.9.1'))
        data = response.json()
        self.assertTrue(data['success'], data)
        self.assertEqual(Part.objects.get(pk=data['id']).f3, 'MY.9.1')

    def test_edit_empty_f3_regenerated(self):
        part = Part.objects.create(
            material=self.material, name='قطعهٔ بی‌بارکد', pname='محصول',
            length=Decimal('100.0'), width=Decimal('50.0'))
        response = self.client.post(
            reverse('ajax_edit_part', args=[part.pk]),
            self._payload(name='قطعهٔ بی‌بارکد', product_pk=self.product.pk,
                          length='100', width='50'))
        data = response.json()
        self.assertTrue(data['success'], data)
        part.refresh_from_db()
        self.assertEqual(part.f3, 'k.44.100x50')


class SelfHealBarcodeTests(TestCase):
    """ذخیرهٔ محصول، قطعات بی‌بارکدِ BOM را بارکد می‌دهد."""

    @classmethod
    def setUpTestData(cls):
        cls.superuser = User.objects.create_superuser('boss27c', password='testpass')
        cls.category = ProductCategory.objects.create(name='کنسول')
        cls.material = Material.objects.create(name='متریال r27c', thickness=16)
        cls.product = Product.objects.create(
            category=cls.category, name='فیدان', code='k.33',
            base_price=1000, length=190, width=45, height=40,
        )

    def setUp(self):
        self.client.login(username='boss27c', password='testpass')

    def test_fill_missing_barcodes_helper(self):
        part = Part.objects.create(
            material=self.material, name='قطعهٔ قدیمی', pname='فیدان',
            length=Decimal('1920.0'), width=Decimal('470.0'))
        ProductBOM.objects.create(product=self.product, part=part, quantity=1)
        self.assertEqual(fill_missing_barcodes(self.product), 1)
        part.refresh_from_db()
        self.assertEqual(part.f3, 'k.33.1920x470')

    def test_product_edit_post_fills_missing(self):
        part = Part.objects.create(
            material=self.material, name='قطعهٔ قدیمی ۲', pname='فیدان',
            length=Decimal('900.0'), width=Decimal('300.0'))
        bom = ProductBOM.objects.create(product=self.product, part=part, quantity=1)
        payload = {
            'category': self.category.pk, 'name': 'فیدان', 'code': 'k.33',
            'base_price': '1000', 'length': '190', 'width': '45', 'height': '40',
            'length_price_percent': '0', 'width_price_percent': '0', 'height_price_percent': '0',
            'bom-TOTAL_FORMS': '1', 'bom-INITIAL_FORMS': '1', 'bom-MIN_NUM_FORMS': '0',
            'bom-MAX_NUM_FORMS': '1000',
            'bom-0-id': str(bom.pk), 'bom-0-part': str(part.pk), 'bom-0-quantity': '1',
            'bom-0-color_part': '', 'bom-0-color_material_map': '',
            'bom-0-size_adjustment_rule': '',
        }
        response = self.client.post(reverse('product_edit', args=[self.product.pk]), payload)
        self.assertEqual(response.status_code, 302, 'فرم ویرایش محصول نامعتبر شد')
        part.refresh_from_db()
        self.assertEqual(part.f3, 'k.33.900x300')
