from django.core.exceptions import ValidationError
from django.core.validators import FileExtensionValidator
from django.db import models, transaction
from django.contrib.auth.models import User
from django.urls import reverse
from django.utils import timezone
from django.utils.functional import cached_property
import jdatetime
from .fields import PersianDateField
from .model3d_recipes import FAMILY_CHOICES
from storefront.managers import ActiveManager
from io import BytesIO
from django.core.files.base import ContentFile
from django.conf import settings
import qrcode
import logging
from decimal import Decimal, ROUND_HALF_UP
from datetime import time

logger = logging.getLogger(__name__)


def unique_unicode_slug(text, model, pk=None, max_length=220):
    """
    ساخت اسلاگ یونیکد یکتا برای نام‌های فارسی.

    نام محصولات و دسته‌ها فارسی‌اند و `slugify` پیش‌فرض جنگو همه‌ی حروف
    غیرلاتین را حذف می‌کند؛ پس از `allow_unicode=True` استفاده می‌کنیم.
    اگر اسلاگ تکراری بود، پسوند عددی می‌گذاریم.
    """
    from django.utils.text import slugify

    base = slugify(text, allow_unicode=True)[:max_length] or 'item'
    slug = base
    counter = 1
    while model._default_manager.filter(slug=slug).exclude(pk=pk).exists():
        counter += 1
        suffix = f'-{counter}'
        slug = f'{base[:max_length - len(suffix)]}{suffix}'
    return slug


class Customer(models.Model):
    user = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='customers',
        verbose_name="نماینده"
    )
    name = models.CharField(max_length=100, verbose_name="نام مشتری")
    phone = models.CharField(max_length=20, blank=True, verbose_name="تلفن")
    address = models.TextField(blank=True, verbose_name="آدرس")

    def __str__(self):
        return f"{self.name}"

    class Meta:
        verbose_name = "مشتری"
        verbose_name_plural = "مشتریان"


class ProductCategory(models.Model):
    name = models.CharField(max_length=100, verbose_name="نام دسته")
    slug = models.SlugField(max_length=120, unique=True, blank=True, allow_unicode=True, verbose_name="اسلاگ")
    image = models.ImageField(upload_to='categories/', blank=True, null=True, verbose_name="تصویر دسته")
    is_active = models.BooleanField(default=True, verbose_name="فعال")
    # سئو: عنوان و توضیح اختصاصی صفحهٔ دسته؛ خالی = رفتار قبلی قالب
    meta_title = models.CharField(max_length=150, blank=True, verbose_name="عنوان متا (سئو)")
    meta_description = models.CharField(max_length=200, blank=True, verbose_name="توضیح متا (سئو)")

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = unique_unicode_slug(self.name, type(self), self.pk)
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name

    class Meta:
        verbose_name = "دسته بندی"
        verbose_name_plural = "دسته بندی‌ها"


class Material(models.Model):
    name = models.CharField(max_length=100, verbose_name="نام ورق")
    thickness = models.DecimalField(
        max_digits=4,
        decimal_places=1,
        verbose_name="ضخامت (میلی‌متر)",
        help_text="مثال: 16.0"
    )
    # بافت نمای سه‌بعدی: عکس سطح ورق خود کاربر؛ فرمت استاندارد jpg/png/webp
    texture = models.ImageField(
        upload_to='material_textures/',
        blank=True,
        null=True,
        validators=[FileExtensionValidator(['jpg', 'jpeg', 'png', 'webp'])],
        verbose_name="بافت سه‌بعدی",
    )
    raw_material = models.ForeignKey(
        'inventory.RawMaterial',
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='product_materials',
        verbose_name="ماده اولیه انبار (برای مصرف خودکار)"
    )
    consumption_per_unit = models.DecimalField(
        max_digits=10,
        decimal_places=3,
        default=1,
        verbose_name="مقدار مصرف به ازای هر قطعه",
        help_text="مقدار مصرف به ازای هر قطعه"
    )

    def __str__(self):
        return f"{self.name} ({self.thickness}mm)"

    class Meta:
        verbose_name = "متریال"
        verbose_name_plural = "متریال‌ها"



