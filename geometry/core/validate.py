# -*- coding: utf-8 -*-
"""اعتبارسنجی هندسی خروجی solve — قیود، داوری اتصال‌ها، پوشاندن سوراخ‌ها.

هر نقض = خطای صریح در خروجی (سند §۷-۳): هیچ خروجیِ نقض‌دار ذخیره نمی‌شود.

داوری اتصال (مرز «تأییدشده / پیشنهاد» — مأموریت §۴):
  - اتصال تأییدشده (approved) که هم‌راستا نیست → خطا؛
  - اتصال پیشنهادی (proposed) که هم‌راستا نیست → هشدار برای طراح.
پس بوت‌استرپِ مجدد هرگز مورد تأییدشدهٔ خراب را بی‌سروصدا رد نمی‌کند.
"""

from __future__ import annotations

from .expr import ExprError, eval_expr
from .frame import Frame, PASS_TOL_MM

AXIS_IDX = {'x': 0, 'y': 1, 'z': 2}
TOL_MM = 0.01            # تلورانس قیود هندسی (محدودهٔ خط شناوری)
CONTAIN_SLACK = 0.5      # جِبش مجاز سوراخ از بدنهٔ قطعه (میلی‌متر)
FRONT_ROLES = ('door', 'drawer_front')
FRONT_OVERLAP_MM = 0.1   # هم‌پوشانی مجاز جلوها


def _box(inst):
    """جعبهٔ جهانی نمونه: (lo[3], hi[3])."""
    lo = [inst['pos'][i] - inst['size'][i] / 2 for i in range(3)]
    hi = [inst['pos'][i] + inst['size'][i] / 2 for i in range(3)]
    return lo, hi


def _face_plane(frame: Frame, face: str):
    """صفحهٔ جهانی یک صورت قطعه → (اندیس محور، مقدار صفحه).

    نقطهٔ نمونه باید روی خودِ صورت باشد، نه مرکز قطعه: صورت‌های لبه
    (۱..۴) در لبهٔ مربوطه ارزیابی می‌شوند."""
    spots = {'6': (frame.L / 2, frame.Wd / 2), '5': (frame.L / 2, frame.Wd / 2),
             '3': (frame.L, frame.Wd / 2), '4': (0.0, frame.Wd / 2),
             '1': (frame.L / 2, frame.Wd), '2': (frame.L / 2, 0.0)}
    u, v = spots.get(face, (frame.L / 2, frame.Wd / 2))
    pt = frame.entry(u, v, face, None)
    if face == '6':
        vec = frame.n6
    elif face == '5':
        vec = [-c for c in frame.n6]
    elif face == '3':
        vec = frame.u_hat
    elif face == '4':
        vec = [-c for c in frame.u_hat]
    elif face == '1':
        vec = frame.v_hat
    else:
        vec = [-c for c in frame.v_hat]
    ax = max(range(3), key=lambda i: abs(vec[i]))
    return ax, pt[ax]


def _body_plane(name, bounds):
    """صفحهٔ بدنه → (اندیس محور، مقدار)؛ پارامتر بدنهٔ نبود = None."""
    table = {
        'front': (2, bounds.get('d')), 'back': (2, 0.0),
        'left': (0, 0.0), 'right': (0, bounds.get('w')),
        'floor': (1, 0.0), 'ceiling': (1, bounds.get('h')),
        'top': (1, bounds.get('h')),
    }
    ax, val = table[name]
    return ax, val


def _find(instances, pid):
    """مرجع قید → نمونه: اول شناسهٔ نمونه (v2)، بعد قطعهٔ تک‌نمونه (v1).

    اسکیما ارجاع مبهم (قطعهٔ چندنمونه بدون inst) را رد می‌کند؛ این‌جا
    فقط قطعهٔ تک‌نمونه fallback می‌شود."""
    it = next((x for x in instances if x['id'] == pid), None)
    if it is not None:
        return it
    return next((x for x in instances if x['part'] == pid), None)


def _eval(expr, values, where, errors):
    try:
        return float(eval_expr(expr, values))
    except ExprError as e:
        errors.append({'where': where, 'message': str(e)})
        return None


