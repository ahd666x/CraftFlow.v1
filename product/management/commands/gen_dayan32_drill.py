# -*- coding: utf-8 -*-
"""تولید فایل‌های سوراخ‌کاری کمد دایان۳۲ برای هر ابعاد دلخواه.

مثال:
    python manage.py gen_dayan32_drill --out /tmp/drill
    python manage.py gen_dayan32_drill --out /tmp/drill --width 40 --height 220 --depth 65
(ابعاد بر حسب سانتی‌متر؛ خروجی scx + CUT + connections.json)
"""
from django.core.management.base import BaseCommand

from product.drillgen import Dayan32Params, write_output


class Command(BaseCommand):
    help = 'تولید scx/CUT/مانیفست اتصال‌های دایان۳۲ برای ابعاد دلخواه'

    def add_arguments(self, parser):
        parser.add_argument('--out', required=True, help='پوشهٔ خروجی')
        parser.add_argument('--width', type=float, default=32.0,
                            help='پهنای جلو (سانتی‌متر)')
        parser.add_argument('--height', type=float, default=200.0,
                            help='ارتفاع (سانتی‌متر)')
        parser.add_argument('--depth', type=float, default=60.0,
                            help='عمق (سانتی‌متر)')
        parser.add_argument('--fid', default='32.60.200', help='پیشوند بارکد')

    def handle(self, *args, **opts):
        p = Dayan32Params(W=opts['width'] * 10, H=opts['height'] * 10,
                          D=opts['depth'] * 10)
        path = write_output(opts['out'], p, opts['fid'])
        self.stdout.write(self.style.SUCCESS(
            f'فایل‌ها در {opts["out"]} نوشته شد — مانیفست اتصال‌ها: {path}'))
