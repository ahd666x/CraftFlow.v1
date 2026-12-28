# -*- coding: utf-8 -*-
"""تست‌های مولد پارامتریک سوراخ‌کاری دایان۳۲ — تطبیق سوراخ‌به‌سوراخ با
فایل‌های واقعی کارگاه (پوشهٔ drill/ شما) و درستی اتصال‌ها هنگام تغییر اندازه."""
from django.test import SimpleTestCase

from product.drillgen import (Dayan32Geometry, Dayan32Params,
                              apply_connection_overrides,
                              build_connection_plan, build_panels,
                              generate_dayan32, panel_scx, cut_xml)


class Dayan32DefaultsTests(SimpleTestCase):
    """مقادیر پیش‌فرض باید دقیقاً با فایل‌های واقعی و لیست برش شما بخوانند."""

    def setUp(self):
        self.p = Dayan32Params()
        self.g = Dayan32Geometry(self.p)
        self.plan = build_connection_plan(self.g)
        self.panels = build_panels(self.g, self.plan)

    def test_piece_count_matches_cutlist(self):
        """۱۴ قطعهٔ ۱۶میلی + ۱ پشت کار ۳میلی = لیست برش."""
        t16 = [p_ for p_ in self.panels.values() if p_.thickness == 16]
        t3 = [p_ for p_ in self.panels.values() if p_.thickness == 3]
        self.assertEqual(len(t16), 14)
        self.assertEqual(len(t3), 1)

    def test_real_dimensions(self):
        self.assertEqual(self.panels['درب ۱'].length, 1940.0)
        self.assertEqual(self.panels['درب ۱'].width, 320.0)
        self.assertEqual(self.panels['طبقه ۱'].length, 288.0)
        self.assertEqual(self.panels['طبقه ۱'].width, 581.0)   # ۶۰۰−۱۹
        bk = self.panels['پشت کار']
        self.assertEqual(bk.length, 1924.0)                    # ۶۸ تا ۱۹۹۲
        self.assertEqual(bk.width, 304.0)                      # ۲۸۸+۸+۸

    def test_panel_order_matches_real_cutlist(self):
        """ترتیب قطعات = ترتیب melamin.CUT واقعی (کفه ۰، وادار ۱و۲، درب ۳…)."""
        names = list(self.panels)
        self.assertEqual(names[0], 'کفه')
        self.assertEqual(names[1], 'وادار چپ')
        self.assertEqual(names[2], 'وادار راست')
        self.assertEqual(names[3], 'درب ۱')
        self.assertEqual(names[4], 'سقف')

    def test_back_groove_like_real_file(self):
        """شیار پشت کار: پهنا ۴، عمق ۱۰، مرکز ۱۸میلی‌متری لبهٔ پشت، طول ۱۹۲۴."""
        gr = [h for h in self.panels['وادار چپ'].holes if h.kind == 'groove']
        self.assertEqual(len(gr), 1)
        self.assertEqual(gr[0].width, 4.0)
        self.assertEqual(gr[0].depth, 10.0)
        # روی وادار: عمودی از ۱۹۹۲ تا ۶۸ در Y=۵۸۲ (۱۸میلی از پشت)
        self.assertAlmostEqual(gr[0].x, 1992.0, places=1)
        self.assertAlmostEqual(gr[0].end_x, 68.0, places=1)
        self.assertAlmostEqual(gr[0].y, self.p.D - 18.0, places=1)
        # روی کفه: افقی تمام عرض در X=۵۸۲ با همان پهنا و عمق
        grb = [h for h in self.panels['کفه'].holes if h.kind == 'groove']
        self.assertEqual(len(grb), 1)
        self.assertEqual(grb[0].depth, 10.0)
        self.assertAlmostEqual(grb[0].x, self.p.D - 18.0, places=1)

    def test_side_panel_frame_like_real_file(self):
        """وادار مثل فایل واقعی: Length=۲۰۰۰ (ارتفاع)، Width=۶۰۰ (عمق از جلو)."""
        side = self.panels['وادار چپ']
        self.assertEqual(side.length, 2000.0)
        self.assertEqual(side.width, 600.0)

    def test_hole_faces_like_real_files(self):
        """سوراخ‌های وادار روی Face=۶ و سوراخ‌های کفه/سقف/درب روی ۵/۶ واقعی."""
        side = self.panels['وادار چپ']
        self.assertTrue(all(h.face == '6' for h in side.holes))
        heads = [h for h in self.panels['کفه'].holes
                 if h.kind == 'drill' and h.dia == 15.0]
        self.assertTrue(all(h.face == '5' for h in heads))
        dowels = [h for h in self.panels['کفه'].holes if h.kind == 'pocket']
        self.assertEqual({h.face for h in dowels}, {'1', '2'})

    def test_strip_screws_match_side_panel_holes(self):
        """پیچ پشت‌بند روی وادار: ۸میلی از لبهٔ پشت، ارتفاعِ مرکز نوار ±۵۰/۲۰۰ —
        مراکز نوارها: ۲۰۱/۱۰۰۰/۱۸۵۹ (نوار میانی وسط ارتفاع — عین فایل واقعی)."""
        self.assertEqual(self.g.strip_centers(), [201.0, 1000.0, 1859.0])
        side = self.panels['وادار چپ']
        strip_ids = self._ids('پشت\u200cبند', '↔ وادار چپ')
        for yc in self.g.strip_centers():
            for off in self.p.strip_screw_off:
                x_abs = yc - self.g.strip_h / 2 + off
                holes = [h for h in side.holes
                         if h.tag in strip_ids and abs(h.x - x_abs) < 0.01]
                self.assertEqual(len(holes), 1)
                self.assertAlmostEqual(holes[0].y, self.p.D - 8.0, places=1)
        # روی خود نوار هم همان دو ارتفاع سوراخ دسترسی ۱۵ هست
        strip = self.panels['پشت\u200cبند ۱']
        heads = [h for h in strip.holes if h.dia == 15.0]
        self.assertEqual(len(heads), 4)   # ۲ پیچ × ۲ سر

    def test_connection_rule_two_plus_one(self):
        """قاعدهٔ شما: هر اتصال الیت = ۳ سوراخ (۲ روی یک قطعه + ۱ روی عمود).

        اتصال‌های kind='edge' پیچِ لبه‌اند: سر پیچ روی لبهٔ نوار می‌نشیند و
        فایل واقعی شما هم روی نوار برایشان سوراخی ندارد."""
        confirmat = [c for c in self.plan if c.kind == 'confirmat']
        edge = [c for c in self.plan if c.kind == 'edge']
        self.assertEqual(len(confirmat), 38)
        self.assertEqual(len(edge), 4)
        for c in confirmat:
            self.assertEqual(len(c.a_holes), 2,
                             f"{c.id} باید ۲ سوراخ روی قطعهٔ اول داشته باشد")
            self.assertEqual(len(c.b_holes), 1,
                             f"{c.id} باید ۱ سوراخ روی قطعهٔ دوم داشته باشد")
        ids = [c.id for c in self.plan]
        self.assertEqual(len(ids), len(set(ids)))   # شماره‌ها یکتا
        self.assertEqual(len(self.plan), 42)

    def test_joint_rows_like_real_files(self):
        """ردیف‌ها عین فایل واقعی: کفه ۵۰/۳۰۰/۵۵۰، سقف ۳۷/۳۰۰/۵۶۳،
        طبقهٔ ثابت ۳۷/۲۹۰٫۵/۵۴۴."""
        self.assertEqual(sorted(self.g.bottom_rows()), [50.0, 300.0, 550.0])
        self.assertEqual(sorted(self.g.top_rows()), [37.0, 300.0, 563.0])
        self.assertEqual(sorted(self.g.shelf_rows()), [37.0, 290.5, 544.0])

    def _ids(self, *needles):
        """شناسهٔ اتصال‌ها با توضیح — مستقل از شماره‌گذاری عددی r54."""
        return {c.id for c in self.plan
                if all(n in c.desc for n in needles)}

    def test_fixed_shelf_pilots_match_real(self):
        """پایه‌های طبقهٔ ثابت روی وادار: ارتفاع ۴۸۴، ردیف‌های طبقه."""
        side = self.panels['وادار چپ']
        ids = self._ids('طبقهٔ ثابت ↔ وادار چپ')
        holes = sorted([h for h in side.holes if h.tag in ids],
                       key=lambda h: h.y)
        self.assertEqual(len(holes), 3)
        self.assertEqual([h.x for h in holes], [484.0, 484.0, 484.0])
        self.assertEqual([h.y for h in holes], [37.0, 290.5, 544.0])
        self.assertEqual([h.dia for h in holes], [10.0, 10.0, 10.0])
        # فقط طبقهٔ ثابت سوراخ دارد؛ سه طبقهٔ دیگر خالی‌اند (عین فایل واقعی)
        self.assertEqual(len(self.panels['طبقه ۱'].holes), 12)
        for i in ('۲', '۳', '۴'):
            self.assertEqual(len(self.panels[f'طبقه {i}'].holes), 0)

    def test_plinth_joints_match_real(self):
        """پاسنگ: پیچ به وادار در ارتفاع ۳۰ (پایهٔ جلو ۹میلی از جلو، عقب ۸میلی
        از پشت) + پیچ عمودی به کفه (دسترسی ۳۵ + کانال لبهٔ بالا + پایهٔ کفه)."""
        side = self.panels['وادار چپ']
        g1 = [h for h in side.holes
              if h.tag in self._ids('پاسنگ جلو ↔ وادار چپ')]
        self.assertEqual(len(g1), 1)
        self.assertEqual((g1[0].x, g1[0].y), (30.0, 9.0))
        g2 = [h for h in side.holes
              if h.tag in self._ids('پاسنگ عقب ↔ وادار چپ')]
        self.assertEqual((g2[0].x, g2[0].y), (30.0, 592.0))
        bottom = self.panels['کفه']
        vp_ids = self._ids('پاسنگ جلو ↔ کفه') | self._ids('پاسنگ عقب ↔ کفه')
        vp = sorted([h for h in bottom.holes if h.tag in vp_ids],
                    key=lambda h: (h.x, h.y))
        self.assertEqual([(h.x, h.y) for h in vp],
                         [(9.0, 70.0), (9.0, 218.0),
                          (592.0, 70.0), (592.0, 218.0)])
        self.assertTrue(all(h.face == '5' for h in vp))
        # روی خود پاسنگ: جفت افقی (۳۰/۳۵و۲۵۳) + جفت عمودی (۳۵/۷۰و۲۱۸)
        pl = self.panels['پاسنگ جلو']
        self.assertEqual(len(pl.holes), 8)
        heads = sorted([h for h in pl.holes if h.dia == 15.0],
                       key=lambda h: (h.x, h.y))
        self.assertEqual([(h.x, h.y) for h in heads],
                         [(30.0, 35.0), (30.0, 253.0),
                          (35.0, 70.0), (35.0, 218.0)])

    def test_strip_to_horizontal_pilots(self):
        """پایهٔ پیچ لبهٔ پشت‌بند ۱ روی کفه و پشت‌بند ۳ روی سقف (Face=۶)."""
        bottom = [h for h in self.panels['کفه'].holes
                  if h.tag in self._ids('پشت\u200cبند ۱ ↔ کفه')]
        self.assertEqual(sorted((h.y, h.face) for h in bottom),
                         [(50.0, '6'), (238.0, '6')])
        top = [h for h in self.panels['سقف'].holes
               if h.tag in self._ids('پشت\u200cبند ۳ ↔ سقف')]
        self.assertEqual(len(top), 2)
        self.assertTrue(all(h.x == self.p.D - 8.0 for h in top))

    def test_pin_column_and_hinge_marks(self):
        """ستون پایهٔ طبقه: ۱۱ ردیف گام ۱۰۰ از ۶۶۹٫۵ + ردیف آخر ۱۷۸۵٫۵
        در دو ستون ۳۷ (جلو) و ۵۴۴ (۳۷ از عقب) + ۱۲ علامت Ø2 لولا."""
        side = self.panels['وادار چپ']
        pins = [h for h in side.holes if h.tag == 'پایهٔ طبقه']
        self.assertEqual(len(pins), 24)
        xs = sorted({h.x for h in pins})
        self.assertEqual(xs[-1], 1785.5)
        self.assertEqual(xs[0], 669.5)
        self.assertEqual(len(xs), 12)
        self.assertEqual({h.y for h in pins}, {37.0, 544.0})
        marks = [h for h in side.holes if h.tag == 'علامت لولا']
        self.assertEqual(len(marks), 12)
        for m in marks:
            self.assertEqual((m.dia, m.depth), (2.0, 2.0))
        self.assertEqual({m.y for m in marks}, {20.0, 33.0})
        # ۶۰میلی بالای هر لولا با ±۱۵٫۸۵
        for hy in self.p.hinge_heights:
            group = [m for m in marks
                     if abs(m.x - (hy + 60.0)) <= self.p.hinge_mark_dx + 0.01]
            self.assertEqual(len(group), 4)

    def test_door_marks_are_dia2(self):
        """درب: ۳ کاسهٔ ۳۵ در ۱۹٫۵ + ۶ علامت Ø2×2 در ۲۶ (عین فایل واقعی)."""
        door = self.panels['درب ۱']
        cups = [h for h in door.holes if h.dia == 35.0]
        marks = [h for h in door.holes if h.dia == 2.0]
        self.assertEqual(len(cups), 3)
        self.assertEqual(len(marks), 6)
        for c in cups:
            self.assertAlmostEqual(c.y, 19.5, places=1)
        for m in marks:
            self.assertAlmostEqual(m.y, 26.0, places=1)
            self.assertEqual(m.depth, 2.0)

    def test_side_scx_matches_real_format(self):
        """قالب scx وادار باید مثل فایل نهایی شما باشد: Length=۲۰۰۰،
        Width=۶۰۰ و همهٔ سوراخ‌ها روی Face=۶."""
        files, _ = generate_dayan32()
        names = [n for n in files if n.endswith('.scx')]
        side = next(f for f in names if '2000.0x600.0' in f)
        self.assertIn('Length="2000" Width="600" Thickness="16"', files[side])
        # شیار مثل فایل نهایی: X=۱۹۹۲ تا ۶۸ در Y=۵۸۲ با پهنا ۴
        self.assertIn('X="1992" Y="582"', files[side])
        self.assertIn('EndX="68" EndY="582"', files[side])
        # پایهٔ اتصال کفه در ارتفاع ۶۸ با Ø10 عمق ۱۲ روی Face=۶
        self.assertIn('X="68" Y="550" Diameter="10" Depth="12"', files[side])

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
        # مانیفست: قاعده + اتصال‌ها + مشخصه‌های مشتق
        self.assertEqual(manifest['rule'],
                         'هر اتصال = ۳ سوراخ: ۲ روی یک قطعه + ۱ روی قطعهٔ عمود (پیچ الیت)')
        self.assertIn('connections', manifest)
        self.assertIn('derived', manifest)
        self.assertEqual(len(manifest['connections']), 42)
        # ترتیب اشکال CUT = ترتیب فایل واقعی (کفه اول، پشت کار در 3mm)
        self.assertIn('F2="کفه"', files['melamin.CUT'])
        self.assertIn('F2="پشت کار"', files['3mm.CUT'])

    def test_scx_ids_follow_cutlist_index(self):
        """شناسهٔ scx = اندیسِ همان قطعه در CUT — مثل فایل‌های واقعی شما."""
        files, _ = generate_dayan32()
        self.assertIn('32.60.200.600.0x288.0.0.scx', files)      # کفه = ۰
        self.assertIn('32.60.200.2000.0x600.0.1.scx', files)     # وادار چپ = ۱
        self.assertIn('32.60.200.1940.0x320.0.3.scx', files)     # درب = ۳
        self.assertIn('32.60.200.581.0x288.0.5.scx', files)      # طبقه ۱ = ۵
        self.assertIn('32.60.200.288.0x60.0.12.scx', files)      # پاسنگ = ۱۲