def _check_joints(joints, errors, warnings):
    """داوری هم‌راستایی: تأییدشدهٔ خراب = خطا؛ پیشنهادیِ خراب = هشدار."""
    for j in joints:
        if j['ok']:
            continue
        d = j['dist_mm']
        msg = (f'اتصال {j["id"]} ({j["desc"]}) هم‌راستا نیست: '
               f'{d:g} میلی‌متر (مجاز ≤ {PASS_TOL_MM:g})')
        if j['status'] == 'approved':
            errors.append({'where': f'joints[{j["id"]}]', 'message': msg})
        else:
            warnings.append(msg + ' — پیشنهادی است؛ تأیید یا اصلاح کنید')


def _check_constraints(instances, joints, bp, values, bounds, joint_vals,
                       errors):

    def ref_plane(ref):
        """«قطعه.صورت» یا «body.صفحه» → (محور، مقدار) یا None."""
        head, tail = ref.split('.', 1)
        if head == 'body':
            ax, val = _body_plane(tail, bounds)
            if val is None:
                errors.append({'where': '',
                               'message': f'صفحهٔ بدنهٔ «{tail}» پارامتر تعریف‌نشده دارد'})
                return None
            return ax, val
        inst = _find(instances, head)
        if inst is None:
            return None
        return _face_plane(inst['frame'], tail)

    for idx, c in enumerate(bp.constraints):
        where = f'constraints[{idx}]'
        kind = c.kind
        d = c.data
        if kind == 'flush':
            pa = ref_plane(d.get('a') or '')
            pb = ref_plane(d.get('b') or '')
            if pa is None or pb is None:
                continue
            if pa[0] != pb[0]:
                errors.append({'where': where,
                               'message': 'دو صفحهٔ قید flush هم‌راستا نیستند'})
            elif abs(pa[1] - pb[1]) > TOL_MM:
                errors.append({'where': where,
                               'message': f'صفحه‌ها هم‌سطح نیستند: '
                                          f'{pa[1]:g} ≠ {pb[1]:g} میلی‌متر'})
        elif kind in ('edge_dist', 'floor_dist', 'top_dist'):
            inst = _find(instances, d.get('part'))
            dist = _eval(d.get('dist'), values, f'{where}.dist', errors) \
                if d.get('dist') is not None else None
            if inst is None or dist is None:
                continue
            ax, val = _body_plane(d.get('edge'), bounds)
            if val is None:
                errors.append({'where': where,
                               'message': 'پارامتر بدنهٔ این لبه تعریف نشده'})
                continue
            lo, hi = _box(inst)
            actual = {'front': val - hi[2], 'back': lo[2],
                      'left': lo[0], 'right': val - hi[0],
                      'floor': lo[1], 'top': val - hi[1],
                      'ceiling': val - hi[1]}[d.get('edge')]
            if abs(actual - dist) > TOL_MM:
                errors.append({'where': where,
                               'message': f'فاصله از لبهٔ {d.get("edge")} '
                                          f'{actual:g} است نه {dist:g} میلی‌متر'})
        elif kind == 'equal_spacing':
            """فاصله‌گذاری مساوی (§۸): شکاف‌های مرکز-به-مرکز روی محور."""
            ax = AXIS_IDX.get(d.get('axis'))
            items = d.get('of') or []
            found = [_find(instances, it) for it in items]
            if ax is None or any(f is None for f in found) \
                    or len(found) < 3:
                continue
            ordered = sorted((f['pos'][ax] for f in found))
            gaps = [round(b - a, 2) for a, b in zip(ordered, ordered[1:])]
            if max(gaps) - min(gaps) > TOL_MM:
                errors.append({'where': where,
                               'message': 'فاصله‌ها مساوی نیستند: '
                                          + '، '.join(f'{g:g}' for g in gaps)})
        elif kind == 'equal':
            vals = []
            for item in d.get('of') or []:
                if isinstance(item, str) and item.endswith('.coord') \
                        and item[:-6] in joint_vals:
                    vals.append(joint_vals[item[:-6]])
                else:
                    v = _eval(item, values, f'{where}.of', errors)
                    if v is not None:
                        vals.append(v)
            if len(vals) >= 2 and max(vals) - min(vals) > TOL_MM:
                errors.append({'where': where,
                               'message': 'موارد تساوی برابر نیستند: '
                                          + '، '.join(f'{v:g}' for v in vals)})
        elif kind == 'between':
            inst = _find(instances, d.get('part'))
            if inst is None:
                continue
            lo, hi = _box(inst)
            y0, y1 = lo[1], hi[1]
            above = d.get('above')
            below = d.get('below')
            a_hi = 0.0
            if above not in (None, 'floor'):
                a = _find(instances, above)
                if a is not None:
                    a_hi = _box(a)[1][1]
            b_lo = bounds.get('h')
            if below not in (None, 'ceiling'):
                b = _find(instances, below)
                if b is not None:
                    b_lo = _box(b)[0][1]
            if b_lo is None:
                errors.append({'where': where,
                               'message': 'پارامتر بدنهٔ H برای سقف تعریف نشده'})
                continue
            if y0 < a_hi - TOL_MM or y1 > b_lo + TOL_MM:
                errors.append({'where': where,
                               'message': f'قطعه بین «{above}» و «{below}» نیست '
                                          f'({y0:g}…{y1:g} بیرون {a_hi:g}…{b_lo:g})'})
        elif kind == 'symmetry':
            ids = d.get('of') or []
            a = _find(instances, ids[0]) if len(ids) > 0 else None
            b = _find(instances, ids[1]) if len(ids) > 1 else None
            about = _eval(d.get('about'), values, f'{where}.about', errors) \
                if d.get('about') is not None else None
            ax = AXIS_IDX.get(d.get('axis'))
            if a is None or b is None or about is None or ax is None:
                continue
            if abs(b['pos'][ax] - (2 * about - a['pos'][ax])) > TOL_MM:
                errors.append({'where': where,
                               'message': f'مرکز «{ids[1]}» آینهٔ «{ids[0]}» '
                                          f'نسبت به {about:g} نیست'})
            elif any(abs(a['size'][k] - b['size'][k]) > TOL_MM for k in range(3)):
                errors.append({'where': where,
                               'message': 'دو قطعهٔ تقارن هم‌اندازه نیستند'})


