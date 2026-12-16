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
                _box('دیوارهٔ باکس', 'box_side', T, bh, Ds,
                     T + T / 2, y_bb - T - bh / 2, Ds / 2),
                _box('دیوارهٔ باکس', 'box_side', T, bh, Ds,
                     W - T - T / 2, y_bb - T - bh / 2, Ds / 2),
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


# ════════════════════════════════════════════════════════════════════
# استودیو اسمبل — رسپیِ قابل ویرایشِ خود طراح
# رسپی یک JSON است: پارامترها (که اسلایدر مشتری می‌شوند) + قطعه‌هایی که
# اندازه و مکان‌شان «عبارت» از پارامترهاست. هر قطعه چندتایی با شمارندهٔ
# i (شمارهٔ قطعه از صفر) و n (تعداد کل همان قطعه) پخش می‌شود.
# ════════════════════════════════════════════════════════════════════

import re

from .model3d_expr import ExprError, eval_count, eval_expr

KEY_RE = re.compile(r'^[a-z][a-z0-9_]*$')
RESERVED = {'i', 'n'}
UNITS = {'', 'mm', 'cm'}
MAX_PARAMS = 24
MAX_PARTS = 60
COUNT_CAP = 300

KIND_FA['part'] = 'قطعه'

STUDIO_KINDS = [
    ('side', 'کنار'), ('shelf', 'طبقه'), ('backboard', 'تختهٔ پشتی'),
    ('stretcher', 'پاخور'), ('box_top', 'سطح باکس'), ('box_bottom', 'کف باکس'),
    ('box_side', 'دیوارهٔ باکس'), ('part', 'قطعه'),
]


def _clean_expr(v):
    """عبارت را به رشتهٔ تمیز تبدیل می‌کند؛ None یعنی خالی."""
    if v is None:
        return ''
    if isinstance(v, bool):
        return ''
    if isinstance(v, (int, float)):
        return f'{v:g}'
    if isinstance(v, str):
        return v.strip()
    return ''


def _num_or_expr(v):
    """برای چرخش: عبارت یا عدد؛ خالی = صفر."""
    s = _clean_expr(v)
    return s if s else '0'


def validate_studio_recipe(recipe):
    """بازبینی ساختاری رسپی استودیو → (رسپیِ پاک‌سازی‌شده، خطاها).
    خطاها فهرستی از {'where': 'params[2].min', 'message': '…'} است."""
    errors = []
    if not isinstance(recipe, dict):
        return {'params': [], 'parts': []}, [
            {'where': '', 'message': 'رسپی نامعتبر است'}]

    # ── پارامترها ─────────────────────────────
    raw_params = recipe.get('params')
    if not isinstance(raw_params, list):
        raw_params = []
    if len(raw_params) > MAX_PARAMS:
        errors.append({'where': 'params', 'message': f'بیش از {MAX_PARAMS} پارامتر مجاز نیست'})
        raw_params = raw_params[:MAX_PARAMS]
    params, seen = [], set()
    for j, p in enumerate(raw_params):
        if not isinstance(p, dict):
            errors.append({'where': f'params[{j}]', 'message': 'پارامتر نامعتبر'})
            continue
        key = _clean_expr(p.get('key'))
        if not KEY_RE.match(key):
            errors.append({'where': f'params[{j}].key',
                           'message': 'نام پارامتر باید با حروف لاتین کوچک شروع شود و فقط حرف و رقم و _ باشد'})
            continue
        if key in RESERVED:
            errors.append({'where': f'params[{j}].key',
                           'message': 'نام «i» و «n» رزرو شده‌اند'})
            continue
        if key in seen:
            errors.append({'where': f'params[{j}].key', 'message': 'نام پارامتر تکراری است'})
            continue
        try:
            mn = float(p.get('min', 0))
            mx = float(p.get('max', 100))
            st = float(p.get('step', 1))
            dv = float(p.get('default', mn))
        except (TypeError, ValueError):
            errors.append({'where': f'params[{j}]', 'message': 'کمینه/بیشینه/گام/پیش‌فرض باید عدد باشند'})
            continue
        if not (mx > mn):
            errors.append({'where': f'params[{j}].max', 'message': 'بیشینه باید از کمینه بزرگ‌تر باشد'})
            continue
        if st <= 0:
            errors.append({'where': f'params[{j}].step', 'message': 'گام باید مثبت باشد'})
            continue
        unit = p.get('unit') if isinstance(p.get('unit'), str) else ''
        if unit not in UNITS:
            unit = ''
        label = p.get('label') if isinstance(p.get('label'), str) and p.get('label').strip() else key
        params.append({
            'key': key, 'label': label.strip(),
            'min': mn, 'max': mx, 'step': st,
            'default': min(mx, max(mn, dv)),
            'unit': unit,
            'visible': bool(p.get('visible', True)),
        })
        seen.add(key)

    # ── قطعه‌ها ───────────────────────────────
    raw_parts = recipe.get('parts')
    if not isinstance(raw_parts, list):
        raw_parts = []
    if len(raw_parts) > MAX_PARTS:
        errors.append({'where': 'parts', 'message': f'بیش از {MAX_PARTS} قطعه مجاز نیست'})
        raw_parts = raw_parts[:MAX_PARTS]
    kinds = {k for k, _ in STUDIO_KINDS}
    parts = []
    for j, q in enumerate(raw_parts):
        if not isinstance(q, dict):
            errors.append({'where': f'parts[{j}]', 'message': 'قطعه نامعتبر'})
            continue
        name = q.get('name') if isinstance(q.get('name'), str) else ''
        name = name.strip() or 'قطعه'
        kind = q.get('kind') if q.get('kind') in kinds else 'part'
        count = _clean_expr(q.get('count')) or '1'

        def _triple(v):
            lst = v if isinstance(v, list) else []
            out = []
            for k in range(3):
                raw = lst[k] if k < len(lst) else None
                s = _clean_expr(raw)
                out.append(s if s else '0')
            return out

        size = _triple(q.get('size'))
        pos = _triple(q.get('pos'))
        rot = _triple(q.get('rot'))
        parts.append({'name': name, 'kind': kind, 'count': count,
                      'size': size, 'pos': pos, 'rot': rot})

    return {'params': params, 'parts': parts}, errors


