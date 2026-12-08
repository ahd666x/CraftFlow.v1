"""گزارش وضعیت دیتابیس و پوشهٔ داده — برای تشخیص «اطلاعات گم‌شده».

مسیر دیتابیس به متغیر محیطی SELVI_DATA_DIR وابسته است؛ اگر برنامه یا migrate
با متغیر متفاوتی اجرا شده باشد، یک db.sqlite3 تازه و خالی ساخته می‌شود و داده
قبلی «گم‌شده» به نظر می‌رسد در حالی که فایلش سر جای دیگری است. این کامند
مسیر واقعی، حجم/زمان فایل و شمارش رکوردهای کلیدی را نشان می‌دهد و با --find
همهٔ فایل‌های دیتابیس احتمالی روی سیستم را با تاریخ و حجم پیدا می‌کند.
"""
import os
import time
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand

# ریشه‌های احتمالی جست‌وجوی فایل دیتابیس در --find
FIND_ROOTS = ('/srv/selvi', '/srv', '/home', '/root', '/tmp', 'C:/selvi', 'D:/selvi')


def _prune(name):
    """پوشه‌های سنگین/بی‌ربط در پیمایش درخت فایل."""
    return name in ('.git', 'node_modules', 'venv', '.venv', '__pycache__', 'staticfiles', 'static')


class Command(BaseCommand):
    help = 'نمایش مسیر واقعی دیتابیس، حجم/زمان فایل، شمارش رکوردها؛ با --find جست‌وجوی همهٔ دیتابیس‌های موجود'

    def add_arguments(self, parser):
        parser.add_argument(
            '--find', action='store_true',
            help='جست‌وجوی فایل‌های db.sqlite3 در مسیرهای پرتکرار سیستم')

    def handle(self, *args, **options):
        db_path = Path(settings.DATABASES['default']['NAME'])
        env_data_dir = os.environ.get('SELVI_DATA_DIR', '')

        self.stdout.write(self.style.MIGRATE_HEADING('== مسیر دیتابیسِ در حال استفاده =='))
        self.stdout.write(f'SELVI_DATA_DIR env : {env_data_dir or "(خالی — استفاده از پیش‌فرض مخزن)"}')
        self.stdout.write(f'پوشهٔ داده (DATA_DIR): {settings.DATA_DIR}')
        self.stdout.write(f'فایل دیتابیس        : {db_path}')
        if db_path.exists():
            stat = db_path.stat()
            self.stdout.write(f'حجم                 : {stat.st_size / 1024:.0f} KB')
            self.stdout.write(f'آخرین تغییر         : {time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(stat.st_mtime))}')
        else:
            self.stdout.write(self.style.WARNING('فایل دیتابیس وجود ندارد! (اولین اجرا با این مسیر)'))
        for suffix in ('-wal', '-shm'):
            side = Path(str(db_path) + suffix)
            if side.exists():
                self.stdout.write(f'فایل جانبی{suffix:5} : {side} ({side.stat().st_size / 1024:.0f} KB)')

        self.stdout.write('')
        self.stdout.write(self.style.MIGRATE_HEADING('== شمارش رکوردهای کلیدی همین دیتابیس =='))
        self._count(('auth.User', 'کاربران'))
        self._count(('product.Customer', 'مشتریان'))
        self._count(('product.Order', 'سفارش‌ها'))
        self._count(('product.OrderItem', 'اقلام سفارش'))
        self._count(('product.PackagingUnit', 'واحدهای بسته‌بندی'))
        self._count(('product.ShipmentLog', 'لاگ‌های بارگیری'))
        self._count(('sms.SmsLog', 'پیامک‌ها'))
        self._count(('instructions.WorkInstruction', 'دستورالعمل‌های کاری'))

        if options['find']:
            self.stdout.write('')
            self.stdout.write(self.style.MIGRATE_HEADING('== همهٔ فایل‌های دیتابیس پیدا شده روی سیستم =='))
            self._find()

    def _count(self, target_label):
        """شمارش امن یک مدل؛ نبود جدول هم خطای مرگبار نیست."""
        target, label = target_label
        try:
            from django.apps import apps
            model = apps.get_model(target)
            n = model._default_manager.count()
            self.stdout.write(f'{label:25}: {n}')
        except Exception as exc:
            self.stdout.write(f'{label:25}: — ({exc.__class__.__name__})')

    def _find(self):
        """جست‌وجوی db.sqlite3 (و بکاپ‌های pre-deploy) در ریشه‌های پرتکرار."""
        seen_roots, seen_files = [], set()
        candidates = list(FIND_ROOTS)
        # مخزن فعلی و والدش همیشه جست‌وجو شوند (هر جا که باشند)
        base = Path(settings.BASE_DIR)
        candidates += [str(base), str(base.parent), str(base / 'data'), os.getcwd()]
        for root in candidates:
            root_path = Path(root)
            if not root_path.exists() or root_path in seen_roots:
                continue
            seen_roots.append(root_path)
            depth_limit = len(root_path.parts) + 5
            for dirpath, dirnames, filenames in os.walk(root_path):
                if len(Path(dirpath).parts) > depth_limit:
                    dirnames[:] = []
                    continue
                dirnames[:] = [d for d in dirnames if not _prune(d)]
                for name in filenames:
                    full = Path(dirpath) / name
                    if name == 'db.sqlite3' or (name.endswith('.sqlite3') and 'backup' in dirpath.lower()):
                        try:
                            resolved = full.resolve()
                            if resolved in seen_files:
                                continue
                            seen_files.add(resolved)
                            stat = full.stat()
                            self.stdout.write(
                                f'{full}  ({stat.st_size / 1024:.0f} KB، '
                                f'{time.strftime("%Y-%m-%d %H:%M", time.localtime(stat.st_mtime))})')
                        except OSError:
                            pass
