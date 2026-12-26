"""r41: پیامک وضعیت سفارش به مشتری — قالب‌ها، دداپ و قلاب‌های چرخه.

چهار رویداد: paid (پرداخت آنلاین)، cod (ثبت درب‌منزل)، shipped (بارگیری همهٔ
واحدها)، delivered (تأیید تحویل ادمین). هر رویداد فقط یک‌بار می‌رود؛ قالب‌ها
از تنظیمات پیامک ادمین خوانده می‌شوند و کلید اصلی هم دارد.
"""
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase

from accounts.models import UserProfile
from payments.models import Payment
from product.customer_notifications import (
    RETURN_WINDOW_DAYS,
    notify_order_cod,
    notify_order_delivered,
    notify_order_paid,
    notify_order_shipped,
    render_customer_template,
)
from product.models import Customer, Order, Product, ProductCategory
from sms.models import SmsLog, SmsSettings


def _enable_sms(settings=None):
    """بک‌اند تست: ثبت موفق بدون شبکه — برای همهٔ تست‌ها."""
    s = settings or SmsSettings.get_settings()
    s.backend = 'test'
    s.customer_notify_enabled = True
    s.save()
    return s


def _make_order(phone='09121234567', amount=Decimal('1250000'), with_bom=False):
    """سفارش آزمایشی؛ with_bom=True یعنی با فرمول ساخت واقعی تا generate_tasks موفق شود."""
    user = User.objects.create_user(username=f'buyer{Order.objects.count()}', password='pw')
    customer = Customer.objects.create(name='مشتری تست', phone=phone)
    category = ProductCategory.objects.create(name='دسته')
    product = Product.objects.create(
        category=category, name='کالا', base_price=Decimal('100000'),
    )
    order = Order.objects.create(
        user=user, customer=customer, status='draft',
        total_amount=amount, final_amount=amount,
    )
    if with_bom:
        from inventory.models import RawMaterial, RawMaterialCategory
        from product.models import Material, OrderItem, Part, ProductBOM
        OrderItem.objects.create(order=order, product=product, quantity=1)
        raw_cat = RawMaterialCategory.objects.create(name='ماده')
        raw = RawMaterial.objects.create(
            category=raw_cat, name='ورق', code=f'RM{order.id}', unit='kg',
        )
        material = Material.objects.create(
            name='ماده', thickness=Decimal('1'), raw_material=raw,
            consumption_per_unit=Decimal('1'),
        )
        part = Part.objects.create(
            material=material, name='قطعه', length=Decimal('100'),
            width=Decimal('50'), pname='محصول', routing_code='cut',
        )
        ProductBOM.objects.create(product=product, part=part, quantity=1)
    return user, customer, product, order


class TemplateRenderingTests(TestCase):
    """جاگذاری‌ها در قالب ادمین — بدون خطا با آکولاد ناشناخته."""

    def setUp(self):
        _enable_sms()
        self.user, self.customer, self.product, self.order = _make_order()

    def test_placeholders_replaced(self):
        text = render_customer_template('{brand}|{name}|{order_no}|{amount}', self.order)
        self.assertIn('|مشتری تست|', text)
        self.assertIn('1,250,000', text)
        # برند از تنظیمات سایت می‌آید؛ بدون رکورد تنظیمات خالی است نه خطا
        self.assertNotIn('{', text)

    def test_tracking_code_placeholder(self):
        self.order.tracking_code = 'TRK-9'
        text = render_customer_template('رهگیری: {tracking_code}', self.order)
        self.assertEqual(text, 'رهگیری: TRK-9')

    def test_tracking_code_fallback_when_empty(self):
        text = render_customer_template('رهگیری: {tracking_code}', self.order)
        self.assertEqual(text, 'رهگیری: —')

    def test_return_days_placeholder(self):
        text = render_customer_template('{return_days} روز', self.order)
        self.assertEqual(text, f'{RETURN_WINDOW_DAYS} روز')

    def test_unknown_placeholder_untouched(self):
        text = render_customer_template('متن {unknown} دست‌نخورده', self.order)
        self.assertEqual(text, 'متن {unknown} دست‌نخورده')

    def test_order_number_falls_back_to_id(self):
        self.order.number = ''
        text = render_customer_template('سفارش {order_no}', self.order)
        self.assertEqual(text, f'سفارش {self.order.id}')

    def test_amount_falls_back_to_total(self):
        self.order.final_amount = 0
        text = render_customer_template('{amount}', self.order)
        self.assertEqual(text, '1,250,000')


