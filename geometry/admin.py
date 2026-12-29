# -*- coding: utf-8 -*-
"""ادمین geometry — فقط-خواندنی: بازنگری‌ها تغییرناپذیرند و سند حجیم است.

عملیات واقعی (بوت‌استرپ/تأیید/بازگشت) از فرمان مدیریتی و دکمه‌های صفحهٔ
استودیو انجام می‌شود — نه از ادمین.
"""
from django.contrib import admin

from .models import GeometryRevision, ProductDefinition


@admin.register(ProductDefinition)
class ProductDefinitionAdmin(admin.ModelAdmin):
    list_display = ('id', 'product', 'status', 'approved', 'draft', 'updated_at')
    list_select_related = ('product', 'approved', 'draft')
    raw_id_fields = ('product', 'approved', 'draft')
    search_fields = ('product__name',)
    # تعریف رابطه‌ای است؛ نوشتن فقط از services


@admin.register(GeometryRevision)
class GeometryRevisionAdmin(admin.ModelAdmin):
    list_display = ('id', 'definition', 'number', 'origin', 'parent',
                    'created_by', 'created_at')
    list_select_related = ('definition', 'parent', 'created_by')
    raw_id_fields = ('definition', 'parent', 'created_by')
    actions = None

    def has_add_permission(self, request):
        return False                      # ساخت فقط از services

    def has_change_permission(self, request, obj=None):
        return False                      # اسنپ‌شات تغییرناپذیر

    def has_delete_permission(self, request, obj=None):
        return False                      # حذف زنجیرهٔ ممیزی را می‌شکند
