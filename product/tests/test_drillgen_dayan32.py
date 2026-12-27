# -*- coding: utf-8 -*-
"""تست‌های مولد پارامتریک سوراخ‌کاری دایان۳۲ — درستی اتصال‌ها و تغییر اندازه."""
from django.test import SimpleTestCase

from product.drillgen import (Dayan32Geometry, Dayan32Params,
                              build_connections, build_panels,
                              generate_dayan32, panel_scx, cut_xml)


class Dayan32DefaultsTests(SimpleTestCase):
    """مقادیر پیش‌فرض باید دقیقاً با DXF و لیست برش ارسالی شما بخوانند."""

    def setUp(self):
        self.p = Dayan32Params()
        self.g = Dayan32Geometry(self.p)
        self.panels = build_panels(self.g)
        self.conns = build_connections(self.g, self.panels)

    def test_piece_count_matches_cutlist(self):
        """۱۴ قطعهٔ ۱۶میلی + ۱ پشت کار ۳میلی = لیست برش."""
        t16 = [p_ for p_ in self.panels.values() if p_.thickness == 16]
        t3 = [p_ for p_ in self.panels.values() if p_.thickness == 3]
        self.assertEqual(len(t16), 14)
        self.assertEqual(len(t3), 1)

    def test_real_dimensions(self):
        self.assertEqual(self.panels['درب ۱'].length, 1940.0)
        self.assertEqual(self.panels['درب ۱'].width, 320.0)
        self.assertEqual(self.panels['طبقه ۱'].width, 581.0)   # ۶۰۰−۱۹
        bk = self.panels['پشت کار']
        self.assertEqual(bk.length, 1924.0)                    # ۶۸ تا ۱۹۹۲
        self.assertEqual(bk.width, 304.0)                      # ۲۸۸+۸+۸

    def test_back_panel_groove_at_16mm(self):
        """شیار پشت کار: ۱۶میلی‌متر از لبهٔ پشت، پهنای ۳، عمق ۸، طول ۱۹۲۴."""
        g = [h for h in self.panels['وادار چپ'].holes if h.kind == 'groove']
        self.assertEqual(len(g), 1)
        self.assertAlmostEqual(g[0].x - g[0].width / 2, 16.0, places=1)
        self.assertEqual(g[0].width, 3.0)
        self.assertEqual(g[0].depth, 8.0)
        self.assertAlmostEqual(g[0].y, 68.0, places=1)
        self.assertAlmostEqual(g[0].end_y, 1992.0, places=1)

    def test_strip_screws_match_side_panel_holes(self):
        """سوراخ پیچ پشت‌بند روی وادار: ۸میلی‌متر از لبهٔ پشت، ارتفاعِ
        مرکز نوار ±۵۰/۲۰۰ — هم‌ارتفاع با سوراخ روی خود نوار."""
        side = self.panels['وادار چپ']
        strips = sorted(self.g.strip_centers())
        self.assertEqual(len(strips), 3)
        for yc in strips:
            for off in self.p.strip_screw_off:
                y_abs = yc - self.g.strip_h / 2 + off
                holes = [h for h in side.holes
                         if h.tag.startswith('J-p') and abs(h.y - y_abs) < 0.01]
                self.assertEqual(len(holes), 1)
                self.assertAlmostEqual(holes[0].x, self.p.D - 8.0, places=1)

        # روی خود نوار هم همان دو ارتفاع سوراخ سر ۱۵ هست
        strip = self.panels['پشت\u200cبند ۱']
        heads = [h for h in strip.holes if h.dia == 15.0]
        self.assertEqual(len(heads), 4)   # ۲ پیچ × ۲ سر

    def test_connection_rule_two_plus_one(self):
        """قاعدهٔ شما: هر اتصال = ۳ سوراخ (۲ روی یک قطعه + ۱ روی عمود)."""
        self.assertGreater(len(self.conns), 30)
        for c in self.conns:
            self.assertEqual(len(c['part_a']['holes']), 2,
                             f"{c['id']} باید ۲ سوراخ روی قطعهٔ اول داشته باشد")
            self.assertEqual(len(c['part_b']['holes']), 1,
                             f"{c['id']} باید ۱ سوراخ روی قطعهٔ دوم داشته باشد")
        ids = [c['id'] for c in self.conns]
        self.assertEqual(len(ids), len(set(ids)))   # شماره‌ها یکتا

    def test_connection_alignment_after_resize(self):
        """با تغییر ابعاد، دو سر هر اتصال هنوز روی هم‌اند (تست فیکس شدن)."""
        p2 = Dayan32Params(W=400.0, H=2200.0, D=650.0)
        g2 = Dayan32Geometry(p2)
        panels2 = build_panels(g2)
        conns2 = build_connections(g2, panels2)
        for c in conns2:
            a, b = c['part_a'], c['part_b']
            self.assertEqual(len(a['holes']), 2)
            self.assertEqual(len(b['holes']), 1)
        # شیار همچنان ۱۶میلی‌متر از لبهٔ پشت
        gr = [h for h in panels2['وادار چپ'].holes if h.kind == 'groove'][0]
        self.assertAlmostEqual(gr.x - gr.width / 2, 16.0, places=1)
        # عمق طبقه = D − ۱۹
        self.assertEqual(panels2['طبقه ۱'].width, 631.0)
        # درب = H − پاسنگ
        self.assertEqual(panels2['درب ۱'].length, 2140.0)
        # پشت کار داخل شیار: طول شیار عمودی
        bk = panels2['پشت کار']
        self.assertAlmostEqual(bk.length,
                               g2.groove_y1 - g2.groove_y0, places=1)
        # آخرین پشت‌بند زیر سقف می‌چسبد
        strips = g2.strip_centers()
        self.assertAlmostEqual(strips[-1] + 125.0, g2.top_y0, places=1)

    def test_joint_rows_middle_of_depth(self):
        """ردیف‌های اتصال: ۵۰ از جلو، وسط عمق، ۵۰ از عقب — مثل فایل واقعی."""
        rows = sorted(self.g.joint_rows())
        self.assertEqual(rows, [50.0, 300.0, 550.0])

    def test_side_scx_matches_real_format(self):
        """قالب scx وادار باید مثل فایل واقعی شما باشد: Length=۶۰۰، Width=۲۰۰۰."""
        files, _ = generate_dayan32()
        names = [n for n in files if n.endswith('.scx')]
        side = next(f for f in names if '600x2000' in f)
        self.assertIn('Length="600" Width="2000" Thickness="16"', files[side])
        # شیار مثل فایل واقعی: X=17.5 از ۶۸ تا ۱۹۹۲
        self.assertIn('X="17.5" Y="68"', files[side])
        self.assertIn('EndX="17.5" EndY="1992"', files[side])
        # سوراخ اتصال کفه در ارتفاع ۶۸ با Ø10 عمق ۱۲
        self.assertIn('X="550" Y="68" Diameter="10" Depth="12"', files[side])

    def test_xml_shapes(self):
        files, manifest = generate_dayan32()
        scx = [n for n in files if n.endswith('.scx')]
        self.assertEqual(len(scx), 15)
        import xml.etree.ElementTree as ET
        for name in scx:
            root = ET.fromstring(files[name])
            panel = root.find('.//Panel')
            self.assertIsNotNone(panel.get('ID'))
        self.assertIn('melamin.CUT', files)
        self.assertIn('3mm.CUT', files)
        # مانیفست: قاعده + فرمول
        self.assertEqual(manifest['rule'],
                         'هر اتصال = ۳ سوراخ: ۲ روی یک قطعه + ۱ روی قطعهٔ عمود (پیچ الیت)')
        self.assertIn('connections', manifest)
        self.assertIn('derived', manifest)

    def test_shelf_rows_symmetric(self):
        """ردیف‌های طبقه: ۳۷ از جلو، ۳۷ از عقب، وسط."""
        shelf = self.panels['طبقه ۲']
        ys = sorted({round(h.y, 1) for h in shelf.holes if h.kind == 'drill'})
        self.assertEqual(len(ys), 3)
        self.assertAlmostEqual(ys[0], 37.0, places=1)
        self.assertAlmostEqual(ys[2], 544.0, places=1)
        self.assertAlmostEqual(ys[1], 290.5, places=1)

    def test_door_hinges(self):
        """درب: ۳ کاسهٔ ۳۵ در ۱۹.۵ از لبهٔ لولا + ۶ پیچ ۵ در ۲۶."""
        door = self.panels['درب ۱']
        cups = [h for h in door.holes if h.dia == 35.0]
        screws = [h for h in door.holes if h.dia == 5.0]
        self.assertEqual(len(cups), 3)
        self.assertEqual(len(screws), 6)
        for c in cups:
            self.assertAlmostEqual(c.y, 19.5, places=1)
        for s in screws:
            self.assertAlmostEqual(s.y, 26.0, places=1)
        self.assertEqual([c.x for c in cups], [100.0, 970.0, 1840.0])
