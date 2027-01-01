# -*- coding: utf-8 -*-
"""اعتبارسنجی ساختاری نقشهٔ هندسی (اسکیمای v2) — بدون محاسبهٔ هندسه.

validate_blueprint(dict) → (Blueprint, errors): خطاها همه جمع می‌شوند تا
استودیو یک‌جا فهرست کامل را نشان دهد؛ هر خطا
{'where': 'parts[3].holes[2].x', 'message': '…'} است — همان سبک
validate_studio_recipe، تا صفحه دقیقاً همان خانهٔ اشتباه را علامت بزند.

عبارت‌ها فقط از نظر «صیغه و ارجاع» بررسی می‌شوند (با expr_names، بدون
ارزیابی)؛ محاسبهٔ واقعی کار solve.py است.

v2 (اصلاح حیاتی ۱ — مأموریت §۴): قطعه‌های دارای instances[] نمونه‌های
صریح دارند؛ اتصال‌ها و ارجاع‌ها با کلید inst به نمونهٔ مشخص می‌چسبند.
اسناد v1 (بدون instances[]) دقیقاً همان اعتبارسنجی قبلی را می‌گیرند.
"""

from __future__ import annotations

import re

from .blueprint import (SCHEMA_VERSION, Blueprint, Constraint, Hole,
                        Instance, Joint, Param, Part)
from .expr import ExprError, expr_names

# ── سقف‌ها (هم‌خوان با model3d_recipes تا یک نقشه از رسپی بزرگ‌تر نشود) ──
MAX_PARAMS = 24
MAX_PARTS = 60
MAX_HOLES_PER_PART = 400
MAX_TOTAL_HOLES = 6000
MAX_QTY = 300

RESERVED_NAMES = {'i', 'n', 'L', 'Wd', 'T'}   # نام‌های رزرو در عبارت‌ها
ID_RE = re.compile(r'^[a-z][a-z0-9_]{0,63}$')
# کلید پارامتر می‌تواند حرف بزرگ هم داشته باشد (W/H/D بدنه)؛ ولی نه نام‌های رزرو
PARAM_KEY_RE = re.compile(r'^[a-zA-Z][a-zA-Z0-9_]{0,31}$')
HOLE_K_RE = re.compile(r'^[a-z][a-z0-9_]{0,31}$')

ROLES = {'panel_v', 'bottom', 'top', 'shelf', 'post', 'back_rail', 'door',
         'drawer_front', 'drawer_box', 'back', 'part'}
HOLE_KINDS = {'drill', 'pocket', 'groove'}

# درب فرم‌رفتگی (مأموریت درب): kind + فیلدهای عدد/عبارت
PROFILE_KINDS = {'recess'}
# برنامهٔ CNC پارامتریک قطعه — محور «طول فایل» روی کدام بُعد محلی است
CNC_AXES = {'L', 'Wd'}
CNC_MAX_TEXT = 2 * 1024 * 1024     # همان سقف cnc_resizer
FACES = {'1', '2', '3', '4', '5', '6'}
RULES = {'fixed', 'edge', 'param', 'part_ref', 'joint'}
EDGE_FACES = {'1', '2', '3', '4'}     # لبه‌ها: 4=u=0، 3=u=L، 2=v=0، 1=v=Wd
AXES = {'x', 'y', 'z'}
ANCHOR_KINDS = {'side', 'plane', 'joint', 'front', 'absolute', 'loose'}
JOINT_KINDS = {'confirmat', 'edge', 'pin'}
CONFIDENCES = {'high', 'med', 'low'}
CONSTRAINT_KINDS = {'flush', 'edge_dist', 'floor_dist', 'top_dist', 'equal',
                    'equal_spacing', 'between', 'symmetry'}
BODY_PLANES = {'front', 'back', 'left', 'right', 'floor', 'ceiling'}
PART_PROPS = {'center', 'lo', 'hi'}
STATUSES = {'proposed', 'approved'}
ORIGINS = {'auto', 'manual'}


def _err(errors, where, message):
    errors.append({'where': where, 'message': message})


def _num_or_expr(v, where, errors, required=True):
    """عدد یا عبارت → float یا str؛ نامعتبر = None + خطا."""
    if v is None:
        if required:
            _err(errors, where, 'مقدار الزامی است')
        return None
    if isinstance(v, bool):
        _err(errors, where, 'درست/نادرست مجاز نیست — عدد یا عبارت')
        return None
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        s = v.strip()
        if not s:
            if required:
                _err(errors, where, 'مقدار خالی است')
            return None
        try:
            return float(s)
        except ValueError:
            return s
    _err(errors, where, 'عدد یا رشتهٔ عبارت باید باشد')
    return None


def _check_names(expr, allowed, where, errors):
    """ارجاع‌های عبارت باید همه تعریف‌شده باشند."""
    if not isinstance(expr, str):
        return
    try:
        unknown = expr_names(expr) - allowed
    except ExprError as e:
        _err(errors, where, str(e))
        return
    if unknown:
        _err(errors, where,
             'نام‌های تعریف‌نشده: ' + '، '.join(sorted(unknown)))


def _axis_unit(v, where, errors):
    """بردار واحدِ هم‌راستای محور → فهرست سه‌تایی یا None."""
    if not isinstance(v, (list, tuple)) or len(v) != 3:
        _err(errors, where, 'بردار باید فهرست سه‌تایی باشد')
        return None
    try:
        vals = [float(x) for x in v]
    except (TypeError, ValueError):
        _err(errors, where, 'مؤلفه‌های بردار باید عدد باشند')
        return None
    nz = [c for c in vals if abs(c) > 1e-9]
    if len(nz) != 1 or abs(abs(nz[0]) - 1.0) > 1e-6:
        _err(errors, where,
             'محورها در اسکیمای v1 فقط هم‌راستای محورهای جهان‌اند (یک مؤلفهٔ ±۱)')
        return None
    return vals


def _parse_orient(o, where, errors):
    if not isinstance(o, dict):
        _err(errors, where, 'جهت‌گیری باید آبجکت u/v/n6 باشد')
        return None
    u = _axis_unit(o.get('u'), f'{where}.u', errors)
    v = _axis_unit(o.get('v'), f'{where}.v', errors)
    n6 = _axis_unit(o.get('n6'), f'{where}.n6', errors)
    if not (u and v and n6):
        return None
    def dot(a, b):
        return sum(a[i] * b[i] for i in range(3))
    if abs(dot(u, v)) > 1e-6 or abs(dot(u, n6)) > 1e-6 or abs(dot(v, n6)) > 1e-6:
        _err(errors, where, 'محورهای u/v/n6 باید بر هم عمود باشند')
        return None
    return {'u': u, 'v': v, 'n6': n6}


