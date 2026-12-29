# -*- coding: utf-8 -*-
"""استخراج قواعد پارامتریک از پیش‌نویس بوت‌استرپ‌شده (فاز ۳ — سند §۶).

ورودی: سند پیش‌نویس (همهٔ سوراخ‌ها fixed و لنگرها مطلق از r61) + پنل‌های r55
با فریم‌های حل‌شده. خروجی: همان سند ارتقایافته — بدون از دست دادن بازتولید
اندازهٔ پیش‌فرض.

اصل «اول راستی‌آزمایی، بعد استخراج»: هر قاعده (عبارت) فقط وقتی در می‌آید
که ارزیابی‌اش در پارامترهای پیش‌فرض، عدداً با هندسهٔ حل‌شدهٔ r55 بخواند
(تلورانس ۱میلی). قاعده‌ای که راستی‌آزمایی نشود، عدد خام می‌ماند — پس
هر محصولی، حتی خارج از الگوها، در اندازهٔ پیش‌فرض دقیق بازتولید می‌شود.

چه چیزی استخراج می‌شود:
1. پاسنگ: پارامتر plinth از ارتفاع قطعه‌های post.
2. ابعاد نقش‌محور: وادار L="H", Wd="D"؛ کف/سقف L="D", Wd="W-2*thick"؛
   طبقه Wd="D-<توالی>" (توالی از داده)؛ …
3. لنگرهای نقش‌محور: سقف y="H-thick/2"؛ کف y="plinth+thick/2"؛ درب؛ …
4. طبقه‌های ثابت: پارامتر shelfN_y + لنگر joint + coord اتصال‌ها از همان
   پارامتر + پایه‌های وادار rule=joint (سازوکار §۷-۱ — قلب حفظ اتصال).
5. سقف/کف: coord اتصال‌ها "H-thick/2" / "plinth+thick/2" + پایه‌ها rule=joint.
6. شیار پشت‌کار: خطِ شیار به پشت، دامنه به بدنه (عبارت‌های همانند).
7. لنگر عمق پایه‌ها: با «کاوش» solve در D+100 میزان جابه‌جایی عمق کانال
   اندازه گرفته می‌شود؛ اگر لنگر فعلی پایه با آن نخواند، عبارت لبه‌ای
   (Wd-<فاصله>) می‌گیرد — تا تغییر عمق، اتصال را نشکند (سناریوی ۸).

همهٔ عبارت‌ها با مقیّم امن geometry.core.expr ارزیابی می‌شوند.
"""

from __future__ import annotations

from .expr import ExprError, eval_expr
from .frame import hole_world
from .solve import solve as _solve

TOL = 1.0          # تلورانس راستی‌آزمایی قاعده در برابر هندسهٔ حل‌شده (mm)
MAX_OFF = 30.0     # بیشینهٔ آفست مشتق‌شده از داده در عبارت‌های ترکیبی
EDGE_TOL = 0.5     # مقدارِ روی لبه = از قبل لنگر‌شده؛ استخراج لازم ندارد


def _g(v) -> str:
    return f'{v:g}'


def _near(a, b, tol=TOL):
    return a is not None and b is not None and abs(a - b) <= tol


def _ev(expr, names):
    try:
        return float(eval_expr(expr, names))
    except (ExprError, TypeError, ValueError):
        return None


def _with_off(base_expr, base_val, actual):
    """عبارت پایه + آفست مشتق‌شده از داده (≤ MAX_OFF)؛ ناخوانا = None."""
    off = round(actual - base_val, 1)
    if abs(off) > MAX_OFF:
        return None
    if abs(off) < 0.05:
        return base_expr
    return f'{base_expr} + {_g(off)}' if off > 0 else f'{base_expr} - {_g(-off)}'


