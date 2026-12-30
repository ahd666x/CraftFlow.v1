# -*- coding: utf-8 -*-
"""تست بوت‌استرپ نقشه از فایل‌های واقعی کارگاه (فاز ۲).

فیکسچرها عین test_drill_archive_real: dayan32 (کمد) و laundry (لاندری باکس).
سناریوهای مأموریت که این‌جا اثبات می‌شوند:
  ۱ بارکد↔فایل · ۲ ابعاد یکسان/بارکد متفاوت (فقط proposed) ·
  ۳ قطعه بدون scx (پشت‌کار از BOM) · ۱۵ تغییرناپذیری آرشیو (sha256) ·
  ۵ بازتولید هندسه r55 (برابری فریم‌ها) + عدم بازنویسی تأییدشده.
"""

import hashlib
from pathlib import Path

from django.test import TestCase, override_settings

from geometry.core.schema import validate_blueprint
from geometry.core.solve import solve
from geometry.services import (approved_revision, bootstrap_product_blueprint,
                               draft_revision, get_definition,
                               save_revision)
from product.drill_archive import archive_payload
from product.models import Product, ProductBOM

FIX = Path(__file__).resolve().parents[2] / 'product' / 'tests' / 'fixtures' / 'drill'


def _product(cut_names, sample):
    from product.cut_import import materialize_cutlists, parse_cutlist
    from product.models import ProductCategory
    cat, _ = ProductCategory.objects.get_or_create(name='هندسه')
    p = Product.objects.create(name=f'هندسه {sample}', category=cat,
                               slug=f'geo-{sample}')
    cls = []
    for name in cut_names:
        r = parse_cutlist(name, (FIX / sample / name).read_bytes())
        cls.extend(r if isinstance(r, list) else [r])
    materialize_cutlists(p, cls)
    return p


def _fixture_files(sample):
    return {f.name: hashlib.sha256(f.read_bytes()).hexdigest()
            for f in sorted((FIX / sample).glob('*.scx'))}