# ── پارامترها ────────────────────────────────────────────────────────
def _parse_params(raw, errors):
    if raw is None:
        raw = []
    if not isinstance(raw, list):
        _err(errors, 'params', 'پارامترها باید آرایه باشند')
        return []
    if len(raw) > MAX_PARAMS:
        _err(errors, 'params', f'بیش از {MAX_PARAMS} پارامتر مجاز نیست')
        raw = raw[:MAX_PARAMS]
    out, seen, bodies = [], set(), set()
    ref_keys = set()   # کلیدهای ارجاع‌پذیر — حتی وقتی خود پارامتر خطا دارد،
                       # تا یک خطا آبشاری به دوازده خطای «نام تعریف‌نشده» نگردد
    for j, p in enumerate(raw):
        if not isinstance(p, dict):
            _err(errors, f'params[{j}]', 'پارامتر باید آبجکت باشد')
            continue
        key = p.get('key')
        if not isinstance(key, str) or not PARAM_KEY_RE.match(key):
            _err(errors, f'params[{j}].key',
                 'نام پارامتر باید با حرف لاتین شروع شود و فقط حرف و رقم و _ باشد')
            continue
        if key in RESERVED_NAMES:
            _err(errors, f'params[{j}].key',
                 f'نام «{key}» رزرو شده است (i/n/L/Wd/T)')
            continue
        if key in seen:
            _err(errors, f'params[{j}].key', 'نام پارامتر تکراری است')
            continue
        seen.add(key)
        ref_keys.add(key)
        where = f'params[{key}]'
        expr = _num_or_expr(p.get('expr', 0), f'{where}.expr', errors)
        mn = _num_or_expr(p.get('min', 0), f'{where}.min', errors)
        mx = _num_or_expr(p.get('max', 100), f'{where}.max', errors)
        if None in (expr, mn, mx):
            continue
        # ارجاع‌ها فقط به پارامترهای قبلی — حل تضمینی و بدون چرخه
        known = set(seen) - {key}
        _check_names(expr, known, f'{where}.expr', errors)
        _check_names(mn, known, f'{where}.min', errors)
        _check_names(mx, known, f'{where}.max', errors)
        if isinstance(mn, float) and isinstance(mx, float) and not (mx > mn):
            _err(errors, f'{where}.max', 'بیشینه باید از کمینه بزرگ‌تر باشد')
            continue
        body = p.get('body')
        if body is not None and body not in ('W', 'H', 'D'):
            _err(errors, f'{where}.body', 'پارامتر بدنه فقط W یا H یا D است')
            body = None
        if body:
            if body in bodies:
                _err(errors, f'{where}.body',
                     f'پارامتر بدنهٔ {body} از قبل تعریف شده است')
            bodies.add(body)
        label = p.get('label') if isinstance(p.get('label'), str) else ''
        out.append(Param(key=key, label=label.strip() or key, expr=expr,
                         min=mn, max=mx, body=body,
                         count=bool(p.get('count', False)),
                         visible=bool(p.get('visible', True))))
    return out, ref_keys


# ── سوراخ‌ها ─────────────────────────────────────────────────────────
def _parse_holes(raw, part_id, param_names, errors, offset, reserved_ks=None,
                 where_ns='holes'):
    """پارس holes[] (+ grooves[])؛ offset = شمارندهٔ سراسری برای where.

    reserved_ks = نام‌های سوراخِ از قبل مصرف‌شده در همان قطعه (برای
    extra_holes نمونه‌ها: نام k در کل قطعه — مشترک + همهٔ extraها — یکتاست).
    where_ns = بخشِ مسیر خطا ('holes' یا 'instances[iid].extra_holes')."""
    base = f'parts[{part_id}].{where_ns}'
    if raw is None:
        raw = []
    if not isinstance(raw, list):
        _err(errors, base, 'سوراخ‌ها باید آرایه باشند')
        return []
    if len(raw) > MAX_HOLES_PER_PART:
        _err(errors, base,
             f'بیش از {MAX_HOLES_PER_PART} سوراخ در یک قطعه مجاز نیست')
        raw = raw[:MAX_HOLES_PER_PART]
    allowed = param_names | RESERVED_NAMES
    out, seen = [], set(reserved_ks or ())
    for j, h in enumerate(raw):
        if not isinstance(h, dict):
            _err(errors, f'{base}[{j}]',
                 'سوراخ باید آبجکت باشد')
            continue
        k = h.get('k')
        if not isinstance(k, str) or not HOLE_K_RE.match(k):
            _err(errors, f'{base}[{j}].k',
                 'شناسهٔ سوراخ باید با حرف لاتین کوچک شروع شود (حرف/رقم/_)')
            continue
        if k in seen:
            _err(errors, f'{base}[{k}].k',
                 'شناسهٔ سوراخ در این قطعه تکراری است')
            continue
        seen.add(k)
        where = f'{base}[{k}]'
        kind = h.get('kind', 'drill')
        if kind not in HOLE_KINDS:
            _err(errors, f'{where}.kind', 'نوع سوراخ فقط drill یا pocket یا groove است')
            kind = 'drill'
        face = str(h.get('face', '6'))
        if face not in FACES:
            _err(errors, f'{where}.face', 'صورت سوراخ باید ۱ تا ۶ باشد')
            face = '6'
        hole = Hole(k=k, kind=kind, face=face)
        for f in ('x', 'y', 'dia', 'depth', 'z', 'width', 'end_x', 'end_y'):
            val = _num_or_expr(h.get(f), f'{where}.{f}', errors, required=False)
            setattr(hole, f, val)
        if hole.x is None or hole.y is None:
            _err(errors, where, 'مختصات x و y سوراخ الزامی است')
            continue
        for f in ('x', 'y', 'dia', 'depth', 'z', 'width', 'end_x', 'end_y'):
            _check_names(getattr(hole, f), allowed, f'{where}.{f}', errors)
        rule = h.get('rule', 'fixed')
        if rule not in RULES:
            _err(errors, f'{where}.rule',
                 'وضعیت سوراخ فقط fixed یا edge یا param یا part_ref یا joint است')
            rule = 'fixed'
        ref = h.get('ref') if isinstance(h.get('ref'), dict) else {}
        if rule == 'fixed':
            if not isinstance(hole.x, float) or not isinstance(hole.y, float):
                _err(errors, f'{where}.rule',
                     'سوراخ ثابت باید x و y عدد خام باشد (عبارت‌دار → param)')
        elif rule == 'param':
            if not (isinstance(hole.x, str) or isinstance(hole.y, str)):
                _err(errors, f'{where}.rule',
                     'سوراخ param باید دست‌کم یکی از x/y عبارت باشد (عدد خام → fixed)')
        elif rule == 'edge':
            if ref.get('edge') not in EDGE_FACES:
                _err(errors, f'{where}.ref.edge',
                     'لبه باید ۱، ۲، ۳ یا ۴ باشد (۴=u=0، ۳=u=L، ۲=v=0، ۱=v=Wd)')
            else:
                dist = _num_or_expr(ref.get('dist'), f'{where}.ref.dist', errors)
                if dist is not None:
                    _check_names(dist, allowed, f'{where}.ref.dist', errors)
                    ref['dist'] = dist
        elif rule in ('joint', 'part_ref'):
            if rule == 'joint':
                if not isinstance(ref.get('joint'), str):
                    _err(errors, f'{where}.ref.joint', 'شناسهٔ اتصال الزامی است')
                if ref.get('axis') not in AXES:
                    _err(errors, f'{where}.ref.axis', 'محور باید x یا y یا z باشد')
            else:
                if not isinstance(ref.get('part'), str):
                    _err(errors, f'{where}.ref.part', 'شناسهٔ قطعهٔ مرجع الزامی است')
                if ref.get('prop') not in PART_PROPS:
                    _err(errors, f'{where}.ref.prop', 'ویژگی فقط center یا lo یا hi است')
                if ref.get('axis') not in AXES:
                    _err(errors, f'{where}.ref.axis', 'محور باید x یا y یا z باشد')
            off = _num_or_expr(ref.get('off'), f'{where}.ref.off', errors,
                               required=False)
            if off is not None:
                _check_names(off, allowed, f'{where}.ref.off', errors)
                ref['off'] = off
        hole.rule = rule
        hole.ref = ref
        hole.tag = h.get('tag') if isinstance(h.get('tag'), str) else ''
        hole.status = h.get('status', 'proposed')
        if hole.status not in STATUSES:
            _err(errors, f'{where}.status', 'وضعیت فقط proposed یا approved است')
            hole.status = 'proposed'
        hole.origin = h.get('origin', 'auto')
        if hole.origin not in ORIGINS:
            _err(errors, f'{where}.origin', 'مبدأ فقط auto یا manual است')
            hole.origin = 'auto'
        # وضعیت عبوری/کور (DrillFeature §۵) — True/False یا خالی (=استنباط از عمق)
        through = h.get('through')
        if through is not None and not isinstance(through, bool):
            _err(errors, f'{where}.through',
                 'وضعیت عبوری فقط درست/نادرست یا خالی است (خالی = از عمق استنباط می‌شود)')
            through = None
        hole.through = through
        src = h.get('src')
        if src is not None and not isinstance(src, str):
            _err(errors, f'{where}.src', 'منبع سوراخ باید رشته باشد')
            src = ''
        hole.src = (src or '')[:80]
        out.append(hole)
    return out


