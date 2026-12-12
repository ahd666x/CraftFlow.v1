"""r30 — هم‌خوانی تسک‌های قطعه‌ها با مرحلهٔ ثبت‌شدهٔ آیتم + سلامت برنامه‌ریزی برش.

پس‌زمینه (گزارش کاربر روی دیتابیس تستی): «مرحلهٔ برش انجام شده است ولی قطعهٔ
آن ثبت نشده — در برنامه‌ریزی می‌آید.» ثبت مرحلهٔ برش با اسکن QR آیتم قبلاً
فقط «یک» تسک معلق را می‌بست؛ بقیهٔ قطعه‌های همان آیتم معلق می‌ماندند و سفارش
در صف برنامه‌ریزی برش می‌ماند (خطر برش دوباره). برای CNC همین مشکل با r22 حل
شده بود؛ r30 همان قانون را بر پایهٔ شواهد تعمیم می‌دهد:

    لاگ ProductionLog هر ایستگاه ملاک است؛ با ثبت لاگ، تسک‌های معلق همان
    ایستگاهِ همان آیتم بسته می‌شوند (به‌همراه قانون r22 برای CNC).
"""
from decimal import Decimal

from django.contrib.auth.models import Group, User
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from product.models import (
    Customer, Material, Order, OrderItem, Part, ProductionLog,
    ProductionTask, Product, ProductBOM, ProductCategory, WorkerProfile,
)
from product.utils import (
    auto_close_stage_tasks,
    auto_complete_stale_tasks,
)

from cutting.models import CutPlan, CutPlanTask, SheetStock
from cutting.workspace_views import _workspace_task_filter


class CutStageBase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.group1 = Group.objects.create(name='1')
        cls.admin = User.objects.create_superuser('admin', password='testpass')
        cls.cut_worker = User.objects.create_user('cut_worker', password='testpass')
        cls.cut_worker.groups.add(cls.group1)
        WorkerProfile.objects.create(user=cls.cut_worker, stage='cut')

        cls.category = ProductCategory.objects.create(name='دسته')
        cls.product = Product.objects.create(category=cls.category, name='محصول', base_price=1000)
        cls.customer = Customer.objects.create(name='مشتری', phone='09120000000')
        cls.order = Order.objects.create(user=cls.admin, customer=cls.customer, number='R30-1')
        cls.order_item = OrderItem.objects.create(order=cls.order, product=cls.product, quantity=2)

        cls.material = Material.objects.create(name='MDF', thickness=Decimal('16'))
        cls.part = Part.objects.create(
            material=cls.material, name='قطعه', pname='محصول',
            length=Decimal('100'), width=Decimal('50'), routing_code='cnc',
        )

    def make_task(self, station, status='pending', step_order=1, part=False,
                  order_item=True, quantity=1):
        return ProductionTask.objects.create(
            order=self.order,
            order_item=self.order_item if order_item else None,
            part=self.part if part else None,
            station_name=station, step_order=step_order,
            quantity=quantity, status=status,
        )


