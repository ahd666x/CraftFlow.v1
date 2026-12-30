# -*- coding: utf-8 -*-
"""تست‌های تطبیق بارکد — اصلاح حیاتی ۲ (مأموریت §۶، تست‌های ۱ تا ۶).

فقط تطبیق «بارکدِ دقیق» تأیید خودکار است؛ نسخه‌های معتبر بارکد
(پیشوند/پسوند دارای توکن مجاز) پیشنهاد می‌مانند و چند فایل برای یک
خانوادهٔ بارکد ابهام گزارش می‌شود — انتخاب با طراح است، نه موتور.

P0 (اختلاط): تطبیق ابعادی به‌کلی حذف شد — تشابه ابعادی هرگز مالکیت
نیست؛ فایل بی‌رابطهٔ بارکدی هرگز به قطعه‌ای نمی‌چسبد.
"""

from django.test import TestCase, override_settings

from product.drill_archive import ArcPanel, match_bom
from product.models import (Material, Part, Product, ProductBOM,
                            ProductCategory)

FIX = __import__('pathlib').Path(__file__).resolve().parents[2] \
    / 'product' / 'tests' / 'fixtures' / 'drill'


def _panel(file_id, L=600, W=288, holes=()):
    return ArcPanel(file_id=file_id, length=float(L), width=float(W),
                    thickness=16.0, holes=list(holes))


class _Base(TestCase):
    def _product(self, rows):
        """rows = [(f3, length, width, qty, name)]"""
        cat, _ = ProductCategory.objects.get_or_create(name='تطبیق بارکد')
        mat, _ = Material.objects.get_or_create(
            name='melamin', defaults={'thickness': 16})
        p = Product.objects.create(name='بارکد', category=cat, slug='bc')
        for f3, L, W, qty, name in rows:
            part = Part.objects.create(
                name=name, f2=name, f3=f3, length=L, width=W,
                material=mat)
            ProductBOM.objects.create(product=p, part=part, quantity=qty)
        return p


@override_settings(DR_SOURCE_DIR=str(FIX / 'empty'))
class ExactBarcodeTest(_Base):
    """تست ۱: بارکد دقیق → تأیید خودکار (تنها مسیر قطعی)."""

    def test_exact_match_is_barcode(self):
        p = self._product([('X.10', 600, 288, 1, 'طبقه')])
        panels = [_panel('X.10')]
        entries, left_files, left_parts = match_bom(panels, p)
        self.assertEqual(panels[0].matched_by, 'barcode')
        self.assertEqual(panels[0].part.f3, 'X.10')
        self.assertEqual(left_files, [])
        self.assertEqual(left_parts, [])

    def test_no_barcode_no_match(self):
        """قطعهٔ بدون بارکد (f3 خالی) هرگز تطبیق بارکدی نمی‌گیرد."""
        p = self._product([('', 600, 288, 1, 'طبقه')])
        panels = [_panel('X.10')]
        _, left_files, _ = match_bom(panels, p)
        # تطبیق ابعادی هرگز رخ نمی‌دهد (P0)؛ ابهام مالکیت ثبت می‌شود
        self.assertEqual(panels[0].matched_by, '')
        self.assertNotEqual(panels[0].matched_by, 'barcode')
        self.assertEqual(panels[0].ownership_status, 'ambiguous')


@override_settings(DR_SOURCE_DIR=str(FIX / 'empty'))
class PrefixSuffixTest(_Base):
    """تست‌های ۲ و ۳: پیشوند/پسوند مشترک → فقط پیشنهاد، نه تأیید."""

    def test_prefix_match_is_only_proposal(self):
        """فایل «X.10.L» با پیشوند بارکد «X.10» — barcode_family، نه barcode."""
        p = self._product([('X.10', 600, 288, 1, 'وادار')])
        panels = [_panel('X.10.L')]
        match_bom(panels, p)
        self.assertEqual(panels[0].matched_by, 'barcode_family')
        self.assertEqual(panels[0].part.f3, 'X.10')

    def test_suffix_match_is_only_proposal(self):
        """پسوند: بارکدِ کامل به فایلِ کوتاه ختم می‌شود — barcode_family."""
        p = self._product([('32.60.200.X.10', 600, 288, 1, 'وادار')])
        panels = [_panel('X.10')]
        match_bom(panels, p)
        self.assertEqual(panels[0].matched_by, 'barcode_family')

    def test_two_barcodes_with_common_prefix_do_not_cross_match(self):
        """دو ردیف BOM با پیشوند مشترک؛ فایلِ دقیقِ یکی به دیگری نمی‌چسبد.

        فایل «A.1» فقط ردیف A.1 را می‌گیرد (دقیق)؛ ردیف A.10 دست‌نخورده
        می‌ماند — پیشوند مشترک باعث تطبیق قطعی نمی‌شود."""
        p = self._product([('A.1', 600, 288, 1, 'کف'),
                           ('A.10', 600, 288, 1, 'سقف')])
        panels = [_panel('A.1')]
        entries, left_files, left_parts = match_bom(panels, p)
        self.assertEqual(panels[0].matched_by, 'barcode')
        self.assertEqual(panels[0].part.f3, 'A.1')
        # ردیف A.10 باقی مانده — فایل A.1 به آن گره نخورده
        self.assertEqual([part.f3 for part in left_parts], ['A.10'])

    def test_two_barcodes_with_common_suffix_stay_exact(self):
        p = self._product([('v2.X', 600, 288, 1, 'کف'),
                           ('v3.X', 600, 288, 1, 'سقف')])
        panels = [_panel('v2.X'), _panel('v3.X')]
        match_bom(panels, p)
        by_file = {pn.file_id: pn for pn in panels}
        self.assertEqual(by_file['v2.X'].matched_by, 'barcode')
        self.assertEqual(by_file['v2.X'].part.f3, 'v2.X')
        self.assertEqual(by_file['v3.X'].matched_by, 'barcode')
        self.assertEqual(by_file['v3.X'].part.f3, 'v3.X')

    def test_prefix_prefers_free_entry_of_same_part(self):
        """نسخه‌ها: چند فایلِ یک ردیف، هر کدام یک نمونهٔ BOM را می‌گیرند —
        همهٔ barcode_family (پیشنهاد)."""
        p = self._product([('X', 600, 288, 2, 'وادار')])
        panels = [_panel('X.L'), _panel('X.R')]
        entries, left_files, left_parts = match_bom(panels, p)
        for pn in panels:
            self.assertEqual(pn.matched_by, 'barcode_family')
            self.assertEqual(pn.part.f3, 'X')
        self.assertEqual(left_parts, [])
        self.assertEqual(len({pn.bom_index for pn in panels}), 2)


