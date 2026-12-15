"""
رسپی‌های پارامتریک نمای سه‌بعدی — هر خانوادهٔ محصول یک تابع است که از
پارامترها، ابعاد برش «و» مکان هر قطعه را با هم حساب می‌کند؛ پس اسمبل
نیازی به حدس ندارد: طراح دانش مونتاژ را یک بار همین‌جا نوشته است.

همین توابع بعداً منبع تولید BOM سفارش مشتری هم می‌شوند تا چیزی که در
نمای سه‌بعدی دیده می‌شود با چیزی که CNC می‌بُرد یکی باشد.

واحد همه‌جا میلی‌متر. مختصات: x به راست، y به بالا، z به جلو؛
مبنا گوشهٔ پایین-چپ-عقب محصول. هر قطعه:
{'name','kind','qty','pos':[cx,cy,cz],'size':[dx,dy,dz],'rot':[rx,ry,rz]}
pos مرکز قطعه است. خروجی فقط برای نمایش است؛ بدون قیمت و بارکد.
"""

T = 18            # ضخامت ورق
STRETCHER_Y = 90  # لبهٔ پایین پاخور از کف
STRETCHER_H = 90  # ارتفاع پاخور
BACK_H = 200      # ارتفاع تختهٔ پشتی بالای شلف دیواری
MIN_GAP = 12      # کمترین فاصلهٔ عمودی مجاز بین تخته‌ها
BOX_MIN_H = 150   # باکسِ کوچک‌تر از این، باکس نیست


# ── برچسب فارسی انواع قطعه (برای راهنمای نمای سه‌بعدی) ──────────────
KIND_FA = {
    'side': 'کنار',
    'stretcher': 'پاخور',
    'backboard': 'تختهٔ پشتی',
    'shelf': 'طبقه',
    'box_top': 'سطح باکس',
    'box_bottom': 'کف باکس',
    'box_side': 'دیوارهٔ باکس',
}


def _box(name, kind, dx, dy, dz, cx, cy, cz):
    return {
        'name': name, 'kind': kind, 'qty': 1,
        'pos': [cx, cy, cz], 'size': [dx, dy, dz], 'rot': [0, 0, 0],
    }


# ── تعریف پارامترهای خانوادهٔ «شلف دیواری» ──────────────────────────
WALL_SHELF_PARAMS = [
    {'key': 'width',       'label': 'طول',         'min': 400, 'max': 1200, 'step': 10, 'default': 600, 'unit': 'cm'},
    {'key': 'height',      'label': 'ارتفاع',      'min': 500, 'max': 1600, 'step': 10, 'default': 900, 'unit': 'cm'},
    {'key': 'depth',       'label': 'عمق فریم',    'min': 150, 'max': 350,  'step': 5,  'default': 200, 'unit': 'cm'},
    {'key': 'shelf_depth', 'label': 'عمق طبقه',    'min': 200, 'max': 450,  'step': 5,  'default': 300, 'unit': 'cm'},
    {'key': 'shelves',     'label': 'طبقهٔ اضافه', 'min': 0,   'max': 5,    'step': 1,  'default': 2,   'unit': ''},
    {'key': 'box',         'label': 'باکس',        'min': 0,   'max': 1,    'step': 1,  'default': 1,   'unit': ''},
    {'key': 'box_height',  'label': 'ارتفاع باکس', 'min': 250, 'max': 500,  'step': 10, 'default': 300, 'unit': 'cm'},
]


