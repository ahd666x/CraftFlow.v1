# -*- coding: utf-8 -*-
"""استودیو اسمبل سوراخ‌کاری (r54) — بارگذاری محصول واقعی و اصلاح شماره.

* پیلود استودیو: همهٔ اتصال‌های خودکار در فضای جهانی هم‌راستا هستند
  (فاصلهٔ جفت‌شدن ≈ صفر؛ بیشینه همان لقی ۱میلی‌متری فایل واقعی کارگاه).
* ویرایش غلط شماره‌گذاری (جابه‌جایی پایهٔ وادار) پرچم ناهم‌راستایی می‌گیرد.
* صفحهٔ استودیو برای محصول سوراخ‌کاری‌دار حالت اتصال‌ها دارد و برای
  محصول بدون خانواده همان رسپی سابق.
* ذخیرهٔ ویرایش از استودیو → مانیفست → بازتولید scx با همان برچسب‌ها.
"""

import json

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from product.drill_studio import (PASS_TOL_MM, connection_status, pair_distance,
                                  panel_frames, studio_payload)
from product.drillgen import (Dayan32Geometry, Dayan32Params,
                              build_connection_plan)
from product.models import Product, ProductCategory


def _conn_json(plan):
    """مانیفست اتصال‌ها از طرح — همان شکلی که استودیو ذخیره می‌کند."""
    return [{
        'id': c.id, 'kind': c.kind, 'desc': c.desc,
        'part_a': {'name': c.a_name,
                   'holes': [{'x': h.x, 'y': h.y, 'dia': h.dia,
                              'depth': h.depth, 'kind': h.kind,
                              'face': h.face,
                              **({'z': h.z} if h.z is not None else {})}
                             for h in c.a_holes]},
        'part_b': {'name': c.b_name,
                   'holes': [{'x': h.x, 'y': h.y, 'dia': h.dia,
                              'depth': h.depth, 'kind': h.kind,
                              'face': h.face}
                             for h in c.b_holes]},
    } for c in plan]


def _product(name='کمد استودیو', drill=True):
    cat, _ = ProductCategory.objects.get_or_create(name='کمد استودیو')
    p = Product(name=name, category=cat, length=32, width=60, height=200,
                drill_family='dayan32' if drill else '')
    p.save()
    return p


class WorldAlignmentTests(SimpleTestCase):
    """درستی هندسهٔ جهانی: جفت‌سرهای اتصال روی هم می‌افتند."""

    def test_auto_plan_all_pairs_align(self):
        g = Dayan32Geometry(Dayan32Params())
        frames = panel_frames(g)
        status = connection_status(build_connection_plan(g), frames)
        confirmat = {k: v for k, v in status.items()
                     if v['dist_mm'] is not None}
        # همهٔ اتصال‌های کامل ۲+۱ سنجیده شده‌اند و همه هم‌راستا هستند
        self.assertGreaterEqual(len(confirmat), 38)
        bad = {k: v for k, v in confirmat.items() if not v['ok']}
        self.assertEqual(bad, {})
        for v in confirmat.values():
            self.assertLessEqual(v['dist_mm'], PASS_TOL_MM)

    def test_edge_kind_has_no_distance(self):
        g = Dayan32Geometry(Dayan32Params())
        frames = panel_frames(g)
        plan = build_connection_plan(g)
        edge = [c for c in plan if c.kind == 'edge']
        self.assertEqual(len(edge), 4)
        for c in edge:
            self.assertIsNone(pair_distance(c, frames))

    def test_wrong_numbering_is_flagged(self):
        """پایهٔ وادار که اشتباهاً جابه‌جا شود → ناهم‌راستا با فاصلهٔ بزرگ."""
        g = Dayan32Geometry(Dayan32Params())
        frames = panel_frames(g)
        plan = build_connection_plan(g)
        target = next(c for c in plan if c.id == 'J-c1چ')
        target.b_holes[0].y = target.b_holes[0].y + 200.0
        status = connection_status(plan, frames)
        self.assertFalse(status['J-c1چ']['ok'])
        self.assertGreater(status['J-c1چ']['dist_mm'], 100)
        # بقیه دست‌نخورده‌اند
        self.assertTrue(status['J-c2چ']['ok'])

    def test_payload_geometry_shapes(self):
        g = Dayan32Geometry(Dayan32Params())
        frames = panel_frames(g)
        # وادار چپ: باکس کنار لبهٔ چپ، عمق کامل
        f = frames['وادار چپ']
        self.assertEqual(f.size, [16.0, 2000.0, 600.0])
        self.assertEqual(f.pos, [8.0, 1000.0, 300.0])
        # کفه: مرکز کفه در بالای پاسنگ
        self.assertEqual(frames['کفه'].pos[1], 68.0)
        # درب: جلوتر از بدنه
        self.assertEqual(frames['درب ۱'].pos[2], 608.0)