class Order(models.Model):
    ORDER_STATUS = (
        ('draft', 'پیش‌نویس'),
        ('planned', 'برنامه‌ریزی شده'),
        ('producing', 'در حال تولید'),
        ('completed', 'تکمیل شده'),
        ('paid', 'پرداخت شده'),
        ('shipped', 'ارسال شده'),
        ('delivered', 'تحویل داده شده'),
        ('cancelled', 'لغو شده'),
    )

    # وضعیت‌هایی که دیگر نباید از بیرونِ چرخه‌ی تولید بازنویسی شوند.
    # تا وقتی این‌ها وجود نداشتند، بازمحاسبه‌ی وضعیت از روی تسک‌ها بی‌خطر بود؛
    # اما به‌محض اضافه شدن وضعیت مالی/ارسال، همان بازمحاسبه می‌توانست
    # `paid` را با `producing` بازنویسی کند. این guard عمداً اینجا است.
    LOCKED_STATUSES = {'paid', 'shipped', 'delivered', 'cancelled'}

    user = models.ForeignKey(User, null=True, on_delete=models.SET_NULL, verbose_name="نماینده")
    customer = models.ForeignKey(Customer, on_delete=models.PROTECT, verbose_name="مشتری")
    number = models.CharField(max_length=10, blank=True, verbose_name="شماره سفارش")
    created_at = PersianDateField(default=jdatetime.date.today, verbose_name="تاریخ سفارش")
    due_date = PersianDateField(null=True, blank=True, verbose_name="تاریخ تحویل")
    priority = models.PositiveSmallIntegerField(
        default=3,
        choices=[(1, 'بسیار بالا'), (2, 'بالا'), (3, 'متوسط'), (4, 'پایین')],
        verbose_name="اولویت"
    )
    status = models.CharField(
        max_length=20,
        choices=ORDER_STATUS,
        default='draft',
        verbose_name="وضعیت سفارش"
    )

    # ---- لایه‌ی مالی فروشگاه ----
    # همه‌ی این‌ها افزایشی‌اند و روی سفارش‌های موجود امن‌اند: مقادیر پیش‌فرض
    # صفر/خالی هستند و تا وقتی فاز پرداخت اجرا نشود چیزی را نمی‌شکنند.
    total_amount = models.DecimalField(max_digits=15, decimal_places=0, default=0, verbose_name="مبلغ کل")
    discount_amount = models.DecimalField(max_digits=15, decimal_places=0, default=0, verbose_name="تخفیف")
    final_amount = models.DecimalField(max_digits=15, decimal_places=0, default=0, verbose_name="مبلغ نهایی")
    shipping_address = models.TextField(blank=True, verbose_name="آدرس ارسال نهایی")
    tracking_code = models.CharField(max_length=100, blank=True, verbose_name="کد رهگیری")
    paid_at = models.DateTimeField(null=True, blank=True, verbose_name="تاریخ پرداخت")
    delivered_at = models.DateTimeField(null=True, blank=True, verbose_name="تاریخ تحویل")
    address = models.ForeignKey(
        'storefront.Address', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='orders', verbose_name="آدرس انتخاب‌شده",
    )
    discount = models.ForeignKey(
        'discounts.Discount', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='orders', verbose_name="تخفیف",
    )

    def __str__(self):
        return f"سفارش {self.id} - {self.customer}"

    class Meta:
        verbose_name = "سفارش"
        verbose_name_plural = "سفارش‌ها"

    def save(self, *args, **kwargs):
        # ثبت خودکار زمان تحویل: هر مسیری (ادمین، بسته‌بندی، ...) که وضعیت را
        # `delivered` کند، delivered_at را همان لحظه پر می‌کند. مهلت ۷ روزهٔ
        # مرجوعی (storefront.returns_views) روی همین فیلد حساب می‌شود؛ پیش از
        # این فیلد اصلاً وجود نداشت و ثبت مرجوعی با AttributeError و 500
        # شکست می‌خورد. اگر status دوباره به حالت قبل برگردد مقدار پاک
        # نمی‌شود — تاریخ اولین تحویل مستند می‌ماند.
        first_delivery = False
        if self.status == 'delivered' and self.delivered_at is None:
            self.delivered_at = timezone.now()
            first_delivery = True
            update_fields = kwargs.get('update_fields')
            if update_fields is not None and 'delivered_at' not in update_fields:
                kwargs['update_fields'] = [*update_fields, 'delivered_at']
        super().save(*args, **kwargs)
        # پیامک تحویل به مشتری — فقط بار اول که delivered می‌شود و پس از
        # ذخیرهٔ واقعی؛ ذخیره‌های بعدی (ویرایش یادداشت و…) با سپر مرجع SmsLog
        # دوباره ارسال نمی‌شوند.
        if first_delivery:
            try:
                from .customer_notifications import schedule_notify
                schedule_notify('delivered', self)
            except Exception:  # noqa: BLE001 — پیامک هرگز ذخیرهٔ سفارش را نشکند
                pass
    
    @property
    def total_price(self):
        return sum(item.line_total for item in self.items.all())

    @cached_property
    def _site_settings(self):
        from storefront.models import SiteSettings
        return SiteSettings.get_settings()

    @cached_property
    def shipping_cost(self):
        """هزینه ارسال - رایگان اگر بیش از آستانه باشد.
        
        اگر free_shipping_threshold برابر 0 باشد، یعنی ارسال رایگان غیرفعال است.
        """
        settings = self._site_settings
        if settings.free_shipping_threshold > 0 and self.total_price >= settings.free_shipping_threshold:
            return 0
        return settings.shipping_cost

    @cached_property
    def tax_amount(self):
        """مبلغ مالیات بر اساس نرخ تنظیمات."""
        settings = self._site_settings
        return int(self.total_price * settings.tax_rate)

    @cached_property
    def estimated_delivery_min(self):
        return self._site_settings.estimated_delivery_min

    @cached_property
    def estimated_delivery_max(self):
        return self._site_settings.estimated_delivery_max

    def _clear_cached_properties(self):
        """Clear cached properties when order items change."""
        for attr in ['total_price', 'shipping_cost', 'tax_amount', 
                     'estimated_delivery_min', 'estimated_delivery_max', '_site_settings']:
            self.__dict__.pop(attr, None)


    @property
    def packaging_summary(self):
        total = packed = shipped = 0
        for item in self.items.all():
            for u in item.packaging_units.all():
                total += 1
                packed += bool(u.is_packed)
                shipped += bool(u.is_shipped)
        return {'total': total, 'packed': packed, 'shipped': shipped}



    def sync_shipping_status(self):
        """وضعیت سفارش را با ارسال واحدهای بسته‌بندی هماهنگ می‌کند.

        وقتی همهٔ واحدهای سفارش ارسال شدند → shipped؛ اگر بعداً ارسالی برگشت خورد
        (undo) و هنوز delivered نشده → به paid/completed برمی‌گردد. «delivered» و
        «cancelled» هرگز خودکار تغییر نمی‌کنند (تحویل به مشتری را ادمین تأیید می‌کند).
        """
        if self.status in ('delivered', 'cancelled'):
            return
        units = PackagingUnit.objects.filter(order_item__order=self)
        total = units.count()
        if not total:
            return
        all_shipped = units.filter(is_shipped=False).count() == 0
        if all_shipped and self.status != 'shipped':
            self.status = 'shipped'
            self.save(update_fields=['status'])
            # اطلاع‌رسانی ارسال به مشتری — پس از commit؛ سپر مرجع SmsLog
            # از ارسال تکراری (ارسال مجدد بعد از undo و بارگیری دوباره) جلوگیری می‌کند
            try:
                from .customer_notifications import schedule_notify
                schedule_notify('shipped', self)
            except Exception:  # noqa: BLE001 — پیامک هرگز چرخهٔ ارسال را نشکند
                pass
        elif not all_shipped and self.status == 'shipped':
            self.status = 'paid' if self.paid_at else 'completed'
            self.save(update_fields=['status'])

    def generate_tasks(self):
        if self.tasks.exclude(station_name='paint').exists():
            return {'success': False, 'error': 'تسک‌ها قبلاً ایجاد شده‌اند.'}

        from .utils import (
            get_material_for_color,
            parse_size_string,
            apply_size_adjustment,
            update_barcode_size,
        )
        from .models import ProductionTask

        tasks_to_create = []
        cnc_warnings = []
        has_bom = False
        drill_order_items = []      # آیتم‌هایی که از ایستگاه «dr» می‌گذرند (r65)
        with transaction.atomic():
            # قفل سفارش + چک دوباره‌ی وجود تسک داخل تراکنش: دو فراخوانی هم‌زمان
            # (دوبار کلیک ادمین یا callback دوبل پرداخت) نباید تسک تکراری بسازند.
            list(Order.objects.select_for_update().filter(pk=self.pk).values_list('pk', flat=True))
            if self.tasks.exclude(station_name='paint').exists():
                return {'success': False, 'error': 'تسک‌ها قبلاً ایجاد شده‌اند.'}

            # Phase 1: regular station tasks per BOM part (global sequential step_order)
            current_step = 0

            for item in self.items.all():
                item_colors = {c.part: c.code for c in item.ordercolor.all()}
                order_item_id = item.id

                # The default dimensions come from the product's typed fields,
                # not from parsing `default_size` (which only carries the legacy
                # single-axis length value). Reading them directly keeps the
                # width/height diffs correct even though `default_size` is now
                # just the length.
                product_default = {
                    'length': item.product.length,
                    'width': item.product.width,
                    'height': item.product.height,
                }
                # Prefer the structured fields; fall back to the legacy `size`
                # string for old items that were created before migration 0020.
                ordered = {
                    'length': item.length,
                    'width': item.width,
                    'height': item.height,
                }
                if not any(ordered.values()):
                    legacy = parse_size_string(item.size or "")
                    ordered = {a: legacy.get(a) for a in ('length', 'width', 'height')}

                size_diff = {}
                for a in ('length', 'width', 'height'):
                    default = product_default.get(a)
                    if default and ordered.get(a):
                        diff_cm = ordered[a] - default
                        size_diff[f'{a}_diff'] = diff_cm * 10   # سانتی‌متر ← میلی‌متر

                for bom_entry in item.product.bom.all():
                    has_bom = True
                    part = bom_entry.part
                    total_qty = bom_entry.quantity * item.quantity

                    material = part.material
                    if bom_entry.allow_material_override and bom_entry.color_part:
                        color_code = item_colors.get(bom_entry.color_part)
                        if color_code:
                            new_material = get_material_for_color(color_code, bom_entry.color_material_map)
                            if new_material:
                                material = new_material

                    # Part has no height field; pass 0 for the height axis so
                    # rules like ``height: height + height_diff`` can still
                    # reference height_diff without raising AttributeError.
                    length, width = part.length, part.width
                    if bom_entry.size_affected and bom_entry.size_adjustment_rule and size_diff:
                        rule_errors = []
                        length, width, _ = apply_size_adjustment(
                            part.length, part.width, 0, size_diff, bom_entry.size_adjustment_rule,
                            errors=rule_errors,
                        )
                        for rule_error in rule_errors:
                            # شکست بی‌صدای قانون یعنی قطعه با اندازهٔ پیش‌فرض (نه سفارش مشتری) برش می‌خورد
                            cnc_warnings.append(
                                f"{part.name} (آیتم {item.pk}): قانون اندازه اجرا نشد؛ قطعه با اندازهٔ "
                                f"پیش‌فرض تولید می‌شود — {rule_error}"
                            )

                    # Quantize to the DB precision so float lookups match stored values
                    length = Decimal(str(length)).quantize(Decimal('0.1'), rounding=ROUND_HALF_UP)
                    width = Decimal(str(width)).quantize(Decimal('0.1'), rounding=ROUND_HALF_UP)

                    new_f3 = update_barcode_size(part.f3, length, width, order_item_id)

                    existing_qs = Part.objects.filter(
                        base_part=part,
                        material=material,
                        length=length,
                        width=width,
                        f3=new_f3,
                    )
                    count = existing_qs.count()
                    if count == 0:
                        dynamic_part = Part.objects.create(
                            base_part=part,
                            material=material,
                            length=length,
                            width=width,
                            name=part.name,
                            grain=part.grain,
                            pname=part.pname,
                            turn=part.turn,
                            f26=part.f26,
                            f18=part.f18,
                            f4=part.f4,
                            f5=part.f5,
                            f3=new_f3,
                            f2=part.f2,
                            routing_code=part.routing_code,
                        )
                        created = True
                    else:
                        if count > 1:
                            logger.warning(
                                "چند Part داینامیک تکراری برای base_part=%s material=%s %sx%s یافت شد؛ "
                                "از اولین مورد استفاده می‌شود. لطفاً دستی بررسی و ادغام شود.",
                                part.id, material.id, length, width
                            )
                        dynamic_part = existing_qs.first()
                        created = False

                    if not created:
                        # هماهنگ‌سازی فیلدهای توصیفی قطعهٔ داینامیک با آخرین
                        # مقادیر قطعهٔ اصلی (base_part) در هر بار صدور دستور تولید.
                        # material/length/width در lookup بالا هستند و تغییرشان
                        # خودش رکورد جدید می‌سازد، پس اینجا لازم نیست دوباره sync شوند.
                        sync_fields = {
                            'f3': new_f3,
                            'routing_code': part.routing_code,
                            'name': part.name,
                            'grain': part.grain,
                            'pname': part.pname,
                            'turn': part.turn,
                            'f26': part.f26,
                            'f18': part.f18,
                            'f4': part.f4,
                            'f5': part.f5,
                            'f2': part.f2,
                        }
                        update_fields = []
                        for field_name, new_value in sync_fields.items():
                            if getattr(dynamic_part, field_name) != new_value:
                                setattr(dynamic_part, field_name, new_value)
                                update_fields.append(field_name)
                        if update_fields:
                            dynamic_part.save(update_fields=update_fields)

                    stations = [s.strip() for s in dynamic_part.routing_code.split('.') if s.strip()]
                    stations.insert(0, "cut")
                    if 'dr' in {station.lower() for station in stations}:
                        # سوراخ‌کاری لازم است — بعد از تراکنش، موتور هندسی
                        # مجموعهٔ فایل را برای اندازهٔ همین آیتم می‌سازد (r65)
                        if item not in drill_order_items:
                            drill_order_items.append(item)
                    if 'cnc' in {station.lower() for station in stations}:
                        try:
                            from cnc_resizer.models import CncPartProfile
                            from cnc_resizer.services import resolve_cnc_file
                            profile = CncPartProfile.objects.filter(part=dynamic_part, approved=True).first()
                            if not profile and dynamic_part.base_part_id:
                                profile = CncPartProfile.objects.filter(
                                    part_id=dynamic_part.base_part_id, approved=True
                                ).first()
                            if profile:
                                resolve_cnc_file(dynamic_part, self.user)
                            else:
                                cnc_warnings.append(
                                    f"{dynamic_part.f3}: ابتدا الگوی CNC را از صفحهٔ اسکن ثبت و تأیید کنید"
                                )
                        except Exception as exc:
                            cnc_warnings.append(
                                f"{dynamic_part.f3}: فایل CNC آماده نشد — {exc}"
                            )
                    for idx, station_name in enumerate(stations):
                        current_step += 1
                        tasks_to_create.append(
                            ProductionTask(
                                order=self,
                                part=dynamic_part,
                                order_item=item,
                                station_name=station_name.lower(),
                                step_order=current_step,
                                quantity=total_qty,
                                status='pending' if idx == 0 else 'waiting'
                            )
                        )

            # تسک‌های نقاشی فقط از طریق assign_painting_process / painting_assign_process در views.py
            # وقتی آیتم آماده‌ی نقاشی شد، ساخته می‌شوند؛ نه در این لحظه‌ی تولید سفارش.

            if tasks_to_create:
                ProductionTask.objects.bulk_create(tasks_to_create)
                # وضعیت‌های مالی/ارسال (paid, shipped, ...) نباید با «planned» بازنویسی شوند
                if self.status not in Order.LOCKED_STATUSES:
                    self.status = 'planned'
                    self.save(update_fields=['status'])
                result = {'success': True, 'cnc_warnings': cnc_warnings}
            elif not has_bom:
                return {'success': False, 'error': 'محصولات این سفارش فرمول ساخت (BOM) ندارند. ابتدا در ویرایش محصول قطعات را اضافه کنید.'}
            else:
                return {'success': False, 'error': 'تسک‌ها قبلاً ایجاد شده‌اند.'}

        # خارج از تراکنش (r65): I/O فایل‌های سوراخ‌کاری نباید تراکنش را باز
        # نگه دارد؛ شکست موتور هرگز سفارش را نمی‌شکند — فقط یادداشت.
        drill_notes = []
        for item in drill_order_items:
            try:
                from geometry.order_flow import ensure_order_drill_files
                rep = ensure_order_drill_files(item)
            except Exception as exc:
                logger.exception('تولید سوراخ‌کاری سفارش %s آیتم %s شکست خورد',
                                 self.pk, item.pk)
                rep = {'ok': False, 'reason': 'exception',
                       'errors': [{'message': str(exc)}]}
            if rep.get('ok'):
                drill_notes.append(
                    f"{item.product.name}: فایل‌های سوراخ‌کاری اندازهٔ سفارش "
                    f"({rep['n_files']} فایل، {rep['n_joints']} اتصال) آماده شد")
            elif rep.get('reason') == 'no_blueprint':
                continue          # محصول نقشه ندارد — رفتار قبلی، بی‌صدا
            elif rep.get('reason') in ('errors', 'solve_errors', 'exception'):
                msgs = '؛ '.join(e.get('message', '') for e in rep.get('errors', [])[:2])
                drill_notes.append(
                    f"{item.product.name}: سوراخ‌کاری اندازهٔ سفارش تولید نشد — {msgs}")
        if drill_notes:
            result['drill_notes'] = drill_notes
        return result



