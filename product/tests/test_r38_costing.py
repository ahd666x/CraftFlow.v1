"""
r38 — قیمت‌گذاری حسابدار: مواد مصرفی محصول، موتور هزینه و صفحات قیمت‌گذاری.

پوشش:
    * مدل ProductMaterialRequirement و فیلد قیمت دستی RawMaterial
    * موتور product.costing (قیمت ترکیبی: دستی ← میانگین خرید ← بدون قیمت)
    * ذخیرهٔ مواد مصرفی از فرم ویرایش محصول
    * سه صفحهٔ قیمت‌گذاری + اندپوینت‌های گالری
"""
from decimal import Decimal
from io import BytesIO

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase
from django.urls import reverse

from inventory.models import RawMaterial, RawMaterialCategory, StockMovement
from product.consumables import parse_consumables_json
from product.costing import (
    material_unit_cost,
    product_cost_breakdown,
    product_material_cost,
    purchase_weighted_average,
)
from product.models import (
    Color,
    Material,
    Part,
    Product,
    ProductBOM,
    ProductCategory,
    ProductGalleryImage,
    ProductMaterialRequirement,
    PaintingMaterialRequirement,
    PaintingProcess,
    PaintingStage,
)

User = get_user_model()

try:
    from PIL import Image as PILImage

    PIL_OK = True
except Exception:
    PIL_OK = False


def _make_image(name='g.png'):
    """ساخت فایل تصویر کوچک برای تست بارگذاری."""
    if PIL_OK:
        buf = BytesIO()
        PILImage.new('RGB', (4, 4), 'red').save(buf, format='PNG')
        return SimpleUploadedFile(name, buf.getvalue(), content_type='image/png')
    return SimpleUploadedFile(name, b'not-an-image', content_type='image/png')


class CostingDataMixin:
    """دادهٔ مشترک: دستهٔ انبار، ماده‌ها، دسته/محصول/ورق/چوب/فرمول ساخت."""

    @classmethod
    def setUpTestData(cls):
        cls.staff = User.objects.create_user(
            username='boss', password='pass12345', is_staff=True)
        cls.superuser = User.objects.create_user(
            username='root', password='pass12345',
            is_staff=True, is_superuser=True)

        cls.sheet_cat = RawMaterialCategory.objects.create(name='ورق MDF')
        cls.paint_cat = RawMaterialCategory.objects.create(name='رنگ')
        cls.hw_cat = RawMaterialCategory.objects.create(name='یراق‌آلات')
        cls.wood_cat = RawMaterialCategory.objects.create(name='چوب')

        cls.sheet_raw = RawMaterial.objects.create(
            category=cls.sheet_cat, name='ورق ۱۶میل سفید', unit='m2')
        cls.paint_raw = RawMaterial.objects.create(
            category=cls.paint_cat, name='رنگ سفید', unit='lit')
        cls.hinge_raw = RawMaterial.objects.create(
            category=cls.hw_cat, name='لولا', unit='pcs')
        cls.rail_raw = RawMaterial.objects.create(
            category=cls.hw_cat, name='ریل کشو', unit='pcs')
        cls.wood_raw = RawMaterial.objects.create(
            category=cls.wood_cat, name='چوب راش', unit='m3')

        cls.category = ProductCategory.objects.create(name='کمد')
        cls.product = Product.objects.create(
            category=cls.category, name='کمد دو در', base_price=Decimal('100000000'))
        cls.sheet = Material.objects.create(
            name='۱۶میل سفید', thickness=Decimal('16.0'), raw_material=cls.sheet_raw)
        cls.part = Part.objects.create(
            material=cls.sheet, name='طاق کمد', length=Decimal('1800'),
            width=Decimal('400'), pname='کمد دو در')
        ProductBOM.objects.create(
            product=cls.product, part=cls.part, quantity=2)

        # چوب: مادهٔ اولیهٔ متر مکعبی — حجم قطعه = طول × عرض × ضخامت
        cls.wood = Material.objects.create(
            name='راش ۵۰', thickness=Decimal('50.0'), raw_material=cls.wood_raw)
        cls.wood_part = Part.objects.create(
            material=cls.wood, name='تاج چوبی', length=Decimal('1000'),
            width=Decimal('200'), pname='کمد دو در')
        ProductBOM.objects.create(
            product=cls.product, part=cls.wood_part, quantity=3)

        cls.paint_process = PaintingProcess.objects.create(name='روند رنگ سفید')
        cls.stage = PaintingStage.objects.create(
            process=cls.paint_process, name='روکش', order=1,
            duration_minutes=30)
        PaintingMaterialRequirement.objects.create(
            process=cls.paint_process,
            stage=cls.stage,
            raw_material=cls.paint_raw,
            product=cls.product,
            color_part='بدنه',
            consumption_per_unit=Decimal('0.4'),
        )


