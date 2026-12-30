# -*- coding: utf-8 -*-
"""تست استخراج قواعد پارامتریک روی فایل‌های واقعی کارگاه (فاز ۳).

سناریوهای مأموریت که این‌جا اثبات می‌شوند:
  ۷ تغییر ارتفاع ۲۰۰۰→۲۲۰۰ (End-to-End الزامی — §۷ مأموریت)
  ۸ تغییر عمق ۶۰۰→۶۲۰
  ۹/۱۰ فاصله و تعداد طبقات (سطح هسته)
  ۱۱ هم‌راستایی پس از تغییر (در هر دو E2E)
  ۱۲ جابه‌جا نشدن سوراخ‌های ثابت
  + تضمین بازگشت: سند پارامتری‌شده در اندازهٔ پیش‌فرض همان هندسهٔ r55 را
    می‌دهد (خطای جابه‌جایی ≤ ۰٫۲میلی).
"""

import copy
from pathlib import Path

from django.test import TestCase, override_settings

from geometry.core.assemble import blueprint_from_analysis
from geometry.core.parametrize import parametrize_blueprint
from geometry.core.schema import validate_blueprint
from geometry.core.solve import solve
from geometry.services import (bootstrap_product_blueprint,
                               draft_revision)
from product.drill_archive import analyze
from product.models import Product, ProductBOM

FIX = Path(__file__).resolve().parents[2] / 'product' / 'tests' / 'fixtures' / 'drill'


def _product(cut_names, sample, slug):
    from product.cut_import import materialize_cutlists, parse_cutlist
    from product.models import ProductCategory
    cat, _ = ProductCategory.objects.get_or_create(name='هندسه-پارامتریک')
    p = Product.objects.create(name=f'پارامتریک {sample}', category=cat,
                               slug=slug)
    cls = []
    for name in cut_names:
        r = parse_cutlist(name, (FIX / sample / name).read_bytes())
        cls.extend(r if isinstance(r, list) else [r])
    materialize_cutlists(p, cls)
    return p


def _raw_and_param(product):
    """(سند خام، سند پارامتری‌شده) از همان تحلیل — برای تست بازگشت."""
    analysis = analyze(product)
    raw, _ = blueprint_from_analysis(analysis)
    doc = copy.deepcopy(raw)
    parametrize_blueprint(analysis['panels'], doc)
    return raw, doc


def _inst(res, pid):
    return next(i for i in res['instances'] if i['part'] == pid)


def _holes(inst, k):
    return next(h for h in inst['holes'] if h['k'] == k)


