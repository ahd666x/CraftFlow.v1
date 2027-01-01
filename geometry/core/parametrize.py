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

v2 (اصلاح حیاتی ۱): پنل‌ها دیگر یک‌به‌یک با parts نمی‌خوانند —
فایل‌های هم‌بایتِ یک قطعه = یک Part با چند Instance. نگاشت پنل →
(قطعه، نمونه) از blueprint_from_analysis می‌آید (panel_map)؛
لنگرها روی نمونه‌ها و بازنویسی قاعدهٔ سوراخ‌ها (rule=joint پایه‌ها)
وقتی قطعه چندنمونه است روی hole_rules همان نمونه می‌نشیند.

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
        # r89-ب: پشت‌بندها عمداً بدون کاندید مانده‌اند (تست
        # test_e2e_height_2000_to_2200 همین قرارداد را تثبیت کرده: در
        # تغییر H سر جای خودشان می‌مانند وneeds_review گزارش می‌شوند).
        # مشکل مرزی کاربر از سوراخ‌های سیستم طبقه می‌آمد، نه از این‌جا.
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


# ── v2: ابزارهای کار با قطعه‌های دارای نمونه ─────────────────────────
def _inst_of(part_doc, inst_id):
    """نمونهٔ مشخص یک قطعه (یا None برای قطعهٔ v1)."""
    for it in part_doc.get('instances') or []:
        if it.get('id') == inst_id:
            return it
    return None


def _anchor_dict(part_doc, inst_id):
    """لنگر مؤثر: نمونه (v2) یا خود قطعه (v1)."""
    if part_doc.get('instances'):
        it = _inst_of(part_doc, inst_id) if inst_id else None
        if it is not None:
            return it.setdefault('anchor', {})
    return part_doc.setdefault('anchor', {})


def _set_hole_rule(part_doc, inst_id, k, rule, ref, tag):
    """نوشتن قاعدهٔ سوراخ: تک‌نمونه روی spec؛ چندنمونه روی hole_rules نمونه.

    سوراخِ مشترکِ قطعهٔ چندنمونه مال همهٔ نمونه‌هاست — قاعدهٔ وابسته به
    اتصالِ یک نمونه فقط روی همان نمونه override می‌شود (§۴)."""
    if part_doc.get('instances') and inst_id:
        it = _inst_of(part_doc, inst_id)
        if it is None:
            return False
        rules = it.setdefault('hole_rules', {})
        rules[k] = {'rule': rule, 'ref': ref, 'tag': tag}
    else:
        hole = next((h for h in part_doc.get('holes') or []
                     if h.get('k') == k), None)
        if hole is None:
            return False
        hole['rule'] = rule
        hole['ref'] = ref
        hole['tag'] = tag
    return True


def _get_hole(part_doc, inst_id, k):
    """سوراخ مؤثر: spec + بازنویسی قاعدهٔ نمونه (برای خواندن مختصات/ابعاد)."""
    hole = next((h for h in part_doc.get('holes') or []
                 if h.get('k') == k), None)
    if hole is None and inst_id:
        it = _inst_of(part_doc, inst_id)
        hole = next((h for h in (it or {}).get('extra_holes') or []
                     if h.get('k') == k), None)
    if hole is None:
        return None
    out = dict(hole)
    if inst_id and part_doc.get('instances'):
        it = _inst_of(part_doc, inst_id)
        r = ((it or {}).get('hole_rules') or {}).get(k)
        if r:
            out.update({kk: vv for kk, vv in r.items() if vv is not None})
    return out


# ── گام ۴: پایهٔ اتصال → rule=joint ─────────────────────────────────
def _pilot_to_joint(pb, inst_id, j):
    hole = next((h for h in pb.get('holes') or []
                 if h.get('k') == j['b'].get('hole')), None)
    if hole is None:
        return False
    return _set_hole_rule(pb, inst_id, j['b'].get('hole'), 'joint',
                          {'joint': j['id'], 'axis': 'y'}, j['id'])


def _channel_holes_to_joint(pa, inst_id, j):
    """همهٔ سوراخ‌های سمتِ کانالِ اتصال (کانال + سرِ پیچ) → rule=joint.

    P0 (خطای ۱۴۸ میلی‌متری «پاسنگ ↔ وادار»): وقتی بُعدِ قطعهٔ کانال‌دار
    پارامتری است (مثل پاسنگ L=plinth)، مختصات خام سوراخ از یک سرِ قطعه
    اندازه گرفته می‌شود و با تغییر پارامتر، نسبت به لبهٔ مقابلِ ثابت حرکت
    می‌کند — پایهٔ طرف مقابل سر جایش می‌ماند و اتصال دقیقاً به اندازهٔ
    Δ پارامتر می‌شکند. سوراخ‌های سمت کانال باید مثل پایه، دنبال اتصال
    بیایند (r84: سرِ پیچ هم باید روی محور کانال بماند)."""
    holes = list(j['a'].get('holes') or [j['a'].get('hole')])
    n = 0
    for k in holes:
        if k and _set_hole_rule(pa, inst_id, k, 'joint',
                                {'joint': j['id'], 'axis': 'y'}, j['id']):
            n += 1
    return n


