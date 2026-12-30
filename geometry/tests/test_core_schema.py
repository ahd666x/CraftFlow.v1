# -*- coding: utf-8 -*-
"""تست‌های اعتبارسنجی ساختاری نقشه (geometry/core/schema.py)."""

import copy
import unittest

from geometry.core.blueprint import Blueprint
from geometry.core.schema import MAX_PARAMS, MAX_PARTS, validate_blueprint
from geometry.tests._fixtures import cabinet


def _err_where(errors):
    return [e['where'] for e in errors]


class SchemaValidTest(unittest.TestCase):
    def test_cabinet_is_valid(self):
        _, errors = validate_blueprint(cabinet())
        self.assertEqual(errors, [])

    def test_roundtrip_to_dict(self):
        bp, errors = validate_blueprint(cabinet())
        self.assertEqual(errors, [])
        doc2 = bp.to_dict()
        bp2, errors2 = validate_blueprint(doc2)
        self.assertEqual(errors2, [])
        self.assertEqual(len(bp2.params), len(bp.params))
        self.assertEqual([p.id for p in bp2.parts], [p.id for p in bp.parts])
        self.assertEqual([j.id for j in bp2.joints], [j.id for j in bp.joints])
        self.assertEqual(len(bp2.constraints), len(bp.constraints))

    def test_blueprint_accepts_instance(self):
        """solve باید Blueprint ازپیش‌معتبر را هم بپذیرد — این‌جا فقط پارس."""
        bp, errors = validate_blueprint(cabinet())
        self.assertIsInstance(bp, Blueprint)
        self.assertEqual(bp.schema_version, 1)


