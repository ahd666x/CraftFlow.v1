# -*- coding: utf-8 -*-
"""تست اتصال خودکار سفارش به موتور هندسی (فاز ۵ — M6).

ادعای اصلی (اشکال ۱۱ فاز صفر برطرف شد): سفارش با اندازهٔ سفارشی،
سوراخ‌کاری همان اندازه را می‌گیرد — نه اندازهٔ پیش‌فرض محصول:
- صدور دستور تولید → مجموعهٔ scx/CUT/connections.json برای ابعاد آیتم
- مختصات سوراخ‌های وابسته در فایل‌های همان سفارش طبق قاعده (۲۱۹۲ در H=220cm)
- شکست موتور = هشدار، هرگز شکست سفارش
- محصولات بدون نقشه = رفتار قبلی، بی‌صدا
"""

import json
import shutil
from pathlib import Path

from django.conf import settings
from django.test import TestCase, override_settings
from django.urls import reverse

from geometry.order_flow import (ensure_order_drill_files, order_drill_dir,
                                 order_drill_report, stored_order_files)
from geometry.services import (approve_revision, bootstrap_product_blueprint,
                               draft_revision)
from product.models import Order, OrderItem, Product

FIX = Path(__file__).resolve().parents[2] / 'product' / 'tests' / 'fixtures' / 'drill'


def _orders_root() -> Path:
    return Path(settings.DATA_DIR) / 'geometry' / 'orders'

def _isolated_data_dir(testcase):
    """DATA_DIR موقت برای تست‌های فایل سفارش — تولید فایل تست نباید
    پوشهٔ سفارش‌های محیط توسعه را پاک کند (رفتار قبلی: rmtree روی
    data/geometry/orders واقعی)."""
    import tempfile
    tmp = tempfile.mkdtemp(prefix='cf-orddata-')
    ov = override_settings(DATA_DIR=tmp)
    ov.enable()
    testcase.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
    testcase.addCleanup(ov.disable)
    return tmp


def _product(cut_names, sample, slug):
    from product.cut_import import materialize_cutlists, parse_cutlist
    from product.models import ProductCategory
    cat, _ = ProductCategory.objects.get_or_create(name='هندسه-سفارش')
    p = Product.objects.create(name=f'سفارش {sample}', category=cat, slug=slug)
    cls = []
    for name in cut_names:
        r = parse_cutlist(name, (FIX / sample / name).read_bytes())
        cls.extend(r if isinstance(r, list) else [r])
    materialize_cutlists(p, cls)
    return p


def _admin(client):
    from django.contrib.auth.models import User
    u = User.objects.create_superuser('m6_admin', 'm@b.c', 'x')
    client.force_login(u)
    return u


def _order_with_item(product, length=None, width=None, height=None):
    from product.models import Customer
    from django.contrib.auth.models import User
    admin = User.objects.filter(is_superuser=True).first() or \
        User.objects.create_superuser('m6_o', 'o@b.c', 'x')
    cust, _ = Customer.objects.get_or_create(name='مشتری نمونه', defaults={
        'phone': '09120000000'})
    order = Order.objects.create(user=admin, customer=cust,
                                  number=f'M6-{product.pk}')
    item = OrderItem.objects.create(
        order=order, product=product, quantity=1,
        length=length, width=width, height=height)
    return order, item


