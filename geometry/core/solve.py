# -*- coding: utf-8 -*-
"""حل‌کنندهٔ قطعی نقشه: پارامترها → اندازه‌ها → مکان قطعه‌ها → سوراخ‌ها →
اتصال‌ها → اعتبارسنجی (سند معماری §۶-۵ و §۷).

solve(نقشه، پارامترهای داده‌شده) یک تابع خالص است:
- هیچ عدد تصادفی و هیچ وابستگی به ترتیب دیکشنری‌ها ندارد؛
- همان ورودی همیشه همان خروجی را می‌دهد (تست تعیّن)؛
- هیچ صفحه‌ای حق ندارد به‌جای این تابع هندسه «حدس» بزند.

سازوکار حفظ اتصال (§۷-۱ — قلب موتور): هر اتصال یک عبارت مختصات مشترک
(coord) دارد؛ پایهٔ قطعهٔ b با rule=joint و جای قطعهٔ a با anchor=joint
هر دو از همین عبارت مشتق می‌شوند؛ چک فاصله پس از حل فقط اطمینان‌بخش است.

واحد همه‌جا میلی‌متر؛ i از صفر (قرارداد model3d_recipes).
"""

from __future__ import annotations

from dataclasses import dataclass

from .blueprint import Blueprint, Hole, Part
from .expr import ExprError, eval_count, eval_expr
from .fa import fa_num
from .frame import Frame, box_size, hole_world, point_line_dist, PASS_TOL_MM

# پنجرهٔ جفت‌شدن کانال/سر در تشخیص آرشیو (drill_archive: d ≤ 12) — سوراخ
# سرِ اتصال (مثل سرِ پهن پیچ الیت) باید در همین پنجره از محور کانال
# بماند؛ خروج از آن یعنی اتصال واقعاً از هم open است (r84 — ایراد ۳).
_SIDE_TOL_MM = 12.0
from .schema import MAX_QTY, validate_blueprint
from .validate import validate_solved

AXIS_IDX = {'x': 0, 'y': 1, 'z': 2}
BODY_OF_AXIS = {'x': 'w', 'y': 'h', 'z': 'd'}

# جهت‌گیری پیش‌فرض لنگر side — همان فریم‌های کارگاهی دایان۳۲:
# u به بالا، v از جلو (v=0 → z=D)، n6 به داخل کابینت
_SIDE_ORIENT = {
    'left': {'u': [0.0, 1.0, 0.0], 'v': [0.0, 0.0, -1.0], 'n6': [1.0, 0.0, 0.0]},
    'right': {'u': [0.0, 1.0, 0.0], 'v': [0.0, 0.0, -1.0], 'n6': [-1.0, 0.0, 0.0]},
}
_LOOSE_ORIENT = {'u': [1.0, 0.0, 0.0], 'v': [0.0, 1.0, 0.0], 'n6': [0.0, 0.0, 1.0]}


@dataclass
class SolvedHole:
    """سوراخ با مختصات محلیِ حل‌شده — ورودی hole_world."""
    kind: str
    face: str
    x: float
    y: float
    dia: object = None
    depth: object = None
    z: object = None
    width: object = None
    end_x: object = None
    end_y: object = None
    tag: str = ''
    through: object = None        # عبوری/کور (None = از عمق استنباط می‌شود)
    src: str = ''


def _ev(expr, names, where, errors):
    """ارزیابی عدد/عبارت؛ خطا → None + ثبت."""
    try:
        return float(eval_expr(expr, names))
    except ExprError as e:
        errors.append({'where': where, 'message': str(e)})
        return None


def _fail(errors, warnings=None):
    return {'ok': False, 'units': 'mm', 'params': {}, 'bounds': {},
            'instances': [], 'joints': [], 'errors': errors,
            'warnings': warnings or []}


