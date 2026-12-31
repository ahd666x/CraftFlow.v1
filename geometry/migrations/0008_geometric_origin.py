# -*- coding: utf-8 -*-
"""افزودن مبدأ 'geometric' (بازسازی پارامتریک از مدل سه‌بعدی) به GeometryRevision.

افزودنی است — هیچ دادهٔ موجودی تغییر یا حذف نمی‌شود؛ فقط مقدار مجاز جدیدی
برای مبدأ بازنگری (سند §۱۰ مأموریت: مهاجرت فقط افزودنی)."""

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('geometry', '0007_orderblueprintpin_params_orderblueprintpin_source'),
    ]

    operations = [
        migrations.AlterField(
            model_name='geometryrevision',
            name='origin',
            field=models.CharField(
                choices=[
                    ('bootstrap', 'ساخت خودکار از آرشیو'),
                    ('geometric', 'بازسازی پارامتریک از مدل سه‌بعدی'),
                    ('manual', 'اصلاح دستی طراح'),
                    ('edit', 'ویرایش نقشه'),
                    ('item_ok', 'تأیید آیتم مبهم'),
                    ('rollback', 'بازگشت به نسخهٔ قبلی'),
                ],
                max_length=12,
                verbose_name='مبدأ'),
        ),
    ]