@override_settings(DR_SOURCE_DIR=str(FIX / 'dayan32'))
class Dayan32ParametrizeTest(TestCase):
    """کمد واقعی ۳۲×۶۰×۲۰۰ — پارامتری‌سازی کامل و دو E2E الزامی."""

    def setUp(self):
        self.p = _product(['melamin.CUT', '3mm.CUT'], 'dayan32',
                          'param-dayan32')
        self.report, self.errors = bootstrap_product_blueprint(self.p)
        self.doc = draft_revision(self.p).data
        _, self.schema_errors = validate_blueprint(self.doc)
        self.res0 = solve(self.doc)

    # ── سلامت استخراج ────────────────────────────────────────────
    def test_schema_clean(self):
        self.assertEqual(self.schema_errors, [])
        self.assertFalse(self.report.get('parametrize_reverted', False))

    def test_extraction_summary(self):
        s = self.report['parametrize']
        self.assertEqual(s['shelf_params'], ['shelf1_y=484'])
        self.assertGreaterEqual(s['joint_coord_rules'], 18)   # 6 طبقه + 6 کف + 6 سقف
        self.assertGreaterEqual(s['pilots_joint'], 18)
        self.assertGreaterEqual(s['sizes'], 30)
        self.assertGreaterEqual(s['anchors'], 15)
        self.assertGreaterEqual(s['grooves'], 2)              # دو وادار

    def test_expressions_in_doc(self):
        sides = [p for p in self.doc['parts'] if p['role'] == 'panel_v']
        for pd in sides:
            self.assertEqual(pd['size']['L'], 'H')
            self.assertEqual(pd['size']['Wd'], 'D')
        top = next(p for p in self.doc['parts'] if p['role'] == 'top')
        self.assertEqual(top['anchor']['pos']['y'], 'H - thick/2')
        shelf = next(p for p in self.doc['parts']
                     if p['role'] == 'shelf' and p['anchor']['kind'] == 'joint')
        self.assertEqual(shelf['size']['Wd'], 'D - 19')
        self.assertEqual(shelf['anchor']['pos']['z'], 'D - Wd/2')
        door = next(p for p in self.doc['parts'] if p['role'] == 'door')
        self.assertEqual(door['size']['L'], 'H - plinth')
        self.assertEqual(door['anchor']['pos']['y'], 'plinth + (H - plinth)/2')
        coords = {j['coord']['expr'] for j in self.doc['joints']}
        self.assertIn('shelf1_y', coords)
        self.assertIn('H - thick/2', coords)
        self.assertIn('plinth + thick/2', coords)

    def test_groove_parametrized_on_both_sides(self):
        for pd in (p for p in self.doc['parts'] if p['role'] == 'panel_v'):
            g = next(h for h in pd['holes'] if h['kind'] == 'groove')
            self.assertEqual(g['rule'], 'param')
            self.assertIn('Wd - 18', (g['y'], g['x']))       # ۱۸ از پشت
            self.assertTrue(isinstance(g.get('x') or g.get('y'), str))

    # ── تضمین بازگشت: همان هندسهٔ r55 در اندازهٔ پیش‌فرض ──────────
    def test_default_size_regression(self):
        raw, doc = _raw_and_param(self.p)
        r_raw, r_par = solve(raw), solve(doc)
        self.assertTrue(r_raw['ok'], r_raw['errors'])
        self.assertTrue(r_par['ok'], r_par['errors'])
        self.assertEqual(len(r_par['instances']), len(r_raw['instances']))
        worst = 0.0
        for a, b in zip(sorted(r_par['instances'], key=lambda i: i['id']),
                        sorted(r_raw['instances'], key=lambda i: i['id'])):
            self.assertEqual(a['id'], b['id'])
            for k in range(3):
                worst = max(worst, abs(a['pos'][k] - b['pos'][k]))
                worst = max(worst, abs(a['size'][k] - b['size'][k]))
        self.assertLessEqual(worst, 0.2, 'جابه‌جایی در اندازهٔ پیش‌فرض')
        # فاصلهٔ اتصال‌ها هم همان r55
        self.assertEqual(len(r_par['joints']), len(r_raw['joints']))
        self.assertTrue(all(j['ok'] for j in r_par['joints']))

    # ── سناریوی ۷: E2E الزامی ارتفاع ۲۰۰۰→۲۲۰۰ ───────────────────
    def test_e2e_height_2000_to_2200(self):
        res = solve(self.doc, {'H': 2200})
        self.assertTrue(res['ok'], res['errors'])
        self.assertEqual(res['bounds']['h'], 2200.0)
        # ۱) وادارها بلندتر شده‌اند و کفشان روی زمین است
        for pid in ('p_32_60_200_2000_0x600_0_2_l_new',
                    'p_32_60_200_2000_0x600_0_2_r_new'):
            side = _inst(res, pid)
            self.assertEqual(side['size'][1], 2200.0)
            self.assertEqual(side['pos'][1] - side['size'][1] / 2, 0.0)
        # ۲) سقف طبق قاعده بالا رفته: 1992 → 2192
        top = next(i for i in res['instances'] if i['role'] == 'top')
        self.assertEqual(top['pos'][1], 2192.0)
        # ۳) پایه‌های وابستهٔ سقف روی وادار ساختوری جابه‌جا شده‌اند (+200)
        top_joint_ids = {j['id'] for j in self.doc['joints']
                         if j['coord']['expr'] == 'H - thick/2'}
        self.assertEqual(len(top_joint_ids), 6)
        for j in res['joints']:
            if j['id'] in top_joint_ids:
                self.assertEqual(j['b']['world'][1], 2192.0, j['id'])
                self.assertEqual(j['a']['world'][1], 2192.0, j['id'])
        # ۴) طبقهٔ ثابت طبق قاعدهٔ خودش سر جای ۴۸۴ است و پایه‌هایش هم
        shelf_jids = {j['id'] for j in self.doc['joints']
                      if j['coord']['expr'] == 'shelf1_y'}
        shelf = next(i for i in res['instances']
                     if i['role'] == 'shelf' and i['anchor']['kind'] == 'joint')
        self.assertEqual(shelf['pos'][1], 484.0)
        for j in res['joints']:
            if j['id'] in shelf_jids:
                self.assertEqual(j['b']['world'][1], 484.0)
        # ۵) کف روی پاسنگ ثابت مانده؛ درب تا بام جدید بالا رفته
        bottom = next(i for i in res['instances'] if i['role'] == 'bottom')
        self.assertEqual(bottom['pos'][1], 68.0)
        door = next(i for i in res['instances'] if i['role'] == 'door')
        self.assertEqual(door['pos'][1], 1130.0)
        self.assertEqual(door['pos'][1] + door['size'][1] / 2, 2200.0)
        # ۶) پشت‌بندها (بدون قاعدهٔ ارتفاع) سر جای خودشان‌اند — صادقانه
        rails = sorted(i['pos'][1] for i in res['instances']
                        if i['role'] == 'back_rail')
        self.assertEqual(rails, [201.0, 1000.0, 1859.0])
        # ۷) همهٔ ۴۲ اتصال هم‌راستا (سناریوی ۱۱)
        self.assertEqual(len(res['joints']), 42)
        self.assertTrue(all(j['ok'] for j in res['joints']),
                        [j['id'] for j in res['joints'] if not j['ok']])
        # ۸) تعیّن
        again = solve(self.doc, {'H': 2200})
        self.assertEqual(res['meta'], again['meta'])

    def test_e2e_height_and_shelf_rule_together(self):
        """مثال کامل §۷ مأموریت: ارتفاع ۲۲۰۰ + جابه‌جایی طبقهٔ ثابت به ۶۰۰."""
        res = solve(self.doc, {'H': 2200, 'shelf1_y': 600})
        self.assertTrue(res['ok'], res['errors'])
        shelf_jids = {j['id'] for j in self.doc['joints']
                      if j['coord']['expr'] == 'shelf1_y'}
        for j in res['joints']:
            if j['id'] in shelf_jids:
                self.assertEqual(j['a']['world'][1], 600.0)   # کانال طبقه
                self.assertEqual(j['b']['world'][1], 600.0)   # پایهٔ وادار
        # سوراخ ثابت روی همان طبقه در مختصات محلی سر جایش است (سناریوی ۱۲)
        top_jids = {j['id'] for j in self.doc['joints']
                    if j['coord']['expr'] == 'H - thick/2'}
        for j in res['joints']:
            if j['id'] in top_jids:
                self.assertEqual(j['b']['world'][1], 2192.0)

    # ── سناریوی ۸: تغییر عمق ۶۰۰→۶۲۰ ─────────────────────────────
    def test_e2e_depth_600_to_620(self):
        res = solve(self.doc, {'D': 620})
        self.assertTrue(res['ok'], res['errors'])
        self.assertEqual(res['bounds']['d'], 620.0)
        # وادار عمق ۶۲۰؛ طبقه عمق ۶۰۱ (D-19) و جلواش در صفحهٔ جلو
        sides = [i for i in res['instances'] if i['role'] == 'panel_v']
        for s in sides:
            self.assertEqual(s['size'][2], 620.0)
        shelf = next(i for i in res['instances']
                     if i['role'] == 'shelf' and i['anchor']['kind'] == 'joint')
        self.assertEqual(shelf['L'], 288.0)
        self.assertEqual(shelf['Wd'], 601.0)
        self.assertEqual(shelf['pos'][2], 319.5)
        # طبقهٔ واقعی کارگاه به پشت لنگر است (لبهٔ پشت در شیار ۱۹): ردیف‌های
        # کانال با پشت ثابت می‌مانند و پایهٔ وادار با عبارت لبه‌ای همراه است
        shelf_jids = {j['id'] for j in self.doc['joints']
                      if j['coord']['expr'] == 'shelf1_y'}
        shelf_joints = [j for j in res['joints'] if j['id'] in shelf_jids]
        self.assertEqual(len(shelf_joints), 6)
        for j in shelf_joints:
            self.assertAlmostEqual(j['a']['world'][2], j['b']['world'][2],
                                   places=1, msg=j['id'])
        zs = sorted(round(j['a']['world'][2], 1) for j in shelf_joints)
        self.assertEqual(len(set(zs)), 3)          # سه ردیف عمقی مجزا
        # شیار پشت‌کار هنوز ۱۸±۰٫۵ از صفحهٔ پشت
        for pid in ('p_32_60_200_2000_0x600_0_2_l_new',
                    'p_32_60_200_2000_0x600_0_2_r_new'):
            g = next(h for h in _inst(res, pid)['holes']
                     if h['kind'] == 'groove')
            self.assertLessEqual(abs(g['world'][2] - 18.0), 0.6)
        # همهٔ اتصال‌ها — از جمله ۱۶ اتصال پشت‌بند/پاسنگ که پایه‌هایشان
        # باید با عمق جدید به پشت لنگر می‌شدند
        self.assertEqual(len(res['joints']), 42)
        self.assertTrue(all(j['ok'] for j in res['joints']),
                        [j['id'] for j in res['joints'] if not j['ok']])

    def test_pilots_anchored_counts(self):
        """پایه‌ها با کاوش H/D عبارت لبه‌ای گرفته‌اند (سناریوهای ۷/۸)."""
        s = self.report['parametrize']
        self.assertGreaterEqual(s['pilots_depth'], 16)
        self.assertGreaterEqual(s['pilots_height'], 8)   # وادار معکوس R.NEW
        side = next(p for p in self.doc['parts']
                    if p['role'] == 'panel_v' and 'l_new' in p['id'])
        anchored = [h for h in side['holes']
                    if isinstance(h.get('y'), str) and 'Wd -' in h['y']]
        self.assertTrue(anchored)

    # ── سناریوی ۱۲: سوراخ‌های ثابت جابه‌جا نمی‌شوند ───────────────
    def test_fixed_holes_immutable(self):
        door = next(p for p in self.doc['parts'] if p['role'] == 'door')
        fixed = [h for h in door['holes'] if h['rule'] == 'fixed']
        self.assertTrue(fixed)
        for given in ({}, {'H': 2200}, {'H': 1800}, {'D': 620}):
            res = solve(self.doc, given)
            inst = next(i for i in res['instances']
                        if i['part'] == door['id'])
            for h, ref in zip([h for h in inst['holes'] if h['rule'] == 'fixed'],
                              fixed):
                self.assertEqual((h['x'], h['y']), (ref['x'], ref['y']))

    # ── سناریوی ۶: تغییر شمارهٔ سوراخ اتصال (اصلاح شماره‌گذاری کارگاه) ──
    def test_scenario6_renumber_hole(self):
        """جابه‌جایی اشتباهِ ردیف‌های کانال → خطای سخت در solve؛ اصلاح با
        مرجعِ سوراخ پایدار → اتصال‌ها سالم و ویرایش به‌صورت بازنگری تازه ماند."""
        from geometry.services import save_revision, draft_revision, \
            approved_revision
        import copy as _copy
        # جریان طراح: تأیید آیتم‌های مبهم بوت‌استرپ + فعال‌سازی (§۱۲)
        from geometry.dbtests._helpers import approve_all_blueprint_items
        approve_all_blueprint_items(self.p)      # نسخهٔ سالم تأیید می‌شود
        doc = _copy.deepcopy(self.doc)
        # پس از اصلاح تطبیق بارکد (فاز ۱)، وادارها با پیشوند بارکد
        # تطبیق می‌خورند و «پیشنهادی»‌اند؛ طراح آن‌ها را تأیید کرده تا
        # رفتار «اتصال تأییدشدهٔ ناهم‌راستا = خطای سخت» آزموده شود
        left = next(p for p in doc['parts']
                    if p['role'] == 'panel_v' and 'l_new' in p['id'])
        left['status'] = 'approved'
        for h in left['holes']:
            h['status'] = 'approved'
        for j in doc['joints']:
            if left['id'] in (j['a']['part'], j['b']['part']):
                j['status'] = 'approved'
        # دو اتصال طبقهٔ ثابت در یک وادار با دو ردیف عمقیِ متفاوت
        # (جابه‌جایی ردیف‌ها در سنجهٔ فاصله دیده می‌شود؛ جابه‌جایی چپ/راست
        # نه — کانال امتدادش در راستای پیچ است)
        shelf_js = [j for j in doc['joints'] if j['coord']['expr'] == 'shelf1_y']
        left_js = [j for j in shelf_js if 'l_new' in j['b']['part']]
        self.assertEqual(len(left_js), 3)
        j1, j2 = left_js[0], left_js[1]
        self.assertNotEqual(j1['a']['hole'], j2['a']['hole'])
        # کارگاه ردیف‌های جلو/وسط را جابه‌جا شماره‌گذاری کرده: هر دو خراب
        # (r84: سوراخ اصلی و فهرست سوراخ‌های سر با هم عوض می‌شوند —
        # schema می‌خواهد hole عضو holes باشد)
        j1['a']['hole'], j2['a']['hole'] = j2['a']['hole'], j1['a']['hole']
        j1['a']['holes'], j2['a']['holes'] = j2['a']['holes'], j1['a']['holes']
        broken = solve(doc)
        # اتصال «تأییدشده» که ناهم‌راستا شود = خطای سخت (نه هشدار) —
        # موتور صادقانه اجازه نمی‌دهد شماره‌گذاری خراب بی‌صدا بماند
        self.assertFalse(broken['ok'])
        self.assertTrue(any('هم‌راستا نیست' in e['message']
                            for e in broken['errors']))
        for j in broken['joints']:
            if j['id'] in (j1['id'], j2['id']):
                self.assertFalse(j['ok'], j['id'])
                self.assertGreater(j['dist_mm'], 200.0)   # گام ردیف ≈ ۲۵۳
        # طراح اصلاح می‌کند (همان جابه‌جایی برعکس) — بازنگری تازه
        j1['a']['hole'], j2['a']['hole'] = j2['a']['hole'], j1['a']['hole']
        j1['a']['holes'], j2['a']['holes'] = j2['a']['holes'], j1['a']['holes']
        j1['origin'] = j2['origin'] = 'manual'
        save_revision(self.p, doc, origin='manual')
        fixed = solve(draft_revision(self.p).data)
        for j in fixed['joints']:
            if j['id'] in (j1['id'], j2['id']):
                self.assertTrue(j['ok'], j)
                self.assertLessEqual(j['dist_mm'], 0.01)
        # نسخهٔ تأییدشدهٔ قدیمی دست‌نخورده (اصلاح هنوز تأیید نشده)
        old = solve(approved_revision(self.p).data)
        self.assertTrue(all(j['ok'] for j in old['joints']))

    # ── سناریوهای ۹/۱۰ در سطح هسته: تعداد و فاصلهٔ طبقات ──────────
    def test_shelf_count_and_spacing_core(self):
        doc = {
            'schema_version': 1,
            'params': [
                {'key': 'W', 'expr': 800, 'min': 400, 'max': 1200, 'body': 'W'},
                {'key': 'H', 'expr': 1600, 'min': 800, 'max': 2400, 'body': 'H'},
                {'key': 'D', 'expr': 500, 'min': 300, 'max': 800, 'body': 'D'},
                {'key': 'n_shelf', 'expr': 3, 'min': 0, 'max': 8, 'count': True},
                {'key': 'gap', 'expr': 300, 'min': 100, 'max': 600},
            ],
            'parts': [
                {'id': 'p_side_l', 'name': 'وادار چپ', 'role': 'panel_v',
                 'size': {'L': 'H', 'Wd': 500, 'T': 16},
                 'anchor': {'kind': 'side', 'side': 'left'}},
                {'id': 'p_side_r', 'name': 'وادار راست', 'role': 'panel_v',
                 'size': {'L': 'H', 'Wd': 500, 'T': 16},
                 'anchor': {'kind': 'side', 'side': 'right'}},
                {'id': 'p_shelf', 'name': 'طبقه', 'role': 'shelf',
                 'qty': 'n_shelf',
                 'size': {'L': 'W - 32', 'Wd': 480, 'T': 16},
                 'anchor': {'kind': 'plane',
                            'pos': {'x': 'W/2', 'y': '200 + i*gap',
                                    'z': 'D/2'}},
                 'orient': {'u': [1, 0, 0], 'v': [0, 0, -1], 'n6': [0, 1, 0]}},
            ],
            'joints': [], 'constraints': [],
        }
        # تعداد طبقه: ۳ → ۵ (سناریوی ۱۰)
        r3 = solve(doc, {'n_shelf': 3})
        r5 = solve(doc, {'n_shelf': 5})
        self.assertTrue(r3['ok'] and r5['ok'], (r3['errors'], r5['errors']))
        self.assertEqual(len([i for i in r5['instances']
                              if i['part'] == 'p_shelf']), 5)
        ys5 = sorted(i['pos'][1] for i in r5['instances']
                     if i['part'] == 'p_shelf')
        self.assertEqual(ys5, [200.0, 500.0, 800.0, 1100.0, 1400.0])
        # فاصلهٔ طبقات: gap ۳۰۰ → ۴۵۰ (سناریوی ۹)
        r9 = solve(doc, {'n_shelf': 3, 'gap': 450})
        ys9 = sorted(i['pos'][1] for i in r9['instances']
                     if i['part'] == 'p_shelf')
        self.assertEqual(ys9, [200.0, 650.0, 1100.0])


