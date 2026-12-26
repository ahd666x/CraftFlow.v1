from django import forms
from django.conf import settings
from django.contrib import admin

from .models import SmsLog, SmsSettings


@admin.register(SmsLog)
class SmsLogAdmin(admin.ModelAdmin):
    list_display = ('receptor', 'status', 'backend', 'ref', 'created_at')
    list_filter = ('status', 'backend')
    search_fields = ('receptor', 'message', 'ref')
    readonly_fields = [f.name for f in SmsLog._meta.fields]


class SmsSettingsForm(forms.ModelForm):
    """فرم تنظیمات پیامک — کلیدهای API در مرورگر ماسک می‌شوند ولی مقدار
    فعلی حفظ می‌شود (render_value) تا ذخیرهٔ سایر فیلدها کلید را پاک نکند."""

    class Meta:
        model = SmsSettings
        fields = '__all__'
        widgets = {
            'kavenegar_api_key': forms.PasswordInput(render_value=True),
            'smsir_api_key': forms.PasswordInput(render_value=True),
        }


@admin.register(SmsSettings)
class SmsSettingsAdmin(admin.ModelAdmin):
    """تنظیمات پیامک — فقط یک رکورد؛ افزودن/حذف رکورد تازه ممنوع است.

    همهٔ مقادیر این صفحه بر متغیرهای محیطی (.env) اولویت دارند؛ فیلد خالی
    یعنی «از .env خوانده شود». تغییر سرویس‌دهنده بدون ری‌استارت سایت اعمال
    می‌شود چون send_sms هر بار تنظیمات را می‌خواند.
    """

    form = SmsSettingsForm
    list_display = ('backend_display', 'flush_idle_minutes_display')
    fieldsets = (
        ('سرویس فعال', {
            'fields': ('backend',),
            'description': 'روی «پیش‌فرض سرور» مقدار SMS_BACKEND در .env معیار است.',
        }),
        ('کاوه‌نگار', {
            'fields': ('kavenegar_api_key', 'kavenegar_sender'),
            'classes': ('collapse',),
            'description': 'فقط وقتی سرویس فعال «کاوه‌نگار» است استفاده می‌شود.',
        }),
        ('SMS.ir', {
            'fields': ('smsir_api_key', 'smsir_sender'),
            'classes': ('collapse',),
            'description': 'فقط وقتی سرویس فعال «SMS.ir» است استفاده می‌شود.',
        }),
        ('وقفهٔ پایان بارگیری', {
            'fields': ('flush_idle_minutes',),
        }),
        ('اطلاع‌رسانی به مشتری', {
            'fields': ('customer_notify_enabled',),
            'description': 'پیامک وضعیت سفارش به مشتری در چهار رویداد: پرداخت آنلاین، '
                           'ثبت سفارش درب‌منزل، ارسال و تحویل. خالی کردن هر قالب همان '
                           'رویداد را خاموش می‌کند. جاگذاری‌ها: {brand} {name} {order_no} '
                           '{amount} {tracking_code} {return_days}',
        }),
        ('قالب‌های پیامک مشتری', {
            'fields': ('customer_tpl_paid', 'customer_tpl_cod',
                       'customer_tpl_shipped', 'customer_tpl_delivered'),
            'classes': ('collapse',),
        }),
    )

    @admin.display(description='سرویس فعال')
    def backend_display(self, obj):
        if obj.backend:
            return obj.get_backend_display()
        return f'پیش‌فرض سرور: {getattr(settings, "SMS_BACKEND", "disabled") or "disabled"}'

    @admin.display(description='وقفهٔ پایان بارگیری')
    def flush_idle_minutes_display(self, obj):
        return f'{obj.flush_idle_minutes} دقیقه' if obj.flush_idle_minutes else 'پیش‌فرض سرور (.env)'

    def has_add_permission(self, request):
        return not SmsSettings.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False