# ── نامزدهای نقش‌محور (جهت‌آوار: فریم ملاک است، نه ترتیب L/Wd) ────────
def _dims_of(fr):
    """نام بُعد محلی روی هر محور جهانی — فریم‌های کارگاه ترانه می‌شوند:
    مثلاً طبقهٔ دایان۳۲ u=پهنا/v=عمق ولی طبقهٔ لاندری u=عمق/v=پهنا."""
    def pick(i):
        if abs(fr.u_hat[i]) > 0.5:
            return 'L'
        if abs(fr.v_hat[i]) > 0.5:
            return 'Wd'
        return None
    return pick(2), pick(0), pick(1)     # (عمق، پهنا، ارتفاع)


def _size_candidates(role, D, W, fr, plinth):
    inner = 'W - 2*thick'
    dd, wd, hd = _dims_of(fr)
    dimval = {'L': fr.L, 'Wd': fr.Wd}
    out = {'T': ['thick']}
    if role == 'panel_v':
        if hd:
            out[hd] = ['H']
        if dd:
            out[dd] = ['D']
    elif role in ('bottom', 'top'):
        if dd:
            out[dd] = ['D']
        if wd:
            out[wd] = [inner]
    elif role == 'shelf':
        if wd:
            out[wd] = [inner]
        if dd:
            inset = round(D - dimval[dd], 1)
            if 0 < inset <= 60:
                out[dd] = [f'D - {_g(inset)}']
    elif role == 'post':
        if wd:
            out[wd] = [inner]
        if hd and plinth:
            out[hd] = ['plinth']
    elif role == 'back_rail':
        if wd:
            out[wd] = [inner]
    elif role == 'door':
        if wd:
            out[wd] = ['W']
        if hd and plinth:
            out[hd] = ['H - plinth']
    elif role == 'drawer_front':
        if wd:
            out[wd] = ['W']
    elif role == 'back':
        if hd and plinth:
            out[hd] = ['H - plinth - thick']
    return out


def _pos_candidates(role, ax, plinth, fr):
    dd = _dims_of(fr)[0]
    if ax == 'x':
        if role in ('bottom', 'top', 'shelf', 'post', 'back_rail', 'door',
                    'drawer_front', 'back'):
            return ['W/2']
        return []
    if ax == 'y':
        if role == 'bottom':
            return ['plinth + thick/2'] if plinth else []
        if role == 'top':
            return ['H - thick/2']
        if role == 'post':
            return ['plinth/2'] if plinth else []
        if role == 'door':
            return ['plinth + (H - plinth)/2'] if plinth else []
        if role == 'back':
            return ['(H + plinth)/2'] if plinth else []
        return []
    if ax == 'z':
        if role == 'shelf' and dd:
            return [f'D - {dd}/2']
        if role in ('bottom', 'top'):
            return ['D/2']
        if role in ('post', 'back_rail'):
            return ['thick/2', 'D - thick/2']
        if role in ('door', 'drawer_front'):
            return ['D + thick/2']
    return []


# ── گام ۴: پایهٔ اتصال → rule=joint ─────────────────────────────────
def _pilot_to_joint(pb, j):
    hole = next((h for h in pb['holes'] if h.get('k') == j['b'].get('hole')),
                None)
    if hole is None:
        return False
    hole['rule'] = 'joint'
    hole['ref'] = {'joint': j['id'], 'axis': 'y'}
    hole['tag'] = j['id']
    return True