@override_settings(DR_SOURCE_DIR=str(FIX / 'dayan32'))
class ProvenanceAndProbeTest(TestCase):
    """§۵-۱ مأموریت — منشأ/اطمینان هر قاعده + کاوش کنترل‌شدهٔ قواعد.

    هر رابطهٔ استخراج‌شده با منشأ (joint-derived/pattern) و میزان اطمینان
    ثبت می‌شود؛ قواعد اثبات‌ناپذیر (عدد خام) به‌عنوان پیشنهاد بررسی دستی
    فهرست می‌شوند؛ قواعد در اندازه‌های مجاور (W±δ/H±δ/D±δ) کاوش می‌شوند —
    اندازه‌گیری، نه حدس."""

    def setUp(self):
        self.p = _product(['melamin.CUT', '3mm.CUT'], 'dayan32',
                         'param-prov')
        self.report, self.errors = bootstrap_product_blueprint(self.p)
        self.summary = self.report['parametrize']

    def test_rules_have_source_and_confidence(self):
        rules = self.summary.get('rules') or []
        self.assertGreater(len(rules), 20)
        for r in rules:
            self.assertIn(r['source'], ('joint-derived', 'pattern'))
            self.assertIn(r['confidence'], ('high', 'med'))
            self.assertTrue(r.get('expr'))
        # سازوکار اتصال §۷-۱ (قلب حفظ اتصال) = اطمینان بالا
        sources = {r['source'] for r in rules}
        self.assertIn('joint-derived', sources)
        self.assertIn('pattern', sources)
        high = [r for r in rules if r['confidence'] == 'high']
        self.assertTrue(all(r['source'] == 'joint-derived' for r in high))

    def test_unprovable_values_listed_for_manual_review(self):
        """لنگرهای عددی باقی‌مانده (طبقه‌های شناور/کشو) صادقانه فهرست
        می‌شوند: با تغییر ابعاد جابه‌جا نمی‌شوند — تصمیم با طراح است."""
        review = self.summary.get('needs_review') or []
        self.assertGreater(len(review), 5)
        for it in review:
            self.assertTrue(it.get('reason'))
        fields = {it['field'] for it in review}
        self.assertIn('anchor', fields)

    def test_probes_measure_nearby_sizes(self):
        """کاوش کنترل‌شده: حل در اندازه‌های مجاور + داوری اتصال‌ها.

        دایان۳۲ در جهت بزرگ‌شدن سالم است (مکانیزم اتصال‌ها دنبال بدنه
        می‌روند)؛ در جهت کوچک‌شدن، سوراخ‌های ثابت پشت از بدنه بیرون
        می‌زنند — این واقعیت داده است و کاوش آن را صریح می‌کند، نه پنهان."""
        probes = self.summary.get('probes') or {}
        self.assertIn('H+100', probes)
        self.assertIn('W+50', probes)
        for tag in ('H+100', 'W+50', 'D+50'):
            self.assertTrue(probes[tag]['ok'],
                            f'{tag}: {probes[tag]["errors"]}')
            self.assertEqual(probes[tag]['bad_joints'], [])
        # جهت کوچک‌شوند: داده واقعاً اجازه نمی‌دهد — گزارش صادقانه
        self.assertFalse(probes['H-100']['ok'])
        self.assertTrue(any('بیرون بدنه' in e['message']
                            for e in probes['H-100']['errors']))


