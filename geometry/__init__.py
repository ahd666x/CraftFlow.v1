# -*- coding: utf-8 -*-
"""موتور هندسی یکپارچهٔ محصول (Unified Product Geometry Engine).

اپ geometry تعریف هندسی محصول را به‌صورت یک «نقشهٔ نسخه‌دار» نگه می‌دارد
(سند معماری: docs/geometry-engine-phase0-fa.md) و همهٔ خروجی‌ها — استودیو
اسمبل، فایل سوراخ‌کاری، نمایش مشتری — تابع خالص solve(نقشه، پارامترها)
هستند.

ساختار:
    geometry/core/   هستهٔ هندسی — پایتون خالص، بدون وابستگی به Django/UI
    geometry/tests/  تست‌های هسته (بدون نیاز به تنظیمات Django)
    (فاز ۲) مدل‌های ProductDefinition/GeometryRevision به همین اپ اضافه می‌شوند.

واحد داخلی همهٔ محاسبات: میلی‌متر.
"""