# ── لنگر ─────────────────────────────────────────────────────────────
def _parse_anchor(a, part_id, param_names, errors, label='anchor'):
    where = f'parts[{part_id}].anchor' if label == 'anchor' \
        else f'parts[{part_id}].{label}'
    if not isinstance(a, dict):
        _err(errors, where, 'لنگر الزامی است')
        return None
    kind = a.get('kind')
    if kind not in ANCHOR_KINDS:
        _err(errors, f'{where}.kind',
             'لنگر فقط side یا plane یا joint یا front یا absolute یا loose است')
        return None
    allowed = param_names | RESERVED_NAMES
    pos = {}
    if isinstance(a.get('pos'), dict):
        for ax in ('x', 'y', 'z'):
            if ax in (a.get('pos') or {}):
                v = _num_or_expr(a['pos'][ax], f'{where}.pos.{ax}', errors)
                if v is not None:
                    _check_names(v, allowed, f'{where}.pos.{ax}', errors)
                    pos[ax] = v
    if kind == 'side':
        if a.get('side') not in ('left', 'right'):
            _err(errors, f'{where}.side', 'side باید left یا right باشد')
        if 'x' in pos:
            _err(errors, f'{where}.pos.x',
                 'side خودش x را تعیین می‌کند؛ pos.x زائد است')
    elif kind == 'joint':
        jt = a.get('joint') if isinstance(a.get('joint'), dict) else {}
        if not isinstance(jt.get('id'), str):
            _err(errors, f'{where}.joint.id', 'شناسهٔ اتصال الزامی است')
        if jt.get('axis') not in AXES:
            _err(errors, f'{where}.joint.axis', 'محور باید x یا y یا z باشد')
        if jt.get('axis') in pos:
            _err(errors, f'{where}.pos',
                 f'محور {jt.get("axis")} از اتصال می‌آید؛ pos نباید آن را تعیین کند')
    elif kind == 'loose':
        if pos:
            _err(errors, f'{where}.pos', 'قطعهٔ loose خودش کنار بدنه می‌نشیند؛ pos ندارد')
    return {'kind': kind, 'side': a.get('side'), 'pos': pos,
            'joint': a.get('joint') if isinstance(a.get('joint'), dict) else {}}


# ── نمونه‌های صریح (v2 — اصلاح حیاتی ۱) ───────────────────────────────
def _parse_hole_rule(r, part_id, iid, k, param_names, holes_ns, errors):
    """قاعدهٔ بازنویسی‌شدهٔ یک سوراخ روی یک نمونه — همان قواعد _parse_holes.

    holes_ns = نام‌های مجاز سوراخ‌های همان قطعه (spec + extra) برای پیام خطا.
    خروجی: dict قاعده یا None."""
    where = f'parts[{part_id}].instances[{iid}].hole_rules[{k}]'
    if not isinstance(r, dict):
        _err(errors, where, 'قاعدهٔ سوراخ باید آبجکت باشد')
        return None
    rule = r.get('rule', 'fixed')
    if rule not in RULES:
        _err(errors, f'{where}.rule',
             'وضعیت سوراخ فقط fixed یا edge یا param یا part_ref یا joint است')
        rule = 'fixed'
    ref = r.get('ref') if isinstance(r.get('ref'), dict) else {}
    if rule == 'edge':
        if ref.get('edge') not in EDGE_FACES:
            _err(errors, f'{where}.ref.edge',
                 'لبه باید ۱، ۲، ۳ یا ۴ باشد (۴=u=0، ۳=u=L، ۲=v=0، ۱=v=Wd)')
        else:
            dist = _num_or_expr(ref.get('dist'), f'{where}.ref.dist', errors)
            if dist is not None:
                _check_names(dist, param_names | RESERVED_NAMES,
                             f'{where}.ref.dist', errors)
                ref['dist'] = dist
    elif rule in ('joint', 'part_ref'):
        if rule == 'joint':
            if not isinstance(ref.get('joint'), str):
                _err(errors, f'{where}.ref.joint', 'شناسهٔ اتصال الزامی است')
            if ref.get('axis') not in AXES:
                _err(errors, f'{where}.ref.axis', 'محور باید x یا y یا z باشد')
        else:
            if not isinstance(ref.get('part'), str):
                _err(errors, f'{where}.ref.part', 'شناسهٔ قطعهٔ مرجع الزامی است')
            if ref.get('prop') not in PART_PROPS:
                _err(errors, f'{where}.ref.prop', 'ویژگی فقط center یا lo یا hi است')
            if ref.get('axis') not in AXES:
                _err(errors, f'{where}.ref.axis', 'محور باید x یا y یا z باشد')
        off = _num_or_expr(ref.get('off'), f'{where}.ref.off', errors,
                           required=False)
        if off is not None:
            _check_names(off, param_names | RESERVED_NAMES,
                         f'{where}.ref.off', errors)
            ref['off'] = off
    out = {'rule': rule, 'ref': ref}
    tag = r.get('tag')
    if isinstance(tag, str):
        out['tag'] = tag
    # بازنویسی مختصات (اختیاری): نمونه می‌تواند جای سوراخ مشترک را کمی
    # جابه‌جا کند (مثل جفت آینه‌ای L/R با فایل هم‌بایت) — عدد یا عبارت
    for f in ('x', 'y'):
        v = r.get(f)
        if v is None:
            continue
        v = _num_or_expr(v, f'{where}.{f}', errors)
        if v is not None:
            _check_names(v, param_names | RESERVED_NAMES,
                         f'{where}.{f}', errors)
            out[f] = v
    status = r.get('status')
    if status is not None:
        if status not in STATUSES:
            _err(errors, f'{where}.status', 'وضعیت فقط proposed یا approved است')
        else:
            out['status'] = status
    origin = r.get('origin')
    if origin is not None:
        if origin not in ORIGINS:
            _err(errors, f'{where}.origin', 'مبدأ فقط auto یا manual است')
        else:
            out['origin'] = origin
    return out


