"""پیامک محمولهٔ ماشین برای نماینده — با جزئیات برگهٔ ترخیص کالا.

یک ماشین با «پلاک» شناخته می‌شود: واحدی که در ایستگاه ارسال با پلاک X اسکن
می‌شود روی ماشین X بار می‌رود. بارگیری یک ماشین به دو راه «تمام شده» فرض
می‌شود و پیامکش می‌رود:

۱) پایان دستی: دکمهٔ «پایان بارگیری» پایین گزارش ارسال‌شده‌ها با فیلتر پلاک
   و تاریخ (shipment_load_finish) که همان لحظه فقط محمولهٔ همان پلاک و همان
   روز را flush می‌کند — بدون انتظار. معلق‌های روزهای قبل با همان پلاک در
   پیامک امروز نمی‌آیند؛ آن‌ها از گزارشِ روزِ خودشان یا با flush پس‌زمینه
   (با تاریخ درست خودشان) ارسال می‌شوند.

۲) وقفهٔ زمانی: از آخرین اسکنِ آن (نماینده + پلاک + روز) وقفه‌ای بگذرد که
   کارگر ماشین دیگری را شروع کرده یا بار را رها کرده است. طول وقفه اولویتی
   دارد: مقدار صریح تابع > «وقفهٔ پایان بارگیری» در ادمین (تنظیمات پیامک)
   > SMS_FLUSH_IDLE_MINUTES در .env (پیش‌فرض ۱۰ دقیقه). سرویس flush
   (کامند flush_shipment_sms، هر ۵ دقیقه با cron) و هر اسکن تازه گروه‌های
   وقفه‌گذشته را پیدا و ارسال می‌کنند.

در هر دو حالت برای هر نمایندهٔ آن محموله یک پیامک جمعی می‌فرستد که متنش همان
ستون‌های «برگه ترخیص کالا» است: پلاک، تاریخ شمسی، شماره سفارش، عنوان کالا،
تعداد، رنگ، نام مشتری و توضیحات.

نشانهٔ «در پیامک محموله رفته» بودن هر واحد فیلد PackagingUnit.sms_sent_at است.
ردیف‌هایی که ارسالشان ناموفق بوده علامت نمی‌خورند و در flush بعدی دوباره
تلاش می‌شوند.
"""
from datetime import timedelta

import jdatetime
from django.conf import settings
from django.utils import timezone

from product.models import PackagingUnit
from sms.models import SmsSettings
from sms.services import resolve_sms_config, send_sms

# بیشینهٔ ردیف‌های سند در یک پیامک و طول کل متن
MAX_ROWS = 20
MAX_CHARS = 2500


def sms_brand_header():
    """سربرگ برند پیامک — از نام حقوقی/نام سایت در تنظیمات سایت."""
    try:
        from storefront.models import SiteSettings
        s = SiteSettings.objects.first()
        if s:
            return f'{s.display_legal_name} — ارسال سفارش'
    except Exception:
        pass
    return 'ارسال سفارش'


def representative_phone(rep):
    """شمارهٔ موبایل نماینده از پروفایل؛ خالی یعنی ثبت نشده."""
    try:
        return rep.store_profile.phone
    except Exception:  # noqa: BLE001 — نماینده بدون پروفایل
        return ''


def _unit_row(unit):
    """یک ردیف به سبک جدول برگهٔ ترخیص: (شماره سفارش، عنوان کالا، رنگ، مشتری، توضیحات)."""
    item = unit.order_item
    order = item.order
    product = item.product

    title = ''
    if product is not None:
        if product.category:
            title = f'{product.category.name} '
        title += product.name
    title = title.strip() or '—'

    number = str(order.number or order.id) if order else '—'
    customer = order.customer.name if getattr(order, 'customer', None) else '—'
    notes = (item.notes or '').strip()[:60]

    return number, title, item.color_summary, customer, notes


def build_shipment_message(units, plate=''):
    """متن پیامک با همان جزئیات برگهٔ ترخیص کالا."""
    first = units[0]
    shipped_at = first.shipped_at or timezone.now()
    jalali = jdatetime.date.fromgregorian(date=timezone.localtime(shipped_at).date())

    lines = [sms_brand_header(),
             f'تاریخ: {jalali.strftime("%Y/%m/%d")}']
    plate_txt = (plate or '').strip()
    if plate_txt:
        lines.append(f'پلاک: {plate_txt}')

    # گروه‌بندی مثل جدول برگهٔ ترخیص (هر سطر = سفارش/محصول/رنگ یکسان، شمارش واحدها)
    rows = {}
    row_order = []
    for unit in units:
        key = _unit_row(unit)
        if key not in rows:
            rows[key] = 0
            row_order.append(key)
        rows[key] += 1

    lines.append('------------------')
    for number, title, color, customer, notes in row_order[:MAX_ROWS]:
        lines.append(f'سفارش {number} — {title} | تعداد: {rows[(number, title, color, customer, notes)]}')
        lines.append(f'رنگ: {color} | مشتری: {customer}')
        if notes:
            lines.append(f'توضیحات: {notes}')
    if len(row_order) > MAX_ROWS:
        lines.append(f'و {len(row_order) - MAX_ROWS} مورد دیگر…')

    message = '\n'.join(lines)
    if len(message) > MAX_CHARS:
        message = message[:MAX_CHARS - 1] + '…'
    return message


