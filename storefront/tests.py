"""
تست‌های رگرسیون لایه‌ی فروشگاه.

این فایل عمداً روی رفتاری تمرکز دارد که پورت کردنش می‌توانست تولید را
بی‌سروصدا خراب کند:

* قیمت‌گذاری سه‌محوره و فلگ‌های `editable`
* قفل وضعیت سفارش (تسک نباید `paid` را بازنویسی کند)
* اسلاگ یونیکد فارسی
"""
from decimal import Decimal
from django.test import TestCase
from django.contrib.auth.models import User
from django.urls import reverse

from product.models import (
    Customer, Order, OrderItem, Part, Product, ProductBOM, ProductCategory,
)
from storefront.pricing import calculate_dimension_price


class DimensionPricingTests(TestCase):
    """r37 — قیمت‌گذاری ابعاد سفارشی «مبلغ ثابت» است: اگر حداقل یک محورِ
    قابل‌ویرایش بزرگ‌تر از پیش‌فرض محصول شود، یک‌بار ``dimension_fee`` به
    قیمت پایه اضافه می‌شود؛ کوچک‌کردن ابعاد قیمت را تغییر نمی‌دهد و تعداد
    محورهای بزرگ‌شده هم مؤثر نیست (یک مبلغ ثابت، نه به‌ازای هر سانتی‌متر)."""

    def test_no_dimensions_returns_base_price(self):
        self.assertEqual(calculate_dimension_price(
            base_price=100_000_000,
            default_length=100, default_width=60, default_height=40,
            length_editable=True, width_editable=True, height_editable=True,
            length=None, width=None, height=None,
            dimension_fee=1000,
        ), 100_000_000)

    def test_larger_dimension_adds_fee_once(self):
        # فقط طول بزرگ‌تر شده → یک‌بار +۱۰۰۰ (سناریوی نمونهٔ کمد۱)
        self.assertEqual(calculate_dimension_price(
            base_price=100_000_000,
            default_length=100, default_width=60, default_height=40,
            length_editable=True, width_editable=True, height_editable=True,
            length=110, width=60, height=40,
            dimension_fee=1000,
        ), 100_001_000)

    def test_fee_is_added_once_even_if_all_axes_grow(self):
        # سه محور هم‌زمان بزرگ‌تر → همچنان فقط یک‌بار +۱۰۰۰
        self.assertEqual(calculate_dimension_price(
            base_price=1000,
            default_length=100, default_width=60, default_height=40,
            length_editable=True, width_editable=True, height_editable=True,
            length=110, width=70, height=45,
            dimension_fee=1000,
        ), 2000)

    def test_shrinking_dimensions_keep_base_price(self):
        # کوچک‌کردن ابعاد نه هزینه دارد نه تخفیف
        self.assertEqual(calculate_dimension_price(
            base_price=1000,
            default_length=100, default_width=60, default_height=40,
            length_editable=True, width_editable=True, height_editable=True,
            length=50, width=30, height=20,
            dimension_fee=1000,
        ), 1000)

    def test_non_editable_axis_is_ignored_entirely(self):
        # عرض غیرقابل تغییر است؛ حتی با مقدار بزرگ‌تر هم هزینه اجرا نمی‌شود
        self.assertEqual(calculate_dimension_price(
            base_price=1000,
            default_length=100, default_width=60, default_height=40,
            length_editable=True, width_editable=False, height_editable=True,
            length=100, width=200, height=40,
            dimension_fee=1000,
        ), 1000)

    def test_zero_fee_means_no_price_change(self):
        self.assertEqual(calculate_dimension_price(
            base_price=1000,
            default_length=100, default_width=60, default_height=40,
            length_editable=True, width_editable=True, height_editable=True,
            length=150, width=80, height=60,
            dimension_fee=0,
        ), 1000)

    def test_missing_default_dimension_yields_no_fee(self):
        # اگر بعدِ پیش‌فرض محصول تعریف نشده باشد، آن بعد هزینه را فعال نمی‌کند؛
        # عرضِ بدون تغییر (۶۰) هم نباید هزینه را فعال کند — فقط محورهای
        # بدونِ پیش‌فرض مقدار متفاوت دارند.
        self.assertEqual(calculate_dimension_price(
            base_price=1000,
            default_length=None, default_width=60, default_height=None,
            length_editable=True, width_editable=True, height_editable=True,
            length=500, width=60, height=900,
            dimension_fee=1000,
        ), 1000)

    def test_fee_applies_when_default_exists_and_value_is_larger(self):
        # نمونهٔ متقارن تست بالا: عرضِ پیش‌فرض‌دار بزرگ‌تر شود → هزینه اجرا می‌شود
        self.assertEqual(calculate_dimension_price(
            base_price=1000,
            default_length=None, default_width=60, default_height=None,
            length_editable=True, width_editable=True, height_editable=True,
            length=500, width=70, height=900,
            dimension_fee=1000,
        ), 2000)

    def test_negative_result_is_clamped_to_zero(self):
        self.assertEqual(calculate_dimension_price(
            base_price=500,
            default_length=100, default_width=60, default_height=40,
            length_editable=True, width_editable=True, height_editable=True,
            length=110, width=60, height=40,
            dimension_fee=-1000,
        ), 0)