def compute_wall_shelf(p):
    """شلف دیواری: دو کنار + پاخور پایین + تختهٔ پشتی بالا؛ ناحیهٔ بالا
    یا باکس (سطح/کف/دو دیواره — پشتش تختهٔ پشتی) یا طبقهٔ ساده؛
    طبقه‌های اضافه با فاصلهٔ یکنواخت تا بالای پاخور. طبقه همیشه از
    اسکلت جلوتر می‌زند (عمق طبقه ≥ عمق فریم + ۲۰)."""
    W, H, Df = p['width'], p['height'], p['depth']
    Ds = max(p['shelf_depth'], Df + 20)
    y_bb = H - BACK_H                    # لبهٔ پایین تختهٔ پشتی
    y_low = STRETCHER_Y + STRETCHER_H    # لبهٔ بالای پاخور
    parts = [
        _box('تختهٔ پشتی', 'backboard', W - 2 * T, BACK_H, T,
             W / 2, H - BACK_H / 2, T / 2),
        _box('کنار', 'side', T, H, Df, T / 2, H / 2, Df / 2),
        _box('کنار', 'side', T, H, Df, W - T / 2, H / 2, Df / 2),
        _box('پاخور', 'stretcher', W - 2 * T, STRETCHER_H, Df,
             W / 2, STRETCHER_Y + STRETCHER_H / 2, Df / 2),
    ]

    # ناحیهٔ بالا: باکس یا طبقهٔ ساده
    box_on = bool(p['box'])
    bh = p['box_height']
    if box_on:
        # کف باکس نباید به پاخور برسد؛ اگر جا نشد، باکس حذف می‌شود
        bh_max = y_bb - T - y_low - MIN_GAP - T
        if bh_max < BOX_MIN_H:
            box_on = False
        else:
            bh = min(bh, bh_max)
            parts += [
                _box('سطح باکس', 'box_top', W - 2 * T, T, Ds,
                     W / 2, y_bb - T / 2, Ds / 2),
                _box('کف باکس', 'box_bottom', W - 2 * T, T, Ds,
                     W / 2, y_bb - T - bh - T / 2, Ds / 2),
                _box('دیوارهٔ باکس', 'box_side', T, bh, Df,
                     T + T / 2, y_bb - T - bh / 2, Df / 2),
                _box('دیوارهٔ باکس', 'box_side', T, bh, Df,
                     W - T - T / 2, y_bb - T - bh / 2, Df / 2),
            ]
    if box_on:
        y_high = y_bb - T - bh - T       # لبهٔ پایین کف باکس
    else:
        parts.append(_box('طبقه', 'shelf', W - 2 * T, T, Ds,
                          W / 2, y_bb - T / 2, Ds / 2))
        y_high = y_bb - T

    # طبقه‌های اضافه: پخش یکنواخت؛ اگر جا نشد تعداد کم می‌شود
    n = int(p['shelves'])
    clear = y_high - y_low
    while n > 0 and clear - n * T < (n + 1) * MIN_GAP:
        n -= 1
    if n:
        gap = (clear - n * T) / (n + 1)
        for i in range(1, n + 1):
            yb = y_low + i * gap + (i - 1) * T
            parts.append(_box('طبقهٔ اضافه', 'shelf', W - 2 * T, T, Ds,
                              W / 2, yb + T / 2, Ds / 2))

    # متراژ ورق: رویهٔ بزرگ هر قطعه (دو بعد بزرگ‌تر)
    area_mm2 = 0.0
    for pt in parts:
        s = sorted(pt['size'])
        area_mm2 += s[1] * s[2]

    applied = {
        'width': W, 'height': H, 'depth': Df, 'shelf_depth': Ds,
        'shelves': n, 'box': int(box_on),
        'box_height': bh if box_on else p['box_height'],
    }
    return {'parts': parts, 'bounds': {'w': W, 'h': H, 'd': Ds},
            'applied': applied, 'area_mm2': area_mm2}


# ── رجیستری خانواده‌ها ──────────────────────────────────────────────
FAMILIES = {
    'wall_shelf': {
        'label': 'شلف دیواری',
        'params': WALL_SHELF_PARAMS,
        'compute': compute_wall_shelf,
    },
}

FAMILY_CHOICES = [(key, fam['label']) for key, fam in FAMILIES.items()]


def family_param_defs(family_key, overrides=None):
    """تعریف پارامترهای خانواده با اعمال تنظیم‌های اختیاری هر محصول
    (model3d_params محصول: {'width': {'min':500,'max':900,'default':700}})."""
    fam = FAMILIES.get(family_key)
    if not fam:
        return []
    defs = [dict(d) for d in fam['params']]
    ov = overrides if isinstance(overrides, dict) else {}
    for d in defs:
        o = ov.get(d['key'])
        if not isinstance(o, dict):
            continue
        for k in ('min', 'max', 'step', 'default'):
            v = o.get(k)
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                d[k] = v
        lbl = o.get('label')
        if isinstance(lbl, str) and lbl:
            d['label'] = lbl
        if not d['min'] < d['max']:
            fam_def = next((x for x in fam['params'] if x['key'] == d['key']), None)
            if fam_def:
                d.update({k: fam_def[k] for k in ('min', 'max', 'step', 'default')})
    return defs


def resolve_request_params(defs, get_params):
    """خواندن پارامترها از رشتهٔ جست‌وجو با clamp به بازهٔ مجاز؛
    مقدار نامعتبر یا غایب = پیش‌فرض."""
    out = {}
    for d in defs:
        raw = get_params.get(d['key']) if get_params is not None else None
        val = d['default']
        if raw is not None:
            try:
                val = int(float(raw))
            except (TypeError, ValueError):
                val = d['default']
        out[d['key']] = max(int(d['min']), min(int(d['max']), int(val)))
    return out
