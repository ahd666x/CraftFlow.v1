"""r22 — تکمیل خودکار پارت‌های آیتم پس از اتمام مرحلهٔ CNC.

پس‌زمینه: واحدهایی مثل پرس (prs) و نوارکاری (pvc) اسکن نمی‌زنند؛ پارت‌های آیتم
در این ایستگاه‌ها (و حتی پارت‌های جاماندهٔ خود CNC) معلق می‌مانند و آیتم برای
همیشه در لیست «آماده انجام» صفحهٔ اسکن (/scan/part/) نمایش داده می‌شود.

قانون جدید: وقتی مرحلهٔ CNC آیتم تمام شده باشد (همهٔ تسک‌های CNC انجام شده، یا
لاگ ProductionLog با stage='cnc' ثبت شده)، تسک‌های معلق همان آیتم در
AUTO_COMPLETE_STATIONS (cut/cnc/pvc/prs) بسته می‌شوند؛ dr/mon/vacum و
نقاشی/بسته‌بندی دست‌نخورده می‌مانند و تسک‌های سطح سفارش (بدون order_item)
هم خارج از قانون‌اند.
"""
from decimal import Decimal

from django.contrib.auth.models import Group, User
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from product.models import (
    Customer, Material, Order, OrderItem, Part, ProductionLog,
    ProductionTask, Product, ProductCategory, WorkerProfile,
)
from product.utils import (
    AUTO_COMPLETE_STATIONS,
    auto_complete_item_after_cnc,
    cnc_stage_complete,
)


class AutoCompleteAfterCncBase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.group1 = Group.objects.create(name='1')
        cls.admin = User.objects.create_superuser('admin', password='testpass')
        cls.cnc_worker = User.objects.create_user('cnc_worker', password='testpass')
        cls.cnc_worker.groups.add(cls.group1)
        WorkerProfile.objects.create(user=cls.cnc_worker, stage='cnc')
        cls.pvc_worker = User.objects.create_user('pvc_worker', password='testpass')
        cls.pvc_worker.groups.add(cls.group1)
        WorkerProfile.objects.create(user=cls.pvc_worker, stage='pvc')

        cls.category = ProductCategory.objects.create(name='دسته')
        cls.product = Product.objects.create(category=cls.category, name='محصول', base_price=1000)
        cls.customer = Customer.objects.create(name='مشتری', phone='09120000000')
        cls.order = Order.objects.create(user=cls.admin, customer=cls.customer, number='R22-1')
        cls.order_item = OrderItem.objects.create(order=cls.order, product=cls.product, quantity=2)

        cls.material = Material.objects.create(name='MDF', thickness=Decimal('16'))
        cls.part = Part.objects.create(
            material=cls.material, name='قطعه', pname='محصول',
            length=Decimal('100'), width=Decimal('50'), routing_code='cnc',
        )

    def make_task(self, station, status='pending', step_order=1, part=False, order_item=True):
        return ProductionTask.objects.create(
            order=self.order,
            order_item=self.order_item if order_item else None,
            part=self.part if part else None,
            station_name=station, step_order=step_order,
            quantity=1, status=status,
        )