def _resolve_params(bp: Blueprint, given, errors, warnings):
    """پارامترها به‌ترتیب تعریف حل می‌شوند (DAG تضمینی؛ ارجاع فقط به قبلی‌ها).
    مقدار ورودی (مثلاً انتخاب مشتری) جای expr می‌نشیند و به بازهٔ مجاز
    محدود می‌شود — کمینه/بیشینه خودشان می‌توانند عبارت باشند."""
    values = {}
    given = dict(given or {}) if isinstance(given, dict) else {}
    for p in bp.params:
        where = f'params[{p.key}]'
        names = dict(values)
        mn = _ev(p.min, names, f'{where}.min', errors)
        mx = _ev(p.max, names, f'{where}.max', errors)
        if mn is None or mx is None or not mx > mn:
            if mn is not None and mx is not None:
                errors.append({'where': f'{where}.max',
                               'message': 'بیشینه باید از کمینه بزرگ‌تر باشد'})
            continue
        if p.key in given:
            raw = given.pop(p.key)
            # ورودی‌های وب (QueryDict) مقدار‌ها را لیست می‌دهند — عنصر نخست
            if isinstance(raw, (list, tuple)):
                raw = raw[0] if raw else None
            try:
                v = float(raw)
            except (TypeError, ValueError):
                errors.append({'where': where,
                               'message': f'مقدار پارامتر «{p.key}» عدد نیست'})
                continue
        else:
            v = _ev(p.expr, names, f'{where}.expr', errors)
            if v is None:
                continue
        values[p.key] = min(mx, max(mn, v))
    for key in sorted(given):
        warnings.append(f'پارامتر «{key}» در نقشه تعریف نشده؛ نادیده گرفته شد')
    return values


def _bounds_of(bp: Blueprint, values):
    """ابعاد بدنه از پارامترهای body (یا کلیدهای W/H/D)؛ نبود = None."""
    out = {'w': None, 'h': None, 'd': None}
    for p in bp.params:
        if p.body and p.body.lower() in out and p.key in values:
            out[p.body.lower()] = values[p.key]
    for key in ('W', 'H', 'D'):
        if out[key.lower()] is None and key in values:
            out[key.lower()] = values[key]
    return out


def _joint_values(bp: Blueprint, values, errors):
    """مقدار مختصات مشترک هر اتصال — عبارت در حوزهٔ پارامترها."""
    out = {}
    for j in bp.joints:
        expr = j.coord.get('expr', 0) if isinstance(j.coord, dict) else 0
        v = _ev(expr, values, f'joints[{j.id}].coord.expr', errors)
        if v is not None:
            out[j.id] = v
    return out


def _orient_of(part: Part, errors):
    if part.orient is not None:
        return part.orient
    if part.anchor.get('kind') == 'side' and part.anchor.get('side') in _SIDE_ORIENT:
        return _SIDE_ORIENT[part.anchor['side']]
    if part.anchor.get('kind') == 'loose':
        return _LOOSE_ORIENT
    errors.append({'where': f'parts[{part.id}].anchor.orient',
                   'message': 'جهت‌گیری قطعه معلوم نیست'})
    return None


def _single_instance(instances_by_part, pid, where, errors):
    """نمونهٔ یکتای یک قطعه؛ چندنمونه/ناموجود برای مرجعِ بدون inst خطاست."""
    lst = instances_by_part.get(pid) or []
    if len(lst) != 1:
        need = 'نمونهٔ مشخص (inst) را مشخص کنید' if len(lst) > 1 \
            else 'قطعه در این اندازه نمونه‌ای ندارد'
        errors.append({'where': where,
                       'message': f'قطعهٔ «{pid}» {len(lst)} نمونه دارد؛ '
                                  f'مرجع بدون inst فقط به قطعهٔ تک‌نمونه '
                                  f'می‌چسبد — {need}'})
        return None
    return lst[0]


def _resolve_instance(instances_by_part, inst_by_id, part_id, inst_id,
                      where, errors):
    """نمونهٔ هدف یک ارجاع (joints[].inst / ref.inst — v2).

    - inst خالی → نمونهٔ یکتای قطعه (v1)؛ چندنمونه = خطا.
    - inst = شناسهٔ نمونهٔ صریح → همان نمونه (باید متعلق به قطعهٔ مرجع باشد).
    - inst = «pid#k» روی قطعهٔ v1 → نمونهٔ kامِ مشتق‌شده از qty.
    """
    if not inst_id:
        return _single_instance(instances_by_part, part_id, where, errors)
    inst = inst_by_id.get(inst_id)
    if inst is None:
        errors.append({'where': where,
                       'message': f'نمونهٔ «{inst_id}» در این اندازه وجود '
                                  'ندارد (بازگشت تعداد یا تغییر نمونه‌ها؟)'})
        return None
    if inst['part'] != part_id:
        errors.append({'where': where,
                       'message': f'نمونهٔ «{inst_id}» متعلق به قطعهٔ '
                                  f'«{inst["part"]}» است نه «{part_id}»'})
        return None
    return inst


