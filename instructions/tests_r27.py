# -*- coding: utf-8 -*-
"""r27 — سربرگ «مستندات دسته + نام محصول»، حذف خط متا و ستون بارکد در فرمول ساخت."""
import io
import zipfile

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from instructions.tests import _base_data
from product.models import Part, ProductBOM


def _docx_text(response):
    body = b''.join(response.streaming_content)
    with zipfile.ZipFile(io.BytesIO(body)) as zf:
        return zf.read('word/document.xml').decode('utf-8')


class ProductDocHeaderTests(TestCase):
    """سربرگ همهٔ صفحه‌ها: «مستندات دسته نام» — بدون خط متا."""

    @classmethod
    def setUpTestData(cls):
        _base_data(cls)
        cls.staff = User.objects.create_user('staff27', password='x', is_staff=True)

    def setUp(self):
        self.client.force_login(self.staff)
        self.url = reverse('instructions:product_doc', args=[self.product.id])

    def test_header_has_category_and_name(self):
        body = self.client.get(self.url).content.decode()
        self.assertIn('مستندات', body)
        self.assertIn('میزتلویزیون', body)
        self.assertIn('میز فیدان', body)

    def test_meta_line_removed(self):
        # r47: جدول شناسنامهٔ محصول اضافه شد؛ «ابعاد پیش‌فرض» حالا سرستون آن است
        # (میراث حذف خط متا فقط برای «دسته:» و «ایستگاه،» برقرار می‌ماند).
        body = self.client.get(self.url).content.decode()
        self.assertIn('شناسنامهٔ محصول', body)
        self.assertNotIn('دسته:', body)
        self.assertNotIn('ایستگاه،', body)

    def test_editor_header_combination(self):
        body = self.client.get(
            reverse('instructions:product_editor', args=[self.product.id])
        ).content.decode()
        self.assertIn('مستندات', body)
        self.assertIn('میزتلویزیون', body)

    def test_browser_row_combination(self):
        body = self.client.get(reverse('instructions:browser')).content.decode()
        self.assertIn('میزتلویزیون', body)


class BomBarcodeColumnTests(TestCase):
    """جدول فرمول ساخت — ستون بارکد در HTML و Word."""

    @classmethod
    def setUpTestData(cls):
        _base_data(cls)
        cls.staff = User.objects.create_user('staff27b', password='x', is_staff=True)
        cls.part = Part.objects.create(
            name='طول کف', material=cls.mdf_raw, pname='میز فیدان',
            length=1920, width=470)
        cls.part.f3 = 'k.1.1920x470'
        cls.part.save()
        ProductBOM.objects.create(product=cls.product, part=cls.part, quantity=1)

    def setUp(self):
        self.client.force_login(self.staff)

    def test_html_shows_barcode(self):
        body = self.client.get(
            reverse('instructions:product_doc', args=[self.product.id])
        ).content.decode()
        self.assertIn('بارکد', body)
        self.assertIn('k.1.1920x470', body)

    def test_docx_shows_barcode_and_combined_title(self):
        resp = self.client.get(
            reverse('instructions:product_doc_docx', args=[self.product.id]))
        self.assertEqual(resp.status_code, 200)
        xml = _docx_text(resp)
        self.assertIn('k.1.1920x470', xml)
        self.assertIn('بارکد', xml)
        self.assertIn('مستندات میزتلویزیون میز فیدان', xml)
        # r47: شناسنامهٔ محصول در Word هم هست؛ ممنوعیت «دسته:» برقرار است.
        self.assertIn('شناسنامهٔ محصول', xml)
        self.assertNotIn('دسته:', xml)
