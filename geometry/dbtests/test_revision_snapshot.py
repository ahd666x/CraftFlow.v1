# -*- coding: utf-8 -*-
"""تست‌های اجباری P0 — یکسان‌سازی نسخهٔ فروشگاه، سفارش و تولید (§۳-۵).

سناریوهای مأموریت:
  A) انتشار نسخهٔ جدید بین «افزودن به سبد» و «ثبت سفارش» — سفارش از
     همان نسخه‌ای می‌آید که مشتری پیکربندی کرده، نه نسخهٔ جدید.
  B) سفارش ثبت‌شده با نسخهٔ ۱؛ نسخهٔ ۲ ساخته و منتشر می‌شود؛ تولید مجدد
     فایل سفارش فقط از نسخهٔ ۱.
  C) پارامترهای سفارشی مشتری (نه فقط W/H/D) تا فایل CNC زنده می‌مانند.
  D) انتشار هم‌زمان با ثبت سفارش — هیچ اسنپ‌شات ترکیبی ساخته نمی‌شود.

همهٔ جریان‌ها از HTTP واقعی می‌گذرند: صفحهٔ محصول → سبد → تسویه →
دستور تولید → فایل‌های ماشین‌کاری.
"""

import copy
import json
import shutil
from pathlib import Path

from django.conf import settings
from django.test import TestCase, override_settings
from django.urls import reverse

from geometry.order_flow import (ensure_order_drill_files, order_drill_report,
                                 stored_order_files)
from geometry.services import (approved_revision, bootstrap_product_blueprint,
                               draft_revision, published_revision,
                               save_revision, set_published)

FIX = Path(__file__).resolve().parents[2] / 'product' / 'tests' / 'fixtures' / 'drill'


def _orders_root_path() -> Path:
    return Path(settings.DATA_DIR) / 'geometry' / 'orders'


def _isolated_data_dir(testcase):
    """DATA_DIR موقت — فایل‌های تولیدی تست، محیط توسعه را نمی‌شکند."""
    import tempfile
    tmp = tempfile.mkdtemp(prefix='cf-snapdata-')
    ov = override_settings(DATA_DIR=tmp)
    ov.enable()
    testcase.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
    testcase.addCleanup(ov.disable)
    return tmp


def _product(cut_names, sample, slug):
    from product.cut_import import materialize_cutlists, parse_cutlist
    from product.models import Product, ProductCategory
    cat, _ = ProductCategory.objects.get_or_create(name='هندسه-اسنپ‌شات')
    p = Product.objects.create(name=f'اسنپ‌شات {sample}', category=cat, slug=slug)
    cls = []
    for name in cut_names:
        r = parse_cutlist(name, (FIX / sample / name).read_bytes())
        cls.extend(r if isinstance(r, list) else [r])
    materialize_cutlists(p, cls)
    return p


