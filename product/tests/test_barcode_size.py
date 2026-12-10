# -*- coding: utf-8 -*-
"""r24 — رفتار update_barcode_size با الگوی «کد محصول.XxY» (مثل k.33.1920x470).

رجکس قدیمی بخش اندازه را از اولین رقم پیدا می‌کرد و ارقام کد محصول را
می‌بلعید (k.33.1900x460 → k.{size}). حالا فقط آخرین قطعه بعد از نقطه
جایگزین می‌شود.
"""
from decimal import Decimal

from django.test import SimpleTestCase

from product.utils import update_barcode_size


class UpdateBarcodeSizeTests(SimpleTestCase):
    def test_numeric_code_prefix_kept(self):
        self.assertEqual(
            update_barcode_size("k.33.1900x460", Decimal("1920"), Decimal("470")),
            "k.33.1920x470",
        )

    def test_whole_barcode_is_size(self):
        self.assertEqual(
            update_barcode_size("1900x460", Decimal("1920.5"), Decimal("470")),
            "1920.5x470",
        )

    def test_no_size_appends(self):
        self.assertEqual(
            update_barcode_size("ABC", Decimal("1920"), Decimal("470")),
            "ABC.1920x470",
        )

    def test_decimal_size_formatting(self):
        self.assertEqual(
            update_barcode_size("k.33.1900x460", Decimal("1920.5"), Decimal("470.0")),
            "k.33.1920.5x470",
        )

    def test_item_suffix_appended(self):
        self.assertEqual(
            update_barcode_size("k.33.1900x460", Decimal("1920"), Decimal("470"), order_item_id=7),
            "k.33.1920x470.item7",
        )

    def test_empty_barcode_untouched(self):
        self.assertEqual(update_barcode_size("", Decimal("1920"), Decimal("470")), "")

    def test_prefix_with_trailing_digit_kept(self):
        # مثل WB-1.400x300 — رجکس قدیمی «1» را هم می‌بلعید
        self.assertEqual(
            update_barcode_size("WB-1.400x300", Decimal("500"), Decimal("300")),
            "WB-1.500x300",
        )