class DimensionPercentPricingTests(TestCase):
    """r44 — بازگشت اهرم «درصد هر سانتی‌متر» کنار مبلغ ثابت r37.

    فرمول: قیمت = پایه × (۱ + Σ(اختلاف سانتی‌متریِ محور × درصد همان محور)/۱۰۰)
    + مبلغ ثابت در صورت بزرگ‌شدن محور. درصد در هر دو جهت اثر دارد."""

    def test_larger_axis_makes_price_proportional(self):
        # طول ۵۰ سانتی‌متر بیشتر با ۰٫۵٪/cm → +۲۵٪ قیمت پایه
        self.assertEqual(calculate_dimension_price(
            base_price=1_000_000,
            default_length=100, default_width=60, default_height=40,
            length_editable=True, width_editable=True, height_editable=True,
            length=150, width=60, height=40,
            length_percent=Decimal('0.5'),
        ), 1_250_000)

    def test_smaller_axis_makes_price_cheaper(self):
        # کوچک‌کردن ابعاد با اهرم درصدی قیمت را کم می‌کند (−۲۵٪)
        self.assertEqual(calculate_dimension_price(
            base_price=1_000_000,
            default_length=100, default_width=60, default_height=40,
            length_editable=True, width_editable=True, height_editable=True,
            length=50, width=60, height=40,
            length_percent=Decimal('0.5'),
        ), 750_000)

    def test_axes_are_independent(self):
        # فقط عرض درصد دارد؛ تغییر طول بی‌اثر است
        self.assertEqual(calculate_dimension_price(
            base_price=1_000_000,
            default_length=100, default_width=60, default_height=40,
            length_editable=True, width_editable=True, height_editable=True,
            length=200, width=80, height=40,
            width_percent=Decimal('1'),
        ), 1_200_000)

    def test_percent_applies_only_to_editable_axis(self):
        # ارتفاع غیرقابل‌تغییر است؛ درصدش نادیده گرفته می‌شود
        self.assertEqual(calculate_dimension_price(
            base_price=1_000_000,
            default_length=100, default_width=60, default_height=40,
            length_editable=True, width_editable=True, height_editable=False,
            length=100, width=60, height=140,
            height_percent=Decimal('2'),
        ), 1_000_000)

    def test_percent_and_fixed_fee_add_up(self):
        # طول ۱۰ سانتی‌متر بیشتر با ۱٪/cm (+۱۰٪) + مبلغ ثابت ۵۰۰۰ برای بزرگ‌شدن
        self.assertEqual(calculate_dimension_price(
            base_price=1_000_000,
            default_length=100, default_width=60, default_height=40,
            length_editable=True, width_editable=True, height_editable=True,
            length=110, width=60, height=40,
            dimension_fee=5000, length_percent=Decimal('1'),
        ), 1_105_000)

    def test_fractional_percent_rounds_half_up(self):
        # ۰٫۱٪ × ۳ سانتی‌متر × ۱۰۰٬۰۰۱ = ۳۰۰٫۰۰۳ → ۳۰۰۰۰۳ بعد از گرد کردن
        self.assertEqual(calculate_dimension_price(
            base_price=100_001,
            default_length=100, default_width=60, default_height=40,
            length_editable=True, width_editable=True, height_editable=True,
            length=103, width=60, height=40,
            length_percent=Decimal('0.1'),
        ), 100_301)

    def test_shrinking_with_percent_not_offset_by_fee(self):
        # کوچک‌شدن با درصد، مبلغ ثابت را فعال نمی‌کند (فقط بزرگ‌شدن فعال می‌کند)
        self.assertEqual(calculate_dimension_price(
            base_price=1_000_000,
            default_length=100, default_width=60, default_height=40,
            length_editable=True, width_editable=True, height_editable=True,
            length=80, width=60, height=40,
            dimension_fee=5000, length_percent=Decimal('0.5'),
        ), 900_000)


