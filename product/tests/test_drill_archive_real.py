# -*- coding: utf-8 -*-
"""موتور آرشیو سوراخکاری روی فایل‌های واقعی کارگاه (دو نمونهٔ ارسالی کاربر).

fixtures/drill/laundry  — «دایان لاندری باکس» (km6): ۲۳ scx + melamin.CUT
fixtures/drill/dayan32  — کمد دایان۳۲: ۱۶ scx (شامل نسخه‌های L.NEW/R.NEW) + دو CUT

آزمون‌ها سوراخ‌به‌سوراخ روی همین فایل‌ها هستند: نقش‌ها، جای هر قطعه از
تلاقی سوراخ‌ها، اتصال‌های پیچ الیت و نقص‌های واقعی فایل کارگاه.
"""
from pathlib import Path

from django.test import SimpleTestCase, TestCase, override_settings

from product.drill_archive import (ArcPanel, _build_frames, _body_dims,
                                   archive_payload, build_connections,
                                   detect_roles, match_bom, parse_scx)

FIX = Path(__file__).parent / 'fixtures' / 'drill'


def _load(sample):
    return [parse_scx(f) for f in sorted((FIX / sample).glob('*.scx'))]


def _assemble(panels):
    detect_roles(panels)
    H, D, T, IW, W = _body_dims(panels)
    for pn in panels:
        pn.name = pn.label = pn.file_id
    _build_frames(panels, W, H, D, T)
    return {pn.file_id: pn for pn in panels}


class LaundryRolesTests(SimpleTestCase):
    """نقش‌ها از هندسه — نه از نام BOM."""

    def setUp(self):
        self.panels = _load('laundry')
        self.feats = detect_roles(self.panels)
        self.roles = {pn.file_id: pn.role for pn in self.panels}

    def test_all_roles(self):
        r = self.roles
        self.assertEqual(r['km6.1900.0x400.0.0'], 'panel_v')
        self.assertEqual(r['km6.1900.0x400.0.1'], 'panel_v')
        self.assertEqual(r['km6.400.0x398.0.4'], 'bottom')
        self.assertEqual(r['km6.400.0x398.0.5'], 'top')
        # سه قطعهٔ ۳۹۸×۲۵۰ که در CUT «کلاف کشو» نامیده شده‌اند = پشت‌بند عرضی
        for fid in ('km6.398.0x250.0.12', 'km6.398.0x250.0.13', 'km6.398.0x250.0.14'):
            self.assertEqual(r[fid], 'back_rail', fid)
        for fid in ('km6.398.0x60.0.21', 'km6.398.0x60.0.22'):
            self.assertEqual(r[fid], 'post')
        for fid in ('km6.398.0x380.0.6', 'km6.398.0x380.0.7',
                    'km6.398.0x380.0.8', 'km6.398.0x380.0.9'):
            self.assertEqual(r[fid], 'shelf', fid)
        for fid in ('km6.621.0x430.0.3', 'km6.622.5x430.0.2'):
            self.assertEqual(r[fid], 'door', fid)
        for fid in ('km6.430.0x293.5.10', 'km6.430.0x293.5.11'):
            self.assertEqual(r[fid], 'drawer_front', fid)
        for i in range(17, 21):
            self.assertEqual(r[f'km6.300.0x150.0.{i}'], 'drawer_box')
        for i in (15, 16):
            self.assertEqual(r[f'km6.340.0x150.0.{i}'], 'drawer_box')

    def test_sub_roles_of_drawer_box(self):
        by = {pn.file_id: pn for pn in self.panels}
        for i in range(17, 21):
            self.assertEqual(by[f'km6.300.0x150.0.{i}'].sub, 'side')   # علامت ریل
        for i in (15, 16):
            self.assertEqual(by[f'km6.340.0x150.0.{i}'].sub, 'back')   # شیار کفهٔ ۳میل

    def test_fixed_vs_floating_shelf(self):
        by = {pn.file_id: pn for pn in self.panels}
        self.assertEqual(by['km6.398.0x380.0.7'].confidence, 'high')   # کانال دو سر = ثابت
        self.assertEqual(by['km6.398.0x380.0.6'].confidence, 'med')    # بدون سوراخ = شناور

    def test_bom_name_disagreement_is_reported_not_followed(self):
        """نام BOM «کلاف کشو» برای پشت‌بندها و «طبقه» برای کلاف تغییر نقش نمی‌دهد."""
        rows = [(pn.file_id, pn.file_id, "", 0, 0, 16) for pn in self.panels]

        class Part:
            def __init__(self, r):
                self.f3, self.f2, self.name, self.length, self.width, _t = r
                self.material = type('M', (), {'thickness': 16})()

        class Row:
            def __init__(self, r):
                self.part = Part(r)
                self.quantity = 1

        class Bom:
            def select_related(self, *a):
                return [Row(r) for r in rows]

        class Product:
            bom = Bom()
        # مالکیت صریح (تست آفلاین): همهٔ فایل‌ها مال فرض می‌شوند — هدفِ
        # این تست تشخیص نقش از هندسه است، نه مالکیت (P0: مالکیت واقعی
        # در test_ownership_isolation با DB واقعی اثبات می‌شود)
        ownership = {'allowed': {pn.file_id for pn in self.panels},
                     'files': [], 'barcodes': set(), 'summary': {}}
        match_bom(self.panels, Product(), ownership=ownership)
        for pn in self.panels:
            if pn.file_id.startswith('km6.398.0x250'):
                pn.part_name = 'کلاف کشو'
        detect_roles(self.panels)
        self.assertTrue(all(pn.role == 'back_rail' for pn in self.panels
                            if pn.file_id.startswith('km6.398.0x250')))