class MaterialCostTests(CostingDataMixin, TestCase):
    def test_manual_price_wins(self):
        self.hinge_raw.manual_unit_price = Decimal('35000')
        self.assertEqual(material_unit_cost(self.hinge_raw), Decimal('35000'))

    def test_weighted_average_when_no_manual_price(self):
        StockMovement.objects.create(
            raw_material=self.hinge_raw, movement_type='purchase',
            quantity=Decimal('100'), unit_price=Decimal('30000'))
        StockMovement.objects.create(
            raw_material=self.hinge_raw, movement_type='purchase',
            quantity=Decimal('100'), unit_price=Decimal('40000'))
        self.assertEqual(purchase_weighted_average(self.hinge_raw), Decimal('35000'))
        self.assertEqual(material_unit_cost(self.hinge_raw), Decimal('35000'))

    def test_no_price_sources_yields_none(self):
        self.assertIsNone(material_unit_cost(self.hinge_raw))

    def test_manual_price_overrides_average(self):
        StockMovement.objects.create(
            raw_material=self.hinge_raw, movement_type='purchase',
            quantity=Decimal('50'), unit_price=Decimal('30000'))
        self.hinge_raw.manual_unit_price = Decimal('40000')
        self.assertEqual(material_unit_cost(self.hinge_raw), Decimal('40000'))

    def test_unpriced_purchases_are_ignored(self):
        StockMovement.objects.create(
            raw_material=self.hinge_raw, movement_type='purchase',
            quantity=Decimal('50'), unit_price=None)
        self.assertIsNone(purchase_weighted_average(self.hinge_raw))