class CutStageRuleTests(CutStageBase):
    """قانون r30 روی سطح سرویس: لاگ برش ملاک بستن تسک‌های برش همان آیتم."""

    def test_cut_log_closes_all_pending_cut_tasks(self):
        """لاگ برش + سه قطعهٔ معلق برش → هر سه بسته و تعدادشان کامل می‌شود."""
        t1 = self.make_task('cut', step_order=1, quantity=1)
        t2 = self.make_task('cut', status='waiting', step_order=2, quantity=2)
        t3 = self.make_task('cut', step_order=3, quantity=1)
        ProductionLog.objects.create(order_item=self.order_item, stage='cut', user=self.admin)

        closed = auto_close_stage_tasks(self.order_item.pk, 'cut')

        self.assertEqual(closed, 3)
        for task in (t1, t2, t3):
            task.refresh_from_db()
            self.assertEqual(task.status, 'done')
            self.assertEqual(task.completed_quantity, task.quantity)

    def test_without_cut_log_nothing_closes(self):
        """بدون لاگ برش، حتی با قطعهٔ معلق برش، چیزی بسته نمی‌شود."""
        task = self.make_task('cut', step_order=1)

        closed = auto_close_stage_tasks(self.order_item.pk, 'cut')

        self.assertEqual(closed, 0)
        task.refresh_from_db()
        self.assertEqual(task.status, 'pending')

    def test_cut_log_does_not_touch_other_stations_or_order_level_tasks(self):
        """لاگ برش فقط تسک‌های برش همان آیتم را می‌بندد؛ بقیه دست‌نخورده.

        استثنا: گام بعدی زنجیرهٔ همان قطعه (cnc در انتظار) با بسته‌شدن تسک برش
        باز می‌شود — همان جریان عادی انجام‌شدن؛ این رفتار مورد انتظار است.
        """
        pending_cut = self.make_task('cut', step_order=1)
        cnc = self.make_task('cnc', status='waiting', step_order=2)
        pvc = self.make_task('pvc', status='pending', step_order=3)
        dr = self.make_task('dr', status='pending', step_order=4)
        order_level_cut = self.make_task('cut', step_order=5, order_item=False)
        ProductionLog.objects.create(order_item=self.order_item, stage='cut', user=self.admin)

        closed = auto_close_stage_tasks(self.order_item.pk, 'cut')

        self.assertEqual(closed, 1)
        pending_cut.refresh_from_db()
        self.assertEqual(pending_cut.status, 'done')
        for task, expected in (
            (cnc, 'pending'),  # زنجیرهٔ همان قطعه با بسته‌شدن برش باز شد
            (pvc, 'pending'), (dr, 'pending'), (order_level_cut, 'pending'),
        ):
            task.refresh_from_db()
            self.assertEqual(task.status, expected)

    def test_closes_only_this_items_tasks(self):
        """تسک‌های برش آیتم‌های دیگرِ همان سفارش دست‌نخورده می‌مانند."""
        mine = self.make_task('cut', step_order=1)
        other_item = OrderItem.objects.create(order=self.order, product=self.product, quantity=1)
        other_task = ProductionTask.objects.create(
            order=self.order, order_item=other_item, part=self.part,
            station_name='cut', step_order=1, quantity=1, status='pending',
        )
        ProductionLog.objects.create(order_item=self.order_item, stage='cut', user=self.admin)

        auto_close_stage_tasks(self.order_item.pk, 'cut')

        mine.refresh_from_db(); other_task.refresh_from_db()
        self.assertEqual(mine.status, 'done')
        self.assertEqual(other_task.status, 'pending')

    def test_marks_scanned_by_without_overwriting(self):
        self.make_task('cut', step_order=1)
        already = self.make_task('cut', step_order=2)
        already.scanned_by = self.cut_worker
        already.save()
        ProductionLog.objects.create(order_item=self.order_item, stage='cut', user=self.admin)

        auto_close_stage_tasks(self.order_item.pk, 'cut', user=self.admin)

        fresh = ProductionTask.objects.get(order_item=self.order_item, station_name='cut', step_order=1)
        already.refresh_from_db()
        self.assertEqual(fresh.scanned_by, self.admin)
        self.assertEqual(already.scanned_by, self.cut_worker)

    def test_wrapper_is_idempotent(self):
        self.make_task('cut', step_order=1)
        self.make_task('cut', step_order=2)
        ProductionLog.objects.create(order_item=self.order_item, stage='cut', user=self.admin)

        first = auto_complete_stale_tasks(self.order_item.pk)
        second = auto_complete_stale_tasks(self.order_item.pk)

        self.assertEqual(first, 2)
        self.assertEqual(second, 0)


