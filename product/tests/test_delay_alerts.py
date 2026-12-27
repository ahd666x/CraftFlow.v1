"""هشدار تاخیر ایستگاه‌ها — سوییپ، اعلان، پرسشنامه و دسترسی سوپریوزر.

پوشش:
  - سوییپ: آیتم بیش از حد مجاز در ایستگاه → هشدار + اعلان به کارگر ایستگاه و سوپریوزر
  - بدون هشدار تکراری؛ مراحل پایین حد؛ ایستگاه «ارسال شده»؛ سفارش‌های قفل
  - پاسخ کارگر ایستگاه → ثبت پاسخ + اعلان به سوپریوزر
  - پاسخ سوپریوزر به‌جای ایستگاه → on_behalf + اعلان به کارگران ایستگاه
  - دسترسی: صفحات اسکن و پروفایل کارگران برای سوپریوزر
  - حد روزها از ادمین خوانده می‌شود
"""
import jdatetime
from django.test import TestCase
from django.contrib.auth.models import User, Group
from django.urls import reverse

from product.delay_alerts import run_delay_sweep
from product.models import (
    Product, ProductCategory, Order, OrderItem, Customer, WorkerProfile,
    ProductionLog, DelaySettings, DelayQuestion, DelayAlert, DelayAnswer,
    Notification,
)


class DelaySweepBase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_superuser('mx_admin', password='testpass')
        cls.group1 = Group.objects.get_or_create(name='1')[0]
        cls.cut_worker = User.objects.create_user('cut_worker', password='testpass')
        cls.cut_worker.groups.add(cls.group1)
        WorkerProfile.objects.create(user=cls.cut_worker, stage='cut')
        cls.other_worker = User.objects.create_user('paint_worker', password='testpass')
        cls.other_worker.groups.add(cls.group1)
        WorkerProfile.objects.create(user=cls.other_worker, stage='paint')

        cls.category = ProductCategory.objects.create(name='دسته')
        cls.product = Product.objects.create(category=cls.category, name='محصول', base_price=1000)
        cls.customer = Customer.objects.create(name='مشتری', phone='09120000000')

    def _order(self, number='DL-1', status='producing'):
        order = Order.objects.create(user=self.admin, customer=self.customer,
                                     number=number, status=status)
        item = OrderItem.objects.create(order=order, product=self.product, quantity=1)
        return order, item

    def _old_log(self, item, stage='cut', days_ago=5):
        log = ProductionLog.objects.create(order_item=item, stage=stage)
        ProductionLog.objects.filter(pk=log.pk).update(
            created_at=jdatetime.date.today() - jdatetime.timedelta(days=days_ago))
        return log


class DelaySweepTests(DelaySweepBase):
    def test_old_item_creates_alert_and_notifications(self):
        """آیتم ۵ روز در برش → هشدار + اعلان به کارگر برش و سوپریوزر؛ نه کارگر نقاشی"""
        _, item = self._order()
        self._old_log(item, stage='cut', days_ago=5)
        alerts = run_delay_sweep()
        self.assertEqual(len(alerts), 1)
        alert = alerts[0]
        self.assertEqual(alert.stage, 'cut')
        self.assertEqual(alert.order_item, item)
        self.assertEqual(alert.days_in_stage, 5)

        recip = set(Notification.objects.values_list('recipient__username', flat=True))
        self.assertIn('cut_worker', recip)
        self.assertIn('mx_admin', recip)
        self.assertNotIn('paint_worker', recip)
        # اعلان کارگر از نوع هشدار است
        self.assertTrue(Notification.objects.filter(
            recipient=self.cut_worker, kind='delay_warning', delay_alert=alert).exists())

    def test_no_duplicate_alert_on_second_sweep(self):
        _, item = self._order()
        self._old_log(item, stage='cut', days_ago=6)
        run_delay_sweep()
        alerts2 = run_delay_sweep()
        self.assertEqual(len(alerts2), 0)
        self.assertEqual(DelayAlert.objects.count(), 1)
        # اعلان هم تکراری نمی‌شود
        self.assertEqual(Notification.objects.count(), 2)  # کارگر برش + سوپریوزر

    def test_fresh_item_no_alert(self):
        _, item = self._order()
        self._old_log(item, stage='cut', days_ago=1)
        alerts = run_delay_sweep()
        self.assertEqual(len(alerts), 0)

    def test_shipping_stage_excluded(self):
        _, item = self._order()
        self._old_log(item, stage='shipping', days_ago=10)
        self.assertEqual(run_delay_sweep(), [])

    def test_locked_and_completed_orders_excluded(self):
        for status in ('paid', 'shipped', 'delivered', 'cancelled', 'completed'):
            _, item = self._order(number=f'DL-{status}', status=status)
            self._old_log(item, stage='cut', days_ago=9)
        self.assertEqual(run_delay_sweep(), [])

    def test_threshold_from_admin_settings(self):
        """حد روزها از تنظیمات ادمین خوانده می‌شود — ۱۰ روز به‌جای ۳"""
        _, item = self._order()
        self._old_log(item, stage='cut', days_ago=5)
        settings = DelaySettings.get_settings()
        settings.threshold_days = 10
        settings.save()
        self.assertEqual(run_delay_sweep(), [])
        # ولی ۱۲ روز هشدار می‌گیرد
        _, item2 = self._order(number='DL-12')
        self._old_log(item2, stage='cnc', days_ago=12)
        alerts = run_delay_sweep()
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0].stage, 'cnc')

    def test_disabled_settings_no_alert(self):
        _, item = self._order()
        self._old_log(item, stage='cut', days_ago=5)
        settings = DelaySettings.get_settings()
        settings.enabled = False
        settings.save()
        self.assertEqual(run_delay_sweep(), [])