@override_settings(DR_SOURCE_DIR=str(FIX / 'dayan32'))
class OrderDrillFlowTest(TestCase):
    """سفارش ۳۲×۶۰×۲۲۰ روی کمد واقعی — سوراخ‌کاری ۲۲۰۰ تولید می‌شود."""

    def setUp(self):
        # DATA_DIR موقت — فایل‌های تولیدی تست، محیط توسعه را نمی‌شکند
        _isolated_data_dir(self)
        shutil.rmtree(_orders_root(), ignore_errors=True)
        self.p = _product(['melamin.CUT', '3mm.CUT'], 'dayan32', 'm6-dayan32')
        bootstrap_product_blueprint(self.p)
        # کار واقعی طراح: تأیید آیتم‌های مبهم بوت‌استرپ و فعال‌سازی نسخه
        # (ویرایشگر r72+ همین را UI دارد؛ گرهٔ §۱۲: تأییدِ آیتم‌دار پیش از
        # این مرحله ممکن نیست)
        from geometry.dbtests._helpers import approve_all_blueprint_items
        approve_all_blueprint_items(self.p)

    def tearDown(self):
        shutil.rmtree(_orders_root(), ignore_errors=True)

    def _gen(self, length=32, width=60, height=220, routing='dr.pvc.prs'):
        # در کارگاه واقعی F19 (مسیر تولید) از فایل CUT می‌آید؛ فیکسچر خالی
        # دارد — ست‌کردن در لحظهٔ سفارش، به واقعیت نزدیک است
        from product.models import Part
        if routing:
            Part.objects.filter(productbom__product=self.p).update(
                routing_code=routing)
        order, item = _order_with_item(self.p, length, width, height)
        result = order.generate_tasks()
        return order, item, result

    def test_default_size_order_gets_default_set(self):
        order, item, result = self._gen(length=32, width=60, height=200)
        rep = order_drill_report(item)
        self.assertEqual(rep['fid'], '32.60.200')
        self.assertEqual(rep['params']['H'], 2000.0)

    def test_item_without_dims_uses_blueprint_defaults(self):
        order, item, result = self._gen(length=None, width=None, height=None)
        rep = order_drill_report(item)
        self.assertEqual(rep['params']['H'], 2000.0)    # قاعدهٔ نقشه

    def test_solve_failure_is_warning_not_order_failure(self):
        """پهنای ۱۰۰میلی: سفارش سالم می‌ماند؛ فایل نه؛ هشدار می‌آید.

        r89: با بازهٔ فروشِ از-نیازِ سند (min=320)، این پهنا در مرز تولید
        با «خارج از بازهٔ قابل ساخت» رد می‌شود (همان گره، پیامِ دقیق‌تر)؛
        پهنای داخل بازه ولی هندسه‌شکن، همان «بیرون بدنه» را می‌دهد."""
        order, item, result = self._gen(length=10, width=60, height=200)
        self.assertTrue(result['success'])
        self.assertTrue(order.tasks.exists())
        self.assertEqual(stored_order_files(item), [])
        self.assertTrue(any(
            'تولید نشد' in n and ('بیرون بدنه' in n or 'خارج از بازه' in n)
            for n in result.get('drill_notes', [])),
            result.get('drill_notes'))

    def test_larger_size_solves_cleanly(self):
        """سایز بزرگ‌تر (۴۰×۶۰×۲۲۰): همهٔ قواعد دنبال بدنه می‌روند و سوراخ‌ها
        در بدنهٔ بزرگ‌تر جا می‌شوند — پشت‌بندهای ثابت هم داخل می‌مانند."""
        order, item, result = self._gen(length=40, width=60, height=220)
        self.assertTrue(result['success'])
        rep = order_drill_report(item)
        self.assertIsNotNone(rep, result.get('drill_notes'))
        self.assertEqual(rep['params']['W'], 400.0)
        self.assertTrue(all(c['status']['ok'] for c in rep['connections']))

    def test_no_blueprint_silent_legacy_behavior(self):
        """محصول نقشه ندارد: نه فایل، نه یادداشت — رفتار قبلی عیناً."""
        p2 = _product(['melamin.CUT', '3mm.CUT'], 'dayan32', 'm6-no-bp')
        from product.models import Part
        Part.objects.filter(productbom__product=p2).update(routing_code='dr.pvc')
        order, item = _order_with_item(p2, 32, 60, 220)
        result = order.generate_tasks()
        self.assertTrue(result['success'])
        self.assertNotIn('drill_notes', result)
        self.assertEqual(stored_order_files(item), [])
        self.assertTrue(order.tasks.exists())

    def test_no_routing_means_no_drill_generation(self):
        """BOM بدون ایستگاه dr: موتور بی‌کار می‌ماند (هزینهٔ اضافه ندارد)."""
        order, item, result = self._gen(routing=None)
        self.assertTrue(result['success'])
        self.assertNotIn('drill_notes', result)
        self.assertEqual(stored_order_files(item), [])

    def test_regenerate_is_idempotent(self):
        order, item, _ = self._gen()
        before = Path(order_drill_dir(item), 'connections.json').read_text(
            encoding='utf-8')
        rep = ensure_order_drill_files(item)
        self.assertTrue(rep['ok'])
        after = Path(order_drill_dir(item), 'connections.json').read_text(
            encoding='utf-8')
        self.assertEqual(before, after)                # قطعی و تکرارپذیر

    # ── r85 (ایراد ۴ بازبینی): پین نسخهٔ زمان سفارش ────────────────
    def test_order_pins_revision_at_order_time_mandatory(self):
        """تست اجباری: فایل سفارش از نسخهٔ زمان سفارش می‌آید، نه فعلی.

        سناریو: سفارش با نسخهٔ #۱ تولید می‌شود؛ طراح نقشه را عوض و نسخهٔ
        جدید را تأیید می‌کند؛ تولید مجدد همان آیتم (پاک‌شدن پوشه یا
        دانلود دوباره) باید طراحی همان زمانِ سفارش را بدهد — پیش از این
        ensure_order_drill_files نسخهٔ تأییدشدهٔ «فعلی» را می‌خواند و
        سفارش قدیمی با طراحی جدید بازنویسی می‌شد."""
        import copy
        from geometry.models import OrderBlueprintPin
        from geometry.services import (approved_revision, save_revision)
        first_no = approved_revision(self.p).number
        order, item, _ = self._gen()          # نسخهٔ تأییدشدهٔ فعلی → H=2200
        rep1 = order_drill_report(item)
        self.assertEqual(rep1['revision'], first_no)
        pin = OrderBlueprintPin.objects.get(order_item=item)
        self.assertEqual(pin.revision.number, first_no)
        # طراح ارتفاع پیش‌فرض نقشه را عوض و نسخهٔ جدید را تأیید می‌کند
        doc = copy.deepcopy(approved_revision(self.p).data)
        doc['params'][1]['expr'] = 2600        # H پیش‌فرض: 2000 → 2600
        save_revision(self.p, doc, origin='edit')
        approve_revision(self.p, draft_revision(self.p),
                         override_reason='بازهٔ کارگاهی پذیرفته شد')
        self.assertEqual(approved_revision(self.p).number, first_no + 1)
        # تولید مجدد همان آیتم: پوشه پاک شده و بازخوانی می‌شود
        shutil.rmtree(order_drill_dir(item), ignore_errors=True)
        rep = ensure_order_drill_files(item)
        self.assertTrue(rep['ok'], rep)
        self.assertTrue(rep['pinned'])
        self.assertEqual(rep['revision'], first_no)
        rep_again = order_drill_report(item)
        self.assertEqual(rep_again['revision'], first_no)   # همان نسخه
        # سفارش قدیمی ابعاد آیتم خودش را دارد؛ H از نسخهٔ پین‌شده است
        self.assertEqual(rep_again['params']['H'], 2200.0)
        # سفارش تازه بعد از تغییر → نسخهٔ جدید
        order2, item2, _r2 = self._gen(length=32, width=60, height=240)
        rep2 = order_drill_report(item2)
        self.assertEqual(rep2['params']['H'], 2400.0)
        pin2 = OrderBlueprintPin.objects.get(order_item=item2)
        self.assertEqual(pin2.revision.number, first_no + 1)

    def test_order_pin_protects_revision(self):
        """پین PROTECT است: حذف بازنگری پین‌شده ممکن نیست (تاریخچه)."""
        from django.db.models import ProtectedError
        from geometry.models import OrderBlueprintPin
        order, item, _ = self._gen()
        pin = OrderBlueprintPin.objects.get(order_item=item)
        with self.assertRaises(ProtectedError):
            pin.revision.delete()

    def test_pin_created_only_after_success(self):
        """سفارشی که فایل نگرفته (خطای solve) پین ندارد — بار بعد با
        نسخهٔ روز تولید می‌کند؛ تعهد فقط بعد از تولید موفق."""
        from geometry.models import OrderBlueprintPin
        # پهنای ۱۰ → solve شکست می‌خورد (پشت‌بند بیرون بدنه)
        order, item, result = self._gen(length=10, width=60, height=200)
        self.assertFalse(
            OrderBlueprintPin.objects.filter(order_item=item).exists())
        rep = ensure_order_drill_files(item)
        self.assertFalse(rep['ok'])

    def test_zip_endpoint_serves_order_files(self):
        order, item, _ = self._gen()
        _admin(self.client)
        r = self.client.get(reverse('order_item_drill_zip', args=[item.pk]))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r['Content-Type'], 'application/zip')
        import io, zipfile
        with zipfile.ZipFile(io.BytesIO(r.content)) as zf:
            inner = zf.namelist()
            self.assertTrue(any(n.endswith('.scx') for n in inner))
            rep = json.loads(zf.read('connections.json'))
            self.assertEqual(rep['fid'], '32.60.220')

    def test_zip_endpoint_generates_on_demand_for_legacy_orders(self):
        """سفارش قدیمی (پیش از موتور): دانلود، همان‌جا تولید می‌کند."""
        order, item = _order_with_item(self.p, 32, 60, 220)
        _admin(self.client)
        self.assertEqual(stored_order_files(item), [])
        r = self.client.get(reverse('order_item_drill_zip', args=[item.pk]))
        self.assertEqual(r.status_code, 200)
        self.assertTrue(stored_order_files(item))

    def test_zip_404_without_blueprint(self):
        p2 = _product(['melamin.CUT', '3mm.CUT'], 'dayan32', 'm6-404')
        order, item = _order_with_item(p2, 32, 60, 220)
        _admin(self.client)
        r = self.client.get(reverse('order_item_drill_zip', args=[item.pk]))
        self.assertEqual(r.status_code, 404)

    def test_access_control(self):
        order, item, _ = self._gen()
        from django.contrib.auth.models import User
        worker = User.objects.create_user('m6_worker', 'w@b.c', 'x')
        self.client.force_login(worker)
        r = self.client.get(reverse('order_item_drill_zip', args=[item.pk]))
        self.assertIn(r.status_code, (302, 403))

    def test_regenerate_removes_stale_files_mandatory(self):
        """تست اجباری مرحلهٔ ۴: تولید مجدد ZIP نباید فایل قدیمی بگذارد.

        سناریوی ممیزی ۵: سفارش H=220 تولید شد؛ آیتم به H=200 اصلاح و
        بازتولید شد → پیش از r70 پانزده فایل scx قدیمیِ 220 می‌ماند و ZIP
        هر دو اندازه را داشت. اکنون: فقط مجموعهٔ تازه؛ اثبات عددی."""
        import zipfile, io
        order, item, result = self._gen(length=32, width=60, height=220)
        self.assertTrue(result['success'])
        names220 = stored_order_files(item)
        scx220 = [n for n in names220 if n.endswith('.scx')]
        self.assertEqual(len(scx220), 15)
        self.assertTrue(all('.220.' in n or n.startswith('32.60.220.')
                            for n in scx220), scx220[:3])
        # اصلاح سفارش (واقعیت کارگاه) و تولید مجدد
        item.height = 200
        item.save(update_fields=['height'])
        from geometry.order_flow import ensure_order_drill_files
        rep = ensure_order_drill_files(item)
        self.assertTrue(rep['ok'], rep)
        names200 = stored_order_files(item)
        self.assertEqual(len(names200), len(names220))       # هیچ فایل اضافه
        self.assertFalse(any('32.60.220.' in n for n in names200),
                         [n for n in names200 if '220' in n][:3])
        self.assertTrue(all('32.60.200.' in n or n.endswith('.CUT')
                            or n == 'connections.json' for n in names200))
        # ZIP فقط اندازهٔ تازه
        _admin(self.client)
        r = self.client.get(reverse('order_item_drill_zip', args=[item.pk]))
        self.assertEqual(r.status_code, 200)
        with zipfile.ZipFile(io.BytesIO(r.content)) as zf:
            inner = zf.namelist()
        self.assertFalse(any('32.60.220.' in n for n in inner))
        self.assertEqual(len([n for n in inner if n.endswith('.scx')]), 15)

    def test_ambiguous_product_gets_no_output_mandatory(self):
        """تست اجباری مرحلهٔ ۴: محصول دارای قطعهٔ مبهم نباید خروجی بگیرد.

        بوت‌استرپ → تأیید با اورراید (آیتم مبهم باقی مانده) → حتی نسخهٔ
        تأییدشده هم با آیتم مبهم خروجی تولید نمی‌کند (گرهٔ r68 مستقل از
        تأیید نسخه)؛ سپس تأیید آیتم‌ها → خروجی آزاد."""
        from geometry.services import (bootstrap_product_blueprint,
                                        approve_revision, draft_revision,
                                        machine_files_for)
        from geometry.dbtests import _helpers
        import shutil
        shutil.rmtree(_orders_root(), ignore_errors=True)
        from product.models import ProductCategory
        cat, _ = ProductCategory.objects.get_or_create(name='هندسه-مبهم')
        p2 = _product(['melamin.CUT', '3mm.CUT'], 'dayan32', 'm6-ambiguous')
        bootstrap_product_blueprint(p2)
        # تأییدِ بدون اورراید رد می‌شود (§۱۲)؛ با اورراید ثبت‌شده ممکن است
        from geometry.services import RevisionError
        with self.assertRaises(RevisionError):
            approve_revision(p2, draft_revision(p2))
        approve_revision(p2, draft_revision(p2),
                         override_reason='بررسی خروجی پیش از تأیید آیتم‌ها')
        outcome = machine_files_for(p2)
        self.assertIsNotNone(outcome)
        files, manifest, errors = outcome
        self.assertIsNone(files)
        self.assertTrue(any('تأیید نشده' in e['message'] for e in errors),
                        errors)
        # قطعهٔ مبهم (وادار خانوادهٔ اشباع) و اتصال‌هایش صریح فهرست شده‌اند
        self.assertTrue(any('proposed' in e['message'] for e in errors))
        # حالا تأیید آیتم‌به‌آیتم → خروجی آزاد می‌شود
        _helpers.approve_all_blueprint_items(p2)
        files2, manifest2, errors2 = machine_files_for(p2)
        self.assertEqual(errors2, [])
        self.assertIsNotNone(files2)
        self.assertEqual(len(manifest2['connections']), 42)

    def test_item_page_shows_drill_button(self):
        """صفحهٔ آیتم سفارش: با نقشه دکمهٔ zip هست؛ بدون نقشه نیست."""
        _admin(self.client)
        order, item, _ = self._gen()
        from django.urls import reverse as _rev
        r = self.client.get(_rev('item_detail', args=[item.pk]))
        self.assertEqual(r.status_code, 200)
        html = r.content.decode()
        self.assertIn('سوراخ‌کاری این اندازهٔ سفارش', html)
        self.assertIn(str(item.pk), html)
        # محصول بدون نقشه: دکمه نیست
        p2 = _product(['melamin.CUT', '3mm.CUT'], 'dayan32', 'm6-ui-no-bp')
        from product.models import Part
        Part.objects.filter(productbom__product=p2).update(routing_code='dr.pvc')
        order2, item2 = _order_with_item(p2, 32, 60, 220)
        r2 = self.client.get(_rev('item_detail', args=[item2.pk]))
        self.assertEqual(r2.status_code, 200)
        self.assertNotIn('سوراخ‌کاری این اندازهٔ سفارش', r2.content.decode())

    def test_files_outside_media_root(self):
        """فایل‌های سفارش بیرون از media می‌مانند — فقط ادمین می‌رسد."""
        order, item, _ = self._gen()
        d = order_drill_dir(item)
        media = str(getattr(settings, 'MEDIA_ROOT', ''))
        self.assertNotIn(str(d), media[:len(str(d))] if media else '@')
        self.assertTrue(d.is_relative_to(Path(settings.DATA_DIR)))