@override_settings(DR_SOURCE_DIR=str(FIX / 'empty'))
class DimensionFallbackTest(_Base):
    """تست ۴ + P0 اختلاط: ابعاد یکسان و بارکد متفاوت → هرگز تطبیق.

    تشابه ابعادی مالکیت نیست: فایل بی‌رابطهٔ بارکدی حتی اگر عیناً
    هم‌اندازهٔ ردیف BOM باشد به هیچ قطعه‌ای نمی‌چسبد (Fail Closed) —
    مالکیتش ambiguous ثبت می‌شود و تصمیم با طراح است."""

    def test_same_dims_different_barcode_never_attaches(self):
        p = self._product([('X.10', 600, 288, 1, 'طبقه'),
                           ('Y.20', 600, 288, 1, 'پشت‌بند')])
        panels = [_panel('X.10', 600, 288), _panel('Z.99', 600, 288)]
        match_bom(panels, p)
        by_file = {pn.file_id: pn for pn in panels}
        # دقیق
        self.assertEqual(by_file['X.10'].matched_by, 'barcode')
        # هم‌اندازه با بارکد متفاوت → هیچ گره‌ای؛ ابهام مالکیت ثبت شد
        self.assertEqual(by_file['Z.99'].matched_by, '')
        self.assertIsNone(by_file['Z.99'].part)
        self.assertEqual(by_file['Z.99'].ownership_status, 'ambiguous')

    def test_saturated_family_is_only_proposal(self):
        """خانوادهٔ اشباع: فایل با پیشوند بارکدِ مصرف‌شده → family."""
        p = self._product([('X', 600, 288, 1, 'وادار')])
        panels = [_panel('X.L'), _panel('X.R')]
        match_bom(panels, p)
        by_file = {pn.file_id: pn for pn in panels}
        self.assertEqual(by_file['X.L'].matched_by, 'barcode_family')
        self.assertEqual(by_file['X.R'].matched_by, 'family')
        self.assertEqual(by_file['X.R'].alt_of, 'X')


@override_settings(DR_SOURCE_DIR=str(FIX / 'empty'))
class QuantityExpansionTest(_Base):
    """مقدمهٔ اصلاح حیاتی ۱: ورودی‌های BOM به تعداد quantity باز می‌شوند؛
    ماندن ردیف = فایل کمتر از تعداد لازم (گزارش، نه گم‌شدن بی‌صدا)."""

    def test_qty_expands_entries(self):
        p = self._product([('X', 600, 288, 3, 'طبقه')])
        panels = [_panel('X')]
        entries, left_files, left_parts = match_bom(panels, p)
        self.assertEqual(len(entries), 3)
        self.assertEqual(panels[0].matched_by, 'barcode')
        # دو نمونهٔ بدون فایل مانده‌اند — گزارش می‌شوند
        self.assertEqual(len(left_parts), 2)

    def test_part_without_file_stays_left(self):
        """تست ۵ (سمت تطبیق): قطعهٔ بدون فایل دریل فقط در BOM می‌ماند."""
        p = self._product([('A', 600, 288, 1, 'کف'), ('B', 300, 100, 1, 'پاسنگ')])
        panels = [_panel('A')]
        _, _, left_parts = match_bom(panels, p)
        self.assertEqual([part.f3 for part in left_parts], ['B'])
