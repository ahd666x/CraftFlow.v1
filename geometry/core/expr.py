"""مقیّم امن عبارت‌های پارامتریک — هر اندازه و مکان قطعه می‌تواند
یک عبارت از پارامترها باشد؛ این ماژول تنها مکان محاسبهٔ عبارت‌هاست تا چیزی که
استودیو پیش‌نمایش می‌دهد، صفحهٔ مشتری و بعداً BOM سفارش همه همان را ببینند.

انتقال‌یافته از product/model3d_expr.py (r58) — یک منبع حقیقت؛ آن ماژول
فقط نام‌ها را دوباره صادر می‌کند.

دایرهٔ واژگان عمداً کوچک است: عدد، نام پارامتر، چهار عمل اصلی و پرانتز،
مقایسه و «اگر…وگرنه» برای فرمول‌های دوحالته، و توابع min/max/abs/floor/ceil/round.
هر چیز دیگر (صداکردن تابع ناشناخته، ویژگی شیء، اندیس، رشته، lambda) خطا می‌دهد؛
پس عبارتِ ذخیره‌شده هرگز کد دلخواه اجرا نمی‌کند.

واحد همه‌جا میلی‌متر؛ نام‌های رزرو «i» و «n» فقط داخل قطعه‌های چندتایی معنا دارند
(i از صفر شروع می‌شود — همان قرارداد model3d_recipes).
"""

import ast
import math

MAX_DEPTH = 24          # ژرفای بیشینهٔ درخت عبارت
MAX_TERMS = 400         # بیشینهٔ گره‌های مجاز — جلوگیری از عبارت‌های غول‌آسا

FUNCS = {
    'min': min,
    'max': max,
    'abs': abs,
    'floor': math.floor,
    'ceil': math.ceil,
    'round': round,
}


class ExprError(ValueError):
    """خطای عبارت — پیام فارسی برای نمایش مستقیم در استودیو."""


def _fail(msg):
    raise ExprError(msg)


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


def _eval(node, names, budget):
    if budget[0] <= 0:
        _fail('عبارت بیش از حد طولانی است')
    budget[0] -= 1

    if isinstance(node, ast.Expression):
        return _eval(node.body, names, budget)

    if isinstance(node, ast.Constant):
        v = node.value
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            _fail('فقط عدد مجاز است؛ متن و درست/نادرست در عبارت جایی ندارد')
        return float(v)

    if isinstance(node, ast.Name):
        if node.id in names:
            return float(names[node.id])
        _fail(f'نام «{node.id}» پارامتر تعریف نشده است')

    if isinstance(node, ast.BinOp):
        a = _eval(node.left, names, budget)
        b = _eval(node.right, names, budget)
        op = type(node.op)
        if op is ast.Add:
            return a + b
        if op is ast.Sub:
            return a - b
        if op is ast.Mult:
            return a * b
        if op is ast.Div:
            if b == 0:
                _fail('تقسیم بر صفر — مقدار بعضی پارامترها مخرج را صفر می‌کند')
            return a / b
        if op is ast.FloorDiv:
            if b == 0:
                _fail('تقسیم بر صفر')
            return math.floor(a / b)
        if op is ast.Mod:
            if b == 0:
                _fail('باقیمانده بر صفر')
            return math.fmod(a, b)
        if op is ast.Pow:
            return a ** b
        _fail('این عملگر در عبارت مجاز نیست')

    if isinstance(node, ast.UnaryOp):
        v = _eval(node.operand, names, budget)
        if isinstance(node.op, ast.USub):
            return -v
        if isinstance(node.op, ast.UAdd):
            return v
        _fail('این عملگر در عبارت مجاز نیست')

    if isinstance(node, ast.Compare):
        cur = _eval(node.left, names, budget)
        for op, rhs in zip(node.ops, node.comparators):
            b = _eval(rhs, names, budget)
            t = type(op)
            if t is ast.Lt:
                ok = cur < b
            elif t is ast.LtE:
                ok = cur <= b
            elif t is ast.Gt:
                ok = cur > b
            elif t is ast.GtE:
                ok = cur >= b
            elif t is ast.Eq:
                ok = cur == b
            elif t is ast.NotEq:
                ok = cur != b
            else:
                _fail('این مقایسه در عبارت مجاز نیست')
            if not ok:
                return 0.0
            cur = b
        return 1.0

    if isinstance(node, ast.BoolOp):
        vals = [_eval(v, names, budget) != 0 for v in node.values]
        return 1.0 if (all(vals) if isinstance(node.op, ast.And) else any(vals)) else 0.0

    if isinstance(node, ast.IfExp):
        return _eval(node.body, names, budget) if _eval(node.test, names, budget) != 0 \
            else _eval(node.orelse, names, budget)

    if isinstance(node, ast.Call):
        if not isinstance(node.func, ast.Name) or node.func.id not in FUNCS:
            _fail('تابع مجاز فقط min و max و abs و floor و ceil و round است')
        if node.keywords:
            _fail('آرگومان نام‌دار در توابع مجاز نیست')
        args = [_eval(a, names, budget) for a in node.args]
        if not args:
            _fail('تابع بدون آرگومان')
        return float(FUNCS[node.func.id](*args))

    _fail('این شکل عبارت مجاز نیست — فقط محاسبهٔ عددی ساده')


def eval_expr(expr, names):
    """محاسبهٔ عبارت با نام‌های داده‌شده؛ خروجی float.
    expr می‌تواند عدد خام هم باشد (فیلدی که کاربر فقط عدد نوشته)."""
    if isinstance(expr, (int, float)) and not isinstance(expr, bool):
        return float(expr)
    if not isinstance(expr, str) or not expr.strip():
        _fail('عبارت خالی است')
    try:
        tree = ast.parse(expr.strip(), mode='eval')
    except SyntaxError:
        _fail('صیغهٔ عبارت نادرست است')
    budget = [MAX_TERMS]
    return _eval(tree, names, budget)


def eval_count(expr, names, cap=300):
    """تعداد قطعهٔ چندتایی — عدد صحیح نامنفی با سقف."""
    v = eval_expr(expr, names)
    n = int(math.floor(v + 1e-9))
    if n < 0:
        n = 0
    if n > cap:
        n = cap
    return n


def compile_or_none(expr):
    """برای بررسی سریع صیغه در زمان ذخیره؛ None یعنی خراب."""
    try:
        eval_expr(expr, {'x': 1.0})
        return True
    except ExprError:
        return False


def expr_names(expr):
    """نام‌های استفاده‌شده در یک عبارت — برای بررسی ارجاع‌ها پیش از محاسبه
    (schema.py با این تابع می‌فهمد عبارت به پارامتر تعریف‌نشاده اشاره می‌کند؛
    بدون ارزیابی، تا تقسیم‌بر‌صفرِ مقادیر آزمایشی خطای دروغین ندهد).
    صیغهٔ خراب ExprError می‌دهد."""
    if not isinstance(expr, str) or not expr.strip():
        raise ExprError('عبارت خالی است')
    try:
        tree = ast.parse(expr.strip(), mode='eval')
    except SyntaxError:
        raise ExprError('صیغهٔ عبارت نادرست است')
    return {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
