# -*- coding: utf-8 -*-
"""مأموریت درب فرم‌رفتگی + CNC پارامتریک (خالص — بدون Django).

پوشش:
- اسکیما: اعتبارسنجی profile (recess) و cnc (متن/محور/مبنای طول)؛
- solve: ارزیابی عبارت‌های پروفایل با پارامترها + ردِ فرورفتگی ≥ ضخامت؛
- machine: تولید .cnc کشیده‌شده در خروجی سفارش + گزارش صادقانهٔ شکست.
"""

import copy
import os
import unittest

from geometry.core.machine import machine_files
from geometry.core.schema import validate_blueprint
from geometry.core.solve import solve

_HERE = os.path.dirname(__file__)
_SAMPLE_CNC = os.environ.get(
    'CF_SAMPLE_CNC',
    os.path.abspath(os.path.join(_HERE, '..', '..', 'cnc_resizer',
                                'sample.cnc')))


def _doc_with_door(**overrides):
    doc = {
        'schema_version': 2,
        'units': 'mm',
        'params': [
            {'key': 'W', 'label': 'پهنا', 'expr': 600, 'min': 400,
             'max': 1200, 'body': 'W'},
            {'key': 'H', 'label': 'ارتفاع', 'expr': 2000, 'min': 1000,
             'max': 4000, 'body': 'H'},
            {'key': 'D', 'label': 'عمق', 'expr': 560, 'min': 300,
             'max': 800, 'body': 'D'},
            {'key': 'fr', 'label': 'پهنای قاب', 'expr': 70, 'min': 20,
             'max': 150},
        ],
        'parts': [
            {'id': 'p_side', 'name': 'وادار', 'role': 'panel_v', 'qty': 2,
             'size': {'L': 'H', 'Wd': 'D - 4', 'T': 16},
             'anchor': {'kind': 'side', 'side': 'left'},
             'status': 'approved', 'holes': []},
            {'id': 'p_door', 'name': 'درب', 'role': 'door', 'qty': 1,
             'size': {'L': 'W - 4', 'Wd': 'H - 4', 'T': 18},
             'anchor': {'kind': 'absolute',
                        'pos': {'x': 'W/2', 'y': 'H/2', 'z': 'D/2'}},
             'orient': {'u': [0, 1, 0], 'v': [1, 0, 0], 'n6': [0, 0, 1]},
             'status': 'approved', 'holes': [],
             'profile': {'kind': 'recess', 'frame': 'fr', 'depth': 8,
                         'mid': 90}},
        ],
        'joints': [], 'constraints': [], 'meta': {},
    }
    door = doc['parts'][1]
    for k, v in overrides.items():
        door[k] = v
    return doc, doc['parts'][1]


class ProfileSchemaTest(unittest.TestCase):
    def test_valid_profile_and_cnc_parse(self):
        with open(_SAMPLE_CNC, encoding='utf-8') as f:
            text = f.read()
        doc, door = _doc_with_door(
            cnc={'text': text, 'axis': 'Wd', 'base': 'H - 4', 'dia': 8})
        _, errors = validate_blueprint(doc)
        self.assertEqual(errors, [])

    def test_unknown_profile_kind_rejected(self):
        doc, door = _doc_with_door()
        door['profile']['kind'] = 'molded'
        _, errors = validate_blueprint(doc)
        self.assertTrue(any('profile.kind' in e['where'] for e in errors))

    def test_profile_requires_frame_and_depth(self):
        doc, door = _doc_with_door()
        del door['profile']['frame']
        del door['profile']['depth']
        _, errors = validate_blueprint(doc)
        wheres = {e['where'] for e in errors}
        self.assertIn('parts[p_door].profile.frame', wheres)
        self.assertIn('parts[p_door].profile.depth', wheres)

    def test_profile_unknown_param_reference_rejected(self):
        doc, door = _doc_with_door()
        door['profile']['frame'] = 'nope'
        _, errors = validate_blueprint(doc)
        self.assertTrue(any('profile.frame' in e['where'] for e in errors))

    def test_cnc_text_must_be_gcode(self):
        doc, door = _doc_with_door(
            cnc={'text': 'hello world', 'axis': 'Wd', 'base': 2000})
        _, errors = validate_blueprint(doc)
        self.assertTrue(any('cnc.text' in e['where'] for e in errors))

    def test_cnc_axis_and_base_validated(self):
        doc, door = _doc_with_door(
            cnc={'text': 'G1 X1 Y2\n', 'axis': 'X9', 'base': 'zz'})
        _, errors = validate_blueprint(doc)
        wheres = {e['where'] for e in errors}
        self.assertIn('parts[p_door].cnc.axis', wheres)
        self.assertIn('parts[p_door].cnc.base', wheres)