class Dayan32OverrideTests(SimpleTestCase):
    """ویرایش دستی مانیفست: سوراخِ ویرایش‌شده مستقیم به scx می‌رود."""

    def setUp(self):
        self.p = Dayan32Params()
        self.g = Dayan32Geometry(self.p)
        self.plan = build_connection_plan(self.g)
        self.panels = build_panels(self.g, self.plan)
        self.conns = [{
            'id': c.id, 'kind': c.kind, 'desc': c.desc,
            'part_a': {'name': c.a_name,
                       'holes': [{'x': h.x, 'y': h.y, 'dia': h.dia,
                                  'depth': h.depth, 'kind': h.kind,
                                  'face': h.face, **({'z': h.z} if h.z is not None else {})}
                                 for h in c.a_holes]},
            'part_b': {'name': c.b_name,
                       'holes': [{'x': h.x, 'y': h.y, 'dia': h.dia,
                                  'depth': h.depth, 'kind': h.kind,
                                  'face': h.face}
                                 for h in c.b_holes]},
        } for c in self.plan]

    def _cid(self, prefix):
        return next(c['id'] for c in self.conns
                    if c['desc'].startswith(prefix))

    def test_edit_moves_scx_hole(self):
        """جابه‌جایی پایهٔ یک اتصال در مانیفست، همان سوراخِ scx را جابه‌جا می‌کند."""
        cid = self._cid('کفه ↔ وادار چپ')
        edited = [{**c} for c in self.conns]
        for c in edited:
            if c['id'] == cid:
                c['part_b'] = {**c['part_b'],
                               'holes': [{**c['part_b']['holes'][0],
                                          'y': 77.0}]}
        new_plan, errors = apply_connection_overrides(self.panels, self.plan,
                                                      edited)
        self.assertEqual(errors, [])
        side = self.panels['وادار چپ']
        h = [x for x in side.holes if x.tag == cid][0]
        self.assertAlmostEqual(h.y, 77.0, places=1)
        self.assertEqual(len(new_plan), len(self.plan))

    def test_add_and_remove_connection(self):
        """اتصال تازه به قطعه‌های موجود اضافه و اتصال حذف‌شده پاک می‌شود."""
        gid = next(c['id'] for c in self.conns
                   if c['desc'].startswith('پاسنگ جلو ↔ وادار چپ'))
        trimmed = [c for c in self.conns if c['id'] != gid]
        added = trimmed + [{
            'id': 'J-x1', 'kind': 'confirmat', 'desc': 'تست',
            'part_a': {'name': 'کفه',
                       'holes': [{'x': 100, 'y': 35, 'dia': 15, 'depth': 14,
                                  'kind': 'drill', 'face': '5'}]},
            'part_b': {'name': 'وادار چپ',
                       'holes': [{'x': 68, 'y': 100, 'dia': 10, 'depth': 12,
                                  'kind': 'drill', 'face': '6'}]},
        }]
        new_plan, errors = apply_connection_overrides(self.panels, self.plan,
                                                      added)
        self.assertEqual(errors, [])
        ids = [c.id for c in new_plan]
        self.assertNotIn(gid, ids)
        self.assertIn('J-x1', ids)
        self.assertIn([h for h in self.panels['وادار چپ'].holes
                       if h.tag == 'J-x1'][0],
                      self.panels['وادار چپ'].holes)
        # سوراخ‌های ثابت (شیار/پایه/علامت) سر جایشان هستند
        self.assertTrue(any(h.kind == 'groove'
                            for h in self.panels['وادار چپ'].holes))

    def test_unknown_part_and_bad_numbers(self):
        """قطعهٔ ناشناخته و عدد غلط خطای فارسیِ کوتاه می‌دهند."""
        bad = self.conns[:1] + [{'id': 'J-z1', 'kind': 'confirmat',
                                 'part_a': {'name': 'قطعهٔ خیالی', 'holes': []},
                                 'part_b': {'name': 'وادار چپ', 'holes': []}}]
        _, errors = apply_connection_overrides(self.panels, self.plan, bad)
        self.assertTrue(any('قطعهٔ ناشناخته' in e for e in errors))
        bad2 = [{'id': 'J-z2', 'kind': 'confirmat',
                 'part_a': {'name': 'کفه', 'holes': [{'x': 'ابج', 'y': 0,
                                                      'dia': 15, 'depth': 14}]},
                 'part_b': {'name': 'وادار چپ', 'holes': []}}]
        _, errors2 = apply_connection_overrides(self.panels, self.plan, bad2)
        self.assertTrue(any('عدد نامعتبر' in e for e in errors2))


