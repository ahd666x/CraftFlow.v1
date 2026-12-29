# -*- coding: utf-8 -*-
"""تست‌های حل‌کنندهٔ نقشه (geometry/core/solve.py) — فاز ۱.

اعداد ادعایی این تست‌ها با دست پیش‌محاسبه شده‌اند (نظر _fixtures.py) تا
رفتار حل‌کننده نه با خودش بلکه با هندسهٔ واقعی سنجیده شود.
"""

import copy
import json
import unittest

from geometry.core.frame import PASS_TOL_MM
from geometry.core.solve import solve
from geometry.tests._fixtures import cabinet


def _inst(res, pid):
    return next(i for i in res['instances'] if i['part'] == pid)


def _holes(inst, k):
    return next(h for h in inst['holes'] if h['k'] == k)


class SolveDefaultsTest(unittest.TestCase):
    def setUp(self):
        self.res = solve(cabinet())

    def test_ok_and_counts(self):
        self.assertTrue(self.res['ok'], self.res['errors'])
        self.assertEqual(self.res['errors'], [])
        self.assertEqual(self.res['bounds'],
                         {'w': 320.0, 'h': 2000.0, 'd': 600.0})
        self.assertEqual(len(self.res['instances']), 9)
        self.assertEqual(len(self.res['joints']), 4)
        self.assertEqual(self.res['meta']['n_holes'], 15)

    def test_side_frames(self):
        left = _inst(self.res, 'p_side_l')
        self.assertEqual(left['pos'], [8.0, 1000.0, 300.0])
        self.assertEqual(left['size'], [16.0, 2000.0, 600.0])
        right = _inst(self.res, 'p_side_r')
        self.assertEqual(right['pos'], [312.0, 1000.0, 300.0])

    def test_bottom_and_fixed_shelf_frames(self):
        bottom = _inst(self.res, 'p_bottom')
        self.assertEqual(bottom['pos'], [160.0, 68.0, 300.0])
        self.assertEqual(bottom['size'], [288.0, 16.0, 600.0])
        shelf = _inst(self.res, 'p_shelf1')
        self.assertEqual(shelf['pos'], [160.0, 484.0, 310.0])
        self.assertEqual(shelf['size'], [288.0, 16.0, 580.0])

    def test_all_joints_aligned(self):
        """هر ۴ اتصال باید دقیقاً روی خط محور کانال بنشیند (dist ≈ 0)."""
        for j in self.res['joints']:
            self.assertTrue(j['ok'], j)
            self.assertLessEqual(j['dist_mm'], 0.01, j)

    def test_pilot_world_from_joint_coord(self):
        """پایهٔ طبقه روی وادار باید در y=484 (coord اتصال) باشد — سازوکار §۷-۱."""
        side = _inst(self.res, 'p_side_l')
        pilot = _holes(side, 'h_shelf1')
        self.assertEqual(pilot['world'][1], 484.0)
        channel = _holes(_inst(self.res, 'p_shelf1'), 'h_ch_l')
        self.assertEqual(channel['world'][1], 484.0)

    def test_door_and_loose(self):
        door = _inst(self.res, 'p_door')
        self.assertEqual(door['pos'], [160.0, 1030.0, 608.0])
        self.assertEqual(door['size'], [320.0, 1940.0, 16.0])
        loose = _inst(self.res, 'p_loose1')
        self.assertGreater(loose['pos'][0], 320.0)   # کنار بدنه
        self.assertTrue(any('لنگر' in w for w in self.res['warnings']))