class ProductBreakdownTests(CostingDataMixin, TestCase):
    def setUp(self):
        ProductMaterialRequirement.objects.create(
            product=self.product, raw_material=self.hinge_raw,
            consumption_per_unit=Decimal('4'), note='درِ بالا')

    def test_breakdown_groups_and_totals(self):
        # قیمت‌گذاری ترکیبی: ورق با میانگین خرید، چوب/رنگ و لولا با قیمت دستی
        StockMovement.objects.create(
            raw_material=self.sheet_raw, movement_type='purchase',
            quantity=Decimal('10'), unit_price=Decimal('900000'))
        self.paint_raw.manual_unit_price = Decimal('250000')
        self.hinge_raw.manual_unit_price = Decimal('35000')
        self.wood_raw.manual_unit_price = Decimal('200000000')
        self.paint_raw.save(update_fields=['manual_unit_price'])
        self.hinge_raw.save(update_fields=['manual_unit_price'])
        self.wood_raw.save(update_fields=['manual_unit_price'])

        b = product_cost_breakdown(self.product)
        # ورق: ۲ قطعهٔ ۱٫۸م × ۰٫۴م = ۱٫۴۴ متر مربع × ۹۰۰هزار
        self.assertEqual(b['sheets_total'], Decimal('1296000'))
        # چوب: ۳ قطعهٔ ۱م × ۰٫۲م × ۰٫۰۵م = ۰٫۰۳ متر مکعب × ۲۰۰میلیون
        self.assertEqual(b['woods_total'], Decimal('6000000'))
        self.assertEqual(b['paint_total'], Decimal('100000'))   # 0.4 لیتر × ۲۵۰هزار
        self.assertEqual(b['hardware_total'], Decimal('140000'))  # 4 لولا × ۳۵هزار
        self.assertEqual(b['total_cost'], Decimal('7536000'))
        self.assertEqual(b['missing_count'], 0)
        self.assertEqual(b['sale_price'], Decimal('100000000'))
        self.assertEqual(b['margin'], Decimal('92464000'))

    def test_sheet_line_without_warehouse_link_warns(self):
        self.sheet.raw_material = None
        self.sheet.save()
        b = product_cost_breakdown(self.product)
        self.assertEqual(b['sheets_total'], Decimal('0'))
        self.assertTrue(any('متصل نیست' in w for w in b['warnings']))

    def test_missing_prices_count(self):
        b = product_cost_breakdown(self.product)
        self.assertEqual(b['missing_count'], 4)  # ورق + چوب + رنگ + لولا بدون قیمت

    def test_quantity_multiplier(self):
        self.paint_raw.manual_unit_price = Decimal('250000')
        self.wood_raw.manual_unit_price = Decimal('200000000')
        self.paint_raw.save(update_fields=['manual_unit_price'])
        self.wood_raw.save(update_fields=['manual_unit_price'])
        b = product_cost_breakdown(self.product, quantity=3)
        self.assertEqual(b['paint_total'], Decimal('300000'))
        self.assertEqual(b['woods_total'], Decimal('18000000'))  # ۰٫۰۹ متر مکعب × ۲۰۰میلیون
        self.assertEqual(b['sale_price'], Decimal('300000000'))

    def test_product_material_cost_helper(self):
        self.hinge_raw.manual_unit_price = Decimal('35000')
        self.hinge_raw.save(update_fields=['manual_unit_price'])
        self.assertEqual(product_material_cost(self.product), Decimal('140000'))

    def test_sheet_pieces_detail(self):
        """جزئیات قطعات هر نوع ورق: ابعاد، تعداد، مساحت و قیمت هر قطعه."""
        self.sheet_raw.manual_unit_price = Decimal('900000')
        self.sheet_raw.save(update_fields=['manual_unit_price'])
        b = product_cost_breakdown(self.product)

        self.assertEqual(len(b['sheets']), 1)
        line = b['sheets'][0]
        self.assertEqual(line['measure_label'], 'متر مربع')
        self.assertEqual(line['consumption'], Decimal('1.44'))
        piece = line['pieces'][0]
        self.assertEqual(piece['name'], 'طاق کمد')
        self.assertEqual(piece['length'], Decimal('1800'))
        self.assertEqual(piece['width'], Decimal('400'))
        self.assertEqual(piece['qty'], Decimal('2'))
        # مساحت کل قطعه: ۱٫۸م × ۰٫۴م × ۲ = ۱٫۴۴ متر مربع
        self.assertEqual(piece['measure'], Decimal('1.44'))
        self.assertEqual(piece['line_cost'], Decimal('1296000'))

    def test_wood_volume_grouping(self):
        """مادهٔ اولیهٔ متر مکعبی → گروه چوب، با حجم = طول × عرض × ضخامت."""
        self.wood_raw.manual_unit_price = Decimal('200000000')
        self.wood_raw.save(update_fields=['manual_unit_price'])
        b = product_cost_breakdown(self.product)

        self.assertEqual(len(b['woods']), 1)
        self.assertEqual(len(b['sheets']), 1)  # ورق MDF جدا از چوب
        line = b['woods'][0]
        self.assertEqual(line['measure_label'], 'متر مکعب')
        # ۱م × ۰٫۲م × ۰٫۰۵م × ۳ قطعه = ۰٫۰۳ متر مکعب
        self.assertEqual(line['consumption'], Decimal('0.03'))
        piece = line['pieces'][0]
        self.assertEqual(piece['thickness'], Decimal('50.0'))
        self.assertEqual(piece['measure'], Decimal('0.03'))
        self.assertEqual(piece['line_cost'], Decimal('6000000'))

    def test_wood_pieces_scale_with_quantity(self):
        self.wood_raw.manual_unit_price = Decimal('200000000')
        self.wood_raw.save(update_fields=['manual_unit_price'])
        b = product_cost_breakdown(self.product, quantity=2)
        piece = b['woods'][0]['pieces'][0]
        self.assertEqual(piece['qty_total'], Decimal('6'))
        self.assertEqual(piece['measure'], Decimal('0.06'))
        self.assertEqual(piece['line_cost'], Decimal('12000000'))

    def test_non_m2_unit_on_sheet_warns(self):
        self.sheet_raw.unit = 'pcs'
        self.sheet_raw.save(update_fields=['unit'])
        b = product_cost_breakdown(self.product)
        self.assertTrue(any('متر مربع' in w and 'تغییر دهید' in w for w in b['warnings']))

    def test_zero_thickness_wood_warns(self):
        """چوبِ بدون ضخامت → حجم صفر بی‌صدا نباشد؛ هشدار روشن بدهد."""
        self.wood.thickness = Decimal('0')
        self.wood.save(update_fields=['thickness'])
        b = product_cost_breakdown(self.product)
        self.assertTrue(any('ضخامت چوب' in w and 'راش ۵۰' in w for w in b['warnings']))
        # مصرف (حجم) صفر است؛ هزینه هم یا صفر یا «بدون قیمت»
        self.assertEqual(b['woods'][0]['consumption'], Decimal('0'))
        self.assertIn(b['woods'][0]['line_cost'], (Decimal('0'), None))


