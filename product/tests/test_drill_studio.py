# -*- coding: utf-8 -*-
"""تست استودیو سوراخ‌کاری (drill_studio) و موتور آرشیو سوراخکاری (drill_archive).

drill_studio: پیلود محصول خانواده‌دار باید قطعه‌ها/اتصال‌های واقعی همان
محصول را بدهد و جفت‌شدگی سوراخ‌ها را سنجیده باشد.

drill_archive: تجزیهٔ scx، تطبیق با BOM (بارکد/ابعاد)، تشخیص نقش از
هندسه، اسمبل پیش‌فرض و پیدا کردن اتصال‌ها از تلاقی سوراخ‌ها — با فایل‌های
نمونهٔ ساخته‌شده در همین فایل (بدون وابستگی به آرشیو واقعی).
"""
import tempfile
from pathlib import Path

from django.test import SimpleTestCase

from product.drill_archive import (ArcPanel, build_connections, detect_roles,
                                   match_bom, parse_scx, _build_frames)
from product.drillgen import (Dayan32Geometry, Dayan32Params,
                              build_connection_plan, build_panels)
from product.drill_studio import (connection_status, panel_frames,
                                  studio_payload)

SCX_TMPL = """<?xml version="1.0" encoding="utf-8"?>
<Root Cad="BuiltInCad" version="2.0">
  <Project><Panels>
    <Panel IsProduce="true" ID="{fid}" Name="Test" Length="{length}" Width="{width}" Thickness="16" MachiningPoint="1">
      <Outline>
        <Point X="{length}" Y="{width}" /><Point X="0" Y="{width}" />
        <Point X="0" Y="0" /><Point X="{length}" Y="0" />
      </Outline>
      <Machines>
        {machines}
      </Machines>
      <EdgeGroup X1="0" Y1="0"></EdgeGroup>
    </Panel>
  </Panels></Project>
</Root>
"""


def scx_bytes(fid, length, width, machines=''):
    return SCX_TMPL.format(fid=fid, length=length, width=width,
                           machines=machines).encode('utf-8')


class StudioPayloadTests(SimpleTestCase):
    """پیلود استودیو برای دایان۳۲: قطعه‌های واقعی + اتصال‌های جفت‌شده."""

    def test_payload_has_real_panels_and_status(self):
        class P:
            length = 32
            width = 60
            height = 200
            drill_connections = None

        payload = studio_payload(P())
        self.assertTrue(payload['ok'])
        self.assertEqual(payload['family'], 'dayan32')
        self.assertEqual(len(payload['panels']), 15)
        self.assertEqual(len(payload['connections']), 42)
        self.assertEqual(payload['status']['total'], 42)
        self.assertEqual(payload['status']['bad_count'], 0)
        # شناسه‌ها فقط عددی‌اند (درخواست کارگاه)
        for c in payload['connections']:
            self.assertTrue(str(c['id']).isdigit(), c['id'])
        # هر قطعه فریم و سوراخ‌های جهانی دارد
        side = next(p for p in payload['panels'] if p['name'] == 'وادار چپ')
        self.assertEqual(side['size'], [16.0, 2000.0, 600.0])
        self.assertTrue(side['holes'])

    def test_frames_align_with_plan(self):
        p = Dayan32Params()
        g = Dayan32Geometry(p)
        plan = build_connection_plan(g)
        panels = build_panels(g, plan)
        frames = panel_frames(g)
        status = connection_status(plan, frames)
        self.assertEqual(len(status), len(plan))
        self.assertTrue(all(s['ok'] for s in status.values()))


class ScxParseTests(SimpleTestCase):
    """تجزیهٔ scx: ابعاد و ماشین‌کاری‌ها."""

    def test_parse_basic(self):
        m = ('<Machining Type="2" IsGenCode="2" Face="5" X="8" Y="30" '
             'Diameter="10" Depth="12" />'
             '<Machining Type="1" IsGenCode="2" Face="4" X="0" Y="70" Z="8" '
             'Diameter="8" Depth="35" />'
             '<Machining Type="4" IsGenCode="2" Face="5" X="18" Y="68" '
             'EndX="18" EndY="1892" Z="16" Width="4" Depth="8" />')
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / 'km6.1900.0x400.0.0.scx'
            f.write_bytes(scx_bytes('km6.1900.0x400.0.0', 400.0, 1900.0, m))
            pn = parse_scx(f)
        self.assertEqual(pn.file_id, 'km6.1900.0x400.0.0')
        self.assertEqual((pn.length, pn.width, pn.thickness), (400.0, 1900.0, 16.0))
        kinds = [h.kind for h in pn.holes]
        self.assertEqual(kinds, ['drill', 'pocket', 'groove'])
        self.assertEqual(pn.holes[1].depth, 35.0)
        self.assertEqual(pn.holes[2].end_y, 1892.0)


