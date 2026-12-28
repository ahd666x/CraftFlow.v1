# signals.py
import logging
from io import BytesIO

from django.conf import settings
from django.core.files.base import ContentFile
from django.db.models.signals import post_save, pre_save
from django.dispatch import receiver
from django.urls import reverse
import qrcode

from .models import OrderItem, PackagingUnit, Product

logger = logging.getLogger(__name__)


@receiver(pre_save, sender=Product)
def _remember_product_size(sender, instance, **kwargs):
    """اندازهٔ قبلی محصول را برای تشخیص تغییر در سیگنال پس از ذخیره نگه می‌دارد."""
    if instance.pk and not getattr(instance, '_size_loaded', False):
        try:
            old = Product.objects.filter(pk=instance.pk).values_list(
                'length', 'width', 'height').first()
        except Exception:
            old = None
        instance._old_size = old
    else:
        instance._old_size = None


@receiver(post_save, sender=Product)
def regenerate_drill_files_on_size_change(sender, instance, **kwargs):
    """تولید خودکار فایل‌های سوراخ‌کاری پس از تغییر ابعاد پیش‌فرض محصول.

    اگر خانوادهٔ سوراخ‌کاری روشن باشد و طول/عرض/ارتفاع تغییر کرده باشد،
    مجموعهٔ scx/CUT/اتصال‌ها بی‌درنگ با اندازهٔ تازه بازتولید می‌شود — بدون
    هیچ دخالت دستی. خرابی سیگنال هرگز ذخیرهٔ محصول را نمی‌شکند."""
    try:
        old = getattr(instance, '_old_size', None)
        new = (instance.length, instance.width, instance.height)
        if old is None or old == new:
            return
        if not getattr(instance, 'drill_family', ''):
            return
        from .drill_store import regenerate
        path = regenerate(instance)
        if path:
            logger.info('فایل‌های سوراخ‌کاری محصول %s برای اندازهٔ تازه %s '
                        'بازتولید شد', instance.pk, new)
    except Exception:
        logger.exception('بازتولید سوراخ‌کاری محصول %s شکست خورد', instance.pk)


@receiver(post_save, sender=OrderItem)
def generate_qr_code(sender, instance, created, **kwargs):
    """تولید QR فقط در زمان ایجاد آیتم و فقط حاوی لینک اسکن"""
    if created and not instance.qr_code:
        try:
            relative_url = reverse('scan_qr', args=[instance.id])
            base_url = settings.SCAN_BASE_URL
            full_url = f"{base_url.rstrip('/')}{relative_url}"

            qr = qrcode.QRCode(version=1, box_size=10, border=4)
            qr.add_data(full_url)
            qr.make(fit=True)
            img = qr.make_image(fill_color="black", back_color="white")

            buffer = BytesIO()
            img.save(buffer, 'PNG')

            filename = f"qr_order_{instance.order.id}_item_{instance.id}.png"
            instance.qr_code.save(filename, ContentFile(buffer.getvalue()), save=False)
            instance.save(update_fields=['qr_code'])
            logger.info(f"QR generated for OrderItem {instance.id} -> {full_url}")
        except Exception as e:
            logger.error(f"QR generation failed: {e}")


@receiver(post_save, sender=OrderItem)
def generate_packaging_qr_codes(sender, instance, created, **kwargs):
    if created and instance.quantity > 0:
        base_url = settings.SCAN_BASE_URL
        for i in range(1, instance.quantity + 1):
            unit = PackagingUnit.objects.create(
                order_item=instance,
                unit_number=i
            )
            scan_url = reverse('scan_packaging_unit', args=[unit.id])
            full_url = f"{base_url.rstrip('/')}{scan_url}?next={reverse('item_detail', args=[instance.id])}"
            qr = qrcode.make(full_url, box_size=10, border=4)
            buffer = BytesIO()
            qr.save(buffer, format='PNG')
            filename = f"pack_qr_order_{instance.order.id}_item_{instance.id}_unit_{i}.png"
            unit.qr_code.save(filename, ContentFile(buffer.getvalue()), save=True)