class ConsumablesParsingTests(TestCase):
    def test_valid_rows(self):
        rows, error = parse_consumables_json(
            '[{"raw_material_id": 3, "consumption_per_unit": "4", "note": "درِ بالا"}]')
        self.assertIsNone(error)
        self.assertEqual(rows[0]['raw_material_id'], 3)
        self.assertEqual(rows[0]['consumption_per_unit'], Decimal('4'))

    def test_invalid_json(self):
        rows, error = parse_consumables_json('not-json')
        self.assertIsNone(rows)
        self.assertIn('نامعتبر', error)

    def test_negative_consumption_rejected(self):
        rows, error = parse_consumables_json(
            '[{"raw_material_id": 1, "consumption_per_unit": "-2"}]')
        self.assertIsNone(rows)
        self.assertIn('منفی', error)

    def test_empty_means_no_rows(self):
        rows, error = parse_consumables_json('')
        self.assertEqual(rows, [])
        self.assertIsNone(error)

    def test_duplicate_materials_deduplicated(self):
        rows, error = parse_consumables_json(
            '[{"raw_material_id": 1, "consumption_per_unit": "2"},'
            '{"raw_material_id": 1, "consumption_per_unit": "5"}]')
        self.assertIsNone(error)
        self.assertEqual(len(rows), 1)


class ProductEditConsumablesTests(CostingDataMixin, TestCase):
    def setUp(self):
        self.client = Client()
        self.client.login(username='root', password='pass12345')
        self.url = reverse('product_edit', args=[self.product.id])

    def _post_payload(self, consumables_json):
        return {
            'category': self.category.id,
            'name': self.product.name,
            'code': self.product.code,
            'base_price': '100000000',
            'length': self.product.length or 100,
            'width': self.product.width or 60,
            'height': self.product.height or 200,
            'length_editable': 'on',
            'width_editable': 'on',
            'height_editable': 'on',
            'dimension_fee': '1000',
            'bom-TOTAL_FORMS': '0',
            'bom-INITIAL_FORMS': '0',
            'consumables_json': consumables_json,
        }

    def test_save_consumable_rows(self):
        payload = self._post_payload(
            '[{"raw_material_id": %d, "consumption_per_unit": "4", "note": "لولا"}]' % self.hinge_raw.id)
        resp = self.client.post(self.url, payload)
        self.assertRedirects(resp, reverse('admin_product_list'))
        req = ProductMaterialRequirement.objects.get(product=self.product)
        self.assertEqual(req.raw_material, self.hinge_raw)
        self.assertEqual(req.consumption_per_unit, Decimal('4'))
        self.assertEqual(req.note, 'لولا')

    def test_update_and_delete_rows(self):
        ProductMaterialRequirement.objects.create(
            product=self.product, raw_material=self.rail_raw,
            consumption_per_unit=Decimal('2'))
        payload = self._post_payload(
            '[{"raw_material_id": %d, "consumption_per_unit": "3", "note": ""}]' % self.hinge_raw.id)
        self.client.post(self.url, payload)
        self.assertFalse(
            ProductMaterialRequirement.objects.filter(
                product=self.product, raw_material=self.rail_raw).exists())
        req = ProductMaterialRequirement.objects.get(
            product=self.product, raw_material=self.hinge_raw)
        self.assertEqual(req.consumption_per_unit, Decimal('3'))

    def test_invalid_consumables_rejected(self):
        payload = self._post_payload('broken-json')
        resp = self.client.post(self.url, payload)
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(ProductMaterialRequirement.objects.exists())

    def test_create_view_supports_consumables(self):
        url = reverse('product_create')
        payload = {
            'category': self.category.id,
            'name': 'کمد سه در',
            'base_price': '50000000',
            'length': '100', 'width': '60', 'height': '200',
            'dimension_fee': '0',
            'bom-TOTAL_FORMS': '0',
            'bom-INITIAL_FORMS': '0',
            'consumables_json': '[{"raw_material_id": %d, "consumption_per_unit": "1"}]' % self.rail_raw.id,
        }
        resp = self.client.post(url, payload)
        self.assertEqual(resp.status_code, 302)
        product = Product.objects.get(name='کمد سه در')
        self.assertEqual(product.material_requirements.count(), 1)

    def test_edit_page_renders_consumables_and_gallery(self):
        resp = self.client.get(self.url)
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'مواد مصرفی')
        self.assertContains(resp, 'consumables-json-input')
        self.assertContains(resp, 'تصاویر گالری')


