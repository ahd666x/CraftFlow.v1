"""تست پیامک محمولهٔ ماشین: یک پیامک برای بار کامل یک ماشین با اقلامش.

منطق تشخیص پایان بارگیری: دکمهٔ «پایان بارگیری» پایین گزارش ارسال‌شده‌ها با
فیلتر پلاک و تاریخ (فوری و دستی؛ فقط محمولهٔ همان روز) یا وقفهٔ زمانی از
آخرین اسکن هر (نماینده، پلاک، روز) که طولش قابل تنظیم است (ادمین > env >
۱۰ دقیقه). اسکن فقط ثبت می‌کند؛ flush (دکمه/کامند/cron/اسکن
بعدی) گروه‌های باز را با یک پیامک جمعی می‌فرستد.
"""
from datetime import timedelta
from io import StringIO

import jdatetime
from django.contrib.auth.models import Group, User
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import UserProfile
from product.models import (
    Customer, Order, OrderItem, Product, ProductCategory, WorkerProfile,
)
from product.sms_notifications import build_shipment_message, send_pending_shipment_sms
from sms.models import SmsLog


@override_settings(SMS_BACKEND='test', SMS_FLUSH_IDLE_MINUTES=60)
class ShipmentSmsTestsBase(TestCase):
    """کلاس پایه — وقفهٔ ۶۰ دقیقه‌ای تا flush داخل اسکن چیزی نفرستد."""

    @classmethod
    def setUpTestData(cls):
        cls.group1 = Group.objects.get_or_create(name='1')[0]
        cls.rep = User.objects.create_user('rep', password='testpass', first_name='نماینده')
        cls.rep.groups.add(Group.objects.get_or_create(name='نماینده')[0])
        UserProfile.objects.create(user=cls.rep, phone='09121112233')
        cls.worker = User.objects.create_user('worker', password='testpass')
        cls.worker.groups.add(cls.group1)
        WorkerProfile.objects.create(user=cls.worker, stage='shipping')
        cls.staff = User.objects.create_superuser('boss', password='testpass')
        cls.customer_obj = Customer.objects.create(name='مشتری آزمون', phone='09350000000')
        cls.category = ProductCategory.objects.create(name='میز')
        cls.product = Product.objects.create(
            category=cls.category, name='میز فیدان', base_price=1000)

    @classmethod
    def make_order_item(cls, number='SMS-1', quantity=1, rep=None):
        order = Order.objects.create(
            user=rep or cls.rep, customer=cls.customer_obj, number=number)
        item = OrderItem.objects.create(order=order, product=cls.product, quantity=quantity)
        return order, item

    def scan_ship(self, unit, plate):
        """بسته‌بندی + اسکن ارسال یک واحد با پلاک داده‌شده."""
        unit.is_packed = True
        unit.save()
        response = self.client.post(
            reverse('scan_packaging_unit', args=[unit.id]), {'plate': plate})
        self.assertEqual(response.status_code, 302)
        unit.refresh_from_db()
        self.assertTrue(unit.is_shipped)
        return unit


class ScanDoesNotSendImmediatelyTests(ShipmentSmsTestsBase):
    def setUp(self):
        self.client.login(username='worker', password='testpass')

    def test_scan_ships_without_sms(self):
        order, item = self.make_order_item(quantity=2)
        unit = item.packaging_units.first()
        self.scan_ship(unit, '12ب345-11')
        self.assertEqual(SmsLog.objects.count(), 0)
        self.assertIsNone(unit.sms_sent_at)

    def test_already_shipped_unit_does_not_change_anything(self):
        order, item = self.make_order_item()
        unit = item.packaging_units.first()
        unit.is_packed = True
        unit.is_shipped = True
        unit.save()
        self.client.post(reverse('scan_packaging_unit', args=[unit.id]), {'plate': '12ب345-11'})
        self.assertEqual(SmsLog.objects.count(), 0)