def _parse_instances(raw, part, param_names, errors, seen_iids):
    """instances[] یک قطعه — نمونه‌های مستقل با لنگر/جهت‌گیری خودشان."""
    if raw is None:
        return []
    if not isinstance(raw, list):
        _err(errors, f'parts[{part.id}].instances', 'نمونه‌ها باید آرایه باشند')
        return []
    if not raw:
        return []            # آرایهٔ خالی = قطعهٔ بدون نمونه؛ در solve هشدار
    out = []
    extra_used = {h.k for h in part.holes}
    for j, r in enumerate(raw):
        if not isinstance(r, dict):
            _err(errors, f'parts[{part.id}].instances[{j}]',
                 'نمونه باید آبجکت باشد')
            continue
        iid = r.get('id')
        if not isinstance(iid, str) or not ID_RE.match(iid):
            _err(errors, f'parts[{part.id}].instances[{j}].id',
                 'شناسهٔ نمونه باید با حرف لاتین کوچک شروع شود (حرف/رقم/_)')
            continue
        if iid in seen_iids:
            _err(errors, f'parts[{part.id}].instances[{iid}].id',
                 f'شناسهٔ نمونهٔ «{iid}» تکراری است (نام قطعه یا نمونهٔ دیگر)')
            continue
        seen_iids.add(iid)
        where = f'parts[{part.id}].instances[{iid}]'
        anchor = _parse_anchor(r.get('anchor'), part.id, param_names, errors,
                               label=f'instances[{iid}].anchor')
        if anchor is None:
            continue
        inst = Instance(id=iid, anchor=anchor)
        if r.get('orient') is not None:
            inst.orient = _parse_orient(
                r.get('orient'), f'{where}.orient', errors)
        elif anchor.get('kind') not in ('side', 'loose'):
            _err(errors, f'{where}.orient',
                 'جهت‌گیری برای لنگرهای غیر side الزامی است (سه بردار u/v/n6)')
        # سوراخ‌های اختصاصی همین نمونه — نام k در کل قطعه یکتاست
        extra = _parse_holes(r.get('extra_holes'), part.id, param_names,
                             errors, 0, reserved_ks=extra_used,
                             where_ns=f'instances[{iid}].extra_holes')
        inst.extra_holes = extra
        extra_used.update({h.k for h in extra})
        # بازنویسی قواعد سوراخ‌های مشترک
        rules_raw = r.get('hole_rules')
        if rules_raw is not None:
            if not isinstance(rules_raw, dict):
                _err(errors, f'{where}.hole_rules',
                     'بازنویسی قواعد باید آبجکت {sourakh: qaid} باشد')
            else:
                known = {h.k for h in part.holes} | {h.k for h in extra}
                for k, hr in rules_raw.items():
                    if not isinstance(k, str) or k not in known:
                        _err(errors, f'{where}.hole_rules[{k}]',
                             f'سوراخ «{k}» در قطعه نیست (spec یا extra)')
                        continue
                    parsed = _parse_hole_rule(hr, part.id, iid, k,
                                              param_names, known, errors)
                    if parsed is not None:
                        inst.hole_rules[k] = parsed
        status = r.get('status')
        if status is not None:
            if status not in STATUSES:
                _err(errors, f'{where}.status',
                     'وضعیت فقط proposed یا approved است')
                status = None
            inst.status = status
        origin = r.get('origin')
        if origin is not None:
            if origin not in ORIGINS:
                _err(errors, f'{where}.origin', 'مبدأ فقط auto یا manual است')
                origin = 'auto'
            inst.origin = origin
        out.append(inst)
    return out


# ── پروفایل درب و برنامهٔ CNC (مأموریت درب فرم‌رفتگی) ──────────────────
def _parse_profile(raw, pid, param_names, errors):
    """پروفایل درب فرم‌رفتگی → dict یا {}.

    {'kind':'recess', 'frame': عدد|عبارت, 'depth': عدد|عبارت,
     'mid': عدد|عبارت (اختیاری — ریل وسط)}
    مقادیر در solve با پارامترها ارزیابی می‌شوند؛ این‌جا فقط صیغه/ارجاع."""
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        _err(errors, f'parts[{pid}].profile', 'پروفایل باید آبجکت باشد')
        return {}
    kind = raw.get('kind')
    if kind not in PROFILE_KINDS:
        _err(errors, f'parts[{pid}].profile.kind',
             'نوع پروفایل فقط recess است (درب قاب + پنل فرورفته)')
        return {}
    allowed = param_names | RESERVED_NAMES
    out = {'kind': kind}
    missing = False
    for f in ('frame', 'depth'):
        v = _num_or_expr(raw.get(f), f'parts[{pid}].profile.{f}', errors)
        if v is None:
            missing = True
            continue
        _check_names(v, allowed, f'parts[{pid}].profile.{f}', errors)
        out[f] = v
    if missing:
        return {}
    mid = raw.get('mid')
    if mid is not None:
        v = _num_or_expr(mid, f'parts[{pid}].profile.mid', errors,
                         required=False)
        if v is not None:
            _check_names(v, allowed, f'parts[{pid}].profile.mid', errors)
            out['mid'] = v
    return out