class DelayAnswerTests(DelaySweepBase):
    def setUp(self):
        super().setUp()
        self.question = DelayQuestion.objects.create(
            text='دلیل تاخیر چیست؟',
            options_text='کمبود مواد\nخرابی دستگاه\nغیبت کارگر',
        )
        _, self.item = self._order()
        self._old_log(self.item, stage='cut', days_ago=5)
        run_delay_sweep()
        self.alert = DelayAlert.objects.get(order_item=self.item, stage='cut')

    def test_worker_of_stage_answers(self):
        self.client.login(username='cut_worker', password='testpass')
        r = self.client.post(reverse('delay_alert_answer', args=[self.alert.id]), {
            f'question_{self.question.id}': 'خرابی دستگاه',
            f'note_{self.question.id}': 'تا تعمیر نشود ادامه ندارد',
        })
        self.assertEqual(r.status_code, 302)
        self.alert.refresh_from_db()
        self.assertTrue(self.alert.is_resolved)
        ans = DelayAnswer.objects.get(alert=self.alert, question=self.question)
        self.assertEqual(ans.selected_option, 'خرابی دستگاه')
        self.assertEqual(ans.answered_by, self.cut_worker)
        self.assertFalse(ans.on_behalf)
        # پاسخ به سوپریوزر رسید، نه به خود کارگر پاسخ‌دهنده
        notif = Notification.objects.filter(kind='delay_answer')
        self.assertEqual(notif.count(), 1)
        self.assertEqual(notif.first().recipient, self.admin)
        self.assertIn('خرابی دستگاه', notif.first().message)

    def test_superuser_answers_on_behalf(self):
        """سوپریوزر به‌جای ایستگاه پاسخ می‌دهد → on_behalf + اعلان به کارگر ایستگاه"""
        self.client.login(username='mx_admin', password='testpass')
        r = self.client.post(reverse('delay_alert_answer', args=[self.alert.id]), {
            f'question_{self.question.id}': 'کمبود مواد',
        })
        self.assertEqual(r.status_code, 302)
        self.alert.refresh_from_db()
        self.assertTrue(self.alert.is_resolved)
        ans = DelayAnswer.objects.get(alert=self.alert)
        self.assertEqual(ans.answered_by, self.admin)
        self.assertTrue(ans.on_behalf)
        recip = set(Notification.objects.filter(kind='delay_answer')
                    .values_list('recipient__username', flat=True))
        self.assertIn('cut_worker', recip)
        self.assertNotIn('mx_admin', recip)  # پاسخ‌دهنده خودش اعلان نمی‌گیرد

    def test_other_station_worker_forbidden(self):
        self.client.login(username='paint_worker', password='testpass')
        r = self.client.post(reverse('delay_alert_answer', args=[self.alert.id]), {
            f'question_{self.question.id}': 'کمبود مواد',
        })
        self.assertEqual(r.status_code, 403)
        self.assertFalse(DelayAnswer.objects.exists())

    def test_invalid_option_ignored(self):
        self.client.login(username='cut_worker', password='testpass')
        r = self.client.post(reverse('delay_alert_answer', args=[self.alert.id]), {
            f'question_{self.question.id}': 'گزینهٔ ساختگی',
        })
        self.assertEqual(r.status_code, 302)
        self.assertFalse(DelayAnswer.objects.exists())
        self.alert.refresh_from_db()
        self.assertFalse(self.alert.is_resolved)

    def test_delay_alerts_page_scope(self):
        """کارگر فقط ایستگاه خودش را می‌بیند؛ سوپریوزر همه"""
        other_user = User.objects.create_user('dr_worker', password='testpass')
        other_user.groups.add(self.group1)
        WorkerProfile.objects.create(user=other_user, stage='dr')

        self.client.login(username='cut_worker', password='testpass')
        r = self.client.get(reverse('delay_alerts'))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'خرابی')  # فرم پرسشنامه برای کارگر ایستگاه

        self.client.login(username='dr_worker', password='testpass')
        r = self.client.get(reverse('delay_alerts'))
        self.assertNotContains(r, 'دلیل تاخیر چیست؟')

        self.client.login(username='mx_admin', password='testpass')
        r = self.client.get(reverse('delay_alerts'))
        self.assertContains(r, 'دلیل تاخیر چیست؟')


