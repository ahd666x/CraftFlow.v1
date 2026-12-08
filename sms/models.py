"""گزارش هر پیامک — مستقل از سرویس‌دهنده، برای پیگیری و اشکال‌زدایی."""
from django.db import models


class SmsLog(models.Model):
    """یک ردیف به‌ازای هر تلاش ارسال پیامک (موفق، ناموفق یا ارسال‌نشده)."""

    STATUS_CHOICES = [
        ('sent', 'ارسال شد'),
        ('failed', 'ناموفق'),
        ('skipped', 'ارسال نشد'),
    ]

    receptor = models.CharField(max_length=20, blank=True, verbose_name="گیرنده")
    message = models.TextField(verbose_name="متن پیام")
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, verbose_name="وضعیت")
    backend = models.CharField(max_length=20, blank=True, verbose_name="سرویس")
    ref = models.CharField(max_length=100, blank=True, verbose_name="مرجع")
    provider_ref = models.CharField(max_length=50, blank=True, verbose_name="کد سرویس‌دهنده")
    error = models.TextField(blank=True, verbose_name="خطا")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="زمان")

    class Meta:
        verbose_name = "پیامک"
        verbose_name_plural = "پیامک‌ها"
        ordering = ('-id',)

    def __str__(self):
        return f"{self.get_status_display()} → {self.receptor or '—'} ({self.created_at:%Y-%m-%d %H:%M})"


class SmsSettings(models.Model):
    """تنظیمات سرویس پیامک — یک رکورد (Singleton) که ادمین از پنل تغییر می‌دهد.

    مقادیر این مدل روی متغیرهای محیطی (.env) اولویت دارند تا تغییر وقفهٔ
    پایان بارگیری بدون ویرایش سرور و ری‌استارت ممکن باشد؛ فیلد خالی یعنی
    «از .env خوانده شود».
    """

    singleton_enforcer = models.CharField(max_length=1, default='a', editable=False, unique=True)
    flush_idle_minutes = models.PositiveIntegerField(
        null=True, blank=True, default=None,
        verbose_name="وقفهٔ پایان بارگیری (دقیقه)",
        help_text="پیامک محمولهٔ هر پلاک وقتی ارسال می‌شود که از آخرین اسکن آن این‌قدر وقت "
                  "بگذرد (به‌علاوه دکمهٔ «پایان بارگیری» در صفحهٔ اسکن که بدون انتظار پیامک "
                  "می‌فرستد). خالی = مقدار SMS_FLUSH_IDLE_MINUTES در تنظیمات سرور (پیش‌فرض ۱۰ دقیقه).",
    )

    class Meta:
        verbose_name = "تنظیمات پیامک"
        verbose_name_plural = "تنظیمات پیامک"

    def __str__(self):
        return "تنظیمات پیامک"

    @classmethod
    def get_settings(cls):
        """تنها رکورد تنظیمات را برمی‌گرداند و در صورت نبود می‌سازد."""
        from django.db import transaction
        with transaction.atomic():
            obj, _ = cls.objects.select_for_update().get_or_create(singleton_enforcer='a')
        return obj