@override_settings(DR_SOURCE_DIR=str(FIX / 'dayan32'))
class RevisionSnapshotTest(TestCase):
    """جریان کامل سبد → سفارش → تولید با نسخهٔ پین‌شدهٔ مشتری."""

    def setUp(self):
        _isolated_data_dir(self)
        self.p = _product(['melamin.CUT', '3mm.CUT'], 'dayan32', 'snap-dayan32')
        bootstrap_product_blueprint(self.p)
        from geometry.dbtests._helpers import approve_all_blueprint_items
        self.rev1 = approve_all_blueprint_items(self.p)
        set_published(self.p, True)
        # کاربر خریدار: staff (می‌بیند قیمت می‌تواند سبد را پر کند)
        from django.contrib.auth.models import User
        self.user = User.objects.create_user('snap_buyer', 'b@b.c', 'x',
                                             is_staff=True)
        self.client.force_login(self.user)
        from product.models import Part
        Part.objects.filter(productbom__product=self.p).update(
            routing_code='dr.pvc')

    def tearDown(self):
        shutil.rmtree(_orders_root_path(), ignore_errors=True)

    # ── کمک‌ها: جریان واقعی HTTP ──────────────────────────────────────

    def _add(self, params=None, length=32, width=60, height=200):
        data = {'quantity': 1}
        for k, v in (('length', length), ('width', width),
                     ('height', height)):
            if v is not None:
                data[k] = v
        if params is not None:
            data['bp_params'] = json.dumps(params)
        return self.client.post(reverse('cart:cart_add', args=[self.p.pk]),
                                data, follow=True)

    def _checkout(self):
        return self.client.post(reverse('storefront:checkout'), {
            'shipping_address': 'تهران، خیابان نمونه، پلاک ۱',
            'phone': '09120000000', 'name': 'خریدار تست',
        }, follow=True)

    def _order_with_item(self):
        from product.models import Order, OrderItem
        order = OrderItem.objects.select_related('order').latest('pk').order
        item = OrderItem.objects.filter(order=order).first()
        return order, item

    def _republish(self, mutate):
        """بازنگری تازه از روی سند فعلی + تأیید + انتشار — مثل کار طراح."""
        from geometry.services import RevisionError, approve_revision
        base = draft_revision(self.p) or approved_revision(self.p)
        doc = copy.deepcopy(base.data)
        mutate(doc)
        rev, _errs = save_revision(self.p, doc, origin='manual')
        try:
            approve_revision(self.p, rev)
        except RevisionError as e:
            if 'مرزی' not in str(e):
                raise
            approve_revision(self.p, rev, override_reason='بازبینی تست')
        set_published(self.p, True)
        return rev

    def _gen(self, item):
        from product.models import ProductionTask
        ProductionTask.objects.filter(order_item=item).update(status='pending')
        return ensure_order_drill_files(item)

    # ── سناریو A: انتشار بین سبد و ثبت ───────────────────────────────

    def test_scenario_a_order_uses_customers_revision(self):
        """نسخهٔ ۱ منتشر است؛ مشتری پیکربندی می‌کند و به سبد می‌گذارد؛
        نسخهٔ ۲ (پیش‌فرضِ طبقهٔ ثابت ۱۰۰میلی پایین‌تر) منتشر می‌شود؛ سفارش
        نهایی می‌شود. فایل‌ها باید از نسخهٔ ۱ — چیزی که مشتری دیده.

        مشتری اسلایدرِ «ارتفاع طبقهٔ ثابت ۱» را دست نزده (در bp_params
        نیست) → مقدار از پیش‌فرضِ سند می‌آید؛ پیش‌فرض نسخهٔ ۱ = ۴۸۴ و
        نسخهٔ ۲ = ۵۸۴ — مانیفست سفارش باید ۴۸۴ را نشان دهد."""
        r = self._add({'thick': 16, 'plinth': 60})
        self.assertEqual(r.status_code, 200)
        from cart.models import CartItem
        item = CartItem.objects.get(product=self.p)
        self.assertEqual(item.blueprint_revision_id, self.rev1.pk)
        self.assertEqual(item.blueprint_params, {'thick': 16, 'plinth': 60})

        # طراح پیش‌فرض طبقهٔ ثابت را ۱۰۰میلی جابه‌جا و منتشر می‌کند
        def move_shelf_default(doc):
            for p_ in doc['params']:
                if p_.get('key') == 'shelf1_y':
                    p_['expr'] = 584
                    return
            raise AssertionError('پارامتر shelf1_y پیدا نشد')
        rev2 = self._republish(move_shelf_default)
        self.assertEqual(published_revision(self.p).pk, rev2.pk)

        self._checkout()
        order, order_item = self._order_with_item()
        from geometry.models import OrderBlueprintPin
        pin = OrderBlueprintPin.objects.get(order_item=order_item)
        self.assertEqual(pin.revision_id, self.rev1.pk,
                         'سفارش باید نسخهٔ انتخاب مشتری را پین کند')
        self.assertEqual(pin.source, 'order')
        self.assertEqual(pin.params, {'thick': 16, 'plinth': 60})

        order.generate_tasks()
        rep = self._gen(order_item)
        self.assertTrue(rep['ok'], rep)
        self.assertEqual(rep['revision'], self.rev1.number)
        self.assertEqual(rep['pin_source'], 'order')
        self.assertEqual(rep['params_source'], 'order')
        manifest = order_drill_report(order_item)
        self.assertEqual(manifest['revision'], self.rev1.number)
        self.assertEqual(manifest['revision_source'], 'order_pin')
        # اثبات هندسی: طبقهٔ ثابت از پیش‌فرضِ نسخهٔ ۱ (۴۸۴) نه نسخهٔ ۲ (۵۸۴)
        self.assertEqual(manifest['params']['shelf1_y'], 484)
        # پارامتر مشتری هم عیناً زنده است
        self.assertEqual(manifest['params']['plinth'], 60)

    # ── سناریو B: تولید مجدد، همان نسخه ──────────────────────────────

    def test_scenario_b_regenerate_keeps_order_revision(self):
        self._add({'thick': 16, 'plinth': 60})
        self._checkout()
        order, order_item = self._order_with_item()
        order.generate_tasks()

        def move_shelf_default(doc):
            for p_ in doc['params']:
                if p_.get('key') == 'shelf1_y':
                    p_['expr'] = 584
                    return
        rev2 = self._republish(move_shelf_default)

        rep1 = self._gen(order_item)
        before = {n: (Path(rep1['dir']) / n).read_bytes()
                  for n in stored_order_files(order_item)
                  if n.endswith('.scx')}
        # پاک‌شدن پوشه (مثل پاک‌شدن دیسک) → تولید مجدد همان باید باشد
        shutil.rmtree(rep1['dir'], ignore_errors=True)
        rep2 = self._gen(order_item)
        self.assertEqual(rep2['revision'], self.rev1.number,
                         'نسخهٔ فعلی محصول ربطی به سفارش قدیمی ندارد')
        self.assertGreater(rev2.number, self.rev1.number)
        after = {n: (Path(rep2['dir']) / n).read_bytes()
                 for n in stored_order_files(order_item)
                 if n.endswith('.scx')}
        self.assertEqual(before, after, 'تولید مجدد باید بیت‌به‌بیت یکی باشد')

    # ── سناریو C: پارامترهای سفارشی تا فایل CNC ─────────────────────

    def test_scenario_c_custom_params_drive_files(self):
        """طبقهٔ ثابت روی ۷۰۰ (به‌جای ۴۸۴) و ارتفاع ۲۲۰: فایل‌ها باید
        از همین‌ها حل شوند — مختصات سوراخ‌های متصل جابه‌جا شده باشند."""
        self._add({'thick': 16, 'plinth': 60, 'shelf1_y': 700}, height=220)
        self._checkout()
        order, item_high = self._order_with_item()
        order.generate_tasks()
        rep = self._gen(item_high)
        self.assertTrue(rep['ok'], rep)
        manifest = order_drill_report(item_high)
        self.assertEqual(manifest['params']['shelf1_y'], 700)
        self.assertEqual(manifest['params']['H'], 2200.0)
        self.assertEqual(manifest['params']['plinth'], 60)

        # سفارش دوم با همان ابعاد ولی طبقهٔ ۴۸۴ — فایل‌ها باید فرق کنند
        self._add({'thick': 16, 'plinth': 60, 'shelf1_y': 484}, height=220)
        self._checkout()
        from product.models import OrderItem
        order2 = OrderItem.objects.latest('pk').order
        item_low = OrderItem.objects.filter(order=order2).first()
        order2.generate_tasks()
        rep2 = self._gen(item_low)
        self.assertTrue(rep2['ok'], rep2)
        m_low = order_drill_report(item_low)
        self.assertEqual(m_low['params']['shelf1_y'], 484)

        # اثبات هندسی: جابه‌جایی طبقه باید در فایل‌ها دیده شود — مجموعهٔ
        # scx دو سفارش باید متفاوت باشد (سوراخ کانال وادار دنبال طبقه رفت)
        files_high = {n: (Path(rep['dir']) / n).read_bytes()
                      for n in stored_order_files(item_high)
                      if n.endswith('.scx')}
        files_low = {n: (Path(rep2['dir']) / n).read_bytes()
                     for n in stored_order_files(item_low)
                     if n.endswith('.scx')}
        self.assertEqual(set(files_high), set(files_low),
                         'همان قطعات، همان نام فایل‌ها')
        self.assertNotEqual(files_high, files_low,
                            'طبقهٔ متفاوت باید سوراخ‌ها را جابه‌جا کند')

    # ── سناریو D: بدون اسنپ‌شات ترکیبی ───────────────────────────────

    def test_scenario_d_no_mixed_snapshot(self):
        """نسخهٔ ۲ پارامتر نمایان تازه‌ای اضافه می‌کند؛ سفارشِ سبدِ نسخهٔ ۱
        باید پینِ سالم بگیرد: نسخهٔ ۱ + فقط پارامترهای سندِ نسخهٔ ۱ — نه
        ترکیب پارامترهای دو نسخه."""
        self._add({'thick': 16, 'plinth': 60, 'shelf1_y': 484})
        from cart.models import CartItem
        self.assertEqual(CartItem.objects.get(product=self.p)
                         .blueprint_params['plinth'], 60)

        def add_param(doc):
            doc['params'].append(
                {'key': 'coat_h', 'label': 'ارتفاع بدنه‌پوش', 'expr': 500,
                 'min': 100, 'max': 8000, 'visible': True})
        rev2 = self._republish(add_param)
        self.assertEqual(published_revision(self.p).pk, rev2.pk)

        self._checkout()
        order, order_item = self._order_with_item()
        order.generate_tasks()
        rep = self._gen(order_item)
        self.assertTrue(rep['ok'], rep)
        # پین: نسخهٔ ۱ (انتخاب مشتری)، پارامترها فقط از سند نسخهٔ ۱
        from geometry.models import OrderBlueprintPin
        pin = OrderBlueprintPin.objects.get(order_item=order_item)
        self.assertEqual(pin.revision_id, self.rev1.pk)
        self.assertEqual(set(pin.params), {'thick', 'plinth', 'shelf1_y'})
        # و حل واقعی از همان پارامترها — پارامتر تازهٔ نسخهٔ ۲ در کار نیست
        manifest = order_drill_report(order_item)
        self.assertEqual(manifest['params']['plinth'], 60)
        self.assertEqual(manifest['params']['shelf1_y'], 484)
        self.assertNotIn('coat_h', manifest['params'])

    # ── اعتبارسنجی مرز سبد ───────────────────────────────────────────

    def test_cart_add_rejects_unsolvable_config(self):
        """پهنای ۱۰ سانتی‌متر: افزودن به سبد باید همین‌جا رد شود، نه در خط
        تولید.

        r89: با بازهٔ فروشِ از-نیازِ سند (min=320)، این پهنا «هم‌خوان نیست»
        اعلام می‌شود و همان گرهٔ قدیمی را نگه می‌دارد (رد در مرز سبد)؛
        پهنای داخل بازه ولی ناهم‌خوان پیکربندی همان پیام قبلی را می‌گیرد."""
        r = self._add({'thick': 16, 'plinth': 60, 'shelf1_y': 484},
                      length=10, width=60, height=200)
        from cart.models import CartItem
        self.assertEqual(CartItem.objects.filter(product=self.p).count(), 0)
        msgs = [str(m) for m in r.wsgi_request._messages]
        self.assertTrue(any('قابل ساخت نیست' in m or 'هم‌خوان نیست' in m
                            for m in msgs), msgs)

    def test_two_configs_same_dims_are_separate_rows(self):
        """همان محصول، همان ابعاد، طبقهٔ ثابت متفاوت → دو ردیف مستقل سبد."""
        self._add({'thick': 16, 'plinth': 60, 'shelf1_y': 484})
        self._add({'thick': 16, 'plinth': 60, 'shelf1_y': 700})
        from cart.models import CartItem
        items = CartItem.objects.filter(product=self.p)
        self.assertEqual(items.count(), 2)
        self.assertEqual({i.blueprint_params['shelf1_y'] for i in items},
                         {484, 700})

    def test_bp_display_skips_body_params(self):
        """نمایش سبد فقط پارامترهای غیرابعادی — W/H/D در فیلدهای ابعادند."""
        self._add({'thick': 16, 'plinth': 60, 'shelf1_y': 484})
        from cart.models import CartItem
        labels = [lbl for lbl, _v in
                  CartItem.objects.get(product=self.p).blueprint_display]
        self.assertIn('ضخامت ورق', labels)
        self.assertIn('ارتفاع پاسنگ', labels)
        self.assertNotIn('پهنا', labels)
        self.assertNotIn('ارتفاع', labels)
        self.assertNotIn('عمق', labels)

    # ── محصول موتور بدون نسخهٔ منتشرشده ──────────────────────────────

    def test_engine_without_published_revision_no_snapshot_no_fallback(self):
        """geometry_def هست ولی منتشر نشده: سبد بدون اسنپ‌شات می‌ماند،
        سفارش آنلاین صریحاً متوقف می‌شود (نه فایلِ بی‌صدای نسخهٔ فعلی)؛
        و فروشگاه خطای ساختاریافته — نه fallback رسپی."""
        p2 = _product(['melamin.CUT', '3mm.CUT'], 'dayan32', 'snap-nopub')
        bootstrap_product_blueprint(p2)
        from geometry.dbtests._helpers import approve_all_blueprint_items
        approve_all_blueprint_items(p2)          # تأیید ولی بدون انتشار
        from product.models import Part
        Part.objects.filter(productbom__product=p2).update(routing_code='dr.pvc')

        self.p = p2
        self._add({'thick': 16, 'plinth': 60, 'shelf1_y': 484})
        from cart.models import CartItem
        item = CartItem.objects.get(product=p2)
        self.assertIsNone(item.blueprint_revision_id,
                          'بدون انتشار، اسنپ‌شاتی وجود ندارد')
        self.assertEqual(item.blueprint_params, {})
        # ثبت سفارش آنلاین متوقف — پیام صریح، سفارش یتیم ساخته نمی‌شود
        r = self._checkout()
        self.assertEqual(r.status_code, 400)
        self.assertIn('مدل سه‌بعدی منتشرشده', r.content.decode())
        from product.models import Order
        self.assertEqual(Order.objects.count(), 0)
        # سبد سر جایش است (مشتری می‌تواند بقیه را جدا پیگیری کند)
        self.assertTrue(CartItem.objects.filter(product=p2).exists())
        # فروشگاه: خطای ساختاریافتهٔ not_published — نه برگشت به مسیر قدیم
        self.p.model3d_enabled = False
        self.p.save(update_fields=['model3d_enabled'])
        r = self.client.get(reverse('product_model3d_json', args=[p2.slug]))
        self.assertEqual(r.status_code, 403)
        self.assertEqual(r.json()['error']['code'], 'not_published')

    # ── زنجیرهٔ کامل §۸: پیکربندی → سبد → ثبت → اسکن ایستگاه ─────────

    def test_full_chain_config_to_scan(self):
        """زنجیرهٔ یکپارچهٔ تولید (مأموریت §۸، تست‌های C): مشتری طبقهٔ ثابت
        را ۷۰۰ می‌چیند و ارتفاع ۲۲۰ می‌خرد؛ سفارش؛ فایل همان اندازه و همان
        پیکربندی؛ اسکن ایستگاه سوراخ‌کاری همان فایل آیتم را می‌دهد."""
        self._add({'thick': 16, 'plinth': 60, 'shelf1_y': 700}, height=220)
        self._checkout()
        order, item = self._order_with_item()
        order.generate_tasks()

        from product.models import ProductionTask
        ProductionTask.objects.filter(order_item=item,
                                      station_name='dr').update(status='pending')
        task = ProductionTask.objects.get(
            order_item=item, station_name='dr',
            part__base_part__f3='32.60.200.581.0x288.0.7')
        # BOM طبیعی دایان۳۲: هر فایل یک ردیف کمّیتِ ۱ — نوبت‌دهی
        # چندنمونه‌ایِ هم‌بارکد در DrillScanDeliveryTest اثبات شده است.
        self.assertEqual(task.quantity, 1)

        # اسکن → فایل همان آیتم، از پیکربندی مشتری (کارگر ایستگاه dr)
        from django.contrib.auth.models import Group, User
        from product.models import WorkerProfile
        worker = User.objects.create_user('snap_dr', 'dr@b.c', 'x')
        worker.groups.add(Group.objects.get_or_create(name='1')[0])
        WorkerProfile.objects.create(user=worker, stage='dr')
        self.client.force_login(worker)
        from geometry.order_flow import order_drill_report
        r = self.client.post(reverse('scan_part_dr'),
                              {'barcode': task.part.f3})
        self.assertEqual(r.status_code, 200, r.content)
        data = r.json()
        self.assertTrue(data['success'], data)
        self.assertIn('/dr/order-file/', data['download_url'])
        fname = data['download_url'].rstrip('/').split('/')[-1]
        self.assertIn(fname, data['message'])
        manifest = order_drill_report(item)
        self.assertEqual(manifest['params']['shelf1_y'], 700)
        self.assertEqual(manifest['params']['H'], 2200.0)
        self.assertEqual(manifest['revision_source'], 'order_pin')
        # اسکن دوم: دیگر در صف نیست
        r = self.client.post(reverse('scan_part_dr'),
                             {'barcode': task.part.f3})
        self.assertEqual(r.status_code, 404)