class WrapperWithCncTests(CutStageBase):
    """ترکیب قانون r22 و r30 در سرویس یک‌جا."""

    def test_cnc_completion_still_closes_all_stale_stations(self):
        """قانون r22 دست‌نخورده: لاگ CNC معلق‌های cut/cnc/pvc/prs را می‌بندد."""
        self.make_task('cnc', status='done', step_order=1)
        stale_cnc = self.make_task('cnc', status='pending', step_order=2)
        leftover_cut = self.make_task('cut', status='pending', step_order=0)
        pvc = self.make_task('pvc', status='pending', step_order=3)
        ProductionLog.objects.create(order_item=self.order_item, stage='cnc', user=self.admin)

        closed = auto_complete_stale_tasks(self.order_item.pk)

        self.assertEqual(closed, 3)
        for task in (stale_cnc, leftover_cut, pvc):
            task.refresh_from_db()
            self.assertEqual(task.status, 'done')

    def test_cut_log_alone_closes_only_cut(self):
        """فقط لاگ برش (CNC هنوز در جریان) → فقط برش بسته می‌شود."""
        self.make_task('cnc', status='waiting', step_order=2)
        cut = self.make_task('cut', status='pending', step_order=1)
        pvc = self.make_task('pvc', status='pending', step_order=3)
        ProductionLog.objects.create(order_item=self.order_item, stage='cut', user=self.admin)

        closed = auto_complete_stale_tasks(self.order_item.pk)

        self.assertEqual(closed, 1)
        cut.refresh_from_db()
        self.assertEqual(cut.status, 'done')
        pvc.refresh_from_db()
        self.assertEqual(pvc.status, 'pending')


class ScanFlowTests(CutStageBase):
    """ثبت مرحلهٔ برش با اسکن QR آیتم باید همهٔ قطعه‌های برش را ثبت کند."""

    def test_scan_qr_cut_stage_closes_all_piece_tasks(self):
        """سناریوی کاربر: لاگ برش ثبت می‌شد ولی فقط یک قطعه بسته می‌شد."""
        self.client.login(username='cut_worker', password='testpass')
        pieces = [
            self.make_task('cut', step_order=step, quantity=quantity)
            for step, quantity in ((1, 1), (2, 2), (3, 1))
        ]

        response = self.client.post(reverse('scan_qr', args=[self.order_item.pk]))

        self.assertRedirects(response, reverse('item_detail', args=[self.order_item.pk]))
        self.assertTrue(
            ProductionLog.objects.filter(order_item=self.order_item, stage='cut').exists()
        )
        for task in pieces:
            task.refresh_from_db()
            self.assertEqual(task.status, 'done')
            self.assertEqual(task.completed_quantity, task.quantity)

    def test_scan_qr_cut_stage_removes_order_from_planner_queue(self):
        """پس از ثبت مرحلهٔ برش، سفارش دیگر در صف برنامه‌ریزی برش نمی‌آید."""
        self.client.login(username='cut_worker', password='testpass')
        self.make_task('cut', step_order=1, quantity=3, part=True)
        self.make_task('cut', step_order=2, quantity=1, part=True)

        self.assertTrue(
            ProductionTask.objects.filter(_workspace_task_filter(), order=self.order).exists()
        )
        self.client.post(reverse('scan_qr', args=[self.order_item.pk]))
        self.assertFalse(
            ProductionTask.objects.filter(_workspace_task_filter(), order=self.order).exists()
        )

    def test_scan_qr_cut_stage_opens_cnc_successor(self):
        """بستن تسک برش، گام بعدی زنجیرهٔ همان قطعه (CNC) را باز می‌کند."""
        self.client.login(username='cut_worker', password='testpass')
        self.make_task('cut', status='done', step_order=1, part=True)
        second_cut = self.make_task('cut', status='pending', step_order=2, part=True)
        cnc = self.make_task('cnc', status='waiting', step_order=3, part=True)

        self.client.post(reverse('scan_qr', args=[self.order_item.pk]))

        second_cut.refresh_from_db(); cnc.refresh_from_db()
        self.assertEqual(second_cut.status, 'done')
        self.assertEqual(cnc.status, 'pending')

    def test_scan_qr_cut_stage_leaves_pvc_alone(self):
        self.client.login(username='cut_worker', password='testpass')
        self.make_task('cut', step_order=1)
        pvc = self.make_task('pvc', status='pending', step_order=2)

        self.client.post(reverse('scan_qr', args=[self.order_item.pk]))

        pvc.refresh_from_db()
        self.assertEqual(pvc.status, 'pending')

    def test_scan_part_list_self_heals_old_items(self):
        """آیتم قدیمیِ نیمه‌بسته (لاگ برش، قطعه‌های معلق) با باز شدن صفحهٔ اسکن اصلاح می‌شود."""
        self.make_task('cut', status='done', step_order=1)
        stale = self.make_task('cut', status='pending', step_order=2)
        ProductionLog.objects.create(order_item=self.order_item, stage='cut', user=self.admin)

        self.client.login(username='cut_worker', password='testpass')
        response = self.client.get(reverse('scan_part'))

        self.assertEqual(response.status_code, 200)
        stale.refresh_from_db()
        self.assertEqual(stale.status, 'done')
        self.assertNotIn(
            self.order_item.pk, [row['item'].pk for row in response.context['items_with_progress']]
        )


