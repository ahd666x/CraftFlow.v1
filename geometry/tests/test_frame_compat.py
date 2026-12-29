# -*- coding: utf-8 -*-
"""تست سازگاری لایه‌های انتقال‌یافته (r58) — هویت یک منبع حقیقت.

هسته و لایه‌های قدیمی product باید هم‌کلاس و هم‌رفتار باشند؛ Testهای
محصول (drill_archive/drill_studio/recipes) این را در مقیاس کامل می‌سنجند —
اینجا فقط هویت اسم‌ها و ریاضیات پایه.
"""

import unittest

import geometry.core.expr as ge
import geometry.core.frame as gf
import product.drill_archive as da
import product.drill_studio as ds
import product.model3d_expr as old_expr
from geometry.core.expr import ExprError, expr_names
from geometry.core.frame import Frame, box_size, hole_world


class IdentityTest(unittest.TestCase):
    def test_frame_is_one_class(self):
        self.assertIs(ds.Frame, gf.Frame)

    def test_pass_tol_shared(self):
        self.assertEqual(ds.PASS_TOL_MM, gf.PASS_TOL_MM)
        self.assertEqual(gf.PASS_TOL_MM, 1.5)

    def test_drill_archive_box_is_core_box(self):
        self.assertIs(da._box, gf.box_size)

    def test_expr_shim_identity(self):
        self.assertIs(old_expr.eval_expr, ge.eval_expr)
        self.assertIs(old_expr.ExprError, ExprError)

    def test_hole_world_shared(self):
        self.assertIs(ds.hole_world, gf.hole_world)


class FrameMathTest(unittest.TestCase):
    def _shelf_frame(self):
        # طبقه: u از چپ، v از جلو، صورت ۶ بالا — عین فیکسچر
        return Frame('طبقه', (160, 484, 310), (288, 16, 580),
                     (1.0, 0.0, 0.0), (0.0, 0.0, -1.0), (0.0, 1.0, 0.0))

    def test_inv_project_roundtrip(self):
        fr = self._shelf_frame()
        for u, v in ((0, 0), (144, 290), (288, 580), (37, 100)):
            pt = fr.point(u, v)
            u2, v2 = fr.inv_project(pt)
            self.assertAlmostEqual(u, u2, places=6)
            self.assertAlmostEqual(v, v2, places=6)

    def test_edge_hole_entry(self):
        """کانال لبهٔ چپ طبقه: ورودش باید روی صفحهٔ داخلی وادار چپ (x=16) باشد."""
        fr = self._shelf_frame()
        pt = fr.entry(0, 37, '4', 8.0)
        self.assertEqual(pt, [16.0, 484.0, 563.0])
        self.assertEqual(fr.axis('4'), [1.0, 0.0, 0.0])

    def test_hole_world_passes_fields(self):
        fr = self._shelf_frame()

        class H:
            kind = 'pocket'
            face = '4'
            x, y = 0.0, 37.0
            dia, depth = 8.0, 35.0
            z = 8.0
            width = end_x = end_y = None
            tag = 'j1'
        w = hole_world(fr, H())
        self.assertEqual(w['world'], [16.0, 484.0, 563.0])
        self.assertEqual(w['tag'], 'j1')
        self.assertEqual(w['dia'], 8.0)

    def test_box_size_axis_aligned(self):
        self.assertEqual(box_size((0, 1, 0), 2000, (0, 0, -1), 600, (1, 0, 0), 16),
                         (16, 2000, 600))


class ExprNamesTest(unittest.TestCase):
    def test_names_extracted(self):
        self.assertEqual(expr_names('H - 100 + T/2'), {'H', 'T'})

    def test_bad_syntax_raises(self):
        with self.assertRaises(ExprError):
            expr_names('D - ')


if __name__ == '__main__':
    unittest.main()
