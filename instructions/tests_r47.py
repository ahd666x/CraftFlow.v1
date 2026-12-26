# -*- coding: utf-8 -*-
"""r47 — مستندات کامل محصول و حذف ستون حاشیه از لیست قیمت.

پوشش:
    * حذف ستون «حاشیه» از pricing_list (سرستون، سلول و کلیدهای ویو)
    * شناسنامهٔ محصول در مستندات: مشخصات، توضیحات، گالری
    * ابعاد و قیمت‌گذاری: محورها، قابلیت تغییر، درصد هر سانتی‌متر، مبلغ ثابت
    * یراق‌آلات/مواد نقاشی/جمع هزینهٔ مواد — همان اعداد موتور costing
    * هم‌محتوایی خروجی Word با HTML
"""
import io
import zipfile
from decimal import Decimal

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse

from instructions.tests import _base_data
from inventory.models import RawMaterial, RawMaterialCategory
from product.costing import product_cost_breakdown
from product.models import (
    PaintingMaterialRequirement,
    PaintingProcess,
    PaintingStage,
    Product,
    ProductGalleryImage,
    ProductMaterialRequirement,
)

try:
    from PIL import Image as PILImage

    PIL_OK = True
except Exception:
    PIL_OK = False


def _make_image(name='g47.png'):
    """ساخت فایل تصویر کوچک برای تست گالری."""
    if PIL_OK:
        buf = io.BytesIO()
        PILImage.new('RGB', (4, 4), 'red').save(buf, format='PNG')
        return SimpleUploadedFile(name, buf.getvalue(), content_type='image/png')
    return SimpleUploadedFile(name, b'not-an-image', content_type='image/png')


def _docx_text(response):
    body = b''.join(response.streaming_content)
    with zipfile.ZipFile(io.BytesIO(body)) as zf:
        return zf.read('word/document.xml').decode('utf-8')


class PricingListMarginTests(TestCase):
    """ستون «حاشیه» از لیست قیمت تولید حذف شد — فقط هزینهٔ مواد و قیمت فروش."""

    @classmethod
    def setUpTestData(cls):
        _base_data(cls)
        cls.staff = User.objects.create_user('staff47a', password='x', is_staff=True)

    def setUp(self):
        self.client.force_login(self.staff)
        self.url = reverse('pricing_product_list')

    def test_margin_column_removed(self):
        body = self.client.get(self.url).content.decode()
        self.assertNotIn('حاشیه', body)
        self.assertIn('قیمت فروش', body)
        self.assertIn('جمع هزینهٔ مواد', body)

    def test_rows_have_no_margin_keys(self):
        resp = self.client.get(self.url)
        row = resp.context['rows'][0]
        self.assertNotIn('margin', row)
        self.assertNotIn('margin_percent', row)
        self.assertIn('sale_price', row)

    def test_empty_list_colspan_is_nine(self):
        resp = self.client.get(self.url, {'q': 'ناموجود-۴۷'})
        body = resp.content.decode()
        self.assertIn('colspan="9"', body)
        self.assertNotIn('colspan="10"', body)


