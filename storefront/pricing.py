"""
محاسبه منطق مشترک محاسبه قیمت بر اساس ابعاد سفارشی محصول (طول/عرض/ارتفاع).
تنها منبع محاسبه قیمت ابعاد سفارشی در کل لایه‌ی فروشگاه — هم در سبد خرید
(نمایش لحظه‌ای) و هم هنگام ثبت نهایی سفارش باید از همین تابع استفاده شود تا
قیمت سبد و فاکتور نهایی هرگز مغایرت نداشته باشند.

فرمول (r44) — دو اهرم که با هم جمع می‌شوند:
  ۱. درصدی هر سانتی‌متر (بازگشت مکانیزم r36 و قبل از آن): برای هر محورِ
     قابل‌تغییر، اختلاف سانتی‌متری با پیش‌فرض ضربدر درصدِ همان محور؛ نتیجه
     درصدی از قیمت پایه است که به قیمت اضافه/کم می‌شود — در هر دو جهت
     اثر دارد (بزرگ‌تر گران‌تر، کوچک‌تر ارزان‌تر).
  ۲. مبلغ ثابت (dimension_fee از r37): اگر دست‌کم یک محورِ قابل‌تغییر
     بزرگ‌تر از پیش‌فرض شود، یک‌بار مبلغ ثابت به قیمت اضافه می‌شود؛
     کوچک‌کردن ابعاد مبلغ ثابتی ندارد.

هر دو اهرم صفر باشند، تغییر ابعاد قیمت را عوض نمی‌کند (قیمت = پایه).
"""

from decimal import Decimal, ROUND_HALF_UP


def _round_half_up(value):
    """Round half up (matching JavaScript's Math.round behavior)."""
    return int(Decimal(str(value)).quantize(Decimal('1'), rounding=ROUND_HALF_UP))


def _dimension_diff(custom, default):
    """اختلاف یک بعد را نسبت به مقدار پیش‌فرض محصول برمی‌گرداند.
    اگر بعد پیش‌فرض یا بعد سفارشی مشخص نباشد، آن بعد اصلاً در قیمت تاثیر
    ندارد (اختلاف صفر در نظر گرفته می‌شود). منفی بودن مجاز است — کوچک‌کردن
    ابعاد، با اهرم درصدی، قیمت را کم می‌کند."""
    if custom is None or default is None:
        return 0
    try:
        return int(custom) - int(default)
    except (TypeError, ValueError):
        return 0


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
    length_percent=0,
    width_percent=0,
    height_percent=0,
):
    """قیمت نهایی را بر اساس ابعاد سفارشی محاسبه می‌کند.

    - base_price: قیمت پایه محصول
    - default_length/width/height: ابعاد پیش‌فرض محصول
    - length/width/height_editable: آیا مشتری می‌تواند آن بعد را تغییر دهد
    - length/width/height: ابعاد انتخابی مشتری
    - dimension_fee: مبلغ ثابت (ریال) که فقط وقتی حداقل یک محورِ قابل‌تغییر
      بزرگ‌تر از پیش‌فرض شود، یک‌بار به قیمت اضافه می‌شود
    - length/width/height_percent: درصدِ قیمت پایه به‌ازای هر سانتی‌مترِ
      تغییر همان محور (هر دو جهت؛ محورِ غیرقابل‌تغییر نادیده گرفته می‌شود)

    اگر یک بعد editable=False باشد، آن بعد را کاملاً نادیده می‌گیر (حتی اگر
    مقدار متفاوتی پاس داده شده باشد).

    خروجی: عدد صحیح غیرمنفی
    """
    base_price_int = int(base_price or 0)

    # اهرم ۱ — درصد هر سانتی‌متر، جمع سه محور
    diffs = 0
    if length_editable:
        diffs += _dimension_diff(length, default_length) * float(length_percent or 0)
    if width_editable:
        diffs += _dimension_diff(width, default_width) * float(width_percent or 0)
    if height_editable:
        diffs += _dimension_diff(height, default_height) * float(height_percent or 0)
    percent_increase = base_price_int * (diffs / 100)

    # اهرم ۲ — مبلغ ثابت، فقط برای بزرگ‌شدن
    increased = (
        _is_increased(length, default_length, length_editable)
        or _is_increased(width, default_width, width_editable)
        or _is_increased(height, default_height, height_editable)
    )

    final_price = base_price_int + percent_increase + (int(dimension_fee or 0) if increased else 0)

    if final_price < 0:
        return 0
    return _round_half_up(final_price)
