"""
ادمین فروشگاه.

اینجا فقط مدل‌های اختصاصی لایه فروشگاه (نه مدل‌های `product`) ثبت می‌شوند.
"""
from django import forms
from django.contrib import admin

from .models import (
    ProductReview, ComparisonList, Address, ReturnRequest, SiteSettings,
    HeroSlide, SitePage, MenuItem,
)


class SiteSettingsForm(forms.ModelForm):
    class Meta:
        model = SiteSettings
        fields = '__all__'
        widgets = {
            f: forms.TextInput(attrs={'type': 'color', 'style': 'width:80px;height:36px;padding:0'})
            for f in ('primary_color', 'secondary_color', 'background_color')
        }


@admin.register(HeroSlide)
class HeroSlideAdmin(admin.ModelAdmin):
    list_display = ['title', 'order', 'is_active', 'created_at']
    list_filter = ['is_active']
    list_editable = ['order', 'is_active']
    search_fields = ['title', 'subtitle']
    ordering = ['order']
    fields = ['title', 'subtitle', 'image', 'accent_image', 'button_text', 'link_url', 'order', 'is_active']


@admin.register(ProductReview)
class ProductReviewAdmin(admin.ModelAdmin):
    list_display = ['product', 'user', 'rating', 'is_active']
    list_filter = ['rating', 'is_active']
    search_fields = ['product__name', 'user__username', 'comment']


@admin.register(ComparisonList)
class ComparisonListAdmin(admin.ModelAdmin):
    list_display = ['session_key', 'is_active']
    list_filter = ['is_active']


@admin.register(Address)
class AddressAdmin(admin.ModelAdmin):
    list_display = ['user', 'title', 'city', 'is_default', 'is_active']
    list_filter = ['is_active', 'is_default']
    search_fields = ['user__username', 'title', 'city']


# @admin.register(ReturnRequest)
# class ReturnRequestAdmin(admin.ModelAdmin):
#     list_display = ['order_item', 'user', 'status', 'created_at']
#     list_filter = ['status']
#     search_fields = ['user__username', 'reason']
#     actions = ['approve_requests', 'reject_requests']

    def approve_requests(self, request, queryset):
        for obj in queryset:
            obj.approve()
    approve_requests.short_description = 'تایید درخواست‌های انتخاب‌شده'

    def reject_requests(self, request, queryset):
        for obj in queryset:
            obj.reject()
    reject_requests.short_description = 'رد درخواست‌های انتخاب‌شده'


@admin.register(SitePage)
class SitePageAdmin(admin.ModelAdmin):
    list_display = ['title', 'slug', 'is_active', 'show_in_sitemap', 'updated_at']
    list_filter = ['is_active', 'show_in_sitemap']
    list_editable = ['is_active', 'show_in_sitemap']
    search_fields = ['title', 'slug', 'content']
    prepopulated_fields = {'slug': ['title']}
    fieldsets = (
        (None, {'fields': ('title', 'slug', 'content', 'is_active')}),
        ('سئو', {'fields': ('meta_description', 'show_in_sitemap')}),
    )


@admin.register(MenuItem)
class MenuItemAdmin(admin.ModelAdmin):
    list_display = ['title', 'group', 'url_name', 'url', 'order', 'require_login', 'is_active']
    list_filter = ['group', 'is_active', 'require_login']
    list_editable = ['order', 'is_active', 'require_login']
    search_fields = ['title', 'url', 'url_name']
    fieldsets = (
        (None, {'fields': ('title', 'group', 'order', 'is_active', 'require_login')}),
        ('مقصد', {'fields': ('url_name', 'url')}),
    )


@admin.register(SiteSettings)
class SiteSettingsAdmin(admin.ModelAdmin):
    form = SiteSettingsForm
    list_display = ['site_name', 'is_maintenance', 'shipping_cost', 'free_shipping_threshold']
    list_filter = ['is_maintenance']
    fieldsets = [
        ('عمومی', {'fields': ['site_name', 'short_name', 'short_description', 'logo', 'favicon', 'pwa_icon', 'cover_image', 'is_maintenance']}),
        ('برند', {'fields': ['legal_name', 'brand_name_en', 'machine_file_prefix']}),
        ('رنگ‌بندی', {'fields': ['primary_color', 'secondary_color', 'background_color']}),
        ('اطلاعات تماس', {'fields': ['contact_phone', 'contact_email', 'contact_address', 'working_hours']}),
        ('درباره ما', {'fields': ['about_text']}),
        ('بخش اسلایدها', {'fields': ['hero_title', 'hero_subtitle']}),
        ('فوتر', {'fields': ['footer_text']}),
        # ('ارسال و تحویل', {'fields': [
        #     'shipping_cost', 'free_shipping_threshold', 'tax_rate',
        #     'production_days_min', 'production_days_max',
        #     'shipping_days_min', 'shipping_days_max',
        # ]}),
        ('نشان‌های اعتماد', {'fields': [
            'enamad_logo', 'enamad_url',
            'zarinpal_logo', 'zarinpal_url',
            'warranty_years',
        ]}),
        ('شبکه‌های اجتماعی', {'fields': [
            'instagram_url', 'telegram_url', 'twitter_url', 'aparat_url',
        ]}),
    ]

    def has_add_permission(self, request):
        return not SiteSettings.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False