class Dayan32ResizeTests(SimpleTestCase):
    """با تغییر ابعاد، دو سر هر اتصال هنوز روی هم‌اند (تست فیکس شدن)."""

    def test_connection_alignment_after_resize(self):
        p2 = Dayan32Params(W=400.0, H=2200.0, D=650.0)
        g2 = Dayan32Geometry(p2)
        plan2 = build_connection_plan(g2)
        panels2 = build_panels(g2, plan2)
        for c in plan2:
            if c.kind != 'confirmat':
                continue
            self.assertEqual(len(c.a_holes), 2)
            self.assertEqual(len(c.b_holes), 1)
        # شیار همچنان ۱۶ تا ۲۰ میلی‌متری لبهٔ پشت
        gr = [h for h in panels2['وادار چپ'].holes if h.kind == 'groove'][0]
        self.assertAlmostEqual(gr.y + gr.width / 2, p2.D - 16.0, places=1)
        # عمق طبقه = D − ۱۹
        self.assertEqual(panels2['طبقه ۱'].width, 631.0)
        # درب = H − پاسنگ
        self.assertEqual(panels2['درب ۱'].length, 2140.0)
        # پشت کار داخل شیار: طول شیار عمودی
        bk = panels2['پشت کار']
        self.assertAlmostEqual(bk.length,
                               g2.groove_y1 - g2.groove_y0, places=1)
        # آخرین پشت‌بند زیر سقف می‌چسبد؛ نوار میانی وسط ارتفاع
        strips = g2.strip_centers()
        self.assertAlmostEqual(strips[-1] + 125.0, g2.top_y0, places=1)
        self.assertAlmostEqual(strips[1], p2.H / 2, places=1)
        # ردیف اتصال کفه روی وادار = همان ردیف سوراخ کفه (فیکس بودن دو سر)
        for c in plan2:
            if c.a_name == 'کفه' and c.b_name == 'وادار چپ':
                self.assertAlmostEqual(c.a_holes[0].x, c.b_holes[0].y,
                                       places=1,
                                       msg=f'{c.id} دو سرش یکی نیست')

    def test_two_plus_one_holds_after_resize(self):
        p2 = Dayan32Params(W=250.0, H=1600.0, D=450.0)
        g2 = Dayan32Geometry(p2)
        plan2 = build_connection_plan(g2)
        panels2 = build_panels(g2, plan2)
        for c in plan2:
            if c.kind == 'confirmat':
                self.assertEqual(len(c.a_holes), 2)
                self.assertEqual(len(c.b_holes), 1)
        self.assertEqual(len([p for p in panels2.values()
                              if p.thickness == 16]), 14)
        # پشت کار = طول شیار
        bk = panels2['پشت کار']
        self.assertAlmostEqual(bk.length, g2.groove_y1 - g2.groove_y0,
                               places=1)
