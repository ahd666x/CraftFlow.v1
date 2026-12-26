"""r42: فایل برش محصول (CUT) — یک فایل به نام هر متریال، همهٔ قطعات همان متریال.

خروجی هم‌فرمت نمونهٔ کارگاه (AutoCUT/King-stone، فقط فهرست قطعات بدون
چیدمان) است و نام فایل = نام متریال (قرارداد ایمپورت موجود: melamin.CUT).
"""
import io
import unittest
import xml.etree.ElementTree as ET
import zipfile
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from product.models import (
    Customer, Material, Order, Part, Product, ProductBOM, ProductCategory,
)

NS = {'a': 'http://www.King-stone.com'}


def _user_staff():
    # internal_required: superuser یا عضو گروه «1» (کارگر داخلی)
    return User.objects.create_user(
        username='staffcut', password='pw', is_staff=True, is_superuser=True,
    )


def _make_product(name='کمد', material_name='melamin', thickness=Decimal('16')):
    category = ProductCategory.objects.create(name='دسته')
    product = Product.objects.create(category=category, name=name, base_price=1000)
    material = Material.objects.create(name=material_name, thickness=thickness)
    return product, material


def _add_part(product, material, *, name='طبقه', length=Decimal('581.0'),
              width=Decimal('288.0'), quantity=2, turn=True, grain='رویه',
              f3='km1.581.0x288.0.5', f2='SH1', f4='2', f5='0', f26='1', f18='0',
              routing='cut.cnc'):
    part = Part.objects.create(
        material=material, name=name, pname=name, length=length, width=width,
        turn=turn, grain=grain, f2=f2, f3=f3, f4=f4, f5=f5, f26=f26, f18=f18,
        routing_code=routing,
    )
    ProductBOM.objects.create(product=product, part=part, quantity=quantity)
    return part


class CutlistFormatTests(unittest.TestCase):
    """مولد XML — هم‌فرمت نمونهٔ کارگاه: ساختار، فیلدها و مقادیر پیش‌فرض."""

    def test_cutlist_matches_workshop_sample_structure(self):
        from cutting.optimizer import make_material_cutlist

        payload = make_material_cutlist('melamin', Decimal('16'), [
            {'name': 'طبقه', 'length': Decimal('581.0'), 'width': Decimal('288.0'),
             'turn': True, 'grain': '', 'count': 4, 'f2': '', 'f3': 'km1.581.0x288.0.5',
             'f4': '', 'f5': '', 'f26': '', 'f18': '', 'routing': 'cut'},
        ])
        root = ET.fromstring(payload)
        self.assertEqual(root.tag, '{http://www.King-stone.com}AutoCUT')
        self.assertEqual(root.attrib['ver'], '500')

        project = root.find('a:Project', NS)
        self.assertEqual(project.attrib['UserFields'], 'F2,F3,F4,F5,F26,F18,F19,')
        self.assertIn('F3=بارکد', project.attrib['FieldLabels'])

        data = project.find('a:Data', NS)
        self.assertEqual(data.attrib['Class'], '3')
        self.assertEqual(data.attrib['TotalUnit'], '1000000')
        self.assertEqual(data.attrib['Type'], 'melamin')
        self.assertEqual(data.attrib['Ply'], '16')

        objective = data.find('a:Objective', NS)
        self.assertEqual(objective.attrib['Type'], 'Shape')
        self.assertEqual(objective.attrib['Count'], '1')

        shape = objective.find('a:Shape', NS)
        self.assertEqual(shape.attrib['Name'], '0')
        self.assertEqual(shape.attrib['X'], '581.0')
        self.assertEqual(shape.attrib['Y'], '288.0')
        self.assertEqual(shape.attrib['Turn'], 'true')
        self.assertEqual(shape.attrib['Order'], 'طبقه')
        self.assertEqual(shape.attrib['Count'], '4')
        self.assertEqual(shape.attrib['F3'], 'km1.581.0x288.0.5')
        self.assertEqual(shape.attrib['F19'], 'cut')
        # بدون چیدمان — نرم‌افزار اره خودش توگذاری می‌کند
        self.assertIsNone(data.find('a:Solutions', NS))

    def test_material_name_spaces_become_dash_in_type(self):
        from cutting.optimizer import make_material_cutlist

        payload = make_material_cutlist('mdf روسی', Decimal('16'), [])
        data = ET.fromstring(payload).find('a:Project', NS).find('a:Data', NS)
        self.assertEqual(data.attrib['Type'], 'mdf-روسی')

    def test_utf16_payload_with_xml_declaration(self):
        from cutting.optimizer import make_material_cutlist

        payload = make_material_cutlist('melamin', 16, [])
        self.assertTrue(payload.startswith(b'\xff\xfe'))  # BOM یونیکد UTF-16
        self.assertIn("encoding='utf-16'".encode('utf-16-le'), payload)

    def test_turn_false_and_empty_fields(self):
        from cutting.optimizer import make_material_cutlist

        payload = make_material_cutlist('gerdo', 18, [
            {'name': 'پایه', 'length': 100, 'width': 50, 'turn': False, 'count': 1},
        ])
        shape = (ET.fromstring(payload).find('a:Project', NS)
                 .find('a:Data', NS).find('a:Objective', NS).find('a:Shape', NS))
        self.assertEqual(shape.attrib['Turn'], 'false')
        self.assertEqual(shape.attrib['Count'], '1')
        for field in ('F2', 'F3', 'F4', 'F5', 'F26', 'F18', 'F19', 'Grain'):
            self.assertEqual(shape.attrib[field], '')