def _place(part, idx_i, n, L, Wd, T, size, orient, values, bounds,
           joint_vals, loose_cursor, errors, anchor=None):
    """مرکز قطعه در جهان — اولویت: pos > joint > side > مرکز بدنه (§۶-۳).

    v2: anchor = لنگر نمونه (برای قطعه‌های دارای instances[])؛ خالی =
    لنگر خود قطعه (v1)."""
    a = anchor if anchor is not None else part.anchor
    kind = a.get('kind')
    ns = {**values, 'i': float(idx_i), 'n': float(n), 'L': L, 'Wd': Wd, 'T': T}
    if kind == 'loose':
        d = bounds['d'] if bounds['d'] is not None else size[2]
        pos = [loose_cursor['x'] + size[0] / 2, size[1] / 2, d]
        loose_cursor['x'] += size[0] + 40.0
        return pos, 'loose'
    center = [None, None, None]
    if kind == 'side':
        if bounds['w'] is None:
            errors.append({'where': f'parts[{part.id}].anchor',
                           'message': 'پارامتر بدنهٔ W تعریف نشده؛ side بدون آن حل نمی‌شود'})
        else:
            center[0] = size[0] / 2 if a.get('side') == 'left' \
                else bounds['w'] - size[0] / 2
    if kind == 'joint':
        jid = (a.get('joint') or {}).get('id')
        axis = (a.get('joint') or {}).get('axis')
        if jid not in joint_vals or axis not in AXIS_IDX:
            errors.append({'where': f'parts[{part.id}].anchor.joint',
                           'message': f'اتصال «{jid}» یا محور آن معتبر نیست'})
        else:
            center[AXIS_IDX[axis]] = joint_vals[jid]
    for ax, expr in (a.get('pos') or {}).items():
        if ax in AXIS_IDX:
            v = _ev(expr, ns, f'parts[{part.id}].anchor.pos.{ax}', errors)
            if v is not None:
                center[AXIS_IDX[ax]] = v
    for i, ax in enumerate(('x', 'y', 'z')):
        if center[i] is None:
            b = bounds[BODY_OF_AXIS[ax]]
            if b is None:
                errors.append({'where': f'parts[{part.id}].anchor.pos.{ax}',
                               'message': f'محور {ax} مقدار ندارد و پارامتر بدنهٔ '
                                          f'{ax.upper()} هم تعریف نشده است'})
            else:
                center[i] = b / 2
    if any(c is None for c in center):
        return None, kind
    return center, kind


def _ev_opt(v, ns, where, errors):
    """فیلد اختیاری سوراخ: None بماند یا عدد/عبارت → float."""
    if v is None or isinstance(v, float):
        return v
    return _ev(v, ns, where, errors)