class PercentOnlyProductPricingTests(TestCase):
    """r44 — باگ اصلی گزارش‌شده: محصولی که «فقط درصد» تنظیم کرده و
    dimension_fee=0 دارد، باید با تغییر ابعاد قیمتش عوض شود.

    قبل از r44 گیتِ OrderItem.calculate_price فقط با dimension_fee غیرصفر
    مسیر سه‌بعدی را باز می‌کرد؛ با fee=0 مسیر قدیمی 1D اجرا می‌شد و
    تغییر ابعاد اثری نداشت — «با تغییر اندازه قیمت تغییر نمی‌کند»."""

    def setUp(self):
        self.user = User.objects.create_user(username="buyer4", password="pw")
        self.customer = Customer.objects.create(name="خریدار درصدی")
        self.category = ProductCategory.objects.create(name="دسته درصد")
        self.product = Product.objects.create(
            category=self.category, name="کمد درصدی", base_price=100_000_000,
            length=100, width=60, height=200,
            length_editable=True, width_editable=True, height_editable=True,
            dimension_fee=0,
            length_price_percent=Decimal('0.5'),
        )

    def test_order_item_price_changes_with_dimensions(self):
        order = Order.objects.create(user=self.user, customer=self.customer)
        item = OrderItem.objects.create(
            order=order, product=self.product, quantity=1,
            length=120, width=60, height=200,
        )
        # ۲۰ سانتی‌متر بیشتر × ۰٫۵٪ = +۱۰٪
        self.assertEqual(item.calculate_price(), 110_000_000)

    def test_order_item_price_drops_when_smaller(self):
        order = Order.objects.create(user=self.user, customer=self.customer)
        item = OrderItem.objects.create(
            order=order, product=self.product, quantity=1,
            length=60, width=60, height=200,
        )
        # ۴۰ سانتی‌متر کمتر × ۰٫۵٪ = −۲۰٪
        self.assertEqual(item.calculate_price(), 80_000_000)

    def test_cart_unit_price_uses_percents(self):
        from cart.models import Cart
        from cart.services import CartService
        cart = Cart.objects.create(user=self.user)
        item = CartService.add_item(
            cart, self.product.id, quantity=1,
            length=120, width=60, height=200,
        )
        self.assertEqual(item.unit_price, 110_000_000)


class DimensionFeeIntegrationTests(TestCase):
    """r37 — مسیر کامل فروشگاه: هم سبد خرید (recalculate_price) و هم
    سفارش (OrderItem.calculate_price) باید مبلغ ثابت را یکسان اعمال کنند."""

    def setUp(self):
        self.user = User.objects.create_user(username="buyer3", password="pw")
        self.customer = Customer.objects.create(name="خریدار ثابت")
        self.category = ProductCategory.objects.create(name="دسته")
        # سناریوی نمونهٔ کاربر: کمد با قیمت پایه ۱۰۰٬۰۰۰٬۰۰۰ و مبلغ ثابت ۱٬۰۰۰
        self.product = Product.objects.create(
            category=self.category, name="کمد", base_price=100_000_000,
            length=32, width=60, height=199,
            length_editable=True, width_editable=True, height_editable=True,
            dimension_fee=1000,
        )

    def _cart_item(self, length):
        from cart.models import Cart
        from cart.services import CartService
        cart = Cart.objects.create(user=self.user)
        return CartService.add_item(
            cart, self.product.id, quantity=1,
            length=length, width=60, height=199,
        )

    def test_cart_unit_price_includes_fee_when_larger(self):
        item = self._cart_item(35)
        self.assertEqual(item.unit_price, 100_001_000)

    def test_cart_unit_price_unchanged_when_smaller(self):
        item = self._cart_item(30)
        self.assertEqual(item.unit_price, 100_000_000)

    def test_order_item_price_includes_fee_when_larger(self):
        order = Order.objects.create(user=self.user, customer=self.customer)
        item = OrderItem.objects.create(
            order=order, product=self.product, quantity=1,
            length=35, width=60, height=199,
        )
        self.assertEqual(item.calculate_price(), 100_001_000)

    def test_order_item_price_unchanged_when_smaller(self):
        order = Order.objects.create(user=self.user, customer=self.customer)
        item = OrderItem.objects.create(
            order=order, product=self.product, quantity=1,
            length=30, width=60, height=199,
        )
        self.assertEqual(item.calculate_price(), 100_000_000)