# ── گام ۷: سوراخ ثابتِ بیرون‌زننده در تغییر اندازه → لنگر به لبهٔ ثابت ──
def _reanchor_breakout_holes(doc, panels, mapped, vals, summary):
    """سوراخ‌های rule=fixed که در کاوشِ اندازه از قطعه بیرون می‌زنند.

    P0 (هم‌خانوادهٔ خطای j29/j30): مختصات خام سوراخ از یک لبه اندازه
    گرفته شده؛ وقتی بُعد قطعه پارامتری می‌شود (مثل پشت‌کار L=H−plinth)
    لبهٔ مقابل جابه‌جا می‌شود و سوراخِ وابسته به همان لبه بیرون می‌زند
    (سوراخ‌های بالای پشت‌کار: ۱۸۴۰ از ۱۹۴۰). عبارت «dim − k» عین مقدار
    پیش‌فرض را می‌دهد و لنگر را به لبهٔ ثابتِ آن محور می‌برد.

    سه گارد ایمنی (کاوش، نه حدس):
    ۱. فقط سوراخ‌های بی‌طرف اتصال — سوراخ‌های اتصال‌دار رابطه‌شان را از
       step 4/6 می‌گیرند؛ بازنویسی‌شان الگوی اتصال را می‌شکند.
    ۲. فقط بُعدهای پارامتری (عبارت، نه عدد) — بُعد ثابت بیرون‌زدگیِ
       لنگر دارد که این‌جا درمان نمی‌شود.
    ۳. هر بازنویسی با یک حلِ مجدد راستی‌آزمایی می‌شود: سوراخ باید داخل
       قطعه بیفتد و «هیچ» خطای هم‌راستایی جدیدی نیاید؛ وگرنه بازنویسی
       برمی‌گردد (مثل قطعات آینه‌ای که جهت لبهٔ لنگر برعکس است)."""
    import re as _re
    # سوراخ‌های اتصال‌دار (a.holes + b.hole) — دست‌نخورده می‌مانند
    joint_holes = set()
    for j in doc['joints']:
        for side, keys in (('a', j['a'].get('holes') or [j['a'].get('hole')]),
                           ('b', [j['b'].get('hole')])):
            part_id = j[side].get('part')
            for k in keys:
                if k:
                    joint_holes.add((part_id, j[side].get('inst'), k))
                    joint_holes.add((part_id, None, k))
    # کلیدهای پارامتری مؤثر بر بُعدها/لنگرها (بدنه + سفارشی مثل plinth)
    exprs = []
    for pd in doc['parts']:
        exprs += [str(v) for v in (pd.get('size') or {}).values()]
        anc = pd.get('anchor') or {}
        exprs += [str(v) for v in (anc.get('pos') or {}).values()]
        for it in pd.get('instances') or []:
            exprs += [str(v) for v in
                      ((it.get('anchor') or {}).get('pos') or {}).values()]
    keys = ['W', 'H', 'D']
    for p in doc['params']:
        k = p.get('key')
        if k in ('W', 'H', 'D', 'thick') or k in keys:
            continue
        if any(_re.search(rf'\b{_re.escape(str(k))}\b', e) for e in exprs):
            keys.append(k)
    for key in keys:
        base = vals.get(key)
        if base is None:
            continue
        # فقط جهت بزرگ‌شدن کاوش می‌شود: بیرون‌زدگی فقط وقتی رخ می‌دهد
        # که بُعد قطعه کوچک شود — یعنی بُعدهای «کاهنده» مثل L=H−plinth.
        # جهت کوچک‌شدنِ بدنه (H−۲۰۰ و مانندش) خطاهای از-پیش-موجودِ
        # اندازه‌های خیلی کوچک است و بازنویسیِ بر پایه‌اش رفتار اندازه‌های
        # عادی را خراب می‌کرد (اثبات: W=280). درمانِ اندازهٔ کوچک‌تر
        # سه چیز است: (۱) قاعدهٔ edge برای سطرهای سیستم طبقه (گام ۷-ب)
        # — نسبت به تهِ ثابت می‌مانند و سطرهای بیرون، صادقانه خطا
        # می‌دهند؛ (۲) بازهٔ فروشِ از-نیازِ سند (_safe_ranges)؛ (۳) گرهٔ
        # مرزی r87 که تأیید را از بازهٔ خراب بازمی‌دارد.
        delta = 200.0
        probe_v = base + delta
        try:
            probe = _solve(doc, {key: probe_v})
        except Exception:
            continue
        # نمونه‌های حلِ کاوش حتی با خطا معتبرند — همان خطای
        # «بیرون‌زدگی» چیزی است که این‌جا پیدا می‌کنیم؛ نبودِ
        # نمونه = خروج
        if not probe.get('instances'):
            continue
        for it in list(probe.get('instances') or []):
            _try_reanchor(doc, panels, mapped, probe, it, key, delta,
                          joint_holes, summary)