# نقش قطعه در نمای سه‌بعدی (الگوی عمومی؛ هر محصول خودش روشن/خاموش می‌کند)
# door/top/bottom/stretcher از r50: حدس خودکار از نام قطعه هم به این نقش‌ها
# می‌رسد و طراح می‌تواند صریح هم ست کند (درب، سطح بالا/پایین، ریل پایین).
# نقش‌های کشو از r51: درب کشو، کلاف کشو و کفهٔ کشو — چینش جعبهٔ کشو از سرور.
M3D_ROLE_CHOICES = [
    ('auto', 'خودکار'),
    ('shelf', 'طبقه'),
    ('panel_v', 'پنل عمودی'),
    ('back', 'پشت'),
    ('post', 'پایه'),
    ('door', 'درب'),
    ('top', 'سطح بالا'),
    ('bottom', 'سطح پایین'),
    ('stretcher', 'ریل پایین'),
    ('drawer_front', 'درب کشو'),
    ('drawer_box', 'کلاف کشو'),
    ('drawer_bottom', 'کفهٔ کشو'),
    ('hide', 'بدون نمایش'),
]

# نگاشت نقش → برچسب فارسی (برای legend نمای سه‌بعدی)
M3D_ROLE_CODES = {code: label for code, label in M3D_ROLE_CHOICES if code not in ('auto', 'hide')}


class Product(models.Model):
    category = models.ForeignKey(ProductCategory,on_delete=models.PROTECT,related_name='products',verbose_name="دسته")
    name = models.CharField(max_length=200, verbose_name="نام محصول")
    code = models.CharField(max_length=30, blank=True, verbose_name="کد محصول")
    slug = models.SlugField(max_length=220, unique=True, blank=True, allow_unicode=True, verbose_name="اسلاگ")
    color = models.CharField(max_length=100, blank=True, verbose_name="رنگ")
    parts_list_key = models.CharField(max_length=255, blank=True, verbose_name="مسیر فایل")
    description = models.TextField(blank=True, verbose_name="توضیحات")
    # سئو: عنوان و توضیح اختصاصی صفحهٔ محصول؛ خالی = رفتار قبلی قالب
    meta_title = models.CharField(max_length=150, blank=True, verbose_name="عنوان متا (سئو)")
    meta_description = models.CharField(max_length=200, blank=True, verbose_name="توضیح متا (سئو)")
    default_size = models.CharField(max_length=100, blank=True, verbose_name="سایز پیش‌فرض")
    default_colors = models.JSONField(default=dict,blank=True,verbose_name="رنگ‌های پیش‌فرض")   ####default="{}"
    base_price = models.DecimalField(max_digits=12, decimal_places=0, default=0,verbose_name="قیمت")
    price_increment_per_cm = models.DecimalField(max_digits=5,decimal_places=2,default=0,verbose_name="درصد قیمت هر سانتی‌متر",)
    image = models.ImageField(upload_to='product_images/', blank=True, null=True, verbose_name="عکس محصول")
    is_active = models.BooleanField(default=True, verbose_name="فعال")
    model3d_enabled = models.BooleanField(default=False, verbose_name="نمایش سه‌بعدی")
    model3d_family = models.CharField(
        max_length=32, blank=True, default='', choices=FAMILY_CHOICES,
        verbose_name="رسپی سه‌بعدی",
    )
    model3d_params = models.JSONField(default=dict, blank=True, verbose_name="پارامترهای رسپی")
    model3d_recipe = models.JSONField(
        null=True, blank=True, verbose_name="رسپی استودیو اسمبل",
    )
    # مولد فایل‌های سوراخ‌کاری (scx/CUT/اتصال‌ها): خالی = غیرفعال
    drill_family = models.CharField(
        max_length=20, blank=True, default='',
        verbose_name="خانوادهٔ سوراخ‌کاری",
    )
    # ویرایش دستی اتصال‌ها (آرایهٔ connections مانیفست)؛ خالی = اتصال‌های محاسبه‌شده
    drill_connections = models.JSONField(
        null=True, blank=True, verbose_name="ویرایش اتصال‌های سوراخ‌کاری",
    )
    # مانیفست مالکیت فایل‌های آرشیو (P0 اختلاط): اعلام صریح طراح که
    # فایل scx مبهم متعلق به کدام ردیف BOM همین محصول است — تنها راه
    # حل ابهامِ «کاندید ابعادی» (تشابه ابعادی هرگز مالکیت نیست).
    # ساختار: {"files": {"<file_id>": {"part_id": <pk>} یا {"barcode": "<f3>"},
    #           "note": "..."}}
    archive_manifest = models.JSONField(
        null=True, blank=True, verbose_name="مانیفست مالکیت آرشیو",
    )

    # ---- ابعاد سفارشی و قیمت‌گذاری فروشگاه ----
    # r44: قیمت‌گذاری ابعاد «دو اهرم» دارد و هر دو با هم کار می‌کنند:
    #   ۱. درصدی (هر سانتی‌متر): برای هر محورِ قابل‌تغییر، اختلاف سانتی‌متری
    #      با پیش‌فرض × درصدِ همان محور؛ در هر دو جهت اثر دارد (بزرگ‌تر
    #      گران‌تر، کوچک‌تر ارزان‌تر).
    #   ۲. مبلغ ثابت (dimension_fee از r37): اگر دست‌کم یک محورِ قابل‌تغییر
    #      بزرگ‌تر از پیش‌فرض شود، یک‌بار مبلغ ثابت اضافه می‌شود.
    # فیلد قدیمی `price_increment_per_cm` فقط در مسیر 1D قدیمیِ
    # `OrderItem.calculate_price()` استفاده می‌شود.
    length = models.PositiveIntegerField(null=True, blank=True, verbose_name="طول پیش‌فرض (cm)")
    width = models.PositiveIntegerField(null=True, blank=True, verbose_name="عرض پیش‌فرض (cm)")
    height = models.PositiveIntegerField(null=True, blank=True, verbose_name="ارتفاع پیش‌فرض (cm)")
    length_editable = models.BooleanField(default=True, verbose_name="امکان تغییر طول توسط مشتری")
    width_editable = models.BooleanField(default=True, verbose_name="امکان تغییر عرض توسط مشتری")
    height_editable = models.BooleanField(default=True, verbose_name="امکان تغییر ارتفاع توسط مشتری")
    dimension_fee = models.DecimalField(
        max_digits=12, decimal_places=0, default=0,
        verbose_name="مبلغ ثابت افزایش قیمت برای ابعاد بزرگ‌تر (ریال)",
    )
    # r44 — بازگشت درصد هر سانتی‌متر (در r37 حذف شده بود): درصدی از قیمت
    # پایه که به‌ازای هر سانتی‌مترِ تغییر همان محور، به قیمت اضافه/کم می‌شود.
    length_price_percent = models.DecimalField(max_digits=5, decimal_places=2, default=0, verbose_name="درصد قیمت به طول (هر سانتی‌متر)")
    width_price_percent = models.DecimalField(max_digits=5, decimal_places=2, default=0, verbose_name="درصد قیمت به عرض (هر سانتی‌متر)")
    height_price_percent = models.DecimalField(max_digits=5, decimal_places=2, default=0, verbose_name="درصد قیمت به ارتفاع (هر سانتی‌متر)")

    objects = models.Manager()
    active_objects = ActiveManager()

    def __str__(self):
        return f"{self.category} - {self.name}"

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = unique_unicode_slug(self.name, type(self), self.pk)

        # `default_size` is the legacy single-axis reference the BOM
        # size-adjustment parser reads. It is derived from `length` (the
        # primary default dimension) so the two can never drift apart.
        if self.length:
            self.default_size = str(self.length)
        else:
            self.default_size = ''

        super().save(*args, **kwargs)

    @property
    def default_size_display(self):
        """Return a human-readable size string built from the structured
        length/width/height fields. Falls back to the legacy ``default_size``
        for old products that only have that field populated.
        """
        dims = [v for v in (self.length, self.width, self.height) if v]
        if dims:
            return 'x'.join(str(v) for v in dims)
        return self.default_size or ''

    @property
    def average_rating(self):
        """میانگین امتیاز نظرات. اگر کوئری annotate داشته باشد از همان استفاده می‌کند
        تا در لیست‌ها query اضافه نزند."""
        if hasattr(self, 'avg_rating') and self.avg_rating is not None:
            return round(self.avg_rating, 1)
        reviews = self.reviews.filter(is_active=True)
        if not reviews.exists():
            return 0
        return round(sum(r.rating for r in reviews) / reviews.count(), 1)

    @property
    def review_count(self):
        if hasattr(self, 'rev_count') and self.rev_count is not None:
            return self.rev_count
        return self.reviews.filter(is_active=True).count()

    class Meta:
        verbose_name = "محصول"
        verbose_name_plural = "محصولات"





class ProductGalleryImage(models.Model):
    product = models.ForeignKey(
        Product, on_delete=models.CASCADE, related_name='gallery_images',
        verbose_name="محصول"
    )
    image = models.ImageField(upload_to='product_gallery/', verbose_name="تصویر")
    alt_text = models.CharField(max_length=200, blank=True, verbose_name="متن جایگزین")
    is_active = models.BooleanField(default=True, verbose_name="فعال")
    sort_order = models.PositiveIntegerField(default=0, verbose_name="ترتیب نمایش")

    class Meta:
        verbose_name = "تصویر گالری محصول"
        verbose_name_plural = "تصاویر گالری محصول"
        ordering = ['sort_order', 'id']

    def __str__(self):
        return f"{self.product.name} - #{self.pk}"