def _parse_cnc(raw, pid, param_names, errors):
    """برنامهٔ CNC پارامتریک قطعه → dict یا {}.

    {'text': G-code, 'axis': 'L'|'Wd' (بعد محلی که محور Y فایل است),
     'base': عدد|عبارت (طول مبنای فایل), 'dia': قطر فرز پیش‌فرض}
    متن در سند ذخیره می‌شود (خودکفا و نسخه‌دار)؛ در سفارش با موتور
    cnc_resizer به اندازهٔ جدید کشیده می‌شود."""
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        _err(errors, f'parts[{pid}].cnc', 'برنامهٔ CNC باید آبجکت باشد')
        return {}
    text = raw.get('text')
    if not isinstance(text, str) or not text.strip():
        _err(errors, f'parts[{pid}].cnc.text', 'متن G-code الزامی است')
        return {}
    if len(text) > CNC_MAX_TEXT:
        _err(errors, f'parts[{pid}].cnc.text',
             f'برنامهٔ CNC بیش از {CNC_MAX_TEXT // 1024} کیلوبایت است')
        return {}
    if not re.search(r'G[0-3](?!\d)', text):
        _err(errors, f'parts[{pid}].cnc.text',
             'متن شبیه G-code نیست (فرمان G0/G1/G2/G3 پیدا نشد)')
        return {}
    axis = raw.get('axis', 'Wd')
    if axis not in CNC_AXES:
        _err(errors, f'parts[{pid}].cnc.axis',
             'محور طول فایل باید L یا Wd (بُعد محلی قطعه) باشد')
        axis = 'Wd'
    allowed = param_names | RESERVED_NAMES
    base = _num_or_expr(raw.get('base'), f'parts[{pid}].cnc.base', errors)
    if base is None:
        return {}
    _check_names(base, allowed, f'parts[{pid}].cnc.base', errors)
    out = {'text': text, 'axis': axis, 'base': base}
    dia = raw.get('dia')
    if dia is not None:
        v = _num_or_expr(dia, f'parts[{pid}].cnc.dia', errors, required=False)
        if v is not None:
            _check_names(v, allowed, f'parts[{pid}].cnc.dia', errors)
            out['dia'] = v
    return out


# ── قطعه‌ها ──────────────────────────────────────────────────────────
def _parse_parts(raw, param_names, errors, seen_iids):
    if raw is None:
        raw = []
    if not isinstance(raw, list):
        _err(errors, 'parts', 'قطعه‌ها باید آرایه باشند')
        return []
    if len(raw) > MAX_PARTS:
        _err(errors, 'parts', f'بیش از {MAX_PARTS} قطعه مجاز نیست')
        raw = raw[:MAX_PARTS]
    out, seen, total_holes = [], set(), 0
    for j, q in enumerate(raw):
        if not isinstance(q, dict):
            _err(errors, f'parts[{j}]', 'قطعه باید آبجکت باشد')
            continue
        pid = q.get('id')
        if not isinstance(pid, str) or not ID_RE.match(pid):
            _err(errors, f'parts[{j}].id',
                 'شناسهٔ قطعه باید با حرف لاتین کوچک شروع شود (حرف/رقم/_)')
            continue
        if pid in seen:
            _err(errors, f'parts[{j}].id', 'شناسهٔ قطعه تکراری است')
            continue
        seen.add(pid)
        where = f'parts[{pid}]'
        part = Part(id=pid)
        role = q.get('role', 'part')
        if role not in ROLES:
            _err(errors, f'{where}.role', 'نقش قطعه شناخته نمی‌شود')
            role = 'part'
        part.role = role
        name = q.get('name') if isinstance(q.get('name'), str) else ''
        part.name = name.strip() or pid
        # تعداد: عدد ۱..MAX_QTY یا عبارت با پارامترها/i/n
        qty = q.get('qty', 1)
        if isinstance(qty, bool) or not isinstance(qty, (int, float, str)):
            _err(errors, f'{where}.qty', 'تعداد باید عدد یا عبارت باشد')
            continue
        if isinstance(qty, str):
            _check_names(qty, param_names | {'i', 'n'}, f'{where}.qty', errors)
            part.qty = qty
        else:
            qi = int(qty)
            if not (0 <= qi <= MAX_QTY):
                _err(errors, f'{where}.qty', f'تعداد باید ۰ تا {MAX_QTY} باشد')
                continue
            part.qty = qi
        # ابعاد: L/Wd/T همه الزامی
        size_raw = q.get('size') if isinstance(q.get('size'), dict) else {}
        size = {}
        for f in ('L', 'Wd', 'T'):
            v = _num_or_expr(size_raw.get(f), f'{where}.size.{f}', errors)
            if v is None:
                continue
            _check_names(v, param_names | {'i', 'n'}, f'{where}.size.{f}', errors)
            size[f] = v
        if len(size) == 3:
            part.size = size
        # سوراخ‌ها + شیارها (یکجا نرمال می‌شوند؛ k در کل قطعه یکتاست)
        holes = list(q.get('holes') or [])
        holes += list(q.get('grooves') or [])
        part.holes = _parse_holes(holes, pid, param_names, errors, total_holes)
        total_holes += len(part.holes)
        # نمونه‌های صریح (v2) — لنگر/جهت‌گیری مالِ نمونه‌هاست نه قطعه
        part.instances = _parse_instances(q.get('instances'), part,
                                         param_names, errors, seen_iids)
        has_inst = bool(part.instances)
        anchor = None
        if has_inst:
            if q.get('anchor') is not None:
                _err(errors, f'{where}.anchor',
                     'قطعهٔ دارای نمونه‌های صریح لنگر ندارد؛ لنگر روی هر '
                     'نمونه تعریف می‌شود')
            if q.get('orient') is not None:
                _err(errors, f'{where}.orient',
                     'قطعهٔ دارای نمونه‌های صریح جهت‌گیری ندارد؛ جهت‌گیری '
                     'روی هر نمونه تعریف می‌شود')
            if 'qty' in q and isinstance(part.qty, int) \
                    and part.qty != len(part.instances):
                _err(errors, f'{where}.qty',
                     f'تعداد ({part.qty}) با شمار نمونه‌های صریح '
                     f'({len(part.instances)}) یکی نیست')
        else:
            anchor = _parse_anchor(q.get('anchor'), pid, param_names, errors)
            if anchor is not None:
                part.anchor = anchor
            # جهت‌گیری در سطح قطعه (مستقل از لنگر)؛ برای side/loose پیش‌فرض دارد
            if q.get('orient') is not None:
                part.orient = _parse_orient(q.get('orient'),
                                            f'parts[{pid}].orient', errors)
            elif anchor is not None and anchor.get('kind') not in ('side', 'loose'):
                _err(errors, f'parts[{pid}].orient',
                     'جهت‌گیری برای لنگرهای غیر side الزامی است (سه بردار u/v/n6)')
        src = q.get('source') if isinstance(q.get('source'), dict) else {}
        if src.get('kind') not in ('scx', 'bom'):
            src = {'kind': 'bom'}
        part.source = src
        # درب فرم‌رفتگی + برنامهٔ CNC (مأموریت درب)
        part.profile = _parse_profile(q.get('profile'), pid, param_names,
                                      errors)
        part.cnc = _parse_cnc(q.get('cnc'), pid, param_names, errors)
        bc = q.get('barcode') if isinstance(q.get('barcode'), str) else ''
        part.barcode = bc
        for f in ('bom_part_id', 'bom_row_id'):
            v = q.get(f)
            if v is not None and not isinstance(v, int):
                _err(errors, f'{where}.{f}', 'شناسهٔ BOM باید عدد صحیح باشد')
                v = None
            setattr(part, f, v)
        part.status = q.get('status', 'proposed')
        if part.status not in STATUSES:
            _err(errors, f'{where}.status', 'وضعیت فقط proposed یا approved است')
            part.status = 'proposed'
        part.origin = q.get('origin', 'auto')
        if part.origin not in ORIGINS:
            _err(errors, f'{where}.origin', 'مبدأ فقط auto یا manual است')
            part.origin = 'auto'
        out.append(part)
    if total_holes > MAX_TOTAL_HOLES:
        _err(errors, 'parts', f'مجموع سوراخ‌ها بیش از {MAX_TOTAL_HOLES} است')
    return out