class ProductSlugTests(TestCase):
    def setUp(self):
        self.category = ProductCategory.objects.create(name="دسته تست")

    def test_persian_slug_is_generated(self):
        # `slugify(allow_unicode=True)` فاصله را به خط تیره تبدیل می‌کند ولی
        # حروف فارسی را نگه می‌دارد — که همان چیزی است که برای URL فارسی می‌خواهیم.
        p = Product.objects.create(category=self.category, name="مبل راحتی", base_price=100)
        self.assertEqual(p.slug, "مبل-راحتی")
        self.assertIn("مبل", p.slug)

    def test_duplicate_names_get_numeric_suffix(self):
        a = Product.objects.create(category=self.category, name="دایان", base_price=100)
        b = Product.objects.create(category=self.category, name="دایان", base_price=200)
        self.assertNotEqual(a.slug, b.slug)
        self.assertTrue(b.slug.startswith("دایان"))

    def test_explicit_slug_is_preserved(self):
        p = Product.objects.create(
            category=self.category, name="تست", slug="slug-dahan", base_price=100,
        )
        self.assertEqual(p.slug, "slug-dahan")

    def test_category_gets_slug_too(self):
        c = ProductCategory.objects.create(name="مبل راحتی")
        self.assertEqual(c.slug, "مبل-راحتی")

    def test_active_objects_hides_inactive(self):
        Product.objects.create(category=self.category, name="فعال", base_price=1)
        Product.objects.create(category=self.category, name="غیرفعال", base_price=1, is_active=False)
        names = set(Product.active_objects.values_list('name', flat=True))
        self.assertIn('فعال', names)
        self.assertNotIn('غیرفعال', names)


class OrderLockedStatusTests(TestCase):
    """
    بازمحاسبه‌ی وضعیت سفارش از روی تسک‌ها نباید وضعیت‌های مالی/ارسال را
    بازنویسی کند. بدون این قفل، هر بار که کارگری تسکی را done می‌کند،
    سفارشِ `paid` به `producing` برمی‌گردد.
    """

    def setUp(self):
        from django.contrib.auth.models import User
        self.user = User.objects.create_user(username="tester", password="pw")
        self.customer = Customer.objects.create(name="مشتری تست")
        self.category = ProductCategory.objects.create(name="دسته")
        self.product = Product.objects.create(category=self.category, name="محصول", base_price=500)
        self.order = Order.objects.create(user=self.user, customer=self.customer, status='paid')
        self.item = OrderItem.objects.create(order=self.order, product=self.product, quantity=1)

    def test_paid_status_survives_task_completion(self):
        # مسیر واقعی: `ProductionTask.save()` خودش `update_order_status()` را صدا می‌زند.
        task = self._make_task()
        task.status = 'done'
        task.save()
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, 'paid')

    def test_all_commerce_statuses_are_locked(self):
        for status in ('paid', 'shipped', 'delivered', 'cancelled'):
            self.order.status = status
            self.order.save(update_fields=['status'])
            task = self._make_task()
            task.status = 'done'
            task.save()
            self.order.refresh_from_db()
            self.assertEqual(self.order.status, status)

    def _make_task(self):
        from product.models import Material, Part, ProductionTask
        material = Material.objects.create(name=f"ورق {ProductionTask.objects.count()}", thickness=Decimal("16.0"))
        part = Part.objects.create(
            material=material, name="قطعه", length=Decimal("10"), width=Decimal("5"),
            pname="محصول", routing_code="cnc",
        )
        return ProductionTask.objects.create(
            order=self.order, part=part, station_name='cut',
            step_order=1, quantity=1, status='pending',
        )

    def test_production_statuses_still_advance(self):
        """قفل نباید چرخه‌ی تولید را متوقف کند."""
        # سفارش باید در وضعیتی باشد که قفل رویش فعال نیست.
        self.order.status = 'planned'
        self.order.save(update_fields=['status'])
        task = self._make_task()
        task.status = 'done'
        task.save()
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, 'completed')

    def test_locked_statuses_constant_is_declared(self):
        self.assertEqual(
            Order.LOCKED_STATUSES, {'paid', 'shipped', 'delivered', 'cancelled'}
        )