class TruckLoadFlushTests(ShipmentSmsTestsBase):
    """یک پیامک برای بار کامل یک ماشین (همان پلاک) با همهٔ اقلام."""

    def setUp(self):
        self.client.login(username='worker', password='testpass')

    def test_one_sms_for_whole_truck_load(self):
        order, item1 = self.make_order_item(number='SMS-1', quantity=2)
        _, item2 = self.make_order_item(number='SMS-2', quantity=1)
        item2.notes = 'مدل کشوئی'
        item2.save()
        for unit in list(item1.packaging_units.all()) + list(item2.packaging_units.all()):
            self.scan_ship(unit, '12ب345-11')

        # هیچ پیامکی تا پایان وقفه نمی‌رود
        self.assertEqual(SmsLog.objects.count(), 0)

        logs = send_pending_shipment_sms(idle_minutes=0)
        self.assertEqual(len(logs), 1)
        log = logs[0]
        self.assertEqual(log.status, 'sent')
        self.assertEqual(log.receptor, '09121112233')
        self.assertEqual(log.ref, 'ship-plate-12ب345-11')
        # بار کامل ماشین: هر دو سفارش با تعداد درست، مثل جدول برگهٔ ترخیص
        self.assertIn('پلاک: 12ب345-11', log.message)
        self.assertIn('سفارش SMS-1 — میز میز فیدان | تعداد: 2', log.message)
        self.assertIn('سفارش SMS-2 — میز میز فیدان | تعداد: 1', log.message)
        self.assertIn('توضیحات: مدل کشوئی', log.message)

        # همهٔ واحدهای محموله علامت خورده‌اند و flush دوم تکرار نمی‌کند
        units = list(item1.packaging_units.all()) + list(item2.packaging_units.all())
        for unit in units:
            unit.refresh_from_db()
            self.assertIsNotNone(unit.sms_sent_at)
        self.assertEqual(send_pending_shipment_sms(idle_minutes=0), [])
        self.assertEqual(SmsLog.objects.count(), 1)

    def test_fresh_group_waits_for_idle(self):
        order, item = self.make_order_item()
        unit = self.scan_ship(item.packaging_units.first(), '12ب345-11')
        # با وقفهٔ ۳۰ دقیقه‌ای، گروهِ تازه ارسال نمی‌شود
        self.assertEqual(send_pending_shipment_sms(idle_minutes=30), [])
        unit.refresh_from_db()
        self.assertIsNone(unit.sms_sent_at)
        # با وقفهٔ صفر همان گروه ارسال می‌شود
        logs = send_pending_shipment_sms(idle_minutes=0)
        self.assertEqual(len(logs), 1)

    def test_backdated_load_flushes_with_default_idle(self):
        order, item = self.make_order_item()
        unit = self.scan_ship(item.packaging_units.first(), '12ب345-11')
        # بارگیری ۴۰ دقیقه پیش تمام شده (فراتر از وقفهٔ پیش‌فرض ۱۰ دقیقه)
        PackagingUnit = type(unit)
        PackagingUnit.objects.filter(pk=unit.pk).update(
            shipped_at=timezone.now() - timedelta(minutes=40))
        logs = send_pending_shipment_sms()  # idle پیش‌فرض از تنظیمات override شده: ۶۰ → نمی‌فرستد
        self.assertEqual(logs, [])
        logs = send_pending_shipment_sms(idle_minutes=10)
        self.assertEqual(len(logs), 1)
        self.assertIn('تاریخ:', logs[0].message)

    def test_each_truck_gets_own_sms(self):
        order, item = self.make_order_item(quantity=3)
        units = list(item.packaging_units.all())
        self.scan_ship(units[0], '11آ111-11')
        self.scan_ship(units[1], '11آ111-11')
        self.assertEqual(len(send_pending_shipment_sms(idle_minutes=0)), 1)
        self.scan_ship(units[2], '22ب222-22')  # ماشین بعدی
        logs = send_pending_shipment_sms(idle_minutes=0)
        self.assertEqual(len(logs), 1)
        self.assertEqual(logs[0].ref, 'ship-plate-22ب222-22')
        self.assertEqual(SmsLog.objects.count(), 2)

    def test_multi_rep_same_plate_one_sms_each(self):
        rep2 = User.objects.create_user('rep2', password='testpass')
        UserProfile.objects.create(user=rep2, phone='09354445566')
        _, item1 = self.make_order_item(number='SMS-R1', quantity=1)
        _, item2 = self.make_order_item(number='SMS-R2', quantity=1, rep=rep2)
        self.scan_ship(item1.packaging_units.first(), '33ج333-33')
        self.scan_ship(item2.packaging_units.first(), '33ج333-33')

        logs = send_pending_shipment_sms(idle_minutes=0)
        self.assertEqual(len(logs), 2)
        receptors = {log.receptor for log in logs}
        self.assertEqual(receptors, {'09121112233', '09354445566'})
        for log in logs:
            self.assertIn('پلاک: 33ج333-33', log.message)
        # هر پیامک فقط اقلام نمایندهٔ خودش
        by_rec = {log.receptor: log.message for log in logs}
        self.assertIn('SMS-R1', by_rec['09121112233'])
        self.assertNotIn('SMS-R2', by_rec['09121112233'])
        self.assertIn('SMS-R2', by_rec['09354445566'])
        self.assertNotIn('SMS-R1', by_rec['09354445566'])

    def test_order_without_representative_marked_silently(self):
        order, item = self.make_order_item(number='SMS-NR')
        Order.objects.filter(pk=order.pk).update(user=None)
        unit = self.scan_ship(item.packaging_units.first(), '12ب345-11')
        self.assertEqual(send_pending_shipment_sms(idle_minutes=0), [])
        self.assertEqual(SmsLog.objects.count(), 0)
        unit.refresh_from_db()
        self.assertIsNotNone(unit.sms_sent_at)

    def test_missing_phone_skipped_and_marked_once(self):
        order, item = self.make_order_item(number='SMS-NP')
        UserProfile.objects.filter(user=self.rep).delete()
        unit = self.scan_ship(item.packaging_units.first(), '12ب345-11')

        logs = send_pending_shipment_sms(idle_minutes=0)
        self.assertEqual(len(logs), 1)
        self.assertEqual(logs[0].status, 'skipped')
        self.assertIn('شماره', logs[0].error)
        unit.refresh_from_db()
        self.assertIsNotNone(unit.sms_sent_at)  # فقط یک بار تلاش می‌شود
        self.assertEqual(send_pending_shipment_sms(idle_minutes=0), [])
        self.assertEqual(SmsLog.objects.count(), 1)
        UserProfile.objects.create(user=self.rep, phone='09121112233')

    def test_failed_send_retried_next_flush(self):
        order, item = self.make_order_item(number='SMS-F')
        unit = self.scan_ship(item.packaging_units.first(), '12ب345-11')
        with override_settings(SMS_BACKEND='kavenegar', KAVENEGAR_API_KEY=''):
            logs = send_pending_shipment_sms(idle_minutes=0)
        self.assertEqual(logs[0].status, 'failed')
        unit.refresh_from_db()
        self.assertIsNone(unit.sms_sent_at)  # علامت نمی‌خورد تا دوباره تلاش شود

        logs = send_pending_shipment_sms(idle_minutes=0)  # بک‌اند test
        self.assertEqual(logs[0].status, 'sent')
        unit.refresh_from_db()
        self.assertIsNotNone(unit.sms_sent_at)
        self.assertEqual(SmsLog.objects.count(), 2)

    def test_flush_command_sends_pending(self):
        order, item = self.make_order_item(quantity=2)
        units = list(item.packaging_units.all())
        for unit in units:
            self.scan_ship(unit, '44د444-44')
        out = StringIO()
        call_command('flush_shipment_sms', idle_minutes=0, stdout=out)
        self.assertIn('1 shipment SMS processed', out.getvalue())
        self.assertEqual(SmsLog.objects.count(), 1)
        log = SmsLog.objects.get()
        self.assertIn('تعداد: 2', log.message)
        self.assertIn('پلاک: 44د444-44', log.message)


