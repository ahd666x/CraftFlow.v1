# -*- coding: utf-8 -*-
"""تست‌های قیدهای محرک (driving) — §۴ مأموریت.

تفکیک صریح دو مرحله:
- Constraint Solving: قیدِ driving هندسه را جابه‌جا می‌کند (قطعی، مرجع‌ها
  ثابت، اتصال‌های متصل دنبال می‌کنند)؛
- Post-Solve Validation: همان قید پس از حل اعتبارسنجی می‌شود — خروجی
  نهایی باید هر دو را رعایت کند.

موارد اجباری §۴-۴: فاصلهٔ مساوی، تغییر ارتفاع، بین کف و سقف، تقارن،
قید متناقض، چرخه/هم‌گرا نشدن، چند-جواب (کم‌تعیین) و سازگاری v1.
"""

import copy
import unittest

from geometry.core.schema import validate_blueprint
from geometry.core.solve import solve
from geometry.tests._fixtures import cabinet


def _msgs(res):
    return [e['message'] for e in res['errors']]


def _shelves_doc(H=1600):
    """وادار چپ/راست + چهار طبقه؛ لنگر طبقه‌های بیرونی پارامتری.

    قید محرکِ فاصلهٔ مساوی: دو لنگر بیرونی ثابت، دو طبقهٔ میانی آزاد."""
    side = {
        'id': 'p_side', 'name': 'وادار', 'role': 'panel_v',
        'size': {'L': 'H', 'Wd': 350, 'T': 16},
        'anchor': {'kind': 'side', 'side': 'left'},
        'source': {'kind': 'bom'}, 'status': 'approved',
    }
    side_r = dict(side, id='p_side_r', name='وادار راست',
                  anchor={'kind': 'side', 'side': 'right'})
    mk = lambda k, y: {
        'id': f'p_s{k}', 'name': f'طبقه {k}', 'role': 'shelf',
        'size': {'L': 300, 'Wd': 350, 'T': 16},
        'anchor': {'kind': 'plane', 'pos': {'x': 400, 'y': y, 'z': 300}},
        'orient': {'u': [1, 0, 0], 'v': [0, 0, -1], 'n6': [0, 1, 0]},
        'source': {'kind': 'bom'}, 'status': 'approved'}
    return {
        'schema_version': 1, 'units': 'mm',
        'params': [
            {'key': 'W', 'label': 'پهنا', 'expr': 800, 'min': 400,
             'max': 3200, 'body': 'W'},
            {'key': 'H', 'label': 'ارتفاع', 'expr': H, 'min': 800,
             'max': 3200, 'body': 'H'},
            {'key': 'D', 'label': 'عمق', 'expr': 600, 'min': 300,
             'max': 1200, 'body': 'D'},
        ],
        'parts': [side, side_r,
                  mk(1, 'H * 0.1'), mk(2, 300), mk(3, 900), mk(4, 'H * 0.8')],
        'joints': [],
        'constraints': [
            {'kind': 'equal_spacing', 'driving': True,
             'of': ['p_s1', 'p_s2', 'p_s3', 'p_s4'], 'axis': 'y'},
        ],
        'meta': {},
    }