class PricingPagesTests(CostingDataMixin, TestCase):
    def setUp(self):
        self.client = Client()
        self.client.login(username='boss', password='pass12345')

    def test_list_page(self):
        resp = self.client.get(reverse('pricing_product_list'))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'کمد دو در')

    def test_list_page_filters(self):
        resp = self.client.get(reverse('pricing_product_list'), {'q': 'کمد'})
        self.assertContains(resp, 'کمد دو در')
        resp = self.client.get(reverse('pricing_product_list'), {'q': 'میز'})
        self.assertNotContains(resp, 'کمد دو در')

    def test_detail_page_shows_all_four_groups(self):
        ProductMaterialRequirement.objects.create(
            product=self.product, raw_material=self.hinge_raw,
            consumption_per_unit=Decimal('4'), note='لولا درِ بالا')
        self.hinge_raw.manual_unit_price = Decimal('35000')
        self.hinge_raw.save(update_fields=['manual_unit_price'])

        resp = self.client.get(reverse('pricing_product_detail', args=[self.product.id]))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'ورق‌های MDF')
        self.assertContains(resp, 'چوب‌ها')
        self.assertContains(resp, 'یراق‌آلات')
        self.assertContains(resp, 'مواد نقاشی')
        self.assertContains(resp, 'لولا')
        self.assertContains(resp, 'قیمت دستی')

    def test_detail_page_cards_and_piece_details(self):
        """کارت‌های بالای صفحه فقط جمع هزینهٔ چهار بخش + جزئیات قطعات."""
        StockMovement.objects.create(
            raw_material=self.sheet_raw, movement_type='purchase',
            quantity=Decimal('10'), unit_price=Decimal('900000'))

        resp = self.client.get(reverse('pricing_product_detail', args=[self.product.id]))
        self.assertEqual(resp.status_code, 200)
        # کارت‌های جمع هزینهٔ هر بخش
        self.assertContains(resp, 'جمع ورق‌ها')
        self.assertContains(resp, 'جمع چوب‌ها')
        self.assertContains(resp, 'جمع یراق')
        self.assertContains(resp, 'جمع مواد نقاشی')
        self.assertContains(resp, 'جمع کل هزینهٔ مواد')
        # هیچ کارت قیمت فروش/حاشیه در بالای صفحه نیست
        self.assertNotContains(resp, 'حاشیه (فروش − مواد)')
        # جزئیات قطعات: نام قطعه و ستون‌های ابعاد در جدول قابل‌باز شدن
        self.assertContains(resp, 'طاق کمد')
        self.assertContains(resp, 'تاج چوبی')
        self.assertContains(resp, 'طول (میلی‌متر)')
        self.assertContains(resp, 'مساحت کل (متر مربع)')
        self.assertContains(resp, 'حجم کل (متر مکعب)')
        self.assertContains(resp, 'material-toggle')

    def test_detail_page_without_price_shows_warning(self):
        resp = self.client.get(reverse('pricing_product_detail', args=[self.product.id]))
        self.assertContains(resp, 'بدون قیمت')

    def test_materials_page_updates_manual_price(self):
        url = reverse('pricing_material_prices')
        resp = self.client.get(url)
        self.assertContains(resp, 'لولا')

        resp = self.client.post(url, {
            'material_id': self.hinge_raw.id,
            'manual_unit_price': '35000',
        })
        self.assertRedirects(resp, url)
        self.hinge_raw.refresh_from_db()
        self.assertEqual(self.hinge_raw.manual_unit_price, Decimal('35000'))

    def test_materials_page_clears_manual_price(self):
        self.hinge_raw.manual_unit_price = Decimal('35000')
        self.hinge_raw.save(update_fields=['manual_unit_price'])
        url = reverse('pricing_material_prices')
        self.client.post(url, {
            'material_id': self.hinge_raw.id,
            'manual_unit_price': '',
        })
        self.hinge_raw.refresh_from_db()
        self.assertIsNone(self.hinge_raw.manual_unit_price)

    def test_login_required_for_anonymous(self):
        self.client.logout()
        resp = self.client.get(reverse('pricing_product_list'))
        self.assertEqual(resp.status_code, 302)