# ── اتصال‌ها ─────────────────────────────────────────────────────────
def _parse_joints(raw, parts, param_names, errors):
    if raw is None:
        raw = []
    if not isinstance(raw, list):
        _err(errors, 'joints', 'اتصال‌ها باید آرایه باشند')
        return []
    by_id = {q.id: q for q in parts}
    holes_of = {q.id: {h.k for h in q.holes} for q in parts}
    extras_of = {}          # (pid, iid) → نام‌های سوراخ‌های اختصاصی نمونه
    for q in parts:
        for it in q.instances:
            extras_of[(q.id, it.id)] = {h.k for h in it.extra_holes}
    out, seen = [], set()
    for j, c in enumerate(raw):
        if not isinstance(c, dict):
            _err(errors, f'joints[{j}]', 'اتصال باید آبجکت باشد')
            continue
        cid = c.get('id')
        if not isinstance(cid, str) or not ID_RE.match(cid):
            _err(errors, f'joints[{j}].id', 'شناسهٔ اتصال نامعتبر است')
            continue
        if cid in seen:
            _err(errors, f'joints[{j}].id', 'شناسهٔ اتصال تکراری است')
            continue
        seen.add(cid)
        where = f'joints[{cid}]'
        kind = c.get('kind', 'confirmat')
        if kind not in JOINT_KINDS:
            _err(errors, f'{where}.kind', 'نوع اتصال فقط confirmat یا edge یا pin است')
            kind = 'confirmat'
        joint = Joint(id=cid, kind=kind)
        for side_key in ('a', 'b'):
            s = c.get(side_key) if isinstance(c.get(side_key), dict) else {}
            pid = s.get('part')
            hk = s.get('hole')
            side = {'part': pid, 'hole': hk}
            if not isinstance(pid, str) or pid not in by_id:
                _err(errors, f'{where}.{side_key}.part', 'قطعهٔ ناشناخته')
            else:
                part = by_id[pid]
                # نمونهٔ هدف این سر اتصال (v2 — اصلاح حیاتی ۱):
                # قطعهٔ دارای instances[] → inst الزامی و باید عضو همان
                # قطعه باشد؛ قطعهٔ v1 → inst اختیاری با قالب pid یا pid#k
                inst = s.get('inst')
                if part.instances:
                    if not isinstance(inst, str) \
                            or inst not in {it.id for it in part.instances}:
                        _err(errors, f'{where}.{side_key}.inst',
                             f'قطعهٔ «{pid}» چند نمونهٔ صریح دارد؛ سر اتصال '
                             'باید به نمونهٔ مشخص (inst) اشاره کند')
                        inst = None
                elif isinstance(part.qty, int) and part.qty != 1:
                    if not isinstance(inst, str) \
                            or not re.match(rf'^{re.escape(pid)}(#\d+)?$', inst) \
                            or inst == pid:
                        _err(errors, f'{where}.{side_key}.inst',
                             f'قطعهٔ «{pid}» چند نمونه دارد (qty={part.qty})؛ '
                             f'نمونه را مشخص کنید (مثل {pid}#2)')
                        inst = None
                elif inst is not None:
                    if not isinstance(inst, str) \
                            or not re.match(rf'^{re.escape(pid)}(#\d+)?$', inst):
                        _err(errors, f'{where}.{side_key}.inst',
                             f'نمونه باید «{pid}» یا «{pid}#k» باشد')
                        inst = None
                    elif inst == pid:
                        inst = None    # تک‌نمونه: inst همان pid = بدون inst
                if isinstance(inst, str):
                    side['inst'] = inst
                holes_here = set(holes_of.get(pid, set()))
                if isinstance(inst, str):
                    holes_here |= extras_of.get((pid, inst), set())
                if not isinstance(hk, str) or hk not in holes_here:
                    _err(errors, f'{where}.{side_key}.hole',
                         f'سوراخ «{hk}» در قطعهٔ «{pid}» نیست')
            # r84 (ایراد ۳ بازبینی): فهرست کامل سوراخ‌های همان سر اتصال —
            # پیچ الیت = کانال + سر روی یک قطعه؛ drop شدن سوراخ دوم
            # (مثل _ja آرشیو) یعنی خروجی ماشین/مانیفست از هم می‌پاشد.
            side_holes = s.get('holes')
            if side_holes is None:
                side_holes = [hk]
            if (not isinstance(side_holes, list)
                    or not all(isinstance(x, str) for x in side_holes)
                    or not side_holes):
                _err(errors, f'{where}.{side_key}.holes',
                     'سوراخ‌های سر اتصال باید آرایهٔ شناسه باشند')
                side_holes = [hk]
            else:
                holes_here = set(holes_of.get(pid, set()))
                if isinstance(side.get('inst'), str):
                    holes_here |= extras_of.get(
                        (pid, side['inst']), set())
                clean, seen_k = [], set()
                for x in side_holes:
                    if x in seen_k:
                        continue
                    seen_k.add(x)
                    if x not in holes_here:
                        _err(errors, f'{where}.{side_key}.holes',
                             f'سوراخ «{x}» در قطعهٔ «{pid}» نیست')
                    else:
                        clean.append(x)
                side_holes = clean or [hk]
                if hk not in side_holes:
                    # سوراخ اصلی باید عضو فهرست باشد — تناقض یعنی خطای سند
                    _err(errors, f'{where}.{side_key}.holes',
                         'سوراخ اصلی سر اتصال باید در فهرست سوراخ‌ها باشد')
                    side_holes = [hk] + side_holes
            side['holes'] = side_holes
            setattr(joint, side_key, side)
        if (isinstance(joint.a.get('part'), str)
                and joint.a.get('part') == joint.b.get('part')
                and joint.a.get('inst') == joint.b.get('inst')):
            # v2: دو نمونهٔ متفاوتِ یک قطعه می‌توانند به هم وصل شوند؛
            # «نمونه به خودش» (همان قطعهٔ تک‌نمونه یا همان inst) بی‌معناست
            _err(errors, where, 'اتصال نمونه به خودش بی‌معناست')
        coord_raw = c.get('coord') if isinstance(c.get('coord'), dict) else {}
        expr = _num_or_expr(coord_raw.get('expr'), f'{where}.coord.expr', errors)
        if expr is not None:
            _check_names(expr, param_names, f'{where}.coord.expr', errors)
            joint.coord = {'expr': expr}
        axis = c.get('axis')
        if axis:
            if axis not in AXES:
                _err(errors, f'{where}.axis', 'محور باید x یا y یا z باشد')
            else:
                joint.axis = axis
        joint.desc = c.get('desc') if isinstance(c.get('desc'), str) else ''
        joint.status = c.get('status', 'proposed')
        if joint.status not in STATUSES:
            _err(errors, f'{where}.status', 'وضعیت فقط proposed یا approved است')
            joint.status = 'proposed'
        joint.origin = c.get('origin', 'auto')
        if joint.origin not in ORIGINS:
            _err(errors, f'{where}.origin', 'مبدأ فقط auto یا manual است')
            joint.origin = 'auto'
        joint.confidence = c.get('confidence', 'med')
        if joint.confidence not in CONFIDENCES:
            _err(errors, f'{where}.confidence', 'اطمینان فقط high یا med یا low است')
            joint.confidence = 'med'
        out.append(joint)
    return out


