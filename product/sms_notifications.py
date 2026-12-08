"""پیامک ارسال سفارش به نماینده — با جزئیات برگهٔ ترخیص کالا.

متن پیامک همان ستون‌های «برگه ترخیص کالا» (reports/delivery_note.html) را
دارد: شماره سفارش، عنوان کالا، تعداد، رنگ، نام مشتری و توضیحات + پلاک و
تاریخ شمسی. واحدها بر اساس نمایندهٔ سفارش (order.user) گروه می‌شوند و به
هر نماینده یک پیامک می‌رود.
"""
import jdatetime
from django.utils import timezone

from sms.services import send_sms

# بیشینهٔ ردیف‌های سند در یک پیامک و طول کل متن
MAX_ROWS = 8
MAX_CHARS = 1200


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

    lines = ['صنایع چوبی سلوی — ارسال سفارش',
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


def send_shipment_sms(units, plate='', ref=''):
    """به نمایندهٔ هر سفارشِ تازه‌ارسال‌شده یک پیامک می‌دهد؛ خروجی: ردیف‌های SmsLog.

    فقط سفارش‌هایی که نماینده دارند پیامک می‌گیرند؛ بدون شماره هم در SmsLog
    با وضعیت skipped ثبت می‌شود تا در ادمین قابل پیگیری باشد.
    """
    groups = {}
    for unit in units:
        rep = getattr(unit.order_item.order, 'user', None)
        if rep is None:
            continue
        groups.setdefault(rep, []).append(unit)

    logs = []
    for rep, rep_units in groups.items():
        message = build_shipment_message(rep_units, plate=plate)
        logs.append(send_sms(representative_phone(rep), message, ref=ref))
    return logs
