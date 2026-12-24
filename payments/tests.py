from django.test import TestCase
from django.contrib.auth.models import User
from django.test import Client
from django.utils import timezone
from datetime import timedelta
from django.core.exceptions import ValidationError

from product.models import Customer, Order, Product, ProductCategory
from payments.models import Payment, PaymentMethod


class CodPaymentTests(TestCase):
    """پچ ۹: پرداخت درب_home (COD) نباید سفارش را paid کند."""

    def setUp(self):
        self.user = User.objects.create_user(username="buyer", password="pw")
        self.customer = Customer.objects.create(name="خریدار")
        self.category = ProductCategory.objects.create(name="دسته")
        self.product = Product.objects.create(
            category=self.category, name="کالا", base_price=1000,
        )
        self.order = Order.objects.create(
            user=self.user, customer=self.customer, status='draft',
            total_amount=1000, final_amount=1000,
        )
        self.payment = Payment.objects.create(
            order=self.order, amount=1000, gateway='cash_on_delivery',
        )
        self.client = Client()
        self.client.login(username="buyer", password="pw")

    def test_cod_verify_does_not_mark_order_paid(self):
        response = self.client.get('/payments/verify/', {
            'gateway': 'cash_on_delivery', 'payment_id': self.payment.id,
        })
        self.assertEqual(response.status_code, 302)
        self.order.refresh_from_db()
        self.payment.refresh_from_db()
        self.assertEqual(self.order.status, 'draft')
        self.assertEqual(self.payment.status, 'pending')
        self.assertIsNone(self.order.paid_at)


class PaymentMethodTests(TestCase):
    """r36: روش‌های پرداخت از پنل ادمین — نمایش/انتخاب/اعتبارسنجی/رفتار قدیمی."""

    def setUp(self):
        self.user = User.objects.create_user(username="buyer", password="pw")
        self.customer = Customer.objects.create(name="خریدار")
        self.category = ProductCategory.objects.create(name="دسته")
        self.product = Product.objects.create(
            category=self.category, name="کالا", base_price=1000,
        )
        self.order = Order.objects.create(
            user=self.user, customer=self.customer, status='draft',
            total_amount=1000, final_amount=1000,
        )
        self.client = Client()
        self.client.login(username="buyer", password="pw")

    def test_get_shows_only_active_methods(self):
        PaymentMethod.objects.create(
            name='درگاه کارت', gateway_code='zarinpal', sort_order=1)
        PaymentMethod.objects.create(
            name='پرداخت محلی غیرفعال', gateway_code='cash_on_delivery',
            is_active=False, sort_order=2)
        resp = self.client.get(f'/payments/create/{self.order.id}/')
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'درگاه کارت')
        self.assertNotContains(resp, 'پرداخت محلی غیرفعال')

    def test_post_with_method_id_uses_its_gateway(self):
        m = PaymentMethod.objects.create(
            name='پرداخت هنگام تحویل', gateway_code='cash_on_delivery')
        resp = self.client.post(
            f'/payments/create/{self.order.id}/', {'method_id': m.id})
        self.assertEqual(resp.status_code, 302)
        payment = Payment.objects.get(order=self.order)
        self.assertEqual(payment.gateway, 'cash_on_delivery')

    def test_post_with_inactive_method_rejected(self):
        m = PaymentMethod.objects.create(
            name='روش خاموش', gateway_code='zarinpal', is_active=False)
        resp = self.client.post(
            f'/payments/create/{self.order.id}/', {'method_id': m.id})
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'معتبر یا فعال نیست')

    def test_empty_table_falls_back_to_default_gateway(self):
        resp = self.client.get(f'/payments/create/{self.order.id}/')
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'پرداخت آنلاین')
        # مسیر قدیمی: پارامتر gateway بدون ردیف ادمین همچنان کار می‌کند
        resp = self.client.post(
            f'/payments/create/{self.order.id}/', {'gateway': 'cash_on_delivery'})
        self.assertEqual(resp.status_code, 302)
        payment = Payment.objects.get(order=self.order)
        self.assertEqual(payment.gateway, 'cash_on_delivery')

    def test_model_clean_rejects_unknown_gateway(self):
        m = PaymentMethod(name='نامعلوم', gateway_code='bogus')
        with self.assertRaises(ValidationError):
            m.clean()