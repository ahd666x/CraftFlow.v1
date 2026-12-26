import os
import tempfile
from pathlib import Path

from django.test import TestCase, override_settings
from django.conf import settings
from django.contrib.auth.models import User


class Batch2A5SettingsTests(TestCase):
    def test_allowed_hosts_no_wildcard(self):
        self.assertNotIn('*', settings.ALLOWED_HOSTS)

    def test_media_protected_anonymous_redirects(self):
        response = self.client.get('/media/test.png')
        self.assertIn(response.status_code, (302, 301))

    def test_media_protected_authenticated_404(self):
        user = User.objects.create_user('user_a5', password='testpass')
        self.client.login(username='user_a5', password='testpass')
        response = self.client.get('/media/nonexistent_file_99a8b7c6.png')
        self.assertEqual(response.status_code, 404)

    def test_storages_configured_correctly(self):
        self.assertIn('staticfiles', settings.STORAGES)
        self.assertEqual(
            settings.STORAGES['staticfiles']['BACKEND'],
            'whitenoise.storage.CompressedStaticFilesStorage'
        )
        self.assertIn('default', settings.STORAGES)
        self.assertEqual(
            settings.STORAGES['default']['BACKEND'],
            'django.core.files.storage.FileSystemStorage'
        )

    def test_media_root_uses_env_or_default(self):
        # Either from env or the gateway default — must exist as a string path
        self.assertIsInstance(settings.MEDIA_ROOT, str)
        self.assertTrue(len(settings.MEDIA_ROOT) > 0)


class ProtectedMediaAccessTests(TestCase):
    """سرو /media/: پیشوندهای فروشگاه عمومی، بقیهٔ فایل‌های تولیدی پشت ورود."""

    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user('media_user', password='testpass')

    def setUp(self):
        self._tmp = tempfile.mkdtemp(prefix='cf-media-')
        for rel in ('product_images/pub.png', 'cnc_derived/secret.cnc'):
            p = Path(self._tmp) / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(b'x')

    def _media(self, path):
        return self.client.get(f'/media/{path}')

    def test_public_product_image_open_anonymously(self):
        with override_settings(MEDIA_ROOT=self._tmp):
            response = self._media('product_images/pub.png')
            self.assertEqual(response.status_code, 200)

    def test_cnc_file_requires_login(self):
        with override_settings(MEDIA_ROOT=self._tmp):
            response = self._media('cnc_derived/secret.cnc')
            self.assertIn(response.status_code, (302, 301))
            self.assertTrue('/accounts/login/' in response.url)

    def test_cnc_file_served_after_login(self):
        self.client.login(username='media_user', password='testpass')
        with override_settings(MEDIA_ROOT=self._tmp):
            response = self._media('cnc_derived/secret.cnc')
            self.assertEqual(response.status_code, 200)

    def test_prefix_bypass_with_dots_is_blocked(self):
        # «product_images/../cnc_derived/secret.cnc» نباید از allowlist عبور کند.
        response = self._media('product_images/../cnc_derived/secret.cnc')
        self.assertIn(response.status_code, (302, 301))
