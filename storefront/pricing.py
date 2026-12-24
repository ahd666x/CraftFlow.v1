"""
محاسبه منطق مشترک محاسبه قیمت بر اساس ابعاد سفارشی محصول (طول/عرض/ارتفاع).
تنها منبع محاسبه قیمت ابعاد سفارشی در کل لایه‌ی فروشگاه — هم در سبد خرید
(نمایش لحظه‌ای) و هم هنگام ثبت نهایی سفارش باید از همین تابع استفاده شود تا
قیمت سبد و فاکتور نهایی هرگز مغایرت نداشته باشند.

فرمول (r37): اگر هر یک از محورهای قابل‌تغییر، بزرگ‌تر از پیش‌فرض محصول شود،
یک‌بار مبلغ ثابت `dimension_fee` همان محصول به قیمت پایه اضافه می‌شود.
کوچک‌کردن ابعاد هیچ تغییری در قیمت نمی‌دهد و تعداد محورهای بزرگ‌شده هم
مؤثر نیست (یک مبلغ ثابت، نه به‌ازای هر سانتی‌متر).
"""

from decimal import Decimal, ROUND_HALF_UP


def _round_half_up(value):
    """Round half up (matching JavaScript's Math.round behavior)."""
    return int(Decimal(str(value)).quantize(Decimal('1'), rounding=ROUND_HALF_UP))


def _is_increased(custom, default, editable):
    """آیا این محور نسبت به پیش‌فرض، بزرگ‌تر شده است؟
    اگر بعد پیش‌فرض یا بعد سفارشی مشخص نباشد، یا محور قابل‌تغییر نباشد،
    آن محور اصلاً در قیمت تاثیر ندارد."""
    if not editable or custom is None or default is None:
        return False
    try:
        return int(custom) > int(default)
    except (TypeError, ValueError):
        return False


def calculate_dimension_price(
    base_price,
    default_length,
    default_width,
    default_height,
    length_editable,
    width_editable,
    height_editable,
    length=None,
    width=None,
    height=None,
    dimension_fee=0,
):
    """قیمت نهایی را بر اساس ابعاد سفارشی محاسبه می‌کند.

    - base_price: قیمت پایه محصول
    - default_length/width/height: ابعاد پیش‌فرض محصول
    - length/width/height_editable: آیا مشتری می‌تواند آن بعد را تغییر دهد
    - length/width/height: ابعاد انتخابی مشتری
    - dimension_fee: مبلغ ثابت (ریال) که فقط وقتی حداقل یک محورِ قابل‌تغییر
      بزرگ‌تر از پیش‌فرض شود، یک‌بار به قیمت اضافه می‌شود

    اگر یک بعد editable=False باشد، آن بعد را کاملاً نادیده می‌گیر (حتی اگر
    مقدار متفاوتی پاس داده شده باشد).

    خروجی: عدد صحیح غیرمنفی
    """
    base_price_int = int(base_price or 0)

    increased = (
        _is_increased(length, default_length, length_editable)
        or _is_increased(width, default_width, width_editable)
        or _is_increased(height, default_height, height_editable)
    )

    final_price = base_price_int + (int(dimension_fee or 0) if increased else 0)

    if final_price < 0:
        return 0
    return _round_half_up(final_price)
