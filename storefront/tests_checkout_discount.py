"""تسویه: کد تخفیف نامعتبر نباید سفارش پیش‌نویس یتیم بسازد."""
from datetime import timedelta

from django.contrib.auth.models import User
from django.test import Client, TestCase
from django.utils import timezone

from cart.models import Cart
from cart.services import CartService
from discounts.models import Discount
from product.models import Order, Product, ProductCategory

POST = {'shipping_address': 'تهران، خیابان نمونه', 'phone': '09123456789', 'name': 'خریدار'}


class CheckoutDiscountTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('buyer-d', password='pw')
        self.client = Client()
        self.client.login(username='buyer-d', password='pw')
        category = ProductCategory.objects.create(name='دسته')
        product = Product.objects.create(category=category, name='کالا', base_price=100000)
        self.cart, _ = Cart.objects.get_or_create(user=self.user)
        CartService.add_item(self.cart, product.id, quantity=1)
        now = timezone.now()
        self.discount = Discount.objects.create(
            code='OFF10', discount_type='percent', value=10, max_uses=5,
            valid_from=now - timedelta(days=1), valid_until=now + timedelta(days=1))
        self.cart.discount = self.discount
        self.cart.save(update_fields=['discount'])

    def test_expired_discount_creates_no_order_and_keeps_cart(self):
        Discount.objects.filter(pk=self.discount.pk).update(valid_until=timezone.now() - timedelta(hours=1))
        response = self.client.post('/shop/checkout/', POST)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(Order.objects.count(), 0)
        self.cart.refresh_from_db()
        self.assertIsNone(self.cart.discount)
        self.assertEqual(self.cart.items.count(), 1)

    def test_retry_after_expired_discount_creates_exactly_one_order(self):
        Discount.objects.filter(pk=self.discount.pk).update(valid_until=timezone.now() - timedelta(hours=1))
        self.client.post('/shop/checkout/', POST)
        response = self.client.post('/shop/checkout/', POST)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Order.objects.count(), 1)

    def test_valid_discount_is_counted_once(self):
        response = self.client.post('/shop/checkout/', POST)
        self.assertEqual(response.status_code, 302)
        self.discount.refresh_from_db()
        self.assertEqual(self.discount.used_count, 1)
        order = Order.objects.get()
        self.assertEqual(order.discount_id, self.discount.pk)