def resolve_studio_params(defs, given):
    """مقادیر پارامتر از دیکشنری داده‌شده (query یا POST) با clamp؛
    مقدار غایب/نامعتبر = پیش‌فرض."""
    out = {}
    given = given if isinstance(given, dict) else {}
    for d in defs:
        val = d['default']
        raw = given.get(d['key'])
        if raw is not None:
            try:
                val = float(raw)
            except (TypeError, ValueError):
                val = d['default']
        out[d['key']] = min(d['max'], max(d['min'], val))
    return out


def _rotated_half_extents(size, rot_deg):
    """نیم‌اندازه‌های جعبهٔ دربرگیرندهٔ قطعهٔ چرخیده — همان ماتریس چرخش XYZ
    که three.js از Euler می‌سازد تا کادرِ دوربین با صحنه یکی باشد."""
    import math as _m
    hx, hy, hz = size[0] / 2, size[1] / 2, size[2] / 2
    a, b = _m.cos(_m.radians(rot_deg[0])), _m.sin(_m.radians(rot_deg[0]))
    c, d = _m.cos(_m.radians(rot_deg[1])), _m.sin(_m.radians(rot_deg[1]))
    e, f = _m.cos(_m.radians(rot_deg[2])), _m.sin(_m.radians(rot_deg[2]))
    R = [
        [c * e, -c * f, d],
        [a * f + b * e * d, a * e - b * f * d, -b * c],
        [b * f - a * e * d, b * e + a * f * d, a * c],
    ]
    half = [hx, hy, hz]
    return [sum(abs(R[i][j]) * half[i] for i in range(3)) for j in range(3)]