def _unit_plate(unit):
    """پلاک ماشین این واحد از لاگ محموله؛ بدون لاگ = خالی."""
    log = unit.shipment_logs.first()
    return (log.plate_number or '').strip() if log else ''


def pending_shipment_groups():
    """واحدهای ارسال‌شدهٔ بدون پیامک را بر اساس (نماینده، پلاک، روز شمسی) گروه می‌کند.

    خروجی: (groups, no_rep_units) — groups دیکشنری از
    (نماینده، پلاک، روز شمسی) به فهرست واحدها؛ no_rep_units واحدهای سفارش
    بدون نماینده که هرگز پیامک نمی‌گیرند.
    """
    units = list(
        PackagingUnit.objects
        .filter(is_shipped=True, sms_sent_at__isnull=True)
        .select_related(
            'order_item__order__user',
            'order_item__order__customer',
            'order_item__product__category',
        )
        .prefetch_related('shipment_logs')
        .order_by('shipped_at', 'id')
    )
    groups = {}
    no_rep_units = []
    for unit in units:
        rep = unit.order_item.order.user
        if rep is None:
            no_rep_units.append(unit)
            continue
        shipped_local = timezone.localtime(unit.shipped_at) if unit.shipped_at else timezone.localtime()
        day = jdatetime.date.fromgregorian(date=shipped_local.date())
        key = (rep, _unit_plate(unit), day)
        groups.setdefault(key, []).append(unit)
    return groups, no_rep_units


def resolve_flush_idle_minutes():
    """وقفهٔ پایان بارگیری: تنظیم ادمین > متغیر محیطی > پیش‌فرض ۱۰ دقیقه."""
    admin_value = SmsSettings.get_settings().flush_idle_minutes
    if admin_value:
        return admin_value
    return getattr(settings, 'SMS_FLUSH_IDLE_MINUTES', 10)


def pending_units_count(plate='', day=None):
    """تعداد واحدهای ارسال‌شدهٔ بدون پیامک.

    با پلاک فقط محمولهٔ همان پلاک و با day (میلادی) فقط محمولهٔ همان روز
    شمرده می‌شود؛ دکمهٔ پایان بارگیری در گزارشِ فیلترشده (پلاک + تاریخ)
    معلق‌های روزهای قبل با همان پلاک را نمی‌شمارد. بدون محدودیت یعنی همهٔ
    موارد باز.
    """
    pending = PackagingUnit.objects.filter(is_shipped=True, sms_sent_at__isnull=True)
    plate = (plate or '').strip()
    if plate:
        pending = pending.filter(shipment_logs__plate_number=plate).distinct()
    if day is not None:
        pending = pending.filter(shipped_at__date=day)
    return pending.count()


def send_pending_shipment_sms(idle_minutes=None, plate=None, day=None):
    """ارسال پیامک محمولهٔ گروه‌هایی که وقفهٔ بارگیری‌شان گذشته است.

    plate فقط محمولهٔ همان پلاک و day (میلادی) فقط محمولهٔ همان روز را flush
    می‌کند (دکمهٔ پایان بارگیری در گزارش فیلترشده: پلاک + تاریخ)؛ None یعنی
    بی‌محدودیت — معلق‌های روزهای قبل با همان پلاک در فراخوانی روزِ دیگر
    نمی‌آیند. خروجی: ردیف‌های SmsLog. واحدهای هر گروه فقط پس از ارسال موفق
    یا ارسال‌نشدهٔ قطعی (مثلاً بدون شماره) علامت می‌خورند؛ ناموفق‌ها برای
    تلاش دوباره بی‌علامت می‌مانند.
    """
    if idle_minutes is None:
        idle_minutes = resolve_flush_idle_minutes()
    plate_scope = (plate or '').strip()
    try:
        backend, _, _ = resolve_sms_config()
    except Exception:
        backend = (getattr(settings, 'SMS_BACKEND', 'disabled') or '').strip().lower() or 'disabled'
    if backend in ('', 'disabled'):
        return []  # پیامک فعال نیست؛ هیچ‌چیز علامت نمی‌خورد تا بعداً ارسال شود

    now = timezone.now()
    cutoff = now - timedelta(minutes=idle_minutes)
    logs = []
    to_mark = []

    groups, no_rep_units = pending_shipment_groups()
    to_mark.extend(no_rep_units)  # بدون نماینده: بی‌صدا علامت بخور تا هر flush تکرار نشوند

    for (rep, group_plate, group_day), group_units in groups.items():
        if plate_scope and group_plate.strip() != plate_scope:
            continue  # فقط محمولهٔ پلاک خواسته‌شده (دکمهٔ پایان بارگیری)
        if day is not None and group_day.togregorian() != day:
            continue  # فقط محمولهٔ همان روز؛ معلق‌های روزهای قبل با همین پلاک نمی‌آیند
        last_shipped = max((u.shipped_at or now) for u in group_units)
        if last_shipped > cutoff:
            continue  # هنوز در حال بارگیری است
        message = build_shipment_message(group_units, plate=group_plate)
        log = send_sms(representative_phone(rep), message,
                       ref='ship-plate-{}'.format(group_plate.strip() or '-'))
        if log.status in ('sent', 'skipped'):
            to_mark.extend(group_units)
        logs.append(log)

    if to_mark:
        PackagingUnit.objects.filter(
            pk__in=[u.id for u in to_mark]).update(sms_sent_at=now)
    return logs
