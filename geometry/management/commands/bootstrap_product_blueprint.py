# -*- coding: utf-8 -*-
"""ساخت پیش‌نویس نقشهٔ هندسی محصول از آرشیو سوراخکاری + BOM (فاز ۲ — M2).

آرشیو scx خوانده می‌شود، با BOM تطبیق (بارکد قطعی / ابعاد فقط پیشنهادی)،
نقش‌ها از هندسه تشخیص، اسمبل r55، اتصال‌ها از تلاقی سوراخ‌ها — و همه به
یک سند پیش‌نویس (بازنگری origin=bootstrap) تبدیل می‌شود. نسخهٔ تأییدشده
دست نمی‌خورد.

اجرا:
    python manage.py bootstrap_product_blueprint --product-id 1
    python manage.py bootstrap_product_blueprint --product-id 1 --approve
    python manage.py bootstrap_product_blueprint --product-id 1 --dry-run
"""

from argparse import ArgumentParser

from django.core.management.base import BaseCommand, CommandError

from geometry.services import (RevisionError, bootstrap_product_blueprint,
                               get_definition)
from product.models import Product


class Command(BaseCommand):
    help = ('ساخت پیش‌نویس نقشهٔ هندسی از آرشیو سوراخکاری + BOM '
            '(بدون دست‌زدن به نسخهٔ تأییدشده)')

    def add_arguments(self, parser: ArgumentParser):
        parser.add_argument('--product-id', type=int, required=True)
        parser.add_argument('--approve', action='store_true',
                            help='در صورت سلامت solve، همان پیش‌نویس را تأیید کن')
        parser.add_argument('--dry-run', action='store_true',
                            help='فقط تحلیل و گزارش؛ بدون ذخیره')

    def handle(self, *args, **options):
        try:
            p = Product.objects.get(pk=options['product_id'])
        except Product.DoesNotExist:
            raise CommandError('محصول یافت نشد')
        try:
            if options['dry_run']:
                from product.drill_archive import analyze
                from geometry.core.assemble import blueprint_from_analysis
                from geometry.services import _archive_sha_map, _bom_row_map
                analysis = analyze(p)
                if analysis is None:
                    raise CommandError('فایل scx در آرشیو نیست')
                doc, report = blueprint_from_analysis(
                    analysis, sha256_map=_archive_sha_map(analysis),
                    bom_row_map=_bom_row_map(p))
            else:
                report, errors = bootstrap_product_blueprint(
                    p, approve=options['approve'])
                doc = None
                if errors:
                    self.stderr.write('خطاهای اسکیما:')
                    for e in errors:
                        self.stderr.write(f"  {e['where']}: {e['message']}")
        except RevisionError as e:
            raise CommandError(str(e))
        b = report['bounds']
        self.stdout.write(self.style.SUCCESS(
            f"بوت‌استرپ «{p.name}»: {report['n_parts']} قطعه "
            f"({report['n_approved_parts']} تأییدشده) · "
            f"{report['n_joints']} اتصال "
            f"({report['n_approved_joints']} تأییدشده) · "
            f"بدنه {b['w']:g}×{b['h']:g}×{b['d']:g}"))
        if report['ambiguity']:
            self.stdout.write(self.style.WARNING(
                f'{len(report["ambiguity"])} قطعه فقط با ابعاد تطبیق خورده '
                '(proposed — نیاز به تأیید طراح):'))
            for a in report['ambiguity']:
                cands = '، '.join(f"{c['name']} ({c['size']})"
                                  for c in a['candidates']) or '—'
                self.stdout.write(f"  {a['name']} ← فایل {a['file']} | کاندیدها: {cands}")
        if report['unmatched_files']:
            self.stdout.write(self.style.WARNING(
                'فایل بدون قطعهٔ BOM: ' + '، '.join(report['unmatched_files'])))
        if report['open_channels']:
            self.stdout.write(self.style.WARNING(
                f"{len(report['open_channels'])} کانال بی‌پایه (اتصال نشده)"))
        if options['dry_run']:
            self.stdout.write('حالت آزمایشی — چیزی ذخیره نشد.')
        else:
            self.stdout.write(f"بازنگری شمارهٔ {report['revision']} به‌عنوان "
                              'پیش‌نویس ذخیره شد.')
            if options['approve']:
                if report.get('approved'):
                    self.stdout.write(self.style.SUCCESS('و تأیید شد.'))
                else:
                    self.stdout.write(self.style.WARNING(
                        'تأیید انجام نشد: ' + report.get('approve_error', '')))