class UtilRuleTests(AutoCompleteAfterCncBase):
    """تست مستقیم قانون تکمیل خودکار روی سطح سرویس."""

    def test_closes_stale_tasks_when_all_cnc_tasks_done(self):
        """همهٔ تسک‌های CNC انجام شده → پارت‌های معلق cut/pvc/prs بسته می‌شوند."""
        self.make_task('cnc', status='done', step_order=1)
        self.make_task('cnc', status='done', step_order=2)
        pvc = self.make_task('pvc', status='pending', step_order=3)
        prs = self.make_task('prs', status='waiting', step_order=4)

        closed = auto_complete_item_after_cnc(self.order_item.pk)

        self.assertEqual(closed, 2)
        pvc.refresh_from_db(); prs.refresh_from_db()
        self.assertEqual(pvc.status, 'done')
        self.assertEqual(prs.status, 'done')

    def test_closes_stale_cnc_tasks_when_stage_registered_via_log(self):
        """لاگ CNC ثبت شده اما یک پارت در CNC اسکن نشده → همان پارت هم بسته می‌شود."""
        self.make_task('cnc', status='done', step_order=1)
        stale_cnc = self.make_task('cnc', status='pending', step_order=2)
        pvc = self.make_task('pvc', status='pending', step_order=3)
        ProductionLog.objects.create(order_item=self.order_item, stage='cnc', user=self.admin)

        self.assertTrue(cnc_stage_complete(self.order_item.pk))
        closed = auto_complete_item_after_cnc(self.order_item.pk)

        self.assertEqual(closed, 2)
        stale_cnc.refresh_from_db(); pvc.refresh_from_db()
        self.assertEqual(stale_cnc.status, 'done')
        self.assertEqual(pvc.status, 'done')

    def test_waiting_cnc_task_unlocked_by_log_gets_closed(self):
        """تسک CNC در قفل «در انتظار مرحله قبل» مانده ولی مرحله ثبت شده → بسته می‌شود."""
        waiting_cnc = self.make_task('cnc', status='waiting', step_order=2)
        ProductionLog.objects.create(order_item=self.order_item, stage='cnc', user=self.admin)

        closed = auto_complete_item_after_cnc(self.order_item.pk)

        self.assertEqual(closed, 1)
        waiting_cnc.refresh_from_db()
        self.assertEqual(waiting_cnc.status, 'done')

    def test_skips_when_cnc_not_complete(self):
        """تسک CNC هنوز pending است و لاگی هم نیست → هیچ چیزی بسته نمی‌شود."""
        self.make_task('cnc', status='pending', step_order=1)
        pvc = self.make_task('pvc', status='pending', step_order=3)

        closed = auto_complete_item_after_cnc(self.order_item.pk)

        self.assertEqual(closed, 0)
        pvc.refresh_from_db()
        self.assertEqual(pvc.status, 'pending')

    def test_skips_item_without_cnc_tasks_and_without_log(self):
        """آیتم بدون تسک CNC و بدون لاگ → False و دست‌نخورده."""
        pvc = self.make_task('pvc', status='pending', step_order=1)

        self.assertFalse(cnc_stage_complete(self.order_item.pk))
        self.assertEqual(auto_complete_item_after_cnc(self.order_item.pk), 0)
        pvc.refresh_from_db()
        self.assertEqual(pvc.status, 'pending')

    def test_never_touches_dr_mon_vacum_paint_or_order_level_tasks(self):
        """dr/mon/vacum نقاشی و تسک‌های سطح سفارش نباید بسته شوند."""
        self.make_task('cnc', status='done', step_order=1)
        self.make_task('cnc', status='done', step_order=2)
        dr = self.make_task('dr', status='pending', step_order=3)
        mon = self.make_task('mon', status='pending', step_order=4)
        vacum = self.make_task('vacum', status='waiting', step_order=5)
        paint = self.make_task('paint', status='pending', step_order=6)
        order_level_pvc = self.make_task('pvc', status='pending', step_order=7, order_item=False)

        closed = auto_complete_item_after_cnc(self.order_item.pk)

        self.assertEqual(closed, 0)
        for task, expected in (
            (dr, 'pending'), (mon, 'pending'), (vacum, 'waiting'),
            (paint, 'pending'), (order_level_pvc, 'pending'),
        ):
            task.refresh_from_db()
            self.assertEqual(task.status, expected)

    def test_marks_scanned_by_without_overwriting(self):
        """scanned_by خالی با کاربر مبدع پر می‌شود؛ مقدار قبلی دست‌نخورده می‌ماند."""
        self.make_task('cnc', status='done', step_order=1)
        fresh = self.make_task('pvc', status='pending', step_order=2)
        already = self.make_task('prs', status='pending', step_order=3)
        already.scanned_by = self.cnc_worker
        already.save()

        auto_complete_item_after_cnc(self.order_item.pk, user=self.admin)

        fresh.refresh_from_db(); already.refresh_from_db()
        self.assertEqual(fresh.scanned_by, self.admin)
        self.assertEqual(already.scanned_by, self.cnc_worker)