@override_settings(DR_SOURCE_DIR=str(FIX / 'dayan32'))
class BootstrapDayan32Test(TestCase):
    """سناریوهای ۱ و ۲ و ۳ و ۱۵ روی کمد واقعی ۳۲×۶۰×۲۰۰."""

    def setUp(self):
        self.p = _product(['melamin.CUT', '3mm.CUT'], 'dayan32')
        self.shas_before = _fixture_files('dayan32')
        self.report, self.errors = bootstrap_product_blueprint(self.p)
        self.rev = draft_revision(self.p)
        self.doc = self.rev.data
        _, self.schema_errors = validate_blueprint(self.doc)

    def test_schema_clean(self):
        self.assertEqual(self.schema_errors, [])

    def test_counts_match_r55(self):
        """۱۴ scx داخل صحنه (دو نسخهٔ قدیمی وادار alt) + پشت‌کار ۳میلی = ۱۵."""
        self.assertEqual(self.report['n_parts'], 15)
        self.assertEqual(self.report['n_joints'], 42)
        # همهٔ قطعات جز وادار راست بارکدی‌اند؛ وادار راست خانوادهٔ اشباع (سناریوی ۲)
        self.assertEqual(self.report['n_approved_parts'], 14)
        self.assertLess(self.report['n_approved_joints'], 42)
        self.assertGreater(self.report['n_approved_joints'], 0)

    def test_scenario1_barcode_match_is_approved(self):
        """تطبیق بارکد → قطعه تأییدشده با اثر انگشت فایل (L.NEW و بقیه)."""
        sides = [p for p in self.doc['parts'] if p['role'] == 'panel_v']
        self.assertEqual(len(sides), 2)
        by_status = {p['status']: p for p in sides}
        self.assertIn('approved', by_status)
        ap = by_status['approved']
        self.assertEqual(ap['source']['kind'], 'scx')
        self.assertTrue(ap['source']['sha256'])
        self.assertEqual(self.shas_before[ap['source']['file'] + '.scx'],
                         ap['source']['sha256'])
        # چند قطعهٔ دیگر هم بارکدی و تأییدشده‌اند (کف/سقف/طبقه‌ها/…)
        approved_scx = [p for p in self.doc['parts']
                        if p['status'] == 'approved' and p['source']['kind'] == 'scx']
        self.assertGreaterEqual(len(approved_scx), 12)

    def test_scenario2_saturated_family_is_proposed(self):
        """وادار راست: فایل R.NEW با پیشوند بارکدِ ردیفِ مصرف‌شده — فقط پیشنهاد.

        ردیف‌های وادار (.0.1 و .0.2) هم‌اندازه با بارکد متفاوت‌اند؛ تعیین
        اینکه R.NEW کدام است از داده درنمی‌آید → needs_confirmation + کاندیدا."""
        amb = self.report['ambiguity']
        self.assertEqual(len(amb), 1)
        self.assertEqual(amb[0]['kind'], 'family')
        prop = next(p for p in self.doc['parts'] if p['id'] == amb[0]['part'])
        self.assertEqual(prop['role'], 'panel_v')
        self.assertEqual(prop['status'], 'proposed')
        self.assertTrue(prop['needs_confirmation'])
        self.assertTrue(all(h['status'] == 'proposed' for h in prop['holes']))
        # اتصال‌های این وادار همگی پیشنهادی‌اند — نه تأییدشده (الزام §۴)
        rel = [j for j in self.doc['joints']
               if prop['id'] in (j['a']['part'], j['b']['part'])]
        self.assertTrue(rel)
        self.assertTrue(all(j['status'] == 'proposed' for j in rel))

    def test_scenario3_part_without_scx_from_bom(self):
        """پشت‌کار ۳میلی فقط در BOM است → source.kind=bom و تأییدشده."""
        backs = [p for p in self.doc['parts'] if p['role'] == 'back']
        self.assertEqual(len(backs), 1)
        self.assertEqual(backs[0]['source']['kind'], 'bom')
        self.assertEqual(backs[0]['status'], 'approved')
        self.assertEqual(backs[0]['size']['T'], 3.0)

    def test_scenario15_archive_untouched(self):
        """بوت‌استرپ فقط می‌خواند: sha256 همهٔ فایل‌ها قبل/بعد یکی."""
        self.assertEqual(_fixture_files('dayan32'), self.shas_before)

    def test_solve_reproduces_r55_frames(self):
        """برابری با موتور r55: مکان/اندازهٔ هر پنل عین archive_payload."""
        res = solve(self.doc)
        self.assertTrue(res['ok'], res['errors'])
        self.assertEqual(len(res["instances"]), 15)
        arc = archive_payload(self.p)
        by_name = {pn['name']: pn for pn in arc['panels']}
        for inst in res['instances']:
            ref = by_name[inst['name']]
            for k in range(3):
                self.assertAlmostEqual(inst['pos'][k], ref['pos'][k], places=1,
                                       msg=inst['name'])
                self.assertAlmostEqual(inst['size'][k], ref['size'][k], places=1,
                                       msg=inst['name'])
            self.assertEqual(len(inst['holes']), len(ref['holes']))

    def test_solve_joint_dists_equal_r55(self):
        res = solve(self.doc)
        arc = archive_payload(self.p)
        arc_dists = sorted(round(c['status']['dist_mm'], 1)
                           for c in arc['connections'])
        bp_dists = sorted(round(j['dist_mm'], 1) for j in res['joints'])
        self.assertEqual(bp_dists, arc_dists)
        self.assertTrue(all(j['ok'] for j in res['joints']))

    def test_bootstrap_then_approve_then_rebootstrap_keeps_approved(self):
        """بوت‌استرپ مجدد نسخهٔ تأییدشده را بازنویسی نمی‌کند (الزام §۵)."""
        # بوت‌استرپ dayan32 آیتم مبهم دارد → جریان طراح: تأیید آیتم‌ها و
        # فعال‌سازی (§۱۲)؛ سپس بوت‌استرپ مجدد
        from geometry.dbtests._helpers import approve_all_blueprint_items
        approve_all_blueprint_items(self.p)
        approved_data = dict(approved_revision(self.p).data)
        bootstrap_product_blueprint(self.p)
        self.assertEqual(approved_revision(self.p).data, approved_data)
        self.assertNotEqual(draft_revision(self.p),
                            approved_revision(self.p))
        self.assertIn(approved_revision(self.p).origin, ('manual', 'bootstrap'))

    def test_override_note_in_meta(self):
        """بوت‌استرپ اورراید قدیمی drill_connections را نادیده می‌گیرد و اعلام می‌کند."""
        self.assertTrue(self.doc['meta']['bootstrap']['archive_override_ignored'])

    def test_alternates_reported(self):
        self.assertEqual({a['file'] for a in self.report['alternates']},
                         {'32.60.200.2000.0x600.0.1',
                          '32.60.200.2000.0x600.0.2'})


