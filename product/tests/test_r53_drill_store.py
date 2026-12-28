# -*- coding: utf-8 -*-
"""تست‌های r53 — اتصال مولد سوراخ‌کاری به صفحهٔ محصول: ZIP، ویرایش دستی
اتصال‌ها، تحویل امن فایل‌ها و بازتولید خودکار با تغییر اندازه."""
import json
from io import BytesIO
from zipfile import ZipFile

from django.core.files.storage import FileSystemStorage
from django.test import TestCase
from django.urls import reverse

from product.models import Material, Product, ProductCategory


class DrillStoreTests(TestCase):
    """جریان کامل: فعال‌سازی → ZIP → ویرایش اتصال‌ها → تغییر اندازه."""

    @classmethod
    def setUpTestData(cls):
        cls.cat = ProductCategory.objects.create(name='کمد')
        cls.mat = Material.objects.create(name='ملامین تست', thickness=16)
        cls.product = Product.objects.create(
            name='دایان۳۲ تست', category=cls.cat,
            length=32, width=60, height=200,
        )
        cls.admin = User = __import__('django.contrib.auth.models',
                                       fromlist=['User']).User.objects \
            .create_superuser('drill_admin', password='testpass')

    def setUp(self):
        self.client.login(username='drill_admin', password='testpass')
        # هر تست با حالت خاموش شروع می‌کند
        Product.objects.filter(pk=self.product.pk).update(
            drill_family='', drill_connections=None)
        self.product.refresh_from_db()
        import shutil
        from django.conf import settings
        shutil.rmtree(
            __import__('pathlib').Path(settings.DATA_DIR) / 'drillgen'
            / str(self.product.pk),
            ignore_errors=True)

    def _enable(self):
        r = self.client.post(reverse('product_drillgen_enable',
                                     args=[self.product.pk]))
        self.assertEqual(r.status_code, 302)
        self.product.refresh_from_db()
        return r

    def test_enable_generates_file_set(self):
        """فعال‌سازی: خانوادهٔ سوراخ‌کاری روشن و ۱۸ فایل ذخیره می‌شود."""
        self._enable()
        from product.drill_store import stored_files
        files = stored_files(self.product)
        self.assertEqual(len([f for f in files if f.endswith('.scx')]), 15)
        self.assertIn('melamin.CUT', files)
        self.assertIn('3mm.CUT', files)
        self.assertIn('connections.json', files)
        self.assertIn('32.60.200.600.0x288.0.0.scx', files)

    def test_zip_download_default_and_custom_size(self):
        """ZIP پیش‌فرض با شناسهٔ 32.60.200 و ZIP اندازهٔ سفارشی 40.65.220."""
        self._enable()
        r = self.client.get(reverse('product_drillgen_zip',
                                    args=[self.product.pk]))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r['Content-Type'], 'application/zip')
        zf = ZipFile(BytesIO(b''.join(r.streaming_content)
                             if r.streaming else r.content))
        names = zf.namelist()
        self.assertEqual(len([n for n in names if n.endswith('.scx')]), 15)
        self.assertIn('32.60.200.600.0x288.0.0.scx', names)
        conn = json.loads(zf.read('connections.json').decode('utf-8'))
        self.assertEqual(len(conn['connections']), 42)

        r2 = self.client.get(reverse('product_drillgen_zip',
                                     args=[self.product.pk])
                             + '?w=40&h=220&d=65')
        self.assertEqual(r2.status_code, 200)
        zf2 = ZipFile(BytesIO(r2.content))
        self.assertIn('40.65.220.2200.0x650.0.1.scx', zf2.namelist())
        side = zf2.read('40.65.220.2200.0x650.0.1.scx').decode('utf-8')
        self.assertIn('Length="2200" Width="650"', side)

    def test_zip_bad_size_rejected(self):
        """اندازهٔ خارج از بازه یا نامعتبر خطای ۴۰۰ فارسی می‌دهد."""
        self._enable()
        r = self.client.get(reverse('product_drillgen_zip',
                                    args=[self.product.pk]) + '?h=5')
        self.assertEqual(r.status_code, 400)
        data = r.json()
        self.assertTrue(any('ارتفاع' in e for e in data['errors']))

    def test_manifest_get_and_edit_roundtrip(self):
        """GET مانیفست؛ ویرایش یک سوراخ → ذخیره → scx ذخیره‌شده همان عدد را دارد."""
        self._enable()
        url = reverse('product_drillgen_manifest', args=[self.product.pk])
        r = self.client.get(url)
        self.assertEqual(r.status_code, 200)
        conns = r.json()['manifest']['connections']
        self.assertEqual(len(conns), 42)

        edited = json.loads(json.dumps(conns))
        cid = next(c['id'] for c in edited
                   if c['desc'].startswith('کفه ↔ وادار چپ'))
        for c in edited:
            if c['id'] == cid:
                c['part_b']['holes'][0]['y'] = 77
        r2 = self.client.post(url, json.dumps({'connections': edited}),
                              content_type='application/json')
        self.assertEqual(r2.status_code, 200)
        self.assertTrue(r2.json()['ok'])
        self.product.refresh_from_db()
        self.assertIsInstance(self.product.drill_connections, list)

        # scx ذخیره‌شدهٔ وادار چپ باید پایهٔ جابه‌جاشده را داشته باشد
        from product.drill_store import read_stored
        path = read_stored(self.product, '32.60.200.2000.0x600.0.1.scx')
        text = path.read_text(encoding='utf-8')
        self.assertIn('X="68" Y="77" Diameter="10" Depth="12"', text)

        # بازگشت به خودکار
        r3 = self.client.post(url, json.dumps({'connections': []}),
                              content_type='application/json')
        self.assertEqual(r3.status_code, 200)
        self.assertTrue(r3.json()['manifest'].get('reset'))
        self.product.refresh_from_db()
        self.assertIsNone(self.product.drill_connections)
        path2 = read_stored(self.product, '32.60.200.2000.0x600.0.1.scx')
        self.assertIn('X="68" Y="550" Diameter="10" Depth="12"',
                      path2.read_text(encoding='utf-8'))

    def test_manifest_invalid_part_rejected(self):
        """قطعهٔ ناشناخته ۴۰۰ می‌دهد و چیزی ذخیره نمی‌شود."""
        self._enable()
        url = reverse('product_drillgen_manifest', args=[self.product.pk])
        r = self.client.get(url)
        conns = r.json()['manifest']['connections']
        conns.append({'id': 'J-z', 'kind': 'confirmat',
                      'part_a': {'name': 'خیالی', 'holes': []},
                      'part_b': {'name': 'وادار چپ', 'holes': []}})
        r2 = self.client.post(url, json.dumps({'connections': conns}),
                              content_type='application/json')
        self.assertEqual(r2.status_code, 400)
        self.assertTrue(any('قطعهٔ ناشناخته' in e
                            for e in r2.json()['errors']))
        self.product.refresh_from_db()
        self.assertIsNone(self.product.drill_connections)

    def test_stored_file_serve_and_guard(self):
        """فایل ذخیره‌شده تحویل می‌شود؛ مسیر نامعتبر ۴۰۴ است."""
        self._enable()
        r = self.client.get(reverse('product_drillgen_file',
                                    args=[self.product.pk, 'melamin.CUT']))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r['Content-Type'], 'text/plain; charset=utf-16')
        r2 = self.client.get(reverse('product_drillgen_file',
                                     args=[self.product.pk, '..%2Fevil']))
        self.assertEqual(r2.status_code, 404)
        r3 = self.client.get(reverse('product_drillgen_file',
                                     args=[self.product.pk, 'nope.CUT']))
        self.assertEqual(r3.status_code, 404)

    def test_size_change_regenerates_automatically(self):
        """تغییر ابعاد پیش‌فرض محصول → بازتولید خودکار بدون دخالت دستی."""
        self._enable()
        from product.drill_store import drill_dir, read_stored
        path = read_stored(self.product, '32.60.200.2000.0x600.0.1.scx')
        self.assertIn('Length="2000"', path.read_text(encoding='utf-8'))

        self.product.height = 220
        self.product.save()
        path2 = read_stored(self.product, '32.60.220.2200.0x600.0.1.scx')
        self.assertIsNotNone(path2)
        self.assertIn('Length="2200" Width="600"',
                      path2.read_text(encoding='utf-8'))
        # فایل اندازهٔ قبلی پاک شده است
        self.assertFalse((drill_dir(self.product)
                          / '32.60.200.2000.0x600.0.1.scx').exists())

    def test_access_matrix_for_drill_urls(self):
        """ناشناس و کاربر عادی بلاک می‌شوند."""
        self.client.logout()
        for name in ('product_drillgen_zip', 'product_drillgen_manifest',
                     'product_drillgen_file', 'product_drillgen_enable'):
            url = reverse(name, args=[self.product.pk, 'melamin.CUT']) \
                if name == 'product_drillgen_file' \
                else reverse(name, args=[self.product.pk])
            r = self.client.get(url)
            self.assertIn(r.status_code, (302, 403, 405),
                          f'{name}: ناشناس باید بلاک شود')
