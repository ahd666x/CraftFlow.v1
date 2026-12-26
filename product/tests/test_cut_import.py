"""r43: ایمپورت فایل برش (CUT) — ساخت مستقیم قطعات محصول از فایل اره.

ورودی همان خروجی r42 است (نام فایل = نام متریال)، پس رفت‌وبرگشت کامل
دارد: از یک محصول فایل برش بگیر، روی محصولی دیگر برگردان — قطعات باید
دوباره ساخته شوند. خطای فایل نباید مانع ذخیرهٔ محصول بشود که نصفه بماند.
"""
import io
import unittest
import zipfile
from decimal import Decimal

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase
from django.urls import reverse

from product.models import Material, Part, Product, ProductBOM, ProductCategory
from product.cut_import import (
    CutImportError, materialize_cutlists, parse_cutlist, cut_import_summary,
)


def _user_staff():
    return User.objects.create_user(
        username='staffcut', password='pw', is_staff=True, is_superuser=True,
    )


def _make_product(name='کمد'):
    category = ProductCategory.objects.create(name='دسته')
    return Product.objects.create(category=category, name=name, base_price=1000)


def _cut_payload(material='melamin', thickness=16, shapes=None):
    """فایل CUT نمونه — دقیقاً با مولد r42."""
    from cutting.optimizer import make_material_cutlist
    return make_material_cutlist(material, thickness, shapes or [
        {'name': 'طبقه', 'length': Decimal('581.0'), 'width': Decimal('288.0'),
         'turn': True, 'grain': 'رویه', 'count': 4, 'f2': 'SH1',
         'f3': 'km1.581.0x288.0.5', 'f4': '2', 'f5': '0', 'f26': '1', 'f18': '0',
         'routing': 'cut.cnc'},
    ])


def _zip_of(*entries):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w') as archive:
        for filename, payload in entries:
            archive.writestr(filename, payload)
    return buffer.getvalue()


