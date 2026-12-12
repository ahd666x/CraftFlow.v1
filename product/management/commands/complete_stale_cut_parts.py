"""r30 — بستن تسک‌های برش معلق آیتم‌هایی که لاگ مرحلهٔ برش‌شان ثبت شده است.

پس‌زمینه: ثبت مرحلهٔ برش با اسکن QR آیتم (scan_qr) قبلاً فقط «یک» تسک معلق را
می‌بست؛ بقیهٔ قطعه‌های همان آیتم «آماده انجام» می‌ماندند — صفحهٔ سفارش مرحلهٔ
برش را انجام‌شده نشان می‌داد (از روی ProductionLog) ولی تسک‌های قطعه‌ها معلق
بودند و سفارش در برنامه‌ریزی برش دوباره ظاهر می‌شد (خطر برش دوبارهٔ همان
قطعه‌ها). این کامند دادهٔ قدیمی را اصلاح می‌کند:

    اگر لاگ ProductionLog با stage='cut' برای آیتمی ثبت شده باشد، همهٔ
    تسک‌های معلق برش همان آیتم «انجام‌شده» می‌شوند (همان مسیر عادی انجام‌شدن:
    رویداد تولید، باز شدن گام بعدی زنجیره و به‌روزرسانی وضعیت سفارش).

کامند idempotent است؛ اجرای مکرر آن بی‌ضرر است. پس از استقرار یک بار اجرا شود:

    python manage.py complete_stale_cut_parts

از این پس مدارِ عادی (ثبت مرحلهٔ برش با اسکن QR و باز شدن صفحهٔ اسکن) خودش این
بستن‌ها را انجام می‌دهد و نیازی به اجرای دوره‌ای نیست. اگر آیتم‌های قدیمیِ
دارای لاگ CNC هم باقی مانده‌اند، کامند r22 (complete_stale_cnc_parts) را هم
می‌توان اجرا کرد؛ قانون هر دو در سرویس auto_complete_stale_tasks یک‌جا هم هست.
"""
from django.core.management.base import BaseCommand

from product.models import ProductionLog, ProductionTask


class Command(BaseCommand):
    help = 'بستن تسک‌های برش معلق آیتم‌هایی که لاگ مرحلهٔ برش‌شان ثبت شده است'

    def handle(self, *args, **options):
        from product.utils import auto_close_stage_tasks

        # آیتم‌هایی که لاگ برش دارند و در ایستگاه برش تسکِ انجام‌نشده دارند
        candidate_ids = list(
            ProductionTask.objects.filter(
                station_name='cut',
                order_item__in=ProductionLog.objects.filter(stage='cut').values('order_item_id'),
            )
            .exclude(status='done')
            .values_list('order_item_id', flat=True)
            .distinct()
        )

        self.stdout.write(f'آیتم‌های کاندید: {len(candidate_ids)}')

        items_closed = 0
        tasks_closed = 0
        for order_item_id in candidate_ids:
            closed = auto_close_stage_tasks(order_item_id, 'cut')
            if closed:
                items_closed += 1
                tasks_closed += closed

        self.stdout.write(self.style.SUCCESS(
            f'تمام شد — {items_closed} آیتم اصلاح شد و {tasks_closed} تسک برش معلق بسته شد.'
        ))