class BootstrapAmbiguityTest(TestCase):
    """سناریوی ۲: ابعاد یکسان، بارکد متفاوت — فقط پیشنهاد، هرگز قطعی."""

    @override_settings(DR_SOURCE_DIR=str(FIX / 'dayan32'))
    def test_size_match_is_proposed_with_candidates(self):
        p = _product(['melamin.CUT', '3mm.CUT'], 'dayan32')
        # بارکد یکی از چهار طبقهٔ ۵۸۱×۲۸۸ را پاک می‌کنیم → فایلش فقط با
        # ابعاد به یکی از ردیف‌های هم‌اندازه می‌خورد (سه ردیف دیگر مانع)
        # طبقهٔ ثابت (دارای کانال دو سر) را مبهم می‌کنیم — نه شناورِ بی‌سوراخ
        shelf = ProductBOM.objects.get(
            product=p, part__f3='32.60.200.581.0x288.0.7')
        shelf.part.f3 = ''
        shelf.part.save(update_fields=['f3'])
        report, _errors = bootstrap_product_blueprint(p)
        doc = draft_revision(p).data
        # دو ابهام: وادار راست (خانوادهٔ اشباع — همیشه) + طبقهٔ بدون بارکد (size)
        size_ambs = [a for a in report['ambiguity'] if a['kind'] == 'size']
        self.assertEqual(len(size_ambs), 1)
        amb = size_ambs[0]
        prop = next(q for q in doc['parts'] if q['id'] == amb['part'])
        self.assertEqual(prop['status'], 'proposed')
        self.assertTrue(prop.get('needs_confirmation'))
        # کاندیداهای هم‌اندازه (به‌جز خودش) در گزارش‌اند
        self.assertGreaterEqual(len(amb['candidates']), 1)
        names = [c['name'] for c in amb['candidates']]
        self.assertNotIn(prop['name'], names)
        # سوراخ‌های قطعهٔ مبهم هم پیشنهادی‌اند — نه تأییدشده
        self.assertTrue(all(h['status'] == 'proposed' for h in prop['holes']))

    @override_settings(DR_SOURCE_DIR=str(FIX / 'dayan32'))
    def test_misaligned_or_size_joint_is_not_approved(self):
        """اتصالی که یکی از طرفینش تطبیق‌ابعادی است → proposed (هرچند سالم)."""
        p = _product(['melamin.CUT', '3mm.CUT'], 'dayan32')
        shelf = ProductBOM.objects.get(
            product=p, part__f3='32.60.200.581.0x288.0.7')
        shelf.part.f3 = ''
        shelf.part.save(update_fields=['f3'])
        report, _ = bootstrap_product_blueprint(p)
        doc = draft_revision(p).data
        amb_pid = [a for a in report['ambiguity'] if a['kind'] == 'size'][0]['part']
        related = [j for j in doc['joints']
                   if amb_pid in (j['a']['part'], j['b']['part'])]
        self.assertTrue(related)
        self.assertTrue(all(j['status'] == 'proposed' for j in related))
        self.assertLess(report['n_approved_joints'], 42)


class BootstrapLaundryTest(TestCase):
    @override_settings(DR_SOURCE_DIR=str(FIX / 'laundry'))
    def test_laundry_bootstrap_solve_ok(self):
        p = _product(['melamin.CUT'], 'laundry')
        report, errors = bootstrap_product_blueprint(p)
        self.assertEqual(errors, [])
        res = solve(draft_revision(p).data)
        self.assertTrue(res['ok'], res['errors'])
        arc = archive_payload(p)
        self.assertEqual(report['n_parts'], len(arc['panels']))
        self.assertEqual(report['n_joints'], len(arc['connections']))
        # برابری فریم‌ها
        by_name = {pn['name']: pn for pn in arc['panels']}
        for inst in res['instances']:
            ref = by_name[inst['name']]
            for k in range(3):
                self.assertAlmostEqual(inst['pos'][k], ref['pos'][k], places=1)
                self.assertAlmostEqual(inst['size'][k], ref['size'][k], places=1)

    @override_settings(DR_SOURCE_DIR=str(FIX / 'laundry'))
    def test_manual_edit_survives_as_new_revision(self):
        """سناریوی ۵: اصلاح دستی = بازنگری تازه با مبدأ manual؛
        دادهٔ نسخهٔ تأییدشدهٔ قبلی بایت‌به‌بایت دست‌نخورده."""
        import copy
        p = _product(['melamin.CUT'], 'laundry')
        bootstrap_product_blueprint(p)
        from geometry.services import approve_revision
        # r87: بازهٔ مرزی دادهٔ واقعی → پذیرش آگاهانه با دلیل
        approve_revision(p, override_reason='بازهٔ کارگاهی پذیرفته شد')
        approved_before = copy.deepcopy(approved_revision(p).data)
        doc = copy.deepcopy(approved_before)
        target = next(j for j in doc['joints'] if j['axis'] == 'y')
        old = target['coord']['expr']
        target['coord']['expr'] = old + 50
        target['origin'] = 'manual'
        save_revision(p, doc, origin='manual')
        revs = list(get_definition(p).revisions.all())
        self.assertEqual(len(revs), 2)
        self.assertEqual(revs[0].origin, 'manual')       # آخرین = دستی
        # نسخهٔ تأییدشده عین قبل است — اصلاح دستی آن را بازنویسی نکرد
        self.assertEqual(approved_revision(p).data, approved_before)
        self.assertNotEqual(draft_revision(p).data, approved_before)


if __name__ == '__main__':
    import unittest
    unittest.main()
