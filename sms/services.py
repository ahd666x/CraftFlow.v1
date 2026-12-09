"""سرویس ارسال پیامک — با ثبت همیشگی در SmsLog.

بک‌اند فعال با اولویت «تنظیمات ادمین (SmsSettings) > متغیر محیطی
SMS_BACKEND > پیش‌فرض disabled» انتخاب می‌شود:
- disabled: فقط در دیتابیس ثبت می‌شود (پیش‌فرض؛ تا وقتی سرویس‌دهنده تنظیم نشده).
- test:     مثل sent ثبت می‌شود ولی شبکه‌ای رخ نمی‌دهد (برای تست و توسعه).
- console:  متن روی خروجی استاندارد چاپ می‌شود (اجرا در محیط توسعه).
- kavenegar:ارسال واقعی با REST کاوه‌نگار (کلید/خط از ادمین یا .env).
- smsir:    ارسال واقعی با REST سرویس SMS.ir (کلید/خط از ادمین یا .env).

send_sms هیچ‌وقت استثنا پرتاب نمی‌کند تا مسیر اصلی (مثلاً ثبت ارسال سفارش)
به‌خاطر پیامک شکست نخورد.
"""
import logging

import requests
from django.conf import settings

from .models import SmsLog, SmsSettings

logger = logging.getLogger(__name__)

# تبدیل ارقام فارسی/عربی به لاتین برای پاک‌سازی شماره
_FA_DIGITS = str.maketrans('۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩', '01234567890123456789')

_MAX_MESSAGE_CHARS = 1000  # کاوه‌نگار پیام‌های بلند را خودش قطعه‌بندی می‌کند
_KAVENEGAR_TIMEOUT = 10
_SMSIR_TIMEOUT = 10


def normalize_receptor(raw):
    """پاک‌سازی شمارهٔ گیرنده؛ خروجی خالی یعنی شمارهٔ نامعتبر."""
    if not raw:
        return ''
    digits = str(raw).translate(_FA_DIGITS)
    digits = ''.join(ch for ch in digits if ch.isdigit())
    if not digits:
        return ''
    if digits.startswith('98'):
        digits = '0' + digits[2:]
    elif not digits.startswith('0'):
        digits = '0' + digits
    if len(digits) < 10 or len(digits) > 15:
        return ''
    return digits


def resolve_sms_config():
    """بک‌اند و اعتبارنامهٔ فعال پیامک را برمی‌گرداند: (backend, api_key, sender).

    اولویت هر مقدار: تنظیمات ادمین (SmsSettings) > متغیر محیطی (.env) >
    پیش‌فرض. برای بک‌اندهای بدون اعتبارنامه، دو مقدار آخر خالی است؛
    خطای خواندن تنظیمات ادمین هم مرگبار نیست.
    """
    admin = None
    try:
        admin = SmsSettings.get_settings()
    except Exception:
        logger.warning('خواندن تنظیمات پیامک ادمین شکست خورد؛ fallback به .env', exc_info=True)
    admin_backend = (getattr(admin, 'backend', '') or '').strip().lower()
    if not admin_backend:
        backend = (getattr(settings, 'SMS_BACKEND', '') or '').strip().lower() or 'disabled'
    else:
        backend = admin_backend
    if backend == 'kavenegar':
        api_key = ((getattr(admin, 'kavenegar_api_key', '') or '').strip()
                   or (getattr(settings, 'KAVENEGAR_API_KEY', '') or '').strip())
        sender = ((getattr(admin, 'kavenegar_sender', '') or '').strip()
                  or (getattr(settings, 'KAVENEGAR_SENDER', '') or '').strip())
    elif backend == 'smsir':
        api_key = ((getattr(admin, 'smsir_api_key', '') or '').strip()
                   or (getattr(settings, 'SMSIR_API_KEY', '') or '').strip())
        sender = ((getattr(admin, 'smsir_sender', '') or '').strip()
                  or (getattr(settings, 'SMSIR_SENDER', '') or '').strip())
    else:
        api_key = sender = ''
    return backend, api_key, sender