def _solve_holes(part, hole_defs, inst_id, i, n, L, Wd, T, frame, values,
                 joint_vals, instances_by_part, inst_by_id, errors):
    """مختصات محلی هر سوراخ طبق وضعیتش (§۷-۲) + تبدیل به جهان.

    hole_defs = تعاریف مؤثر همین نمونه: سوراخ‌های مشترک قطعه (با
    بازنویسی rule/ref از hole_rules نمونه) + سوراخ‌های اختصاصی نمونه.
    مختصات محلی مبناست؛ جهان فقط محاسبه می‌شود (هرگز جایگزین ذخیره نه)."""
    ns = {**values, 'i': float(i), 'n': float(n), 'L': L, 'Wd': Wd, 'T': T}
    out = []
    for h, level in hole_defs:
        # مکان خطا: سوراخ مشترک / بازنویسی قاعده روی نمونه / سوراخ اختصاصی
        if level == 'spec':
            where = f'parts[{part.id}].holes[{h.k}]'
        elif level == 'rule':
            where = (f'parts[{part.id}].instances[{inst_id}]'
                    f'.hole_rules[{h.k}]')
        else:
            where = (f'parts[{part.id}].instances[{inst_id}]'
                     f'.extra_holes[{h.k}]')
        x = y = None
        if h.rule == 'fixed':
            x, y = float(h.x), float(h.y)
        elif h.rule == 'param':
            x = _ev(h.x, ns, f'{where}.x', errors)
            y = _ev(h.y, ns, f'{where}.y', errors)
        elif h.rule == 'edge':
            dist = _ev(h.ref.get('dist'), ns, f'{where}.ref.dist', errors)
            if dist is not None:
                edge = str(h.ref.get('edge'))
                if edge == '4':
                    x = dist
                elif edge == '3':
                    x = L - dist
                elif edge == '2':
                    y = dist
                else:                      # '1' — ته v
                    y = Wd - dist
                if x is None:
                    x = _ev(h.x, ns, f'{where}.x', errors)
                if y is None:
                    y = _ev(h.y, ns, f'{where}.y', errors)
        else:                              # joint / part_ref — هدف جهانی → وارونه
            if h.rule == 'joint':
                target = joint_vals.get(h.ref.get('joint'))
            else:
                ref = _resolve_instance(
                    instances_by_part, inst_by_id, h.ref.get('part'),
                    h.ref.get('inst'), f'{where}.ref.part', errors)
                if ref is not None:
                    fr = ref['frame']
                    axi = AXIS_IDX[h.ref.get('axis')]
                    prop = h.ref.get('prop')
                    base = fr.pos[axi]
                    if prop == 'lo':
                        base -= fr.size[axi] / 2
                    elif prop == 'hi':
                        base += fr.size[axi] / 2
                    target = base
                else:
                    target = None
            if target is not None:
                off = h.ref.get('off')
                if off is not None:
                    off = _ev(off, ns, f'{where}.ref.off', errors)
                    target = target + (off or 0.0)
            if target is None:
                continue
            axi = AXIS_IDX[h.ref.get('axis')]
            u_on = abs(frame.u_hat[axi])
            v_on = abs(frame.v_hat[axi])
            if u_on > 0.5:
                x = frame.L / 2 + (target - frame.pos[axi]) / frame.u_hat[axi]
                y = _ev(h.y, ns, f'{where}.y', errors)
            elif v_on > 0.5:
                y = frame.Wd / 2 + (target - frame.pos[axi]) / frame.v_hat[axi]
                x = _ev(h.x, ns, f'{where}.x', errors)
            else:
                errors.append({'where': where,
                               'message': 'محور مرجع به ضخامت قطعه می‌افتد؛ '
                                          'سوراخ در این جهت جابه‌جا نمی‌شود'})
                continue
        if x is None or y is None:
            continue
        sh = SolvedHole(
            kind=h.kind, face=str(h.face), x=x, y=y,
            dia=_ev_opt(h.dia, ns, f'{where}.dia', errors),
            depth=_ev_opt(h.depth, ns, f'{where}.depth', errors),
            z=_ev_opt(h.z, ns, f'{where}.z', errors),
            width=_ev_opt(h.width, ns, f'{where}.width', errors),
            end_x=_ev_opt(h.end_x, ns, f'{where}.end_x', errors),
            end_y=_ev_opt(h.end_y, ns, f'{where}.end_y', errors),
            tag=h.tag or (h.ref.get('joint') if h.rule == 'joint' else ''),
            through=h.through,
            src=h.src,
        )
        w = hole_world(frame, sh)
        w['k'] = h.k
        w['rule'] = h.rule
        w['through'] = h.through
        w['src'] = h.src
        out.append(w)
    return out


