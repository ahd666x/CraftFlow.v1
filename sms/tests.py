"""تست سرویس پیامک: پاک‌سازی شماره، رفتار بک‌اندها و ثبت همیشگی در SmsLog."""
from unittest import mock

from django.test import TestCase, override_settings

from .models import SmsLog
from .services import normalize_receptor, send_sms


class NormalizeReceptorTests(TestCase):
    def test_plain_number_unchanged(self):
        self.assertEqual(normalize_receptor('09121234567'), '09121234567')

    def test_persian_digits_and_spaces(self):
        self.assertEqual(normalize_receptor('۰۹۱۲ ۱۲۳ ۴۵۶۷'), '09121234567')

    def test_plus98_prefix(self):
        self.assertEqual(normalize_receptor('+989121234567'), '09121234567')
        self.assertEqual(normalize_receptor('989121234567'), '09121234567')

    def test_without_leading_zero(self):
        self.assertEqual(normalize_receptor('9121234567'), '09121234567')

    def test_garbage_returns_empty(self):
        self.assertEqual(normalize_receptor('abc'), '')
        self.assertEqual(normalize_receptor('123'), '')
        self.assertEqual(normalize_receptor(''), '')


@override_settings(SMS_BACKEND='test')
class SendSmsBackendTests(TestCase):
    def test_test_backend_records_sent(self):
        log = send_sms('09121234567', 'سلام', ref='t1')
        self.assertEqual(log.status, 'sent')
        self.assertEqual(log.receptor, '09121234567')
        self.assertEqual(log.backend, 'test')
        self.assertEqual(SmsLog.objects.count(), 1)

    def test_disabled_backend_records_skipped(self):
        with override_settings(SMS_BACKEND='disabled'):
            log = send_sms('09121234567', 'سلام')
        self.assertEqual(log.status, 'skipped')
        self.assertIn('تنظیم نشده', log.error)

    def test_missing_receptor_records_skipped(self):
        log = send_sms('', 'سلام')
        self.assertEqual(log.status, 'skipped')
        self.assertIn('شماره', log.error)

    def test_garbage_receptor_records_skipped(self):
        log = send_sms('بدون-شماره', 'سلام')
        self.assertEqual(log.status, 'skipped')

    def test_empty_message_records_skipped(self):
        log = send_sms('09121234567', '   ')
        self.assertEqual(log.status, 'skipped')

    def test_never_raises_even_on_backend_crash(self):
        with override_settings(SMS_BACKEND='kavenegar', KAVENEGAR_API_KEY=''):
            log = send_sms('09121234567', 'سلام')
        self.assertEqual(log.status, 'failed')


@override_settings(SMS_BACKEND='kavenegar', KAVENEGAR_API_KEY='test-key', KAVENEGAR_SENDER='')
class KavenegarBackendTests(TestCase):
    def _mock_response(self, payload, status_code=200):
        response = mock.Mock()
        response.status_code = status_code
        response.json.return_value = payload
        return response

    @mock.patch('sms.services.requests.post')
    def test_success_records_sent_with_provider_ref(self, post):
        post.return_value = self._mock_response({
            'return': {'status': 200, 'message': 'تایید شد'},
            'entries': [{'messageid': 12345, 'status': 1}],
        })
        log = send_sms('09121234567', 'سفارش شما ارسال شد', ref='ship-unit-1')
        self.assertEqual(log.status, 'sent')
        self.assertEqual(log.provider_ref, '12345')
        _, kwargs = post.call_args
        self.assertEqual(kwargs['params']['receptor'], '09121234567')
        self.assertIn('سفارش', kwargs['params']['message'])
        self.assertNotIn('sender', kwargs['params'])

    @mock.patch('sms.services.requests.post')
    def test_api_error_records_failed(self, post):
        post.return_value = self._mock_response({
            'return': {'status': 418, 'message': 'درخواست نامعتبر است'},
        })
        log = send_sms('09121234567', 'سلام')
        self.assertEqual(log.status, 'failed')
        self.assertIn('کاوه‌نگار', log.error)

    @mock.patch('sms.services.requests.post')
    def test_network_error_records_failed(self, post):
        post.side_effect = ConnectionError('timeout')
        log = send_sms('09121234567', 'سلام')
        self.assertEqual(log.status, 'failed')

    @mock.patch('sms.services.requests.post')
    def test_sender_included_when_configured(self, post):
        post.return_value = self._mock_response({
            'return': {'status': 200}, 'entries': [{}],
        })
        with override_settings(KAVENEGAR_SENDER='10008663'):
            send_sms('09121234567', 'سلام')
        _, kwargs = post.call_args
        self.assertEqual(kwargs['params']['sender'], '10008663')


class SmsSettingsTests(TestCase):
    """تنظیمات پیامک: Singleton ادمین و اولویت آن بر متغیر محیطی."""

    def test_get_settings_creates_singleton_once(self):
        from .models import SmsSettings
        first = SmsSettings.get_settings()
        second = SmsSettings.get_settings()
        self.assertEqual(first.pk, second.pk)
        self.assertEqual(SmsSettings.objects.count(), 1)
        # خالی یعنی «از .env خوانده شود»
        self.assertIsNone(first.flush_idle_minutes)

    def test_admin_value_wins_over_env(self):
        from product.sms_notifications import resolve_flush_idle_minutes
        from .models import SmsSettings
        obj = SmsSettings.get_settings()
        obj.flush_idle_minutes = 45
        obj.save()
        with override_settings(SMS_FLUSH_IDLE_MINUTES=10):
            self.assertEqual(resolve_flush_idle_minutes(), 45)

    def test_env_used_when_admin_blank(self):
        from product.sms_notifications import resolve_flush_idle_minutes
        from .models import SmsSettings
        self.assertIsNone(SmsSettings.get_settings().flush_idle_minutes)
        with override_settings(SMS_FLUSH_IDLE_MINUTES=30):
            self.assertEqual(resolve_flush_idle_minutes(), 30)
        self.assertEqual(resolve_flush_idle_minutes(), 10)  # پیش‌فرض