class LaundryAssemblyTests(SimpleTestCase):
    """جای هر قطعه از تلاقی سوراخ‌ها با وادارها."""

    def setUp(self):
        self.by = _assemble(_load('laundry'))

    def _pos(self, fid):
        return [round(v, 1) for v in self.by[fid].frame.pos]

    def test_back_rails_on_side_pilot_rows(self):
        # جفت‌پیچ‌های لبهٔ پشت وادار: ۱۲۶/۲۷۶، ۹۰۵/۱۰۵۵، ۱۶۸۴/۱۸۳۴
        self.assertEqual(self._pos('km6.398.0x250.0.14')[1], 201.0)
        self.assertEqual(self._pos('km6.398.0x250.0.13')[1], 980.0)
        self.assertEqual(self._pos('km6.398.0x250.0.12')[1], 1759.0)
        for fid in ('km6.398.0x250.0.12', 'km6.398.0x250.0.13', 'km6.398.0x250.0.14'):
            self.assertEqual(self._pos(fid)[2], 8.0)            # چسبیده به لبهٔ پشت
            self.assertEqual(self.by[fid].anchor, 'row')

    def test_fixed_shelf_on_its_pilot_row(self):
        pn = self.by['km6.398.0x380.0.7']
        self.assertEqual(self._pos('km6.398.0x380.0.7')[1], 684.0)
        self.assertEqual(pn.anchor, 'row')
        # شناورها لنگر ندارند
        self.assertTrue(all(self.by[f].anchor.startswith(('stack', 'pin'))
                            for f in ('km6.398.0x380.0.6', 'km6.398.0x380.0.8',
                                      'km6.398.0x380.0.9')))

    def test_bottom_top_plinths(self):
        self.assertEqual(self._pos('km6.400.0x398.0.4')[1], 68.0)    # روی پاسنگ ۶۰
        self.assertEqual(self._pos('km6.400.0x398.0.5')[1], 1892.0)
        self.assertEqual(self._pos('km6.398.0x60.0.21')[2], 8.0)     # عقب
        self.assertEqual(self._pos('km6.398.0x60.0.22')[2], 392.0)   # جلو

    def test_drawer_fronts_on_slide_axis_and_boxes_on_pilots(self):
        # ردیف علامت Ø2 ریل روی وادار: ۸۳۲٫۲۳ و ۱۱۲۷٫۷۳ = مرکز درب کشو
        self.assertEqual(self._pos('km6.430.0x293.5.10')[1], 832.0)
        self.assertEqual(self._pos('km6.430.0x293.5.11')[1], 1128.0)
        self.assertEqual(self.by['km6.430.0x293.5.10'].anchor, 'slide')
        # دیواره‌های کلاف روی پایه‌های درب (۳۷ و ۳۹۳ از لبهٔ درب)، عمق ۳۰۰ از درب به عقب
        self.assertEqual(self._pos('km6.300.0x150.0.17'), [37.0, 830.5, 250.0])
        self.assertEqual(self._pos('km6.300.0x150.0.18'), [393.0, 830.5, 250.0])
        self.assertEqual(self._pos('km6.300.0x150.0.19')[1], 1128.0)
        self.assertEqual(self._pos('km6.300.0x150.0.20')[1], 1128.0)
        # پشت کلاف (۳۴۰) بین دو دیواره در انتهای عقب
        for fid in ('km6.340.0x150.0.15', 'km6.340.0x150.0.16'):
            self.assertEqual(self._pos(fid)[0], 215.0)
            self.assertEqual(self._pos(fid)[2], 108.0)

    def test_doors_fill_free_front_gaps(self):
        low, high = self.by['km6.621.0x430.0.3'], self.by['km6.622.5x430.0.2']
        self.assertEqual(self._pos('km6.621.0x430.0.3')[1], 370.5)     # ۶۰…۶۸۱
        self.assertEqual(self._pos('km6.622.5x430.0.2')[1], 1586.0)    # ۱۲۷۴٫۷۵…۱۸۹۷٫۲۵
        self.assertEqual((low.anchor, high.anchor), ('stack', 'stack'))

    def test_connections(self):
        conns, open_ch, lonely, _free = build_connections(list(self.by.values()))
        self.assertEqual(len(conns), 32)
        self.assertTrue(all(c['status']['ok'] for c in conns))
        # نقص واقعی فایل کارگاه: کانال‌های لبهٔ بالای پاسنگ‌ها پایهٔ روبه‌رو ندارند
        self.assertEqual(len(open_ch), 4)
        self.assertTrue(all('km6.398.0x60' in o for o in open_ch))
        # پایه‌های کف/سقف روی وادار بدون کانال (کف/سقف در km6 کانال لبه ندارند)
        self.assertEqual(len(lonely), 4)
        self.assertTrue(all('ارتفاع 68' in o or 'ارتفاع 1892' in o for o in lonely))

    def test_sides_are_mirrored_pair(self):
        a, b = self.by['km6.1900.0x400.0.0'], self.by['km6.1900.0x400.0.1']
        self.assertEqual(a.frame.pos[0], 8.0)
        self.assertEqual(b.frame.pos[0], 422.0)
        # هر دو: scx y به بالا (پایهٔ پاسنگ در y=۳۰ پایین می‌افتد)
        self.assertEqual(a.frame.v_hat, [0.0, 1.0, 0.0])
        self.assertEqual(b.frame.v_hat, [0.0, 1.0, 0.0])


