"""سرویس ارسال پیامک — با ثبت همیشگی در SmsLog.

بک‌اند از تنظیمات SMS_BACKEND خوانده می‌شود:
- disabled: فقط در دیتابیس ثبت می‌شود (پیش‌فرض؛ تا وقتی سرویس‌دهنده تنظیم نشده).
- test:     مثل sent ثبت می‌شود ولی شبکه‌ای رخ نمی‌دهد (برای تست و توسعه).
- console:  متن روی خروجی استاندارد چاپ می‌شود (اجرا در محیط توسعه).
- kavenegar:ارسال واقعی با REST کاوه‌نگار (KAVENEGAR_API_KEY و KAVENEGAR_SENDER).

send_sms هیچ‌وقت استثنا پرتاب نمی‌کند تا مسیر اصلی (مثلاً ثبت ارسال سفارش)
به‌خاطر پیامک شکست نخورد.
"""
import logging

import requests
from django.conf import settings

from .models import SmsLog

logger = logging.getLogger(__name__)

# تبدیل ارقام فارسی/عربی به لاتین برای پاک‌سازی شماره
_FA_DIGITS = str.maketrans('۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩', '01234567890123456789')

_MAX_MESSAGE_CHARS = 1000  # کاوه‌نگار پیام‌های بلند را خودش قطعه‌بندی می‌کند
_KAVENEGAR_TIMEOUT = 10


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


def send_sms(receptor_raw, message, *, ref=''):
    """ارسال پیامک با ثبت همیشگی نتیجه در SmsLog؛ هرگز استثنا پرتاب نمی‌کند."""
    backend = getattr(settings, 'SMS_BACKEND', 'disabled')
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
            _send_kavenegar(log)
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


def _send_kavenegar(log):
    """ارسال واقعی با REST کاوه‌نگار؛ نتیجه را روی log می‌نویسد."""
    api_key = getattr(settings, 'KAVENEGAR_API_KEY', '')
    if not api_key:
        log.status, log.error = 'failed', 'KAVENEGAR_API_KEY تنظیم نشده است.'
        return
    params = {'receptor': log.receptor, 'message': log.message[:_MAX_MESSAGE_CHARS]}
    sender = getattr(settings, 'KAVENEGAR_SENDER', '')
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