class ParseCutlistTests(unittest.TestCase):
    """پارسر — پذیرش خروجی r42، فایل بدون namespace، و خطاهای فارسی."""

    def test_roundtrip_of_r42_export(self):
        results = parse_cutlist('melamin.CUT', _cut_payload())
        self.assertEqual(len(results), 1)
        cutlist = results[0]
        self.assertEqual(cutlist['material_name'], 'melamin')
        self.assertEqual(cutlist['thickness'], Decimal('16'))
        shape = cutlist['shapes'][0]
        self.assertEqual(shape['name'], 'طبقه')
        self.assertEqual(shape['f2'], 'SH1')
        self.assertEqual(shape['f3'], 'km1.581.0x288.0.5')
        self.assertEqual(shape['length'], Decimal('581.0'))
        self.assertEqual(shape['width'], Decimal('288.0'))
        self.assertTrue(shape['turn'])
        self.assertEqual(shape['grain'], 'رویه')
        self.assertEqual(shape['count'], 4)
        self.assertEqual(shape['f4'], '2')
        self.assertEqual(shape['f26'], '1')
        self.assertEqual(shape['routing'], 'cut.cnc')

    def test_material_name_from_filename_overrides_type(self):
        # Type در خروجی r42 فاصله‌ها را «-» می‌کند؛ نام فایل مرجع است
        results = parse_cutlist('mdf روسی.CUT', _cut_payload(material='mdf-روسی'))
        self.assertEqual(results[0]['material_name'], 'mdf روسی')

    def test_file_without_namespace_utf8(self):
        xml = (
            '<?xml version="1.0" encoding="utf-8"?>'
            '<AutoCUT ver="500"><Project><Data Class="3" Type="gerdo" Ply="18">'
            '<Objective Type="Shape" Count="1">'
            '<Shape Name="0" X="100" Y="50" Turn="False" Count="2" F2="پایه"/>'
            '</Objective></Data></Project></AutoCUT>'
        ).encode('utf-8')
        results = parse_cutlist('gerdo.CUT', xml)
        shape = results[0]['shapes'][0]
        self.assertEqual(shape['length'], Decimal('100.0'))
        self.assertFalse(shape['turn'])
        self.assertEqual(shape['count'], 2)
        self.assertEqual(shape['name'], 'پایه')
        self.assertEqual(results[0]['thickness'], Decimal('18'))

    def test_multiple_data_elements_use_type_attribute(self):
        xml = (
            '<?xml version="1.0" encoding="utf-8"?>'
            '<AutoCUT><Project>'
            '<Data Type="melamin" Ply="16"><Objective>'
            '<Shape X="100" Y="50" Order="A"/></Objective></Data>'
            '<Data Type="gerdo" Ply="18"><Objective>'
            '<Shape X="10" Y="5" Order="B"/></Objective></Data>'
            '</Project></AutoCUT>'
        ).encode('utf-8')
        results = parse_cutlist('mix.CUT', xml)
        self.assertEqual([r['material_name'] for r in results], ['melamin', 'gerdo'])

    def test_broken_xml_gives_persian_error(self):
        with self.assertRaises(CutImportError) as ctx:
            parse_cutlist('x.CUT', b'not-xml-at-all')
        self.assertIn('x.CUT', str(ctx.exception))

    def test_file_without_data_element(self):
        with self.assertRaises(CutImportError) as ctx:
            parse_cutlist('x.CUT', b'<AutoCUT><Project/></AutoCUT>')
        self.assertIn('Data', str(ctx.exception))

    def test_shape_without_dimensions_rejected(self):
        xml = (
            '<AutoCUT><Project><Data Type="m"><Objective>'
            '<Shape X="" Y="50" Order="خراب"/></Objective></Data></Project></AutoCUT>'
        ).encode('utf-8')
        with self.assertRaises(CutImportError) as ctx:
            parse_cutlist('x.CUT', xml)
        self.assertIn('خراب', str(ctx.exception))

    def test_invalid_count_falls_back_to_one(self):
        xml = (
            '<AutoCUT><Project><Data Type="m"><Objective>'
            '<Shape X="10" Y="5" Count="غلط"/></Objective></Data></Project></AutoCUT>'
        ).encode('utf-8')
        results = parse_cutlist('x.CUT', xml)
        self.assertEqual(results[0]['shapes'][0]['count'], 1)

    def test_layout_shapes_are_not_imported(self):
        # Shapeهای Condition (تعریف ورق) نباید قطعه حساب شوند
        xml = (
            '<AutoCUT><Project><Data Type="m"><Objective>'
            '<Shape X="10" Y="5" Order="A"/></Objective>'
            '<Condition Type="Shape" Count="1">'
            '<Shape Name="ورق" X="2800" Y="2070"/></Condition>'
            '</Data></Project></AutoCUT>'
        ).encode('utf-8')
        results = parse_cutlist('x.CUT', xml)
        self.assertEqual(len(results[0]['shapes']), 1)
        self.assertEqual(results[0]['shapes'][0]['name'], 'A')

    def test_name_falls_back_to_f2_then_dims(self):
        xml = (
            '<AutoCUT><Project><Data Type="m">'
            '<Objective><Shape X="100" Y="50" F2="پایه"/></Objective>'
            '<Objective><Shape X="30" Y="20"/></Objective>'
            '</Data></Project></AutoCUT>'
        ).encode('utf-8')
        results = parse_cutlist('x.CUT', xml)
        names = [s['name'] for s in results[0]['shapes']]
        self.assertEqual(names, ['پایه', ''])

    def test_missing_thickness_is_none(self):
        xml = ('<AutoCUT><Project><Data Type="m"><Objective>'
               '<Shape X="10" Y="5"/></Objective></Data></Project></AutoCUT>').encode('utf-8')
        results = parse_cutlist('m.CUT', xml)
        self.assertIsNone(results[0]['thickness'])