class NotifyFunctionTests(TestCase):
    """رفتار تابع‌های اطلاع‌رسانی: گیرنده، مرجع، دداپ و کلیدها."""

    def setUp(self):
        _enable_sms()
        self.user, self.customer, self.product, self.order = _make_order()

    def test_notify_order_paid_creates_log(self):
        log = notify_order_paid(self.order)
        self.assertEqual(log.status, 'sent')
        self.assertEqual(log.receptor, '09121234567')
        self.assertEqual(log.ref, f'customer-paid-{self.order.id}')

    def test_notify_uses_event_template(self):
        s = SmsSettings.get_settings()
        s.customer_tpl_shipped = 'ارسال شد {order_no} با {tracking_code}'
        s.save()
        log = notify_order_shipped(self.order)
        self.assertIn(f'ارسال شد {self.order.id} با —', log.message)

    def test_master_switch_blocks_all(self):
        s = SmsSettings.get_settings()
        s.customer_notify_enabled = False
        s.save()
        self.assertIsNone(notify_order_paid(self.order))
        self.assertEqual(SmsLog.objects.count(), 0)

    def test_blank_template_disables_single_event(self):
        s = SmsSettings.get_settings()
        s.customer_tpl_paid = ''
        s.save()
        self.assertIsNone(notify_order_paid(self.order))
        self.assertEqual(SmsLog.objects.count(), 0)
        # سایر رویدادها فعال می‌مانند
        self.assertIsNotNone(notify_order_shipped(self.order))

    def test_no_duplicate_after_sent(self):
        first = notify_order_paid(self.order)
        self.assertEqual(first.status, 'sent')
        self.assertIsNone(notify_order_paid(self.order))
        self.assertEqual(
            SmsLog.objects.filter(ref=f'customer-paid-{self.order.id}').count(), 1,
        )

    def test_failed_log_allows_retry(self):
        SmsLog.objects.create(
            receptor='09121234567', message='x', status='failed',
            backend='test', ref=f'customer-paid-{self.order.id}',
        )
        log = notify_order_paid(self.order)
        self.assertEqual(log.status, 'sent')
        self.assertEqual(
            SmsLog.objects.filter(ref=f'customer-paid-{self.order.id}').count(), 2,
        )

    def test_phone_falls_back_to_profile(self):
        Customer.objects.filter(pk=self.customer.pk).update(phone='')
        profile, _ = UserProfile.objects.get_or_create(user=self.user)
        profile.phone = '09351112233'
        profile.save()
        # نمونهٔ تازه تا شیء مشتریِ کش‌شده با تلفن کهنه دیده نشود
        self.order = Order.objects.get(pk=self.order.pk)
        log = notify_order_paid(self.order)
        self.assertEqual(log.receptor, '09351112233')

    def test_no_phone_at_all_is_skipped_not_raised(self):
        Customer.objects.filter(pk=self.customer.pk).update(phone='')
        self.order = Order.objects.get(pk=self.order.pk)
        log = notify_order_paid(self.order)
        self.assertEqual(log.status, 'skipped')

    def test_events_are_independent(self):
        notify_order_paid(self.order)
        notify_order_shipped(self.order)
        notify_order_delivered(self.order)
        notify_order_cod(self.order)
        refs = set(SmsLog.objects.values_list('ref', flat=True))
        self.assertEqual(refs, {
            f'customer-paid-{self.order.id}',
            f'customer-shipped-{self.order.id}',
            f'customer-delivered-{self.order.id}',
            f'customer-cod-{self.order.id}',
        })


class ShippedHookTests(TestCase):
    """قلاب sync_shipping_status: وقتی همهٔ واحدها بارگیری شدند یک‌بار ارسال شود."""

    def setUp(self):
        _enable_sms()
        self.user, self.customer, self.product, self.order = _make_order()
        from product.models import OrderItem
        self.item = OrderItem.objects.create(
            order=self.order, product=self.product, quantity=1,
        )
        # سیگنال post_save خودِ آیتم، واحد بسته‌بندی شمارهٔ ۱ را می‌سازد
        self.unit = self.item.packaging_units.get(unit_number=1)
        self.unit.is_packed = True
        self.unit.save()

    def _ship(self):
        with self.captureOnCommitCallbacks(execute=True):
            self.unit.is_shipped = True
            self.unit.save()

    def test_all_shipped_sends_once(self):
        self._ship()
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, 'shipped')
        self.assertTrue(
            SmsLog.objects.filter(ref=f'customer-shipped-{self.order.id}').exists(),
        )

    def test_partial_shipment_does_not_send(self):
        from product.models import OrderItem
        item2 = OrderItem.objects.create(
            order=self.order, product=self.product, quantity=1,
        )
        unit2 = item2.packaging_units.get(unit_number=1)
        unit2.is_packed = True
        unit2.save()
        self.unit.is_shipped = True
        with self.captureOnCommitCallbacks(execute=True):
            self.unit.save()
        self.assertFalse(
            SmsLog.objects.filter(ref=f'customer-shipped-{self.order.id}').exists(),
        )


