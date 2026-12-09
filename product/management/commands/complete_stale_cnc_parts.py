"""
r22 — بستن تسک‌های معلق آیتم‌هایی که مرحلهٔ CNC آن‌ها تمام شده است.

پس‌زمینه: واحدهایی مثل پرس (prs) و نوارکاری (pvc) اسکن نمی‌زنند؛ در نتیجه
پارت‌های آیتم‌های قدیمی در این ایستگاه‌ها (و حتی خود CNC) «آماده انجام /
در انتظار» مانده‌اند و آیتم هنوز در لیست «آماده انجام» صفحهٔ اسکن (/scan/part/)
نمایش داده می‌شود، در حالی که مرحلهٔ CNC آن آیتم ثبت/تمام شده است.

این کامند قانون جدید را روی کل دیتابیس اجرا می‌کند:
    اگر مرحلهٔ CNC یک آیتم تمام شده باشد (همهٔ تسک‌های CNC انجام شده، یا لاگ
    ProductionLog با stage='cnc' ثبت شده)، همهٔ تسک‌های معلق همان آیتم در
    ایستگاه‌های AUTO_COMPLETE_STATIONS (cut/cnc/pvc/prs) «انجام‌شده» می‌شوند.

کامند idempotent است؛ اجرای مکرر آن بی‌ضرر است. پس از استقرار یک بار اجرا شود:

    python manage.py complete_stale_cnc_parts

از این پس مدارِ عادی (اسکن CNC، ثبت مرحله با اسکن QR و باز شدن صفحهٔ اسکن)
خودش این بستن‌ها را انجام می‌دهد و نیازی به اجرای دوره‌ای نیست.
"""
from django.core.management.base import BaseCommand

from product.models import ProductionTask
from product.utils import AUTO_COMPLETE_STATIONS, auto_complete_item_after_cnc


class Command(BaseCommand):
    help = (
        'بستن تسک‌های معلق آیتم‌هایی که مرحلهٔ CNC آن‌ها تمام شده '
        '(ایستگاه‌های: ' + ', '.join(AUTO_COMPLETE_STATIONS) + ')'
    )

    def handle(self, *args, **options):
        # آیتم‌هایی که در ایستگاه‌های هدف تسکِ انجام‌نشده دارند
        # (خود cnc هم داخل AUTO_COMPLETE_STATIONS است تا پارت‌های جاماندهٔ CNC هم بسته شوند)
        candidate_ids = list(
            ProductionTask.objects.filter(
                station_name__in=AUTO_COMPLETE_STATIONS,
                order_item__isnull=False,
            )
            .exclude(status='done')
            .values_list('order_item_id', flat=True)
            .distinct()
        )

        self.stdout.write(f'آیتم‌های کاندید: {len(candidate_ids)}')

        items_closed = 0
        tasks_closed = 0
        for order_item_id in candidate_ids:
            closed = auto_complete_item_after_cnc(order_item_id)
            if closed:
                items_closed += 1
                tasks_closed += closed

        self.stdout.write(self.style.SUCCESS(
            f'تمام شد — {items_closed} آیتم اصلاح شد و {tasks_closed} تسک معلق بسته شد.'
        ))