def _try_reanchor(doc, panels, mapped, probe, it, key, delta,
                  joint_holes, summary):
    """یک نمونهٔ کاوش‌شده: سوراخِ ثابتِ بیرون‌زده → «dim − k» با راستی‌آزمایی.

    بازنویسی روی سند اعمال و با حلِ مجددِ همان کاوش بررسی می‌شود؛
    در صورت شکست (بیرون‌زدگی یا خطای هم‌راستایی جدید) برمی‌گردد."""
    pd = next((d for d, _i in mapped if d['id'] == it['part']), None)
    if pd is None:
        return
    iid = it.get('id')
    lo = [it['pos'][i] - it['size'][i] / 2 for i in range(3)]
    hi = [it['pos'][i] + it['size'][i] / 2 for i in range(3)]
    # نگاشت محور→فیلد/بُعدِ مؤثر (بعداً هم برای بازنویسی لازم است)
    _orient = pd.get('orient') or {}
    _u = _orient.get('u') or [0, 0, 0]
    _v = _orient.get('v') or [0, 0, 0]

    def _field_dim(ax):
        if abs(_u[ax]) > abs(_v[ax]) + 1e-9:
            return 'x', 'L'
        if abs(_v[ax]) > 1e-9:
            return 'y', 'Wd'
        return None, None
    for h in list(it.get('holes') or []):
        eff = _get_hole(pd, iid, h.get('k'))
        # r89: paramِ «عدد خام» هم مثل fixed ساکت است و در کاهشِ بُعد
        # بدنه بیرون می‌زند (اثبات: وادار کاربر، y=1992 از Wd=H).
        # joint/edge/عبارت‌دار قاعدهٔ معنادار دارند — دست‌نخورده.
        _rule = (eff or {}).get('rule')
        if _rule not in (None, 'fixed', 'param'):
            continue
        w = h.get('world') or [0, 0, 0]
        _pf, _pd_ = _field_dim(
            max(range(3), key=lambda a: max(lo[a] - w[a], w[a] - hi[a])))
        if _rule == 'param' and _pf and isinstance(
                (eff or {}).get(_pf), str):
            continue          # paramِ عبارت‌دار — دنبال بدنه می‌رود
        if (pd['id'], None, h.get('k')) in joint_holes \
                or (pd['id'], iid, h.get('k')) in joint_holes:
            # r89-ب: سوراخ اتصال‌دار دست‌نخورده — رابطه‌اش با coord اتصال
            # قفل است؛ بازنویسی محورِ دیگر هم (اثبات: j7 با Wd−8 در
            # برابر coord خام ۱۹۳۴ → ۲۰۰میلی ناهم‌راستایی) الگوی اتصال را
            # می‌شکند. مشکل مرزی کاربر از سطرهای سیستم طبقه بود، نه این‌ها.
            continue          # سوراخ اتصال‌دار — رابطه‌اش از اتصال می‌آید
        w = h.get('world') or [0, 0, 0]
        out_ax, worst = None, 0.0
        for ax in range(3):
            d = max(lo[ax] - w[ax], w[ax] - hi[ax])
            if d > worst + 1e-9:
                worst, out_ax = d, ax
        if out_ax is None or worst < 0.05:
            continue
        field, dim = _field_dim(out_ax)
        if field is None:
            continue           # محور ضخامت — پارامتری‌پذیر نیست
        if not isinstance(pd['size'].get(dim), str):
            continue           # بُعد ثابت — بازنویسی معنا ندارد
        pn = next((p for p, (d, i) in zip(panels, mapped)
                   if d is pd
                   and ((i or None) == (iid or None)
                        or not pd.get('instances'))), None)
        if pn is None:
            continue
        try:
            dim_val = float(pn.frame.L if dim == 'L' else pn.frame.Wd)
            local_cur = float(eff.get(field))
        except (TypeError, ValueError):
            continue
        k_off = round(dim_val - local_cur, 1)
        if k_off < 0:
            continue
        expr = f'{dim} - {_g(k_off)}'
        tag = f'{key}{delta:+g}'

        # ── اعمال + راستی‌آزمایی با حل مجدد ──
        if pd.get('instances') and iid:
            it_b = _inst_of(pd, iid)
            if it_b is None:
                continue
            rules = it_b.setdefault('hole_rules', {})
            r = rules.setdefault(
                h.get('k'),
                {'rule': (eff.get('rule') or 'fixed'),
                 'ref': dict(eff.get('ref') or {})})
            undo = dict(r)
            r['rule'] = 'param'
            r['ref'] = {}
            r['tag'] = tag
            r[field] = expr
        else:
            hole_doc = next((h2 for h2 in pd.get('holes') or []
                              if h2.get('k') == h.get('k')), None)
            if hole_doc is None:
                continue
            undo = {kk: hole_doc.get(kk) for kk in
                    ('x', 'y', 'rule', 'ref', 'tag')}
            hole_doc[field] = expr
            hole_doc['rule'] = 'param'
            hole_doc['ref'] = {}
            hole_doc['tag'] = tag
        try:
            recheck = _solve(doc, {key: float(
                next(p['expr'] for p in doc['params'] if p['key'] == key)
            ) + delta})
        except Exception:
            recheck = None
        ok = False
        if recheck and recheck.get('instances'):
            align_after = len([e for e in recheck.get('errors', [])
                               if 'هم‌راستا' in e.get('message', '')])
            if align_after <= 0:
                inst2 = next((x for x in recheck['instances']
                              if x['part'] == pd['id']
                              and (x.get('id') == iid
                                   or not pd.get('instances'))), None)
                if inst2 is not None:
                    h2 = next((q for q in inst2.get('holes') or []
                               if q.get('k') == h.get('k')), None)
                    if h2 is not None:
                        ww = h2.get('world') or [0, 0, 0]
                        ok = all(
                            lo[i] - 0.5 <= ww[i] <= hi[i] + 0.5
                            for i in range(3))
        if ok:
            summary.setdefault('breakout_reanchored', []).append(
                {'part': pd['id'], 'inst': iid, 'hole': h.get('k'),
                 'probe': tag, 'field': field, 'expr': expr})
        else:
            # برگرداندن — بازنویسی در این قطعه/جهت معتبر نبود
            if pd.get('instances') and iid:
                it_b = _inst_of(pd, iid)
                if it_b is not None:
                    if undo:
                        it_b.setdefault('hole_rules', {})[h.get('k')] = undo
            else:
                hole_doc = next((h2 for h2 in pd.get('holes') or []
                                  if h2.get('k') == h.get('k')), None)
                if hole_doc is not None:
                    for kk, vv in undo.items():
                        if vv is None:
                            hole_doc.pop(kk, None)
                        else:
                            hole_doc[kk] = vv
            summary.setdefault('breakout_reverted', []).append(
                {'part': pd['id'], 'inst': iid, 'hole': h.get('k'),
                 'probe': tag, 'expr': expr})