class OrderItem(models.Model):
    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name='items', verbose_name="سفارش")
    product = models.ForeignKey(Product, on_delete=models.PROTECT, verbose_name="محصول")
    notes = models.CharField(max_length=200, blank=True, verbose_name="توضیحات")
    quantity = models.PositiveIntegerField(default=1, verbose_name="تعداد")
    size = models.CharField(max_length=100, blank=True, verbose_name="اندازه")

    # ابعاد سفارشی نهایی که مشتری انتخاب کرده. `size` بالا فقط برای نمایش
    # خوانا در تمپلیت‌هاست و از همین سه فیلد پر می‌شود؛ مبنای محاسبه قیمت
    # همین‌هاست، نه رشته‌ی `size`.
    length = models.PositiveIntegerField(null=True, blank=True, verbose_name="طول سفارشی (سانتی‌متر)")
    width = models.PositiveIntegerField(null=True, blank=True, verbose_name="عرض سفارشی (سانتی‌متر)")
    height = models.PositiveIntegerField(null=True, blank=True, verbose_name="ارتفاع سفارشی (سانتی‌متر)")
    qr_code = models.ImageField(upload_to='qr/', blank=True, null=True)
    unit_price = models.DecimalField(
        max_digits=12, decimal_places=0, default=0,verbose_name="قیمت")
    class Meta:
        verbose_name = "لیست سفارش"
        verbose_name_plural = "لیست سفارش‌ها"

    def get_absolute_url(self):
        return reverse('scan_qr', args=[self.id])

    @property
    def size_display(self):
        """رشته‌ی خوانای اندازه برای نمایش در همه‌ی صفحات.

        ترتیب: مقدار ذخیره‌شده‌ی «size»، سپس ابعاد ساختاریافته‌ی خود آیتم، و
        در نبودِ هر دو، ابعاد پیش‌فرض محصول (یعنی سفارش با سایز استاندارد
        ثبت شده و باید اندازه‌ی پیش‌فرض دیده شود، نه «-»).
        """
        if self.size:
            return self.size
        dims = [str(v) for v in (self.length, self.width, self.height) if v]
        if dims:
            return 'x'.join(dims)
        try:
            return self.product.default_size_display or ''
        except Exception:
            return ''

    def __str__(self):
        return f"{self.product.name} (سفارش {self.order.id})"

    @property
    def color_summary(self):
        colors = self.ordercolor.all()
        parts = []
        for c in colors:
            if c.code and c.code != 'nan':
                parts.append(f"{c.part}:{c.code}")
        return "-".join(parts) if parts else "بدون رنگ"

    @property
    def packaging_progress(self):
        total = self.packaging_units.count()
        packed = self.packaging_units.filter(is_packed=True).count()
        return packed, total

    @property
    def shipping_progress(self):
        total = self.packaging_units.count()
        shipped = self.packaging_units.filter(is_shipped=True).count()
        return shipped, total

    @property
    def is_fully_packed(self):
        packed, total = self.packaging_progress
        return total > 0 and packed == total

    @property
    def is_fully_shipped(self):
        shipped, total = self.shipping_progress
        return total > 0 and shipped == total

    @property
    def is_painting_complete(self):
        """آیا تمام تسک‌های نقاشی این آیتم به done رسیده‌اند؟"""
        if not hasattr(self, 'paint_tasks'):
            return False
        paint_tasks = self.paint_tasks.all()
        if not paint_tasks.exists():
            return True
        return paint_tasks.filter(status='done').count() == paint_tasks.count()

    @property
    def is_ready_for_delivery(self):
        """آیا این آیتم برای تحویل آماده است؟ (نقاشی کامل + بسته‌بندی کامل)"""
        return self.is_painting_complete and self.is_fully_packed

    @property
    def line_total(self):
        return self.unit_price * self.quantity


    def sync_packaging_units(self):
        """تعداد واحدهای بسته‌بندی را با مقدار quantity هماهنگ می‌کند."""
        current_count = self.packaging_units.count()
        target_count = self.quantity

        if target_count > current_count:
            # ایجاد واحدهای جدید
            base_url = settings.SCAN_BASE_URL
            for i in range(current_count + 1, target_count + 1):
                unit = PackagingUnit.objects.create(
                    order_item=self,
                    unit_number=i
                )
                # تولید QR برای واحد جدید
                scan_url = reverse('scan_packaging_unit', args=[unit.id])
                full_url = f"{base_url.rstrip('/')}{scan_url}?next={reverse('item_detail', args=[self.id])}"
                qr = qrcode.make(full_url, box_size=10, border=4)
                buffer = BytesIO()
                qr.save(buffer, format='PNG')
                filename = f"pack_qr_order_{self.order.id}_item_{self.id}_unit_{i}.png"
                unit.qr_code.save(filename, ContentFile(buffer.getvalue()), save=True)

        elif target_count < current_count:
            extra_ids = list(
                self.packaging_units.order_by('-unit_number')
                .values_list('id', flat=True)[:current_count - target_count]
            )
            PackagingUnit.objects.filter(id__in=extra_ids).delete()



    def calculate_price(self):
        """محاسبه قیمت بر اساس ابعاد سفارشی.
        
        سازگاری با هر دو مدل قیمت‌گذاری:
        - جدید (3D): length/width/height با مبلغ ثابت dimension_fee (r37)
        - قدیمی (1D): default_size با price_increment_per_cm (فقط برای length)
        """
        if not self.product:
            return 0

        # Check if product has new 3D pricing fields configured — r44:
        # مسیر سه‌بعدی باید با «هر» اهرم فعال شود (مبلغ ثابت یا هر یک از
        # درصد‌ها). قبلاً فقط dimension_fee غیرصفر این مسیر را باز می‌کرد و
        # برای محصولی که فقط درصد تنظیم کرده بود، تغییر ابعاد قیمت را
        # عوض نمی‌کرد (باگ گزارش‌شده).
        has_3d_pricing = (
            self.product.length is not None or
            self.product.width is not None or
            self.product.height is not None
        ) and bool(
            self.product.dimension_fee
            or self.product.length_price_percent
            or self.product.width_price_percent
            or self.product.height_price_percent
        )

        if has_3d_pricing:
            from storefront.pricing import calculate_dimension_price
            return calculate_dimension_price(
                base_price=self.product.base_price,
                default_length=self.product.length,
                default_width=self.product.width,
                default_height=self.product.height,
                length_editable=self.product.length_editable,
                width_editable=self.product.width_editable,
                height_editable=self.product.height_editable,
                length=self.length,
                width=self.width,
                height=self.height,
                dimension_fee=self.product.dimension_fee,
                length_percent=self.product.length_price_percent,
                width_percent=self.product.width_price_percent,
                height_percent=self.product.height_price_percent,
            )
        
        # Legacy 1D pricing fallback
        import re
        order_size_str = self.size or self.product.default_size
        default_size_str = self.product.default_size
        
        if not order_size_str or not default_size_str:
            return int(self.product.base_price or 0)
            
        order_numbers = re.findall(r'\d+', order_size_str)
        default_numbers = re.findall(r'\d+', default_size_str)
        
        if not order_numbers or not default_numbers:
            return int(self.product.base_price or 0)
            
        order_length = int(order_numbers[0])
        default_length = int(default_numbers[0])
        
        if default_length == 0:
            return int(self.product.base_price or 0)
            
        base_price_int = int(self.product.base_price or 0)
        increment_percent_float = float(self.product.price_increment_per_cm or 0)
        
        diff_percent = ((order_length - default_length) * increment_percent_float) / 100
        price_increase = base_price_int * diff_percent
        final_price = base_price_int + price_increase
        
        if final_price < 0:
            return 0
        return int(round(final_price))
    
    def _price_inputs_changed(self):
        """قیمت فقط برای آیتم جدید یا وقتی محصول/ابعاد عوض شده دوباره محاسبه می‌شود.

        پیش‌تر هر save() (مثلاً از ادمین) قیمت را با قیمت پایهٔ *فعلی* محصول دوباره
        حساب می‌کرد و قیمت سفارش‌های قدیمی/پرداخت‌شده بی‌صدا تغییر می‌کرد.
        """
        if self.pk is None:
            return True
        old = (OrderItem.objects.filter(pk=self.pk)
               .values_list('product_id', 'length', 'width', 'height', 'size').first())
        if old is None:
            return True
        return old != (self.product_id, self.length, self.width, self.height, self.size)

    def save(self, *args, **kwargs):
        """ذخیره آیتم با محاسبه خودکار قیمت (مگر اینکه صراحتاً غیرفعال شده باشد)"""
        # رشته‌ی نمایشی «size» همیشه از ابعاد ساختاریافته همگام می‌شود تا در
        # صفحات سفارش و چاپ خالی نماند؛ اگر ابعادی ثبت نشده باشد مقدار فعلی
        # (مثلاً از ورود اکسل) دست‌نخورده می‌ماند.
        dims = [str(v) for v in (self.length, self.width, self.height) if v]
        if dims:
            self.size = 'x'.join(dims)

        if self.product and not getattr(self, '_skip_price_calc', False) and self._price_inputs_changed():
            try:
                self.unit_price = self.calculate_price()
            except Exception as e:
                if self.product and self.product.base_price is not None:
                    self.unit_price = int(self.product.base_price)
                else:
                    self.unit_price = 0

        super().save(*args, **kwargs)
        






class ColorCode(models.Model):
    """
    تعریف کد رنگ — جدول lookup برای نگاشت کد رنگ به هگز و متریال.
    این جدول در ادمین مدیریت می‌شود و امکان افزودن کدهای جدید (مثلاً ۱۳)
    به‌صورت داینامیک را فراهم می‌آورد.
    """
    code = models.CharField(max_length=20, unique=True, verbose_name="کد رنگ")
    hex_code = models.CharField(max_length=7, blank=True, verbose_name="کد هگز رنگ")
    material_name = models.CharField(max_length=50, blank=True, verbose_name="نام متریال پیش‌فرض")
    description = models.CharField(max_length=100, blank=True, verbose_name="توضیحات")
    is_active = models.BooleanField(default=True, verbose_name="فعال")

    def __str__(self):
        return f"{self.code} ({self.hex_code})"

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        from .utils import invalidate_caches
        invalidate_caches()

    class Meta:
        verbose_name = "تعریف کد رنگ"
        verbose_name_plural = "تعریف‌های کد رنگ"