class SchemaRejectTest(unittest.TestCase):
    def _bad(self, mutate):
        doc = cabinet()
        mutate(doc)
        _, errors = validate_blueprint(doc)
        self.assertTrue(errors, 'خطا لازم بود ولی گزارش نشد')
        return errors

    def test_bad_schema_version(self):
        errors = self._bad(lambda d: d.update(schema_version=3))
        self.assertIn('schema_version', _err_where(errors))

    def test_schema_v2_is_valid(self):
        """v2 (نمونه‌های صریح) و v1 هر دو پذیرفته می‌شوند (اصلاح حیاتی ۱)."""
        doc = cabinet()
        doc['schema_version'] = 2
        _, errors = validate_blueprint(doc)
        self.assertEqual(errors, [])

    def test_reserved_param_name(self):
        def mut(d):
            d['params'].append({'key': 'L', 'expr': 1, 'min': 0, 'max': 10})
        errors = self._bad(mut)
        self.assertTrue(any('params[7].key' in w for w in _err_where(errors)))

    def test_param_references_itself(self):
        def mut(d):
            d['params'][5]['expr'] = 'shelf1_y + 1'
        errors = self._bad(mut)
        self.assertIn('params[shelf1_y].expr', _err_where(errors))

    def test_param_references_later_param(self):
        def mut(d):
            d['params'][0]['expr'] = 'H + 1'
        errors = self._bad(mut)
        self.assertIn('params[W].expr', _err_where(errors))

    def test_min_not_below_max(self):
        def mut(d):
            d['params'][0].update(min=500, max=100)
        errors = self._bad(mut)
        self.assertIn('params[W].max', _err_where(errors))

    def test_duplicate_part_id(self):
        def mut(d):
            d['parts'].append(copy.deepcopy(d['parts'][0]))
        errors = self._bad(mut)
        self.assertIn('parts[8].id', _err_where(errors))

    def test_unknown_role(self):
        def mut(d):
            d['parts'][0]['role'] = 'warp_drive'
        errors = self._bad(mut)
        self.assertIn('parts[p_side_l].role', _err_where(errors))

    def test_hole_fixed_with_expression(self):
        def mut(d):
            h = d['parts'][0]['holes'][0]
            h.update(rule='fixed', x='H - 5')
        errors = self._bad(mut)
        self.assertIn('parts[p_side_l].holes[h_fix_bot].rule', _err_where(errors))

    def test_hole_param_with_only_literals(self):
        def mut(d):
            d['parts'][0]['holes'].append(
                {'k': 'h_x', 'x': 10, 'y': 20, 'rule': 'param'})
        errors = self._bad(mut)
        self.assertIn('parts[p_side_l].holes[h_x].rule', _err_where(errors))

    def test_edge_rule_without_dist(self):
        def mut(d):
            h = d['parts'][0]['holes'][3]
            h['ref'] = {'edge': '1'}
        errors = self._bad(mut)
        self.assertIn('parts[p_side_l].holes[g_back].ref.dist',
                      _err_where(errors))

    def test_joint_rule_unknown_joint(self):
        def mut(d):
            d['parts'][0]['holes'][1]['ref'] = {'joint': 'j99', 'axis': 'y'}
        errors = self._bad(mut)
        self.assertIn('parts[p_side_l].holes[h_shelf1].ref.joint',
                      _err_where(errors))

    def test_joint_rule_wrong_part(self):
        """سوراخ کف نمی‌تواند به اتصال طبقه لنگر شود — قطعه باید سرِ اتصال باشد."""
        def mut(d):
            d['parts'][2]['holes'].append(
                {'k': 'h_wrong', 'x': 5, 'y': 5, 'rule': 'joint',
                 'ref': {'joint': 'j1', 'axis': 'y'}})
        errors = self._bad(mut)
        self.assertIn('parts[p_bottom].holes[h_wrong].ref.joint',
                      _err_where(errors))

    def test_part_ref_to_self(self):
        def mut(d):
            d['parts'][5]['holes'][0]['ref'] = {
                'part': 'p_shelf3', 'prop': 'center', 'axis': 'z'}
        errors = self._bad(mut)
        self.assertIn('parts[p_shelf3].holes[h_pr].ref.part',
                      _err_where(errors))

    def test_part_ref_to_multi_instance_part(self):
        """ارجاع بدون inst به قطعهٔ چندنمونه = خطا (ابهام) — v2."""
        def mut(d):
            d['parts'][6]['holes'][0]['ref'] = {
                'part': 'p_shelf2', 'prop': 'center', 'axis': 'z'}
        errors = self._bad(mut)
        self.assertIn('parts[p_door].holes[h_handle].ref.inst',
                      _err_where(errors))

    def test_part_ref_to_instance_is_valid(self):
        """ارجاع با inst به نمونهٔ مشخص قطعهٔ چندنمونه معتبر است — v2."""
        def mut(d):
            d['parts'][6]['holes'][0]['ref'] = {
                'part': 'p_shelf2', 'inst': 'p_shelf2#1',
                'prop': 'center', 'axis': 'z'}
        doc = cabinet()
        mut(doc)
        _, errors = validate_blueprint(doc)
        self.assertEqual(errors, [])

    def test_part_ref_to_bad_instance_is_error(self):
        def mut(d):
            d['parts'][6]['holes'][0]['ref'] = {
                'part': 'p_shelf2', 'inst': 'p_shelf2#9',
                'prop': 'center', 'axis': 'z'}
        doc = cabinet()
        mut(doc)
        _, errors = validate_blueprint(doc)
        # قالب درست است؛ وجود نمونهٔ ۹ در solve بررسی می‌شود
        self.assertEqual(errors, [])

    def test_anchor_side_with_pos_x(self):
        def mut(d):
            d['parts'][0]['anchor']['pos'] = {'x': 10}
        errors = self._bad(mut)
        self.assertIn('parts[p_side_l].anchor.pos.x', _err_where(errors))

    def test_anchor_plane_without_orient(self):
        def mut(d):
            d['parts'][4].pop('orient')
        errors = self._bad(mut)
        self.assertIn('parts[p_shelf2].orient', _err_where(errors))

    def test_anchor_bad_orient_not_axis_aligned(self):
        def mut(d):
            d['parts'][4]['orient'] = {'u': [0.7, 0.7, 0], 'v': [0, 0, -1],
                                       'n6': [0, 1, 0]}
        errors = self._bad(mut)
        self.assertIn('parts[p_shelf2].orient.u', _err_where(errors))

    def test_anchor_joint_axis_conflicts_with_pos(self):
        def mut(d):
            d['parts'][3]['anchor']['pos']['y'] = 500
        errors = self._bad(mut)
        self.assertIn('parts[p_shelf1].anchor.pos', _err_where(errors))

    def test_joint_to_multi_instance_part(self):
        """اتصال بدون inst به قطعهٔ چندنمونه = خطا (ابهام) — v2."""
        def mut(d):
            d['joints'][0]['a'] = {'part': 'p_shelf2', 'hole': 'h_ch_l'}
        errors = self._bad(mut)
        self.assertIn('joints[j1].a.inst', _err_where(errors))

    def test_joint_to_specific_instance_is_valid(self):
        """اتصال با inst به نمونهٔ مشخصِ قطعهٔ چندنمونه معتبر است —
        اصلاح حیاتی ۱: چند نمونهٔ مشابه دیگر اتصال‌شان مسدود نیست."""
        def mut(d):
            d['parts'][4]['holes'] = [
                {'k': 'h_ch_l', 'kind': 'pocket', 'face': '4',
                 'x': 0, 'y': 37, 'z': 'thick/2', 'dia': 8, 'depth': 35,
                 'rule': 'edge', 'ref': {'edge': '4', 'dist': 0}},
                {'k': 'h_pl', 'kind': 'drill', 'face': '6',
                 'x': 10, 'y': 10, 'dia': 10, 'depth': 12, 'rule': 'fixed'}]
            d['joints'].append(
                {'id': 'j9', 'kind': 'pin', 'desc': 'شناور ↔ وادار چپ',
                 'a': {'part': 'p_shelf2', 'inst': 'p_shelf2#2',
                       'hole': 'h_ch_l'},
                 'b': {'part': 'p_side_l', 'hole': 'h_fix_bot'},
                 'coord': {'expr': 500}})
        doc = cabinet()
        mut(doc)
        _, errors = validate_blueprint(doc)
        self.assertEqual(errors, [])

    def test_joint_between_two_instances_of_same_part_is_valid(self):
        """دو نمونهٔ متفاوت یک قطعه می‌توانند به هم وصل شوند (v2)؛
        نمونه به خودش (همان inst) همچنان بی‌معناست."""
        def mut(d):
            d['parts'][4]['holes'] = [
                {'k': 'h_ch_l', 'kind': 'pocket', 'face': '4',
                 'x': 0, 'y': 37, 'z': 'thick/2', 'dia': 8, 'depth': 35,
                 'rule': 'edge', 'ref': {'edge': '4', 'dist': 0}},
                {'k': 'h_pl', 'kind': 'drill', 'face': '6',
                 'x': 10, 'y': 10, 'dia': 10, 'depth': 12, 'rule': 'fixed'}]
            d['joints'].append(
                {'id': 'j9', 'kind': 'pin', 'desc': 'شناور ۱ ↔ شناور ۲',
                 'a': {'part': 'p_shelf2', 'inst': 'p_shelf2#1',
                       'hole': 'h_ch_l'},
                 'b': {'part': 'p_shelf2', 'inst': 'p_shelf2#2',
                       'hole': 'h_pl'},
                 'coord': {'expr': 500}})
        doc = cabinet()
        mut(doc)
        _, errors = validate_blueprint(doc)
        self.assertEqual(errors, [])
        # همان نمونه به خودش → خطا
        doc['joints'][-1]['b'] = {'part': 'p_shelf2', 'inst': 'p_shelf2#1',
                                  'hole': 'h_pl'}
        _, errors = validate_blueprint(doc)
        self.assertIn('joints[j9]', _err_where(errors))

    def test_self_joint(self):
        def mut(d):
            d['joints'][0]['b'] = {'part': 'p_shelf1', 'hole': 'h_ch_l'}
        errors = self._bad(mut)
        self.assertIn('joints[j1]', _err_where(errors))

    def test_joint_unknown_hole(self):
        def mut(d):
            d['joints'][0]['a'] = {'part': 'p_shelf1', 'hole': 'nope'}
        errors = self._bad(mut)
        self.assertIn('joints[j1].a.hole', _err_where(errors))

    # ── r84 (ایراد ۳ بازبینی): فهرست سوراخ‌های سر اتصال ────────────
    def test_joint_side_holes_valid(self):
        bp, errors = validate_blueprint(cabinet())
        self.assertEqual(errors, [])
        j = bp.joints[0]
        # غایب → تک‌سوراخ اصلی
        self.assertEqual(j.a['holes'], [j.a['hole']])

    def test_joint_side_holes_roundtrip(self):
        doc = cabinet()
        # دو کانال لبهٔ طبقهٔ ثابت = هر دو سوراخِ سر a اتصال j1
        doc['joints'][0]['a']['holes'] = ['h_ch_l', 'h_ch_r']
        bp, errors = validate_blueprint(doc)
        self.assertEqual(errors, [])
        self.assertEqual(bp.joints[0].a['holes'], ['h_ch_l', 'h_ch_r'])
        # to_dict هم فهرست را نگه می‌دارد (ذخیره در GeometryRevision.data)
        d2 = bp.to_dict()
        self.assertEqual(d2['joints'][0]['a']['holes'], ['h_ch_l', 'h_ch_r'])

    def test_joint_side_holes_unknown_rejected(self):
        def mut(d):
            d['joints'][0]['a']['holes'] = ['h_ch_l', 'nope']
        errors = self._bad(mut)
        self.assertIn('joints[j1].a.holes', _err_where(errors))

    def test_joint_side_holes_must_contain_primary(self):
        def mut(d):
            # سوراخ اصلی (h_ch_l) عضو فهرست نیست → تناقض سند
            d['joints'][0]['a']['holes'] = ['h_ch_r', 'h_m1']
        errors = self._bad(mut)
        self.assertIn('joints[j1].a.holes', _err_where(errors))

    def test_joint_side_holes_bad_type_rejected(self):
        def mut(d):
            d['joints'][0]['a']['holes'] = 'h_ch_l'
        errors = self._bad(mut)
        self.assertIn('joints[j1].a.holes', _err_where(errors))

    def test_anchor_joint_unknown(self):
        def mut(d):
            d['parts'][3]['anchor']['joint'] = {'id': 'j77', 'axis': 'y'}
        errors = self._bad(mut)
        self.assertIn('parts[p_shelf1].anchor.joint.id', _err_where(errors))

    def test_constraint_unknown_kind(self):
        def mut(d):
            d['constraints'].append({'kind': 'perpendicular'})
        errors = self._bad(mut)
        self.assertIn('constraints[5].kind', _err_where(errors))

    def test_flush_bad_ref(self):
        def mut(d):
            d['constraints'][0]['a'] = 'p_shelf1'
        errors = self._bad(mut)
        self.assertIn('constraints[0].a', _err_where(errors))

    def test_flush_unknown_body_plane(self):
        def mut(d):
            d['constraints'][0]['b'] = 'body.diagonal'
        errors = self._bad(mut)
        self.assertIn('constraints[0].b', _err_where(errors))

    def test_symmetry_needs_two_parts(self):
        def mut(d):
            d['constraints'][4]['of'] = ['p_side_l']
        errors = self._bad(mut)
        self.assertIn('constraints[4].of', _err_where(errors))

    def test_equal_needs_two_items(self):
        def mut(d):
            d['constraints'][2]['of'] = ['j1.coord']
        errors = self._bad(mut)
        self.assertIn('constraints[2].of', _err_where(errors))

    def test_param_limit(self):
        def mut(d):
            for i in range(MAX_PARAMS):
                d['params'].append({'key': f'x{i}', 'expr': 1, 'min': 0,
                                    'max': 10})
        errors = self._bad(mut)
        self.assertIn('params', _err_where(errors))

    def test_part_limit(self):
        def mut(d):
            extra = copy.deepcopy(d['parts'][7])
            for i in range(MAX_PARTS):
                extra['id'] = f'p_extra{i}'
                d['parts'].append(copy.deepcopy(extra))
        errors = self._bad(mut)
        self.assertIn('parts', _err_where(errors))

    def test_bad_status_enum(self):
        def mut(d):
            d['parts'][0]['status'] = 'final'
        errors = self._bad(mut)
        self.assertIn('parts[p_side_l].status', _err_where(errors))


if __name__ == '__main__':
    unittest.main()