def compute_studio_recipe(recipe, param_values):
    """محاسبهٔ رسپی استودیو → همان شکل خروجی خانواده‌ها (parts/bounds/applied/
    area_mm2) به‌علاوهٔ errors: قطعه‌ای که عبارتش خطا داد حذف می‌شود و خطایش
    به فهرست می‌رود تا استودیو نشان دهد؛ صفحهٔ مشتری فقط بقیه را می‌بیند."""
    errors = []
    base = dict(param_values)
    parts_out = []
    lo = [float('inf')] * 3
    hi = [float('-inf')] * 3
    area_mm2 = 0.0

    for j, q in enumerate(recipe['parts']):
        names = dict(base)
        try:
            count = eval_count(q['count'], names, cap=COUNT_CAP)
        except ExprError as e:
            errors.append({'where': f'parts[{j}].count', 'message': str(e), 'name': q['name']})
            continue
        if count <= 0:
            continue
        for i in range(count):
            names = dict(base)
            names['i'] = i
            names['n'] = count
            try:
                size = [eval_expr(q['size'][k], names) for k in range(3)]
            except ExprError as e:
                errors.append({'where': f'parts[{j}].size', 'message': str(e), 'name': q['name']})
                break
            try:
                pos = [eval_expr(q['pos'][k], names) for k in range(3)]
            except ExprError as e:
                errors.append({'where': f'parts[{j}].pos', 'message': str(e), 'name': q['name']})
                break
            try:
                rot = [eval_expr(q['rot'][k], names) for k in range(3)]
            except ExprError as e:
                errors.append({'where': f'parts[{j}].rot', 'message': str(e), 'name': q['name']})
                break
            # اندازهٔ منفی بی‌معناست
            size = [abs(s) for s in size]
            he = _rotated_half_extents(size, rot)
            for k in range(3):
                lo[k] = min(lo[k], pos[k] - he[k])
                hi[k] = max(hi[k], pos[k] + he[k])
            s = sorted(size)
            area_mm2 += s[1] * s[2]
            parts_out.append({
                'name': q['name'], 'kind': q['kind'], 'qty': 1,
                'pos': [round(v, 2) for v in pos],
                'size': [round(v, 2) for v in size],
                'rot': [round(v, 4) for v in rot],
            })

    if parts_out:
        bounds = {'w': round(hi[0] - lo[0], 1), 'h': round(hi[1] - lo[1], 1),
                  'd': round(hi[2] - lo[2], 1)}
    else:
        bounds = {'w': 0, 'h': 0, 'd': 0}

    applied = {d['key']: round(param_values.get(d['key'], d['default']), 3)
               for d in recipe['params']}

    return {'parts': parts_out, 'bounds': bounds, 'applied': applied,
            'area_mm2': area_mm2, 'errors': errors}


def check_recipe_at_extremes(recipe):
    """همهٔ عبارت‌ها با کمینه و بیشینهٔ هر پارامتر هم امتحان می‌شوند تا فرمولِ
    فقط در مقدار پیش‌فرض سالم (مثل مخرج صفر در سر دیگر اسلایدر) ذخیره نشود."""
    errors = []
    defs = recipe['params']
    if not defs:
        res = compute_studio_recipe(recipe, {})
        for e in res['errors']:
            errors.append(e)
        return errors
    combos = [
        {d['key']: d['min'] for d in defs},
        {d['key']: d['max'] for d in defs},
        {d['key']: d['default'] for d in defs},
    ]
    for ci, values in enumerate(combos):
        res = compute_studio_recipe(recipe, values)
        for e in res['errors']:
            e2 = dict(e)
            e2['message'] = e['message'] + (f' (در کمینه/بیشینهٔ پارامترها — ترکیب {ci + 1})' if ci < 2 else '')
            errors.append(e2)
    return errors