class Color(models.Model):
    PART_CHOICES = [
        ('بدنه', 'بدنه'),
        ('درب', 'درب'),
        ('دستگیره', 'دستگیره'),
        ('پایه', 'پایه'),
        ('صفحه', 'صفحه'),
        ('رینگ', 'رینگ'),
    ]

    part = models.CharField(max_length=20, choices=PART_CHOICES, verbose_name="قطعه")
    code = models.CharField(max_length=20, verbose_name="کد رنگ")
    orderitem = models.ForeignKey(OrderItem, on_delete=models.CASCADE, related_name='ordercolor', verbose_name="آیتم سفارش")
    hex_code = models.CharField(max_length=7, blank=True, verbose_name="کد هگز رنگ")
    material_name = models.CharField(max_length=50, blank=True, verbose_name="نام متریال پیش‌فرض")

    def __str__(self):
        return f"{self.part}:{self.code}"

    def _resolve_color_code(self):
        try:
            return ColorCode.objects.get(code=str(self.code), is_active=True)
        except ColorCode.DoesNotExist:
            return None

    def save(self, *args, **kwargs):
        if not self.hex_code or not self.material_name:
            cc = self._resolve_color_code()
            if cc:
                if not self.hex_code:
                    self.hex_code = cc.hex_code
                if not self.material_name:
                    self.material_name = cc.material_name
        super().save(*args, **kwargs)
        from .utils import invalidate_caches
        invalidate_caches()

    class Meta:
        verbose_name = "رنگ"
        verbose_name_plural = "رنگ‌ها"




class Part(models.Model):
    material = models.ForeignKey(
        Material,
        on_delete=models.PROTECT,
        related_name='parts',
        verbose_name="نوع ورق"
    )
    name = models.CharField(max_length=100, verbose_name="نام قطعه")
    length = models.DecimalField(max_digits=7, decimal_places=1, verbose_name="طول (X)")
    width = models.DecimalField(max_digits=7, decimal_places=1, verbose_name="عرض (Y)")
    grain = models.CharField(max_length=100, blank=True , verbose_name="دسته")
    pname = models.CharField(max_length=100, verbose_name="نام محصول")
    turn = models.BooleanField(default=False, blank=True , verbose_name="turn")

    # نوار لبه
    f26 = models.CharField(max_length=100, blank=True, verbose_name="نوار لبه F26")
    f18 = models.CharField(max_length=100, blank=True, verbose_name="نوار لبه F18")
    f4 = models.CharField(max_length=100, blank=True, verbose_name="نوار لبه F4")
    f5 = models.CharField(max_length=100, blank=True, verbose_name="نوار لبه F5")

    # بارکد و نام فنی
    f3 = models.CharField(max_length=100, blank=True, verbose_name="بارکد F3")
    f2 = models.CharField(max_length=100, blank=True, verbose_name="نام قطعه F2")

    # مسیر تولید
    routing_code = models.CharField(max_length=255, verbose_name="تحویل به مرحله")

    # فیلدهای تغییر اندازه
    base_part = models.ForeignKey(
        'self',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='variations',
        verbose_name="قطعه پایه"
    )

    class Meta:
        verbose_name = "قطعه"
        verbose_name_plural = "قطعات"

    def __str__(self):
        return f"{self.f2 or self.name} ({self.length}x{self.width})"


class ProductBOM(models.Model):
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name='bom')
    part = models.ForeignKey(Part, on_delete=models.PROTECT)
    quantity = models.PositiveIntegerField(default=1, verbose_name="تعداد در هر محصول")

    # نقش رنگی قطعه
    color_part = models.CharField(
        max_length=20,
        choices=Color.PART_CHOICES,
        blank=True,
        null=True,
        verbose_name="بخش رنگی"
    )

    # تغییر متریال با رنگ
    allow_material_override = models.BooleanField(default=False, verbose_name="امکان تغییر متریال با رنگ")
    color_material_map = models.JSONField(default=dict, blank=True, verbose_name="نگاشت رنگ به متریال")

    # تغییر اندازه
    size_affected = models.BooleanField(default=False, verbose_name="تحت تأثیر اندازه")
    size_adjustment_rule = models.CharField(
        max_length=200,
        blank=True,
        verbose_name="قانون تغییر اندازه",
    )

    # نقش قطعه در نمای سه‌بعدی
    model3d_role = models.CharField(
        max_length=14,
        choices=M3D_ROLE_CHOICES,
        default='auto',
        verbose_name="نقش سه‌بعدی",
    )

    def __str__(self):
        return f"{self.product.name}: {self.quantity}x {self.part.name}"

    class Meta:
        verbose_name = "فرمول ساخت"
        verbose_name_plural = "فرمول‌های ساخت"


STATION_CHOICES = [
    ('cut', 'برش'),
    ('cnc', 'CNC'),
    ('dr', 'سوراخکاری'),
    ('pvc', 'نوارکاری'),       # ← نوارکاری با نام اختصاری pvc
    ('prs', 'پرس'),             # ← پرس با نام اختصاری prs
    # ('assembly1', 'مونتاژ اول'),
    ('mon', 'مونتاژ اول'),
    ('vacum', 'وکیوم'),

    ('paint', 'نقاشی'),
    ('assembly2', 'مونتاژ نهایی'),
    ('packaging', 'بسته‌بندی'),
    ('shipping', 'ارسال شده'),
]


class ProductMaterialRequirement(models.Model):
    """
    مواد مصرفی غیرورقی یک محصول — یراق‌آلات و ملزومات نجاری/مونتاژ.

    فرمول ساخت (ProductBOM) فقط قطعات ورقی را می‌شناسد؛ ریل، لولا، پیچ،
    چسب و امثال آن هیچ‌جا به محصول وصل نبودند. این مدل همان حلقهٔ گمشده است:
    برای هر محصول مشخص می‌کند «از هر مادهٔ اولیهٔ انبار چقدر در هر واحد
    محصول مصرف می‌شود» تا موتور قیمت‌گذاری (product.costing) بتواند هزینهٔ
    یراق‌آلات را کنار هزینهٔ ورق و رنگ در یک صفحه نشان دهد.

    این مدل فقط تعریفِ مقدار است؛ انبار را دستکاری نمی‌کند و به صف روزانهٔ
    مواد کاری ندارد — مصرف واقعی انبار از همان مسیرهای قبلی ثبت می‌شود.
    """

    product = models.ForeignKey(
        Product, on_delete=models.CASCADE,
        related_name='material_requirements',
        verbose_name="محصول",
    )
    raw_material = models.ForeignKey(
        'inventory.RawMaterial', on_delete=models.PROTECT,
        related_name='product_requirements',
        verbose_name="مادهٔ اولیه",
    )
    consumption_per_unit = models.DecimalField(
        max_digits=10, decimal_places=3, default=1,
        verbose_name="مقدار مصرف به ازای هر واحد محصول",
    )
    note = models.CharField(max_length=200, blank=True, verbose_name="توضیح")

    def __str__(self):
        return f"{self.product.name} ← {self.raw_material.name} ({self.consumption_per_unit})"

    class Meta:
        verbose_name = "مادهٔ مصرفی محصول"
        verbose_name_plural = "مواد مصرفی محصولات"
        unique_together = ('product', 'raw_material')
        ordering = ['product__name', 'raw_material__name']


class ProductionTaskQuerySet(models.QuerySet):
    """
    queryset که مسیرهای دسته‌ایِ تغییر برنامهٔ نقاشی را هم به صف مواد روزانه وصل می‌کند.

    ذخیرهٔ معمولی تسک از طریق signal ها (inventory/signals.py) همگام می‌شود،
    اما ``update()``، ``bulk_update()``، ``delete()`` و ``bulk_create()`` سیگنال
    per-object ندارند؛ این‌ها اینجا به سرویس مرکزی صف روزانه وصل می‌شوند.
    """

    def _queue_work_dates(self):
        """تاریخ‌های کاریِ تسک‌های نقاشیِ این مجموعه (بدون خطا)."""
        try:
            from inventory.services import _work_date
            rows = (
                self.filter(station_name='paint')
                .values_list('scheduled_start', flat=True)
            )
            return {_work_date(v) for v in rows if v is not None}
        except Exception:
            logger.exception('ProductionTaskQuerySet: failed to collect queue work dates')
            return set()

    def _request_queue_sync(self, dates):
        if not dates:
            return
        try:
            from inventory.services import request_queue_sync
            request_queue_sync(dates)
        except Exception:
            logger.exception('ProductionTaskQuerySet: queue sync request failed')

    def update(self, **kwargs):
        before = self._queue_work_dates()
        result = super().update(**kwargs)
        self._request_queue_sync(before | self._queue_work_dates())
        return result

    def bulk_update(self, objs, fields, batch_size=None):
        before = self._queue_work_dates()
        result = super().bulk_update(objs, fields, batch_size=batch_size)
        self._request_queue_sync(before | self._queue_work_dates())
        return result

    def bulk_create(self, objs, *args, **kwargs):
        result = super().bulk_create(objs, *args, **kwargs)
        dates = set()
        for obj in objs:
            if getattr(obj, 'station_name', None) != 'paint':
                continue
            if not getattr(obj, 'scheduled_start', None):
                continue
            from inventory.services import _work_date
            work_date = _work_date(obj.scheduled_start)
            if work_date:
                dates.add(work_date)
        self._request_queue_sync(dates)
        return result

    def delete(self):
        before = self._queue_work_dates()
        with queue_sync_scope():
            result = super().delete()
            self._request_queue_sync(before)
            return result


def queue_sync_scope():
    """حباب‌بندی همگام‌سازی صف مواد روزانه (به inventory منتقل می‌شود)."""
    from inventory.services import queue_sync_scope as _scope
    return _scope()