def _check_containment(instances, errors, warnings):
    """سوراخ باید داخل بدنهٔ قطعهٔ خودش باشد (جِبش کم برای سوراخ لبه‌ای)."""
    for inst in instances:
        L, Wd = inst['L'], inst['Wd']
        for h in inst['holes']:
            for key, dim in (('x', L), ('end_x', L), ('y', Wd), ('end_y', Wd)):
                v = h.get(key)
                if v is None:
                    continue
                if v < -CONTAIN_SLACK or v > dim + CONTAIN_SLACK:
                    errors.append({
                        'where': f'parts[{inst["part"]}].holes[{h.get("k")}].{key}',
                        'message': f'سوراخ بیرون بدنهٔ قطعه است '
                                   f'({key}={v:g}؛ بُعد {dim:g})'})


def _check_fronts(instances, errors):
    """جلوها (درب/درب کشو) روی هم نیفتند — همان بررسی r55، این‌بار خطا."""
    fronts = sorted((it for it in instances if it['role'] in FRONT_ROLES),
                    key=lambda it: (it['pos'][1] - it['size'][1] / 2, it['id']))
    for a, b in zip(fronts, fronts[1:]):
        a_hi = a['pos'][1] + a['size'][1] / 2
        b_lo = b['pos'][1] - b['size'][1] / 2
        if b_lo < a_hi - FRONT_OVERLAP_MM:
            errors.append({'where': '',
                           'message': f'هم‌پوشانی جلو: «{a["name"]}» و '
                                      f'«{b["name"]}» در ارتفاع {b_lo:g}…{a_hi:g}'})


def validate_solved(instances, joints, bp, values, bounds, joint_vals):
    """اعتبارسنجی کامل خروجی solve → (خطاها، هشدارها)."""
    errors, warnings = [], []
    _check_joints(joints, errors, warnings)
    _check_constraints(instances, joints, bp, values, bounds, joint_vals, errors)
    _check_containment(instances, errors, warnings)
    _check_fronts(instances, errors)
    for it in instances:
        if it['anchor'].get('kind') == 'loose':
            warnings.append(f'قطعهٔ «{it["name"]}» لنگر ندارد؛ کنار بدنه نشسته')
    n_proposed = sum(1 for j in joints if j['status'] == 'proposed')
    if n_proposed:
        warnings.append(f'{n_proposed} اتصال پیشنهادی است و هنوز تأیید نشده')
    return errors, warnings