def _solve_joints(bp: Blueprint, instances_by_part, inst_by_id, errors):
    """فاصلهٔ جفت‌شدن هر اتصال: ورود پایه تا خط محور کانال (§۷-۱).

    v2 (اصلاح حیاتی ۱): هر سر اتصال به «نمونهٔ مشخص» می‌چسبد —
    joints[].a/b.inst؛ قطعهٔ چندنمونه دیگر اتصال‌پذیری‌اش مسدود نیست.

    r84 (ایراد ۳ بازبینی): همهٔ سوراخ‌های سرِ کانال (فهرست holes کنار
    hole اصلی) باید روی محور کانال باشند — جابه‌جایی/حذف سرِ پیچ هم
    اتصال را می‌شکند، نه فقط سوراخ اصلی. خروجی فقط اندازه‌گیری است؛
    داوری (تأییدشده=خطا / پیشنهاد=هشدار) در validate."""
    out = []
    for j in bp.joints:
        where = f'joints[{j.id}]'
        ia = _resolve_instance(instances_by_part, inst_by_id,
                               j.a.get('part'), j.a.get('inst'),
                               f'{where}.a.part', errors)
        ib = _resolve_instance(instances_by_part, inst_by_id,
                               j.b.get('part'), j.b.get('inst'),
                               f'{where}.b.part', errors)
        if ia is None or ib is None:
            continue
        ha = next((h for h in ia['holes'] if h.get('k') == j.a.get('hole')), None)
        hb = next((h for h in ib['holes'] if h.get('k') == j.b.get('hole')), None)
        if ha is None or hb is None:
            errors.append({'where': where,
                           'message': 'سوراخ ارجاع‌شده در نمونهٔ حل‌شده نیست'})
            continue
        # سوراخ‌های دیگرِ سمت کانال (مثل سرِ پیچ) — همه باید روی محور باشند
        side_a_holes, side_b_holes = [], []
        miss_side_a = []
        for k in j.a.get('holes') or [j.a.get('hole')]:
            h2 = next((h for h in ia['holes'] if h.get('k') == k), None)
            if h2 is None:
                miss_side_a.append(k)
            elif k != j.a.get('hole'):
                side_a_holes.append(h2)
        for k in j.b.get('holes') or [j.b.get('hole')]:
            h2 = next((h for h in ib['holes'] if h.get('k') == k), None)
            if h2 is not None and k != j.b.get('hole'):
                side_b_holes.append(h2)
        if miss_side_a:
            errors.append({'where': where,
                           'message': 'سوراخ‌های سر اتصال ({}) در نمونهٔ '
                                      'حل‌شده نیست'.format(
                                          '، '.join(miss_side_a))})
            continue
        dist = None
        side_ok = True
        if j.kind == 'confirmat':
            dist = round(point_line_dist(hb['world'], ha['world'], ha['dir']), 2)
            # سوراخ‌های دیگرِ سر کانال (مثل سرِ پیچ) باید در پنجرهٔ جفت‌شدنِ
            # آرشیو (۱۲میلی از محور) بمانند — آستانهٔ پایه سخت‌گیرانه‌تر است
            # چون ورود فیزیکی پیچ است؛ سرِ پهن‌تر تلورانس خودش را دارد.
            # خروج از پنجره = اتصال شکسته و dist همان انحراف است.
            for h2 in side_a_holes:
                d2 = round(point_line_dist(h2['world'], ha['world'], ha['dir']), 2)
                if d2 > _SIDE_TOL_MM:
                    side_ok = False
                    dist = max(dist or 0.0, d2)
        out.append({
            'id': j.id, 'kind': j.kind,
            'desc': j.desc or f'{ia["name"]} ↔ {ib["name"]}',
            'status': j.status, 'origin': j.origin, 'confidence': j.confidence,
            'a': {'part': j.a.get('part'), 'inst': ia['id'], 'name': ia['name'],
                  'hole': j.a.get('hole'),
                  'holes': j.a.get('holes') or [j.a.get('hole')],
                  'world': ha['world'], 'dir': ha['dir']},
            'b': {'part': j.b.get('part'), 'inst': ib['id'], 'name': ib['name'],
                  'hole': j.b.get('hole'),
                  'holes': j.b.get('holes') or [j.b.get('hole')],
                  'world': hb['world'], 'dir': hb['dir']},
            'dist_mm': dist,
            'ok': (True if dist is None else dist <= PASS_TOL_MM) and side_ok,
        })
    return out