class PayloadProductTests(TestCase):
    """پیلود استودیو روی محصول واقعی + ویرایش ذخیره‌شده."""

    def test_payload_reports_mismatch(self):
        p = _product()
        base = studio_payload(p)
        self.assertTrue(base['ok'])
        self.assertEqual(len(base['panels']), 15)
        self.assertEqual(base['status']['bad_count'], 0)
        conns = _conn_json(build_connection_plan(Dayan32Geometry(
            Dayan32Params(W=base['bounds']['w'], H=base['bounds']['h'],
                          D=base['bounds']['d']))))
        for c in conns:
            if c['id'] == 'J-p1چ50':
                c['part_b']['holes'][0]['y'] = \
                    c['part_b']['holes'][0]['y'] - 40.0
        p.drill_connections = conns
        p.save()
        pl = studio_payload(p)
        self.assertTrue(pl['overridden'])
        self.assertIn('J-p1چ50', pl['status']['bad'])
        self.assertEqual(pl['status']['bad_count'], 1)

    def test_payload_error_dims(self):
        p = _product()
        p.height = None
        p.save()
        pl = studio_payload(p)
        self.assertFalse(pl['ok'])
        self.assertTrue(pl['errors'])


class StudioPageTests(TestCase):
    """صفحهٔ استودیو: حالت اتصال‌ها برای محصول سوراخ‌کاری‌دار."""

    @classmethod
    def setUpTestData(cls):
        cls.admin = get_user_model().objects.create_user(
            'adm-studio', password='x', is_staff=True, is_superuser=True)

    def setUp(self):
        self.client.force_login(self.admin)

    def test_drill_mode_renders_payload(self):
        p = _product()
        r = self.client.get(reverse('product_assemble_studio', args=[p.pk]))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'اتصال‌های سوراخ‌کاری')
        self.assertContains(r, 'id-drill-payload')
        self.assertContains(r, 'drillstudio.js')
        self.assertContains(r, 'رسپی پارامتریک')

    def test_recipe_only_without_family(self):
        p = _product(drill=False)
        r = self.client.get(reverse('product_assemble_studio', args=[p.pk]))
        self.assertEqual(r.status_code, 200)
        self.assertNotContains(r, 'id-drill-payload')
        self.assertNotContains(r, 'اتصال‌های سوراخ‌کاری')

    def test_login_required(self):
        p = _product()
        self.client.logout()
        r = self.client.get(reverse('product_assemble_studio', args=[p.pk]))
        self.assertEqual(r.status_code, 302)

    def test_save_from_studio_roundtrip(self):
        """ذخیرهٔ ویرایش استودیو → مانیفست → بازتولید scx با سوراخ تازه."""
        from product.drill_store import generate_files
        p = _product()
        base = studio_payload(p)
        conns = _conn_json(build_connection_plan(Dayan32Geometry(
            Dayan32Params(W=base['bounds']['w'], H=base['bounds']['h'],
                          D=base['bounds']['d']))))
        # سرِ پیچ کفه در J-s1چ کمی جابه‌جا (ویرایش مجاز کارگاه)
        for c in conns:
            if c['id'] == 'J-s1چ':
                c['part_a']['holes'][0]['x'] = \
                    c['part_a']['holes'][0]['x'] + 5.0
        r = self.client.post(
            reverse('product_drillgen_manifest', args=[p.pk]),
            data=json.dumps({'connections': conns}, ensure_ascii=False),
            content_type='application/json')
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json().get('ok'))
        p.refresh_from_db()
        files, manifest, errors = generate_files(p)
        self.assertEqual(errors, [])
        self.assertTrue(manifest['overridden'])
        # scx سقف (idx=4، قطعهٔ اول اتصال J-s1چ) سوراخ سر جابه‌جا را دارد
        # (۳۷→۴۲)؛ کانال لبه (holes[1]) سر جایش است
        scx = files['32.60.200.600.0x288.0.4.scx']
        self.assertIn('X="42"', scx)
        self.assertIn('X="37"', scx)