class ProductionTask(models.Model):
    objects = ProductionTaskQuerySet.as_manager()

    STATION_CHOICES = STATION_CHOICES
    TASK_STATUS = (
        ('waiting', 'در انتظار مرحله قبل'),
        ('pending', 'آماده انجام'),
        ('done', 'تکمیل شده'),
    )

    order = models.ForeignKey(
        Order,
        on_delete=models.CASCADE,
        related_name='tasks',
        null=True,
        blank=True,
        verbose_name="سفارش",
        help_text="خالی = کارت دلخواه نقاشی (بدون سفارش)",
    )
    part = models.ForeignKey(Part, on_delete=models.PROTECT, verbose_name="قطعه", null=True, blank=True)
    station_name = models.CharField(max_length=50, choices=STATION_CHOICES, verbose_name="ایستگاه کاری")
    step_order = models.PositiveIntegerField(verbose_name="اولویت مرحله")
    quantity = models.PositiveIntegerField(verbose_name="عدد قطعه")
    status = models.CharField(max_length=20, choices=TASK_STATUS, default='waiting', verbose_name="وضعیت")
    scanned_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, verbose_name="انجام‌دهنده")
    completed_at = PersianDateField(null=True, blank=True, verbose_name="زمان تکمیل")
    painting_stage = models.ForeignKey(
        'PaintingStage',
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        verbose_name="مرحله نقاشی"
    )
    scheduled_start = models.DateTimeField(null=True, blank=True, verbose_name="زمان شروع برنامه‌ریزی شده")
    scheduled_end = models.DateTimeField(null=True, blank=True, verbose_name="زمان پایان برنامه‌ریزی شده")
    assigned_worker = models.ForeignKey(
        User,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='assigned_tasks',
        verbose_name="کارگر تخصیص‌یافته"
    )
    order_item = models.ForeignKey(
        'OrderItem',
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='paint_tasks',
        verbose_name="آیتم سفارش مرتبط (برای نقاشی)"
    )
    color_part = models.CharField(
        max_length=50,
        blank=True,
        verbose_name="بخش رنگی (بدنه، درب، ...)"
    )
    completed_quantity = models.PositiveIntegerField(default=0, verbose_name="تعداد انجام‌شده")
    custom_title = models.CharField(max_length=200, blank=True, verbose_name="عنوان دلخواه")
    custom_duration_minutes = models.PositiveIntegerField(null=True, blank=True, verbose_name="مدت زمان دلخواه (دقیقه)")
    custom_note = models.CharField(max_length=255, blank=True, verbose_name="یادداشت دلخواه")

    class Meta:
        verbose_name = "وظیفه تولید"
        verbose_name_plural = "وظایف تولید"
        ordering = ['order', 'part', 'step_order']
        indexes = [
            models.Index(fields=['station_name', 'scheduled_start']),
            models.Index(fields=['assigned_worker', 'scheduled_start']),
            models.Index(fields=['order_item', 'station_name', 'status']),
        ]

    def __str__(self):
        target = self.part or self.order_item or self.custom_title or "—"
        order_label = self.order_id if self.order_id else "دلخواه"
        return f"{self.get_station_name_display()} | {target} (سفارش {order_label})"

    def save(self, *args, **kwargs):
        old_status = None
        if self.pk:
            old_status = ProductionTask.objects.filter(pk=self.pk).values_list('status', flat=True).first()

        # safety-net: completed quantity reaching the target always means done
        if self.pk and old_status != 'done' and self.completed_quantity >= self.quantity and self.status != 'done':
            self.status = 'done'

        # Reverting a done task back to pending/waiting
        reverted = old_status == 'done' and self.status in ('pending', 'waiting')
        if reverted:
            self.completed_quantity = 0
            self.completed_at = None
            if kwargs.get('update_fields'):
                uf = list(kwargs['update_fields'])
                for extra_field in ('completed_quantity', 'completed_at', 'status'):
                    if extra_field not in uf:
                        uf.append(extra_field)
                kwargs['update_fields'] = tuple(uf)

        if self.status == 'done' and old_status != 'done':
            if not self.completed_at:
                self.completed_at = jdatetime.date.today()
            if self.completed_quantity < self.quantity:
                self.completed_quantity = self.quantity
            if kwargs.get('update_fields'):
                uf = list(kwargs['update_fields'])
                for extra_field in ('completed_quantity', 'completed_at', 'status'):
                    if extra_field not in uf:
                        uf.append(extra_field)
                kwargs['update_fields'] = tuple(uf)

        super().save(*args, **kwargs)

        if reverted:
            self.update_order_status()

        if self.status == 'done' and old_status != 'done':
            try:
                from .utils import log_production_event
                log_production_event(
                    task=self,
                    event_type='done',
                    user=self.scanned_by,
                    old_status=old_status or '',
                    new_status='done',
                    quantity=self.completed_quantity or self.quantity,
                )
            except Exception:
                import logging
                logger = logging.getLogger(__name__)
                logger.exception("خطا در ثبت ProductionEvent (نادیده گرفته شد تا جریان اصلی مختل نشود)")

            if self.station_name != 'paint':
                try:
                    from .utils import consume_material_for_task
                    consume_material_for_task(self)
                except Exception:
                    import logging
                    logger = logging.getLogger(__name__)
                    logger.exception("خطا در مصرف خودکار مواد اولیه برای تسک %s", self.pk)

            next_step = None
            if self.order_id is None:
                pass
            elif self.station_name == 'paint' and self.order_item_id:
                next_step = ProductionTask.objects.filter(
                    order=self.order,
                    station_name='paint',
                    order_item=self.order_item,
                    color_part=self.color_part,
                    step_order=self.step_order + 1,
                ).first()
            else:
                next_step = ProductionTask.objects.filter(
                    order=self.order,
                    part=self.part,
                    step_order=self.step_order + 1,
                ).first()

            if next_step and next_step.status == 'waiting':
                next_step.status = 'pending'
                next_step.save()

            self.update_order_status()

    def update_order_status(self):
        if self.order_id is None:
            return
        order = self.order
        if order.status in Order.LOCKED_STATUSES:
            return
        all_tasks = order.tasks.all()
        total = all_tasks.count()
        done = all_tasks.filter(status='done').count()

        if total == 0:
            return
        if done == total:
            new_status = 'completed'
        elif done > 0:
            new_status = 'producing'
        else:
            new_status = 'planned'

        if order.status != new_status:
            order.status = new_status
            order.save(update_fields=['status'])


class WorkerProfile(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE)
    stage = models.CharField(max_length=50, choices=STATION_CHOICES, verbose_name="مرحله کاری")
    skills = models.JSONField(default=list, blank=True, verbose_name="مهارت‌ها (لیست رشته‌ها)")
    skill_priority = models.JSONField(default=dict, blank=True, verbose_name="اولویت/میزان مهارت کارگر")
    is_available = models.BooleanField(default=True, verbose_name="فعال برای زمان‌بندی")
    work_start = models.TimeField(default=time(8, 0), verbose_name="شروع کار")
    work_end = models.TimeField(default=time(16, 30), verbose_name="پایان کار")
    break_start = models.TimeField(default=time(12, 30), verbose_name="شروع استراحت")
    break_end = models.TimeField(default=time(13, 30), verbose_name="پایان استراحت")
    excluded_products = models.ManyToManyField(
        'Product',
        blank=True,
        verbose_name="محصولات ممنوعه",
        help_text="کارگر در زمان‌بندی این محصولات لحاظ نمی‌شود"
    )
    excluded_items = models.ManyToManyField(
        'OrderItem',
        blank=True,
        verbose_name="آیتم‌های ممنوعه",
        help_text="کارگر روی این آیتم‌های خاص کار نخواهد کرد"
    )

    def __str__(self):
        return f"{self.user.username} - {self.get_stage_display()}"

    class Meta:
        verbose_name = "پروفایل کارگر"
        verbose_name_plural = "پروفایل کارگران"


class ProductionLog(models.Model):
    STATION_CHOICES = STATION_CHOICES
    order_item = models.ForeignKey(OrderItem, on_delete=models.CASCADE, related_name='logs', verbose_name="آیتم سفارش")
    stage = models.CharField(max_length=50, choices=STATION_CHOICES, verbose_name="مرحله")
    user = models.ForeignKey(User, null=True, on_delete=models.SET_NULL, verbose_name="کاربر")
    notes = models.CharField(max_length=200, blank=True, verbose_name="یادداشت")
    created_at = PersianDateField(auto_now_add=True, verbose_name="تاریخ ثبت")

    class Meta:
        verbose_name = "گزارش تولید"
        verbose_name_plural = "گزارش‌های تولید"






class ProductionEvent(models.Model):
    EVENT_TYPES = [
        ('started', 'شروع'),
        ('done', 'اتمام'),
        ('reassigned', 'تغییر کارگر'),
        ('status_changed', 'تغییر وضعیت دستی'),
    ]
    task = models.ForeignKey(
        'ProductionTask', on_delete=models.CASCADE, related_name='events', verbose_name="تسک تولید"
    )
    order = models.ForeignKey('Order', on_delete=models.CASCADE, related_name='production_events', verbose_name="سفارش")
    order_item = models.ForeignKey(
        'OrderItem', null=True, blank=True, on_delete=models.SET_NULL,
        related_name='production_events', verbose_name="آیتم سفارش"
    )
    station_name = models.CharField(max_length=50, choices=STATION_CHOICES, verbose_name="ایستگاه")
    event_type = models.CharField(max_length=20, choices=EVENT_TYPES, verbose_name="نوع رویداد")
    quantity = models.PositiveIntegerField(default=0, verbose_name="تعداد در این رویداد")
    old_status = models.CharField(max_length=20, blank=True, verbose_name="وضعیت قبلی")
    new_status = models.CharField(max_length=20, blank=True, verbose_name="وضعیت جدید")
    old_worker = models.ForeignKey(
        User, null=True, blank=True, on_delete=models.SET_NULL,
        related_name='+', verbose_name="کارگر قبلی"
    )
    new_worker = models.ForeignKey(
        User, null=True, blank=True, on_delete=models.SET_NULL,
        related_name='+', verbose_name="کارگر جدید"
    )
    user = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, verbose_name="ثبت‌کننده")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="زمان ثبت")

    class Meta:
        verbose_name = "رویداد تولید"
        verbose_name_plural = "رویدادهای تولید"
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['order_item', 'station_name']),
            models.Index(fields=['task', 'created_at']),
            models.Index(fields=['event_type', 'created_at']),
        ]

    def __str__(self):
        return f"{self.get_event_type_display()} - تسک {self.task_id} - {self.created_at}"


# -------------------------------------------------------------------
#     هشدار تاخیر ایستگاه‌ها و پرسشنامهٔ دلیل تاخیر
# -------------------------------------------------------------------

class DelaySettings(models.Model):
    """تنظیمات تک‌نسخه‌ای هشدار تاخیر — فقط «حد روزها» و روشن/خاموش."""
    singleton_enforcer = models.CharField(
        max_length=1, default='a', unique=True, editable=False,
    )
    threshold_days = models.PositiveIntegerField(
        default=3, verbose_name="حد هشدار (روز)",
    )
    enabled = models.BooleanField(default=True, verbose_name="فعال")

    @classmethod
    def get_settings(cls):
        obj, _ = cls.objects.get_or_create(singleton_enforcer='a')
        return obj

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    def __str__(self):
        return f"حد هشدار تاخیر: {self.threshold_days} روز"

    class Meta:
        verbose_name = "تنظیمات تاخیر"
        verbose_name_plural = "تنظیمات تاخیر"


class DelayQuestion(models.Model):
    """سوال چندگزینه‌ای پرسشنامهٔ دلیل تاخیر — در ادمین قابل ویرایش."""
    text = models.CharField(max_length=300, verbose_name="متن سوال")
    options_text = models.TextField(verbose_name="گزینه‌ها (هر گزینه در یک خط)")
    is_active = models.BooleanField(default=True, verbose_name="فعال")
    order = models.PositiveIntegerField(default=0, verbose_name="ترتیب")

    @property
    def options(self):
        return [ln.strip() for ln in self.options_text.splitlines() if ln.strip()]

    def __str__(self):
        return self.text

    class Meta:
        ordering = ['order', 'id']
        verbose_name = "سوال تاخیر"
        verbose_name_plural = "سوال‌های تاخیر"