class ProductImageAndGalleryTests(CostingDataMixin, TestCase):
    def setUp(self):
        self.client = Client()
        self.client.login(username='root', password='pass12345')
        self.edit_url = reverse('product_edit', args=[self.product.id])

    def test_product_image_upload_via_form(self):
        payload = {
            'category': self.category.id,
            'name': self.product.name,
            'base_price': '100000000',
            'length': '100', 'width': '60', 'height': '200',
            'dimension_fee': '1000',
            'bom-TOTAL_FORMS': '0',
            'bom-INITIAL_FORMS': '0',
            'consumables_json': '[]',
            'image': _make_image('main.png'),
        }
        resp = self.client.post(self.edit_url, payload)
        self.assertRedirects(resp, reverse('admin_product_list'))
        self.product.refresh_from_db()
        self.assertTrue(self.product.image)
        self.product.image.delete(save=False)

    def test_gallery_upload_endpoint(self):
        url = reverse('gallery_upload', args=[self.product.id])
        resp = self.client.post(url, {'images': _make_image('a.png')})
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertTrue(data['ok'])
        self.assertEqual(len(data['created']), 1)
        self.assertEqual(self.product.gallery_images.count(), 1)

    def test_gallery_upload_requires_files(self):
        url = reverse('gallery_upload', args=[self.product.id])
        resp = self.client.post(url, {})
        self.assertEqual(resp.status_code, 400)

    def test_gallery_update_endpoint(self):
        img = ProductGalleryImage.objects.create(
            product=self.product, image=_make_image('b.png'))
        url = reverse('gallery_update', args=[self.product.id, img.id])
        resp = self.client.post(url, {
            'alt_text': 'نمای درب',
            'is_active': 'false',
            'sort_order': '3',
        })
        self.assertEqual(resp.status_code, 200)
        img.refresh_from_db()
        self.assertEqual(img.alt_text, 'نمای درب')
        self.assertFalse(img.is_active)
        self.assertEqual(img.sort_order, 3)
        img.image.delete(save=False)

    def test_gallery_delete_endpoint(self):
        img = ProductGalleryImage.objects.create(
            product=self.product, image=_make_image('c.png'))
        url = reverse('gallery_delete', args=[self.product.id, img.id])
        resp = self.client.post(url)
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(
            ProductGalleryImage.objects.filter(pk=img.pk).exists())

    def test_gallery_endpoints_reject_wrong_product(self):
        other = Product.objects.create(
            category=self.category, name='محصول دیگر', base_price=1)
        img = ProductGalleryImage.objects.create(
            product=self.product, image=_make_image('d.png'))
        url = reverse('gallery_delete', args=[other.id, img.id])
        resp = self.client.post(url)
        self.assertEqual(resp.status_code, 404)
        img.image.delete(save=False)
