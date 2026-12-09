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


class SmsConfigResolutionTests(TestCase):
    """اولویت تنظیمات ادمین بر متغیرهای محیطی برای بک‌اند و کلیدهای API."""

    def test_admin_backend_and_creds_win_over_env(self):
        """تعویض سرویس‌دهنده از ادمین بدون ری‌استارت: کاوه‌نگارِ env کنار می‌رود."""
        from .models import SmsSettings
        from .services import resolve_sms_config
        obj = SmsSettings.get_settings()
        obj.backend = 'smsir'
        obj.smsir_api_key = 'admin-key'
        obj.smsir_sender = '30004505000017'
        obj.save()
        with override_settings(SMS_BACKEND='kavenegar',
                               KAVENEGAR_API_KEY='env-key',
                               KAVENEGAR_SENDER='2000660110'):
            self.assertEqual(
                resolve_sms_config(), ('smsir', 'admin-key', '30004505000017'))

    def test_env_used_when_admin_blank(self):
        from .models import SmsSettings
        from .services import resolve_sms_config
        SmsSettings.get_settings()  # همهٔ فیلدها خالی
        with override_settings(SMS_BACKEND='kavenegar',
                               KAVENEGAR_API_KEY='env-key',
                               KAVENEGAR_SENDER='2000660110'):
            self.assertEqual(
                resolve_sms_config(), ('kavenegar', 'env-key', '2000660110'))

    def test_admin_creds_win_with_env_backend(self):
        from .models import SmsSettings
        from .services import resolve_sms_config
        obj = SmsSettings.get_settings()
        obj.kavenegar_api_key = 'admin-key'
        obj.save()
        with override_settings(SMS_BACKEND='kavenegar',
                               KAVENEGAR_API_KEY='env-key'):
            backend, api_key, sender = resolve_sms_config()
        self.assertEqual((backend, api_key, sender), ('kavenegar', 'admin-key', ''))

    def test_send_sms_uses_admin_backend_without_env(self):
        """ارسال با بک‌اند انتخابی ادمین حتی وقتی .env غیرفعال است."""
        from .models import SmsSettings
        obj = SmsSettings.get_settings()
        obj.backend = 'test'
        obj.save()
        with override_settings(SMS_BACKEND='disabled'):
            log = send_sms('09121234567', 'سلام')
        self.assertEqual(log.status, 'sent')
        self.assertEqual(log.backend, 'test')

    def test_backend_is_lowercased_in_log(self):
        from .services import resolve_sms_config
        with override_settings(SMS_BACKEND='KAVENEGAR'):
            backend, _, _ = resolve_sms_config()
        self.assertEqual(backend, 'kavenegar')


@override_settings(SMS_BACKEND='smsir', SMSIR_API_KEY='ir-key', SMSIR_SENDER='30004505000017')
class SmsIrBackendTests(TestCase):
    """بک‌اند SMS.ir: REST send/bulk با هدر X-API-KEY و پاسخ status==1."""

    def _mock_response(self, payload, status_code=200):
        response = mock.Mock()
        response.status_code = status_code
        response.json.return_value = payload
        return response

    @mock.patch('sms.services.requests.post')
    def test_success_records_sent_with_message_id(self, post):
        post.return_value = self._mock_response({
            'status': 1, 'message': 'موفق',
            'data': {'packId': '2b99e63c', 'messageIds': [86522023], 'cost': 2.0},
        })
        log = send_sms('09121234567', 'سفارش شما ارسال شد', ref='ship-plate-1')
        self.assertEqual(log.status, 'sent')
        self.assertEqual(log.provider_ref, '86522023')
        self.assertEqual(log.backend, 'smsir')
        _, kwargs = post.call_args
        self.assertEqual(kwargs['headers']['X-API-KEY'], 'ir-key')
        self.assertEqual(kwargs['json']['lineNumber'], '30004505000017')
        self.assertEqual(kwargs['json']['mobiles'], ['09121234567'])
        self.assertIn('سفارش', kwargs['json']['messageText'])

    @mock.patch('sms.services.requests.post')
    def test_api_error_records_failed(self, post):
        post.return_value = self._mock_response(
            {'status': 401, 'message': 'کلید API معتبر نیست'})
        log = send_sms('09121234567', 'سلام')
        self.assertEqual(log.status, 'failed')
        self.assertIn('SMS.ir', log.error)
        self.assertIn('کلید', log.error)

    @mock.patch('sms.services.requests.post')
    def test_blacklisted_number_records_failed(self, post):
        post.return_value = self._mock_response({
            'status': 1, 'data': {'messageIds': [0]},
        })
        log = send_sms('09121234567', 'سلام')
        self.assertEqual(log.status, 'failed')
        self.assertIn('لیست سیاه', log.error)

    @mock.patch('sms.services.requests.post')
    def test_network_error_records_failed(self, post):
        post.side_effect = ConnectionError('timeout')
        log = send_sms('09121234567', 'سلام')
        self.assertEqual(log.status, 'failed')

    @override_settings(SMSIR_SENDER='')
    def test_missing_sender_records_failed_without_http_call(self):
        with mock.patch('sms.services.requests.post') as post:
            log = send_sms('09121234567', 'سلام')
        self.assertEqual(log.status, 'failed')
        self.assertIn('خط ارسال', log.error)
        post.assert_not_called()