@override_settings(DR_SOURCE_DIR=str(FIX / 'dayan32'))
class DrillScanDeliveryTest(TestCase):
    """فاز ۴ — حلقهٔ آخر تولید: اسکن ایستگاه سوراخ‌کاری (مأموریت §۴).

    سفارشِ محصولِ نقشه‌دار فایل‌های همان اندازه را در پوشهٔ خودش دارد؛
    اسکنِ قطعه باید همان فایل را بدهد — نه فایل آرشیو خام (اندازهٔ
    پیش‌فرض). قطعهٔ چندنمونه‌ای (سه طبقهٔ هم‌بارکد): هر اسکن فایلِ بعدی +
    فهرست همهٔ فایل‌ها در پیام؛ هیچ انتخاب تصادفی‌ای نیست."""

    SHELF_BC = '32.60.200.581.0x288.0.7'   # طبقهٔ ثابت (۶ کانال الیت)

    def setUp(self):
        # DATA_DIR موقت — فایل‌های تولیدی تست، محیط توسعه را نمی‌شکند
        _isolated_data_dir(self)
        shutil.rmtree(_orders_root(), ignore_errors=True)
        # طبقهٔ ×۳ در BOM ولی یک فایل دریل — همان سناریوی نمونه‌های مازاد
        from .test_bootstrap_instances import _tmp_copy
        self.tmp = _tmp_copy('dayan32')
        with override_settings(DR_SOURCE_DIR=str(self.tmp)):
            self.p = _product(['melamin.CUT', '3mm.CUT'], 'dayan32', 'm6-scan')
        from product.models import ProductBOM
        ProductBOM.objects.filter(product=self.p, part__f3=self.SHELF_BC)\
            .update(quantity=3)
        with override_settings(DR_SOURCE_DIR=str(self.tmp)):
            bootstrap_product_blueprint(self.p)
        from geometry.dbtests._helpers import approve_all_blueprint_items
        approve_all_blueprint_items(self.p)
        from product.models import Part
        Part.objects.filter(productbom__product=self.p).update(
            routing_code='dr.pvc')
        self.order, self.item = _order_with_item(self.p, 32, 60, 220)
        self.order.generate_tasks()
        # ایستگاه برش انجام شده → تسک‌های سوراخ‌کاری آمادهٔ اسکن‌اند
        from product.models import ProductionTask
        ProductionTask.objects.filter(order_item=self.item,
                                      station_name='dr')\
            .update(status='pending')
        # کارگر واقعی ایستگاه سوراخ‌کاری: گروه «۱» + پروفایل dr
        from django.contrib.auth.models import Group, User
        from product.models import WorkerProfile
        worker = User.objects.create_user('m6_dr_worker', 'dr@b.c', 'x')
        worker.groups.add(Group.objects.get_or_create(name='1')[0])
        WorkerProfile.objects.create(user=worker, stage='dr')
        self.worker = worker
        self.client.force_login(worker)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)
        shutil.rmtree(_orders_root(), ignore_errors=True)

    def _scan(self, barcode):
        return self.client.post(reverse('scan_part_dr'), {'barcode': barcode})

    def _dr_task(self, f3):
        """تسک سوراخ‌کاری قطعهٔ داینامیکِ سفارش (بارکد چاپ‌شده روی قطعه)."""
        from product.models import ProductionTask
        return ProductionTask.objects.get(
            order_item=self.item, station_name='dr', part__base_part__f3=f3)

    def test_multi_instance_part_serves_one_file_per_scan(self):
        """سه طبقهٔ هم‌بارکد: اسکن ۱، ۲ و ۳ → فایل‌های ۱، ۲ و ۳ — و پیام
        هر بار فهرست کامل را می‌گوید تا اپراتور بی‌ابهام ببیند."""
        from product.models import Part
        shelf = Part.objects.get(f3=self.SHELF_BC)
        rep = order_drill_report(self.item)
        names = sorted(f"{p['file']}.scx" for p in rep['panels'].values()
                       if p.get('bom_part_id') == shelf.pk)
        self.assertEqual(len(names), 3, 'سه نمونهٔ طبقه = سه فایل')
        task = self._dr_task(self.SHELF_BC)
        self.assertEqual(task.quantity, 3)
        seen = []
        for i in range(3):
            r = self._scan(task.part.f3)
            self.assertEqual(r.status_code, 200, r.content)
            data = r.json()
            self.assertTrue(data['success'], data)
            # آدرسِ endpoint سفارش — نه آرشیو خام
            self.assertIn('/dr/order-file/', data['download_url'])
            fname = data['download_url'].rstrip('/').split('/')[-1]
            self.assertIn(fname, names)
            seen.append(fname)
            # ابهام نمایش داده می‌شود: فهرست همهٔ فایل‌ها در پیام
            for n in names:
                self.assertIn(n, data['message'])
        self.assertEqual(len(set(seen)), 3)     # هر اسکن فایلِ بعدی
        # محتوای دانلود = عین فایل پوشهٔ سفارش
        for fname in seen:
            rr = self.client.get(reverse('download_order_dr_file',
                                        args=[self.item.pk, fname]))
            self.assertEqual(rr.status_code, 200)
            self.assertEqual(rr.content,
                             (order_drill_dir(self.item) / fname).read_bytes())

    def test_single_panel_part_serves_its_file(self):
        """قطعهٔ تک‌نمونه: فایل همان نمونه — بدون نوبت و بدون ابهام."""
        from product.models import Part
        rep = order_drill_report(self.item)
        by_part = {}
        for p in rep['panels'].values():
            by_part.setdefault(p.get('bom_part_id'), []).append(p)
        singles = [pk for pk, ps in by_part.items() if pk and len(ps) == 1]
        self.assertTrue(singles, 'دایان۳۲ باید قطعهٔ تک‌نمونه داشته باشد')
        part = Part.objects.get(pk=singles[0])
        task = self._dr_task(part.f3)
        r = self._scan(task.part.f3)
        self.assertEqual(r.status_code, 200, r.content)
        data = r.json()
        self.assertTrue(data['success'], data)
        fname = f"{by_part[part.pk][0]['file']}.scx"
        self.assertTrue(data['download_url'].endswith(fname + '/'),
                        data['download_url'])
        self.assertIn(fname, data['message'])

    def test_legacy_product_still_serves_archive(self):
        """محصول بدون نقشه: همان مسیر قدیمی — endpoint سفارش در کار نیست
        و پاسخ فقط از مسیر آرشیو خام می‌آید (رفتار قبلی عیناً)."""
        p2 = _product(['melamin.CUT', '3mm.CUT'], 'dayan32', 'm6-scan-legacy')
        from product.models import Part, ProductionTask
        Part.objects.filter(productbom__product=p2).update(routing_code='dr.pvc')
        order2, item2 = _order_with_item(p2, 32, 60, 220)
        order2.generate_tasks()
        task = ProductionTask.objects.get(
            order_item=item2, station_name='dr',
            part__base_part__f3=self.SHELF_BC)
        task.status = 'pending'
        task.save(update_fields=['status'])
        r = self._scan(task.part.f3)
        self.assertEqual(r.status_code, 200, r.content)
        data = r.json()
        self.assertTrue(data['success'], data)
        self.assertNotIn('download_order_dr_file',
                          json.dumps(data, ensure_ascii=False))

    def test_engine_order_without_files_gives_no_archive_fallback(self):
        """سفارشِ نقشه‌دار که فایل همان اندازه را ندارد (حلِ خراب): هیچ
        فایل آرشیوی جای آن داده نمی‌شود — فقط هشدار صریح (§۱۵)."""
        order, item = _order_with_item(self.p, 10, 60, 220)  # پهنای حل‌نشده
        order.generate_tasks()
        self.assertEqual(stored_order_files(item), [])
        from product.models import ProductionTask
        ProductionTask.objects.filter(order_item=item, station_name='dr')\
            .update(status='pending')
        task = ProductionTask.objects.get(
            order_item=item, station_name='dr',
            part__base_part__f3=self.SHELF_BC)
        r = self._scan(task.part.f3)
        self.assertEqual(r.status_code, 200, r.content)
        data = r.json()
        self.assertTrue(data['success'], data)
        self.assertNotIn('download_url', data)
        self.assertIn('تولید نشده', data['message'])

    def test_download_order_file_guards(self):
        """دسترسی و نام فایل: غیرداخلی رد؛ نام غلط/پیمایش مسیر → 404."""
        rep = order_drill_report(self.item)
        fname = next(p['file'] for p in rep['panels'].values()) + '.scx'
        # کاربر ناشناس → رد
        self.client.logout()
        r = self.client.get(reverse('download_order_dr_file',
                                    args=[self.item.pk, fname]))
        self.assertIn(r.status_code, (302, 403))
        # کاربر داخلی ولی نام غلط → 404
        self.client.force_login(self.worker)
        r = self.client.get(reverse('download_order_dr_file',
                                    args=[self.item.pk, 'nope.scx']))
        self.assertEqual(r.status_code, 404)
        # پیمایش مسیر (نام خارج از مجموعهٔ ذخیره‌شده) → 404
        r = self.client.get(
            f"/dr/order-file/{self.item.pk}/x/..%2F..%2Fetc%2Fpasswd/")
        self.assertEqual(r.status_code, 404)


if __name__ == '__main__':
    import unittest
    unittest.main()