# ── قیود ─────────────────────────────────────────────────────────────
def _parse_constraints(raw, parts, param_names, errors):
    if raw is None:
        raw = []
    if not isinstance(raw, list):
        _err(errors, 'constraints', 'قیود باید آرایه باشند')
        return []
    pids = {q.id for q in parts}
    by_pid = {q.id: q for q in parts}
    iids = {it.id: q.id for q in parts for it in q.instances}

    def part_ref(v, where, errors, allow_body=False):
        """مرجع قطعه یا نمونه (یا صفحهٔ بدنه برای above/below) — v2.

        مقدار می‌تواند شناسهٔ قطعه (تک‌نمونه) یا شناسهٔ نمونهٔ صریح باشد؛
        قطعهٔ چندنمونه بدون تعیین نمونه در قید خطاست (ابهام)."""
        if isinstance(v, str) and v in iids:
            return v
        if isinstance(v, str) and v in pids:
            q = by_pid[v]
            if q.instances or (isinstance(q.qty, int) and q.qty != 1):
                _err(errors, where,
                     f'قطعهٔ «{v}» چند نمونه دارد؛ در قید به شناسهٔ نمونهٔ '
                     'مشخص اشاره کنید')
            return v
        if allow_body and v in ('floor', 'ceiling'):
            return v
        _err(errors, where, 'قطعه/نمونهٔ ناشناخته')

    out = []
    for j, c in enumerate(raw):
        where = f'constraints[{j}]'
        if not isinstance(c, dict):
            _err(errors, where, 'قید باید آبجکت باشد')
            continue
        kind = c.get('kind')
        if kind not in CONSTRAINT_KINDS:
            _err(errors, f'{where}.kind', 'نوع قید شناخته نمی‌شود')
            continue
        # ── قید محرک (driving): هندسه را جابه‌جا می‌کند، نه فقط اعتبارسنجی ──
        # پیش‌فرض غایب/false = فقط اعتبارسنج (رفتار اسناد v1 عیناً).
        driving = c.get('driving', False)
        drive_side = c.get('drive')
        if driving not in (True, False):
            _err(errors, f'{where}.driving', 'driving باید true/false باشد')
            driving = False
        if drive_side is not None and drive_side not in ('a', 'b'):
            _err(errors, f'{where}.drive', 'drive باید a یا b باشد')
            drive_side = None
        if driving:
            if kind in ('equal', 'between'):
                _err(errors, f'{where}.driving',
                     'این قید کم‌تعیین است (یک معادله، چند مجهول) و نمی‌تواند '
                     'محرک باشد؛ فقط پس از حل اعتبارسنجی می‌شود')
                driving = False
            elif kind in ('flush', 'symmetry') and drive_side is None:
                _err(errors, f'{where}.drive',
                     'قید محرک باید بگوید کدام طرف جابه‌جا می‌شود (a یا b)')
                driving = False
            elif kind == 'equal_spacing':
                of_ = c.get('of')
                if not isinstance(of_, list) or len(of_) < 3:
                    _err(errors, f'{where}.driving',
                         'قید محرکِ فاصلهٔ مساوی دست‌کم سه نمونه می‌خواهد '
                         '(دو لنگر بیرونی + دست‌کم یک نمونهٔ آزاد)')
                    driving = False
        data = {}
        if kind == 'flush':
            for f in ('a', 'b'):
                ref = c.get(f)
                if not isinstance(ref, str) or '.' not in ref:
                    _err(errors, f'{where}.{f}',
                         'مرجع باید «قطعه.صورت» یا «body.صفحه» باشد')
                    continue
                head, tail = ref.split('.', 1)
                if head == 'body':
                    if tail not in BODY_PLANES:
                        _err(errors, f'{where}.{f}', 'صفحهٔ بدنه ناشناخته')
                    data[f] = ref
                elif head in iids:
                    if tail not in FACES:
                        _err(errors, f'{where}.{f}', 'صورت باید ۱ تا ۶ باشد')
                    data[f] = ref
                elif head in pids:
                    if tail not in FACES:
                        _err(errors, f'{where}.{f}', 'صورت باید ۱ تا ۶ باشد')
                    part_ref(head, f'{where}.{f}', errors)
                    data[f] = ref
                else:
                    _err(errors, f'{where}.{f}', 'قطعهٔ ناشناخته')
        elif kind in ('edge_dist', 'floor_dist', 'top_dist'):
            pid = part_ref(c.get('part'), f'{where}.part', errors)
            if kind == 'floor_dist':
                edge = 'floor'
            elif kind == 'top_dist':
                edge = 'ceiling'
            else:
                edge = c.get('edge')
            if edge not in BODY_PLANES:
                _err(errors, f'{where}.edge', 'لبه باید یکی از صفحه‌های بدنه باشد')
            data['part'] = pid
            data['edge'] = edge
            dist = _num_or_expr(c.get('dist'), f'{where}.dist', errors)
            if dist is not None:
                _check_names(dist, param_names, f'{where}.dist', errors)
                data['dist'] = dist
        elif kind == 'equal':
            items = c.get('of')
            if not isinstance(items, list) or len(items) < 2:
                _err(errors, f'{where}.of', 'تساوی دست‌کم دو مورد می‌خواهد')
            else:
                for item in items:
                    if not isinstance(item, str):
                        _err(errors, f'{where}.of', 'عضو تساوی باید رشته باشد')
                data['of'] = items
        elif kind == 'equal_spacing':
            # فاصله‌گذاری مساوی (§۸): مرکز نمونه‌های نام‌برده روی یک محور
            # باید فاصله‌های مساوی داشته باشد — اعتبارسنج پس از حل.
            items = c.get('of')
            if (not isinstance(items, list) or len(items) < 3):
                _err(errors, f'{where}.of',
                     'فاصله‌گذاری مساوی دست‌کم سه مورد می‌خواهد')
            else:
                for item in items:
                    part_ref(item, f'{where}.of', errors)
                axis = c.get('axis')
                if axis not in AXES:
                    _err(errors, f'{where}.axis', 'محور باید x یا y یا z باشد')
                else:
                    data = {'of': items, 'axis': axis}
        elif kind == 'between':
            pid = part_ref(c.get('part'), f'{where}.part', errors)
            above = c.get('above')
            below = c.get('below')
            part_ref(above, f'{where}.above', errors, allow_body=True)
            part_ref(below, f'{where}.below', errors, allow_body=True)
            data = {'part': pid, 'above': above, 'below': below}
        elif kind == 'symmetry':
            of = c.get('of')
            if (not isinstance(of, list) or len(of) != 2
                    or any(not isinstance(o, str) for o in of)):
                _err(errors, f'{where}.of', 'تقارن دقیقاً دو قطعه می‌خواهد')
            else:
                for o in of:
                    part_ref(o, f'{where}.of', errors)
                axis = c.get('axis')
                if axis not in AXES:
                    _err(errors, f'{where}.axis', 'محور باید x یا y یا z باشد')
                about = _num_or_expr(c.get('about'), f'{where}.about', errors)
                if about is not None:
                    _check_names(about, param_names, f'{where}.about', errors)
                data = {'of': of, 'axis': axis, 'about': about}
        if driving:
            data['driving'] = True
            if drive_side is not None:
                data['drive'] = drive_side
        out.append(Constraint(kind=kind, data=data))
    return out