class SolveResizeTest(unittest.TestCase):
    """تغییر اندازه — الزامی‌ترین بخش مأموریت (§۷)."""

    def test_height_2000_to_2200(self):
        res = solve(cabinet(), {'H': 2200})
        self.assertTrue(res['ok'], res['errors'])
        self.assertEqual(res['bounds']['h'], 2200.0)
        # وادارها بلندتر شده‌اند و کفشان هنوز روی زمین است
        side = _inst(res, 'p_side_l')
        self.assertEqual(side['size'][1], 2200.0)
        self.assertEqual(side['pos'][1] - side['size'][1] / 2, 0.0)
        # طبقهٔ ثابت طبق قاعدهٔ خودش (shelf1_y=484) سر جایش است
        shelf = _inst(res, 'p_shelf1')
        self.assertEqual(shelf['pos'][1], 484.0)
        # همهٔ اتصال‌ها هنوز سالم
        for j in res['joints']:
            self.assertTrue(j['ok'], j)
            self.assertLessEqual(j['dist_mm'], 0.01)
        # درب تا بام جدید بالا رفته
        door = _inst(res, 'p_door')
        self.assertEqual(door['pos'][1] + door['size'][1] / 2, 2200.0)

    def test_fixed_holes_immutable(self):
        """سوراخ ثابت در مختصات محلی قطعه هیچ‌جا نمی‌جنبد (سناریوی ۱۲)."""
        for given in ({}, {'H': 2200}, {'H': 1800}, {'D': 620}):
            res = solve(cabinet(), given)
            side = _inst(res, 'p_side_l')
            hole = _holes(side, 'h_fix_bot')
            self.assertEqual((hole['x'], hole['y']), (35.0, 50.0),
                             f'سوراخ ثابت جابه‌جا شد: {given}')

    def test_shelf_move_moves_everything(self):
        """جابه‌جایی طبقه = جابه‌جایی پایه و کانال و دستگیره — ساختوری (§۷-۱)."""
        res = solve(cabinet(), {'shelf1_y': 600})
        self.assertTrue(res['ok'], res['errors'])
        self.assertEqual(_inst(res, 'p_shelf1')['pos'][1], 600.0)
        side = _inst(res, 'p_side_l')
        self.assertEqual(_holes(side, 'h_shelf1')['world'][1], 600.0)
        channel = _holes(_inst(res, 'p_shelf1'), 'h_ch_l')
        self.assertEqual(channel['world'][1], 600.0)
        handle = _holes(_inst(res, 'p_door'), 'h_handle')
        self.assertEqual(handle['world'][1], 648.0)   # 600 + 8 + 40
        for j in res['joints']:
            self.assertLessEqual(j['dist_mm'], 0.01, j)

    def test_fixed_mark_moves_with_part_not_in_it(self):
        """علامتِ fixed روی طبقه در «محلی» ثابت می‌ماند؛ در جهان با قطعه می‌رود.
        سوراخ روی صورت ۶ است → نقطهٔ ورود روی سطح بالایی (مرکز + نصف ضخامت)."""
        base = solve(cabinet())
        moved = solve(cabinet(), {'shelf1_y': 600})
        for res in (base, moved):
            shelf = _inst(res, 'p_shelf1')
            mark = _holes(shelf, 'h_m1')
            self.assertEqual((mark['x'], mark['y']), (100.0, 100.0))
        self.assertEqual(_holes(_inst(base, 'p_shelf1'), 'h_m1')['world'][1],
                         492.0)
        self.assertEqual(_holes(_inst(moved, 'p_shelf1'), 'h_m1')['world'][1],
                         608.0)

    def test_depth_change_keeps_alignment(self):
        """تغییر عمق: لبه‌ها می‌جنبنند ولی اتصال‌ها سالم می‌مانند (سناریوی ۸)."""
        res = solve(cabinet(), {'D': 620})
        self.assertTrue(res['ok'], res['errors'])
        side = _inst(res, 'p_side_l')
        self.assertEqual(side['size'][2], 620.0)
        # شیار پشت‌کار با لبهٔ پشت می‌ماند: ۲۰ از ته جدید
        groove = _holes(side, 'g_back')
        self.assertEqual(groove['y'], 600.0)
        self.assertEqual(groove['end_y'], 600.0)
        # کانال و پایه هردو ۳۷ از جلوی جدید → هم‌راستا
        channel = _holes(_inst(res, 'p_shelf1'), 'h_ch_l')
        self.assertEqual(channel['world'][2], 583.0)
        self.assertEqual(_holes(side, 'h_shelf1')['world'][2], 583.0)
        for j in res['joints']:
            self.assertLessEqual(j['dist_mm'], 0.01, j)

    def test_part_ref_tracks_other_part(self):
        """سوراخ وابسته به قطعهٔ دیگر با آن قطعه می‌ماند (وضعیت پنجم §۷)."""
        for d, expected in ((600, 300.0), (620, 310.0)):
            res = solve(cabinet(), {'D': d})
            mark = _holes(_inst(res, 'p_shelf3'), 'h_pr')
            side_center = _inst(res, 'p_side_l')['pos'][2]
            self.assertEqual(mark['world'][2], expected)
            self.assertEqual(side_center, expected)

    def test_param_clamped_to_expr_max(self):
        """بیشینهٔ عبارتی (H-100) باید مقدار ورودی را محدود کند."""
        res = solve(cabinet(), {'shelf1_y': 5000})
        self.assertEqual(res['params']['shelf1_y'], 1900.0)   # H=2000 → max 1900
        self.assertEqual(_inst(res, 'p_shelf1')['pos'][1], 1900.0)

    def test_multi_instance_with_i(self):
        """قطعهٔ چندتایی: دو نمونه با گام ۳۰۰ از i (صفرمبنا) جابه‌جا می‌شوند."""
        res = solve(cabinet())
        self.assertTrue(res['ok'], res['errors'])
        first = next(i for i in res['instances'] if i['id'] == 'p_shelf2#1')
        second = next(i for i in res['instances'] if i['id'] == 'p_shelf2#2')
        self.assertEqual(first['pos'][1], 1200.0)
        self.assertEqual(second['pos'][1], 1500.0)

    def test_determinism(self):
        """همان ورودی = همان خروجی بایت‌به‌بایت (الزام §۱۱ مأموریت)."""
        a = solve(cabinet(), {'H': 2200})
        b = solve(cabinet(), {'H': 2200})
        self.assertEqual(json.dumps(a, sort_keys=True),
                         json.dumps(b, sort_keys=True))


