# -*- coding: utf-8 -*-
"""تست‌های اعتبارسنجی هندسی (geometry/core/validate.py).

هر قید یک‌بار سالم و یک‌بار نقض‌شده؛ داوری اتصال (تأییدشده=خطا /
پیشنهادی=هشدار) مرز §۴ مأموریت را می‌سنجد.
"""

import copy
import unittest

from geometry.core.solve import solve
from geometry.tests._fixtures import cabinet


def _msgs(res):
    return [e['message'] for e in res['errors']]


def _solve_ok(doc, given=None):
    return solve(doc, given)


class JointVerdictTest(unittest.TestCase):
    def _misaligned(self, status):
        doc = cabinet()
        # پایهٔ وادار ۳می بالاتر از خط اتصال → فاصلهٔ ۳میلی (> PASS_TOL)
        hole = doc['parts'][0]['holes'][1]
        hole.update(rule='param', x='shelf1_y + 3')
        hole['ref'] = {}
        doc['joints'][0]['status'] = status
        return solve(doc)

    def test_approved_misaligned_is_error(self):
        res = self._misaligned('approved')
        self.assertFalse(res['ok'])
        self.assertTrue(any('j1' in m and 'هم‌راستا نیست' in m
                            for m in _msgs(res)))

    def test_proposed_misaligned_is_warning_not_error(self):
        """اتصال نامطمئن هرگز «تأییدشده» نیست؛ ولی solve را نمی‌شکند."""
        res = self._misaligned('proposed')
        self.assertTrue(res['ok'], res['errors'])
        self.assertTrue(any('j1' in w for w in res['warnings']))

    def test_dist_measured_millimeters(self):
        res = self._misaligned('approved')
        j1 = next(j for j in res['joints'] if j['id'] == 'j1')
        self.assertAlmostEqual(j1['dist_mm'], 3.0, places=1)
        self.assertFalse(j1['ok'])


class ConstraintTest(unittest.TestCase):
    def test_flush_violation(self):
        doc = cabinet()
        # طبقه ۱۰می از جلو عقب‌تر می‌نشیند → flush با body.front می‌شکند
        doc['parts'][3]['anchor']['pos']['z'] = 'D - Wd/2 - 10'
        res = _solve_ok(doc)
        self.assertFalse(res['ok'])
        self.assertTrue(any('هم‌سطح نیستند' in m for m in _msgs(res)))
        # اتصال‌ها هم باید شکسته باشند: کانال جابه‌جا شد، پایه نه
        self.assertTrue(any(not j['ok'] for j in res['joints']))

    def test_edge_dist_violation(self):
        doc = cabinet()
        doc['parts'][3]['size']['Wd'] = 'D - 30'   # پشت‌تر از قیدِ ۲۰
        res = _solve_ok(doc)
        self.assertFalse(res['ok'])
        self.assertTrue(any('فاصله از لبه' in m for m in _msgs(res)))

    def test_floor_dist_alias(self):
        doc = cabinet()
        doc['constraints'][1] = {'kind': 'floor_dist', 'part': 'p_shelf1',
                                 'dist': 'shelf1_y - thick/2'}
        res = _solve_ok(doc)
        # کف طبقه (پایین جعبه) روی ۴۷۶ است → قید سالم
        self.assertTrue(res['ok'], res['errors'])
        # حالا با قید غلط
        doc['constraints'][1]['dist'] = 'shelf1_y - thick/2 + 5'
        res = _solve_ok(doc)
        self.assertFalse(res['ok'])

    def test_equal_violation_below_tolerance(self):
        """۱میلی اختلاف زیر PASS_TOL است و اتصال «سالم» می‌ماند؛
        ولی قید equal باید آن را بگیرد — چشم‌گیرتر از تلورانس."""
        doc = cabinet()
        doc['joints'][1]['coord'] = {'expr': 'shelf1_y + 1'}
        res = _solve_ok(doc)
        j2 = next(j for j in res['joints'] if j['id'] == 'j2')
        self.assertTrue(j2['ok'])                       # ۱میلی ≤ ۱٫۵
        self.assertFalse(res['ok'])
        self.assertTrue(any('برابر نیستند' in m for m in _msgs(res)))

    def test_between_violation(self):
        doc = cabinet()
        doc['constraints'][3] = {'kind': 'between', 'part': 'p_shelf3',
                                 'above': 'p_bottom', 'below': 'p_shelf1'}
        # shelf3 در y=1800 است؛ بین کف (68) و طبقهٔ ثابت (484) نیست
        res = _solve_ok(doc)
        self.assertFalse(res['ok'])
        self.assertTrue(any('بین' in m for m in _msgs(res)))

    def test_symmetry_violation(self):
        doc = cabinet()
        # وادار راست را عمداً ۵می کج می‌گذاریم (لنگر مطلق)
        doc['parts'][1]['anchor'] = {
            'kind': 'absolute',
            'pos': {'x': 'W - T/2 - 5', 'y': 'H/2', 'z': 'D/2'}}
        doc['parts'][1]['orient'] = {'u': [0, 1, 0], 'v': [0, 0, -1],
                                     'n6': [-1, 0, 0]}
        # اتصال‌های سمت راست را برمی‌داریم تا خطای آن‌ها قید را نبُرد
        doc['joints'] = [j for j in doc['joints']
                         if j['b']['part'] != 'p_side_r']
        for h in doc['parts'][1]['holes']:
            if h['rule'] == 'joint':
                h.update(rule='param', ref={})
        res = _solve_ok(doc)
        self.assertFalse(res['ok'])
        self.assertTrue(any('آینه' in m for m in _msgs(res)))

    def test_symmetry_valid_passes(self):
        res = _solve_ok(cabinet())
        self.assertTrue(res['ok'], res['errors'])

    def test_containment_violation(self):
        doc = cabinet()
        doc['parts'][3]['holes'].append(
            {'k': 'h_out', 'kind': 'drill', 'face': '6',
             'x': 'L + 50', 'y': 100, 'dia': 2, 'depth': 2, 'rule': 'param'})
        res = _solve_ok(doc)
        self.assertFalse(res['ok'])
        self.assertTrue(any('بیرون بدنه' in m for m in _msgs(res)))

    def test_front_overlap_violation(self):
        doc = cabinet()
        # درب دوم که با درب اول هم‌پوشان است
        second = copy.deepcopy(doc['parts'][6])
        second['id'] = 'p_door2'
        second['name'] = 'درب دوم'
        second['anchor']['pos']['y'] = 'plinth + L/2 - 200'
        doc['parts'].append(second)
        res = _solve_ok(doc)
        self.assertFalse(res['ok'])
        self.assertTrue(any('هم‌پوشانی جلو' in m for m in _msgs(res)))


if __name__ == '__main__':
    unittest.main()