class DeliveryConfirmFlushTests(ShipmentSmsTestsBase):
    def test_delivery_confirm_units_go_out_with_one_flush_sms(self):
        order, item = self.make_order_item(quantity=3)
        units = list(item.packaging_units.all())
        for unit in units:
            unit.is_packed = True
            unit.save()

        self.client.login(username='boss', password='testpass')
        response = self.client.post(reverse('delivery_confirm', args=[item.id]), {
            'delivery_person': self.staff.id,
            'plate': '33ب111-22',
        })
        self.assertEqual(response.status_code, 302)
        self.assertEqual(SmsLog.objects.count(), 0)  # ارسال فوری ندارد

        logs = send_pending_shipment_sms(idle_minutes=0)
        self.assertEqual(len(logs), 1)
        self.assertIn('پلاک: 33ب111-22', logs[0].message)
        self.assertIn('تعداد: 3', logs[0].message)
        for unit in units:
            unit.refresh_from_db()
            self.assertIsNotNone(unit.sms_sent_at)

    def test_success_message_shows_real_count(self):
        order, item = self.make_order_item(quantity=2)
        units = list(item.packaging_units.all())
        for unit in units:
            unit.is_packed = True
            unit.save()
        self.client.login(username='boss', password='testpass')
        response = self.client.post(reverse('delivery_confirm', args=[item.id]), {
            'delivery_person': self.staff.id,
            'plate': '33ب111-22',
        })
        self.assertEqual(response.status_code, 302)
        from django.contrib.messages import get_messages
        texts = [str(m) for m in get_messages(response.wsgi_request)]
        self.assertTrue(any('تحویل 2 واحد' in t for t in texts), texts)


