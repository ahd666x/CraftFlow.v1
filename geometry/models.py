# -*- coding: utf-8 -*-
"""مدل‌های موتور هندسی — تعریف محصول و بازنگری‌های تغییرناپذیر (فاز ۲).

طراحی (سند معماری §۴):
- ProductDefinition 1:1 با Product؛ دو اشاره‌گر کنترل‌شده به بازنگری‌ها
  (approved = نسخهٔ فعال که صفحات از آن تغذیه می‌شوند؛ draft = پیش‌نویس
  در جریان اصلاح).
- GeometryRevision اسنپ‌شات کامل سند نقشه است و **هرگز تغییر نمی‌کند**؛
  هر اصلاح = رکورد تازه با parent برای زنجیرهٔ ممیزی/بازگشت.

هیچ فیلدی از Product/Part/ProductBOM حذف یا تغییر نوع نمی‌شود — این
جدول‌ها فقط افزودنی‌اند (برنامهٔ مهاجرت M1).
"""

from django.conf import settings
from django.db import models

ORIGIN_CHOICES = [
    ('bootstrap', 'ساخت خودکار از آرشیو'),
    ('manual', 'اصلاح دستی طراح'),
    ('edit', 'ویرایش نقشه'),
    ('item_ok', 'تأیید آیتم مبهم'),
    ('rollback', 'بازگشت به نسخهٔ قبلی'),
]

STATUS_CHOICES = [
    ('draft', 'پیش‌نویس'),
    ('approved', 'تأییدشده'),
    ('broken', 'شکسته'),
]


class ProductDefinition(models.Model):
    product = models.OneToOneField(
        'product.Product', on_delete=models.CASCADE,
        related_name='geometry_def', verbose_name='محصول',
    )
    approved = models.ForeignKey(
        'GeometryRevision', null=True, blank=True, on_delete=models.SET_NULL,
        related_name='+', verbose_name='نسخهٔ تأییدشدهٔ فعال',
    )
    draft = models.ForeignKey(
        'GeometryRevision', null=True, blank=True, on_delete=models.SET_NULL,
        related_name='+', verbose_name='پیش‌نویس در جریان',
    )
    status = models.CharField(
        max_length=12, default='draft', choices=STATUS_CHOICES,
        verbose_name='وضعیت',
    )
    visual_map = models.JSONField(
        null=True, blank=True, verbose_name='نگاشت هندسهٔ ظاهری',
        help_text='لایهٔ نگاشت مدل ظاهری (SketchUp/OBJ) به نمونه‌های نقشه — '
                  'گزارش پوشش و دریفت؛ حل‌کننده منبع حقیقت می‌ماند',
    )
    published = models.ForeignKey(
        'GeometryRevision', null=True, blank=True, on_delete=models.SET_NULL,
        related_name='+', verbose_name='نسخهٔ منتشرشده در فروشگاه',
        help_text='انتشار، نسخهٔ تأییدشدهٔ زمان انتشار را پین می‌کند؛ '
                  'تأیید نسخهٔ جدید، نمایش فروشگاه را بی‌اجازه عوض نمی‌کند — '
                  'برای نمایش نسخهٔ جدید، انتشار مجدد لازم است',
    )
    updated_at = models.DateTimeField(auto_now=True, verbose_name='به‌روزشده')

    class Meta:
        verbose_name = 'تعریف هندسی محصول'
        verbose_name_plural = 'تعاریف هندسی محصولات'

    def __str__(self):
        return f'هندسهٔ {self.product_id}'