# ── قالب‌های آمادهٔ استودیو ──────────────────────────────────────────
# قالب «شلف دیواری»: اسمبل اصلاح‌شده — کنارها عمودی، باکس تمام‌عمق،
# طبقه‌ها پخش یکنواخت زیر ناحیهٔ بالا؛ مبدأ گوشهٔ پایین-چپ-عقب، مکان‌ها مرکز قطعه.
WALL_SHELF_RECIPE_TEMPLATE = {
    'params': [
        {'key': 'width', 'label': 'طول', 'min': 400, 'max': 1200, 'step': 10, 'default': 600, 'unit': 'cm', 'visible': True},
        {'key': 'height', 'label': 'ارتفاع', 'min': 500, 'max': 1600, 'step': 10, 'default': 900, 'unit': 'cm', 'visible': True},
        {'key': 'depth', 'label': 'عمق فریم', 'min': 150, 'max': 350, 'step': 5, 'default': 200, 'unit': 'cm', 'visible': True},
        {'key': 'shelf_depth', 'label': 'عمق طبقه', 'min': 200, 'max': 450, 'step': 5, 'default': 300, 'unit': 'cm', 'visible': True},
        {'key': 'shelves', 'label': 'طبقهٔ اضافه', 'min': 0, 'max': 5, 'step': 1, 'default': 2, 'unit': '', 'visible': True},
        {'key': 'box', 'label': 'باکس', 'min': 0, 'max': 1, 'step': 1, 'default': 1, 'unit': '', 'visible': True},
        {'key': 'box_height', 'label': 'ارتفاع باکس', 'min': 250, 'max': 500, 'step': 10, 'default': 300, 'unit': 'cm', 'visible': True},
        {'key': 't', 'label': 'ضخامت ورق', 'min': 8, 'max': 30, 'step': 1, 'default': 18, 'unit': 'mm', 'visible': False},
        {'key': 'back_h', 'label': 'ارتفاع تختهٔ پشتی', 'min': 100, 'max': 400, 'step': 5, 'default': 200, 'unit': 'mm', 'visible': False},
        {'key': 'stretcher_h', 'label': 'ارتفاع پاخور', 'min': 60, 'max': 150, 'step': 5, 'default': 90, 'unit': 'mm', 'visible': False},
    ],
    'parts': [
        {'name': 'کنار', 'kind': 'side', 'count': '2',
         'size': ['t', 'height', 'depth'],
         'pos': ['t/2 + i*(width-t)', 'height/2', 'depth/2'],
         'rot': [0, 0, 0]},
        {'name': 'پاخور', 'kind': 'stretcher', 'count': '1',
         'size': ['width-2*t', 'stretcher_h', 'depth'],
         'pos': ['width/2', 'stretcher_h/2 + 90', 'depth/2'],
         'rot': [0, 0, 0]},
        {'name': 'تختهٔ پشتی', 'kind': 'backboard', 'count': '1',
         'size': ['width-2*t', 'back_h', 't'],
         'pos': ['width/2', 'height-back_h/2', 't/2'],
         'rot': [0, 0, 0]},
        {'name': 'سطح باکس', 'kind': 'box_top', 'count': 'box',
         'size': ['width-2*t', 't', 'shelf_depth'],
         'pos': ['width/2', 'height-back_h-t/2', 'shelf_depth/2'],
         'rot': [0, 0, 0]},
        {'name': 'کف باکس', 'kind': 'box_bottom', 'count': 'box',
         'size': ['width-2*t', 't', 'shelf_depth'],
         'pos': ['width/2', 'height-back_h-t-box_height-t/2', 'shelf_depth/2'],
         'rot': [0, 0, 0]},
        {'name': 'دیوارهٔ باکس', 'kind': 'box_side', 'count': '2*box',
         'size': ['t', 'box_height', 'shelf_depth'],
         'pos': ['t + t/2 + i*(width-3*t)', 'height-back_h-t-box_height/2', 'shelf_depth/2'],
         'rot': [0, 0, 0]},
        {'name': 'طبقهٔ بالا', 'kind': 'shelf', 'count': '1-box',
         'size': ['width-2*t', 't', 'shelf_depth'],
         'pos': ['width/2', 'height-back_h-t/2', 'shelf_depth/2'],
         'rot': [0, 0, 0]},
        {'name': 'طبقهٔ اضافه', 'kind': 'shelf', 'count': 'shelves',
         'size': ['width-2*t', 't', 'shelf_depth'],
         'pos': ['width/2',
                 'stretcher_h+90 + (i+1)*(((height-back_h-t-box_height-t if box else height-back_h-t) - (stretcher_h+90)) - shelves*t)/(shelves+1) + i*t + t/2',
                 'shelf_depth/2'],
         'rot': [0, 0, 0]},
    ],
}

# شروع خالی: دو پارامتر و یک قطعهٔ ساده تا طراح از صفر بسازد
STARTER_RECIPE = {
    'params': [
        {'key': 'width', 'label': 'طول', 'min': 200, 'max': 2000, 'step': 10, 'default': 600, 'unit': 'cm', 'visible': True},
        {'key': 'height', 'label': 'ارتفاع', 'min': 200, 'max': 2000, 'step': 10, 'default': 400, 'unit': 'cm', 'visible': True},
        {'key': 't', 'label': 'ضخامت ورق', 'min': 8, 'max': 30, 'step': 1, 'default': 18, 'unit': 'mm', 'visible': False},
    ],
    'parts': [
        {'name': 'قطعهٔ نمونه', 'kind': 'part', 'count': '1',
         'size': ['width', 'height', 't'],
         'pos': ['width/2', 'height/2', 't/2'],
         'rot': [0, 0, 0]},
    ],
}
