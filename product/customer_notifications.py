"""پیامک وضعیت سفارش به مشتری — چهار رویداد چرخهٔ عمر سفارش.

مشتریِ فروشگاه تا قبل از این هیچ اطلاعی از وضعیت سفارشش نمی‌گرفت؛ تنها
پیامک موجود، پیامک محمولهٔ ماشین برای نماینده بود (sms_notifications.py).
این ماژول همان زیرساخت (sms.services.send_sms + SmsLog) را برای مشتری
بازاستفاده می‌کند و در چهار رویداد پیامک می‌فرستد:

  paid      — پرداخت آنلاین موفق (payments._finish_payment)
  cod       — ثبت سفارش درب‌منزل؛ تولید شروع می‌شود ولی پول هنگام تحویل
              (payments.payment_verify، شاخهٔ cash_on_delivery)
  shipped   — همهٔ واحدهای بسته‌بندی سفارش بارگیری شدند (Order.sync_shipping_status)
  delivered — ادمین تحویل به مشتری را تأیید کرد (Order.save اولین بار)

هر رویداد فقط یک‌بار پیامک می‌فرستد: تابع ارسال با مرجع
``customer-<رویداد>-<شناسه سفارش>`` در SmsLog دیده‌بانی می‌شود؛ اگر برای
این سفارش قبلاً «sent» ثبت شده باشد دوباره نمی‌رود، ولی «failed» اجازهٔ
تلاش دوباره دارد (رویداد بعدی یا فراخوانی تکراری همان رویداد).

جای قالب‌ها در تنظیمات پیامک ادمین است (SmsSettings) و هر رویداد قالب
مستقلی دارد؛ خالی کردن قالب یعنی همان رویداد خاموش شود. کلید اصلی
``customer_notify_enabled`` هم همهٔ آن‌ها را یک‌جا قطع/وصل می‌کند.

هیچ تابعی در این ماژول استثنا پرتاب نمی‌کند تا مسیر اصلی (پرداخت،
بارگیری، ثبت تحویل) هرگز به‌خاطر پیامک شکست نخورد.
"""
import logging

from django.db import transaction

from sms.models import SmsLog, SmsSettings
from sms.services import send_sms

logger = logging.getLogger(__name__)

# مهلت ثبت درخواست مرجوعی (روز) — یک منبع حقیقت با storefront.returns_views
RETURN_WINDOW_DAYS = 7


def _sms_brand():
    """برند سربرگ پیامک — همان نام حقوقی که پیامک محمولهٔ نماینده استفاده می‌کند."""
    try:
        from storefront.models import SiteSettings
        s = SiteSettings.objects.first()
        if s:
            return (s.display_legal_name or '').strip()
    except Exception:  # noqa: BLE001 — بدون تنظیمات سایت هم پیامک بی‌برند می‌رود
        pass
    return ''


def _format_amount(value):
    """مبلغ با جداکنندهٔ هزارگان؛ None یعنی سفارش بدون مبلغ ثبت‌شده."""
    try:
        return f'{int(value):,}'
    except (TypeError, ValueError):
        return '0'


def _order_number(order):
    """شمارهٔ نمایشی سفارش: شمارهٔ رسمی یا شناسه."""
    return str(order.number or order.id)


def _customer_phone(order):
    """موبایل مشتری: تلفن رکورد مشتری، وگرنه موبایل پروفایل خریدار."""
    phone = ''
    customer = getattr(order, 'customer', None)
    if customer is not None:
        phone = (customer.phone or '').strip()
    if not phone and order.user is not None:
        try:
            phone = (order.user.store_profile.phone or '').strip()
        except Exception:  # noqa: BLE001 — کاربر بدون پروفایل فروشگاه
            phone = ''
    return phone


def render_customer_template(template, order):
    """جاگذاری محل‌ها در قالب ادمین.

    جای‌گذاری‌ها متن سادهٔ {name} هستند (نه format) تا قالب ادمین با
    آکولاد ناشناخته هرگز خطا ندهد و متن اصلی دست‌نخورده بماند.
    """
    values = {
        '{brand}': _sms_brand(),
        '{name}': (getattr(order.customer, 'name', '') or 'مشتری').strip(),
        '{order_no}': _order_number(order),
        '{amount}': _format_amount(order.final_amount or order.total_amount),
        '{tracking_code}': (order.tracking_code or '').strip() or '—',
        '{return_days}': str(RETURN_WINDOW_DAYS),
    }
    text = template or ''
    for key, value in values.items():
        text = text.replace(key, value)
    return text.strip()


def _already_sent(ref):
    """آیا برای این مرجع قبلاً ارسال موفق ثبت شده است؟ (سپر ارسال تکراری)"""
    return SmsLog.objects.filter(ref=ref, status='sent').exists()


# کلید قالب هر رویداد روی SmsSettings
_EVENT_TEMPLATE_FIELD = {
    'paid': 'customer_tpl_paid',
    'cod': 'customer_tpl_cod',
    'shipped': 'customer_tpl_shipped',
    'delivered': 'customer_tpl_delivered',
}


def _notify(event, order):
    """ارسال یک رویداد با سپر تکرار؛ خروجی SmsLog یا None.

    هیچ‌وقت استثنا پرتاب نمی‌کند — شکست پیامک نباید مسیر اصلی را بشکند.
    قالب از تنظیمات ادمین خوانده می‌شود؛ قالب خالی یعنی همان رویداد خاموش.
    """
    try:
        settings = SmsSettings.get_settings()
        if not settings.customer_notify_enabled:
            return None
        text = (getattr(settings, _EVENT_TEMPLATE_FIELD[event]) or '').strip()
        if not text:
            return None
        ref = f'customer-{event}-{order.id}'
        if _already_sent(ref):
            return None
        message = render_customer_template(text, order)
        return send_sms(_customer_phone(order), message, ref=ref)
    except Exception:  # noqa: BLE001
        logger.warning('ارسال پیامک مشتری (%s، سفارش %s) شکست خورد', event, order.id, exc_info=True)
        return None


# ---- چهار رویداد عمومی — از هر جای کد قابل فراخوانی‌اند ----

def notify_order_paid(order):
    """پرداخت آنلاین موفق — سفارش وارد خط تولید شد."""
    return _notify('paid', order)


def notify_order_cod(order):
    """ثبت سفارش درب‌منزل — تولید شروع، پرداخت هنگام تحویل."""
    return _notify('cod', order)


def notify_order_shipped(order):
    """همهٔ واحدهای سفارش بارگیری شد — سفارش ارسال است."""
    return _notify('shipped', order)


def notify_order_delivered(order):
    """تحویل به مشتری تأیید شد."""
    return _notify('delivered', order)


# ---- قلاب‌های امن تراکنش — پس از commit دیتابیس اجرا می‌شوند ----

def schedule_notify(event, order):
    """ثبت اطلاع‌رسانی برای بعد از commit تراکنش جاری.

    فراخوانندها (پرداخت، sync ارسال، ثبت تحویل) گاهی داخل transaction.atomic
    هستند؛ ارسال پیامک باید فقط وقتی رخ دهد که تغییر وضعیت واقعاً ذخیره شده
    (نه اینکه تراکنش بعداً rollback شود). در حالت autocommit بلافاصله اجرا می‌شود.
    """
    func = {
        'paid': notify_order_paid,
        'cod': notify_order_cod,
        'shipped': notify_order_shipped,
        'delivered': notify_order_delivered,
    }[event]
    transaction.on_commit(lambda: func(order))