# ── ارجاع‌های متقاطع (بعد از پارس همهٔ بخش‌ها) ────────────────────────
class _RuleView:
    """نمایش dict قاعدهٔ نمونه با صفات k/rule/ref — برای بررسی مشترک."""

    def __init__(self, k, r):
        self.k = k
        self.rule = r.get('rule', 'fixed')
        self.ref = r.get('ref') if isinstance(r.get('ref'), dict) else {}


def _cross_check(parts, joints, errors):
    joint_ids = {j.id for j in joints}
    parts_of = {j.id: {j.a.get('part'), j.b.get('part')} for j in joints}
    by_id = {p.id: p for p in parts}

    def check_hole_rule(q, h, iid=''):
        """برای سوراخ‌های مشترک و overrideهای نمونه — ref.joint/part_ref."""
        where = (f'parts[{q.id}].holes[{h.k}].ref' if not iid else
                 f'parts[{q.id}].instances[{iid}].hole_rules[{h.k}].ref')
        if h.rule == 'joint':
            jid = h.ref.get('joint')
            if jid not in joint_ids:
                _err(errors, f'{where}.joint',
                     f'اتصال «{jid}» تعریف نشده است')
            elif q.id not in parts_of.get(jid, set()):
                _err(errors, f'{where}.joint',
                     'این سوراخ به قطعه‌ای وصل نیست که در اتصال باشد')
        elif h.rule == 'part_ref':
            pid = h.ref.get('part')
            known = {p.id for p in parts}
            if pid not in known:
                _err(errors, f'{where}.part',
                     f'قطعهٔ «{pid}» تعریف نشده است')
            elif pid == q.id and not (iid and h.ref.get('inst')
                                      and h.ref.get('inst') != iid):
                # ارجاع به قطعهٔ خودش مبهم است مگر نمونهٔ دیگری از همان قطعه
                _err(errors, f'{where}.part', 'سوراخ به قطعهٔ خودش ارجاع کرده')
            else:
                ref = by_id[pid]
                inst = h.ref.get('inst')
                if ref.instances:
                    if not isinstance(inst, str) \
                            or inst not in {it.id for it in ref.instances}:
                        _err(errors, f'{where}.inst',
                             f'قطعهٔ «{pid}» چند نمونهٔ صریح دارد؛ '
                             'نمونهٔ مرجع (inst) الزامی است')
                elif isinstance(ref.qty, int) and ref.qty != 1:
                    if not isinstance(inst, str) \
                            or not re.match(
                                rf'^{re.escape(pid)}(#\d+)?$', inst or '') \
                            or inst == pid:
                        _err(errors, f'{where}.inst',
                             f'قطعهٔ «{pid}» چند نمونه دارد (qty={ref.qty})؛ '
                             f'نمونهٔ مرجع را مشخص کنید (مثل {pid}#2)')

    for q in parts:
        for h in q.holes:
            check_hole_rule(q, h)
        # قواعد بازنویسی‌شده روی نمونه‌ها (v2)
        for it in q.instances:
            rules = it.hole_rules
            for k, r in rules.items():
                # هول ساختگی برای بررسی مشترک قواعد — ref از قاعدهٔ نمونه
                check_hole_rule(q, _RuleView(k, r), iid=it.id)
            for h in it.extra_holes:
                check_hole_rule(q, h, iid=it.id)
        # لنگر نمونه‌ها (v2): لنگر joint باید روی اتصالی بنشیند که قطعه در آن است
        for it in q.instances:
            jt = it.anchor.get('joint') if isinstance(it.anchor, dict) else None
            if it.anchor.get('kind') == 'joint':
                jid = (jt or {}).get('id')
                if jid not in joint_ids:
                    _err(errors,
                         f'parts[{q.id}].instances[{it.id}].anchor.joint.id',
                         f'اتصال «{jid}» تعریف نشده است')
                elif q.id not in parts_of.get(jid, set()):
                    _err(errors,
                         f'parts[{q.id}].instances[{it.id}].anchor.joint.id',
                         'قطعه باید یکی از دو سر همان اتصال باشد')
        jt = q.anchor.get('joint') if isinstance(q.anchor, dict) else None
        if q.anchor.get('kind') == 'joint':
            jid = (jt or {}).get('id')
            if jid not in joint_ids:
                _err(errors, f'parts[{q.id}].anchor.joint.id',
                     f'اتصال «{jid}» تعریف نشده است')
            elif q.id not in parts_of.get(jid, set()):
                _err(errors, f'parts[{q.id}].anchor.joint.id',
                     'قطعه باید یکی از دو سر همان اتصال باشد')


# ── نقطهٔ ورود ────────────────────────────────────────────────────────
def validate_blueprint(doc):
    """اعتبارسنجی کامل → (Blueprint، فهرست خطاها). خطای صفر = سند سالم.

    اسناد v1 (بدون instances[]) و v2 (با نمونه‌های صریح) هر دو پذیرفته
    می‌شوند؛ خروجی همیشه ساختار نرمال v2 است."""
    errors = []
    if not isinstance(doc, dict):
        return (Blueprint(),
                [{'where': '', 'message': 'نقشه باید آبجکت JSON باشد'}])
    version = doc.get('schema_version', SCHEMA_VERSION)
    if version not in (1, 2):
        _err(errors, 'schema_version', 'نسخهٔ اسکیما باید ۱ یا ۲ باشد')
    params, param_names = _parse_params(doc.get('params'), errors)
    seen_iids = {p.get('id') for p in (doc.get('parts') or [])
                 if isinstance(p, dict) and isinstance(p.get('id'), str)}
    parts = _parse_parts(doc.get('parts'), param_names, errors, seen_iids)
    joints = _parse_joints(doc.get('joints'), parts, param_names, errors)
    constraints = _parse_constraints(doc.get('constraints'), parts,
                                     param_names, errors)
    _cross_check(parts, joints, errors)
    meta = doc.get('meta') if isinstance(doc.get('meta'), dict) else {}
    return Blueprint(schema_version=version if version in (1, 2)
                     else SCHEMA_VERSION, params=params,
                     parts=parts, joints=joints, constraints=constraints,
                     meta=meta), errors