class SuperuserAccessTests(DelaySweepBase):
    def test_scan_part_without_profile(self):
        """سوپریوزر بدون پروفایل کاری صفحهٔ اسکن هر ایستگاه را می‌بیند"""
        self.client.login(username='mx_admin', password='testpass')
        r = self.client.get(reverse('scan_part'))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'برش')  # ایستگاه پیش‌فرض اولین ایستگاه است

        r = self.client.get(reverse('scan_part') + '?stage=paint')
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'نقاشی')

    def test_scan_item_tasks_ajax_without_profile(self):
        _, item = self._order()
        self.client.login(username='mx_admin', password='testpass')
        r = self.client.get(reverse('scan_item_tasks_ajax', args=[item.id]))
        self.assertEqual(r.status_code, 200)
        data = r.json()
        self.assertTrue(data['success'])

    def test_scan_qr_requires_stage_for_superuser(self):
        _, item = self._order()
        self.client.login(username='mx_admin', password='testpass')
        # بدون ایستگاه → رد به جزئیات آیتم
        r = self.client.get(reverse('scan_qr', args=[item.id]))
        self.assertEqual(r.status_code, 302)
        self.assertEqual(ProductionLog.objects.count(), 0)
        # با ایستگاه → ثبت می‌شود
        r = self.client.get(reverse('scan_qr', args=[item.id]) + '?stage=cnc')
        self.assertEqual(r.status_code, 302)
        self.assertTrue(ProductionLog.objects.filter(order_item=item, stage='cnc').exists())

    def test_worker_profiles_page(self):
        self.client.login(username='mx_admin', password='testpass')
        r = self.client.get(reverse('worker_profiles'))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'cut_worker')

        # کارگر اجازه ندارد
        self.client.login(username='cut_worker', password='testpass')
        r = self.client.get(reverse('worker_profiles'))
        self.assertEqual(r.status_code, 302)

    def test_notifications_page_marks_read(self):
        _, item = self._order()
        self._old_log(item, stage='cut', days_ago=5)
        run_delay_sweep()
        self.assertTrue(Notification.objects.filter(
            recipient=self.admin, is_read=False).exists())
        self.client.login(username='mx_admin', password='testpass')
        r = self.client.get(reverse('notifications'))
        self.assertEqual(r.status_code, 200)
        self.assertFalse(Notification.objects.filter(
            recipient=self.admin, is_read=False).exists())


class DashboardSweepTests(DelaySweepBase):
    def test_dashboard_runs_sweep(self):
        """باز کردن داشبورد هم هشدار می‌سازد (بدون نیاز به cron)"""
        _, item = self._order()
        self._old_log(item, stage='cut', days_ago=5)
        self.client.login(username='mx_admin', password='testpass')
        r = self.client.get(reverse('dashboard'))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(DelayAlert.objects.count(), 1)