class Dayan32ArchiveTests(SimpleTestCase):
    def setUp(self):
        self.panels = _load('dayan32')
        self.by = _assemble(self.panels)

    def _pos(self, fid):
        return [round(v, 1) for v in self.by[fid].frame.pos]

    def test_versions_two_sides_are_mirror_pair(self):
        alts = {pn.file_id for pn in self.panels if pn.role == 'alt'}
        self.assertEqual(alts, {'32.60.200.2000.0x600.0.1', '32.60.200.2000.0x600.0.2'})
        sides = [pn for pn in self.panels if pn.role == 'panel_v']
        self.assertEqual({pn.file_id for pn in sides},
                         {'32.60.200.2000.0x600.0.2.L.NEW', '32.60.200.2000.0x600.0.2.R.NEW'})
        self.assertIsNone(self.by['32.60.200.2000.0x600.0.1'].frame)   # نسخه‌ها در صحنه نیستند

    def test_roles(self):
        r = {pn.file_id: pn.role for pn in self.panels}
        self.assertEqual(r['32.60.200.600.0x288.0.0'], 'bottom')     # پایهٔ بیشتر = کف
        self.assertEqual(r['32.60.200.600.0x288.0.4'], 'top')
        for i in (9, 10, 11):
            self.assertEqual(r[f'32.60.200.288.0x250.0.{i}'], 'back_rail')
        for i in (12, 13):
            self.assertEqual(r[f'32.60.200.288.0x60.0.{i}'], 'post')
        for i in (5, 6, 7, 8):
            self.assertEqual(r[f'32.60.200.581.0x288.0.{i}'], 'shelf')
        self.assertEqual(r['32.60.200.1940.0x320.0.3'], 'door')

    def test_assembly(self):
        # پشت‌بندها: ۲۰۱ / ۱۰۰۰ / ۱۸۵۹ (مثل r53)
        self.assertEqual(self._pos('32.60.200.288.0x250.0.10')[1], 201.0)
        self.assertEqual(self._pos('32.60.200.288.0x250.0.9')[1], 1000.0)
        self.assertEqual(self._pos('32.60.200.288.0x250.0.11')[1], 1859.0)
        self.assertEqual(self._pos('32.60.200.581.0x288.0.7')[1], 484.0)     # طبقهٔ ثابت
        self.assertEqual(self.by['32.60.200.581.0x288.0.7'].anchor, 'row')
        self.assertEqual(self._pos('32.60.200.600.0x288.0.0')[1], 68.0)
        self.assertEqual(self._pos('32.60.200.600.0x288.0.4')[1], 1992.0)
        self.assertEqual(self._pos('32.60.200.288.0x60.0.12')[2], 592.0)    # جلو
        self.assertEqual(self._pos('32.60.200.288.0x60.0.13')[2], 8.0)      # عقب
        # درب از جفت‌شدن فنجان لولا (۱۰۰/۹۷۰/۱۸۴۰) با ردیف لولا (۱۶۰/۱۰۳۰/۱۹۰۰)
        door = self.by['32.60.200.1940.0x320.0.3']
        self.assertEqual(door.anchor, 'hinge')
        self.assertEqual(self._pos('32.60.200.1940.0x320.0.3')[1], 1030.0)  # ۶۰…۲۰۰۰
        # طبقه‌های شناور روی ردیف سوزن Ø5
        pins = set()
        for s in (p for p in self.panels if p.role == 'panel_v'):
            from product.drill_archive import _is_pin, hole_world
            pins |= {round(hole_world(s.frame, h)['world'][1]) for h in s.holes if _is_pin(h)}
        for i in (5, 6, 8):
            self.assertEqual(self.by[f'32.60.200.581.0x288.0.{i}'].anchor, 'pin')
            self.assertIn(round(self._pos(f'32.60.200.581.0x288.0.{i}')[1]), pins)

    def test_connections_match_generator_count(self):
        conns, open_ch, lonely, _free = build_connections(list(self.by.values()))
        self.assertEqual(len(conns), 42)                 # همان ۴۲ اتصال مولد دایان۳۲
        self.assertTrue(all(c['status']['ok'] for c in conns))
        self.assertEqual(open_ch, [])
        # تنها پایه‌های بدون کانال = چهار Ø10×15.5 (۶۳۸/۱۷۵۰) که هدفشان در فایل‌ها روشن نیست
        self.assertTrue(all('ارتفاع 638' in o or 'ارتفاع 1750' in o for o in lonely))
        self.assertEqual(len(lonely), 4)


