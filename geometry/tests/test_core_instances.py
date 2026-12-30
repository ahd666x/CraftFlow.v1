# -*- coding: utf-8 -*-
"""تست‌های اسکیمای v2 — جداسازی Part/Instance (اصلاح حیاتی ۱ — مأموریت §۴).

سناریوهای مأموریت که این‌جا اثبات می‌شوند:
  ۷  چند Instance از یک Part — هر نمونه مستقل: لنگر، جهت‌گیری، اتصال.
     (تست «تعداد» در test_core_solve؛ این‌جا ساختار سند.)
- نمونه‌های صریح با instances[]؛ سوراخ مشترک + بازنویسی قاعده + اختصاصی.
- سازگاری v1: سند بدون instances[] دقیقاً رفتار قبلی.
- DrillFeature §۵: through (عبوری/کور) و src (منبع استخراج).
"""

import copy
import unittest

from geometry.core.schema import validate_blueprint
from geometry.core.solve import solve
from geometry.tests._fixtures import cabinet


def _err_where(errors):
    return [e['where'] for e in errors]


def shelf_triple():
    """سه طبقهٔ یکسان = یک Part + سه Instance صریح (مأموریت §۴).

    سه طبقه از نظر طول/عرض/ضخامت/متریال/بارکد یکسان‌اند اما هر سه
    نمونهٔ مستقل با اتصال و ارتفاع خودشان‌اند. ابعاد/سوراخ‌ها مشترک‌اند
    (تعریف واحد Part) و لنگر هر نمونه مستقل است."""
    doc = cabinet()
    # طبقهٔ شناور دو-نمونه‌ای v1 حذف و با سه نمونهٔ صریح جایگزین می‌شود
    doc['parts'] = [p for p in doc['parts'] if p['id'] != 'p_shelf2']
    shelf = {
        'id': 'p_shelf', 'name': 'طبقه', 'role': 'shelf',
        'size': {'L': 'W - 2*thick', 'Wd': 'D - 20', 'T': 'thick'},
        'holes': [
            {'k': 'h_ch_l', 'kind': 'pocket', 'face': '4',
             'x': 0, 'y': 37, 'z': 'thick/2', 'dia': 8, 'depth': 35,
             'rule': 'edge', 'ref': {'edge': '4', 'dist': 0}, 'status': 'approved'},
            {'k': 'h_ch_r', 'kind': 'pocket', 'face': '3',
             'x': 0, 'y': 37, 'z': 'thick/2', 'dia': 8, 'depth': 35,
             'rule': 'edge', 'ref': {'edge': '3', 'dist': 0}, 'status': 'approved'},
        ],
        'source': {'kind': 'bom'}, 'barcode': 'x600.0.2.SH',
        'status': 'approved',
        'instances': [
            {'id': 'shelf_a', 'anchor': {'kind': 'plane',
                                         'pos': {'x': 'W/2', 'y': 600,
                                                 'z': 'D - Wd/2'}},
             'orient': {'u': [1, 0, 0], 'v': [0, 0, -1], 'n6': [0, 1, 0]}},
            {'id': 'shelf_b', 'anchor': {'kind': 'plane',
                                          'pos': {'x': 'W/2', 'y': 1200,
                                                  'z': 'D - Wd/2'}},
             'orient': {'u': [1, 0, 0], 'v': [0, 0, -1], 'n6': [0, 1, 0]}},
            {'id': 'shelf_c', 'anchor': {'kind': 'plane',
                                          'pos': {'x': 'W/2', 'y': 1600,
                                                  'z': 'D - Wd/2'}},
             'orient': {'u': [1, 0, 0], 'v': [0, 0, -1], 'n6': [0, 1, 0]}},
        ],
    }
    doc['parts'].append(shelf)
    return doc