class OrderItemCustomDimensionsTests(TestCase):
    """`OrderItem.size` and BOM size adjustment must carry all three axes."""

    def setUp(self):
        from django.contrib.auth.models import User
        self.user = User.objects.create_user(username="buyer2", password="pw")
        self.customer = Customer.objects.create(name="خریدار")
        self.category = ProductCategory.objects.create(name="دسته")
        self.product = Product.objects.create(
            category=self.category, name="کالا", base_price=1000,
            length=100, width=60, height=40,
        )

    def test_size_string_carries_height(self):
        """`_create_order` builds `size` as length x width x height."""
        from cart.models import Cart
        from cart.services import CartService
        from storefront.views import _create_order
        from django.test import RequestFactory
        from django.contrib.messages.storage.fallback import FallbackStorage

        cart = Cart.objects.create(user=self.user)
        CartService.add_item(cart, self.product.id, quantity=1,
                             length=110, width=70, height=45)
        factory = RequestFactory()
        request = factory.post('/checkout/', {
            'shipping_address': 'آدرس',
            'name': 'خریدار',
            'phone': '09123456789',
        })
        setattr(request, 'session', 'session')
        setattr(request, '_messages', FallbackStorage(request))
        request.user = self.user
        _create_order(request, cart, list(cart.items.all()))
        item = OrderItem.objects.get(order__user=self.user, product=self.product)
        self.assertEqual(item.size, '110x70x45')
        self.assertEqual((item.length, item.width, item.height), (110, 70, 45))

    def test_parse_size_string_with_height(self):
        from product.utils import parse_size_string
        # Single number -> length only (legacy 1D format)
        self.assertEqual(parse_size_string('50'), {'length': 50})
        self.assertEqual(parse_size_string('50x30'), {'length': 50, 'width': 30})
        self.assertEqual(
            parse_size_string('50x30x40'),
            {'length': 50, 'width': 30, 'height': 40},
        )

    def test_apply_size_adjustment_keeps_height(self):
        from product.utils import apply_size_adjustment
        # rule only references length; width/height must pass through unchanged
        l, w, h = apply_size_adjustment(100, 60, 40, {'length_diff': 10}, 'length + length_diff')
        self.assertEqual((l, w, h), (110.0, 60.0, 40.0))
        # height_diff is now an allowed name
        l, w, h = apply_size_adjustment(100, 60, 40, {'height_diff': 5}, 'length + height_diff')
        self.assertEqual((l, w, h), (105.0, 60.0, 40.0))

    def test_default_size_is_derived_from_dimensions(self):
        """`default_size` must be kept in sync with `length` so the BOM
        size-adjustment parser sees the same value the storefront shows."""
        p = Product.objects.create(
            category=self.category, name='کالا', base_price=1000,
            length=120, width=80, height=50,
        )
        self.assertEqual(p.default_size, '120')

        # changing length must refresh default_size
        p.length = 130
        p.save()
        p.refresh_from_db()
        self.assertEqual(p.default_size, '130')

    def test_bom_size_diff_uses_typed_product_dimensions(self):
        """When `default_size` is only the length, the BOM diff must still use
        the product's typed width/height — not the length value for all axes."""
        from product.utils import parse_size_string

        # Simulate what Order.generate_tasks() does now:
        product_default = {
            'length': 120, 'width': 80, 'height': 50,
        }
        ordered_size = parse_size_string('130x90x60')
        size_diff = {}
        if product_default['length'] and ordered_size.get('length'):
            size_diff['length_diff'] = (ordered_size['length'] - product_default['length']) * 10
        if product_default['width'] and ordered_size.get('width'):
            size_diff['width_diff'] = (ordered_size['width'] - product_default['width']) * 10
        if product_default['height'] and ordered_size.get('height'):
            size_diff['height_diff'] = (ordered_size['height'] - product_default['height']) * 10

        self.assertEqual(size_diff['length_diff'], 100)
        self.assertEqual(size_diff['width_diff'], 100)
        self.assertEqual(size_diff['height_diff'], 100)

    def test_empty_string_dimension_falls_back_to_product_default(self):
        """The storefront form submits '' for untouched dimensions; those
        must fall back to the product default, not be stored as 0/empty."""
        from cart.models import Cart
        from cart.services import CartService

        cart = Cart.objects.create(user=self.user)
        CartService.add_item(cart, self.product.id, quantity=1,
                             length='', width='', height='')
        item = cart.items.first()
        self.assertEqual(item.custom_length, 100)
        self.assertEqual(item.custom_width, 60)
        self.assertEqual(item.custom_height, 40)