class IdentityDocTests(TestCase):
    """شناسنامهٔ محصول: مشخصات پایه، توضیحات، ابعاد و قیمت‌گذاری، گالری."""

    @classmethod
    def setUpTestData(cls):
        _base_data(cls)
        cls.staff = User.objects.create_user('staff47b', password='x', is_staff=True)
        cls.product.code = 'FID-101'
        cls.product.color = 'بلوط طبیعی'
        cls.product.description = 'میز ناهارخوری هشت نفره با پایهٔ چوبی.'
        cls.product.length = 200
        cls.product.width = 90
        cls.product.height = 75
        cls.product.width_editable = False
        cls.product.length_price_percent = Decimal('1.5')
        cls.product.dimension_fee = Decimal('1000')
        cls.product.base_price = Decimal('25000000')
        cls.product.save()

    def setUp(self):
        self.client.force_login(self.staff)
        self.url = reverse('instructions:product_doc', args=[self.product.id])

    def test_facts_table(self):
        body = self.client.get(self.url).content.decode()
        self.assertIn('شناسنامهٔ محصول', body)
        self.assertIn('FID-101', body)
        self.assertIn('بلوط طبیعی', body)
        self.assertIn('200x90x75 سانتی‌متر', body)
        self.assertIn('25,000,000 ریال', body)
        self.assertIn('میز ناهارخوری', body)

    def test_dims_and_fixed_axis(self):
        body = self.client.get(self.url).content.decode()
        self.assertIn('ابعاد و قیمت‌گذاری', body)
        self.assertIn('قابل‌تغییر', body)
        self.assertIn('ثابت', body)
        self.assertIn('مبلغ ثابت ابعاد بزرگ‌تر', body)
        self.assertIn('1,000', body)

    def test_percent_shown_for_editable_axis(self):
        body = self.client.get(self.url).content.decode()
        self.assertIn('1.5٪', body)

    def test_bare_product_has_no_identity_section(self):
        bare = Product.objects.create(category=self.category, name='محصول خالی ۴۷')
        body = self.client.get(
            reverse('instructions:product_doc', args=[bare.id])).content.decode()
        self.assertNotIn('شناسنامهٔ محصول', body)
        self.assertNotIn('ابعاد و قیمت‌گذاری', body)

    def test_info_sections_marked_doc_info(self):
        """بخش‌های اطلاعاتی کلاس doc-info دارند تا فیلتر چیپ‌ها آن‌ها را مخفی نکند."""
        body = self.client.get(self.url).content.decode()
        self.assertIn('class="station doc-info"', body)

    def test_gallery_images_listed(self):
        img = ProductGalleryImage.objects.create(
            product=self.product, image=_make_image('gal47.png'), alt_text='نمای درب')
        try:
            body = self.client.get(self.url).content.decode()
            self.assertIn(img.image.url, body)
            self.assertIn('نمای درب', body)
        finally:
            img.image.delete(save=False)
            img.delete()


class CostingDocTests(TestCase):
    """یراق/نقاشی/جمع هزینه در مستندات — همان اعداد موتور costing."""

    @classmethod
    def setUpTestData(cls):
        _base_data(cls)
        cls.staff = User.objects.create_user('staff47c', password='x', is_staff=True)
        hw_cat = RawMaterialCategory.objects.create(name='یراق ۴۷')
        cls.hinge_raw = RawMaterial.objects.create(
            category=hw_cat, name='لولا ۴۷', unit='pcs',
            manual_unit_price=Decimal('35000'))
        paint_cat = RawMaterialCategory.objects.create(name='رنگ ۴۷')
        cls.paint_raw = RawMaterial.objects.create(
            category=paint_cat, name='رنگ سفید ۴۷', unit='lit',
            manual_unit_price=Decimal('250000'))
        ProductMaterialRequirement.objects.create(
            product=cls.product, raw_material=cls.hinge_raw,
            consumption_per_unit=Decimal('4'))
        process = PaintingProcess.objects.create(name='روند ۴۷')
        stage = PaintingStage.objects.create(
            process=process, name='روکش', order=1, duration_minutes=30)
        PaintingMaterialRequirement.objects.create(
            process=process, stage=stage, raw_material=cls.paint_raw,
            product=cls.product, color_part='بدنه',
            consumption_per_unit=Decimal('0.4'))

    def setUp(self):
        self.client.force_login(self.staff)
        self.url = reverse('instructions:product_doc', args=[self.product.id])

    def test_hardware_rows(self):
        body = self.client.get(self.url).content.decode()
        self.assertIn('یراق‌آلات و ملزومات مونتاژ', body)
        self.assertIn('لولا ۴۷', body)
        self.assertIn('140,000', body)  # 4 عدد × 35,000

    def test_paint_rows(self):
        body = self.client.get(self.url).content.decode()
        self.assertIn('مواد نقاشی', body)
        self.assertIn('رنگ سفید ۴۷', body)
        self.assertIn('100,000', body)  # 0.4 لیتر × 250,000

    def test_totals_match_engine(self):
        b = product_cost_breakdown(self.product)
        body = self.client.get(self.url).content.decode()
        self.assertIn('جمع هزینهٔ مواد', body)
        self.assertIn('جمع کل', body)
        self.assertIn(f'{int(b["total_cost"]):,}', body)
        self.assertIn(f'{int(b["hardware_total"]):,}', body)

    def test_no_costing_section_when_empty(self):
        bare = Product.objects.create(category=self.category, name='بی‌مواد ۴۷')
        body = self.client.get(
            reverse('instructions:product_doc', args=[bare.id])).content.decode()
        self.assertNotIn('جمع هزینهٔ مواد', body)
        self.assertNotIn('یراق‌آلات و ملزومات مونتاژ', body)

    def test_missing_price_flagged(self):
        self.hinge_raw.manual_unit_price = None
        self.hinge_raw.save(update_fields=['manual_unit_price'])
        try:
            body = self.client.get(self.url).content.decode()
            self.assertIn('بدون قیمت', body)
            self.assertIn('ردیف بدون قیمت', body)
        finally:
            self.hinge_raw.manual_unit_price = Decimal('35000')
            self.hinge_raw.save(update_fields=['manual_unit_price'])