# ── گام ۶: شیار پشت‌کار ──────────────────────────────────────────────
def _parametrize_groove(pd, pn, h, vals, plinth, summary):
    fr = pn.frame
    role = pd['role']
    try:
        x, y = float(h['x']), float(h['y'])
        ex = float(h['end_x']) if h.get('end_x') is not None else x
        ey = float(h['end_y']) if h.get('end_y') is not None else y
    except (TypeError, ValueError):
        return
    ns = {**vals, 'L': fr.L, 'Wd': fr.Wd, 'T': fr.t}
    changed = False

    run_u = abs(ex - x) >= abs(ey - y)
    if run_u:
        lo, hi = sorted((x, ex))
        lo_f, hi_f = ('x', 'end_x') if x <= ex else ('end_x', 'x')
        line_f, line_e = 'y', 'end_y'
        line_v, line_ev = y, ey
        span_dim, span_hat = fr.L, fr.u_hat
    else:
        lo, hi = sorted((y, ey))
        lo_f, hi_f = ('y', 'end_y') if y <= ey else ('end_y', 'y')
        line_f, line_e = 'x', 'end_x'
        line_v, line_ev = x, ex
        span_dim, span_hat = fr.Wd, fr.v_hat

    # ── دامنهٔ شیار (محور طولی) ──
    span_name = 'L' if run_u else 'Wd'
    if not (abs(lo) <= EDGE_TOL or abs(lo - span_dim) <= EDGE_TOL):
        expr = _span_expr(role, pd, pn, lo, True, vals, plinth, run_u, ns,
                          span_name)
        if expr and _near(_ev(expr, ns), lo):
            h[lo_f] = expr
            changed = True
    if not (abs(hi) <= EDGE_TOL or abs(hi - span_dim) <= EDGE_TOL):
        expr = _span_expr(role, pd, pn, hi, False, vals, plinth, run_u, ns,
                          span_name)
        if expr and _near(_ev(expr, ns), hi):
            h[hi_f] = expr
            changed = True

    # ── خط شیار (محور عمق — همیشه به پشت لنگر است) ──
    if not (abs(line_v) <= EDGE_TOL or abs(line_v - (fr.Wd if line_f == 'y' else fr.L)) <= EDGE_TOL):
        depth_dim = fr.Wd if line_f == 'y' else fr.L
        depth_hat = fr.v_hat if line_f == 'y' else fr.u_hat
        s = depth_hat[2]
        if abs(s) > 0.5:
            w = fr.pos[2] + (line_v - depth_dim / 2) * s   # z جهانی خط
            off_back = round(w, 1)
            if s < 0:                                       # صفرِ محلی = جلو
                expr = f'{"Wd" if line_f == "y" else "L"} - {_g(off_back)}'
                if _near(_ev(expr, ns), line_v):
                    h[line_f] = expr
                    if abs(line_ev - line_v) <= 0.1:
                        h[line_e] = expr
                    changed = True
            # s > 0: صفرِ محلی = پشت؛ مقدار ثابت محلی از قبل به پشت لنگر است
    if changed:
        h['rule'] = 'param'
        h['ref'] = {}
        summary['grooves'] += 1


def _span_expr(role, pd, pn, local_val, is_lo, vals, plinth, run_u, ns,
               span_name):
    """عبارت محلی برای سرِ دامنهٔ شیار؛ None = نامزدی نخواند."""
    fr = pn.frame
    if role == 'panel_v':
        # دامنهٔ شیار وادار روی ارتفاع است — کدام محور محلی؟ (r61: هر دو
        # چیدمان ممکن است؛ وادارِ بی‌شیار v=ارتفاع)
        if run_u and abs(fr.u_hat[1]) > 0.5:
            s, dim = fr.u_hat[1], {'L': fr.L, 'Wd': fr.Wd}[span_name]
        elif not run_u and abs(fr.v_hat[1]) > 0.5:
            s, dim = fr.v_hat[1], {'L': fr.L, 'Wd': fr.Wd}[span_name]
        else:
            return None
        w = fr.pos[1] + (local_val - dim / 2) * s
        # وادارِ معکوس نقشه را برمی‌گرداند: سرِ «پایینِ محلی» می‌تواند به
        # بالای جهانی بیفتد — پس هر دو گروه نامزد امتحان می‌شوند و
        # راستی‌آزمایی عددی تصمیم می‌گیرد
        cands = ['plinth + thick', 'plinth', 'thick', 'H - thick', 'H']
        cands = [c for c in cands if 'plinth' not in c or plinth]
        for base in cands:
            bv = _ev(base, vals)
            if bv is None:
                continue
            wexpr = _with_off(base, bv, w)
            if wexpr is None:
                continue
            if s > 0:
                expr = wexpr
            else:
                expr = f'(H + {span_name})/2 - ({wexpr})'
            if _near(_ev(expr, ns), local_val):
                return expr
    elif role in ('bottom', 'top') and not run_u:
        # دامنه روی پهنا (جهان x) — فقط وقتی چیدمان قاعده‌دار است
        if pd['size'].get('Wd') != 'W - 2*thick':
            return None
        if (pd['anchor'].get('pos') or {}).get('x') != 'W/2':
            return None
        s = fr.v_hat[0]
        w = fr.pos[0] + (local_val - fr.Wd / 2) * s
        cands = ['thick'] if is_lo else ['W - thick', 'W']
        for base in cands:
            bv = _ev(base, vals)
            if bv is None:
                continue
            wexpr = _with_off(base, bv, w)
            if wexpr is None:
                continue
            if s > 0:
                expr = f'({wexpr}) - thick'
            else:
                expr = f'(W - thick) - ({wexpr})'
            if _near(_ev(expr, ns), local_val):
                return expr
    return None