class EqualSpacingDrivingTest(unittest.TestCase):
    def test_middle_shelves_distributed_evenly(self):
        """چهار طبقه: دو لنگر بیرونی سر جایشان؛ دو میانی مساوی توزیع
        می‌شوند — و قید اعتبارسنج همان قید بعد از حل پاس می‌شود."""
        res = solve(_shelves_doc(H=1600))
        self.assertTrue(res['ok'], res['errors'])
        ys = {it['id']: it['pos'][1] for it in res['instances']}
        self.assertEqual(ys['p_s1'], 160.0)          # لنگر بیرونی: ثابت
        self.assertEqual(ys['p_s4'], 1280.0)          # لنگر بیرونی: ثابت
        self.assertAlmostEqual(ys['p_s2'], 160 + (1280 - 160) / 3, places=1)
        self.assertAlmostEqual(ys['p_s3'], 160 + 2 * (1280 - 160) / 3, places=1)
        # شکاف‌های مرکز-به-مرکز مساوی (قید اعتبارسنجِ همان قید)
        gaps = [ys['p_s2'] - ys['p_s1'], ys['p_s3'] - ys['p_s2'],
                ys['p_s4'] - ys['p_s3']]
        self.assertLessEqual(max(gaps) - min(gaps), 0.01)

    def test_height_change_resolves(self):
        """تغییر ارتفاع بدنه: توزیع مساوی دنبال H می‌رود — محاسبهٔ مجدد،
        نه فقط اعتبارسنجی."""
        res = solve(_shelves_doc(H=2000), {'H': 2000})
        self.assertTrue(res['ok'], res['errors'])
        ys = {it['id']: it['pos'][1] for it in res['instances']}
        self.assertEqual(ys['p_s1'], 200.0)
        self.assertEqual(ys['p_s4'], 1600.0)
        self.assertAlmostEqual(ys['p_s2'], 200 + 1400 / 3, places=1)
        self.assertAlmostEqual(ys['p_s3'], 200 + 2 * 1400 / 3, places=1)

    def test_non_driving_constraint_only_validates(self):
        """همان سند بدون driving: اعتبارسنجی فقط خطا می‌دهد؛ هندسه عین
        ورودی می‌ماند (رفتار v1 دست‌نخورده)."""
        doc = _shelves_doc()
        doc['constraints'][0]['driving'] = False
        res = solve(doc)
        self.assertFalse(res['ok'])
        self.assertTrue(any('مساوی نیستند' in m for m in _msgs(res)))
        ys = {it['id']: it['pos'][1] for it in res['instances']}
        self.assertEqual(ys['p_s2'], 300.0)     # جابه‌جا نشده

    def test_contradictory_driving_is_error(self):
        """دو قید محرک، یک نمونه، یک محور، دو مقدار → تضاد = خطای صریح؛
        هیچ جواب تصادفی انتخاب نمی‌شود."""
        doc = _shelves_doc()
        doc['constraints'] = [
            {'kind': 'floor_dist', 'driving': True, 'part': 'p_s2',
             'dist': 300},
            {'kind': 'floor_dist', 'driving': True, 'part': 'p_s2',
             'dist': 500},
        ]
        res = solve(doc)
        self.assertFalse(res['ok'])
        self.assertTrue(any('متناقض' in m for m in _msgs(res)), _msgs(res))

    def test_cycle_does_not_converge_is_error(self):
        """دو تقارنِ محرکِ به‌هم‌سو که یکدیگر را می‌رانند: هم‌گرا نمی‌شوند
        → خطای صریح چرخه/تضاد، نه خروجی نصفه."""
        doc = _shelves_doc()
        doc['constraints'] = [
            {'kind': 'symmetry', 'driving': True, 'drive': 'a',
             'of': ['p_s1', 'p_s2'], 'axis': 'y', 'about': 500},
            {'kind': 'symmetry', 'driving': True, 'drive': 'b',
             'of': ['p_s1', 'p_s2'], 'axis': 'y', 'about': 700},
        ]
        res = solve(doc)
        self.assertFalse(res['ok'])
        self.assertTrue(any('هم‌گرا نشد' in m for m in _msgs(res)), _msgs(res))


