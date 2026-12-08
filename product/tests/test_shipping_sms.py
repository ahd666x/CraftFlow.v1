"""تست پیامک ارسال سفارش به نماینده در دو مسیر ارسال: اسکن واحد و تأیید تحویل.

متن پیامک باید همان جزئیات برگهٔ ترخیص کالا را داشته باشد:
شماره سفارش، عنوان کالا، تعداد، رنگ، نام مشتری، پلاک و تاریخ.
"""
from unittest import mock

from django.contrib.auth.models import Group, User
from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.models import UserProfile
from product.models import (
    Customer, Order, OrderItem, PackagingUnit, Product, ProductCategory, WorkerProfile,
)
from product.sms_notifications import build_shipment_message
from sms.models import SmsLog


@override_settings(SMS_BACKEND='test')
class ShipmentSmsTestsBase(TestCase):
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
    def make_order_item(cls, number='SMS-1', quantity=1):
        order = Order.objects.create(
            user=cls.rep, customer=cls.customer_obj, number=number)
        item = OrderItem.objects.create(order=order, product=cls.product, quantity=quantity)
        return order, item

    @staticmethod
    def pack(units):
        for unit in units:
            unit.is_packed = True
            unit.save()


class ScanShippingSmsTests(ShipmentSmsTestsBase):
    def setUp(self):
        self.client.login(username='worker', password='testpass')

    def test_scan_shipping_sends_sms_with_delivery_note_details(self):
        order, item = self.make_order_item(quantity=2)
        units = list(item.packaging_units.all())
        self.pack(units)
        unit = units[0]

        response = self.client.post(
            reverse('scan_packaging_unit', args=[unit.id]), {'plate': '12ب345-11'})
        self.assertEqual(response.status_code, 302)
        unit.refresh_from_db()
        self.assertTrue(unit.is_shipped)

        self.assertEqual(SmsLog.objects.count(), 1)
        log = SmsLog.objects.get()
        self.assertEqual(log.status, 'sent')
        self.assertEqual(log.receptor, '09121112233')
        self.assertEqual(log.ref, f'ship-unit-{unit.id}')
        # جزئیات برگهٔ ترخیص در متن پیامک
        self.assertIn('صنایع چوبی سلوی', log.message)
        self.assertIn('سفارش SMS-1', log.message)
        self.assertIn('میز فیدان', log.message)
        self.assertIn('مشتری آزمون', log.message)
        self.assertIn('پلاک: 12ب345-11', log.message)
        self.assertIn('تعداد: 1', log.message)

    def test_already_shipped_unit_does_not_send(self):
        order, item = self.make_order_item()
        unit = item.packaging_units.first()
        unit.is_packed = True
        unit.is_shipped = True
        unit.save()

        self.client.post(reverse('scan_packaging_unit', args=[unit.id]), {'plate': '12ب345-11'})
        self.assertEqual(SmsLog.objects.count(), 0)

    def test_representative_without_phone_records_skipped(self):
        order, item = self.make_order_item(number='SMS-2')
        UserProfile.objects.filter(user=self.rep).delete()
        unit = item.packaging_units.first()
        self.pack([unit])

        self.client.post(reverse('scan_packaging_unit', args=[unit.id]), {'plate': '12ب345-11'})
        unit.refresh_from_db()
        self.assertTrue(unit.is_shipped)  # ارسال ثبت شده
        self.assertEqual(SmsLog.objects.count(), 1)
        log = SmsLog.objects.get()
        self.assertEqual(log.status, 'skipped')
        self.assertIn('شماره', log.error)
        # بازگرداندن پروفایل برای تست‌های دیگر
        UserProfile.objects.create(user=self.rep, phone='09121112233')

    def test_order_without_representative_sends_nothing(self):
        order, item = self.make_order_item(number='SMS-3')
        Order.objects.filter(pk=order.pk).update(user=None)
        unit = item.packaging_units.first()
        self.pack([unit])

        self.client.post(reverse('scan_packaging_unit', args=[unit.id]), {'plate': '12ب345-11'})
        self.assertEqual(SmsLog.objects.count(), 0)

    def test_sms_failure_does_not_break_shipping(self):
        order, item = self.make_order_item(number='SMS-4')
        unit = item.packaging_units.first()
        self.pack([unit])

        with mock.patch('product.sms_notifications.send_shipment_sms',
                        side_effect=RuntimeError('boom')):
            response = self.client.post(
                reverse('scan_packaging_unit', args=[unit.id]), {'plate': '12ب345-11'})
        self.assertEqual(response.status_code, 302)
        unit.refresh_from_db()
        self.assertTrue(unit.is_shipped)


class DeliveryConfirmSmsTests(ShipmentSmsTestsBase):
    def test_delivery_confirm_sends_one_sms_with_all_units(self):
        order, item = self.make_order_item(quantity=3)
        units = list(item.packaging_units.all())
        self.pack(units)

        self.client.login(username='boss', password='testpass')
        response = self.client.post(reverse('delivery_confirm', args=[item.id]), {
            'delivery_person': self.staff.id,
            'plate': '33ب111-22',
            'notes': 'تحویل راننده',
        })
        self.assertEqual(response.status_code, 302)

        for unit in units:
            unit.refresh_from_db()
            self.assertTrue(unit.is_shipped)

        # یک پیامک برای هر سه واحدِ یک نماینده
        self.assertEqual(SmsLog.objects.count(), 1)
        log = SmsLog.objects.get()
        self.assertEqual(log.status, 'sent')
        self.assertEqual(log.ref, f'delivery-item-{item.id}')
        self.assertIn('پلاک: 33ب111-22', log.message)
        self.assertIn('سفارش SMS-1', log.message)
        self.assertIn('تعداد: 3', log.message)
        self.assertIn('میز فیدان', log.message)

    def test_success_message_shows_real_count(self):
        order, item = self.make_order_item(quantity=2)
        units = list(item.packaging_units.all())
        self.pack(units)

        self.client.login(username='boss', password='testpass')
        response = self.client.post(reverse('delivery_confirm', args=[item.id]), {
            'delivery_person': self.staff.id,
            'plate': '33ب111-22',
        })
        self.assertEqual(response.status_code, 302)
        # پیام موفقیت باید تعداد واقعی واحدها را نشان دهد نه صفر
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
        units = list(PackagingUnit.objects.filter(order_item__order=order))
        for unit in units:
            unit.shipped_at = None

        self.assertEqual(len(units), MAX_ROWS + 3)
        message = build_shipment_message(units, plate='')
        self.assertIn('مورد دیگر', message)