class BuildMessageTests(ShipmentSmsTestsBase):
    def test_message_groups_units_and_includes_notes(self):
        order, item = self.make_order_item(quantity=3)
        item.notes = 'مدل کشوئی'
        item.save()
        units = list(item.packaging_units.all())
        for unit in units:
            unit.shipped_at = None

        message = build_shipment_message(units, plate='44ب555-66')
        self.assertIn('تاریخ:', message)
        self.assertIn('پلاک: 44ب555-66', message)
        # عنوان کالا = نام دسته + نام محصول (مثل جدول برگهٔ ترخیص)
        self.assertIn('سفارش SMS-1 — میز میز فیدان | تعداد: 3', message)
        self.assertIn('رنگ:', message)
        self.assertIn('توضیحات: مدل کشوئی', message)

    def test_message_caps_long_lists(self):
        from product.sms_notifications import MAX_ROWS
        order, _ = self.make_order_item(number='SMS-CAP')
        # یک آیتم پایه در make_order_item ساخته می‌شود؛ برای رسیدن به MAX_ROWS+3 واحد
        for i in range(MAX_ROWS + 2):
            product = Product.objects.create(
                category=self.category, name=f'محصول {i}', base_price=1000)
            OrderItem.objects.create(order=order, product=product, quantity=1)

        from product.models import PackagingUnit
        units = list(PackagingUnit.objects.filter(order_item__order=order))
        for unit in units:
            unit.shipped_at = None

        self.assertEqual(len(units), MAX_ROWS + 3)
        message = build_shipment_message(units, plate='')
        self.assertIn('مورد دیگر', message)


