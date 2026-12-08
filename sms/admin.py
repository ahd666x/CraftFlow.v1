from django.contrib import admin

from .models import SmsLog, SmsSettings


@admin.register(SmsLog)
class SmsLogAdmin(admin.ModelAdmin):
    list_display = ('receptor', 'status', 'backend', 'ref', 'created_at')
    list_filter = ('status', 'backend')
    search_fields = ('receptor', 'message', 'ref')
    readonly_fields = [f.name for f in SmsLog._meta.fields]


@admin.register(SmsSettings)
class SmsSettingsAdmin(admin.ModelAdmin):
    """تنظیمات پیامک — فقط یک رکورد؛ افزودن/حذف رکورد تازه ممنوع است."""

    list_display = ('flush_idle_minutes_display',)
    fields = ('flush_idle_minutes',)

    @admin.display(description='وقفهٔ پایان بارگیری')
    def flush_idle_minutes_display(self, obj):
        return f'{obj.flush_idle_minutes} دقیقه' if obj.flush_idle_minutes else 'پیش‌فرض سرور (.env)'

    def has_add_permission(self, request):
        return not SmsSettings.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False