class GeometryRevision(models.Model):
    definition = models.ForeignKey(
        ProductDefinition, on_delete=models.CASCADE,
        related_name='revisions', verbose_name='تعریف',
    )
    number = models.PositiveIntegerField(verbose_name='شمارهٔ بازنگری')
    schema_version = models.PositiveIntegerField(default=1,
                                                 verbose_name='نسخهٔ اسکیما')
    data = models.JSONField(verbose_name='سند نقشه')
    origin = models.CharField(max_length=12, choices=ORIGIN_CHOICES,
                              verbose_name='مبدأ')
    parent = models.ForeignKey(
        'self', null=True, blank=True, on_delete=models.SET_NULL,
        related_name='children', verbose_name='والد',
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name='geometry_revisions',
        verbose_name='ایجادکننده',
    )
    created_at = models.DateTimeField(auto_now_add=True,
                                      verbose_name='ایجادشده')

    class Meta:
        verbose_name = 'بازنگری هندسه'
        verbose_name_plural = 'بازنگری‌های هندسه'
        unique_together = [('definition', 'number')]
        ordering = ['-number']

    def __str__(self):
        return f'#{self.number} ({self.get_origin_display()})'

    def save(self, *args, **kwargs):
        """اسنپ‌شات تغییرناپذیر: رکورد موجود هرگز تغییر نمی‌کند — اصلاح =
        رکورد تازه (save فقط در ساخت مجاز است)."""
        if self.pk is not None and GeometryRevision.objects.filter(
                pk=self.pk).exists():
            raise RuntimeError(
                'بازنگری هندسه تغییرناپذیر است؛ نسخهٔ تازه بسازید '
                '(services.save_revision)')
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        """حذف بازنگری زنجیرهٔ ممیزی را می‌شکند؛ فقط آخرین بازنگریِ بی‌والدِ
        مجاز است حذف شود (پاک‌سازی پیش‌نویس تازه)."""
        if self.pk and GeometryRevision.objects.filter(parent=self).exists():
            raise RuntimeError('بازنگری‌ای بر این نسخه نشسته؛ حذف مجاز نیست')
        return super().delete(*args, **kwargs)


class ApprovalEvent(models.Model):
    """رویداد ممیزی چرخهٔ نسخه (مأموریت §۲ و §۱۲).

    تأیید، انتشار، خروج از فروشگاه و «تأیید با اورراید» — هرکدام با کاربر،
    دلیل و زمان ثبت می‌شوند؛ نادیده‌گرفتن هشدار بدون ردی از این جدول
    عبور نمی‌کند. بازنگری‌ها تغییرناپذیرند، پس ممیزیِ اقدام‌ها این‌جاست."""

    ACTION_CHOICES = [
        ('approve', 'تأیید نسخه'),
        ('approve_override', 'تأیید با اورراید (آیتم مبهم باقی‌مانده)'),
        ('publish', 'انتشار در فروشگاه'),
        ('unpublish', 'خروج از فروشگاه'),
        ('rollback', 'بازگشت به نسخهٔ قبلی'),
    ]

    definition = models.ForeignKey(
        ProductDefinition, on_delete=models.CASCADE,
        related_name='approval_events', verbose_name='تعریف',
    )
    revision = models.ForeignKey(
        GeometryRevision, null=True, blank=True, on_delete=models.SET_NULL,
        related_name='+', verbose_name='بازنگری',
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
        related_name='geometry_approval_events', verbose_name='کاربر',
    )
    action = models.CharField(max_length=20, choices=ACTION_CHOICES,
                              verbose_name='اقدام')
    note = models.TextField(blank=True, default='', verbose_name='توضیح')
    created_at = models.DateTimeField(auto_now_add=True,
                                      verbose_name='زمان')

    class Meta:
        verbose_name = 'رویداد چرخهٔ نسخه'
        verbose_name_plural = 'رویدادهای چرخهٔ نسخه'
        ordering = ['-created_at']

    def __str__(self):
        rev = f'#{self.revision.number}' if self.revision_id else '—'
        return f'{self.get_action_display()} {rev} ({self.created_at:%H:%M %d-%m})'


class OrderBlueprintPin(models.Model):
    """پین نسخهٔ نقشهٔ زمان سفارش (r85 — ایراد ۴ بازبینی).

    اولین تولید موفق فایل سوراخ‌کاری آیتم سفارش، نسخهٔ تأییدشدهٔ آن زمان
    را پین می‌کند؛ تولید مجدد/بازخوانی همان آیتم همیشه از همین نسخه
    می‌آید — تغییر نقشهٔ محصول بعدها، سفارش‌های قدیمی را بی‌اجازه با
    طراحی جدید بازنویسی نمی‌کند. بازنگری PROTECT است: حذف تاریخچه
    (که از پیش ممنوع است) پین را هم نمی‌شکند."""

    order_item = models.OneToOneField(
        'product.OrderItem', on_delete=models.CASCADE,
        related_name='geometry_pin', verbose_name='آیتم سفارش',
    )
    revision = models.ForeignKey(
        GeometryRevision, on_delete=models.PROTECT,
        related_name='order_pins', verbose_name='نسخهٔ پین‌شده',
    )
    created_at = models.DateTimeField(auto_now_add=True,
                                      verbose_name='زمان پین')

    class Meta:
        verbose_name = 'پین نسخهٔ سفارش'
        verbose_name_plural = 'پین‌های نسخهٔ سفارش'

    def __str__(self):
        return (f'آیتم {self.order_item_id} → بازنگری '
                f'#{self.revision.number}')