class JointFollowDrivingTest(unittest.TestCase):
    """§۵-۳ — سناریوی مرکزی: طبقه به دو وادار متصل است؛ جابه‌جایی طبقه
    سوراخ‌های اتصال روی وادارها را به همان اندازه می‌برد؛ سوراخ ثابت
    و سوراخ part_ref هم رفتار درست دارند."""

    def test_shelf_move_drives_side_holes(self):
        # طبقهٔ ثابت از ارتفاع پارامتری (۴۸۴) به فاصلهٔ ۳۰۰ از کف می‌رود:
        # مرکز = ۳۰۰ + ضخامت/۲ = ۳۰۸
        doc = cabinet()
        doc['constraints'].append(
            {'kind': 'floor_dist', 'driving': True, 'part': 'p_shelf1',
             'dist': 300})

        # «قبل»: کابینت خالص، بدون قید محرک
        base = solve(cabinet())
        self.assertTrue(base['ok'], base['errors'])

        def world_y(res, inst_id, hole_k):
            it = next(x for x in res['instances'] if x['id'] == inst_id)
            h = next(h for h in it['holes'] if h.get('k') == hole_k)
            return h['world'][1]

        # پیش از حرکت: سوراخ وادار روی ۴۸۴ است
        self.assertAlmostEqual(world_y(base, 'p_side_l', 'h_shelf1'), 484,
                               places=1)

        driven = solve(doc)
        self.assertTrue(driven['ok'], driven['errors'])

        # طبقهٔ ثابت: مرکز ۳۰۸
        shelf = next(x for x in driven['instances'] if x['id'] == 'p_shelf1')
        self.assertAlmostEqual(shelf['pos'][1], 308.0, places=1)

        # سوراخ اتصال روی هر دو وادار دنبال کرد (۴۸۴ → ۳۰۸)
        self.assertAlmostEqual(world_y(driven, 'p_side_l', 'h_shelf1'), 308,
                               places=1)
        self.assertAlmostEqual(world_y(driven, 'p_side_r', 'h_shelf1'), 308,
                               places=1)

        # اتصال‌های طبقه همچنان سالم‌اند (هم‌راستایی حفظ شد)
        j1 = next(j for j in driven['joints'] if j['id'] == 'j1')
        self.assertTrue(j1['ok'], j1)
        self.assertLessEqual(j1['dist_mm'], 1.5)
        j2 = next(j for j in driven['joints'] if j['id'] == 'j2')
        self.assertTrue(j2['ok'], j2)

        # سوراخ ثابت وادار: هیچ نجنبید
        self.assertAlmostEqual(world_y(base, 'p_side_l', 'h_fix_bot'),
                               world_y(driven, 'p_side_l', 'h_fix_bot'),
                               places=3)
        # سوراخ part_ref (دستگیرهٔ درب، ۴۰ بالاتر از روی طبقه): دنبال کرد
        self.assertAlmostEqual(world_y(driven, 'p_door', 'h_handle'),
                               308 + 16 / 2 + 40, places=1)


class DrivingSchemaTest(unittest.TestCase):
    """اسکیمای قید محرک — رد صریح موارد کم‌تعیین/ناقص؛ v1 بی‌تغییر."""

    def _err(self, doc):
        bp, errors = validate_blueprint(doc)
        return [e['message'] for e in errors]

    def test_underdetermined_kinds_rejected(self):
        for kind, cons in (
                ('equal', {'kind': 'equal', 'driving': True,
                           'of': ['a.coord', 'b.coord']}),
                ('between', {'kind': 'between', 'driving': True,
                             'part': 'p_s1', 'above': 'floor',
                             'below': 'ceiling'})):
            doc = _shelves_doc()
            doc['constraints'] = [cons]
            msgs = self._err(doc)
            self.assertTrue(any('کم‌تعیین' in m for m in msgs),
                            f'{kind}: {msgs}')

    def test_flush_and_symmetry_need_drive_side(self):
        doc = _shelves_doc()
        doc['constraints'] = [
            {'kind': 'flush', 'driving': True, 'a': 'p_s1.6', 'b': 'p_s2.6'}]
        self.assertTrue(any('کدام طرف' in m for m in self._err(doc)))
        doc['constraints'] = [
            {'kind': 'symmetry', 'driving': True, 'of': ['p_s1', 'p_s2'],
             'axis': 'y', 'about': 100}]
        self.assertTrue(any('کدام طرف' in m for m in self._err(doc)))

    def test_equal_spacing_driving_needs_three(self):
        doc = _shelves_doc()
        doc['constraints'] = [
            {'kind': 'equal_spacing', 'driving': True,
             'of': ['p_s1', 'p_s2'], 'axis': 'y'}]
        self.assertTrue(any('سه نمونه' in m for m in self._err(doc)))

    def test_plain_documents_unchanged(self):
        """سند بدون driving عین قبل معتبر است (سازگاری v1)."""
        doc = _shelves_doc()
        doc['constraints'][0].pop('driving', None)
        bp, errors = validate_blueprint(doc)
        self.assertEqual(errors, [])
        self.assertFalse((bp.constraints[0].data or {}).get('driving'))


