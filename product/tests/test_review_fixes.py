"""رگرسیون اصلاحات بازبینی: وضعیت سفارش، پرداخت، قیمت آیتم و هشدار قانون اندازه."""
from unittest import mock

from django.contrib.auth.models import User
from django.http import HttpResponse
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from payments.models import Payment, Transaction
from product.models import (Customer, Material, Order, OrderItem, PackagingUnit,
                            Part, Product, ProductBOM, ProductCategory)


def _make_world(cls):
    cls.user = User.objects.create_user('rv-user', password='pw')
    cls.customer = Customer.objects.create(name='مشتری', phone='09120000000')
    cls.category = ProductCategory.objects.create(name='دسته')
    cls.product = Product.objects.create(category=cls.category, name='میز', base_price=1000,
                                         length=100, width=50, height=10)
    cls.material = Material.objects.create(name='MDF', thickness=16)


def _bom(cls, rule='', size_affected=False):
    part = Part.objects.create(material=cls.material, name='قطعه', pname='x', length=100, width=50,
                               routing_code='pvc', f3='t.16.100x50')
    ProductBOM.objects.create(product=cls.product, part=part, quantity=1,
                              size_affected=size_affected, size_adjustment_rule=rule)
    return part


class GenerateTasksTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        _make_world(cls)
        _bom(cls)

    def _order(self, status):
        order = Order.objects.create(user=self.user, customer=self.customer, status=status, final_amount=1000)
        OrderItem.objects.create(order=order, product=self.product, quantity=1)
        return order

    def test_paid_status_is_not_overwritten(self):
        order = self._order('paid')
        self.assertTrue(order.generate_tasks()['success'])
        order.refresh_from_db()
        self.assertEqual(order.status, 'paid')

    def test_draft_becomes_planned(self):
        order = self._order('draft')
        self.assertTrue(order.generate_tasks()['success'])
        order.refresh_from_db()
        self.assertEqual(order.status, 'planned')

    def test_second_call_creates_no_duplicates(self):
        order = self._order('draft')
        order.generate_tasks()
        count = order.tasks.count()
        self.assertFalse(order.generate_tasks()['success'])
        self.assertEqual(order.tasks.count(), count)


class SizeRuleWarningTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        _make_world(cls)

    def _run(self, rule):
        _bom(self, rule=rule, size_affected=True)
        order = Order.objects.create(user=self.user, customer=self.customer, status='draft', final_amount=1)
        OrderItem.objects.create(order=order, product=self.product, quantity=1, length=110, width=50, height=10)
        return order.generate_tasks()

    def test_broken_rule_is_reported(self):
        result = self._run('length + no_such_name')
        self.assertTrue(result['success'])
        self.assertTrue(any('قانون اندازه اجرا نشد' in w for w in result['cnc_warnings']))

    def test_valid_rule_has_no_warning(self):
        result = self._run('length + length_diff')
        self.assertFalse(any('قانون اندازه' in w for w in result['cnc_warnings']))


class ShippingStatusTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        _make_world(cls)

    def _order(self, status, paid=False):
        order = Order.objects.create(user=self.user, customer=self.customer, status=status, final_amount=1000,
                                     paid_at=timezone.now() if paid else None)
        item = OrderItem.objects.create(order=order, product=self.product, quantity=2)
        # سیگنال با ساخت آیتم، به‌تعداد quantity واحد بسته‌بندی می‌سازد
        units = list(item.packaging_units.order_by('unit_number'))
        assert len(units) == 2, units
        return order, units

    def _ship(self, unit, value=True):
        unit.is_shipped = value
        unit.save()

    def test_all_units_shipped_marks_order_shipped(self):
        order, (u1, u2) = self._order('completed')
        self._ship(u1)
        order.refresh_from_db()
        self.assertEqual(order.status, 'completed')
        self._ship(u2)
        order.refresh_from_db()
        self.assertEqual(order.status, 'shipped')

    def test_undo_reverts_to_paid_when_it_was_paid(self):
        order, (u1, u2) = self._order('paid', paid=True)
        self._ship(u1); self._ship(u2)
        self._ship(u2, False)
        order.refresh_from_db()
        self.assertEqual(order.status, 'paid')

    def test_delivered_and_cancelled_are_never_touched(self):
        for status in ('delivered', 'cancelled'):
            order, (u1, u2) = self._order(status)
            self._ship(u1); self._ship(u2)
            order.refresh_from_db()
            self.assertEqual(order.status, status)


class ItemPriceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        _make_world(cls)

    def test_unrelated_save_keeps_price_after_base_price_change(self):
        order = Order.objects.create(user=self.user, customer=self.customer, final_amount=1)
        item = OrderItem.objects.create(order=order, product=self.product, quantity=1)
        original = OrderItem.objects.get(pk=item.pk).unit_price
        Product.objects.filter(pk=self.product.pk).update(base_price=9999)
        item = OrderItem.objects.select_related('product').get(pk=item.pk)
        item.quantity = 3
        item.save()
        self.assertEqual(OrderItem.objects.get(pk=item.pk).unit_price, original)

    def test_new_item_uses_current_price(self):
        order = Order.objects.create(user=self.user, customer=self.customer, final_amount=1)
        Product.objects.filter(pk=self.product.pk).update(base_price=2500)
        product = Product.objects.get(pk=self.product.pk)
        item = OrderItem.objects.create(order=order, product=product, quantity=1)
        self.assertEqual(OrderItem.objects.get(pk=item.pk).unit_price, 2500)


class PaymentFlowTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        _make_world(cls)

    def setUp(self):
        self.client.force_login(self.user)

    def _order(self, status='draft', amount=1000):
        return Order.objects.create(user=self.user, customer=self.customer, status=status, final_amount=amount)

    def test_cancelled_order_cannot_be_paid(self):
        order = self._order('cancelled')
        response = self.client.get(reverse('payments:payment_create', args=[order.id]))
        self.assertEqual(response.status_code, 302)
        self.assertFalse(Payment.objects.filter(order=order).exists())

    def test_stale_payment_amount_is_refreshed_before_paying(self):
        order = self._order()
        payment = Payment.objects.create(order=order, amount=1000, authority='OLD')
        Order.objects.filter(pk=order.pk).update(final_amount=1500)
        response = self.client.get(reverse('payments:payment_create', args=[order.id]))
        self.assertEqual(response.status_code, 200)
        payment.refresh_from_db()
        self.assertEqual(payment.amount, 1500)
        self.assertEqual(payment.authority, '')

    def test_double_callback_finishes_only_once(self):
        order = self._order()
        Payment.objects.create(order=order, amount=1000, authority='AUTH1', gateway='zarinpal')
        fake = mock.Mock()
        fake.verify.return_value = {'success': True, 'ref_id': 'R1', 'card_pan': '6037'}
        url = reverse('payments:payment_verify') + '?Authority=AUTH1&Status=OK&gateway=zarinpal'
        with mock.patch('payments.views.PaymentGatewayFactory.get', return_value=fake):
            self.client.get(url)
            self.client.get(url)
        self.assertEqual(Transaction.objects.count(), 1)
        order.refresh_from_db()
        self.assertEqual(order.status, 'paid')

    def test_late_payment_does_not_revive_cancelled_order(self):
        order = self._order('cancelled')
        Payment.objects.create(order=order, amount=1000, authority='AUTH2', gateway='zarinpal')
        fake = mock.Mock()
        fake.verify.return_value = {'success': True, 'ref_id': 'R2'}
        url = reverse('payments:payment_verify') + '?Authority=AUTH2&Status=OK&gateway=zarinpal'
        with mock.patch('payments.views.PaymentGatewayFactory.get', return_value=fake):
            self.client.get(url)
        order.refresh_from_db()
        self.assertEqual(order.status, 'cancelled')
        self.assertEqual(order.tasks.count(), 0)
        self.assertEqual(Payment.objects.get(authority='AUTH2').status, 'success')


class CncDownloadTests(TestCase):
    """دانلود فایل CNC: مسیر قدیمی خودترمیم می‌شود و نبودن فایل ۵۰۰ نمی‌دهد."""

    @classmethod
    def setUpTestData(cls):
        _make_world(cls)
        cls.admin = User.objects.create_superuser('rv-admin', password='pw')
        cls.part = Part.objects.create(material=cls.material, name='p', pname='x', length=10, width=10,
                                       routing_code='cnc', f3='ABC123')

    def setUp(self):
        import tempfile
        self.tmp = tempfile.mkdtemp()
        patcher = mock.patch('django.conf.settings.CNC_SOURCE_DIR', self.tmp)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.client.force_login(self.admin)

    def _record(self, path, content=b'G0 X0\n'):
        import hashlib
        from cnc_resizer.models import CncFile
        return CncFile.objects.create(barcode_key='ABC123', path=path, kind=CncFile.KIND_BASE, resizable=True,
                                      sha256=hashlib.sha256(content).hexdigest())

    def test_stale_path_is_healed_from_current_archive(self):
        import os
        content = b'G0 X0\n'
        with open(os.path.join(self.tmp, 'ABC123.cnc'), 'wb') as f:
            f.write(content)
        record = self._record('/old/server/ABC123.cnc', content)
        response = self.client.get('/cnc/download/ABC123/')
        self.assertEqual(response.status_code, 200)
        record.refresh_from_db()
        self.assertEqual(record.path, os.path.join(self.tmp, 'ABC123.cnc'))

    def test_stale_path_and_no_file_is_404_not_500(self):
        self._record('/old/server/ABC123.cnc')
        self.client.raise_request_exception = False
        self.assertEqual(self.client.get('/cnc/download/ABC123/').status_code, 404)

    def test_similar_barcode_does_not_match_other_part(self):
        Part.objects.filter(pk=self.part.pk).update(f3='ABC1234')
        self.assertEqual(self.client.get('/cnc/download/ABC123/').status_code, 404)

    def test_item_suffix_still_matches(self):
        import os
        with open(os.path.join(self.tmp, 'ABC123.cnc'), 'wb') as f:
            f.write(b'G0 X0\n')
        self._record(os.path.join(self.tmp, 'ABC123.cnc'))
        Part.objects.filter(pk=self.part.pk).update(f3='ABC123.item7')
        self.assertEqual(self.client.get('/cnc/download/ABC123/').status_code, 200)


class StatusBadgeTests(TestCase):
    def test_label_is_escaped(self):
        from product.templatetags.selvi_tags import status_badge
        html = str(status_badge('pending', '<script>alert(1)</script>'))
        self.assertNotIn('<script>', html)
        self.assertIn('&lt;script&gt;', html)
