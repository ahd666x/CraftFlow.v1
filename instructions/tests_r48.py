# -*- coding: utf-8 -*-
"""r48 — اصلاح‌های بازخورد صفحهٔ محصول.

پوشش:
    * تیتر صفحه و Word فقط «دسته + نام» است — کلمهٔ «مستندات» حذف شد
    * «فرمول ساخت» → «ابعاد برش» و ستون «مسیر» → «مراحل» (HTML و Word)
    * دستورالعمل‌های ایستگاه‌ها همیشه بعد از بخش‌های اطلاعاتی می‌آیند
"""
import io
import zipfile
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from instructions.models import WorkInstruction
from instructions.tests import _base_data
from instructions.tests_r47 import _make_image
from inventory.models import RawMaterial, RawMaterialCategory
from product.models import (
    Part,
    ProductBOM,
    ProductGalleryImage,
    ProductMaterialRequirement,
)


def _docx_text(response):
    body = b''.join(response.streaming_content)
    with zipfile.ZipFile(io.BytesIO(body)) as zf:
        return zf.read('word/document.xml').decode('utf-8')


class DocTitleTests(TestCase):
    """تیتر صفحه و Word فقط «دسته + نام» است — کلمهٔ «مستندات» حذف شد."""

    @classmethod
    def setUpTestData(cls):
        _base_data(cls)
        cls.staff = User.objects.create_user('staff48a', password='x', is_staff=True)

    def setUp(self):
        self.client.force_login(self.staff)
        self.url = reverse('instructions:product_doc', args=[self.product.id])

    def test_html_title_and_header_without_doc_word(self):
        body = self.client.get(self.url).content.decode()
        self.assertNotIn('مستندات', body)
        self.assertIn('<title>میزتلویزیون میز فیدان</title>', body)
        self.assertIn('<h1>', body)

    def test_docx_title_without_doc_word(self):
        xml = _docx_text(self.client.get(
            reverse('instructions:product_doc_docx', args=[self.product.id])))
        self.assertNotIn('مستندات', xml)
        self.assertIn('میزتلویزیون میز فیدان', xml)


class BomSectionRenameTests(TestCase):
    """«فرمول ساخت» → «ابعاد برش» و ستون «مسیر» → «مراحل» در HTML و Word."""

    @classmethod
    def setUpTestData(cls):
        _base_data(cls)
        cls.staff = User.objects.create_user('staff48b', password='x', is_staff=True)
        cls.part = Part.objects.create(
            name='طول کف', material=cls.mdf_raw, pname='میز فیدان',
            length=1920, width=470)
        cls.part.f3 = 'k.48.1920x470'
        cls.part.save()
        ProductBOM.objects.create(product=cls.product, part=cls.part, quantity=1)

    def setUp(self):
        self.client.force_login(self.staff)

    def test_html_uses_new_labels(self):
        body = self.client.get(
            reverse('instructions:product_doc', args=[self.product.id])
        ).content.decode()
        self.assertIn('ابعاد برش', body)
        self.assertNotIn('فرمول ساخت', body)
        self.assertIn('مراحل', body)
        self.assertNotIn('مسیر', body)
        self.assertIn('k.48.1920x470', body)

    def test_docx_uses_new_labels(self):
        xml = _docx_text(self.client.get(
            reverse('instructions:product_doc_docx', args=[self.product.id])))
        self.assertIn('ابعاد برش', xml)
        self.assertNotIn('فرمول ساخت', xml)
        self.assertIn('مراحل', xml)
        self.assertNotIn('مسیر', xml)


class SectionOrderTests(TestCase):
    """دستورالعمل‌های ایستگاه‌ها آخرِ سند می‌آیند — بعد از ابعاد برش و هزینهٔ مواد."""

    @classmethod
    def setUpTestData(cls):
        _base_data(cls)
        cls.staff = User.objects.create_user('staff48c', password='x', is_staff=True)
        cls.product.length = 200
        cls.product.length_editable = True
        cls.product.length_price_percent = Decimal('1.5')
        cls.product.save()
        part = Part.objects.create(
            name='طول کف', material=cls.mdf_raw, pname='میز فیدان',
            length=1920, width=470)
        ProductBOM.objects.create(product=cls.product, part=part, quantity=1)
        hw_cat = RawMaterialCategory.objects.create(name='یراق ۴۸')
        hinge = RawMaterial.objects.create(
            category=hw_cat, name='لولا ۴۸', unit='pcs',
            manual_unit_price=Decimal('35000'))
        ProductMaterialRequirement.objects.create(
            product=cls.product, raw_material=hinge, consumption_per_unit=Decimal('4'))
        WorkInstruction.objects.create(
            product=cls.product, station='pvc', kind=WorkInstruction.KIND_STEP,
            title='نوارکاری طبق نقشهٔ ۴۸')

    def setUp(self):
        self.client.force_login(self.staff)

    def test_stations_after_info_in_html(self):
        body = self.client.get(
            reverse('instructions:product_doc', args=[self.product.id])
        ).content.decode()
        self.assertLess(body.index('ابعاد برش'), body.index('نوارکاری طبق نقشهٔ ۴۸'))
        self.assertLess(body.index('جمع هزینهٔ مواد'), body.index('نوارکاری طبق نقشهٔ ۴۸'))
        self.assertLess(body.index('ابعاد و قیمت‌گذاری'), body.index('ابعاد برش'))

    def test_stations_after_info_in_docx(self):
        xml = _docx_text(self.client.get(
            reverse('instructions:product_doc_docx', args=[self.product.id])))
        self.assertLess(xml.index('ابعاد برش'), xml.index('نوارکاری طبق نقشهٔ ۴۸'))
        self.assertLess(xml.index('جمع هزینهٔ مواد'), xml.index('نوارکاری طبق نقشهٔ ۴۸'))


class GalleryNotRenderedTests(TestCase):
    """عکس گالری محصول در هیچ خروجیِ مستندات رندر نمی‌شود."""

    @classmethod
    def setUpTestData(cls):
        _base_data(cls)
        cls.staff = User.objects.create_user('staff48d', password='x', is_staff=True)
        cls.img = ProductGalleryImage.objects.create(
            product=cls.product, image=_make_image('gal48.png'), alt_text='نمای درب ۴۸')

    @classmethod
    def tearDownClass(cls):
        cls.img.image.delete(save=False)
        cls.img.delete()
        super().tearDownClass()

    def setUp(self):
        self.client.force_login(self.staff)

    def test_gallery_not_in_html(self):
        body = self.client.get(
            reverse('instructions:product_doc', args=[self.product.id])
        ).content.decode()
        self.assertNotIn(self.img.image.url, body)
        self.assertNotIn('نمای درب ۴۸', body)

    def test_gallery_not_in_docx(self):
        xml = _docx_text(self.client.get(
            reverse('instructions:product_doc_docx', args=[self.product.id])))
        self.assertNotIn('شناسنامهٔ محصول', xml)
        self.assertNotIn('نمای درب ۴۸', xml)