class DeliveredHookTests(TestCase):
    """قلاب Order.save: اولین delivered پیامک می‌فرستد؛ ذخیرهٔ دوباره نه."""

    def setUp(self):
        _enable_sms()
        self.user, self.customer, self.product, self.order = _make_order()
        self.order.status = 'paid'
        self.order.save(update_fields=['status'])

    def test_first_delivery_sends_sms(self):
        with self.captureOnCommitCallbacks(execute=True):
            self.order.status = 'delivered'
            self.order.save(update_fields=['status'])
        self.assertTrue(
            SmsLog.objects.filter(ref=f'customer-delivered-{self.order.id}').exists(),
        )

    def test_resave_delivered_does_not_resend(self):
        with self.captureOnCommitCallbacks(execute=True):
            self.order.status = 'delivered'
            self.order.save(update_fields=['status'])
        with self.captureOnCommitCallbacks(execute=True):
            self.order.save(update_fields=['status'])  # ذخیرهٔ مجدد بدون تغییر
        self.assertEqual(
            SmsLog.objects.filter(
                ref=f'customer-delivered-{self.order.id}', status='sent',
            ).count(), 1,
        )


class PaymentHookTests(TestCase):
    """قلاب‌های پرداخت: _finish_payment و شاخهٔ درب‌منزل — با فرمول ساخت واقعی."""

    def setUp(self):
        _enable_sms()
        self.user, self.customer, self.product, self.order = _make_order(with_bom=True)
        self.payment = Payment.objects.create(
            order=self.order, amount=self.order.final_amount, gateway='zarinpal',
        )
        self.client.login(username=self.user.username, password='pw')

    def test_cod_verify_sends_cod_sms(self):
        self.payment.gateway = 'cash_on_delivery'
        self.payment.save(update_fields=['gateway'])
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.get('/payments/verify/', {
                'gateway': 'cash_on_delivery', 'payment_id': self.payment.id,
            })
        self.assertEqual(response.status_code, 302)
        self.order.refresh_from_db()
        self.assertTrue(self.order.tasks.exists())
        self.assertTrue(
            SmsLog.objects.filter(ref=f'customer-cod-{self.order.id}').exists(),
        )

    def test_cod_verify_repeat_visit_does_not_resend(self):
        self.payment.gateway = 'cash_on_delivery'
        self.payment.save(update_fields=['gateway'])
        for _ in range(2):
            with self.captureOnCommitCallbacks(execute=True):
                self.client.get('/payments/verify/', {
                    'gateway': 'cash_on_delivery', 'payment_id': self.payment.id,
                })
        self.assertEqual(
            SmsLog.objects.filter(
                ref=f'customer-cod-{self.order.id}', status='sent',
            ).count(), 1,
        )

    def test_finish_payment_schedules_paid_sms(self):
        from unittest import mock
        from payments.views import _finish_payment
        with mock.patch(
            'product.customer_notifications.notify_order_paid',
        ) as notify:
            with self.captureOnCommitCallbacks(execute=True):
                _finish_payment(None, self.payment, {'ref_id': 'R1'})
        notify.assert_called_once()

    def test_finish_payment_without_tasks_does_not_notify(self):
        """تولید شروع نشده (مثلاً BOM ندار) → قالب «وارد خط تولید شد» دروغ نشود."""
        user, customer, product, bare_order = _make_order()
        payment = Payment.objects.create(
            order=bare_order, amount=Decimal('1000'), gateway='zarinpal',
        )
        from unittest import mock
        from payments.views import _finish_payment
        # request واقعی نیست؛ هشدارِ «صدور سند شکست خورد» نباید تست را بشکند
        with mock.patch('payments.views.messages'):
            with mock.patch(
                'product.customer_notifications.notify_order_paid',
            ) as notify:
                with self.captureOnCommitCallbacks(execute=True):
                    _finish_payment(None, payment, {'ref_id': 'R2'})
        notify.assert_not_called()