class InstanceSchemaTest(unittest.TestCase):
    def test_shelf_triple_is_valid(self):
        _, errors = validate_blueprint(shelf_triple())
        self.assertEqual(errors, [])

    def test_roundtrip_keeps_instances(self):
        bp, errors = validate_blueprint(shelf_triple())
        self.assertEqual(errors, [])
        doc2 = bp.to_dict()
        bp2, errors2 = validate_blueprint(doc2)
        self.assertEqual(errors2, [])
        p = next(q for q in bp2.parts if q.id == 'p_shelf')
        self.assertEqual([it.id for it in p.instances],
                         ['shelf_a', 'shelf_b', 'shelf_c'])
        self.assertEqual([h.k for h in p.holes], ['h_ch_l', 'h_ch_r'])

    def test_part_anchor_forbidden_with_instances(self):
        doc = shelf_triple()
        p = next(q for q in doc['parts'] if q['id'] == 'p_shelf')
        p['anchor'] = {'kind': 'loose'}
        _, errors = validate_blueprint(doc)
        self.assertIn('parts[p_shelf].anchor', _err_where(errors))

    def test_instance_anchor_required(self):
        doc = shelf_triple()
        p = next(q for q in doc['parts'] if q['id'] == 'p_shelf')
        p['instances'][1].pop('anchor')
        _, errors = validate_blueprint(doc)
        self.assertTrue(any('instances[shelf_b].anchor' in w
                            for w in _err_where(errors)))

    def test_instance_ids_globally_unique(self):
        doc = shelf_triple()
        doc['parts'][0]['instances'] = [
            {'id': 'shelf_b', 'anchor': {'kind': 'side', 'side': 'left'}}]
        _, errors = validate_blueprint(doc)
        self.assertTrue(any('instances[shelf_b].id' in w
                            for w in _err_where(errors)))

    def test_instance_id_colliding_with_part_id(self):
        doc = shelf_triple()
        doc['parts'][0]['instances'] = [
            {'id': 'p_door', 'anchor': {'kind': 'side', 'side': 'left'}}]
        _, errors = validate_blueprint(doc)
        self.assertTrue(any('instances[p_door].id' in w
                            for w in _err_where(errors)))

    def test_qty_must_match_instance_count(self):
        doc = shelf_triple()
        p = next(q for q in doc['parts'] if q['id'] == 'p_shelf')
        p['qty'] = 2
        _, errors = validate_blueprint(doc)
        self.assertIn('parts[p_shelf].qty', _err_where(errors))

    def test_joint_side_needs_inst_for_explicit_instances(self):
        doc = shelf_triple()
        doc['joints'].append(
            {'id': 'j9', 'kind': 'confirmat', 'desc': 'طبقه ↔ وادار چپ',
             'a': {'part': 'p_shelf', 'hole': 'h_ch_l'},
             'b': {'part': 'p_side_l', 'hole': 'h_fix_bot'},
             'coord': {'expr': 600}})
        _, errors = validate_blueprint(doc)
        self.assertIn('joints[j9].a.inst', _err_where(errors))

    def test_joint_side_with_inst_is_valid(self):
        doc = shelf_triple()
        doc['joints'].append(
            {'id': 'j9', 'kind': 'confirmat', 'desc': 'طبقه ↔ وادار چپ',
             'a': {'part': 'p_shelf', 'inst': 'shelf_b', 'hole': 'h_ch_l'},
             'b': {'part': 'p_side_l', 'hole': 'h_fix_bot'},
             'coord': {'expr': 1200}})
        _, errors = validate_blueprint(doc)
        self.assertEqual(errors, [])

    def test_hole_rules_reference_real_hole(self):
        doc = shelf_triple()
        p = next(q for q in doc['parts'] if q['id'] == 'p_shelf')
        p['instances'][0]['hole_rules'] = {
            'nope': {'rule': 'joint', 'ref': {'joint': 'j1', 'axis': 'y'}}}
        _, errors = validate_blueprint(doc)
        self.assertTrue(any('hole_rules[nope]' in w for w in _err_where(errors)))

    def test_extra_hole_k_unique_across_part(self):
        doc = shelf_triple()
        p = next(q for q in doc['parts'] if q['id'] == 'p_shelf')
        p['instances'][0]['extra_holes'] = [
            {'k': 'h_ch_l', 'x': 5, 'y': 5, 'rule': 'fixed'}]
        _, errors = validate_blueprint(doc)
        self.assertTrue(any('instances[shelf_a].extra_holes' in w
                            for w in _err_where(errors)))

    def test_extra_hole_k_unique_across_instances(self):
        doc = shelf_triple()
        hole = {'k': 'h_extra', 'x': 5, 'y': 5, 'rule': 'fixed'}
        doc['parts'][-1]['instances'][0]['extra_holes'] = [dict(hole)]
        doc['parts'][-1]['instances'][1]['extra_holes'] = [dict(hole)]
        _, errors = validate_blueprint(doc)
        self.assertTrue(any('instances[shelf_b].extra_holes[h_extra].k'
                            in w for w in _err_where(errors)))

    def test_instance_status_override(self):
        doc = shelf_triple()
        p = next(q for q in doc['parts'] if q['id'] == 'p_shelf')
        p['status'] = 'approved'
        p['instances'][2]['status'] = 'proposed'
        bp, errors = validate_blueprint(doc)
        self.assertEqual(errors, [])
        p = next(q for q in bp.parts if q.id == 'p_shelf')
        self.assertIsNone(p.instances[0].status)
        self.assertEqual(p.instances[2].status, 'proposed')