class ScanFlowTests(AutoCompleteAfterCncBase):
    """تست اتصال قانون به مسیرهای اسکن."""

    def test_scan_qr_registering_cnc_stage_closes_stale_parts(self):
        """ثبت مرحلهٔ CNC با اسکن QR آیتم → پارت معلق pvc همان آیتم بسته می‌شود."""
        self.client.login(username='cnc_worker', password='testpass')
        stale_cnc = self.make_task('cnc', status='pending', step_order=1)
        pvc = self.make_task('pvc', status='pending', step_order=2)

        response = self.client.post(reverse('scan_qr', args=[self.order_item.pk]))

        self.assertRedirects(response, reverse('item_detail', args=[self.order_item.pk]))
        self.assertTrue(
            ProductionLog.objects.filter(order_item=self.order_item, stage='cnc').exists()
        )
        stale_cnc.refresh_from_db(); pvc.refresh_from_db()
        self.assertEqual(stale_cnc.status, 'done')
        self.assertEqual(pvc.status, 'done')

    def test_scan_part_list_self_heals_old_items(self):
        """باز کردن /scan/part/ توسط کاربر pvc → پارت معلق آیتمِ تمام‌شده بسته و از لیست خارج می‌شود."""
        # آیتم قدیمی: مرحلهٔ CNC ثبت شده اما pvc معلق مانده
        self.make_task('cnc', status='done', step_order=1)
        self.make_task('cnc', status='pending', step_order=2)  # پارت اسکن‌نشدهٔ CNC
        self.make_task('pvc', status='pending', step_order=3)
        ProductionLog.objects.create(order_item=self.order_item, stage='cnc', user=self.admin)

        self.client.login(username='pvc_worker', password='testpass')
        response = self.client.get(reverse('scan_part'))

        self.assertEqual(response.status_code, 200)
        # همهٔ تسک‌های هدف بسته شده‌اند
        remaining = ProductionTask.objects.filter(
            order_item=self.order_item, station_name__in=AUTO_COMPLETE_STATIONS
        ).exclude(status='done')
        self.assertEqual(remaining.count(), 0)
        # آیتم دیگر در لیست «آماده انجام» نیست
        self.assertNotIn(self.order_item.pk, [row['item'].pk for row in response.context['items_with_progress']])

    def test_scan_part_list_leaves_running_items_alone(self):
        """آیتم در جریان عادی (CNC کامل نشده) → لیست دست‌نخورده می‌ماند."""
        self.make_task('cnc', status='pending', step_order=1)
        self.make_task('pvc', status='pending', step_order=2)

        self.client.login(username='pvc_worker', password='testpass')
        self.client.get(reverse('scan_part'))

        pvc = ProductionTask.objects.get(
            order_item=self.order_item, station_name='pvc')
        self.assertEqual(pvc.status, 'pending')
        self.assertTrue(ProductionLog.objects.filter(order_item=self.order_item).count() == 0)

    def test_mark_task_done_last_cnc_task_closes_stale_parts(self):
        """دکمهٔ «انجام شد» روی آخرین تسک CNC → پارت‌های معلق آیتم بسته می‌شوند."""
        self.client.login(username='cnc_worker', password='testpass')
        last_cnc = self.make_task('cnc', status='pending', step_order=2, part=True)
        self.make_task('cnc', status='done', step_order=1)
        pvc = self.make_task('pvc', status='pending', step_order=3)

        response = self.client.post(reverse('mark_task_done', args=[last_cnc.pk]))

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()['success'])
        pvc.refresh_from_db()
        self.assertEqual(pvc.status, 'done')

    def test_scan_part_cnc_last_scan_closes_stale_parts(self):
        """اسکن بارکد آخرین پارت CNC → پارت‌های معلق همان آیتم بسته می‌شوند."""
        self.client.login(username='cnc_worker', password='testpass')
        self.part.f3 = 'R22BAR'
        self.part.save()
        done_cnc = self.make_task('cnc', status='done', step_order=1, part=True)
        done_cnc.completed_quantity = 1
        done_cnc.save()
        last_cnc = self.make_task('cnc', status='pending', step_order=2, part=True)
        last_cnc.completed_quantity = last_cnc.quantity - 1  # با این اسکن تمام می‌شود
        last_cnc.save()
        pvc = self.make_task('pvc', status='pending', step_order=3)

        response = self.client.post(
            reverse('scan_part_cnc'),
            {'barcode': 'R22BAR'},
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()['success'])
        pvc.refresh_from_db()
        self.assertEqual(pvc.status, 'done')


class ManagementCommandTests(AutoCompleteAfterCncBase):
    """کامند یک‌بارهٔ پاک‌سازی آیتم‌های قدیمی."""

    def test_command_closes_stale_items_and_is_idempotent(self):
        # آیتم قدیمی معلق: لاگ CNC هست، pvc و prs و یک پارت CNC جامانده
        self.make_task('cnc', status='done', step_order=1)
        self.make_task('cnc', status='pending', step_order=2)
        self.make_task('pvc', status='pending', step_order=3)
        self.make_task('prs', status='waiting', step_order=4)
        ProductionLog.objects.create(order_item=self.order_item, stage='cnc', user=self.admin)
        # آیتم سالم در جریان: نباید دست بخورد
        other_item = OrderItem.objects.create(order=self.order, product=self.product, quantity=1)
        ProductionTask.objects.create(
            order=self.order, order_item=other_item, part=self.part,
            station_name='pvc', step_order=1, quantity=1, status='pending',
        )

        call_command('complete_stale_cnc_parts', verbosity=0)

        remaining = ProductionTask.objects.filter(
            order_item=self.order_item, station_name__in=AUTO_COMPLETE_STATIONS
        ).exclude(status='done')
        self.assertEqual(remaining.count(), 0)
        # آیتم سالم دست‌نخورده
        other = ProductionTask.objects.get(order_item=other_item, station_name='pvc')
        self.assertEqual(other.status, 'pending')

        # اجرای دوباره: بدون تغییر (idempotent)
        call_command('complete_stale_cnc_parts', verbosity=0)
        remaining2 = ProductionTask.objects.filter(
            order_item=self.order_item, station_name__in=AUTO_COMPLETE_STATIONS
        ).exclude(status='done')
        self.assertEqual(remaining2.count(), 0)
        self.assertEqual(other.status, 'pending')