# ── گام ۷-ب (r89): سوراخ‌های سیستم طبقه — قاعدهٔ لبه از ته ─────────────
def _reanchor_shelf_pin_rows(doc, mapped, vals, summary):
    """ردیف‌های خام سوراخ تنظیم-طبقه روی وادارها → rule=edge از ته.

    الگو (کاوش، نه حدس): روی یک وادارِ «بُعد پارامتری»، مجموعه‌ای از
    سوراخ‌های fixed/paramِ خامِ هم‌قطر که در محور y به‌طور منظم (گام
    ثابتِ ≥۵۰میلی) ردیف شده‌اند، سیستم تنظیم طبقه است؛ از لبهٔ ته (کف)
    اندازه گرفته شده‌اند. قاعدهٔ edge نوشته می‌شود و با کوچک‌شدن بُعد،
    سطرهای بیرونِ بُعد صادقانه بیرون می‌افتند. گاردها:
    - فقط قطعه‌ای که بُعدش در محور ردیف‌ها «عبارت» دارد (پارامتری)؛
    - فقط وقتی خودِ ردیف‌ها هیچ قاعده/عبارت ندارند (خام)؛
    - حداقل ۳ سوراخ هم‌قطر در همان ستون x؛
    - اگر گام یکنواخت نبود، دست نمی‌زنیم (نیازمند بررسی طراح).
    """
    import math as _m

    for pd, _iid in mapped:
        _orient = pd.get('orient') or {}
        _u = _orient.get('u') or [0, 0, 0]
        _v = _orient.get('v') or [0, 0, 0]
        # ردیف‌های سیستم طبقه روی «محورِ صفحهٔ قطعه» پخش شده‌اند؛ محورِ
        # امتدادِ ردیف‌ها = محوری که بُعدش پارامتری است (L یا Wd هرکه
        # عبارت باشد). فریم‌های ترانه: دایان32 کاربر Wd=H، فیکسچر L=H.
        run_f, run_dim, run_edge, col_f = None, None, None, None
        if isinstance((pd.get('size') or {}).get('L'), str):
            run_f, run_dim, run_edge, col_f = 'x', 'L', '4', 'y'
        elif isinstance((pd.get('size') or {}).get('Wd'), str):
            run_f, run_dim, run_edge, col_f = 'y', 'Wd', '2', 'x'
        else:
            continue                 # هیچ بُعد صفحه‌ای پارامتری نیست
        if pd.get('instances'):
            continue                 # چندنمونه‌ها: قاعده در سطح نمونه پیچیده‌تر است
        raw = [h for h in (pd.get('holes') or [])
               if h.get('rule') in (None, 'fixed')
               and not h.get('tag')          # پین سیستم، بی‌طرف اتصال
               and h.get('kind') == 'drill'
               and isinstance(h.get(run_f), (int, float))
               and isinstance(h.get(col_f), (int, float))]
        if len(raw) < 3:
            continue
        # گروه‌بندی بر اساس ستون (محور عمود بر امتداد) و قطر
        by_col = {}
        for h in raw:
            by_col.setdefault((round(float(h[col_f]), 1),
                               round(float(h.get('dia') or 0), 1)), []).append(h)
        changed = 0
        for (_c, _dia), hs in by_col.items():
            if len(hs) < 3:
                continue
            vs = sorted(float(h[run_f]) for h in hs)
            gaps = [round(vs[i + 1] - vs[i], 1) for i in range(len(vs) - 1)]
            # گامِ «اکثریت» — ردیف واقعی سیستم ممکن است یک سطر انتهایی
            # با گام کمی متفاوت داشته باشد (سطر آخر بالای دایان: +116)
            # وگره‌های minifix هم در همان ستون نادرند (dia جدا می‌کند).
            from collections import Counter as _C
            step, n_step = _C(gaps).most_common(1)[0]
            if step < 50 or n_step < max(2, len(gaps) - 1):
                continue             # گام غالب نیست — نه سیستم، نه حدس
            # فاصله از تهِ همان محور (run_f=0) — ردیف‌ها از ته بالا رفته‌اند؛
            # هر سوراخ فاصلهٔ خودش را نگه می‌دارد و با لبهٔ ته می‌ماند؛
            # در بُعد کوچک‌تر، سطرهای بیرونی صادقانه بیرون می‌افتند.
            for h in hs:
                h['rule'] = 'edge'
                h['ref'] = {'edge': run_edge,
                            'dist': round(float(h[run_f]), 1)}
                h['tag'] = 'shelf-pin'
                changed += 1
        if changed:
            summary.setdefault('shelf_pin_rows', []).append(
                {'part': pd['id'], 'n': changed, 'axis': run_f})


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
        anc = _anchor_dict(pd, None)
        if ((anc.get('pos') or {}).get('x') != 'W/2'
                and pd.get('anchor', {}).get('kind') != 'side'):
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