def solve(doc, given=None) -> dict:
    """حل کامل نقشه در یک اندازه — تابع خالص و قطعی.

    doc: دیکشنری نقشه (اول اعتبارسنجی می‌شود) یا Blueprint از پیش معتبر.
    given: مقادیر پارامتر (مثلاً {"H": 2200}) — جای expr می‌نشیند و clamp می‌شود.

    v2: قطعه‌های دارای instances[] نمونه‌های صریح خودشان را می‌گیرند
    (لنگر/جهت‌گیری/قواعد سوراخ هر نمونه مستقل)؛ بقیه مثل v1 از qty
    مشتق می‌شوند. ابعاد (size) مالِ قطعهٔ پایه است و عبارت‌های آن
    می‌توانند از i/n نمونه استفاده کنند.
    """
    if isinstance(doc, Blueprint):
        bp, errors = doc, []
    else:
        bp, errors = validate_blueprint(doc)
    if errors:
        return _fail(errors)
    warnings = []
    values = _resolve_params(bp, given, errors, warnings)
    if errors:
        return _fail(errors, warnings)
    bounds = _bounds_of(bp, values)
    joint_vals = _joint_values(bp, values, errors)
    if errors:
        return _fail(errors, warnings)

    instances = []
    instances_by_part = {}
    inst_by_id = {}
    hole_defs_of = {}          # id نمونه → [(Hole, سطح), …]
    loose_cursor = {'x': (bounds['w'] or 0.0) + 40.0}
    for part in bp.parts:
        where = f'parts[{part.id}]'
        if part.instances:
            # ── v2: نمونه‌های صریح — هر نمونه لنگر و جهت‌گیری خودش را دارد
            n = len(part.instances)
            specs = list(enumerate(part.instances))
        else:
            # ── v1: نمونه‌ها از qty مشتق می‌شوند (رفتار قبلی عیناً)
            try:
                n = eval_count(part.qty, values, cap=MAX_QTY) \
                    if isinstance(part.qty, str) else int(part.qty)
            except ExprError as e:
                errors.append({'where': f'{where}.qty', 'message': str(e)})
                continue
            if n <= 0:
                warnings.append(
                    f'قطعهٔ «{part.id}» تعداد صفر دارد؛ در این اندازه نیست')
                continue
            specs = [(i, None) for i in range(n)]
        for i, inst_spec in specs:
            ns = {**values, 'i': float(i), 'n': float(n)}
            L = _ev(part.size.get('L'), ns, f'{where}.size.L', errors)
            Wd = _ev(part.size.get('Wd'), ns, f'{where}.size.Wd', errors)
            T = _ev(part.size.get('T'), ns, f'{where}.size.T', errors)
            if None in (L, Wd, T) or L <= 0 or Wd <= 0 or T <= 0:
                errors.append({'where': where,
                               'message': 'ابعاد قطعه حل نشد یا نامثبت است'})
                continue
            if inst_spec is not None:
                anchor = inst_spec.anchor
                orient = inst_spec.orient
                if orient is None:
                    if anchor.get('kind') == 'side' and anchor.get('side') \
                            in _SIDE_ORIENT:
                        orient = _SIDE_ORIENT[anchor['side']]
                    elif anchor.get('kind') == 'loose':
                        orient = _LOOSE_ORIENT
                    else:
                        errors.append({'where': f'{where}.instances'
                                           f'[{inst_spec.id}].orient',
                                       'message': 'جهت‌گیری نمونه معلوم نیست'})
                        continue
            else:
                orient = _orient_of(part, errors)
                anchor = part.anchor
            if orient is None:
                continue
            size = box_size(orient['u'], L, orient['v'], Wd, orient['n6'], T)
            pos, kind = _place(part, i, n, L, Wd, T, size, orient, values,
                               bounds, joint_vals, loose_cursor, errors,
                               anchor=anchor)
            if pos is None:
                continue
            if inst_spec is not None:
                inst_id = inst_spec.id
                status = inst_spec.status or part.status
                origin = inst_spec.origin
                # تعاریف مؤثر سوراخ‌ها: مشترک (با بازنویسی قاعده/مختصات) + اختصاصی
                defs = []
                for h in part.holes:
                    r = inst_spec.hole_rules.get(h.k)
                    if r:
                        hh = Hole(
                            k=h.k, kind=h.kind, face=h.face,
                            x=r.get('x', h.x), y=r.get('y', h.y),
                            dia=h.dia, depth=h.depth, z=h.z, width=h.width,
                            end_x=h.end_x, end_y=h.end_y,
                            rule=r.get('rule', h.rule),
                            ref=r.get('ref') if isinstance(r.get('ref'), dict)
                            else dict(h.ref),
                            tag=r.get('tag', h.tag),
                            status=r.get('status', h.status),
                            origin=r.get('origin', h.origin),
                            through=h.through, src=h.src)
                        defs.append((hh, 'rule'))
                    else:
                        defs.append((h, 'spec'))
                for h in inst_spec.extra_holes:
                    defs.append((h, 'extra'))
                hole_defs_of[inst_id] = defs
            else:
                inst_id = part.id if n == 1 else f'{part.id}#{i + 1}'
                status = part.status
                origin = part.origin
                hole_defs_of[inst_id] = [(h, 'spec') for h in part.holes]
            # r71 (ایراد ممیزی ۶): نام نمایشی نمونه‌های چندتایی یکتا می‌شود
            # (شناسهٔ پایدار id است؛ نام فقط برچسب — نام تکراری مانیفست و
            # panelByName در JS را تصادم می‌داد و داده از دست می‌رفت)
            name = part.name if n == 1 else f'{part.name} {fa_num(i + 1)}'
            inst = {
                'id': inst_id, 'part': part.id, 'i': i, 'n': n,
                'name': name, 'role': part.role,
                'status': status, 'origin': origin,
                'L': L, 'Wd': Wd, 'T': T,
                'size': [round(v, 2) for v in size],
                'pos': [round(v, 2) for v in pos],
                'u_hat': orient['u'], 'v_hat': orient['v'], 'n6': orient['n6'],
                'anchor': {k: v for k, v in anchor.items()},
                'source': dict(part.source), 'barcode': part.barcode,
                'bom_part_id': part.bom_part_id, 'bom_row_id': part.bom_row_id,
                'frame': Frame(inst_id, pos, size,
                               orient['u'], orient['v'], orient['n6']),
                'holes': [],
            }
            instances.append(inst)
            instances_by_part.setdefault(part.id, []).append(inst)
            inst_by_id[inst_id] = inst

    # سوراخ‌ها پس از همهٔ فریم‌ها (part_ref فقط به جعبهٔ قطعهٔ مرجع نیاز دارد)
    for inst in instances:
        part = next(p for p in bp.parts if p.id == inst['part'])
        inst['holes'] = _solve_holes(part, hole_defs_of.get(inst['id'], []),
                                     inst['id'], inst['i'], inst['n'],
                                     inst['L'], inst['Wd'], inst['T'],
                                     inst['frame'], values, joint_vals,
                                     instances_by_part, inst_by_id, errors)

    joints = _solve_joints(bp, instances_by_part, inst_by_id, errors)
    v_errors, v_warnings = validate_solved(instances, joints, bp, values,
                                           bounds, joint_vals)
    errors.extend(v_errors)
    warnings.extend(v_warnings)

    # ابعاد نمایشی: پارامتر بدنه یا گسترهٔ واقعی نمونه‌ها
    out_bounds = dict(bounds)
    if instances:
        for ax in range(3):
            key = 'whd'[ax]
            if out_bounds[key] is None:
                out_bounds[key] = round(max(
                    it['pos'][ax] + it['size'][ax] / 2 for it in instances), 2)

    frames_out = []
    for it in instances:
        frames_out.append({k: v for k, v in it.items() if k != 'frame'})
    return {
        'ok': not errors,
        'units': 'mm',
        'schema_version': bp.schema_version,
        'params': {k: round(v, 4) for k, v in values.items()},
        'bounds': {k: (round(v, 2) if v is not None else None)
                   for k, v in out_bounds.items()},
        'instances': frames_out,
        'joints': joints,
        'errors': errors,
        'warnings': warnings,
        'meta': {
            'n_parts': len(bp.parts), 'n_instances': len(instances),
            'n_joints': len(joints),
            'n_holes': sum(len(it['holes']) for it in instances),
        },
    }