class PlannerQuantityGuardTests(TestCase):
    """r30 — تسک با تعداد غیرمنطقی نباید برنامهٔ برش را خراب کند."""

    def setUp(self):
        self.user = User.objects.create_superuser(username='r30-admin', email='r30@example.test', password='test-password')
        self.client.force_login(self.user)
        self.customer = Customer.objects.create(name='کارگاه آزمون r30')
        self.material = Material.objects.create(name='MDF r30', thickness=Decimal('16.0'))
        self.part = Part.objects.create(
            material=self.material, name='دیواره', length=Decimal('400.0'),
            width=Decimal('300.0'), pname='کمد', routing_code='cut',
        )
        self.order = Order.objects.create(customer=self.customer, status='planned')
        SheetStock.objects.create(
            material=self.material, width=Decimal('1830.0'), height=Decimal('3660.0'),
            quantity=5, created_by=self.user,
        )

    def _post_plan(self):
        return self.client.post(
            reverse('cutting:planner'),
            {'action': 'plan', 'order_ids': [self.order.pk], 'kerf': '4.0'},
            follow=True,
        )

    def test_only_absurd_task_is_rejected_with_clear_message(self):
        """مثل تسک ۱۸۱ دیتابیس تستی: quantity=2147483647 → پیام روشن، بدون برنامه."""
        ProductionTask.objects.create(
            order=self.order, part=self.part, station_name='cut',
            step_order=1, quantity=2147483647, status='pending',
        )

        response = self._post_plan()

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'غیرمنطقی')
        self.assertEqual(CutPlan.objects.count(), 0)

    def test_mixed_plan_keeps_valid_task_and_records_issue(self):
        """سفارش مختلط: قطعهٔ سالم برنامه‌ریزی می‌شود، قطعهٔ خراب با پیام کنار می‌رود."""
        ProductionTask.objects.create(
            order=self.order, part=self.part, station_name='cut',
            step_order=1, quantity=2, status='pending',
        )
        bad_part = Part.objects.create(
            material=self.material, name='خراب', pname='کمد',
            length=Decimal('200'), width=Decimal('100'), routing_code='cut',
        )
        bad_task = ProductionTask.objects.create(
            order=self.order, part=bad_part, station_name='cut',
            step_order=2, quantity=2147483647, status='pending',
        )

        response = self._post_plan()

        self.assertEqual(response.status_code, 200)
        plan = CutPlan.objects.latest('pk')
        plan_tasks = list(CutPlanTask.objects.filter(plan=plan))
        self.assertEqual(len(plan_tasks), 1)
        self.assertEqual(plan_tasks[0].task_id, bad_task.order.tasks.get(quantity=2).pk)
        from cnc_resizer.models import CncPlanningIssue
        self.assertTrue(CncPlanningIssue.objects.filter(task=bad_task, details__stage='quantity').exists())