# ── نگاشت پنل → (قطعه، نمونه) ────────────────────────────────────────
def _panel_docs(panels, doc, panel_map):
    """نگاشت هر پنل r55 به (part_doc، instance_id|None) در سند.

    panel_map از blueprint_from_analysis می‌آید؛ نبود = سند قدیمی (v1) —
    fallback: تطبیق ترتیبی مثل قبل."""
    by_pid = {p['id']: p for p in doc['parts']}
    out = []
    if panel_map:
        for pn in panels:
            pid, iid = panel_map.get(id(pn), (None, None))
            pd = by_pid.get(pid)
            if pd is None:
                continue
            out.append((pd, iid))
    else:
        for pd, pn in zip(doc['parts'], panels):
            out.append((pd, None))
    return out


# ── نقطهٔ ورود ────────────────────────────────────────────────────────
def parametrize_blueprint(panels, doc, panel_map=None):
    """ارتقای سند پیش‌نویس به قواعد پارامتریک؛ خروجی: خلاصهٔ استخراج."""
    summary = {'sizes': 0, 'anchors': 0, 'shelf_params': [],
               'joint_coord_rules': 0, 'pilots_joint': 0, 'grooves': 0,
               'pilots_height': 0, 'pilots_depth': 0, 'skipped': []}
    panels = [pn for pn in panels if pn.role != 'alt' and pn.frame is not None]
    mapped = _panel_docs(panels, doc, panel_map)
    if len(mapped) != len(panels):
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

    part_by_id = {p['id']: p for p in doc['parts']}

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

    # ۲) ابعاد نقش‌محور — یک‌بار برای هر قطعه (spec مشترک، پنل‌های هم‌بایت)
    seen_specs = set()
    for pd, _iid in mapped:
        if pd['id'] in seen_specs:
            continue
        seen_specs.add(pd['id'])
        pn = next(p for p, (d, _i) in zip(panels, mapped) if d is pd)
        fr = pn.frame
        for key, cands in _size_candidates(pd['role'], D, W, fr, plinth).items():
            actual = {'L': fr.L, 'Wd': fr.Wd, 'T': fr.t}[key]
            for cand in cands:
                if _near(actual, _ev(cand, vals)):
                    pd['size'][key] = cand
                    summary['sizes'] += 1
                    break

    # ۳) لنگرهای نقش‌محور (فقط مطلق‌ها؛ side/loose قاعدهٔ خود را دارند)
    #    v2: لنگر روی «نمونهٔ همان پنل» نوشته می‌شود
    for pd, iid in mapped:
        anc = _anchor_dict(pd, iid)
        if anc.get('kind') != 'absolute':
            continue
        pos = anc.setdefault('pos', {})
        pn = next(p for p, (d, i) in zip(panels, mapped)
                  if d is pd and i == iid)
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
    #    v2: لنگر طبقه روی «نمونهٔ همان اتصال» می‌نشیند و پایهٔ وادارِ
    #    چندنمونه، قاعده‌اش override همان نمونه می‌شود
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
            anchor_key = (pa['id'], j['a'].get('inst'))
            if anchor_key not in shelf_anchored:
                shelf_anchored.add(anchor_key)
                anc = _anchor_dict(pa, j['a'].get('inst'))
                pos = {k: v for k, v in (anc.get('pos') or {}).items()
                       if k != 'y'}
                new = {'kind': 'joint',
                       'joint': {'id': j['id'], 'axis': 'y'},
                       'pos': pos}
                if pa.get('instances'):
                    it = _inst_of(pa, j['a'].get('inst'))
                    if it is not None:
                        it['anchor'] = new
                else:
                    pa['anchor'] = new
            if _pilot_to_joint(pb, j['b'].get('inst'), j):
                summary['pilots_joint'] += 1
        elif pa['role'] == 'top' and _near(coord, H - T / 2):
            j['coord']['expr'] = 'H - thick/2'
            summary['joint_coord_rules'] += 1
            if _pilot_to_joint(pb, j['b'].get('inst'), j):
                summary['pilots_joint'] += 1
        elif (pa['role'] == 'bottom' and plinth
              and _near(coord, plinth + T / 2)):
            j['coord']['expr'] = 'plinth + thick/2'
            summary['joint_coord_rules'] += 1
            if _pilot_to_joint(pb, j['b'].get('inst'), j):
                summary['pilots_joint'] += 1
        elif (pa['role'] == 'post' and plinth
              and _near(coord, plinth / 2)):
            # پاسنگ (P0 — خطای j29/j30 کاربر): کانالِ پاسنگ وسط ارتفاعش
            # است (در آرشیو 60/2=30) و پایهٔ وادار همان‌جاست. وقتی ارتفاع
            # پاسنگ پارامتری می‌شود (L=plinth، لنگر plinth/2)، مختصات خام
            # سوراخ‌ها نسبت به یک لبه ثابت می‌ماند و با تغییر پارامتر،
            # کانال با سرِ متحرک می‌رود ولی پایهٔ وادار سر جایش می‌ماند —
            # اتصال دقیقاً Δplinth می‌شکند (عین ۱۴۸=208−60). هر دو سر
            # دنبال «وسط پاسنگ» می‌آیند: coord پارامتری + rule=joint.
            j['coord']['expr'] = 'plinth/2'
            summary['joint_coord_rules'] += 1
            if _pilot_to_joint(pb, j['b'].get('inst'), j):
                summary['pilots_joint'] += 1
            n_ch = _channel_holes_to_joint(pa, j['a'].get('inst'), j)
            if n_ch:
                summary['pilots_joint'] += n_ch
                summary.setdefault('post_channels_joint', 0)
                summary['post_channels_joint'] += n_ch

    # ۵) شیارهای پشت‌کار — سوراخ‌های مشترک spec (فایل‌های هم‌بایت یکی‌اند)
    seen_groove = set()
    for pd, _iid in mapped:
        if pd['id'] in seen_groove or pd['role'] not in ('panel_v', 'bottom',
                                                         'top'):
            continue
        seen_groove.add(pd['id'])
        pn = next(p for p, (d, _i) in zip(panels, mapped) if d is pd)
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
        inst_by_id = {}
        inst_by_part = {}
        for it in (probe or {}).get('instances') or []:
            inst_by_id[it['id']] = it
            inst_by_part.setdefault(it['part'], it)
        axis_fa = 'ارتفاع' if axis_idx == 1 else 'عمق'
        axkey = {1: 'y', 2: 'z'}[axis_idx]
        for j in doc['joints']:
            pa = part_by_id.get(j['a'].get('part'))
            pb = part_by_id.get(j['b'].get('part'))
            if not pa or not pb:
                continue
            ia_id = j['a'].get('inst')
            ib_id = j['b'].get('inst')
            it = (inst_by_id.get(ia_id)
                  if ia_id else inst_by_part.get(pa['id']))
            if it is None:
                continue
            pn_a = next((p for p, (d, i) in zip(panels, mapped)
                         if d is pa and (i or None) == (ia_id or None)), None)
            pn_b = next((p for p, (d, i) in zip(panels, mapped)
                         if d is pb and (i or None) == (ib_id or None)), None)
            if pn_a is None or pn_b is None:
                continue
            ia = int(str(j['a'].get('hole') or 'h0')[1:]) - 1
            if not (0 <= ia < len(pn_a.holes)):
                continue
            w0 = hole_world(pn_a.frame, pn_a.holes[ia])['world'][axis_idx]
            hh = next((h2 for h2 in (it.get('holes') or [])
                       if h2.get('k') == j['a'].get('hole')), None)
            if hh is None:
                continue
            raw = (hh['world'][axis_idx] - w0) / 100.0
            want = round(raw)
            if abs(raw - want) > 0.05 or want not in (0, 1):
                summary['skipped'].append(
                    f"اتصال {j['id']}: وابستگی {axis_fa} غیرخطی — پایه دست‌نخورد")
                continue
            hole = _get_hole(pb, ib_id, j['b'].get('hole'))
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
            anc = _anchor_dict(pb, ib_id)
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
            # نوشتن عبارت روی سوراخ مؤثر (spec یا override نمونه) — جفت‌های
            # هم‌بایت (L/R) هر کدام عبارت خودشان را در override نمونه می‌گیرند
            if pb.get('instances') and ib_id:
                it_b = _inst_of(pb, ib_id)
                if it_b is None:
                    continue
                h2 = next((h for h in pb.get('holes') or []
                           if h.get('k') == j['b'].get('hole')), None)
                if h2 is None:
                    continue
                rules = it_b.setdefault('hole_rules', {})
                r = rules.setdefault(
                    j['b'].get('hole'),
                    {'rule': h2.get('rule', 'fixed'),
                     'ref': dict(h2.get('ref') or {})})
                r['rule'] = 'param'
                r['ref'] = {}
                r['tag'] = j['id']
                r[field] = expr
            else:
                hole_doc = next((h for h in pb.get('holes') or []
                                 if h.get('k') == j['b'].get('hole')), None)
                if hole_doc is None:
                    continue
                hole_doc[field] = expr
                if hole_doc.get('rule') != 'joint':
                    hole_doc['rule'] = 'param'
                    hole_doc['ref'] = {}
                hole_doc['tag'] = j['id']
            if axis_idx == 1:
                summary['pilots_height'] += 1
            else:
                summary['pilots_depth'] += 1

    # ── گام ۷: سوراخ ثابتِ بیرون‌زننده در تغییر اندازه → لنگر به لبهٔ ثابت ──
    _reanchor_breakout_holes(doc, panels, mapped, vals, summary)

    # ── گام ۷-ب (r89 — بازتولید مشکل کاربر): سوراخ‌های سیستمِ طبقه ──────
    # ردیف‌های سوراخِ تنظیم‌طبقه (spy)، هم‌عرض/هم‌گام روی وادارِ چندنمونه،
    # با مختصات خام می‌ماندند (1269.5، 1369.5، …) و در کاهش H از پایینِ
    # وادار بیرون می‌زنند → گرهٔ مرزی r87 تأیید را می‌بست. این ردیف‌ها از
    # «لبهٔ ته» (کف وادار) اندازه گرفته‌اند (کاوش، نه حدس: فاصله‌ها
    # هندسهٔ حل‌شدهٔ پیش‌فرض است) → قاعدهٔ edge از همان لبه نوشته می‌شود؛
    # ارتفاع ردیف‌ها نسبت به کف ثابت می‌ماند و سطرهای بیرونِ بُعد در هر
    # اندازه، خودبه‌خود بیرون می‌افتند (و در فایل ماشین صادقانه حذف
    # می‌شوند، نه جابه‌جا به داخل).
    _reanchor_shelf_pin_rows(doc, mapped, vals, summary)

    # ── §۵ مأموریت: منشأ + میزان اطمینان هر قاعده، و کاوش کنترل‌شده ──
    rules, review = _rule_provenance(doc)
    summary['rules'] = rules            # [{part, inst, field, expr, source,
                                       #   confidence}] — منشأ هر قاعده
    summary['needs_review'] = review    # عدد خام مانده — پیشنهاد بررسی دستی
    summary['probes'] = _probe_extracted_rules(doc, vals)
    doc['meta']['parametrize'] = summary
    return summary