class DrillFeatureTest(unittest.TestCase):
    """DrillFeature §۵ — through (عبوری/کور) و src (منبع استخراج)."""

    def test_through_and_src_parse_and_roundtrip(self):
        doc = cabinet()
        h = doc['parts'][0]['holes'][0]
        h['through'] = False
        h['src'] = 'scx:x600.0.2.L'
        bp, errors = validate_blueprint(doc)
        self.assertEqual(errors, [])
        hole = bp.parts[0].holes[0]
        self.assertIs(hole.through, False)
        self.assertEqual(hole.src, 'scx:x600.0.2.L')
        d2 = bp.to_dict()
        self.assertIs(d2['parts'][0]['holes'][0]['through'], False)
        self.assertEqual(d2['parts'][0]['holes'][0]['src'], 'scx:x600.0.2.L')

    def test_through_bad_type_rejected(self):
        doc = cabinet()
        doc['parts'][0]['holes'][0]['through'] = 'بله'
        _, errors = validate_blueprint(doc)
        self.assertIn('parts[p_side_l].holes[h_fix_bot].through',
                      _err_where(errors))

    def test_drill_file_hole_without_relation_is_fixed(self):
        """سوراخ استخراج‌شده از فایل دریل بدون رابطه = fixed، نه پارامتریک
        (مأموریت §۵: وضعیت نباید به‌اشتباه رابطه شناخته شود)."""
        doc = cabinet()
        res = solve(doc)
        self.assertTrue(res['ok'], res['errors'])
        inst = next(i for i in res['instances'] if i['part'] == 'p_side_l')
        h = next(h for h in inst['holes'] if h['k'] == 'h_fix_bot')
        self.assertEqual(h['rule'], 'fixed')
        # استنباط سروری عبوری/کور (§۷): عمق ۱۲ < ضخامت ۱۶−۰٫۵ → کور
        self.assertIs(h['through'], False)
        self.assertEqual(h['src'], '')

    def test_solve_carries_through_and_src(self):
        doc = cabinet()
        doc['parts'][0]['holes'][0]['through'] = True
        doc['parts'][0]['holes'][0]['src'] = 'scx:x600.0.2.L'
        res = solve(doc)
        inst = next(i for i in res['instances'] if i['part'] == 'p_side_l')
        h = next(h for h in inst['holes'] if h['k'] == 'h_fix_bot')
        self.assertIs(h['through'], True)
        self.assertEqual(h['src'], 'scx:x600.0.2.L')


