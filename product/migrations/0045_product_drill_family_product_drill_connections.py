from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('product', '0044_alter_productbom_model3d_role'),
    ]

    operations = [
        migrations.AddField(
            model_name='product',
            name='drill_family',
            field=models.CharField(blank=True, default='', max_length=20, verbose_name='خانوادهٔ سوراخ‌کاری'),
        ),
        migrations.AddField(
            model_name='product',
            name='drill_connections',
            field=models.JSONField(blank=True, null=True, verbose_name='ویرایش اتصال‌های سوراخ‌کاری'),
        ),
    ]