class OrderMoneyFieldTests(TestCase):
    def setUp(self):
        from django.contrib.auth.models import User
        self.user = User.objects.create_user(username="buyer", password="pw")
        self.customer = Customer.objects.create(name="خریدار")
        self.category = ProductCategory.objects.create(name="دسته")
        self.product = Product.objects.create(category=self.category, name="کالا", base_price=1000)

    def test_new_order_starts_with_zero_amounts(self):
        order = Order.objects.create(user=self.user, customer=self.customer)
        self.assertEqual(order.total_amount, 0)
        self.assertEqual(order.discount_amount, 0)
        self.assertEqual(order.final_amount, 0)

    def test_order_item_holds_custom_dimensions(self):
        order = Order.objects.create(user=self.user, customer=self.customer)
        item = OrderItem.objects.create(
            order=order, product=self.product, quantity=2, length=120, width=70, height=45,
        )
        item.refresh_from_db()
        self.assertEqual((item.length, item.width, item.height), (120, 70, 45))


class CheckoutTests(TestCase):
    """پچ ۱: import Address + پوشش چک‌اوت."""

    def setUp(self):
        from django.test import Client
        self.user = User.objects.create_user(username="buyer", password="pw")
        self.category = ProductCategory.objects.create(name="دسته")
        self.product = Product.objects.create(
            category=self.category, name="کالا", base_price=1000,
        )
        self.client = Client()
        self.client.login(username="buyer", password="pw")

    def _add_to_cart(self):
        from cart.models import Cart
        from cart.services import CartService
        cart, _ = Cart.objects.get_or_create(user=self.user)
        return CartService.add_item(cart, self.product.id, quantity=1)

    def test_checkout_get_returns_200(self):
        self._add_to_cart()
        response = self.client.get('/shop/checkout/')
        self.assertEqual(response.status_code, 200)

    def test_checkout_post_creates_order(self):
        self._add_to_cart()
        response = self.client.post('/shop/checkout/', {
            'shipping_address': 'آدرس تست',
            'name': 'خریدار',
            'phone': '09123456789',
        })
        self.assertEqual(response.status_code, 302)
        self.assertTrue(Order.objects.filter(user=self.user).exists())

    def test_checkout_invalid_rerenders_with_posted_values(self):
        """ممیزی دور ۶: خطای اعتبارسنجی سرور نباید مقادیر فرم را پاک کند.

        قبلاً redirect به GET تسویه بود و آدرس/توضیحات تایپ‌شده از دست
        می‌رفت؛ حالا همان صفحه با مقادیر POST باز-رندر می‌شود (۴۰۰)."""
        self._add_to_cart()
        response = self.client.post('/shop/checkout/', {
            'shipping_address': '',
            'name': 'خریدار',
            'phone': '09123456789',
            'notes': 'لطفاً با دقت بسته‌بندی شود',
        })
        self.assertEqual(response.status_code, 400)
        self.assertContains(response, '09123456789', status_code=400)
        self.assertContains(response, 'بسته‌بندی', status_code=400)

    def test_checkout_name_falls_back_to_username(self):
        """فیلد name وقتی customer و get_full_name خالی‌اند از username پر می‌شود."""
        self._add_to_cart()
        response = self.client.get('/shop/checkout/')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'value="buyer"')