def send_sms(receptor_raw, message, *, ref=''):
    """ارسال پیامک با ثبت همیشگی نتیجه در SmsLog؛ هرگز استثنا پرتاب نمی‌کند."""
    try:
        backend, api_key, sender = resolve_sms_config()
    except Exception:
        backend = (getattr(settings, 'SMS_BACKEND', 'disabled') or 'disabled').strip().lower() or 'disabled'
        api_key = sender = ''
    log = SmsLog(
        receptor=normalize_receptor(receptor_raw),
        message=(message or '').strip(),
        backend=backend,
        ref=ref or '',
    )
    try:
        if not log.message:
            log.status, log.error = 'skipped', 'متن پیام خالی است.'
        elif not log.receptor:
            log.status, log.error = 'skipped', 'شمارهٔ موبایل گیرنده ثبت نشده است.'
        elif backend == 'kavenegar':
            _send_kavenegar(log, api_key=api_key, sender=sender)
        elif backend == 'smsir':
            _send_smsir(log, api_key=api_key, sender=sender)
        elif backend == 'console':
            print(f'[SMS] {log.receptor}: {log.message}')
            log.status = 'sent'
        elif backend == 'test':
            log.status, log.provider_ref = 'sent', 'test'
        else:
            log.status, log.error = 'skipped', 'سرویس پیامک تنظیم نشده است (SMS_BACKEND).'
    except Exception as exc:  # noqa: BLE001 — هیچ خطایی نباید مسیر اصلی را بشکند
        log.status, log.error = 'failed', str(exc)[:500]
        logger.warning('sms send failed ref=%s: %s', log.ref, log.error)
    log.save()
    return log


def _send_kavenegar(log, *, api_key, sender):
    """ارسال واقعی با REST کاوه‌نگار؛ نتیجه را روی log می‌نویسد."""
    if not api_key:
        log.status, log.error = 'failed', 'کلید API کاوه‌نگار تنظیم نشده است (ادمین یا .env).'
        return
    params = {'receptor': log.receptor, 'message': log.message[:_MAX_MESSAGE_CHARS]}
    if sender:
        params['sender'] = sender
    response = requests.post(
        f'https://api.kavenegar.com/v1/{api_key}/sms/send.json',
        params=params,
        timeout=_KAVENEGAR_TIMEOUT,
    )
    payload = response.json()
    return_status = payload.get('return', {}).get('status')
    if return_status == 200:
        entries = payload.get('entries') or [{}]
        log.status = 'sent'
        log.provider_ref = str(entries[0].get('messageid', '') or '')
    else:
        log.status = 'failed'
        log.error = 'کاوه‌نگار: {}'.format(
            payload.get('return', {}).get('message') or response.status_code)


def _send_smsir(log, *, api_key, sender):
    """ارسال واقعی با REST سرویس SMS.ir (متد bulk)؛ نتیجه را روی log می‌نویسد."""
    if not api_key:
        log.status, log.error = 'failed', 'کلید API سرویس SMS.ir تنظیم نشده است (ادمین یا .env).'
        return
    if not sender:
        log.status, log.error = 'failed', 'خط ارسال سرویس SMS.ir تنظیم نشده است (ادمین یا .env).'
        return
    response = requests.post(
        'https://api.sms.ir/v1/send/bulk',
        headers={'X-API-KEY': api_key, 'Content-Type': 'application/json'},
        json={
            'lineNumber': sender,
            'messageText': log.message[:_MAX_MESSAGE_CHARS],
            'mobiles': [log.receptor],
        },
        timeout=_SMSIR_TIMEOUT,
    )
    payload = response.json()
    if payload.get('status') == 1:
        # messageIds می‌تواند شناسهٔ واقعی یا 0/None باشد؛ 0 یعنی لیست سیاه
        message_id = ((payload.get('data') or {}).get('messageIds') or [None])[0]
        if message_id:
            log.status, log.provider_ref = 'sent', str(message_id)
        else:
            log.status = 'failed'
            log.error = 'SMS.ir: شمارهٔ گیرنده در لیست سیاه است یا ارسال نشد.'
    else:
        log.status = 'failed'
        log.error = 'SMS.ir: {}'.format(payload.get('message') or response.status_code)