class FakeBom:
    """جانشین سبک Product/Part برای تست تطبیق و تشخیص."""

    def __init__(self, rows):
        self.rows = rows  # (f3, f2, name, length, width, thickness)
        self.bom = self

    def select_related(self, *a):
        class Row:
            def __init__(self, r):
                self.part = FakePart(r)
                self.quantity = 1
        return [Row(r) for r in self.rows]

    def count(self):
        return len(self.rows)


class FakePart:
    def __init__(self, r):
        self.f3, self.f2, self.name, self.length, self.width, self._t = r

    @property
    def material(self):
        class M:
            thickness = self._t
        return M()


def _drill(x, y, dia, depth):
    from product.drill_archive import ArcHole
    return ArcHole('drill', '5', x, y, dia=dia, depth=depth)


def _pocket(x, y, face):
    from product.drill_archive import ArcHole
    return ArcHole('pocket', face, x, y, dia=8.0, depth=35.0, z=8.0)


def _groove(x, y, end_x, end_y):
    from product.drill_archive import ArcHole
    return ArcHole('groove', '5', x, y, width=4.0, depth=8.0,
                   end_x=end_x, end_y=end_y)


class DetectionTests(SimpleTestCase):
    """الگوریتم تشخیص نقش از هندسه + تطبیق با BOM."""

    def _panels(self):
        panels = [
            ArcPanel('km6.1900.0x400.0.0', 400.0, 1900.0, 16),
            ArcPanel('km6.1900.0x400.0.1', 400.0, 1900.0, 16),
            ArcPanel('km6.400.0x398.0.4', 398.0, 400.0, 16),
            ArcPanel('km6.400.0x398.0.5', 398.0, 400.0, 16),
            ArcPanel('km6.398.0x60.0.21', 60.0, 398.0, 16),
            ArcPanel('km6.398.0x60.0.22', 60.0, 398.0, 16),
            ArcPanel('km6.622.5x430.0.2', 430.0, 622.5, 16),
        ]
        # شیار پشت‌کار برای وادارها و کف/سقف (نشانهٔ تشخیص)
        for pn in panels:
            if pn.file_id.endswith('.0'):
                pn.holes.append(_groove(18.0, 68.0, 18.0, 1892.0))
            elif pn.file_id.endswith('.1'):
                # وادار راست: فایل آینه‌ای — شیار نزدیک سر x=L
                pn.holes.append(_groove(382.0, 68.0, 382.0, 1892.0))
            elif pn.file_id.startswith('km6.400'):
                gy = 18.0 if pn.file_id.endswith('.4') else 382.0
                pn.holes.append(_groove(0.0, gy, 398.0, gy))
        return panels

    def test_roles_from_geometry(self):
        panels = self._panels()
        detect_roles(panels)
        roles = {pn.file_id: pn.role for pn in panels}
        self.assertEqual(roles['km6.1900.0x400.0.0'], 'panel_v')
        self.assertEqual(roles['km6.1900.0x400.0.1'], 'panel_v')
        self.assertEqual(roles['km6.400.0x398.0.4'], 'bottom')
        self.assertEqual(roles['km6.400.0x398.0.5'], 'top')
        self.assertEqual(roles['km6.398.0x60.0.21'], 'post')
        self.assertEqual(roles['km6.622.5x430.0.2'], 'door')

    def test_match_by_barcode_never_by_size(self):
        """P0 (اختلاط): فقط بارکد گره می‌زند؛ هم‌بعدیِ بدون بارکد هرگز.

        فایل دوم هم‌بعدِ ردیفِ بی‌بارکد است — پیش از این با تطبیق ابعادی
        می‌چسبید (و در آرشیو مشترک، فایل محصول دیگر را می‌آورد!)؛ حالا
        بی‌قطعه می‌ماند و ابهام مالکیت گزارش می‌شود."""
        panels = self._panels()
        bom = FakeBom([
            ('km6.1900.0x400.0.0', 'وادار', 'وادار', 400.0, 1900.0, 16),
            ('', 'وادار', 'وادار', 400.0, 1900.0, 16),
            ('', 'کف', 'کف', 398.0, 400.0, 16),
        ])
        ownership = {'allowed': {pn.file_id for pn in panels},
                     'files': [], 'barcodes': set(), 'summary': {}}
        _entries, left_files, left_parts = match_bom(
            panels, bom, ownership=ownership)
        by_id = {pn.file_id: pn for pn in panels}
        self.assertEqual(by_id['km6.1900.0x400.0.0'].part_name, 'وادار')
        self.assertEqual(by_id['km6.1900.0x400.0.0'].barcode,
                         'km6.1900.0x400.0.0')
        # هم‌بعدِ بی‌بارکد: هیچ گره‌ای
        self.assertEqual(by_id['km6.1900.0x400.0.1'].part_name, '')
        self.assertIsNone(by_id['km6.1900.0x400.0.1'].part)
        self.assertEqual(by_id['km6.400.0x398.0.4'].part_name, '')
        self.assertEqual(len(left_files), 6)   # همهٔ فایل‌ها به‌جز بارکدی
        self.assertEqual(len(left_parts), 2)  # دو ردیف بی‌بارکد مانده‌اند

    def test_connection_from_hole_coincidence(self):
        """کانال لبهٔ پاسنگ + پایهٔ هم‌محور روی وادار = اتصال سالم؛
        پایهٔ ۲۰میلی دور = اتصال خراب."""
        panels = self._panels()
        # وادار: پایهٔ Ø10×12 روی صورت داخلی، ۸میلی از پشت در ارتفاع ۳۰
        for pn in panels[:2]:
            pn.holes.append(_drill(8.0, 30.0, 10.0, 12.0))
            pn.holes.append(_drill(392.0, 30.0, 10.0, 12.0))
        # پاسنگ‌ها: کانال لبهٔ دو سر پهنا + فنجان Ø15 همان‌جا
        for pn in panels[4:6]:
            pn.holes.append(_pocket(30.0, 0.0, '2'))
            pn.holes.append(_drill(30.0, 35.0, 15.0, 14.0))
            pn.holes.append(_pocket(30.0, 398.0, '1'))
            pn.holes.append(_drill(30.0, 363.0, 15.0, 14.0))
        bom = FakeBom([(pn.file_id, '', '', 0, 0, 16) for pn in panels])
        ownership = {'allowed': {pn.file_id for pn in panels},
                     'files': [], 'barcodes': set(), 'summary': {}}
        match_bom(panels, bom, ownership=ownership)
        detect_roles(panels)
        for pn in panels:
            pn.name = pn.label = pn.file_id
        _build_frames(panels, 430.0, 1900.0, 400.0, 16.0)
        conns, open_ch, _lonely, _free = build_connections(panels)
        # هر چهار کانالِ دو پاسنگ به پایه‌های وادار می‌رسند (فاصله ≈ صفر)
        self.assertEqual(len(conns), 4)
        self.assertTrue(all(c['status']['ok'] for c in conns))
        self.assertEqual(open_ch, [])
        # پایهٔ دور: کفه با پایهٔ ۲۰میلی‌متری دور از کانال پاسنگ
        panels2 = self._panels()
        panels2[2].holes.append(_groove(0.0, 18.0, 398.0, 18.0))
        panels2[2].holes.append(_drill(50.0, 8.0, 10.0, 12.0))
        panels2[5].holes.append(_pocket(0.0, 70.0, '4'))
        panels2[5].holes.append(_drill(35.0, 70.0, 15.0, 14.0))
        bom2 = FakeBom([(pn.file_id, '', '', 0, 0, 16) for pn in panels2])
        ownership2 = {'allowed': {pn.file_id for pn in panels2},
                      'files': [], 'barcodes': set(), 'summary': {}}
        match_bom(panels2, bom2, ownership=ownership2)
        detect_roles(panels2)
        for pn in panels2:
            pn.name = pn.label = pn.file_id
        _build_frames(panels2, 430.0, 1900.0, 400.0, 16.0)
        conns2, open_ch2, _lonely2, _free2 = build_connections(panels2)
        self.assertTrue(any(not c['status']['ok'] for c in conns2))