def _rule_provenance(doc):
    """فهرست قواعد استخراج‌شده + موارد نیازمند بررسی دستی (§۵-۱).

    هر قاعده با منشأ و میزان اطمینان ثبت می‌شود:
    - joint-derived (اطمینان بالا): سازوکار اتصال §۷-۱ — قاعده از خودِ
      رابطهٔ کارگاهی می‌آید (پایه rule=joint، coord پارامتری)؛
    - pattern (اطمینان متوسط): قالب نقش‌محور که در اندازهٔ پیش‌فرض
      راستی‌آزمایی شده (عدداً با هندسهٔ آرشیو می‌خواند).

    عدد خام = قاعده‌ای که اثبات نشد: جابه‌جا نمی‌شود/دنبال بدنه نمی‌رود؛
    لزوماً غلط نیست (قطعهٔ واقعاً ثابت) ولی طراح باید بداند و ببیند."""
    rules, review = [], []

    def _anchor_items(part):
        """(inst_id, anchor_dict)های مؤثر یک قطعه — نمونه‌های صریح یا خود قطعه."""
        if part.get('instances'):
            return [(it['id'], it.get('anchor') or {}) for it in part['instances']]
        return [(None, part.get('anchor') or {})]

    for part in doc.get('parts') or []:
        pid, role = part['id'], part.get('role')
        for key in ('L', 'Wd', 'T'):
            v = (part.get('size') or {}).get(key)
            if isinstance(v, str):
                rules.append({'part': pid, 'field': f'size.{key}', 'expr': v,
                              'source': 'pattern', 'confidence': 'med'})
        for iid, anc in _anchor_items(part):
            tag = f'{pid}#{iid}' if iid else pid
            kind = anc.get('kind')
            if kind in ('joint', 'side', 'front'):
                rules.append({'part': pid, 'inst': iid, 'field': 'anchor',
                              'expr': kind,
                              'source': 'joint-derived' if kind == 'joint'
                              else 'pattern',
                              'confidence': 'high' if kind == 'joint'
                              else 'med'})
                pos = anc.get('pos') or {}
                for ax, v in pos.items():
                    if isinstance(v, str):
                        rules.append({'part': pid, 'inst': iid,
                                      'field': f'anchor.pos.{ax}', 'expr': v,
                                      'source': 'pattern', 'confidence': 'med'})
            elif kind == 'absolute':
                nums = {ax: v for ax, v in (anc.get('pos') or {}).items()
                        if isinstance(v, (int, float))}
                if nums:
                    review.append({'part': pid, 'inst': iid,
                                   'field': 'anchor',
                                   'value': {k: _g(v) for k, v in nums.items()},
                                   'reason': 'لنگر عددی ثابت — با تغییر ابعاد '
                                             'بدنه جابه‌جا نمی‌شود؛ اگر باید '
                                             'حرکت کند از ویرایشگر قاعده بدهید'})
    for j in doc.get('joints') or []:
        expr = (j.get('coord') or {}).get('expr')
        if isinstance(expr, str):
            rules.append({'part': j['id'], 'field': 'coord', 'expr': expr,
                          'source': 'joint-derived', 'confidence': 'high'})
        else:
            review.append({'part': j['id'], 'field': 'coord',
                           'value': _g(expr) if isinstance(expr, (int, float))
                           else expr,
                           'reason': 'مختصات اتصال عدد ثابت است — با تغییر '
                                     'ابعاد، دو طرف را هم‌راستا نگه '
                                     'نمی‌دارد مگر هردو سوراخ ثابت بمانند'})
    return rules, review