class DocxContentTests(TestCase):
    """خروجی Word هم‌محتوا با HTML — شناسنامه، ابعاد، یراق و جمع هزینه."""

    @classmethod
    def setUpTestData(cls):
        _base_data(cls)
        cls.staff = User.objects.create_user('staff47d', password='x', is_staff=True)
        cls.product.code = 'FID-101'
        cls.product.length = 200
        cls.product.width = 90
        cls.product.height = 75
        cls.product.length_price_percent = Decimal('1.5')
        cls.product.dimension_fee = Decimal('1000')
        cls.product.base_price = Decimal('25000000')
        cls.product.save()
        hw_cat = RawMaterialCategory.objects.create(name='یراق ورد ۴۷')
        cls.hinge_raw = RawMaterial.objects.create(
            category=hw_cat, name='لولا ورد', unit='pcs',
            manual_unit_price=Decimal('35000'))
        ProductMaterialRequirement.objects.create(
            product=cls.product, raw_material=cls.hinge_raw,
            consumption_per_unit=Decimal('4'))

    def setUp(self):
        self.client.force_login(self.staff)
        self.url = reverse('instructions:product_doc_docx', args=[self.product.id])

    def test_docx_identity_and_dims(self):
        xml = _docx_text(self.client.get(self.url))
        self.assertIn('شناسنامهٔ محصول', xml)
        self.assertIn('FID-101', xml)
        self.assertIn('25,000,000 ریال', xml)
        self.assertIn('ابعاد و قیمت‌گذاری', xml)
        self.assertIn('قابل‌تغییر', xml)
        self.assertIn('مبلغ ثابت ابعاد بزرگ‌تر', xml)
        self.assertIn('1,000', xml)

    def test_docx_costing_tables(self):
        xml = _docx_text(self.client.get(self.url))
        self.assertIn('یراق‌آلات و ملزومات مونتاژ', xml)
        self.assertIn('لولا ورد', xml)
        self.assertIn('140,000', xml)
        self.assertIn('جمع هزینهٔ مواد', xml)
        self.assertIn('جمع کل', xml)

    def test_docx_gallery_picture(self):
        img = ProductGalleryImage.objects.create(
            product=self.product, image=_make_image('w47.png'))
        try:
            xml = _docx_text(self.client.get(self.url))
            self.assertIn('شناسنامهٔ محصول', xml)
            self.assertIn('blip', xml)  # تصویر درج شده است
        finally:
            img.image.delete(save=False)
            img.delete()

    def test_docx_bare_product_has_no_new_sections(self):
        bare = Product.objects.create(category=self.category, name='خالی ورد ۴۷')
        xml = _docx_text(self.client.get(
            reverse('instructions:product_doc_docx', args=[bare.id])))
        self.assertNotIn('شناسنامهٔ محصول', xml)
        self.assertNotIn('ابعاد و قیمت‌گذاری', xml)
        self.assertNotIn('جمع هزینهٔ مواد', xml)
