"""
مدل‌های پرداخت.

این ماژول مستقل است و هیچ رابطه‌ای با مدل‌های `product` ندارد — فقط به
`Order` ارجاع می‌دهیم. `Payment` یک رکورد یک‌تایی برای هر سفارش ایجاد می‌کند
و `Transaction` رکورد هر تلاش پرداخت (مثلاً verify قراردادی زرین‌پال) است.
"""
from django.core.exceptions import ValidationError
from django.db import models

from storefront.base import TimeStampedModel


class Payment(TimeStampedModel):
    STATUS_CHOICES = [
        ('pending', 'در انتظار'),
        ('success', 'موفق'),
        ('failed', 'ناموفق'),
        ('cancelled', 'لغو شده'),
    ]

    order = models.OneToOneField(
        'product.Order', on_delete=models.CASCADE, related_name='payment',
        verbose_name="سفارش",
    )
    amount = models.DecimalField(max_digits=15, decimal_places=0, verbose_name="مبلغ")
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending', verbose_name="وضعیت")
    gateway = models.CharField(max_length=50, default='zarinpal', verbose_name="درگاه پرداخت")
    transaction_id = models.CharField(max_length=100, blank=True, verbose_name="شناسه تراکنش")
    authority = models.CharField(max_length=100, blank=True, verbose_name="کد-authority")
    paid_at = models.DateTimeField(null=True, blank=True, verbose_name="تاریخ پرداخت")

    class Meta:
        verbose_name = "پرداخت"
        verbose_name_plural = "پرداخت‌ها"

    def __str__(self):
        return f"پرداخت سفارش #{self.order.id} - {self.get_status_display()}"


class Transaction(TimeStampedModel):
    payment = models.ForeignKey(
        Payment, on_delete=models.CASCADE, related_name='transactions',
        verbose_name="پرداخت",
    )
    amount = models.DecimalField(max_digits=15, decimal_places=0, verbose_name="مبلغ")
    ref_id = models.CharField(max_length=100, blank=True, verbose_name="شماره مرجع")
    card_pan = models.CharField(max_length=20, blank=True, verbose_name="شماره کارت")

    class Meta:
        verbose_name = "تراکنش"
        verbose_name_plural = "تراکنش‌ها"

    def __str__(self):
        return f"تراکنش {self.ref_id or self.id}"


class PaymentMethod(TimeStampedModel):
    """
    روش‌های پرداخت فروشگاه — کاملاً از پنل ادمین قابل افزودن/ویرایش/غیرفعال‌سازی.

    `gateway_code` باید یکی از کلیدهای ثبت‌شده در PaymentGatewayFactory باشد
    (فعلاً: zarinpal / cash_on_delivery). نام و توضیحِ نمایشی و ترتیبِ ارائه به
    مشتری همین‌جا اداره می‌شود؛ منطق پرداخت هر درگاه دست‌نخورده می‌ماند.
    """

    name = models.CharField(max_length=100, verbose_name="نام نمایشی")
    gateway_code = models.CharField(max_length=50, verbose_name="کد درگاه")
    description = models.CharField(max_length=200, blank=True, verbose_name="توضیح برای مشتری")
    is_active = models.BooleanField(default=True, verbose_name="فعال")
    sort_order = models.PositiveIntegerField(default=0, verbose_name="ترتیب نمایش")

    class Meta:
        verbose_name = "روش پرداخت"
        verbose_name_plural = "روش‌های پرداخت"
        ordering = ['sort_order', 'id']

    def __str__(self):
        return f"{self.name} ({self.gateway_code})"

    def clean(self):
        from .gateways import PaymentGatewayFactory
        allowed = getattr(PaymentGatewayFactory, '_gateways', {}) or {}
        if self.gateway_code not in allowed:
            raise ValidationError({
                'gateway_code': 'کد درگاه در سیستم ثبت نشده است؛ مقادیر معتبر: '
                                + '، '.join(sorted(allowed)),
            })

    @classmethod
    def active_methods(cls):
        """روش‌های فعال به ترتیب نمایش — برای صفحه انتخاب روش پرداخت."""
        return list(cls.objects.filter(is_active=True).order_by('sort_order', 'id'))