def _probe_extracted_rules(doc, vals):
    """کاوش کنترل‌شدهٔ قواعد استخراج‌شده (§۵-۱): حل در W±δ / H±δ / D±δ.

    اندازه‌گیری، نه حدس: در هر کاوش، داوری کامل اجرا می‌شود — شکستِ حل یا
    شکستنِ اتصال در اندازهٔ مجاور یعنی قاعده‌ای ناایمن؛ گزارش می‌شود تا
    طراح قاعده را اصلاح کند. کاوش شکسته، بوت‌استرپ را نمی‌شکند (اندازهٔ
    پیش‌فرض همچنان دقیق بازتولید می‌شود) — فقط دیده میشود."""
    body_keys = {}
    for p in doc.get('params') or []:
        if p.get('body') in ('W', 'H', 'D'):
            try:
                base = float(vals[p['key']])
                mn = float(p.get('min')) if isinstance(p.get('min'),
                                                        (int, float)) else None
                mx = float(p.get('max')) if isinstance(p.get('max'),
                                                        (int, float)) else None
            except (TypeError, ValueError):
                continue
            body_keys[p['key']] = (base, mn, mx, p['body'])
    if not body_keys:
        return {}
    out = {}
    deltas = {'W': 50.0, 'H': 100.0, 'D': 50.0}
    for key, (base, mn, mx, body) in body_keys.items():
        for sign in (1, -1):
            d = sign * deltas[body[:1]]
            v = base + d
            # r89: کاوش همیشه گزارش می‌شود (حذف گارد بازه) — گام §۵-۱
            # «اندازه‌گیری در اندازه‌های مجاور» است؛ H−100 که در بازه نمی‌گنجد
            # هم باید دیده شود تا طراح بداند بیرونِ بازه چه اتفاقی می‌افتد.
            tag = f'{key}{"+" if sign > 0 else "-"}{abs(d):g}'
            # کاوشِ خارج از بازه: solve مقدار را clamp می‌کند (قرارداد
            # همیشگی solve) — برای «اندازه‌گیریِ صادقانه» بازه را موقتاً
            # گسترش می‌دهیم تا سوراخ بیرون‌زده واقعاً دیده شود (تست §۵-۱).
            import copy as _copy
            probe_doc = doc
            if (mn is not None and v < mn - 1e-9) or (mx is not None
                                                     and v > mx + 1e-9):
                probe_doc = _copy.deepcopy(doc)
                for pp in probe_doc.get('params') or []:
                    if pp.get('key') == key:
                        pp['min'] = min(float(pp.get('min') or v), v)
                        pp['max'] = max(float(pp.get('max') or v), v)
                        break
            try:
                res = _solve(probe_doc, {key: v})
            except Exception as exc:            # pragma: no cover — دفاعی
                out[tag] = {'ok': False, 'errors': [str(exc)[:120]]}
                continue
            bad = [j['id'] for j in res.get('joints') or []
                   if not j.get('ok')]
            out[tag] = {
                'ok': bool(res.get('ok')),
                'n_instances': len(res.get('instances') or []),
                'bad_joints': bad,
                'errors': [{'where': e.get('where'),
                            'message': e.get('message')}
                           for e in (res.get('errors') or [])[:3]],
            }
    return out