class ArchivePayloadRealDataTests(TestCase):
    """پیلود کامل استودیو از فایل‌های واقعی + BOM واقعی (CUT)."""

    def _product(self, cut_names, slug):
        from product.cut_import import materialize_cutlists, parse_cutlist
        from product.models import Product, ProductCategory
        cat, _ = ProductCategory.objects.get_or_create(name='نمونه')
        p = Product.objects.create(name='نمونه', slug=slug, category=cat)
        cls = []
        for name in cut_names:
            r = parse_cutlist(name, (FIX / slug.replace('sample-', '') / name).read_bytes())
            cls.extend(r if isinstance(r, list) else [r])
        materialize_cutlists(p, cls)
        return p

    @override_settings(DR_SOURCE_DIR=str(FIX / 'laundry'))
    def test_laundry_payload(self):
        p = self._product(['melamin.CUT'], 'sample-laundry')
        pl = archive_payload(p)
        rep = pl['report']
        self.assertEqual(pl['family'], 'archive')
        self.assertEqual((rep['bounds']['w'], rep['bounds']['h'], rep['bounds']['d']), (430.0, 1900.0, 400.0))
        self.assertEqual(rep['unmatched_files'], [])
        self.assertEqual(rep['unmatched_parts'], [])
        self.assertEqual(rep['alternates'], [])
        self.assertEqual(len(rep['openings']), 2)
        self.assertEqual(len([m for m in rep['matched'] if m['role_code'] == 'back_rail']), 3)
        self.assertEqual(pl['status']['bad_count'], 0)
        # نام BOM «کلاف کشو» برای پشت‌بندها در هشدارها آمده و ملاک نبوده
        self.assertTrue(any('کلاف کشو' in w and 'پشت\u200cبند' in w for w in rep['role_warnings']))
        # همهٔ اتصال‌ها شناسهٔ عددی دارند
        self.assertTrue(all(c['id'].isdigit() for c in pl['connections']))
        for panel in pl['panels']:
            self.assertIn(len(panel['pos']), (3,))

    @override_settings(DR_SOURCE_DIR=str(FIX / 'dayan32'))
    def test_dayan32_payload_with_back_panel_from_3mm_cut(self):
        p = self._product(['melamin.CUT', '3mm.CUT'], 'sample-dayan32')
        pl = archive_payload(p)
        rep = pl['report']
        self.assertEqual((rep['bounds']['w'], rep['bounds']['h'], rep['bounds']['d']), (320.0, 2000.0, 600.0))
        self.assertEqual({a['file'] for a in rep['alternates']},
                         {'32.60.200.2000.0x600.0.1', '32.60.200.2000.0x600.0.2'})
        self.assertEqual(len(rep['back_parts']), 1)          # پشت‌کار ۳میل از CUT نازک
        back = [pn for pn in pl['panels'] if pn['role'] == 'back']
        self.assertEqual(len(back), 1)
        self.assertEqual(back[0]['thickness'], 3.0)
        self.assertEqual(round(back[0]['pos'][1] - back[0]['size'][1] / 2), 68)   # از ۶۸ (شیار)
        self.assertEqual(round(back[0]['pos'][2] - back[0]['size'][2] / 2), 16)   # داخل شیار ۱۶..۱۹
        self.assertEqual(len(pl['connections']), 42)
        self.assertEqual(rep['open_channels'], [])