class DeterminismTest(unittest.TestCase):
    def test_same_input_same_output(self):
        a = solve(_shelves_doc())
        b = solve(_shelves_doc())
        self.assertEqual(
            [{k: it[k] for k in ('id', 'pos', 'holes')} for it in a['instances']],
            [{k: it[k] for k in ('id', 'pos', 'holes')} for it in b['instances']])


if __name__ == '__main__':
    unittest.main()


class ThroughInferenceTest(unittest.TestCase):
    """§۷ مأموریت — استنباط عبوری/کور از عمق و ضخامت، سمت سرور.

    مقدار صریح سند مقدم است؛ استنباط فقط جای None را پر می‌کند. همهٔ
    مسیرها (ویرایشگر/فروشگاه/مانیفست ماشین) از همین یک نقطه می‌آیند."""

    def _doc(self, holes):
        return {
            'schema_version': 1, 'units': 'mm',
            'params': [
                {'key': 'W', 'expr': 800, 'min': 400, 'max': 3200, 'body': 'W'},
                {'key': 'H', 'expr': 1600, 'min': 800, 'max': 3200, 'body': 'H'},
                {'key': 'D', 'expr': 600, 'min': 300, 'max': 1200, 'body': 'D'},
            ],
            'parts': [{
                'id': 'p_s', 'name': 'طبقه', 'role': 'shelf', 'status': 'approved',
                'size': {'L': 300, 'Wd': 350, 'T': 16},
                'anchor': {'kind': 'plane', 'pos': {'x': 400, 'y': 400, 'z': 300}},
                'orient': {'u': [1, 0, 0], 'v': [0, 0, -1], 'n6': [0, 1, 0]},
                'source': {'kind': 'bom'}, 'holes': holes,
            }],
            'joints': [], 'constraints': [], 'meta': {},
        }

    def test_inference_rules(self):
        doc = self._doc([
            # عمق = ضخامت → عبوری
            {'k': 'h_a', 'kind': 'drill', 'face': '6', 'x': 50, 'y': 50,
             'dia': 20, 'depth': 16, 'rule': 'fixed'},
            # عمق کمتر از ضخامت → کور
            {'k': 'h_b', 'kind': 'drill', 'face': '6', 'x': 100, 'y': 50,
             'dia': 5, 'depth': 11.5, 'rule': 'fixed'},
            # مقدار صریح false مقدم بر استنباط
            {'k': 'h_c', 'kind': 'drill', 'face': '6', 'x': 150, 'y': 50,
             'dia': 20, 'depth': 16, 'rule': 'fixed', 'through': False},
            # مقدار صریح true با عمق کم هم مقدم است
            {'k': 'h_d', 'kind': 'drill', 'face': '6', 'x': 200, 'y': 50,
             'dia': 8, 'depth': 10, 'rule': 'fixed', 'through': True},
        ])
        res = solve(doc)
        self.assertTrue(res['ok'], res['errors'])
        holes = {h['k']: h for h in res['instances'][0]['holes']}
        self.assertIs(holes['h_a']['through'], True)     # 16 ≥ 16−0.5
        self.assertIs(holes['h_b']['through'], False)    # 11.5 < 15.5
        self.assertIs(holes['h_c']['through'], False)    # صریح
        self.assertIs(holes['h_d']['through'], True)     # صریح