class SolveFailureTest(unittest.TestCase):
    def test_invalid_document_fails_cleanly(self):
        res = solve({'schema_version': 2, 'params': [], 'parts': []})
        self.assertFalse(res['ok'])
        self.assertTrue(res['errors'])

    def test_unknown_given_param_warns(self):
        res = solve(cabinet(), {'no_such': 5})
        self.assertTrue(res['ok'], res['errors'])
        self.assertTrue(any('no_such' in w for w in res['warnings']))

    def test_joint_to_expression_qty_part_is_error(self):
        """qty عبارتی که به چند نمونه حل می‌شود → اتصالش در solve خطا می‌دهد."""
        doc = cabinet()
        doc['parts'][4]['qty'] = 'W/100'          # p_shelf2 → 3 نمونه
        doc['parts'][4]['holes'] = [
            {'k': 'h_ch_l', 'kind': 'pocket', 'face': '4', 'x': 0, 'y': 37,
             'z': 'thick/2', 'dia': 8, 'depth': 35,
             'rule': 'edge', 'ref': {'edge': '4', 'dist': 0}}]
        # اتصال تازهٔ مستقل به قطعهٔ چندنمونه‌ای — بقیهٔ نقشه دست‌نخورده
        doc['joints'].append({
            'id': 'j9', 'kind': 'confirmat',
            'a': {'part': 'p_shelf2', 'hole': 'h_ch_l'},
            'b': {'part': 'p_side_l', 'hole': 'h_shelf1'},
            'coord': {'expr': 'shelf2_y'}, 'status': 'proposed'})
        res = solve(doc)
        self.assertFalse(res['ok'])
        self.assertTrue(any('تک‌نمونه' in e['message'] for e in res['errors']))

    def test_missing_body_param_is_explicit_error(self):
        """بدون پارامتر بدنه، لنگر side خطای روشن می‌دهد نه مقدار بی‌معنا."""
        doc = cabinet()
        doc['params'] = [p for p in doc['params'] if p['key'] != 'W']
        res = solve(doc)
        self.assertFalse(res['ok'])
        self.assertTrue(any('W' in e['message'] for e in res['errors']))

    def test_bad_expr_reports_location(self):
        doc = cabinet()
        doc['parts'][3]['size']['Wd'] = 'D - '
        res = solve(doc)
        self.assertFalse(res['ok'])
        self.assertTrue(any('p_shelf1' in e['where'] for e in res['errors']))


if __name__ == '__main__':
    unittest.main()