class OrderDetailViewTests(TestCase):
    """صفحه‌ی سفارش: `is_locked` و `show_pay_button` باید در view
    محاسبه شوند (قالب جنگو `in` روی لیست و پرانتز در `if` ندارد)."""

    def setUp(self):
        from django.test import Client
        self.user = User.objects.create_user(username="buyer", password="pw")
        self.customer = Customer.objects.create(name="خریدار")
        self.client = Client()
        self.client.login(username="buyer", password="pw")

    def _order(self, status='draft'):
        return Order.objects.create(
            user=self.user, customer=self.customer, status=status,
            total_amount=1000, final_amount=1000,
        )

    def test_draft_without_payment_shows_pay_button(self):
        order = self._order()
        response = self.client.get(f'/shop/orders/{order.id}/')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'پرداخت مبلغ سفارش')

    def test_cod_pending_shows_notice_without_pay_button(self):
        from payments.models import Payment
        order = self._order()
        Payment.objects.create(
            order=order, amount=1000, gateway='cash_on_delivery',
        )
        response = self.client.get(f'/shop/orders/{order.id}/')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'پرداخت هنگام تحویل است.')
        self.assertNotContains(response, 'پرداخت مبلغ سفارش')

    def test_paid_order_is_locked(self):
        from payments.models import Payment
        order = self._order(status='paid')
        Payment.objects.create(
            order=order, amount=1000, gateway='zarinpal', status='success',
        )
        response = self.client.get(f'/shop/orders/{order.id}/')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'این سفارش پرداخت شده است.')
        self.assertNotContains(response, 'پرداخت مبلغ سفارش')

    def test_cancelled_order_shows_timeline_replacement(self):
        order = self._order(status='cancelled')
        response = self.client.get(f'/shop/orders/{order.id}/')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'این سفارش لغو شده است.')
        self.assertNotContains(response, 'وضعیت سفارش')


class PersianDateFilterTests(TestCase):
    """فیلتر `persian_date` باید هم شمسی و هم میلادی قبول کند."""

    def test_jalali_date_unchanged(self):
        import jdatetime
        from storefront.templatetags.storefront_filters import persian_date
        self.assertEqual(persian_date(jdatetime.date(1404, 1, 1)), '1404/01/01')

    def test_gregorian_date_converted(self):
        from datetime import date as greg_date
        from storefront.templatetags.storefront_filters import persian_date
        # ۱ فروردین ۱۴۰۴ = ۲۱ مارس ۲۰۲۵
        self.assertEqual(persian_date(greg_date(2025, 3, 21)), '1404/01/01')

    def test_invalid_value_falls_back(self):
        from storefront.templatetags.storefront_filters import persian_date
        self.assertEqual(persian_date(None), '')
        self.assertEqual(persian_date('نامعتبر'), 'نامعتبر')


class CheckoutViewTests(TestCase):
    """تسویه: آدرس‌های ذخیره‌شده باید برای پر کردن خودکار textarea
    به قالب برونده شوند."""

    def setUp(self):
        from django.test import Client
        self.user = User.objects.create_user(username="buyer", password="pw")
        self.client = Client()
        self.client.login(username="buyer", password="pw")
        from cart.models import Cart
        from cart.services import CartService
        from product.models import Product, ProductCategory
        category = ProductCategory.objects.create(name="دسته")
        product = Product.objects.create(
            category=category, name="کالا", base_price=1000,
        )
        cart, _ = Cart.objects.get_or_create(user=self.user)
        CartService.add_item(cart, product.id, quantity=1)

    def test_checkout_passes_saved_addresses_data(self):
        from storefront.models import Address
        Address.objects.create(
            user=self.user, title="خانه", recipient="خریدار",
            city="تهران", address="خیابان نمونه، پلاک ۱",
        )
        response = self.client.get('/shop/checkout/')
        self.assertEqual(response.status_code, 200)
        self.assertIn('addresses_data', response.context)
        data = response.context['addresses_data']
        # ساختار جدید: هر آدرس یک دیکشنری {address, recipient, city} است تا
        # انتخاب آدرس ذخیره‌شده، گیرنده و شهر را هم پر کند.
        self.assertTrue(any('خیابان نمونه' in v['address'] for v in data.values()))
        for v in data.values():
            self.assertIn('recipient', v)
            self.assertIn('city', v)
        self.assertEqual(list(data.values())[0]['city'], 'تهران')
        self.assertEqual(list(data.values())[0]['recipient'], 'خریدار')
        self.assertContains(response, 'id="saved-addresses"')