class ProductCutDownloadTests(TestCase):
    """ویو دانلود: گروه‌بندی متریال، نام فایل، ZIP و دسترسی."""

    def setUp(self):
        self.staff = _user_staff()
        self.client.login(username='staffcut', password='pw')

    def test_single_material_direct_cut_download(self):
        product, material = _make_product(material_name='melamin')
        _add_part(product, material, quantity=3)

        response = self.client.get(reverse('product_cut_download', args=[product.id]))
        self.assertEqual(response.status_code, 200)
        self.assertIn('application/xml', response['Content-Type'])
        # نام فایل = نام متریال (قرارداد کارگاه/ایمپورت)
        self.assertIn('melamin.CUT', response['Content-Disposition'])

        root = ET.fromstring(response.content)
        shapes = root.findall('.//a:Objective/a:Shape', NS)
        self.assertEqual(len(shapes), 1)
        self.assertEqual(shapes[0].attrib['Count'], '3')
        self.assertEqual(shapes[0].attrib['Order'], 'طبقه')
        # ابعاد و نوار لبه‌ها و مسیر تولید همه از قطعهٔ BOM می‌آیند
        self.assertEqual(shapes[0].attrib['X'], '581.0')
        self.assertEqual(shapes[0].attrib['Y'], '288.0')
        self.assertEqual(shapes[0].attrib['F4'], '2')
        self.assertEqual(shapes[0].attrib['F26'], '1')
        self.assertEqual(shapes[0].attrib['F19'], 'cut.cnc')

    def test_multiple_materials_go_into_one_zip(self):
        product, melamin = _make_product(material_name='melamin')
        gerdo = Material.objects.create(name='gerdo', thickness=Decimal('18'))
        _add_part(product, melamin, name='طبقه', f3='mel.1', quantity=2)
        _add_part(product, gerdo, name='پایه', f3='ger.1', quantity=4)

        response = self.client.get(reverse('product_cut_download', args=[product.id]))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Content-Type'], 'application/zip')

        archive = zipfile.ZipFile(io.BytesIO(response.content))
        self.assertEqual(sorted(archive.namelist()), ['gerdo.CUT', 'melamin.CUT'])

        melamin_root = ET.fromstring(archive.read('melamin.CUT'))
        self.assertEqual(
            melamin_root.find('.//a:Data', NS).attrib['Type'], 'melamin')
        self.assertEqual(
            melamin_root.find('.//a:Shape', NS).attrib['Order'], 'طبقه')

        gerdo_root = ET.fromstring(archive.read('gerdo.CUT'))
        # DecimalField(4,1): ضخامت همیشه با یک رقم اعشار ذخیره می‌شود
        self.assertEqual(
            gerdo_root.find('.//a:Data', NS).attrib['Ply'], '18.0')
        self.assertEqual(
            gerdo_root.find('.//a:Shape', NS).attrib['Count'], '4')

    def test_parts_of_same_material_stay_in_one_file(self):
        product, material = _make_product(material_name='mdf')
        _add_part(product, material, name='طبقه', length=Decimal('581.0'), quantity=1)
        _add_part(product, material, name='پایه', length=Decimal('100.0'),
                  width=Decimal('50.0'), quantity=2)

        response = self.client.get(reverse('product_cut_download', args=[product.id]))
        root = ET.fromstring(response.content)
        shapes = root.findall('.//a:Objective/a:Shape', NS)
        self.assertEqual(len(shapes), 2)
        # Count گروه Shape با تعداد واقعی قطعات هم‌خوان است
        objective = root.find('.//a:Objective', NS)
        self.assertEqual(objective.attrib['Count'], '2')
        orders = [s.attrib['Order'] for s in shapes]
        self.assertEqual(orders, ['طبقه', 'پایه'])

    def test_product_without_bom_redirects_with_message(self):
        product, _material = _make_product()
        response = self.client.get(reverse('product_cut_download', args=[product.id]))
        self.assertEqual(response.status_code, 302)
        messages = [str(m) for m in response.wsgi_request._messages]
        self.assertTrue(any('فرمول ساخت' in m for m in messages))

    def test_persian_material_name_in_filename(self):
        product, material = _make_product(material_name='ملامین')
        _add_part(product, material)

        response = self.client.get(reverse('product_cut_download', args=[product.id]))
        self.assertEqual(response.status_code, 200)
        disposition = response['Content-Disposition']
        # نام فارسی با filename* استاندارد (RFC 5987) می‌رود
        self.assertIn("filename*=UTF-8''", disposition)
        from urllib.parse import quote
        self.assertIn(quote('ملامین.CUT'), disposition)

    def test_anonymous_redirected_to_login(self):
        product, _material = _make_product()
        self.client.logout()
        response = self.client.get(reverse('product_cut_download', args=[product.id]))
        self.assertEqual(response.status_code, 302)
        self.assertIn('/accounts/login/', response['Location'])

    def test_product_list_has_cut_button(self):
        product, material = _make_product()
        _add_part(product, material)
        response = self.client.get(reverse('admin_product_list'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, reverse('product_cut_download', args=[product.id]))
        self.assertContains(response, 'فایل برش')
