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

    مقادیر این مدل روی متغیرهای محیطی (.env) اولویت دارند تا تغییر سرویس،
    کلید API و وقفهٔ پایان بارگیری بدون ویرایش سرور و ری‌استارت ممکن باشد؛
    فیلد خالی یعنی «از .env خوانده شود».
    """

    BACKEND_CHOICES = [
        ('', 'پیش‌فرض سرور (متغیر محیطی SMS_BACKEND)'),
        ('disabled', 'غیرفعال — فقط ثبت در دیتابیس'),
        ('test', 'تست — ثبت موفق بدون شبکه'),
        ('console', 'کنسول — چاپ متن روی خروجی'),
        ('kavenegar', 'کاوه‌نگار'),
        ('smsir', 'SMS.ir'),
    ]

    singleton_enforcer = models.CharField(max_length=1, default='a', editable=False, unique=True)
    backend = models.CharField(
        max_length=20, blank=True, default='', choices=BACKEND_CHOICES,
        verbose_name="سرویس پیامک فعال",
    )
    kavenegar_api_key = models.CharField(
        max_length=200, blank=True, default='',
        verbose_name="کلید API کاوه‌نگار",
    )
    kavenegar_sender = models.CharField(
        max_length=20, blank=True, default='',
        verbose_name="خط ارسال کاوه‌نگار",
    )
    smsir_api_key = models.CharField(
        max_length=200, blank=True, default='',
        verbose_name="کلید API سرویس SMS.ir",
    )
    smsir_sender = models.CharField(
        max_length=20, blank=True, default='',
        verbose_name="خط ارسال SMS.ir",
    )
    flush_idle_minutes = models.PositiveIntegerField(
        null=True, blank=True, default=None,
        verbose_name="وقفهٔ پایان بارگیری (دقیقه)",
    )

    # ---- اطلاع‌رسانی به مشتری در چرخهٔ سفارش ----
    # هر رویداد یک قالب مستقل دارد؛ خالی کردن قالب یعنی همان رویداد خاموش
    # می‌شود (پیامکی ارسال نمی‌شود) بدون اینکه بقیهٔ رویدادها خاموش شوند.
    customer_notify_enabled = models.BooleanField(
        default=True,
        verbose_name="اطلاع‌رسانی پیامکی مشتری",
    )
    customer_tpl_paid = models.TextField(
        default='{brand}\n{name} عزیز، پرداخت {amount} تومان برای سفارش {order_no} دریافت شد و سفارش وارد خط تولید شد.',
        verbose_name="قالب: پرداخت سفارش",
    )
    customer_tpl_cod = models.TextField(
        default='{brand}\n{name} عزیز، سفارش {order_no} شما ثبت و وارد خط تولید شد. مبلغ {amount} تومان هنگام تحویل دریافت می‌شود.',
        verbose_name="قالب: ثبت سفارش درب‌منزل",
    )
    customer_tpl_shipped = models.TextField(
        default='{brand}\n{name} عزیز، سفارش {order_no} ارسال شد. کد رهگیری: {tracking_code}',
        verbose_name="قالب: ارسال سفارش",
    )
    customer_tpl_delivered = models.TextField(
        default='{brand}\n{name} عزیز، سفارش {order_no} تحویل شما داده شد. تا {return_days} روز پس از تحویل می‌توانید درخواست مرجوعی ثبت کنید. از اعتمادتان سپاسگزاریم.',
        verbose_name="قالب: تحویل سفارش",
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