class ProfileSolveTest(unittest.TestCase):
    def test_profile_expressions_resolved(self):
        doc, _ = _doc_with_door()
        res = solve(doc)
        self.assertTrue(res['ok'], res['errors'])
        door = next(it for it in res['instances'] if it['role'] == 'door')
        self.assertEqual(door['profile'],
                         {'kind': 'recess', 'frame': 70.0, 'depth': 8.0,
                          'mid': 90.0})
        # عبارت پارامتریک: قاب با fr می‌جنبد
        res2 = solve(doc, {'fr': 100})
        door2 = next(it for it in res2['instances'] if it['role'] == 'door')
        self.assertEqual(door2['profile']['frame'], 100.0)

    def test_recess_deeper_than_thickness_rejected(self):
        doc, _ = _doc_with_door()
        doc['parts'][1]['profile']['depth'] = 'T + 1'   # 19 > 18
        res = solve(doc)
        self.assertFalse(res['ok'])
        self.assertTrue(any('depth' in e['where'] or 'فرورفتگی' in e['message']
                            for e in res['errors']), res['errors'])

    def test_negative_frame_rejected(self):
        doc, _ = _doc_with_door()
        # عبارت منفی — مقدار پارامتر clamp می‌شود ولی عبارت پروفایل نه
        doc['parts'][1]['profile']['frame'] = '-fr'
        res = solve(doc)
        self.assertFalse(res['ok'])
        self.assertTrue(any('profile.frame' in e['where'] for e in res['errors']),
                        res['errors'])


class _Rev:
    number = 7


class MachineCncTest(unittest.TestCase):
    def test_cnc_resized_to_order_size(self):
        with open(_SAMPLE_CNC, encoding='utf-8') as f:
            text = f.read()
        doc, _ = _doc_with_door(
            cnc={'text': text, 'axis': 'Wd', 'base': 1090, 'dia': 8})
        res = solve(doc, {'H': 2200})          # درب: Wd = H-4 = 2196
        self.assertTrue(res['ok'])
        files, manifest = machine_files(res, _Rev())
        cnc_names = [f for f in files if f.endswith('.cnc')]
        self.assertEqual(len(cnc_names), 1)
        # دلتا = 2196 - 1090 = 1106 — طول مسیر ابزار دقیقاً همین‌قدر رشد می‌کند
        rep = manifest['cnc'][0]
        self.assertTrue(rep['ok'])
        self.assertEqual(rep['delta'], 1106.0)
        self.assertAlmostEqual(
            rep['length_after'] - rep['length_before'], 1106.0, places=3)
        self.assertEqual(manifest['panels']['p_door']['cnc'], cnc_names[0])
        self.assertEqual(manifest['panels']['p_door']['profile']['depth'], 8.0)

    def test_cnc_base_evaluated_at_doc_defaults(self):
        """مبنای فایل با پیش‌فرض‌های سند حل می‌شود، نه با اندازهٔ سفارش.

        فایل برای درب ۱۹۹۶ (H=2000) نوشته شده؛ سفارش H=2200 → درب ۲۱۹۶
        → دیلتا = +۲۰۰. اگر مبنای عبارت‌دار با پارامترهای «سفارش» حل شود
        دیلتا همیشه صفر می‌شود و فایل هرگز تغییر نمی‌کند (باگ واقعی)."""
        doc, _ = _doc_with_door(
            cnc={'text': open(_SAMPLE_CNC, encoding='utf-8').read(),
                 'axis': 'Wd', 'base': 'H - 4', 'dia': 8})
        res = solve(doc, {'H': 2200})
        self.assertTrue(res['ok'])
        files, manifest = machine_files(res, _Rev())
        rep = manifest['cnc'][0]
        self.assertTrue(rep['ok'])
        self.assertEqual(rep['base'], 1996.0)      # H پیش‌فرض = 2000
        self.assertEqual(rep['delta'], 200.0)      # 2196 - 1996

    def test_cnc_failure_is_honest_not_blocking(self):
        # متن G-code معتبر از نظر صیغه ولی بدون کانتور قابل تشخیص —
        # موتور رد می‌کند؛ فایل cnc ساخته نمی‌شود ولی بقیهٔ خروجی سالم است
        doc, _ = _doc_with_door(
            cnc={'text': 'G21\nG0 X0 Y0\nM2\n', 'axis': 'Wd', 'base': 2000})
        res = solve(doc)
        self.assertTrue(res['ok'])
        files, manifest = machine_files(res, _Rev())
        self.assertFalse([f for f in files if f.endswith('.cnc')])
        rep = manifest['cnc'][0]
        self.assertFalse(rep['ok'])
        self.assertIn('نپذیرفت', rep['error'])
        # پنل همچنان در مانیفست است و فایل scx/CUT تولید شده
        self.assertIn('p_door', manifest['panels'])
        self.assertTrue(any(f.endswith('.scx') for f in files))
        self.assertTrue(any(f.endswith('.CUT') for f in files))

    def test_no_cnc_no_noise(self):
        doc, _ = _doc_with_door()
        res = solve(doc)
        files, manifest = machine_files(res, _Rev())
        self.assertNotIn('cnc', manifest)
        self.assertFalse([f for f in files if f.endswith('.cnc')])


if __name__ == '__main__':
    unittest.main()
