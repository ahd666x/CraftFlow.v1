from django.contrib import admin

from .models import SmsLog


@admin.register(SmsLog)
class SmsLogAdmin(admin.ModelAdmin):
    list_display = ('receptor', 'status', 'backend', 'ref', 'created_at')
    list_filter = ('status', 'backend')
    search_fields = ('receptor', 'message', 'ref')
    readonly_fields = [f.name for f in SmsLog._meta.fields]