class BackfillOrderItemTests(TestCase):
    """r30 — بک‌فیل order_item با دو جایگزین جدید (تک‌آیتمی و BOM)."""

    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_superuser('bf-admin', password='testpass')
        cls.category = ProductCategory.objects.create(name='دسته bf')
        cls.customer = Customer.objects.create(name='مشتری bf', phone='09120000000')
        cls.material = Material.objects.create(name='MDF bf', thickness=Decimal('16'))

    def _make_product(self, name):
        product = Product.objects.create(category=self.category, name=name, base_price=1000)
        part = Part.objects.create(
            material=self.material, name=f'قطعه {name}', pname=name,
            length=Decimal('100'), width=Decimal('50'), routing_code='cut',
        )
        ProductBOM.objects.create(product=product, part=part, quantity=1)
        return product, part

    def _make_order(self, *products, number='BF'):
        order = Order.objects.create(user=self.admin, customer=self.customer, number=number)
        items = []
        for product in products:
            items.append(OrderItem.objects.create(order=order, product=product, quantity=1))
        return order, items

    def _make_task(self, order, part, f3=''):
        if f3:
            part = Part.objects.create(
                material=self.material, name=part.name, pname=part.pname,
                length=part.length, width=part.width, routing_code='cut', f3=f3,
            )
        return ProductionTask.objects.create(
            order=order, part=part, station_name='cut',
            step_order=1, quantity=1, status='pending',
        )

    def test_barcode_rule_still_works(self):
        p1, part1 = self._make_product('محصول الف')
        order, items = self._make_order(p1, number='BF-1')
        task = self._make_task(order, part1, f3=f"abc.item{items[0].id}")

        call_command('backfill_order_item_on_tasks', verbosity=0)

        task.refresh_from_db()
        self.assertEqual(task.order_item_id, items[0].id)

    def test_single_item_order_fallback(self):
        p1, part1 = self._make_product('محصول ب')
        order, items = self._make_order(p1, number='BF-2')
        task = self._make_task(order, part1)  # بدون پسوند بارکد

        call_command('backfill_order_item_on_tasks', verbosity=0)

        task.refresh_from_db()
        self.assertEqual(task.order_item_id, items[0].id)

    def test_bom_rule_maps_part_to_right_item_in_multi_item_order(self):
        p1, part1 = self._make_product('محصول پ')
        p2, part2 = self._make_product('محصول ت')
        order, items = self._make_order(p1, p2, number='BF-3')
        task = self._make_task(order, part1)

        call_command('backfill_order_item_on_tasks', verbosity=0)

        task.refresh_from_db()
        self.assertEqual(task.order_item_id, items[0].id)

    def test_ambiguous_case_is_skipped(self):
        """دو آیتم از یک محصول → قطعهٔ مشترک قابل تشخیص نیست و دست‌نخورده می‌ماند."""
        p1, part1 = self._make_product('محصول ث')
        order, items = self._make_order(p1, p1, number='BF-4')
        task = self._make_task(order, part1)

        call_command('backfill_order_item_on_tasks', verbosity=0)

        task.refresh_from_db()
        self.assertIsNone(task.order_item)


class CompleteStaleCutPartsCommandTests(CutStageBase):
    """کامند یک‌بارهٔ پاک‌سازی دادهٔ قدیمی r30."""

    def test_command_closes_stale_items_and_is_idempotent(self):
        self.make_task('cut', status='done', step_order=1)
        stale1 = self.make_task('cut', status='pending', step_order=2)
        stale2 = self.make_task('cut', status='waiting', step_order=3)
        ProductionLog.objects.create(order_item=self.order_item, stage='cut', user=self.admin)
        # آیتم سالمِ در جریان: نباید دست بخورد
        other_item = OrderItem.objects.create(order=self.order, product=self.product, quantity=1)
        healthy = ProductionTask.objects.create(
            order=self.order, order_item=other_item, part=self.part,
            station_name='cut', step_order=1, quantity=1, status='pending',
        )

        call_command('complete_stale_cut_parts', verbosity=0)

        for task in (stale1, stale2):
            task.refresh_from_db()
            self.assertEqual(task.status, 'done')
        healthy.refresh_from_db()
        self.assertEqual(healthy.status, 'pending')

        call_command('complete_stale_cut_parts', verbosity=0)
        healthy.refresh_from_db()
        self.assertEqual(healthy.status, 'pending')