class DelayAlert(models.Model):
    """آیتمی که بیش از حد مجاز در یک ایستگاه مانده — یک رکورد به‌ازای (آیتم، ایستگاه)."""
    order_item = models.ForeignKey(
        OrderItem, on_delete=models.CASCADE,
        related_name='delay_alerts', verbose_name="آیتم سفارش",
    )
    stage = models.CharField(max_length=50, choices=STATION_CHOICES, verbose_name="ایستگاه")
    entered_at = PersianDateField(verbose_name="تاریخ ورود به ایستگاه")
    days_in_stage = models.PositiveIntegerField(default=0, verbose_name="روز در ایستگاه")
    is_resolved = models.BooleanField(default=False, verbose_name="پاسخ داده شده")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="زمان هشدار")

    def __str__(self):
        return f"{self.order_item} - {self.get_stage_display()} ({self.days_in_stage} روز)"

    class Meta:
        ordering = ['-created_at']
        verbose_name = "هشدار تاخیر"
        verbose_name_plural = "هشدارهای تاخیر"
        constraints = [
            models.UniqueConstraint(fields=['order_item', 'stage'], name='unique_delay_alert_item_stage'),
        ]


class DelayAnswer(models.Model):
    """پاسخ پرسشنامهٔ تاخیر — یک رکورد به‌ازای هر سوال یک هشدار."""
    alert = models.ForeignKey(
        DelayAlert, on_delete=models.CASCADE, related_name='answers', verbose_name="هشدار",
    )
    question = models.ForeignKey(
        DelayQuestion, null=True, blank=True, on_delete=models.SET_NULL,
        related_name='answers', verbose_name="سوال",
    )
    question_text = models.CharField(max_length=300, blank=True, verbose_name="متن سوال")
    selected_option = models.CharField(max_length=300, verbose_name="گزینه")
    note = models.TextField(blank=True, verbose_name="توضیح")
    answered_by = models.ForeignKey(
        User, null=True, on_delete=models.SET_NULL,
        related_name='delay_answers', verbose_name="پاسخ‌دهنده",
    )
    on_behalf = models.BooleanField(default=False, verbose_name="پاسخ به‌جای ایستگاه")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="زمان پاسخ")

    def __str__(self):
        return f"{self.alert} ← {self.selected_option}"

    class Meta:
        ordering = ['created_at']
        verbose_name = "پاسخ تاخیر"
        verbose_name_plural = "پاسخ‌های تاخیر"


class Notification(models.Model):
    """اعلان درون‌پنلی — هشدار تاخیر و پاسخ‌ها برای کارگر ایستگاه و سوپریوزر."""
    KINDS = [
        ('delay_warning', 'هشدار تاخیر'),
        ('delay_answer', 'پاسخ تاخیر'),
    ]
    recipient = models.ForeignKey(
        User, on_delete=models.CASCADE, related_name='notifications', verbose_name="گیرنده",
    )
    kind = models.CharField(max_length=20, choices=KINDS, verbose_name="نوع")
    message = models.TextField(verbose_name="متن")
    delay_alert = models.ForeignKey(
        DelayAlert, null=True, blank=True, on_delete=models.CASCADE,
        related_name='notifications', verbose_name="هشدار",
    )
    delay_answer = models.ForeignKey(
        DelayAnswer, null=True, blank=True, on_delete=models.CASCADE,
        related_name='notifications', verbose_name="پاسخ",
    )
    is_read = models.BooleanField(default=False, verbose_name="خوانده شده")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="زمان")

    def __str__(self):
        return f"{self.recipient.username} - {self.get_kind_display()}"

    class Meta:
        ordering = ['-created_at']
        verbose_name = "اعلان"
        verbose_name_plural = "اعلان‌ها"


class ProductionDefect(models.Model):
    """A damaged part reported at a production station, before rework is issued."""
    STATUS_CHOICES = [
        ('reported', 'ثبت شده'),
        ('material_requested', 'در انتظار مواد جایگزین'),
        ('rework_issued', 'مواد جایگزین تحویل شد'),
        ('closed', 'بسته شده'),
    ]
    task = models.ForeignKey(
        ProductionTask, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='defects', verbose_name='مرحله/تسک (اختیاری)'
    )
    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name='defects', verbose_name='سفارش')
    order_item = models.ForeignKey(OrderItem, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name='defects', verbose_name='آیتم سفارش')
    packaging_unit = models.ForeignKey(
        'PackagingUnit', null=True, blank=True, on_delete=models.SET_NULL,
        related_name='defects', verbose_name='واحد بسته‌بندی (بارکد یکتا)'
    )
    part = models.ForeignKey(Part, null=True, blank=True, on_delete=models.SET_NULL,
                             related_name='defects', verbose_name='قطعه آسیب‌دیده')
    color_part = models.CharField(max_length=20, choices=Color.PART_CHOICES, blank=True, verbose_name='بخش رنگی')
    quantity = models.PositiveIntegerField(default=1, verbose_name='تعداد خراب')
    description = models.TextField(verbose_name='شرح خرابی و اقدام لازم')
    status = models.CharField(max_length=30, choices=STATUS_CHOICES, default='reported', verbose_name='وضعیت')
    reported_by = models.ForeignKey(User, null=True, on_delete=models.SET_NULL,
                                    related_name='reported_defects', verbose_name='ثبت‌کننده')
    created_at = models.DateTimeField(auto_now_add=True, verbose_name='زمان ثبت')

    # ---- نیاز مواد جایگزین (موتور صف روزانه) ----
    # این چهار فیلد همان چیزی را نگه می‌دارند که قبلاً یک MaterialIssue
    # جداگانه برای هر خرابی می‌ساخت. حالا این نیاز مستقیماً به صف تحویل
    # روزانه می‌رود و از همان تحویل/بازگشت معمولی عبور می‌کند.
    material_raw_material = models.ForeignKey(
        'inventory.RawMaterial', null=True, blank=True, on_delete=models.PROTECT,
        related_name='defect_needs', verbose_name='مادهٔ جایگزین',
    )
    material_quantity = models.DecimalField(
        max_digits=12, decimal_places=2, null=True, blank=True,
        verbose_name='مقدار مادهٔ جایگزین',
    )
    material_worker = models.ForeignKey(
        User, null=True, blank=True, on_delete=models.SET_NULL,
        related_name='defect_material_needs', verbose_name='کارگرِ انجام‌دهندهٔ جبران',
    )
    material_work_date = models.DateField(
        null=True, blank=True, verbose_name='تاریخ کاریِ تحویل',
    )

    class Meta:
        verbose_name = 'خرابی تولید'
        verbose_name_plural = 'خرابی‌های تولید'
        ordering = ['-created_at']

    def __str__(self):
        return f'خرابی {self.quantity} عددی - سفارش {self.order_id}'

    @property
    def process_name(self):
        if self.task and self.task.painting_stage:
            return self.task.painting_stage.process.name

        item = self.packaging_unit.order_item if self.packaging_unit_id else self.order_item
        color_part = self.color_part or (self.task.color_part if self.task else '')
        if not item or not color_part:
            return None

        color_obj = item.ordercolor.filter(part=color_part).first()
        code = color_obj.code if color_obj and color_obj.code and color_obj.code != 'nan' else None
        if not code:
            from .utils import _parse_default_colors, get_painting_process_for_color
            code = _parse_default_colors(item.product).get(color_part)
            process = get_painting_process_for_color(code) if code else None
        else:
            from .utils import get_painting_process_for_color
            process = get_painting_process_for_color(code)
        return process.name if process else None


class PackagingUnit(models.Model):
    order_item = models.ForeignKey(OrderItem, on_delete=models.CASCADE, related_name='packaging_units')
    unit_number = models.PositiveIntegerField(verbose_name="شماره واحد")
    qr_code = models.ImageField(upload_to='qr/packaging/', blank=True, null=True, verbose_name="QR بسته‌بندی")
    
    # وضعیت بسته‌بندی
    is_packed = models.BooleanField(default=False, verbose_name="بسته‌بندی شده")
    packed_at = models.DateTimeField(null=True, blank=True, verbose_name="زمان بسته‌بندی")
    packed_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='packed_units', verbose_name="بسته‌بندی‌کننده")
    
    # وضعیت ارسال
    is_shipped = models.BooleanField(default=False, verbose_name="ارسال شده")
    shipped_at = models.DateTimeField(null=True, blank=True, verbose_name="زمان ارسال")
    shipped_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='shipped_units', verbose_name="ارسال‌کننده")
    # پیامک محموله پس از پایان بارگیری (وقفهٔ زمانی) با flush گروهی فرستاده می‌شود؛
    # این فیلد یعنی این واحد در یک پیامک محموله رفته است.
    sms_sent_at = models.DateTimeField(null=True, blank=True, verbose_name="زمان پیامک محموله")

    class Meta:
        unique_together = ('order_item', 'unit_number')
        verbose_name = "واحد بسته‌بندی"
        verbose_name_plural = "واحدهای بسته‌بندی و ارسال"

    def __str__(self):
        return f"بسته {self.unit_number} از {self.order_item}"

    def save(self, *args, **kwargs):
        is_new = self.pk is None
        super().save(*args, **kwargs)
        if not is_new:
            self.order_item.order.sync_shipping_status()

    def get_absolute_url(self):
        return reverse('scan_packaging_unit', args=[self.id])








class ShipmentLog(models.Model):
    packaging_unit = models.ForeignKey(
        PackagingUnit,
        on_delete=models.CASCADE,
        related_name='shipment_logs',
        verbose_name="بسته‌بندی"
    )
    plate_number = models.CharField(max_length=50, verbose_name="پلاک")
    shipped_at = models.DateTimeField(auto_now_add=True, verbose_name="زمان ارسال")
    shipped_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, verbose_name="ارسال‌کننده")
    delivery_notes = models.TextField(blank=True, verbose_name="یادداشت‌های تحویل")

    class Meta:
        verbose_name = "بارگیری"
        verbose_name_plural = "بارگیری"



# ===================== مدل‌های روند نقاشی =====================

class PaintingProcess(models.Model):
    name = models.CharField(max_length=100, verbose_name="نام روند")
    code = models.CharField(max_length=20, unique=True, verbose_name="کد روند")
    color_codes = models.JSONField(default=list, verbose_name="لیست کدهای رنگی مرتبط")
    is_active = models.BooleanField(default=True, verbose_name="فعال")
    description = models.TextField(blank=True, verbose_name="توضیحات")

    def __str__(self):
        return self.name

    class Meta:
        verbose_name = "روند نقاشی"
        verbose_name_plural = "روندهای نقاشی"