class FlushWindowSettingTests(ShipmentSmsTestsBase):
    """وقفهٔ پایان بارگیری قابل تنظیم است: ادمین (تنظیمات پیامک) > .env > ۱۰ دقیقه."""

    def setUp(self):
        self.client.login(username='worker', password='testpass')

    def _shipped_minutes_ago(self, minutes, plate='55و555-55'):
        order, item = self.make_order_item()
        unit = self.scan_ship(item.packaging_units.first(), plate)
        type(unit).objects.filter(pk=unit.pk).update(
            shipped_at=timezone.now() - timedelta(minutes=minutes))
        return unit

    def test_admin_setting_overrides_env(self):
        from sms.models import SmsSettings
        obj = SmsSettings.get_settings()
        obj.flush_idle_minutes = 20
        obj.save()
        unit = self._shipped_minutes_ago(30)
        # env کلاس پایه ۶۰ دقیقه است؛ اگر ادمین نادیده بود ارسال نمی‌شد
        logs = send_pending_shipment_sms()
        self.assertEqual(len(logs), 1)
        unit.refresh_from_db()
        self.assertIsNotNone(unit.sms_sent_at)

    def test_admin_blank_falls_back_to_env(self):
        unit = self._shipped_minutes_ago(70)  # فراتر از env کلاس پایه (۶۰ دقیقه)
        self.assertEqual(len(send_pending_shipment_sms()), 1)

    def test_env_window_is_configurable(self):
        with override_settings(SMS_FLUSH_IDLE_MINUTES=10):
            unit = self._shipped_minutes_ago(15)
            self.assertEqual(len(send_pending_shipment_sms()), 1)

    def test_flush_scoped_to_plate(self):
        order, item = self.make_order_item(quantity=2)
        units = list(item.packaging_units.all())
        u1 = self.scan_ship(units[0], '11آ111-11')
        u2 = self.scan_ship(units[1], '22ب222-22')

        logs = send_pending_shipment_sms(idle_minutes=0, plate='11آ111-11')
        self.assertEqual(len(logs), 1)
        self.assertIn('پلاک: 11آ111-11', logs[0].message)
        u2.refresh_from_db()
        self.assertIsNone(u2.sms_sent_at)  # ماشین دوم هنوز باز است

        logs = send_pending_shipment_sms(idle_minutes=0, plate='22ب222-22')
        self.assertEqual(len(logs), 1)
        self.assertEqual(send_pending_shipment_sms(idle_minutes=0), [])

    def test_pending_units_count_by_plate(self):
        from product.sms_notifications import pending_units_count
        order, item = self.make_order_item(quantity=2)
        units = list(item.packaging_units.all())
        self.scan_ship(units[0], '11آ111-11')
        self.scan_ship(units[1], '22ب222-22')
        self.assertEqual(pending_units_count(), 2)
        self.assertEqual(pending_units_count('11آ111-11'), 1)
        self.assertEqual(pending_units_count('ناموجود'), 0)

    def test_pending_units_count_by_plate_and_day(self):
        """با day فقط معلق‌های همان روز شمرده می‌شود؛ بدون روز همهٔ روزها."""
        from product.sms_notifications import pending_units_count
        _, item_today = self.make_order_item(quantity=1)
        _, item_old = self.make_order_item(quantity=1)
        self.scan_ship(item_today.packaging_units.first(), '11آ111-11')
        u_old = self.scan_ship(item_old.packaging_units.first(), '11آ111-11')
        u_old.shipped_at = timezone.now() - timedelta(days=20)
        u_old.save()
        today = timezone.localtime().date()
        self.assertEqual(pending_units_count('11آ111-11', day=today), 1)
        self.assertEqual(
            pending_units_count('11آ111-11', day=today - timedelta(days=20)), 1)
        self.assertEqual(pending_units_count('11آ111-11'), 2)