# ── نقطهٔ ورود ────────────────────────────────────────────────────────
def parametrize_blueprint(panels, doc):
    """ارتقای سند پیش‌نویس به قواعد پارامتریک؛ خروجی: خلاصهٔ استخراج."""
    summary = {'sizes': 0, 'anchors': 0, 'shelf_params': [],
               'joint_coord_rules': 0, 'pilots_joint': 0, 'grooves': 0,
               'pilots_height': 0, 'pilots_depth': 0, 'skipped': []}
    panels = [pn for pn in panels if pn.role != 'alt' and pn.frame is not None]
    parts = doc['parts']
    if len(parts) != len(panels):
        summary['skipped'].append('ناهماهنگی قطعه/پنل — استخراج انجام نشد')
        doc['meta']['parametrize'] = summary
        return summary

    vals = {}
    for p in doc['params']:
        try:
            vals[p['key']] = float(p['expr'])
        except (TypeError, ValueError):
            pass
    W, H, D, T = (vals.get(k) for k in ('W', 'H', 'D', 'thick'))
    if None in (W, H, D, T):
        summary['skipped'].append('پارامتر بدنه ناقص است — استخراج انجام نشد')
        doc['meta']['parametrize'] = summary
        return summary

    part_by_id = {p['id']: p for p in parts}
    panel_by_pid = {p['id']: pn for p, pn in zip(parts, panels)}

    # ۱) پاسنگ از قطعه‌های post
    plinth = None
    posts = [pn for pn in panels if pn.role == 'post']
    if posts:
        hs = {round(pn.frame.size[1], 1) for pn in posts}
        if len(hs) == 1:
            plinth = hs.pop()
            doc['params'].append({'key': 'plinth', 'label': 'ارتفاع پاسنگ',
                                  'expr': plinth, 'min': 0, 'max': 400})
            vals['plinth'] = plinth
        else:
            summary['skipped'].append('ارتفاع پاسنگ‌ها یکی نیست — plinth ساخته نشد')

    # ۲) ابعاد نقش‌محور
    for pd, pn in zip(parts, panels):
        fr = pn.frame
        for key, cands in _size_candidates(pd['role'], D, W, fr, plinth).items():
            actual = {'L': fr.L, 'Wd': fr.Wd, 'T': fr.t}[key]
            for cand in cands:
                if _near(actual, _ev(cand, vals)):
                    pd['size'][key] = cand
                    summary['sizes'] += 1
                    break

    # ۳) لنگرهای نقش‌محور (فقط مطلق‌ها؛ side/loose قاعدهٔ خود را دارند)
    for pd, pn in zip(parts, panels):
        anc = pd['anchor']
        if anc.get('kind') != 'absolute':
            continue
        pos = anc.setdefault('pos', {})
        fr = pn.frame
        ns = {**vals, 'L': fr.L, 'Wd': fr.Wd, 'T': fr.t}
        for ax, idx in (('x', 0), ('y', 1), ('z', 2)):
            cur = pos.get(ax)
            if not isinstance(cur, (int, float)):
                continue
            for cand in _pos_candidates(pd['role'], ax, plinth, fr):
                if _near(float(cur), _ev(cand, ns)):
                    pos[ax] = cand
                    summary['anchors'] += 1
                    break

    # ۴) طبقه‌های ثابت: پارامتر + لنگر joint + coord + پایه‌های rule=joint
    shelf_keys = {}
    n_shelf = 0
    shelf_anchored = set()
    for j in doc['joints']:
        if j.get('axis') != 'y':
            continue
        pa = part_by_id.get(j['a'].get('part'))
        pb = part_by_id.get(j['b'].get('part'))
        if not pa or not pb or pb.get('role') != 'panel_v':
            continue
        try:
            coord = float(j['coord'].get('expr'))
        except (TypeError, ValueError):
            continue
        if pa['role'] == 'shelf':
            key = shelf_keys.get(round(coord, 1))
            if key is None:
                n_shelf += 1
                key = f'shelf{n_shelf}_y'
                doc['params'].append({'key': key,
                                      'label': f'ارتفاع طبقهٔ ثابت {n_shelf}',
                                      'expr': coord, 'min': 100,
                                      'max': 'H - 100'})
                shelf_keys[round(coord, 1)] = key
                summary['shelf_params'].append(f'{key}={_g(coord)}')
            j['coord']['expr'] = key
            summary['joint_coord_rules'] += 1
            if pa['id'] not in shelf_anchored:
                shelf_anchored.add(pa['id'])
                pos = {k: v for k, v in (pa['anchor'].get('pos') or {}).items()
                       if k != 'y'}
                pa['anchor'] = {'kind': 'joint',
                                'joint': {'id': j['id'], 'axis': 'y'},
                                'pos': pos}
            if _pilot_to_joint(pb, j):
                summary['pilots_joint'] += 1
        elif pa['role'] == 'top' and _near(coord, H - T / 2):
            j['coord']['expr'] = 'H - thick/2'
            summary['joint_coord_rules'] += 1
            if _pilot_to_joint(pb, j):
                summary['pilots_joint'] += 1
        elif (pa['role'] == 'bottom' and plinth
              and _near(coord, plinth + T / 2)):
            j['coord']['expr'] = 'plinth + thick/2'
            summary['joint_coord_rules'] += 1
            if _pilot_to_joint(pb, j):
                summary['pilots_joint'] += 1

    # ۵) شیارهای پشت‌کار
    for pd, pn in zip(parts, panels):
        if pd['role'] not in ('panel_v', 'bottom', 'top'):
            continue
        for h in pd['holes']:
            if h.get('kind') == 'groove':
                _parametrize_groove(pd, pn, h, vals, plinth, summary)

    # ۶) لنگر ارتفاع و عمق پایه‌ها — دو کاوش (H+100 و D+100). پایه می‌تواند
    #    روی هر قطعه‌ای بنشیند (وادار، سقف، کف…)؛ کانالِ طرف مقابل با تغییر
    #    بدنه چقدر جابه‌جا می‌شود؟ (اندازه‌گیری، نه حدس) پایه باید همان
    #    جابه‌جایی را داشته باشد وگرنه اتصال در تغییر اندازه می‌شکند.
    for body_key, axis_idx in (('H', 1), ('D', 2)):
        probe = None
        try:
            probe = _solve(doc, {body_key: vals[body_key] + 100.0})
        except Exception:
            probe = None
        inst_by_part = {}
        for it in (probe or {}).get('instances') or []:
            inst_by_part.setdefault(it['part'], it)
        axis_fa = 'ارتفاع' if axis_idx == 1 else 'عمق'
        axkey = {1: 'y', 2: 'z'}[axis_idx]
        for j in doc['joints']:
            pa = part_by_id.get(j['a'].get('part'))
            pb = part_by_id.get(j['b'].get('part'))
            if not pa or not pb:
                continue
            pn_a = panel_by_pid.get(pa['id'])
            pn_b = panel_by_pid.get(pb['id'])
            if pn_a is None or pn_b is None:
                continue
            ia = int(str(j['a'].get('hole') or 'h0')[1:]) - 1
            ib = int(str(j['b'].get('hole') or 'h0')[1:]) - 1
            if not (0 <= ia < len(pn_a.holes) and 0 <= ib < len(pn_b.holes)):
                continue
            w0 = hole_world(pn_a.frame, pn_a.holes[ia])['world'][axis_idx]
            it = inst_by_part.get(pa['id'])
            hh = next((h2 for h2 in (it.get('holes') if it else [])
                       if h2.get('k') == j['a'].get('hole')), None)
            if hh is None:
                continue
            raw = (hh['world'][axis_idx] - w0) / 100.0
            want = round(raw)
            if abs(raw - want) > 0.05 or want not in (0, 1):
                summary['skipped'].append(
                    f"اتصال {j['id']}: وابستگی {axis_fa} غیرخطی — پایه دست‌نخورد")
                continue
            hole = next((h3 for h3 in pb['holes']
                         if h3.get('k') == j['b'].get('hole')), None)
            if hole is None:
                continue
            # سوراخِ مشتق‌شده از اتصال، محور خودش را از اتصال می‌گیرد ✓
            if hole.get('rule') == 'joint':
                ref_ax = (hole.get('ref') or {}).get('axis')
                if {'y': 1, 'z': 2, 'x': 0}.get(ref_ax) == axis_idx:
                    continue
            orient = pb.get('orient') or {}
            u = orient.get('u') or [0, 0, 0]
            v = orient.get('v') or [0, 0, 0]
            if abs(u[axis_idx]) > abs(v[axis_idx]) + 1e-9:
                field, sign, dim = 'x', u[axis_idx], 'L'
            elif abs(v[axis_idx]) > 1e-9:
                field, sign, dim = 'y', v[axis_idx], 'Wd'
            else:
                continue
            if pb['size'].get(dim) != body_key:
                continue     # بُعدِ این محور قاعدهٔ بدنه ندارد → پایهٔ ثابت درست است
            # لنگر باید با بدنه حرکت کند (نیم‌دریفت) وگرنه عبارت معنادار نیست
            anc = pb['anchor'] or {}
            pos_ax = (anc.get('pos') or {}).get(axkey)
            if anc.get('kind') == 'side':
                pos_tracks = True
            elif isinstance(pos_ax, str) and body_key in pos_ax \
                    and 'thick' not in pos_ax and pos_ax.endswith('/2'):
                pos_tracks = True     # 'D/2' یا 'D - Wd/2' و مانند آن
            else:
                pos_tracks = False
            if not pos_tracks:
                continue
            cur = 0 if sign > 0 else 1
            if want == cur:
                continue
            # K = ارزش فعلیِ بُعد − مختصات محلی فعلی پایه؛ عبارت «dim - K»
            # در اندازهٔ پیش‌فرض عین مقدار فعلی و در تغییر اندازه با بدنه
            # (sign>0) یا ثابت به پشت/بام (sign<0) می‌ماند
            dim_val = pn_b.frame.L if dim == 'L' else pn_b.frame.Wd
            try:
                local_cur = float(hole[field])
            except (TypeError, ValueError):
                continue
            expr = f'{dim} - {_g(round(dim_val - local_cur, 1))}'
            hole[field] = expr
            if hole.get('rule') != 'joint':
                hole['rule'] = 'param'
                hole['ref'] = {}
            hole['tag'] = j['id']
            if axis_idx == 1:
                summary['pilots_height'] += 1
            else:
                summary['pilots_depth'] += 1

    doc['meta']['parametrize'] = summary
    return summary