class ProductDetailPriceDisplayTests(TestCase):
    """r37 — جعبهٔ خرید فقط «قیمت کل» را نشان می‌دهد؛ ریزش «قیمت پایه /
    قیمت واحد» حذف شده تا مشتری یک عدد بیشتر نباید ببیند."""

    @classmethod
    def setUpTestData(cls):
        cls.category = ProductCategory.objects.create(name='دسته نمایش قیمت')
        cls.product = Product.objects.create(
            category=cls.category, name='کمد نمایشی', base_price=100_000_000,
            length=32, width=60, height=199,
            length_editable=True, width_editable=True, height_editable=True,
            dimension_fee=1000,
        )

    def setUp(self):
        from django.test import Client
        self.user = User.objects.create_user(username="viewer", password="pw")
        self.user.is_staff = True
        self.user.save()
        self.client = Client()
        self.client.login(username="viewer", password="pw")

    def test_buy_box_shows_only_total_price(self):
        response = self.client.get(
            reverse('storefront:product_detail', kwargs={'slug': self.product.slug}))
        self.assertEqual(response.status_code, 200)
        content = response.content.decode('utf-8')
        self.assertIn('قیمت کل', content)
        self.assertNotIn('قیمت پایه', content)
        self.assertNotIn('قیمت واحد', content)
        # مبلغ ثابت باید به کامپوننت JS پاس شده باشد
        self.assertIn('dimensionFee: 1000', content)

    def test_percent_config_passed_to_js_with_fraction(self):
        # r44 — درصد اعشاری باید کامل به JS برسد؛ قبلاً js_number اعشار را
        # ساده حذف می‌کرد و ۰٫۵ در JS صفر می‌شد (پیش‌نمایش ≠ سبد)
        from decimal import Decimal as D
        self.product.length_price_percent = D('0.5')
        self.product.width_price_percent = D('1')
        self.product.save(update_fields=['length_price_percent', 'width_price_percent'])
        response = self.client.get(
            reverse('storefront:product_detail', kwargs={'slug': self.product.slug}))
        content = response.content.decode('utf-8')
        self.assertIn('percents', content)
        self.assertIn('length: 0.5', content)
        self.assertIn('width: 1', content)
        self.assertIn('height: 0', content)

    def test_js_number_filter_keeps_fraction(self):
        from storefront.templatetags.storefront_filters import js_number
        self.assertEqual(js_number(Decimal('0.5')), '0.5')
        self.assertEqual(js_number(Decimal('0.50')), '0.5')
        self.assertEqual(js_number(Decimal('2')), '2')
        self.assertEqual(js_number(100_000_000), '100000000')
        self.assertEqual(js_number(None), 'null')


class TemplateCommentLeakTests(TestCase):
    """r10 — کامنت‌های چندخطی {# #} در جنگو به خروجی HTML لو می‌روند.

    در جنگو {# ... #} فقط تک‌خطی کار می‌کند؛ نسخهٔ چندخطی عیناً در خروجی
    چاپ می‌شود و اگر داخل بلوک <script> بیفتد SyntaxError می‌سازد و همهٔ
    کامپوننت‌های Alpine همان صفحه را از کار می‌اندازد (باگ صفحهٔ محصول).
    رندر واقعی صفحات اصلی چک می‌شود تا هر بازگشتی فوراً گرفته شود.
    """

    @classmethod
    def setUpTestData(cls):
        cls.category = ProductCategory.objects.create(name='دستهٔ نشت')
        cls.product = Product.objects.create(
            category=cls.category, name='مبل کلاسیک نشت', base_price=15000)

    def _assert_no_comment_leak(self, url):
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        content = response.content.decode('utf-8')
        self.assertNotIn('{#', content, f'نشتی کامنت جنگو در {url}')
        self.assertNotIn('#}', content)
        return content

    def test_home_page_renders_without_comment_leak(self):
        content = self._assert_no_comment_leak(reverse('storefront:home'))
        # اسکریپت Alpine لِی‌اوت باید سالم رندر شود (مینی‌کارت روی همهٔ صفحات)
        self.assertIn('miniCart', content)

    def test_product_list_renders_without_comment_leak(self):
        self._assert_no_comment_leak(reverse('storefront:product_list'))

    def test_product_detail_renders_without_comment_leak(self):
        content = self._assert_no_comment_leak(
            reverse('storefront:product_detail', kwargs={'slug': self.product.slug}))
        self.assertIn('x-data', content)
