"""تست‌های r39 — برند یکپارچه از تنظیمات سایت (دکارو).

سه چیز را تضمین می‌کند:
  ۱. هیچ «سلوی»ی در قالب‌ها/CSS/JS باقی نمانده باشد (نگهبان برند).
  ۲. صفحات کلیدی نام سایت را از SiteSettings بخوانند نه هاردکد.
  ۳. پیشوند فایل‌های ماشین CNC/CUT و سربرگ پیامک از تنظیمات بیاید.
"""
from pathlib import Path

from django.test import RequestFactory, TestCase

from cutting.filenames import output_filename
from product.sms_notifications import sms_brand_header
from storefront.models import SiteSettings

BASE_DIR = Path(__file__).resolve().parent.parent.parent

# دایرکتوری‌هایی که نگهبان برند اسکن می‌کند (قالب‌ها + CSS/JS خودمان)
BRAND_SCAN_DIRS = [
    BASE_DIR / 'product' / 'templates',
    BASE_DIR / 'storefront' / 'templates',
    BASE_DIR / 'storefront' / 'static',
    BASE_DIR / 'inventory' / 'templates',
    BASE_DIR / 'cutting' / 'templates',
    BASE_DIR / 'cutting' / 'static',
    BASE_DIR / 'cnc_resizer' / 'templates',
    BASE_DIR / 'cnc_resizer' / 'static',
    BASE_DIR / 'accounts' / 'templates',
    BASE_DIR / 'instructions' / 'templates',
    BASE_DIR / 'sms' / 'templates',
    BASE_DIR / 'static' / 'selvi',
]
BRAND_SCAN_SUFFIXES = {'.html', '.css', '.js'}
BANNED = ('سلوی', 'SELVI CHOOB', 'selvichoob')


class BrandGuardTests(TestCase):
    """هیچ نام برند قدیمی در فایل‌های رابط کاربری باقی نمانده باشد."""

    def test_no_old_brand_in_templates_and_assets(self):
        offenders = []
        for scan_dir in BRAND_SCAN_DIRS:
            if not scan_dir.exists():
                continue
            for path in scan_dir.rglob('*'):
                if path.suffix not in BRAND_SCAN_SUFFIXES or not path.is_file():
                    continue
                content = path.read_text(encoding='utf-8', errors='replace')
                for banned in BANNED:
                    if banned in content:
                        offenders.append(f'{path.relative_to(BASE_DIR)}: «{banned}»')
        self.assertEqual(
            offenders, [],
            'نام برند قدیمی هنوز در این فایل‌ها هاردکد است: ' + '؛ '.join(offenders),
        )


class BrandFromSettingsTests(TestCase):
    """نام سایت/حقوقی در صفحات و خروجی‌ها از SiteSettings می‌آید."""

    def _settings(self, **kwargs):
        return SiteSettings.objects.create(
            site_name=kwargs.pop('site_name', 'برند تست'),
            singleton_enforcer='a',
            **kwargs,
        )

    def test_login_page_shows_site_name(self):
        self._settings()
        response = self.client.get('/accounts/login/')
        self.assertEqual(response.status_code, 200)
        # نام برند از تنظیمات می‌آید و نام قدیمی هیچ‌جا دیده نمی‌شود
        self.assertContains(response, 'برند تست')
        self.assertNotContains(response, 'سلوی')

    def test_panel_shell_injects_theme_and_brand(self):
        from django.template.loader import render_to_string

        s = self._settings()
        request = RequestFactory().get('/')
        html = render_to_string('_base_shell.html', {'site_settings': s}, request=request)
        # عنوان پیش‌فرض پوستهٔ مشترک = نام سایت
        self.assertIn('برند تست', html)
        # تزریق تم رنگی (فاز ۲) — پالت رنگ سایت در همهٔ پنل‌ها
        self.assertIn('<style id="site-theme">', html)
        self.assertIn('--primary-600:', html)

    def test_sms_brand_header_uses_legal_name(self):
        self._settings(legal_name='مبلمان نمونه')
        self.assertEqual(sms_brand_header(), 'مبلمان نمونه — ارسال سفارش')

    def test_sms_brand_header_falls_back_to_site_name(self):
        self._settings(site_name='فروشگاه الف', legal_name='')
        self.assertEqual(sms_brand_header(), 'فروشگاه الف — ارسال سفارش')

    def test_machine_filename_prefix_from_settings(self):
        self._settings(machine_file_prefix='Dekaro')
        self.assertEqual(
            output_filename(['386'], 1, 'CUT', 'CUT'),
            'Dekaro_Order-386_Program-01_CUT.CUT',
        )

    def test_machine_filename_falls_back_to_selvi(self):
        # بدون رکورد تنظیمات، همان پیشوند پیش‌فرض کارگاه می‌ماند
        self.assertEqual(
            output_filename(['386'], 1, 'CUT', 'CUT'),
            'Selvi_Order-386_Program-01_CUT.CUT',
        )