class FinishLoadViewTests(ShipmentSmsTestsBase):
    """دکمهٔ «پایان بارگیری»: پیامک محمولهٔ پلاک بدون انتظار برای وقفهٔ زمانی."""

    def setUp(self):
        self.client.login(username='worker', password='testpass')
        self.url = reverse('shipment_load_finish')

    def test_scan_page_has_no_finish_button(self):
        """دکمهٔ پایان بارگیری فقط در گزارش ارسال‌شده‌هاست، نه صفحهٔ اسکن."""
        order, item = self.make_order_item(quantity=2)
        units = list(item.packaging_units.all())
        self.scan_ship(units[0], '66ز666-66')
        response = self.client.get(reverse('scan_packaging_unit', args=[units[1].id]))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, 'پایان بارگیری')
        self.assertNotContains(response, '/scan/shipment/finish/')

    def test_finish_sends_sms_for_plate_without_waiting(self):
        order, item = self.make_order_item(quantity=2)
        for unit in item.packaging_units.all():
            self.scan_ship(unit, '66ز666-66')
        self.assertEqual(SmsLog.objects.count(), 0)  # هنوز وقفه نگذشته (env=۶۰)

        response = self.client.post(self.url, {'plate': '66ز666-66'})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(SmsLog.objects.count(), 1)
        log = SmsLog.objects.get()
        self.assertEqual(log.status, 'sent')
        self.assertIn('پلاک: 66ز666-66', log.message)
        self.assertIn('تعداد: 2', log.message)

        from django.contrib.messages import get_messages
        texts = [str(m) for m in get_messages(response.wsgi_request)]
        self.assertTrue(any('پایان بارگیری' in t and 'ارسال شد' in t for t in texts), texts)

    def test_finish_uses_session_plate_when_blank(self):
        order, item = self.make_order_item()
        self.scan_ship(item.packaging_units.first(), '77ح777-77')
        session = self.client.session
        session['current_plate'] = '77ح777-77'
        session.save()
        response = self.client.post(self.url, {'plate': ''})
        self.assertEqual(SmsLog.objects.count(), 1)
        self.assertIn('پلاک: 77ح777-77', SmsLog.objects.get().message)

    def test_finish_blank_without_session_flushes_all_plates(self):
        order, item = self.make_order_item(quantity=2)
        units = list(item.packaging_units.all())
        self.scan_ship(units[0], '88ط888-88')
        self.scan_ship(units[1], '99ظ999-99')
        session = self.client.session
        session['current_plate'] = ''
        session.save()
        response = self.client.post(self.url, {'plate': ''})
        self.assertEqual(SmsLog.objects.count(), 2)

    def test_finish_scopes_to_requested_plate_only(self):
        order, item = self.make_order_item(quantity=2)
        units = list(item.packaging_units.all())
        self.scan_ship(units[0], '11آ111-11')
        self.scan_ship(units[1], '22ب222-22')
        response = self.client.post(self.url, {'plate': '11آ111-11'})
        self.assertEqual(SmsLog.objects.count(), 1)
        self.assertIn('پلاک: 11آ111-11', SmsLog.objects.get().message)
        units[1].refresh_from_db()
        self.assertIsNone(units[1].sms_sent_at)

    def test_finish_scopes_to_selected_date_only(self):
        """محمولهٔ امروز با همان پلاک، معلق‌های روزهای قبل را در پیامک نمی‌آورد."""
        _, item_today = self.make_order_item(number='TODAY-1', quantity=1)
        _, item_old = self.make_order_item(number='OLD-1', quantity=1)
        self.scan_ship(item_today.packaging_units.first(), '44ی444-44')
        old_unit = self.scan_ship(item_old.packaging_units.first(), '44ی444-44')
        old_unit.shipped_at = timezone.now() - timedelta(days=20)
        old_unit.save()

        today_j = jdatetime.date.fromgregorian(date=timezone.localtime().date())
        old_j = jdatetime.date.fromgregorian(
            date=timezone.localtime().date() - timedelta(days=20))

        response = self.client.post(self.url, {
            'plate': '44ی444-44', 'date': today_j.strftime('%Y-%m-%d')})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(SmsLog.objects.count(), 1)
        log = SmsLog.objects.get()
        self.assertIn('سفارش TODAY-1', log.message)
        self.assertNotIn('OLD-1', log.message)
        self.assertIn(f'تاریخ: {today_j.strftime("%Y/%m/%d")}', log.message)
        old_unit.refresh_from_db()
        self.assertIsNone(old_unit.sms_sent_at)  # محمولهٔ قدیمی دست‌نخورده ماند

        # ارسال عمدی محمولهٔ روز قدیم از گزارش همان تاریخ هنوز ممکن است
        self.client.post(self.url, {'plate': '44ی444-44', 'date': old_j.strftime('%Y-%m-%d')})
        self.assertEqual(SmsLog.objects.count(), 2)
        old_log = SmsLog.objects.order_by('-id').first()
        self.assertIn(f'تاریخ: {old_j.strftime("%Y/%m/%d")}', old_log.message)
        self.assertIn('سفارش OLD-1', old_log.message)
        old_unit.refresh_from_db()
        self.assertIsNotNone(old_unit.sms_sent_at)

    def test_finish_without_date_defaults_to_today(self):
        """بدون فیلد تاریخ فقط محمولهٔ امروز می‌رود، نه معلق‌های روزهای قبل."""
        _, item_today = self.make_order_item(number='TODAY-2', quantity=1)
        _, item_old = self.make_order_item(number='OLD-2', quantity=1)
        self.scan_ship(item_today.packaging_units.first(), '33و333-33')
        old_unit = self.scan_ship(item_old.packaging_units.first(), '33و333-33')
        old_unit.shipped_at = timezone.now() - timedelta(days=7)
        old_unit.save()
        self.client.post(self.url, {'plate': '33و333-33'})
        self.assertEqual(SmsLog.objects.count(), 1)
        log = SmsLog.objects.get()
        self.assertIn('TODAY-2', log.message)
        self.assertNotIn('OLD-2', log.message)
        old_unit.refresh_from_db()
        self.assertIsNone(old_unit.sms_sent_at)

    def test_finish_with_no_pending_shows_info(self):
        response = self.client.post(self.url, {'plate': '11آ111-11'})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(SmsLog.objects.count(), 0)
        from django.contrib.messages import get_messages
        texts = [str(m) for m in get_messages(response.wsgi_request)]
        self.assertTrue(any('محمولهٔ بازی' in t for t in texts), texts)