class MaterializeTests(TestCase):
    """ساخت متریال/قطعه/BOM و ادغام قطعهٔ تکراری."""

    def test_creates_material_part_and_bom_rows(self):
        product = _make_product()
        cutlists = parse_cutlist('melamin.CUT', _cut_payload())
        stats = materialize_cutlists(product, cutlists)

        self.assertEqual(stats['parts'], 1)
        self.assertEqual(stats['materials'], 1)
        self.assertEqual(stats['merged'], 0)
        self.assertEqual(stats['units'], 4)

        material = Material.objects.get(name='melamin')
        self.assertEqual(material.thickness, Decimal('16.0'))
        part = Part.objects.get()
        self.assertEqual(part.name, 'طبقه')
        self.assertEqual(part.f2, 'SH1')
        self.assertEqual(part.f3, 'km1.581.0x288.0.5')
        self.assertEqual(part.length, Decimal('581.0'))
        self.assertEqual(part.width, Decimal('288.0'))
        self.assertTrue(part.turn)
        # دستهٔ قطعه از دستهٔ خودِ محصول می‌آید — نه از Grain فایل (که این‌جا «رویه» است)
        self.assertEqual(part.grain, 'دسته')
        self.assertEqual(part.routing_code, 'cut.cnc')
        # pname همیشه نام محصول جاری است — نه Order فایل
        self.assertEqual(part.pname, 'کمد')
        bom = ProductBOM.objects.get()
        self.assertEqual(bom.quantity, 4)

    def test_existing_material_is_reused_with_its_thickness(self):
        Material.objects.create(name='melamin', thickness=Decimal('18.0'))
        product = _make_product()
        materialize_cutlists(product, parse_cutlist('melamin.CUT', _cut_payload()))
        self.assertEqual(Material.objects.count(), 1)
        self.assertEqual(Material.objects.get().thickness, Decimal('18.0'))

    def test_reupload_merges_quantities_instead_of_duplicating(self):
        product = _make_product()
        cutlists = parse_cutlist('melamin.CUT', _cut_payload())
        materialize_cutlists(product, cutlists)
        stats = materialize_cutlists(product, cutlists)

        self.assertEqual(stats['merged'], 1)
        self.assertEqual(stats['parts'], 0)
        self.assertEqual(Part.objects.count(), 1)
        self.assertEqual(ProductBOM.objects.get().quantity, 8)

    def test_grain_comes_from_product_category_not_file(self):
        # دستهٔ محصول «میز» است؛ Grain فایل «رویه» — دستهٔ قطعه باید «میز» باشد
        category = ProductCategory.objects.create(name='میز')
        product = Product.objects.create(category=category, name='میز کنار', base_price=1000)
        materialize_cutlists(product, parse_cutlist('melamin.CUT', _cut_payload()))
        self.assertEqual(Part.objects.get().grain, 'میز')

    def test_reupload_merges_even_with_legacy_grain(self):
        # قطعهٔ قدیمی با دستهٔ خالی/متفاوت (دادهٔ قبل از یکدست‌شدن) — آپلود دوباره
        # باید به همان ردیف اضافه شود، نه ردیف تکراری بسازد
        product = _make_product()
        cutlists = parse_cutlist('melamin.CUT', _cut_payload())
        materialize_cutlists(product, cutlists)
        Part.objects.update(grain='')
        stats = materialize_cutlists(product, cutlists)
        self.assertEqual(stats['merged'], 1)
        self.assertEqual(stats['parts'], 0)
        self.assertEqual(Part.objects.count(), 1)

    def test_multiple_materials_from_zip_cutlists(self):
        product = _make_product()
        cutlists = [
            *parse_cutlist('melamin.CUT', _cut_payload()),
            *parse_cutlist('gerdo.CUT', _cut_payload(material='gerdo', thickness=18)),
        ]
        stats = materialize_cutlists(product, cutlists)
        self.assertEqual(stats['parts'], 2)
        self.assertEqual(stats['materials'], 2)
        self.assertEqual(stats['units'], 8)
        self.assertEqual(
            set(ProductBOM.objects.values_list('part__material__name', flat=True)),
            {'melamin', 'gerdo'},
        )


