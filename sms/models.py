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
