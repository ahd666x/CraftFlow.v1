# -*- coding: utf-8 -*-
"""بازسازی BOM کمد دایان ۳۲ از روی فایل‌های CUT واقعی کارگاه.

فهرست برش واقعی (melamin.CUT و 3mm.CUT — UTF-16) خوانده می‌شود و با ردیف‌های
BOM محصول سنجیده می‌شود؛ سپس:

* ردیف‌های ناموجود در CUT (مثلاً ردیف‌های کشویی اشتباه) حذف می‌شوند؛
* قطعه‌های CUT بدون ردیف BOM اضافه می‌شوند؛
* «قانون تغییر اندازه» هر ردیف طبق محور درست اصلاح می‌شود (میلی‌متر؛
  length_diff = تغییر پهنا، width_diff = تغییر عمق، height_diff = تغییر ارتفاع):
    وادار     ۲۰۰۰×۶۰۰ : length + height_diff ; width + width_diff
    درب       ۱۹۴۰×۳۲۰ : length + height_diff ; width + length_diff
    کفه        ۶۰۰×۲۸۸ : length + width_diff ; width + length_diff
    سقف        ۲۸۸×۶۰۰ : length + length_diff ; width + width_diff
    طبقه       ۵۸۱×۲۸۸ : length + width_diff ; width + length_diff
    پشت‌بند    ۲۸۸×۲۵۰ : length + length_diff
    پاسنگ      ۲۸۸×۶۰  : length + length_diff
    پشت کار   ۱۹۲۴×۳۰۴ : length + height_diff ; width + length_diff
* نقش نمای سه‌بعدی هر ردیف صریح ست می‌شود؛
* خانوادهٔ سوراخ‌کاری روشن و فایل‌ها بازتولید می‌شوند.

اجرا:
    python manage.py rebuild_dayan32_bom --product-id 1 \
        --cut-dir /path/to/cut [--dry-run]
"""

from __future__ import annotations

import os
import re
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from product.drill_store import DRILL_FAMILY_DAYAN32, regenerate
from product.models import Material, Part, Product, ProductBOM

# ابعاد (طول قطعه، عرض قطعه) → (نام، قانون اندازه، نقش سه‌بعدی، ضخامت)
RULES = {
    (2000.0, 600.0): ('وادار', 'length + height_diff ; width + width_diff',
                      'panel_v', 16),
    (1940.0, 320.0): ('درب', 'length + height_diff ; width + length_diff',
                      'door', 16),
    (600.0, 288.0): ('کفه', 'length + width_diff ; width + length_diff',
                     'bottom', 16),
    (288.0, 600.0): ('سقف', 'length + length_diff ; width + width_diff',
                     'top', 16),
    (581.0, 288.0): ('طبقه', 'length + width_diff ; width + length_diff',
                     'shelf', 16),
    (288.0, 250.0): ('پشت\u200cبند', 'length + length_diff', 'back', 16),
    (288.0, 60.0): ('پاسنگ', 'length + length_diff', 'post', 16),
    (1924.0, 304.0): ('پشت کار', 'length + height_diff ; width + length_diff',
                      'back', 3),
}


# نگاشت با ابعاد مرتب‌شده (چون فایل CUT ممکن است قطعه را چرخانده ثبت کند؛
# مثلاً سقف ۲۸۸×۶۰۰ در لیست برش به‌صورت ۶۰۰×۲۸۸ است) — برای شمارش
SORTED_RULES = {}
for _k, _v in RULES.items():
    SORTED_RULES.setdefault(tuple(sorted(_k[:2])) + (_v[3],), []).append(_v)


def read_cut_text(path):
    """متن فایل CUT (اول UTF-16 مثل فایل واقعی، بعد بقیه)."""
    for enc in ('utf-16', 'utf-8-sig', 'utf-8'):
        try:
            return open(path, encoding=enc).read()
        except (UnicodeError, UnicodeDecodeError):
            continue
    raise CommandError(f'کدگذاری فایل {path} خوانده نشد')


