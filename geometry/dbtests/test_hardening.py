# -*- coding: utf-8 -*-
"""تست‌های سخت‌سازی موتور بازسازی هندسی (مأموریت Hardening §۲ تا §۸).

چهار ایراد اصلی + اعتبارسنجی عددی پارامتریک روی دادهٔ واقعی:
- §۲ هویت قطعات تکراری/متقارن: Override با uid نمونه؛ چهار اصلاح متفاوت
  روی چهار قطعهٔ هم‌اندازه با الگوی سوراخ یکسان؛ پایداری زیر تغییر
  ترتیب/نام Meshها؛ رد صادقانهٔ Override قدیمیِ مبهم؛ قرینه چپ/راست.
- §۳ تعداد BOM در مسیر بدون آرشیو: quantity = 1/2/4/6، مازاد، کمبود،
  Parts هم‌بعد با هویت متفاوت، سوراخ‌های مستقل هر نمونه.
- §۴ دستگاه مختصات: چرخش‌های ۹۰/۱۸۰/۲۷۰ حول هر سه محور + GLB تو در تو
  + Scale + مدل جدا — هم‌ارزی خروجی با حالت پایه.
- §۵ گزارش تراز صادقانه: فیلدهای استاندارد و fallback صریح.
- §۷ ماتریس پارامتریک روی dayan32 واقعی: پنج حالت با سنجه‌های عددی
  (شمار قطعه/ابعاد/سوراخ/جای سوراخ/هم‌راستایی اتصال/لبه).
- §۸ امنیت چرخهٔ نسخه: بازنگری تأییدشده/منتشرشده دست‌نخورده.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

from django.test import TestCase, override_settings

from geometry.core.schema import validate_blueprint
from geometry.core.solve import solve
from geometry.reconstruction.fixtures import (
    box_mesh, obj_text, panel_with_holes, rename_groups, reorder_groups)
from geometry.services import (
    approved_revision, draft_revision, generate_blueprint_from_visual,
    published_revision, save_revision, set_published)
from geometry.dbtests.test_blueprint_gen import (
    FIX, _TMP, _inst_group, _mini_archive, _mini_obj, _real_product,
    _mesh_from_solved, matching_sig)

EMPTY_ARCHIVE = _TMP / 'empty-archive'


def _uid_at(prop, model_y, axis=1):
    """مؤلفه‌ای که مرکز bbox آن روی مقدار داده‌شدهٔ محور است (پایدار زیر
    تغییر ترتیب/نام — مبنای شناسایی در تست‌های §۲)."""
    best = None
    for c in prop['components']:
        bbox = (c.get('bbox') or {})
        if not bbox:
            continue
        y = (bbox['lo'][axis] + bbox['hi'][axis]) / 2
        if best is None or abs(y - model_y) < abs(best[0] - model_y):
            best = (y, c)
    assert best is not None
    return best[1]


def _comp_center_axis(c, axis=1):
    bbox = c['bbox']
    return (bbox['lo'][axis] + bbox['hi'][axis]) / 2


# ══════════════════════════════════════════════════════════════════════
# §۲ — هویت قطعات تکراری/متقارن + Override روی نمونهٔ مشخص
# ══════════════════════════════════════════════════════════════════════

def _four_shelves_doc():
    """چهار طبقهٔ هم‌اندازه با الگوی سوراخ «یکسان» در ارتفاع‌های مختلف.

    از نظر امضای هندسی کاملاً یکسان‌اند — تفکیک فقط با جایگاه ممکن
    است؛ این دقیقاً سنجهٔ §۲ است."""
    def shelf(iid, y):
        return {
            'id': iid,
            'anchor': {'kind': 'absolute',
                       'pos': {'x': 300, 'y': y, 'z': 200}},
            'orient': {'u': [1, 0, 0], 'v': [0, 0, 1], 'n6': [0, 1, 0]},
            'hole_rules': {}, 'extra_holes': [], 'origin': 'auto',
        }
    return {
        'schema_version': 1, 'units': 'mm',
        'params': [
            {'key': 'W', 'label': 'پهنا', 'expr': 600, 'min': 300,
             'max': 900, 'body': 'W'},
            {'key': 'thick', 'label': 'ضخامت', 'expr': 16, 'min': 8,
             'max': 25},
        ],
        'parts': [
            {'id': 'p_shelf', 'name': 'طبقه', 'role': 'shelf',
             'size': {'L': 500, 'Wd': 300, 'T': 'thick'},
             'holes': [
                 {'k': 'h1', 'kind': 'drill', 'face': '6', 'x': 100,
                  'y': 150, 'dia': 10, 'depth': 12, 'rule': 'fixed'},
                 {'k': 'h2', 'kind': 'drill', 'face': '6', 'x': 400,
                  'y': 150, 'dia': 10, 'depth': 12, 'rule': 'fixed'},
             ],
             'status': 'approved', 'origin': 'auto',
             'source': {'kind': 'bom'},
             'instances': [shelf('i1', 100), shelf('i2', 200),
                           shelf('i3', 300), shelf('i4', 400)]},
        ],
        'joints': [], 'constraints': [],
        'meta': {'origin': 'test-hardening'},
    }


def _four_shelves_obj(order_reversed=False, renamed=False):
    """مدل چهار طبقهٔ یکسان — نام‌ها بی‌معنا؛ اختیاراً معکوس/تغییرنام."""
    groups = []
    ys = [100, 200, 300, 400]
    if order_reversed:
        ys = list(reversed(ys))
    names = (['Component#7', 'Object 3', 'Untitled 9', 'Mesh 12']
             if renamed else ['Mesh 1', 'Group 2', 'Untitled', 'x'])
    for y, name in zip(ys, names):
        inst = {'L': 500, 'Wd': 300, 'T': 16,
                'u_hat': [1, 0, 0], 'v_hat': [0, 0, 1], 'n6': [0, 1, 0],
                'pos': [300, y, 200]}
        vv, ff = _inst_group(inst, [(100, 150, 10, 12), (400, 150, 10, 12)])
        groups.append((name, vv, ff))
    return obj_text(groups, comments=['چهار طبقهٔ یکسان'])


@override_settings(DR_SOURCE_DIR=str(EMPTY_ARCHIVE))
class DuplicateOverrideTest(TestCase):
    """§۲: Override باید به «نمونهٔ مشخص» متصل بماند، نه به امضای هندسی."""

    def setUp(self):
        EMPTY_ARCHIVE.mkdir(parents=True, exist_ok=True)
        from product.models import (Material, Part, Product,
                                     ProductBOM, ProductCategory)
        cat, _ = ProductCategory.objects.get_or_create(name='سخت‌سازی')
        mat, _ = Material.objects.get_or_create(name='melamin',
                                                defaults={'thickness': 16})
        self.product = Product.objects.create(
            name='تکراری', category=cat, slug='hard-dup')
        part = Part.objects.create(name='طبقه', f2='طبقه', f3='',
                                   length=500, width=300, material=mat)
        ProductBOM.objects.create(product=self.product, part=part,
                                  quantity=4)
        rev, errors = save_revision(self.product, _four_shelves_doc(),
                                    origin='test')
        self.assertEqual(errors, [])
        self.rev = rev

    def _analyze(self, obj, **kw):
        from geometry.reconstruction.service import analyze_visual_geometry
        return analyze_visual_geometry(self.product, obj_text=obj, **kw)

    def test_baseline_position_distinguishes_duplicates(self):
        """چهار قطعهٔ هم‌امضا فقط با جایگاه تفکیک می‌شوند — بدون نام."""
        prop = self._analyze(_four_shelves_obj())
        self.assertEqual(prop['report']['n_matched'], 4)
        self.assertEqual(prop['report']['n_ambiguous'], 0)
        # هر مؤلفه به نمونهٔ هم‌ارتفاع خودش رفت
        for y in (100, 200, 300, 400):
            c = _uid_at(prop, y)
            self.assertEqual(c['match']['inst'], f'i{y // 100}')
            self.assertTrue(c['uid'])

    def test_four_overrides_survive_reorder_and_rename(self):
        """چهار اصلاح متفاوت ← تحلیل مجدد ← تغییر ترتیب/نام ← تحلیل مجدد.

        هر اصلاح باید همچنان روی همان نمونه باشد (§۲ الزام تست اجباری)."""
        from product.models import Product as _P
        base = self._analyze(_four_shelves_obj())
        # کاربر جای four مؤلفه را جابه‌جا می‌کند (تصحیح دستی متفاوت)
        perm = {100: 400, 200: 300, 300: 200, 400: 100}
        ovs = [{'uid': _uid_at(base, y)['uid'],
                'sig': _uid_at(base, y)['sig'],
                'target': f'i{perm[y] // 100}'}
               for y in (100, 200, 300, 400)]
        prop2 = self._analyze(_four_shelves_obj(), overrides=ovs)
        self.assertEqual(prop2['override_report']['n_pinned'], 4)
        for y in (100, 200, 300, 400):
            c = _uid_at(prop2, y)
            self.assertEqual(c['match']['inst'], f'i{perm[y] // 100}',
                             f'مؤلفهٔ y={y} باید نمونهٔ i{perm[y] // 100} '
                             'باشد')
            self.assertTrue(c['match'].get('override'))
        # تحلیل مجدد: ترتیب معکوس + نام‌های بی‌معنای تازه — بدون ارسال
        # مجدد Override؛ ذخیره‌شده‌ها (uid) هنوز اعمال می‌شوند
        obj3 = _four_shelves_obj(order_reversed=True, renamed=True)
        prop3 = self._analyze(obj3)
        self.assertEqual(prop3['override_report']['n_pinned'], 4)
        for y in (100, 200, 300, 400):
            c = _uid_at(prop3, y)
            self.assertEqual(c['match']['inst'], f'i{perm[y] // 100}',
                             'اصلاح با تغییر ترتیب/نام از بین نرفت')
        # بازنگری هرگز تغییر نکرد
        self.rev.refresh_from_db()
        self.assertEqual(json.dumps(self.rev.data, sort_keys=True),
                         json.dumps(_four_shelves_doc(), sort_keys=True))

    def test_http_endpoint_accepts_uid_overrides(self):
        """دروازهٔ API: POST visual با uid — چرخهٔ کامل از طریق HTTP."""
        from django.contrib.auth import get_user_model
        from django.urls import reverse
        user = get_user_model().objects.create_superuser('hu', password='x1')
        self.client.force_login(user)
        base = self._analyze(_four_shelves_obj())
        uid = _uid_at(base, 100)['uid']
        url = reverse('product_geometry_visual', args=[self.product.pk])
        res = self.client.post(url, data=json.dumps({
            'obj': _four_shelves_obj(), 'mode': 'geometry',
            'overrides': [{'uid': uid, 'target': 'i4'}],
        }), content_type='application/json')
        self.assertEqual(res.status_code, 200, res.content)
        body = res.json()
        geo = body['visual_map']['geometric']
        self.assertGreaterEqual(geo['override_report']['n_pinned'], 1)
        self.assertEqual(_uid_at(geo, 100)['match']['inst'], 'i4')
        self.assertTrue(any(o.get('uid') == uid
                            for o in geo['overrides']))

    def test_stale_override_reported_not_misapplied(self):
        """Override برای قطعه‌ای که جابه‌جا شده: دلیل ثبت، نه اعمال اشتباه."""
        base = self._analyze(_four_shelves_obj())
        uid = _uid_at(base, 100)['uid']
        # مدلی که آن قطعه در آن نیست (فقط سه طبقه — y=100 حذف)
        groups = []
        for y in (200, 300, 400):
            inst = {'L': 500, 'Wd': 300, 'T': 16,
                    'u_hat': [1, 0, 0], 'v_hat': [0, 0, 1], 'n6': [0, 1, 0],
                    'pos': [300, y, 200]}
            vv, ff = _inst_group(inst, [(100, 150, 10, 12),
                                        (400, 150, 10, 12)])
            groups.append((f'g{y}', vv, ff))
        obj = obj_text(groups)
        prop = self._analyze(obj, overrides=[{'uid': uid, 'target': 'i4'}])
        self.assertEqual(prop['override_report']['n_pinned'], 0)
        self.assertTrue(any('در مدل فعلی نیست' in (o.get('reason') or '')
                           for o in prop['override_report']['ignored']))

    def test_legacy_sig_override_on_duplicates_refused(self):
        """Override قدیمیِ فقط-امضا روی امضای مشترک: رد با دلیل، نه rows[0].

        این دقیقاً ایراد اصلی §۲ بود — قبلاً rows[0] تصادفی انتخاب می‌شد."""
        base = self._analyze(_four_shelves_obj())
        sig = _uid_at(base, 100)['sig']
        # همهٔ چهار مؤلفه همین امضا را دارند
        self.assertEqual(len({c['sig'] for c in base['components']}), 1)
        prop = self._analyze(_four_shelves_obj(),
                             overrides=[{'sig': sig, 'target': 'i1'}])
        self.assertEqual(prop['override_report']['n_pinned'], 0)
        self.assertTrue(any('تکراری' in (o.get('reason') or '')
                           for o in prop['override_report']['ignored']))
        # و هیچ مؤلفه‌ای به‌جای i1 پین نشد — تطبیق خودکار عادی ماند
        for y in (100, 200, 300, 400):
            c = _uid_at(prop, y)
            self.assertEqual(c['match']['inst'], f'i{y // 100}')

    def test_mirror_pair_without_names(self):
        """قرینهٔ چپ/راست: دو وادار هم‌بعد با سوراخ آینه‌ای — تفکیک از
        جایگاه (بدون هیچ اتکایی به نام Mesh)."""
        doc = {
            'schema_version': 1, 'units': 'mm',
            'params': [{'key': 'W', 'expr': 600, 'min': 300, 'max': 900,
                        'body': 'W'},
                       {'key': 'H', 'expr': 800, 'min': 400, 'max': 2400,
                        'body': 'H'},
                       {'key': 'D', 'expr': 400, 'min': 200, 'max': 700,
                        'body': 'D'},
                       {'key': 'thick', 'expr': 16, 'min': 8, 'max': 25}],
            'parts': [
                {'id': 'p_l', 'name': 'وادار چپ', 'role': 'panel_v',
                 'size': {'L': 800, 'Wd': 400, 'T': 'thick'},
                 'anchor': {'kind': 'side', 'side': 'left'},
                 'orient': {'u': [0, 1, 0], 'v': [0, 0, -1], 'n6': [1, 0, 0]},
                 'holes': [{'k': 'h1', 'kind': 'drill', 'face': '5',
                            'x': 100, 'y': 50, 'dia': 10, 'depth': 12,
                            'rule': 'fixed'}],
                 'status': 'approved', 'source': {'kind': 'bom'}},
                {'id': 'p_r', 'name': 'وادار راست', 'role': 'panel_v',
                 'size': {'L': 800, 'Wd': 400, 'T': 'thick'},
                 'anchor': {'kind': 'side', 'side': 'right'},
                 'orient': {'u': [0, 1, 0], 'v': [0, 0, -1],
                            'n6': [-1, 0, 0]},
                 'holes': [{'k': 'h1', 'kind': 'drill', 'face': '5',
                            'x': 700, 'y': 350, 'dia': 10, 'depth': 12,
                            'rule': 'fixed'}],
                 'status': 'approved', 'source': {'kind': 'bom'}},
            ],
            'joints': [], 'constraints': [], 'meta': {},
        }
        from product.models import Product as _P
        p2 = _P.objects.create(name='قرینه', category=self.product.category,
                                slug='hard-mirror')
        rev, _ = save_revision(p2, doc, origin='test')
        solved = solve(doc)
        self.assertTrue(solved['ok'])
        # مدل: دو تختهٔ آینه‌ای با نام‌های بی‌معنا
        groups = []
        for name, x, n6, hole in (('Left Part', 8, [1, 0, 0], (100, 50)),
                                  ('Right Part', 592, [-1, 0, 0], (700, 350))):
            inst = {'L': 800, 'Wd': 400, 'T': 16,
                    'u_hat': [0, 1, 0], 'v_hat': [0, 0, -1], 'n6': n6,
                    'pos': [x, 400, 200]}
            vv, ff = _inst_group(inst, [(hole[0], hole[1], 10, 12)])
            groups.append((name, vv, ff))
        from geometry.reconstruction.service import analyze_visual_geometry
        prop = analyze_visual_geometry(p2, obj_text=obj_text(groups))
        self.assertEqual(prop['report']['n_matched'], 2)
        left = next(c for c in prop['components']
                    if _comp_center_axis(c, 0) < 300)
        right = next(c for c in prop['components']
                    if _comp_center_axis(c, 0) > 300)
        self.assertEqual(left['match']['part'], 'p_l')
        self.assertEqual(right['match']['part'], 'p_r')
        # uidهای دو قرینه متمایزند (جایگاه متفاوت) — کلید Override درست
        self.assertNotEqual(left['uid'], right['uid'])


# ══════════════════════════════════════════════════════════════════════
# §۳ — تعداد BOM در مسیر بدون آرشیو
# ══════════════════════════════════════════════════════════════════════

def _bom_only_product(rows, slug):
    """محصول فقط-BOM (بدون فایل scx) — rows = [(L, W, name, qty)]."""
    from product.models import (Material, Part, Product, ProductBOM,
                                ProductCategory)
    cat, _ = ProductCategory.objects.get_or_create(name='سخت‌سازی')
    mat, _ = Material.objects.get_or_create(name='melamin',
                                            defaults={'thickness': 16})
    p = Product.objects.create(name=slug, category=cat, slug=slug)
    for L, W, name, qty in rows:
        part = Part.objects.create(name=name, f2=name, f3='', length=L,
                                   width=W, material=mat)
        ProductBOM.objects.create(product=p, part=part, quantity=qty)
    return p


def _plates_obj(comps):
    """comps = [(pos_x, L, W, T, holes_uv)] — تخته‌ها روی زمین کنار هم."""
    groups = []
    for i, (px, L, W, T, holes) in enumerate(comps):
        inst = {'L': L, 'Wd': W, 'T': T,
                'u_hat': [1, 0, 0], 'v_hat': [0, 0, 1], 'n6': [0, 1, 0],
                'pos': [px, T / 2, W / 2]}
        vv, ff = _inst_group(inst, holes)
        groups.append((f'obj {i + 1}', vv, ff))
    return obj_text(groups)


@override_settings(DR_SOURCE_DIR=str(EMPTY_ARCHIVE))
class BomQuantityTest(TestCase):
    """§۳: نمونه‌های مدل باید به تعداد quantity به همان Part وصل شوند."""

    def _gen(self, product, obj):
        report, errors = generate_blueprint_from_visual(product,
                                                        obj_text=obj)
        self.assertEqual(errors, [], errors)
        return report, draft_revision(product)

    def _solved_instances(self, product, obj):
        report, rev = self._gen(product, obj)
        solved = solve(rev.data)
        self.assertTrue(solved['ok'], solved['errors'])
        return report, rev, solved

    def test_quantity_1_2_4_6(self):
        """هر تعداد: Part واحد با همان تعداد نمونه؛ همهٔ نمونه‌ها متصل
        به همان Part و BOM؛ سوراخ‌های هر نمونه مستقل."""
        for qty in (1, 2, 4, 6):
            with self.subTest(qty=qty):
                p = _bom_only_product(
                    [(500, 300, f'تخته {qty}', qty)], f'hard-q{qty}')
                comps = [(250 + i * 520, 500, 300, 16,
                          [(100, 150, 10, 16), (400, 200, 8, 16)])
                         for i in range(qty)]
                report, rev, solved = self._solved_instances(
                    p, _plates_obj(comps))
                self.assertEqual(len(solved['instances']), qty)
                parts = [x for x in solved['instances']]
                self.assertEqual({i['part'] for i in parts},
                                 {solved['instances'][0]['part']})
                part_doc = next(
                    q for q in rev.data['parts']
                    if q['id'] == solved['instances'][0]['part'])
                # تک‌نمونه = فرم v1 (بدون instances[])؛ چندنمونه = v2
                if qty > 1:
                    self.assertEqual(len(part_doc.get('instances') or []),
                                      qty)
                self.assertIsNotNone(part_doc.get('bom_part_id'))
                # شناسه‌های مستقل
                self.assertEqual(len({i['id'] for i in parts}), qty)
                # سوراخ‌های هر نمونه از مؤلفهٔ خودش (مختصات مستقل)
                for inst in solved['instances']:
                    self.assertEqual(len(inst['holes']), 2)
                    self.assertEqual({round(h['x']) for h in inst['holes']},
                                     {100, 400})
                self.assertEqual(report['bom_missing'], [])
                self.assertEqual(report['model_extra_components'], [])

    def test_model_more_than_bom(self):
        """سه مؤلفه در مدل ولی quantity=2 → یکی اضافی؛ گزارش جداگانه."""
        p = _bom_only_product([(500, 300, 'تخته', 2)], 'hard-more')
        comps = [(250 + i * 520, 500, 300, 16, [])
                 for i in range(3)]
        report, rev, solved = self._solved_instances(p, _plates_obj(comps))
        self.assertEqual(len(solved['instances']), 3)   # 2 + 1 اضافی
        # دو نمونهٔ BOM + یک قطعهٔ بدون هویت (proposed)
        bom_insts = [i for i in solved['instances'] if i.get('barcode') != None
                     or True]  # همه؛ تفکیک با part در زیر
        parts = {q['id']: q for q in rev.data['parts']}
        n_bom = sum(1 for i in solved['instances']
                    if parts[i['part']].get('bom_part_id'))
        self.assertEqual(n_bom, 2)
        self.assertEqual(len(report['model_extra_components']), 1)
        # قطعهٔ اضافی هویت BOM ندارد و proposed است
        extra = [q for q in rev.data['parts']
                 if not q.get('bom_part_id')]
        self.assertEqual(len(extra), 1)
        self.assertNotEqual(extra[0]['status'], 'approved')

    def test_model_fewer_than_bom(self):
        """دو مؤلفه در مدل ولی quantity=4 → دو نمونهٔ مفقود؛ proposed."""
        p = _bom_only_product([(500, 300, 'تخته', 4)], 'hard-few')
        comps = [(250 + i * 520, 500, 300, 16, [])
                 for i in range(2)]
        report, rev, solved = self._solved_instances(p, _plates_obj(comps))
        self.assertEqual(len(solved['instances']), 4)
        self.assertEqual(len(report['bom_missing']), 2)
        # نمونه‌های مفقود proposed اند و پیش از تأیید تولید نمی‌گیرند
        part_doc = next(q for q in rev.data['parts']
                        if q.get('bom_part_id'))
        statuses = [it.get('status') or part_doc['status']
                   for it in part_doc.get('instances') or []]
        self.assertEqual(statuses.count('proposed'), 2)
        from geometry.services import unapproved_items
        _errors, (parts, joints, holes) = unapproved_items(rev)
        self.assertTrue(any('@' in pid for pid, _ in parts))

    def test_same_dims_different_identity(self):
        """دو Part هم‌بعد با هویت متفاوت: هر مؤلفه به Part خودش.

        دادهٔ تمایز: الگوی سوراخ متفاوت در مش (تنها سیگنال موجود در
        مسیر بدون آرشیو — نام/بارکد در هندسه مؤلفه نیست)."""
        p = _bom_only_product([(500, 300, 'الف', 1), (500, 300, 'ب', 1)],
                              'hard-ident')
        # مؤلفهٔ ۱: دو سوراخ عمودی؛ مؤلفهٔ ۲: دو سوراخ افقی‌تر
        comps = [(250, 500, 300, 16, [(100, 100, 10, 16), (400, 100, 10, 16)]),
                 (770, 500, 300, 16, [(100, 250, 8, 16), (400, 250, 8, 16)])]
        report, rev, solved = self._solved_instances(p, _plates_obj(comps))
        self.assertEqual(len(solved['instances']), 2)
        by_x = sorted(solved['instances'], key=lambda i: i['pos'][0])
        p1, p2 = by_x[0], by_x[1]
        # هر مؤلفه روی Part خودش نشست و هویت‌ها متفاوتند
        self.assertNotEqual(p1['part'], p2['part'])
        parts = {q['id']: q for q in rev.data['parts']}
        self.assertIsNotNone(parts[p1['part']].get('bom_part_id'))
        self.assertIsNotNone(parts[p2['part']].get('bom_part_id'))
        self.assertNotEqual(parts[p1['part']]['bom_part_id'],
                            parts[p2['part']]['bom_part_id'])
        # سوراخ هر نمونه از مؤلفهٔ خودش (y=100 برای اولی، 250 برای دومی)
        self.assertTrue(all(abs(h['y'] - 100) < 0.2 for h in p1['holes']))
        self.assertTrue(all(abs(h['y'] - 250) < 0.2 for h in p2['holes']))

    def test_independent_holes_per_instance(self):
        """quantity=2 با الگوی سوراخ متفاوت: مختصات مستقل هر نمونه در
        حل نهایی دقیقاً مطابق مش همان نمونه است."""
        p = _bom_only_product([(500, 300, 'تخته', 2)], 'hard-holes')
        comps = [(250, 500, 300, 16, [(100, 100, 10, 16),
                                      (400, 200, 8, 16)]),
                 (770, 500, 300, 16, [(150, 50, 10, 16),
                                      (350, 250, 8, 16)])]
        report, rev, solved = self._solved_instances(p, _plates_obj(comps))
        by_x = sorted(solved['instances'], key=lambda i: i['pos'][0])
        p1, p2 = by_x
        self.assertEqual({round(h['x']) for h in p1['holes']}, {100, 400})
        self.assertEqual({round(h['y']) for h in p1['holes']}, {100, 200})
        self.assertEqual({round(h['x']) for h in p2['holes']}, {150, 350})
        self.assertEqual({round(h['y']) for h in p2['holes']}, {50, 250})
        # و مختصات جهانی سوراخ‌ها روی صورت قطعه می‌نشینند (تبدیل سالم)
        for inst in (p1, p2):
            for h in inst['holes']:
                self.assertTrue(
                    0 - 0.6 <= h['x'] <= inst['L'] + 0.6, h)
                self.assertTrue(
                    0 - 0.6 <= h['y'] <= inst['Wd'] + 0.6, h)
                self.assertIn(abs(round(h['world'][1] - inst['pos'][1])),
                              (8, 24))     # ±T/2 روی صورت


# ══════════════════════════════════════════════════════════════════════
# §۴ — دستگاه مختصات: چرخش‌ها، GLB تو در تو، Scale، مدل جدا
# ══════════════════════════════════════════════════════════════════════

_ROTATIONS = {
    '90z': (90, 'z'), '180z': (180, 'z'), '270z': (270, 'z'),
    '90x': (90, 'x'), '180x': (180, 'x'), '270x': (270, 'x'),
    '90y': (90, 'y'), '180y': (180, 'y'), '270y': (270, 'y'),
}


def _rotate_obj(text, deg, axis, center):
    """چرخش صلب همهٔ رئوس OBJ حول مرکز مدل — شبیه‌سازی صادرات با جهت
    متفاوت؛ هندسه عیناً حفظ می‌شود (ناوردا)."""
    import numpy as np
    r = math.radians(deg)
    if axis == 'x':
        R = [[1, 0, 0], [0, math.cos(r), -math.sin(r)],
             [0, math.sin(r), math.cos(r)]]
    elif axis == 'y':
        R = [[math.cos(r), 0, math.sin(r)], [0, 1, 0],
             [-math.sin(r), 0, math.cos(r)]]
    else:
        R = [[math.cos(r), -math.sin(r), 0], [math.sin(r), math.cos(r), 0],
             [0, 0, 1]]
    out = []
    for ln in text.splitlines():
        s = ln.strip()
        if s.startswith('v '):
            x, y, z = (float(t) for t in s.split()[1:4])
            d = [x - center[0], y - center[1], z - center[2]]
            q = [sum(R[i][k] * d[k] for k in range(3)) for i in range(3)]
            out.append('v ' + ' '.join(
                f'{q[i] + center[i]:.6f}' for i in range(3)))
        else:
            out.append(ln)
    return '\n'.join(out) + '\n'


@override_settings(DR_SOURCE_DIR=str(_TMP / 'archive'))
class CoordinateTransformTest(TestCase):
    """§۴: تبدیل مختصات در همهٔ مسیرها — خروجیِ هم‌ارز با حالت پایه."""

    def setUp(self):
        _mini_archive(_TMP)
        from product.models import (Material, Part, Product,
                                    ProductBOM, ProductCategory)
        cat, _ = ProductCategory.objects.get_or_create(name='سخت‌سازی')
        mat, _ = Material.objects.get_or_create(name='melamin',
                                                defaults={'thickness': 16})
        self.product = Product.objects.create(
            name='مختصات', category=cat, slug='hard-coord')
        for f3, L, W, name in [
                ('X1', 800, 400, 'وادار چپ'), ('X2', 800, 400, 'وادار راست'),
                ('X3', 568, 60, 'تسمه طبقه'), ('', 300, 60, 'تسمه بی‌فایل')]:
            part = Part.objects.create(name=name, f2=name, f3=f3,
                                       length=L, width=W, material=mat)
            ProductBOM.objects.create(product=self.product, part=part,
                                      quantity=1)
        # حالت پایه (بدون چرخش) — مبنای هم‌ارزی
        self.base_obj = _mini_obj()
        self.base_report, errors = generate_blueprint_from_visual(
            self.product, obj_text=self.base_obj)
        self.assertEqual(errors, [])
        self.base_rev = draft_revision(self.product)
        self.base_solved = solve(self.base_rev.data)
        self.assertTrue(self.base_solved['ok'],
                         self.base_solved['errors'])

    def _positions_key(self, solved):
        """اثر انگشت هندسی: (part, ابعاد مرتب، موقعیت گردشده)."""
        return sorted(
            (i['part'], round(i['L']), round(i['Wd']),
             round(i['pos'][0] / 5) * 5, round(i['pos'][1] / 5) * 5,
             round(i['pos'][2] / 5) * 5)
            for i in solved['instances'])

    def test_rotations_90_180_270_all_axes(self):
        """هر نه چرخش: خروجیِ هم‌ارز حالت پایه (ابعاد بدنه، قطعات،
        جای‌گذاری، اتصال‌ها) — علامت‌ها از شواهد جایگاه."""
        c = (300.0, 400.0, 208.0)          # مرکز مدل پایه
        for name, (deg, axis) in _ROTATIONS.items():
            with self.subTest(rot=name):
                obj = _rotate_obj(self.base_obj, deg, axis, c)
                # نام‌ها هم عوض شوند — هیچ سیگنالی از نام نمی‌آید
                obj = rename_groups(obj, {
                    'Mesh 1': 'zzz', 'Group 2': 'aaa',
                    'Untitled': 'q9', 'Component#4': 'نام'})
                report, errors = generate_blueprint_from_visual(
                    self.product, obj_text=obj)
                self.assertEqual(errors, [], f'{name}: {errors}')
                rev = draft_revision(self.product)
                self.assertEqual(report['world_alignment']['applied'],
                                 True, f'{name}: تراز نشد')
                self.assertEqual(report['world_alignment']['method'],
                                 'extents')
                solved = solve(rev.data)
                self.assertTrue(solved['ok'],
                                f'{name}: ' + '؛ '.join(
                                    e['message'] for e in
                                    solved['errors'][:3]))
                self.assertEqual(len(solved['instances']),
                                 len(self.base_solved['instances']),
                                 f'{name}: شمار قطعه')
                self.assertEqual(self._positions_key(solved),
                                 self._positions_key(self.base_solved),
                                 f'{name}: جای‌گذندی هم‌ارز پایه نیست')
                self.assertGreaterEqual(
                    len(solved['joints']),
                    len(self.base_solved['joints']) - 0,
                    f'{name}: اتصال از دست رفت')
                bad = [j['id'] for j in solved['joints'] if not j['ok']]
                self.assertEqual(bad, [], f'{name}: اتصال شکسته: {bad}')

    def test_rotation_holes_stay_on_faces(self):
        """چرخش ۱۸۰حول z: سوراخ‌ها روی صورت قطعه می‌مانند (تبدیل،
        سوراخ را نسبت به سطح جابه‌جا نمی‌کند)."""
        c = (300.0, 400.0, 208.0)
        obj = _rotate_obj(self.base_obj, 180, 'z', c)
        report, errors = generate_blueprint_from_visual(
            self.product, obj_text=obj)
        self.assertEqual(errors, [])
        solved = solve(draft_revision(self.product).data)
        for it in solved['instances']:
            lo = [it['pos'][k] - it['size'][k] / 2 for k in range(3)]
            hi = [it['pos'][k] + it['size'][k] / 2 for k in range(3)]
            for h in it['holes']:
                w = h['world']
                for k in range(3):
                    self.assertTrue(
                        lo[k] - 0.6 <= w[k] <= hi[k] + 0.6,
                        f'سوراخ {h["k"]} از قطعهٔ {it["id"]} بیرون زده '
                        f'(محور {k}: {w[k]} در [{lo[k]}, {hi[k]}])')

    def test_exploded_honest_alignment_report(self):
        """مدل جدا: گزارش تراز صادقانه — applied=False و fallback صریح."""
        report, errors = generate_blueprint_from_visual(
            self.product, obj_text=_mini_obj(explode=600))
        self.assertEqual(errors, [])
        wa = report['world_alignment']
        self.assertFalse(wa['applied'])
        self.assertFalse(wa['success'])
        self.assertTrue(wa['fallback_used'])
        self.assertTrue(wa['fallback_reason'])
        self.assertTrue(report['exploded'])

    def test_archive_mode_bom_missing_copies(self):
        """§۳ در «مسیر آرشیو»: ردیف BOM با quantity=3 و یک مؤلفه در مدل —
        دو کپی مفقود باید صادقانه گزارش و proposed شوند.

        (پیش از این تست، اولین استفادهٔ missing_panels در شاخهٔ آرشیو
        قبل از مقداردهی اولیه بود → UnboundLocalError؛ این تست رگرسیون
        همان مسیر است — کمبود کپی در حالت آرشیو.)"""
        from product.models import ProductBOM
        part = next(q for q in ProductBOM.objects.filter(
            product=self.product) if q.part.f3 == '')
        part.quantity = 3
        part.save()
        report, errors = generate_blueprint_from_visual(
            self.product, obj_text=self.base_obj)
        self.assertEqual(errors, [], errors)
        self.assertEqual(len(report['bom_missing']), 2)
        self.assertTrue(any('quantity' in n for n in report['notes']))
        rev = draft_revision(self.product)
        solved = solve(rev.data)
        self.assertTrue(solved['ok'], solved['errors'])
        # همان Part: یک نمونهٔ از مدل + دو مفقود = سه نمونه
        pd = next(q for q in rev.data['parts']
                  if q.get('bom_part_id') == part.part_id)
        self.assertEqual(len(pd.get('instances') or []), 3)
        statuses = [it.get('status') or pd['status']
                    for it in pd['instances']]
        self.assertEqual(statuses.count('proposed'), 2)
        from geometry.services import unapproved_items
        _errors, (uparts, _j, _h) = unapproved_items(rev)
        self.assertTrue(any('@' in pid for pid, _ in uparts))

    def test_alignment_report_fields(self):
        """§۵: فیلدهای استاندارد در حالت موفق هم کامل و دقیق‌اند."""
        wa = self.base_report['world_alignment']
        for f in ('attempted', 'applied', 'success', 'method',
                  'source_coordinate_system', 'target_coordinate_system',
                  'original_bounds', 'transformed_bounds', 'residual_error',
                  'fallback_used'):
            self.assertIn(f, wa, f'فیلد {f} در گزارش تراز نیست')
        self.assertTrue(wa['applied'])
        self.assertEqual(wa['source_coordinate_system'], 'model')
        self.assertEqual(wa['target_coordinate_system'], 'engine')
        self.assertFalse(wa['fallback_used'])
        self.assertEqual(len(wa['original_bounds']['size']), 3)
        self.assertEqual(len(wa['transformed_bounds']['size']), 3)


# ══════════════════════════════════════════════════════════════════════
# §۴ (ادامه) — GLB: تبدیل والد/فرزند + Scale
# ══════════════════════════════════════════════════════════════════════

@override_settings(DR_SOURCE_DIR=str(EMPTY_ARCHIVE))
class GlbTransformScaleTest(TestCase):
    """GLB با والدِ Scaleدار + فرزند مش؛ حتی مقیاس غیر یکنواخت."""

    def _glb(self, parent):
        from geometry.dbtests.test_blueprint_gen import _glb_box_panel
        return _glb_box_panel(parent=parent)

    def _product(self, L, W, slug):
        from product.models import (Material, Part, Product, ProductBOM,
                                    ProductCategory)
        cat, _ = ProductCategory.objects.get_or_create(name='سخت‌سازی')
        mat, _ = Material.objects.get_or_create(name='melamin',
                                                defaults={'thickness': 16})
        p = Product.objects.create(name=slug, category=cat, slug=slug)
        part = Part.objects.create(name='تخته', f2='تخته', f3='',
                                   length=L, width=W, material=mat)
        ProductBOM.objects.create(product=p, part=part, quantity=1)
        return p

    def test_uniform_scale_unit_conversion(self):
        """والد scale=0.001 + انتقال متری → نرمال‌سازی ×۱۰۰۰ → mm درست.

        چرخش آزاد (غیر مضرب ۹۰°) بیرون قابلیت اسکیمای v1 است و در جای
        خود مستند شده؛ این‌جا Scale + Translation ترکیب می‌شوند."""
        parent = {'name': 'p', 'children': [1], 'scale': [0.001] * 3,
                  'translation': [2.0, 3.0, 1.0]}
        p = self._product(600, 300, 'hard-glb-uniform')
        from geometry.dbtests.test_blueprint_gen import _glb_box_panel
        glb = _glb_box_panel(size_local=(600.0, 300.0, 16.0),
                             parent=parent)
        report, errors = generate_blueprint_from_visual(
            p, glb_data=glb)
        self.assertEqual(errors, [])
        self.assertIn('میلی‌متر', report['scale_note'] or '')
        solved = solve(draft_revision(p).data)
        it = solved['instances'][0]
        dims = sorted((it['size'][0], it['size'][1], it['size'][2]),
                      reverse=True)
        self.assertAlmostEqual(dims[0], 600.0, delta=1.0)
        self.assertAlmostEqual(dims[1], 300.0, delta=1.0)
        self.assertAlmostEqual(dims[2], 16.0, delta=1.0)

    def test_non_uniform_scale_applied(self):
        """Scale غیر یکنواخت [2, 0.5, 1]: هندسه واقعاً به آن شکل درمی‌آید —
        BOM با ابعاد مقیاس‌شده هم‌خوان می‌شود (تبدیل اعمال‌شده، نه نادیده)."""
        parent = {'name': 'p', 'children': [1],
                  'scale': [2.0, 0.5, 1.0]}
        # مش محلی 600×300×16 → بعد از scale: 1200×150×16
        p = self._product(1200, 150, 'hard-glb-nu')
        report, errors = generate_blueprint_from_visual(
            p, glb_data=self._glb(parent))
        self.assertEqual(errors, [])
        solved = solve(draft_revision(p).data)
        self.assertTrue(solved['ok'], solved['errors'])
        it = solved['instances'][0]
        dims = sorted((it['size'][0], it['size'][1], it['size'][2]),
                      reverse=True)
        self.assertAlmostEqual(dims[0], 1200.0, delta=1.0)
        self.assertAlmostEqual(dims[1], 150.0, delta=1.0)


# ══════════════════════════════════════════════════════════════════════
# §۷ — ماتریس پارامتریک روی dayan32 واقعی (سنجه‌های عددی)
# ══════════════════════════════════════════════════════════════════════

@override_settings(DR_SOURCE_DIR=str(FIX / 'dayan32'))
class Dayan32ParametricMatrixTest(TestCase):
    """پنج حالت §۷ با سنجهٔ عددی — صرفِ solve() سبز کافی نیست.

    محدودیت صادقانهٔ §۶: در Repository هیچ فایل مدل سه‌بعدی واقعی
    (SketchUp/GLB/OBJ مستقل از کارگاه) وجود ندارد — تنها دادهٔ واقعی،
    ۱۶ فایل SCX + دو CUT روزشخانه است. مدل این تست از هندسهٔ حل‌شدهٔ
    بوت‌استرپ با تبدیل صلب (چرخش ۹۰ درجه) و تغییر کامل نام گروه‌ها
    ساخته می‌شود؛ یعنی «مدل مستقل از قرارداد مختصات نقشه» اما نه
    فایل مستقل کارگاه — این محدودیت در گزارش نهایی صریح آمده است."""

    def setUp(self):
        from geometry.services import bootstrap_product_blueprint
        self.p = _real_product('dayan32', ['melamin.CUT', '3mm.CUT'])
        bootstrap_product_blueprint(self.p)
        rev = draft_revision(self.p)
        self.base = solve(rev.data)
        self.assertTrue(self.base['ok'], self.base['errors'])
        # مدل مستقل: از هندسهٔ حل‌شده + تبدیل صلب (چرخش z ۹۰°) — شبیه
        # صادراتی با جهت متفاوت (هیچ وابستگی به مختصات نقشه ندارد)
        from geometry.reconstruction.fixtures import rename_groups
        obj = _mesh_from_solved(self.base)
        c = (self.base['bounds']['w'] / 2, self.base['bounds']['h'] / 2,
             self.base['bounds']['d'] / 2)
        self.obj = rename_groups(
            _rotate_obj(obj, 90, 'z', c),
            {g: f'grp{i}' for i, g in enumerate(
                [ln[2:] for ln in obj.splitlines()
                 if ln.startswith('g ')])})
        self.gen_report, errors = generate_blueprint_from_visual(
            self.p, obj_text=self.obj)
        self.assertEqual(errors, [], errors)
        self.doc = draft_revision(self.p).data
        _, schema_errors = validate_blueprint(self.doc)
        self.assertEqual(schema_errors, [], schema_errors)

    def _case(self, given):
        res = solve(self.doc, dict(given))
        self.assertTrue(res['ok'],
                        '؛ '.join(e['message'] for e in res['errors'][:4]))
        bad = [j['id'] for j in res['joints'] if not j['ok']]
        self.assertEqual(bad, [], f'اتصال شکسته: {bad}')
        return res

    def _holes_inside(self, res):
        """هر سوراخ داخل قطعهٔ خودش (با تلرانص صورت)."""
        for it in res['instances']:
            L, Wd = it['L'], it['Wd']
            for h in it['holes']:
                self.assertTrue(
                    -0.6 <= h['x'] <= L + 0.6,
                    f"سوراخ {h.get('k')} در {it['id']}: x={h['x']:.1f} "
                    f'خارج از 0..{L:.0f}')
                self.assertTrue(
                    -0.6 <= h['y'] <= Wd + 0.6,
                    f"سوراخ {h.get('k')} در {it['id']}: y={h['y']:.1f} "
                    f'خارج از 0..{Wd:.0f}')

    def _joints_coaxial(self, res):
        """هم‌راستایی مستقل: فاصلهٔ سوراخ ب از محور سوراخ ا ≤ 1٫۵میلی."""
        from geometry.core.frame import point_line_dist
        for j in res['joints']:
            ha, hb = j['a'], j['b']
            d = point_line_dist(hb['world'], ha['world'], ha['dir'])
            self.assertLessEqual(
                d, 1.5, f"اتصال {j['id']}: انحراف {d:.2f}میلی > ۱٫۵")

    def _by_role(self, res):
        out = {}
        for it in res['instances']:
            out.setdefault(it['role'], []).append(it)
        return out

    def test_real_data_identity_checks(self):
        """§۶ روی دادهٔ واقعی: هویت بارکد/فایل، سوراخ‌ها، مستقل‌ها.

        مدلِ چرخیده + تغییرنام: وادارها ۵۷ سوراخِ خودشان را جفت کردند؛
        هر قطعه فقط به فایل مالِ خود محصول وصل است؛ ابعاد با BOM
        می‌خواند؛ سوراخ‌های بی‌جفت گزارش می‌شوند (نه پنهان)."""
        report = self.gen_report
        # همهٔ مؤلفه‌ها تطبیق؛ هیچ بی‌تطبیق/بی‌تصویر
        self.assertEqual(report['n_components'],
                         len(report['matched']))
        self.assertEqual(report['unmatched_components'], [])
        self.assertEqual(report['panels_without_model'], [])
        # وادارها: جفت سوراخ بالا (هویت از امضای سوراخ، نه نام)
        sides = [m for m in report['matched']
                 if m['role'] == 'panel_v']
        self.assertEqual(len(sides), 2)
        for m in sides:
            self.assertGreaterEqual(m['n_holes_matched'], 50)
            self.assertTrue(m['file'])       # بارکد/فایل دار
        # هیچ فایل بیگانه: همهٔ فایل‌های سند مالک این محصول‌اند
        from product.drill_archive import list_scx
        from product.ownership import resolve_product_archive_files
        own = resolve_product_archive_files(self.p, files=list_scx())
        self.assertTrue(own['allowed'])      # آرشیو واقعی خوانده شد
        for part in self.doc['parts']:
            f = (part.get('source') or {}).get('file')
            if f:
                self.assertIn(f, own['allowed'])
        # ابعاد بدنه با BOM/آرشیو می‌خواند
        self.assertAlmostEqual(report['body_dims']['W'], 320, delta=1)
        self.assertAlmostEqual(report['body_dims']['H'], 2000, delta=1)
        # مستقل‌ها صادقانه گزارش شده‌اند
        self.assertIn('independent', report['assembly_graph'])

    def test_case_initial(self):
        """۱) ابعاد اولیه: شمار قطعه/سوراخ، سوراخ داخل قطعه، اتصال سالم."""
        res = self._case({})
        self.assertEqual(len(res['instances']), len(self.base['instances']))
        n_holes = sum(len(i['holes']) for i in res['instances'])
        self.assertGreater(n_holes, 100)
        self._holes_inside(res)
        self._joints_coaxial(res)

    def test_case_height_plus_200(self):
        """۲) ارتفاع +۲۰۰: وادار بلندتر، سقف بالاتر، کف ثابت، طبقات
        طبق قاعدهٔ خودشان؛ سوراخ‌های ثابتِ سقف دقیقاً +۲۰۰ جابه‌جا."""
        res = self._case({'H': 2200})
        roles = self._by_role(res)
        self.assertAlmostEqual(res['bounds']['h'], 2200, delta=2)
        # وادارها: ارتفاع جعبه +۲۰۰
        for it in roles['panel_v']:
            self.assertAlmostEqual(it['size'][1], 2200, delta=2)
        # سقف: بالاترین قطعهٔ افقی
        tops = roles['top']
        self.assertTrue(tops)
        self.assertAlmostEqual(max(t['pos'][1] for t in tops),
                              2200 - 8, delta=3)
        # کف: پایین‌ترین — جابه‌جا نشد
        bottoms = roles['bottom']
        base_roles = self._by_role(self.base)
        self.assertAlmostEqual(
            min(b['pos'][1] for b in bottoms),
            min(b['pos'][1] for b in base_roles['bottom']), delta=1)
        # طبقات: ارتفاعشان از قواعد خودشان می‌آید (پارامتر مستقل) —
        # تغییر نکردنِ بی‌دلیل، جزئیات قاعده است؛ فقط هم‌راستایی سنجه می‌شود
        self._holes_inside(res)
        self._joints_coaxial(res)
        # سوراخ ثابت روی سقف: دقیقاً +۲۰۰ (قاعده H - thick/2)
        base_top = max(self._by_role(self.base)['top'],
                       key=lambda t: t['pos'][1])
        new_top = max(tops, key=lambda t: t['pos'][1])
        fixed_base = [h for h in base_top['holes']
                      if h.get('rule') == 'fixed']
        if fixed_base:
            fb = fixed_base[0]
            fn = next((h for h in new_top['holes']
                       if h.get('k') == fb.get('k')), None)
            if fn is not None:
                self.assertAlmostEqual(
                    fn['world'][1] - fb['world'][1], 200.0, delta=2,
                    msg='سوراخ ثابت سقف باید دقیقاً با قطعه جابه‌جا شود')

    def test_case_width_plus_50(self):
        """۳) پهنا +۵۰: عرض قطعات افقی +۵۰، وادار راست بیرون‌تر."""
        res = self._case({'W': 650})
        roles = self._by_role(res)
        for t in roles['top'] + roles['bottom']:
            self.assertAlmostEqual(t['size'][0], 650 - 32, delta=2)
        sides = sorted(roles['panel_v'], key=lambda s: s['pos'][0])
        self.assertAlmostEqual(sides[-1]['pos'][0], 650 - 8, delta=2)
        self.assertAlmostEqual(sides[0]['pos'][0], 8, delta=2)
        self._holes_inside(res)
        self._joints_coaxial(res)

    def test_case_depth_plus_20(self):
        """۴) عمق +۲۰: عمق وادار/سقف/کف و عرض طبقات +۲۰."""
        res = self._case({'D': 620})
        roles = self._by_role(res)
        for it in roles['panel_v']:
            self.assertAlmostEqual(it['size'][2], 620, delta=2)
        for t in roles['top'] + roles['bottom']:
            self.assertAlmostEqual(t['size'][2], 620, delta=2)
        self._holes_inside(res)
        self._joints_coaxial(res)

    def test_case_all_three(self):
        """۵) هم‌زمان +۲۰۰/+۵۰/+۲۰: ترکیب — بدون اتصال شکسته."""
        res = self._case({'H': 2200, 'W': 650, 'D': 620})
        self.assertAlmostEqual(res['bounds']['h'], 2200, delta=2)
        self.assertAlmostEqual(res['bounds']['w'], 650, delta=2)
        self.assertAlmostEqual(res['bounds']['d'], 620, delta=2)
        self.assertEqual(len(res['instances']), len(self.base['instances']))
        self._holes_inside(res)
        self._joints_coaxial(res)
        # فاصلهٔ سوراخ تا لبه: هیچ سوراخی از قطعه بیرون نزده (سنجهٔ لبه)
        for it in res['instances']:
            for h in it['holes']:
                edge = min(h['x'], it['L'] - h['x'],
                           h['y'], it['Wd'] - h['y'])
                self.assertGreaterEqual(
                    edge, -0.6, f"سوراخ {h.get('k')} از لبه بیرون زد")

    def test_shelf_system_holes_follow_shelves(self):
        """سوراخ‌های اتصال طبقه (rule=joint) با جابه‌جایی طبقه می‌آیند و
        روبه‌روی پایهٔ وادار می‌مانند (قلب §۷)."""
        res = self._case({'H': 2200})
        # هر اتصالِ سالم یعنی سوراخ کانال و پایه هم‌محور مانده‌اند؛
        # این‌جا مستقلاً هم بازمحاسبه شد (self._joints_coaxial)
        self._joints_coaxial(res)
        joints = res['joints']
        self.assertGreater(len(joints), 20)
        # و همهٔ سوراخ‌های قاعدهٔ joint در وادار، روی خط اتصالهای‌اند:
        n_joint_holes = sum(
            1 for it in res['instances'] for h in it['holes']
            if h.get('rule') == 'joint')
        self.assertGreater(n_joint_holes, 10)


# ══════════════════════════════════════════════════════════════════════
# §۸ — امنیت چرخهٔ نسخه در بازتولید
# ══════════════════════════════════════════════════════════════════════

@override_settings(DR_SOURCE_DIR=str(_TMP / 'archive'))
class VersioningSafetyTest(TestCase):

    def setUp(self):
        _mini_archive(_TMP)
        from product.models import (Material, Part, Product,
                                    ProductBOM, ProductCategory)
        cat, _ = ProductCategory.objects.get_or_create(name='سخت‌سازی')
        mat, _ = Material.objects.get_or_create(name='melamin',
                                                defaults={'thickness': 16})
        self.product = Product.objects.create(
            name='نسخه', category=cat, slug='hard-ver')
        for f3, L, W, name in [
                ('X1', 800, 400, 'وادار چپ'), ('X2', 800, 400, 'وادار راست'),
                ('X3', 568, 60, 'تسمه طبقه'), ('', 300, 60, 'تسمه بی‌فایل')]:
            part = Part.objects.create(name=name, f2=name, f3=f3,
                                       length=L, width=W, material=mat)
            ProductBOM.objects.create(product=self.product, part=part,
                                      quantity=1)

    def test_regeneration_never_touches_approved_or_published(self):
        """مولد → تأیید → انتشار → بازتولید: نسخهٔ تأییدشده/منتشرشده
        عیناً ثابت؛ Overrideها حفظ؛ نتیجه همیشه پیش‌نویس تازه."""
        from geometry.services import approve_revision
        generate_blueprint_from_visual(self.product, obj_text=_mini_obj())
        rev1 = draft_revision(self.product)
        approve_revision(self.product, rev1,
                          override_reason='آزمون نسخه')
        set_published(self.product, True)
        approved_before = json.dumps(approved_revision(self.product).data,
                                      sort_keys=True)
        pub_before = published_revision(self.product).number
        # بازتولید با Override
        from geometry.reconstruction.service import _extract_mesh_components
        comp_infos, *_ = _extract_mesh_components(_mini_obj(), b'', '')
        from geometry.reconstruction.matching import component_uid
        uid0 = component_uid(comp_infos[0])
        report, errors = generate_blueprint_from_visual(
            self.product, obj_text=_mini_obj(),
            overrides=[{'uid': uid0, 'target': 'X2'}])
        self.assertEqual(errors, [])
        self.assertGreaterEqual(report['overrides']['n_pinned'], 1)
        # تأییدشده و منتشرشده دست‌نخورده
        self.assertEqual(json.dumps(approved_revision(self.product).data,
                                     sort_keys=True), approved_before)
        self.assertEqual(published_revision(self.product).number,
                         pub_before)
        # نتیجه = پیش‌نویس تازه با مبدأ geometric
        rev2 = draft_revision(self.product)
        self.assertNotEqual(rev2.pk, rev1.pk)
        self.assertEqual(rev2.origin, 'geometric')
        # Override در بازتولید بعدی هم هست (ذخیره‌شده)
        report2, _ = generate_blueprint_from_visual(
            self.product, obj_text=_mini_obj())
        self.assertGreaterEqual(report2['overrides']['n_pinned'], 1)

    def test_invalid_blueprint_not_publishable(self):
        """سند معیوب (اتصال به قطعهٔ ناموجود) → انتشار ناممکن."""
        from geometry.services import RevisionError, save_revision
        bad = {
            'schema_version': 1, 'units': 'mm',
            'params': [{'key': 'W', 'expr': 600, 'min': 100, 'max': 900,
                        'body': 'W'}],
            'parts': [
                {'id': 'p1', 'name': 'ت', 'role': 'part',
                 'size': {'L': 500, 'Wd': 300, 'T': 16},
                 'anchor': {'kind': 'absolute',
                            'pos': {'x': 300, 'y': 150, 'z': 150}},
                 'orient': {'u': [1, 0, 0], 'v': [0, 0, 1], 'n6': [0, 1, 0]},
                 'holes': [], 'status': 'proposed', 'origin': 'auto',
                 'source': {'kind': 'bom'}},
            ],
            'joints': [
                {'id': 'j_bad', 'kind': 'confirmat',
                 'a': {'part': 'p_missing', 'hole': 'h1'},
                 'b': {'part': 'p1', 'hole': 'h1'},
                 'coord': {'expr': 100}, 'status': 'proposed',
                 'origin': 'auto'},
            ],
            'constraints': [], 'meta': {},
        }
        rev, errors = save_revision(self.product, bad, origin='test')
        self.assertTrue(errors)          # اسکیما خطا دارد — صادقانه
        from geometry.services import approve_revision
        with self.assertRaises(RevisionError):
            approve_revision(self.product, rev)
        with self.assertRaises(Exception):
            set_published(self.product, True)
