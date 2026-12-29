# -*- coding: utf-8 -*-
"""لایهٔ سازگاری: موتور عبارت‌ها به geometry/core/expr.py منتقل شد (r58).

یک منبع حقیقت دارد؛ این ماژول فقط نام‌های عمومی را دوباره صادر می‌کند تا
همهٔ importهای قدیمی (model3d_recipes، utils، views، تست‌ها) بدون تغییر
کار کنند.
"""
from geometry.core.expr import (  # noqa: F401
    MAX_DEPTH, MAX_TERMS, FUNCS,
    ExprError, eval_expr, eval_count, compile_or_none, expr_names,
)