class ShippedReportFinishButtonTests(ShipmentSmsTestsBase):
    """دکمهٔ «پایان بارگیری» پایین گزارش ارسال‌شده‌ها با فیلتر پلاک و تاریخ."""

    def setUp(self):
        self.client.login(username='worker', password='testpass')
        self.url = reverse('report_shipped')

    def _today_jalali(self):
        import jdatetime
        local_today = timezone.localtime().date()
        return jdatetime.date.fromgregorian(date=local_today).strftime('%Y-%m-%d')

    def test_finish_box_shown_for_plate_filter(self):
        order, item = self.make_order_item(quantity=2)
        units = list(item.packaging_units.all())
        self.scan_ship(units[0], '55ژ555-55')
        response = self.client.get(
            self.url, {'date': self._today_jalali(), 'plate': '55ژ555-55'})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'پایان بارگیری و ارسال پیامک')
        self.assertContains(response, '/scan/shipment/finish/')
        self.assertContains(response, 'name="next"')
        # برگشت به همین گزارش فیلترشده بعد از پایان بارگیری
        self.assertContains(response, 'reports/shipped/')
        # بدون هیچ متن توضیحی
        self.assertNotContains(response, 'واحد اسکن‌شده')
        self.assertNotContains(response, 'پیامک ارسال شده')

    def test_report_shows_sms_sent_when_nothing_pending(self):
        """بعد از ارسال پیامک، به‌جای دکمه فقط «پیامک ارسال شده» می‌آید."""
        order, item = self.make_order_item(quantity=2)
        units = list(item.packaging_units.all())
        self.scan_ship(units[0], '55ژ555-55')
        # follow=True برای مصرف پیام‌های flash قبل از رندر گزارش
        self.client.post(reverse('shipment_load_finish'), {'plate': '55ژ555-55'}, follow=True)
        self.assertEqual(SmsLog.objects.count(), 1)
        response = self.client.get(
            self.url, {'date': self._today_jalali(), 'plate': '55ژ555-55'})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'پیامک ارسال شده')
        self.assertNotContains(response, '/scan/shipment/finish/')
        self.assertNotContains(response, 'پایان بارگیری')

    def test_finish_box_hidden_without_plate_filter(self):
        order, item = self.make_order_item()
        self.scan_ship(item.packaging_units.first(), '55ژ555-55')
        response = self.client.get(self.url, {'date': self._today_jalali()})
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, '/scan/shipment/finish/')

    def test_finish_from_report_sends_sms_and_returns_to_report(self):
        order, item = self.make_order_item(quantity=2)
        units = list(item.packaging_units.all())
        self.scan_ship(units[0], '55ژ555-55')
        next_url = f'{reverse("report_shipped")}?date={self._today_jalali()}&plate=55ژ555-55'
        response = self.client.post(
            reverse('shipment_load_finish'),
            {'plate': '55ژ555-55', 'next': next_url})
        self.assertEqual(response.status_code, 302)
        self.assertRedirects(response, next_url, fetch_redirect_response=False)
        self.assertEqual(SmsLog.objects.count(), 1)
        units[0].refresh_from_db()
        self.assertIsNotNone(units[0].sms_sent_at)

    def test_finish_box_scoped_to_selected_date(self):
        """دکمهٔ پایان بارگیری فقط معلق‌های روزِ فیلترشدهٔ گزارش را می‌بیند."""
        _, item_old = self.make_order_item(number='OLD-3', quantity=1)
        old_unit = self.scan_ship(item_old.packaging_units.first(), '55ژ555-55')
        old_unit.shipped_at = timezone.now() - timedelta(days=20)
        old_unit.save()
        old_j = jdatetime.date.fromgregorian(
            date=timezone.localtime().date() - timedelta(days=20)).strftime('%Y-%m-%d')

        # گزارش امروز: این پلاک امروز واحدی ندارد؛ نه دکمه می‌آید نه نشان پیامک
        response = self.client.get(self.url, {'date': self._today_jalali(), 'plate': '55ژ555-55'})
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, '/scan/shipment/finish/')

        # گزارش همان روزِ قدیم: دکمه هست و تاریخ همان روز در فرم پنهان است
        response = self.client.get(self.url, {'date': old_j, 'plate': '55ژ555-55'})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, '/scan/shipment/finish/')
        self.assertContains(response, f'name="date" value="{old_j}"')