class InstanceSolveTest(unittest.TestCase):
    def test_three_shelves_solve_independently(self):
        """سناریوی مأموریت: سه طبقهٔ یکسان = سه نمونهٔ مستقل (تست ۷)."""
        doc = shelf_triple()
        res = solve(doc)
        self.assertTrue(res['ok'], res['errors'])
        shelves = [i for i in res['instances'] if i['part'] == 'p_shelf']
        self.assertEqual(len(shelves), 3)
        self.assertEqual({i['id'] for i in shelves},
                         {'shelf_a', 'shelf_b', 'shelf_c'})
        # سه موقعیت مستقل
        self.assertEqual([i['pos'][1] for i in shelves], [600, 1200, 1600])
        # هندسهٔ مشترک: هر سه نمونه همان دو سوراخ مشترک را دارند
        for i in shelves:
            self.assertEqual({h['k'] for h in i['holes']},
                             {'h_ch_l', 'h_ch_r'})

    def test_v1_doc_solves_unchanged(self):
        """سند v1 (بدون instances[]) دقیقاً مثل قبل حل می‌شود."""
        doc = cabinet()
        res = solve(doc)
        self.assertTrue(res['ok'], res['errors'])
        ids = {i['id'] for i in res['instances']}
        self.assertIn('p_shelf2#1', ids)
        self.assertIn('p_shelf2#2', ids)

    def test_instance_hole_rules_override(self):
        """بازنویسی قاعدهٔ سوراخ مشترک روی یک نمونهٔ مشخص — بقیه دست‌نخورده.

        کانال لبهٔ طبقهٔ وسط ۱۰میلی از لبه فاصله می‌گیرد (قاعدهٔ edge با
        فاصلهٔ متفاوت)؛ دو نمونهٔ دیگر همان قاعدهٔ مشترک (فاصله ۰) را دارند."""
        doc = shelf_triple()
        p = next(q for q in doc['parts'] if q['id'] == 'p_shelf')
        p['instances'][1]['hole_rules'] = {
            'h_ch_l': {'rule': 'edge',
                       'ref': {'edge': '4', 'dist': 10}}}
        res = solve(doc)
        self.assertTrue(res['ok'], res['errors'])
        by_id = {i['id']: i for i in res['instances']}
        hb = next(h for h in by_id['shelf_b']['holes'] if h['k'] == 'h_ch_l')
        self.assertEqual(hb['rule'], 'edge')
        self.assertAlmostEqual(hb['x'], 10.0)
        for iid in ('shelf_a', 'shelf_c'):
            ha = next(h for h in by_id[iid]['holes'] if h['k'] == 'h_ch_l')
            self.assertEqual(ha['rule'], 'edge')
            self.assertAlmostEqual(ha['x'], 0.0)

    def test_instance_extra_holes(self):
        doc = shelf_triple()
        p = next(q for q in doc['parts'] if q['id'] == 'p_shelf')
        p['instances'][0]['extra_holes'] = [
            {'k': 'h_only_a', 'kind': 'drill', 'face': '6',
             'x': 30, 'y': 30, 'dia': 8, 'depth': 12, 'rule': 'fixed'}]
        res = solve(doc)
        by_id = {i['id']: i for i in res['instances']}
        self.assertIn('h_only_a', {h['k'] for h in by_id['shelf_a']['holes']})
        self.assertNotIn('h_only_a',
                         {h['k'] for h in by_id['shelf_b']['holes']})

    def test_joint_to_specific_instance_solves(self):
        """اتصال به نمونهٔ مشخص از قطعهٔ سه‌نمونه‌ای (تست ۷ + §۶)."""
        doc = shelf_triple()
        doc['parts'][0]['holes'].append(
            {'k': 'h_pin_b', 'kind': 'drill', 'face': '6',
             'x': 100, 'y': 37, 'dia': 5, 'depth': 10, 'rule': 'fixed',
             'status': 'approved'})
        p = next(q for q in doc['parts'] if q['id'] == 'p_shelf')
        p['holes'].append(
            {'k': 'h_pl', 'kind': 'drill', 'face': '6',
             'x': 60, 'y': 60, 'dia': 10, 'depth': 12, 'rule': 'fixed',
             'status': 'approved'})
        doc['joints'].append(
            {'id': 'j9', 'kind': 'pin', 'desc': 'طبقهٔ وسط ↔ وادار چپ',
             'a': {'part': 'p_shelf', 'inst': 'shelf_b', 'hole': 'h_pl'},
             'b': {'part': 'p_side_l', 'hole': 'h_pin_b'},
             'coord': {'expr': 1200}})
        res = solve(doc)
        self.assertTrue(res['ok'], res['errors'])
        j9 = next(j for j in res['joints'] if j['id'] == 'j9')
        self.assertEqual(j9['a']['inst'], 'shelf_b')
        self.assertTrue(j9['ok'])

    def test_part_ref_to_instance(self):
        """سوراخ وابسته به موقعیت نمونهٔ مشخص (نوع وابستگی Part Reference)."""
        doc = shelf_triple()
        door = next(q for q in doc['parts'] if q['id'] == 'p_door')
        door['holes'].append(
            {'k': 'h_ref_b', 'kind': 'drill', 'face': '6',
             'x': 'L/2', 'y': 'Wd/2', 'dia': 2, 'depth': 2,
             'rule': 'part_ref',
             'ref': {'part': 'p_shelf', 'inst': 'shelf_b',
                     'prop': 'hi', 'axis': 'y', 'off': 20}})
        res = solve(doc)
        self.assertTrue(res['ok'], res['errors'])
        door_i = next(i for i in res['instances'] if i['part'] == 'p_door')
        h = next(h for h in door_i['holes'] if h['k'] == 'h_ref_b')
        # ۲۰ بالاتر از سقف طبقهٔ وسط (۱۲۰۰ + ۸)
        self.assertAlmostEqual(h['world'][1], 1228.0, places=1)

    def test_constraint_on_instance(self):
        """قید روی نمونهٔ مشخص (نه قطعهٔ چندنمونهٔ مبهم)."""
        doc = shelf_triple()
        # کف طبقهٔ وسط: y=1200، نیم‌ضخامت ۸ → فاصله از کف = 1192
        doc['constraints'].append(
            {'kind': 'floor_dist', 'part': 'shelf_b', 'edge': 'floor',
             'dist': 1192})
        res = solve(doc)
        self.assertTrue(res['ok'], res['errors'])
        # حالت غلط: قید روی همهٔ نمونه‌ها (قطعهٔ سه‌نمونه بدون inst) = خطا
        doc['constraints'][-1]['part'] = 'p_shelf'
        _, errors = validate_blueprint(doc)
        self.assertTrue(any('constraints[5].part' in w
                            for w in _err_where(errors)))

    def test_explicit_instance_i_n_expressions(self):
        """عبارت‌های لنگر با i/n روی نمونه‌های صریح کار می‌کنند."""
        doc = shelf_triple()
        p = next(q for q in doc['parts'] if q['id'] == 'p_shelf')
        for k, it in enumerate(p['instances']):
            it['anchor'] = {'kind': 'plane',
                            'pos': {'x': 'W/2', 'y': 600 + i * 500 if False
                                    else 600 + k * 500,
                                    'z': 'D - Wd/2'}}
        # عبارت با i/n:
        for k, it in enumerate(p['instances']):
            it['anchor']['pos']['y'] = '600 + i*500'
        res = solve(doc)
        self.assertTrue(res['ok'], res['errors'])
        shelves = [i for i in res['instances'] if i['part'] == 'p_shelf']
        self.assertEqual([i['pos'][1] for i in shelves], [600, 1100, 1600])

    def test_multi_instance_move_is_independent(self):
        """جابه‌جایی یک نمونه نباید نمونه‌های دیگر را تکان دهد (تست ۹)."""
        doc = shelf_triple()
        res1 = solve(doc)
        before = {i['id']: i['pos'] for i in res1['instances']}
        # طبقهٔ وسط ۱۰۰ بالا می‌رود
        p = next(q for q in doc['parts'] if q['id'] == 'p_shelf')
        p['instances'][1]['anchor']['pos']['y'] = 1300
        res2 = solve(doc)
        after = {i['id']: i['pos'] for i in res2['instances']}
        self.assertEqual(after['shelf_b'][1], 1300)
        for iid in ('shelf_a', 'shelf_c', 'p_side_l', 'p_bottom'):
            self.assertEqual(after[iid], before[iid])


if __name__ == '__main__':
    unittest.main()