class PaintingStage(models.Model):
    SKILL_CHOICES = [
        ('painter', 'نقاش'),
        ('general', 'زیرکار'),
    ]
    process = models.ForeignKey(PaintingProcess, on_delete=models.CASCADE, related_name='stages')
    order = models.PositiveSmallIntegerField(verbose_name="ترتیب مرحله")
    name = models.CharField(max_length=100, verbose_name="نام مرحله")
    duration_minutes = models.PositiveIntegerField(verbose_name="زمان انجام (دقیقه)")
    drying_time_minutes = models.PositiveIntegerField(default=0, verbose_name="زمان خشک‌شدن (دقیقه)")
    required_skill = models.CharField(max_length=50, choices=SKILL_CHOICES, default='painter', verbose_name="مهارت مورد نیاز")

    class Meta:
        ordering = ['process', 'order']
        unique_together = ('process', 'order')
        verbose_name = "مرحله نقاشی"
        verbose_name_plural = "مراحل نقاشی"

    def __str__(self):
        return f"{self.process.name} - مرحله {self.order}: {self.name}"


class PaintingProcessMaterial(models.Model):
    """
    کاتالوگ مواد اولیه‌ی متعلق به یک روند نقاشی — بدون مقدار مصرف.
    فقط اعلام می‌کند «این روند اصولاً از این ماده استفاده می‌کند».
    مقدار واقعی مصرف همیشه در PaintingMaterialRequirement (سطح محصول+بخش رنگی)
    تعیین می‌شود. این دو مدل را هرگز ادغام نکن.
    """
    process = models.ForeignKey(
        'PaintingProcess',
        on_delete=models.CASCADE,
        related_name='catalog_materials',
        verbose_name="روند نقاشی",
    )
    raw_material = models.ForeignKey(
        'inventory.RawMaterial',
        on_delete=models.PROTECT,
        related_name='process_catalog_entries',
        verbose_name="مادة اولیه",
    )
    stage = models.ForeignKey(
        'PaintingStage',
        on_delete=models.CASCADE,
        related_name='catalog_materials',
        verbose_name="مرحله نقاشی",
        blank=True, null=True,
        help_text="اگر مشخص شود، این ماده فقط برای این مرحله در صف روزانه انبار ظاهر می‌شود."
    )
    is_color_variant = models.BooleanField(
        default=False,
        verbose_name="وابسته به کد رنگ سفارش",
        help_text="اگر فعال باشد، جنس واقعی ماده بر اساس کد رنگ سفارش انتخاب می‌شود؛ مقدار مصرف در PaintingMaterialRequirement ثابت می‌ماند.",
    )

    class Meta:
        verbose_name = "ماده اولیه کاتالوگ روند"
        verbose_name_plural = "مواد اولیه کاتالوگ روندها"
        unique_together = ('process', 'raw_material', 'stage')
        ordering = ['process__name', 'stage__order', 'raw_material__name']

    def __str__(self):
        stage_part = f" / {self.stage.name}" if self.stage else ""
        return f"{self.process.name}{stage_part} ← {self.raw_material.name}"


class PaintingMaterialRequirement(models.Model):
    """
    مقدار واقعی مصرف یک ماده اولیه‌ی متعلق به یک روند، برای یک (محصول + بخش رنگی + مرحله)
    مشخص. هم product و هم color_part و هم stage الزامی هستند — دیگر هیچ حالت پیش‌فرض/
    سراسری وجود ندارد؛ چون مثلاً مرحله زیرکار و مرحله روکش با اینکه از یک روند عبور
    می‌کنند، مقدار مصرف کاملاً متفاوتی دارند و نمی‌توان یک مقدار مشترک گذاشت.
    """
    process = models.ForeignKey(
        'PaintingProcess',
        on_delete=models.CASCADE,
        related_name='material_requirements',
        verbose_name="روند نقاشی",
    )
    stage = models.ForeignKey(
        'PaintingStage',
        on_delete=models.CASCADE,
        related_name='material_requirements',
        verbose_name="مرحله نقاشی",
        blank=True, null=True,
    )
    raw_material = models.ForeignKey(
        'inventory.RawMaterial',
        on_delete=models.PROTECT,
        related_name='painting_requirements',
        verbose_name="مادة اولیه",
    )
    product = models.ForeignKey(
        'Product',
        on_delete=models.CASCADE,
        related_name='painting_material_requirements',
        verbose_name="محصول",
    )
    color_part = models.CharField(
        max_length=20,
        choices=Color.PART_CHOICES,
        verbose_name="بخش رنگی",
    )
    consumption_per_unit = models.DecimalField(
        max_digits=10, decimal_places=3, default=0,
        verbose_name="مقدار مصرف به ازای هر واحد محصول",
    )

    class Meta:
        verbose_name = "فرمول مصرف مواد نقاشی"
        verbose_name_plural = "فرمول‌های مصرف مواد نقاشی"
        unique_together = ('process', 'stage', 'raw_material', 'product', 'color_part')
        ordering = ['product__name', 'color_part', 'process__name', 'stage__order', 'raw_material__name']

    def __str__(self):
        stage_name = self.stage.name if self.stage else "—"
        return f"{self.product} / {self.color_part} — {self.process.name} / {stage_name} ← {self.raw_material} ({self.consumption_per_unit})"


class PaintingColorMaterialVariant(models.Model):
    """
    ماده اولیه واقعی یک اسلات رنگ‌وابسته برای هر کد رنگ سفارش.
    مقدار مصرف روی PaintingMaterialRequirement تعریف می‌شود و در این مدل تکرار نمی‌شود.
    """
    process_material = models.ForeignKey(
        PaintingProcessMaterial,
        on_delete=models.CASCADE,
        related_name='color_variants',
        limit_choices_to={'is_color_variant': True},
        verbose_name="اسلات ماده کاتالوگ روند",
    )
    color_code = models.CharField(
        max_length=20,
        verbose_name="کد رنگ سفارش",
    )
    raw_material = models.ForeignKey(
        'inventory.RawMaterial',
        on_delete=models.PROTECT,
        related_name='painting_color_variants',
        verbose_name="ماده اولیه واقعی",
    )

    class Meta:
        verbose_name = "نگاشت کد رنگ به ماده اولیه"
        verbose_name_plural = "نگاشت‌های کد رنگ به ماده اولیه"
        unique_together = ('process_material', 'color_code')
        ordering = ['process_material__process__name', 'process_material__raw_material__name', 'color_code']

    def __str__(self):
        return f"{self.process_material} → {self.color_code}: {self.raw_material}"

    def get_color_code_display(self):
        from .utils import get_color_code_choices
        return dict(get_color_code_choices()).get(self.color_code, self.color_code)

    def clean(self):
        if self.process_material_id and not self.process_material.is_color_variant:
            raise ValidationError({
                'process_material': 'اسلات انتخاب‌شده به کد رنگ سفارش وابسته نیست.',
            })
        from .utils import get_color_code_choices
        valid_codes = {code for code, _ in get_color_code_choices()}
        if self.color_code and str(self.color_code) not in valid_codes:
            raise ValidationError({
                'color_code': 'کد رنگ نامعتبر است یا در تعریف‌های کد رنگ فعال نیست.',
            })

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)


class PaintingAssignmentRule(models.Model):
    """
    قوانین تخصیص دستی کارگران به مراحل نقاشی بر اساس رنگ و مرحله.
    این قوانین قبل از زمان‌بندی خودکار تنظیم می‌شوند و در الگوریتم
    زمان‌بندی برای ترجیح دادن، محدود کردن یا منع کردن کارگر مورد نظر استفاده می‌شوند.
    """
    RULE_TYPE_CHOICES = [
        ('priority', 'فقط اولویت‌دهی'),
        ('exclusive', 'محدودکننده'),
        ('exclusion', 'منع‌کننده'),
    ]
    worker = models.ForeignKey(
        WorkerProfile,
        on_delete=models.CASCADE,
        verbose_name="کارگر",
        related_name='assignment_rules'
    )
    painting_stage = models.ForeignKey(
        'PaintingStage',
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        verbose_name="مرحله نقاشی (اختیاری)"
    )
    color_codes = models.JSONField(
        null=True,
        blank=True,
        verbose_name="کدهای رنگ",
        help_text="لیست کدهای رنگی که این قانون برای آن‌ها اعمال می‌شود (خالی = همه رنگ‌ها)"
    )
    process = models.ForeignKey(
        PaintingProcess,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        verbose_name="روند نقاشی (اختیاری)",
        help_text="محدود کردن مرحله به یک روند خاص"
    )
    rule_type = models.CharField(
        max_length=20,
        choices=RULE_TYPE_CHOICES,
        default='priority',
        verbose_name="نوع قانون",
        help_text="فقط اولویت‌دهی، محدودکننده (کارگر فقط همین تسک‌ها را بگیرد) یا منع‌کننده"
    )
    priority = models.IntegerField(
        default=100,
        verbose_name="اولویت",
        help_text="عدد بالاتر = اولویت بیشتر در زمان‌بندی (فقط برای نوع اولویت‌دهی)"
    )
    is_active = models.BooleanField(
        default=True,
        verbose_name="فعال"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "قانون تخصیص کارگر"
        verbose_name_plural = "قوانین تخصیص کارگر"
        ordering = ['-priority', 'worker']

    def __str__(self):
        parts = []
        if self.painting_stage:
            parts.append(str(self.painting_stage))
        if self.color_codes:
            parts.append(f"رنگ‌های {', '.join(self.color_codes)}")
        type_label = dict(self.RULE_TYPE_CHOICES).get(self.rule_type, self.rule_type)
        return f"{self.worker} [{type_label}] ← {' + '.join(parts)}"


def create_paint_tasks(tasks_list, order, quantity, process, base_step, order_item, color_part=''):
    """ایجاد تسک‌های نقاشی برای یک قطعه/آیتم و افزودن به task_list."""
    from .models import ProductionTask

    stages = process.stages.all().order_by('order')
    for idx, stage in enumerate(stages, start=1):
        tasks_list.append(
            ProductionTask(
                order=order,
                part=None,
                station_name='paint',
                step_order=base_step + idx,
                quantity=quantity,
                status='pending' if idx == 1 else 'waiting',
                painting_stage=stage,
                order_item=order_item,
                color_part=color_part,
            )
        )



class Holiday(models.Model):
    """
    تعطیلات رسمی و روزهای غیرکاری
    """
    date = models.DateField(
        unique=True,
        verbose_name="تاریخ میلادی",
        help_text="تاریخ دقیق تعطیلی (میلادی)"
    )
    description = models.CharField(
        max_length=200,
        blank=True,
        verbose_name="مناسبت"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "تعطیلی"
        verbose_name_plural = "تعطیلات"
        ordering = ['date']

    def __str__(self):
        return f"{self.date} - {self.description}" if self.description else str(self.date)