@override_settings(DR_SOURCE_DIR=str(FIX / 'laundry'))
class LaundryParametrizeTest(TestCase):
    """لاندری باکس — محصول با درب جزئی: استخراج باید صادقانه «نه» بگوید."""

    def setUp(self):
        self.p = _product(['melamin.CUT'], 'laundry', 'param-laundry')
        self.report, self.errors = bootstrap_product_blueprint(self.p)
        self.doc = draft_revision(self.p).data
        _, self.schema_errors = validate_blueprint(self.doc)
        self.res0 = solve(self.doc)

    def test_schema_clean_and_solved(self):
        self.assertEqual(self.schema_errors, [])
        self.assertTrue(self.res0['ok'], self.res0['errors'])

    def test_default_regression(self):
        raw, doc = _raw_and_param(self.p)
        r_raw, r_par = solve(raw), solve(doc)
        self.assertEqual(len(r_par['instances']), len(r_raw['instances']))
        for a, b in zip(sorted(r_par['instances'], key=lambda i: i['id']),
                        sorted(r_raw['instances'], key=lambda i: i['id'])):
            for k in range(3):
                self.assertAlmostEqual(a['pos'][k], b['pos'][k], places=1)
                self.assertAlmostEqual(a['size'][k], b['size'][k], places=1)

    def test_door_partial_height_refused(self):
        """درب ۶۲۱میلی برابر H-plinth نیست → قاعدهٔ ارتفاع نگیرد (عدد بماند)."""
        door = next(p for p in self.doc['parts'] if p['role'] == 'door')
        self.assertNotEqual(door['size']['L'], 'H - plinth')
        self.assertNotEqual(door['anchor'].get('pos', {}).get('y'),
                            'plinth + (H - plinth)/2')

    def test_body_rules_extracted(self):
        for pd in (p for p in self.doc['parts'] if p['role'] == 'panel_v'):
            # وادارِ بی‌شیار لاندری: u=عمق، v=ارتفاع → L='D' و Wd='H'
            self.assertEqual(pd['size']['L'], 'D')
            self.assertEqual(pd['size']['Wd'], 'H')
        top = next(p for p in self.doc['parts'] if p['role'] == 'top')
        self.assertEqual(top['anchor']['pos']['y'], 'H - thick/2')
        shelf_fixed = next(p for p in self.doc['parts']
                           if p['role'] == 'shelf'
                           and p['anchor']['kind'] == 'joint')
        # فریم طبقهٔ لاندری ترانه است: u=عمق → L='D-20' و Wd='W-2*thick'
        self.assertEqual(shelf_fixed['size']['L'], 'D - 20')
        self.assertEqual(shelf_fixed['size']['Wd'], 'W - 2*thick')
        s = self.report['parametrize']
        self.assertEqual(len(s['shelf_params']), 1)

    def test_height_1900_to_2100(self):
        res = solve(self.doc, {'H': 2100})
        self.assertTrue(res['ok'], res['errors'])
        top = next(i for i in res['instances'] if i['role'] == 'top')
        self.assertEqual(top['pos'][1], 2092.0)
        self.assertTrue(all(j['ok'] for j in res['joints']),
                        [j['id'] for j in res['joints'] if not j['ok']])

    def test_depth_400_to_420(self):
        res = solve(self.doc, {'D': 420})
        self.assertTrue(res['ok'], res['errors'])
        shelf = next(i for i in res['instances']
                     if i['role'] == 'shelf' and i['anchor']['kind'] == 'joint')
        self.assertEqual(shelf['L'], 400.0)             # D - 20 (بُعد عمق = L)
        self.assertTrue(all(j['ok'] for j in res['joints']),
                        [j['id'] for j in res['joints'] if not j['ok']])


if __name__ == '__main__':
    import unittest
    unittest.main()
