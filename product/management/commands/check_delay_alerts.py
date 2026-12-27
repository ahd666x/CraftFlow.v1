"""ساخت هشدارهای تاخیر ایستگاه‌ها و ارسال اعلان.

آیتم‌هایی که بیش از «تنظیمات ادمین > تنظیمات تاخیر > حد هشدار (روز)» در یک
ایستگاه مانده‌اند، یک هشدار تاخیر می‌گیرند (هر آیتم/ایستگاه فقط یک‌بار) و
اعلان به کارگران همان ایستگاه و همهٔ سوپریوزرها می‌رود.

اجرای دوره‌ای با cron (deploy/selvi-delay-check.cron)؛ اجرای مکرر بی‌ضرر
است. همچنین با هر باز شدن داشبورد همین سوییپ صدا زده می‌شود.
"""
from django.core.management.base import BaseCommand

from product.delay_alerts import run_delay_sweep


class Command(BaseCommand):
    help = 'ساخت هشدار تاخیر برای آیتم‌های مانده در ایستگاه‌ها'

    def handle(self, *args, **options):
        alerts = run_delay_sweep()
        for alert in alerts:
            self.stdout.write(str(alert))
        self.stdout.write(self.style.SUCCESS(
            '{} delay alert(s) created'.format(len(alerts))))