def parse_cut(path):
    """فایل CUT واقعی → فهرست (طول، عرض) قطعه‌ها به ترتیب فایل."""
    text = read_cut_text(path)
    shapes = []
    for m in re.finditer(r'<Shape\s+Name="\d+" X="([\d.]+)" Y="([\d.]+)"',
                         text):
        shapes.append((float(m.group(1)), float(m.group(2))))
    if not shapes:
        raise CommandError(f'هیچ قطعه‌ای در {path} خوانده نشد')
    return shapes


class Command(BaseCommand):
    help = 'بازسازی BOM دایان۳۲ از فایل‌های CUT واقعی + اصلاح قوانین اندازه'

    def add_arguments(self, parser):
        parser.add_argument('--product-id', type=int, required=True)
        parser.add_argument('--cut-dir', default='',
                            help='پوشهٔ حاوی melamin.CUT و 3mm.CUT')
        parser.add_argument('--dry-run', action='store_true',
                            help='فقط گزارش؛ تغییری ذخیره نمی‌شود')

    def handle(self, *args, **opts):
        try:
            product = Product.objects.get(pk=opts['product_id'])
        except Product.DoesNotExist:
            raise CommandError(f'محصول {opts["product_id"]} پیدا نشد')

        cut_dir = opts['cut_dir'] or str(
            Path(settings.DATA_DIR) / 'drillgen' / str(product.pk))
        mel_path = os.path.join(cut_dir, 'melamin.CUT')
        hdf_path = os.path.join(cut_dir, '3mm.CUT')
        if not os.path.exists(mel_path):
            raise CommandError(f'فایل {mel_path} پیدا نشد؛ --cut-dir را بدهید')
        if not os.path.exists(hdf_path):
            raise CommandError(f'فایل {hdf_path} پیدا نشد؛ --cut-dir را بدهید')

        # شمارش هر ابعاد در هر فایل CUT واقعی؛ ابعاد مرتب‌شده چون فایل واقعی
        # قطعه‌ها را گاهی چرخانده ثبت می‌کند (Turn=true)
        cut_counts = {}       # (کمینه، بیشینه، ضخامت) → تعداد
        for x, y in parse_cut(mel_path):
            k = tuple(sorted((x, y))) + (16,)
            cut_counts[k] = cut_counts.get(k, 0) + 1
        for x, y in parse_cut(hdf_path):
            k = tuple(sorted((x, y))) + (3,)
            cut_counts[k] = cut_counts.get(k, 0) + 1

        rows = list(product.bom.select_related('part', 'part__material'))
        self.stdout.write(
            f'محصول: {product} — ردیف‌های فعلی BOM: {len(rows)}؛ '
            f'قطعه‌های CUT واقعی: {sum(cut_counts.values())}')

        bom_counts = {}
        row_for = {}
        for b in rows:
            key = (tuple(sorted((float(b.part.length),
                                 float(b.part.width))))
                   + (float(b.part.material.thickness or 16),))
            bom_counts[key] = bom_counts.get(key, 0) + 1
            row_for.setdefault(key, []).append(b)

        changes, deletions, additions = [], [], []
        rows_to_delete, rows_to_save = [], []

        # ۱) حذف ردیف‌هایی که در CUT واقعی نیستند یا اضافه‌اند
        for key, lst in sorted(row_for.items()):
            need = cut_counts.get(key, 0)
            if need == 0:
                for b in lst:
                    rows_to_delete.append(b)
                    deletions.append(
                        f'حذف «{b.part.name}» {key[0]:g}×{key[1]:g} — در '
                        'لیست برش واقعی نیست')
            elif len(lst) > need:
                for b in lst[need:]:
                    rows_to_delete.append(b)
                    deletions.append(
                        f'حذف «{b.part.name}» {key[0]:g}×{key[1]:g} — '
                        f'بیش از لیست برش ({len(lst)} به‌جای {need})')

        # ۲) اصلاح نام/قانون/نقش ردیف‌های باقی‌مانده — قانون از ابعاد دقیق
        # قطعه (طول×عرض) می‌آید تا کفه و سقف از هم جدا بمانند
        for b in [bb for lst in row_for.values() for bb in lst]:
            key2 = (float(b.part.length), float(b.part.width))
            if key2 not in RULES:
                continue
            if (tuple(sorted(key2))
                    + (float(b.part.material.thickness or 16),)) not in cut_counts:
                continue
            name, rule, role, _t = RULES[key2]
            if b.part.name != name:
                changes.append(
                    f'نام «{b.part.name}» → «{name}» '
                    f'({key2[0]:g}×{key2[1]:g})')
                b.part.name = name
                b.part.save(update_fields=['name'])
            if b.size_adjustment_rule != rule:
                changes.append(
                    f'قانون «{name}»: {b.size_adjustment_rule!r} → {rule!r}')
                b.size_adjustment_rule = rule
            if not b.size_affected:
                b.size_affected = True
            if (b.model3d_role or 'auto') != role:
                changes.append(f'نقش «{name}» → {role}')
                b.model3d_role = role
            rows_to_save.append(b)

        # ۳) افزودن قطعه‌های CUT بدون ردیف BOM (با چرخش بین نام‌های هم‌ابعاد
        # مثل کفه/سقف)
        for key, need in sorted(cut_counts.items()):
            have = len(row_for.get(key, []))
            candidates = SORTED_RULES.get(key, [])
            for i in range(max(0, need - have)):
                if candidates:
                    additions.append(candidates[i % len(candidates)])
                else:
                    self.stdout.write(self.style.WARNING(
                        f'ابعاد {key} در جدول قواعد نیست؛ رد شد'))

        self._report(changes, deletions, additions)
        if opts['dry_run']:
            self.stdout.write('حالت گزارش — چیزی ذخیره نشد.')
            return

        # ذخیره
        for b in rows_to_delete:
            b.delete()
        for b in rows_to_save:
            b.save()
        for item in additions:
            name, rule, role, t = item
            material = Material.objects.filter(thickness=t).first()
            if material is None:
                raise CommandError(f'متریال {t}میلی پیدا نشد')
            part = Part.objects.filter(
                name=name, length=key[0], width=key[1],
                material=material).first()
            if part is None:
                part = Part.objects.create(
                    name=name, length=key[0], width=key[1],
                    material=material,
                    pname=product.name,
                    routing_code='cut',
                    f3=f'{product.code}.{key[0]:g}x{key[1]:g}'
                    if product.code else f'{key[0]:g}x{key[1]:g}',
                )
            ProductBOM.objects.create(
                product=product, part=part, quantity=1,
                size_affected=True, size_adjustment_rule=rule,
                model3d_role=role)
            self.stdout.write(f'+ افزودن «{name}» {key[0]:g}×{key[1]:g}')

        # ۴) خانوادهٔ سوراخ‌کاری + بازتولید فایل‌ها
        if product.drill_family != DRILL_FAMILY_DAYAN32:
            product.drill_family = DRILL_FAMILY_DAYAN32
            product.save(update_fields=['drill_family'])
        path = regenerate(product)
        self.stdout.write(self.style.SUCCESS(
            'BOM با لیست برش واقعی همگام شد.'
            + (' فایل‌های سوراخ‌کاری بازتولید شد.' if path else '')))

    def _report(self, changes, deletions, additions):
        for msg in deletions:
            self.stdout.write(f'− {msg}')
        for msg in changes:
            self.stdout.write(f'↻ {msg}')
        for name, rule, role, t in additions:
            self.stdout.write(f'+ افزودن «{name}» ({t}میلی)')
