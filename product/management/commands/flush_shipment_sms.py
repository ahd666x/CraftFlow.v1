"""ارسال پیامک محموله‌های ماشین‌هایی که بارگیری‌شان تمام شده.

منطق تشخیص پایان بارگیری: وقفهٔ زمانی از آخرین اسکن هر (نماینده، پلاک، روز).
این کامند را هر ۵ دقیقه با cron اجرا کنید (deploy/selvi-sms-flush.cron)؛
همچنین هر اسکن ارسال خودش گروه‌های قدیمی را flush می‌کند تا بدون cron هم
گروه‌های جامانده در اسکن بعدی ارسال شوند.
"""
from django.core.management.base import BaseCommand

from product.sms_notifications import send_pending_shipment_sms


class Command(BaseCommand):
    help = 'ارسال پیامک محموله‌های تم‌شده (گروه‌هایی که وقفهٔ بارگیری‌شان گذشته است)'

    def add_arguments(self, parser):
        parser.add_argument(
            '--idle-minutes', type=int, default=None,
            help='وقفهٔ لازم از آخرین اسکن؛ پیش‌فرض SMS_FLUSH_IDLE_MINUTES (۱۰ دقیقه)')

    def handle(self, *args, **options):
        logs = send_pending_shipment_sms(idle_minutes=options['idle_minutes'])
        for log in logs:
            self.stdout.write('{} → {} ({})'.format(
                log.status, log.receptor or '—', log.ref or '—'))
        self.stdout.write(self.style.SUCCESS('{} shipment SMS processed'.format(len(logs))))