class CutUploadViewTests(TestCase):
    """ویو ثبت/ویرایش محصول با فایل برش — مسیر واقعی کاربر."""

    def setUp(self):
        self.staff = _user_staff()
        self.client = Client()
        self.client.login(username='staffcut', password='pw')

    def _create_payload(self, **overrides):
        payload = {
            'category': ProductCategory.objects.create(name='دسته').id,
            'name': 'کمد جدید',
            'code': 'km1',
            'base_price': '1000000',
            'length': '100', 'width': '60', 'height': '200',
            'dimension_fee': '0',
            'bom-TOTAL_FORMS': '0',
            'bom-INITIAL_FORMS': '0',
            'consumables_json': '[]',
        }
        payload.update(overrides)
        return payload

    def test_create_product_with_cut_file(self):
        cut_file = SimpleUploadedFile(
            'melamin.CUT', _cut_payload(), content_type='application/xml')
        response = self.client.post(
            reverse('product_create'),
            {**self._create_payload(), 'cut_files': cut_file},
        )
        product = Product.objects.get(name='کمد جدید')
        # بازگشت به ویرایش تا ردیف‌های ساخته‌شده دیده شوند
        self.assertRedirects(response, reverse('product_edit', args=[product.id]))
        self.assertEqual(ProductBOM.objects.filter(product=product).count(), 1)
        part = Part.objects.get()
        self.assertEqual(part.name, 'طبقه')
        # بارکد فایل حفظ می‌شود — خودترمیمی فقط جای خالی را پر می‌کند
        self.assertEqual(part.f3, 'km1.581.0x288.0.5')
        messages = [str(m) for m in response.wsgi_request._messages]
        self.assertTrue(any('4 قطعه' in m for m in messages))

    def test_edit_product_appends_cut_parts(self):
        product = _make_product(name='کمد قدیمی')
        url = reverse('product_edit', args=[product.id])
        cut_file = SimpleUploadedFile(
            'gerdo.CUT', _cut_payload(material='gerdo', thickness=18),
            content_type='application/xml')
        payload = self._create_payload(name=product.name, code='')
        response = self.client.post(url, {**payload, 'cut_files': cut_file})
        self.assertRedirects(response, url)
        self.assertEqual(product.bom.count(), 1)
        self.assertEqual(Part.objects.get().material.name, 'gerdo')

    def test_upload_zip_with_multiple_cut_files(self):
        zip_bytes = _zip_of(
            ('melamin.CUT', _cut_payload()),
            ('sub/gerdo.CUT', _cut_payload(material='gerdo', thickness=18)),
        )
        zip_file = SimpleUploadedFile('cut.zip', zip_bytes, content_type='application/zip')
        response = self.client.post(
            reverse('product_create'),
            {**self._create_payload(), 'cut_files': zip_file},
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            set(Material.objects.values_list('name', flat=True)),
            # نام متریال از نام فایل داخل ZIP (نه پوشه)
            {'melamin', 'gerdo'},
        )
        self.assertEqual(Part.objects.count(), 2)

    def test_broken_cut_file_blocks_product_creation(self):
        before_products = Product.objects.count()
        cut_file = SimpleUploadedFile('x.CUT', b'garbage', content_type='application/xml')
        response = self.client.post(
            reverse('product_create'),
            {**self._create_payload(), 'cut_files': cut_file},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'فایل برش معتبری نیست')
        # هیچ چیزی ذخیره نشده — تراکنش سالم است
        self.assertEqual(Product.objects.count(), before_products)
        self.assertEqual(Part.objects.count(), 0)

    def test_unsupported_extension_rejected(self):
        txt_file = SimpleUploadedFile('notes.txt', b'hello', content_type='text/plain')
        response = self.client.post(
            reverse('product_create'),
            {**self._create_payload(), 'cut_files': txt_file},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'پشتیبانی نمی‌شود')
        self.assertEqual(Product.objects.count(), 0)

    def test_zip_without_cut_files_rejected(self):
        zip_bytes = _zip_of(('readme.txt', b'hello'))
        zip_file = SimpleUploadedFile('empty.zip', zip_bytes, content_type='application/zip')
        response = self.client.post(
            reverse('product_create'),
            {**self._create_payload(), 'cut_files': zip_file},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'هیچ فایل CUT')
        self.assertEqual(Product.objects.count(), 0)

    def test_upload_box_rendered_on_create_page(self):
        response = self.client.get(reverse('product_create'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'name="cut_files"')
        self.assertContains(response, 'ساخت قطعات از فایل برش')

    def test_upload_box_rendered_on_edit_page(self):
        product = _make_product()
        response = self.client.get(reverse('product_edit', args=[product.id]))
        self.assertContains(response, 'name="cut_files"')

    def test_anonymous_redirected_to_login(self):
        self.client.logout()
        response = self.client.get(reverse('product_create'))
        self.assertEqual(response.status_code, 302)
        self.assertIn('/accounts/login/', response['Location'])

    def test_roundtrip_export_then_import_on_other_product(self):
        """از محصول A فایل برش بگیر، روی محصول B برگردان — قطعات تازه ساخته می‌شوند."""
        source = _make_product(name='سرویس')
        material = Material.objects.create(name='melamin', thickness=Decimal('16'))
        part = Part.objects.create(
            material=material, name='دیوار کنار', pname='سرویس',
            length=Decimal('1920.0'), width=Decimal('470.0'), turn=True,
            f2='DW1', f3='srv.1920x470', f4='1',
        )
        ProductBOM.objects.create(product=source, part=part, quantity=3)

        response = self.client.get(reverse('product_cut_download', args=[source.id]))
        self.assertEqual(response.status_code, 200)

        cut_file = SimpleUploadedFile(
            'melamin.CUT', response.content, content_type='application/xml')
        self.client.post(
            reverse('product_create'),
            {**self._create_payload(name='سرویس دوم'), 'cut_files': cut_file},
        )
        target = Product.objects.get(name='سرویس دوم')
        bom = ProductBOM.objects.get(product=target)
        self.assertEqual(bom.quantity, 3)
        self.assertEqual(bom.part.name, 'دیوار کنار')
        self.assertEqual(bom.part.f3, 'srv.1920x470')
        # بارکد فایل حفظ شد — خودترمیزی فقط جای خالی را پر می‌کند
        self.assertEqual(bom.part.f3, 'srv.1920x470')
        self.assertEqual(bom.part.length, Decimal('1920.0'))


class SummaryTests(unittest.TestCase):
    def test_summary_phrases(self):
        self.assertIn(
            '2 قطعه',
            cut_import_summary(
                {'units': 2, 'parts': 2, 'merged': 0, 'materials': 1, 'cutlists': 1}))
        self.assertIn(
            'تکراری',
            cut_import_summary(
                {'units': 4, 'parts': 0, 'merged': 1, 'materials': 0, 'cutlists': 1}))
        self.assertEqual(cut_import_summary(None), '')