class ArchivePageRenderTests(TestCase):
    """صفحهٔ استودیو برای محصول آرشیوی: کارت تحلیل با نسخه‌های جایگزین و پایه‌های بدون کانال."""

    def _admin(self):
        from django.contrib.auth.models import User
        return User.objects.create_superuser('u_arc', 'a@b.c', 'x')

    @override_settings(DR_SOURCE_DIR=str(FIX / 'dayan32'))
    def test_page_renders_archive_report(self):
        from product.cut_import import materialize_cutlists, parse_cutlist
        from product.models import Product, ProductCategory
        cat, _ = ProductCategory.objects.get_or_create(name='نمونه')
        p = Product.objects.create(name='نمونه', slug='page-dayan32', category=cat)
        cls = []
        for name in ('melamin.CUT', '3mm.CUT'):
            r = parse_cutlist(name, (FIX / 'dayan32' / name).read_bytes())
            cls.extend(r if isinstance(r, list) else [r])
        materialize_cutlists(p, cls)
        self.client.force_login(self._admin())
        r = self.client.get(f'/product/{p.pk}/assemble/')
        self.assertEqual(r.status_code, 200)
        html = r.content.decode()
        self.assertIn('تحلیل آرشیو سوراخکاری', html)
        self.assertIn('نسخهٔ جایگزین', html)
        self.assertIn('پایه بدون کانال', html)
        self.assertIn('پشت\u200cبند', html)
        self.assertNotIn('drillstudio.js?v=8', html)
