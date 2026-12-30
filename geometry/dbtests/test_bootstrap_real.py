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
        """۱۴ scx داخل صحنه (دو نسخهٔ قدیمی وادار alt) + پشت‌کار ۳میلی = ۱۵.

        پس از اصلاح تطبیق بارکد (فاز ۱): هر دو وادار با پیشوند بارکد
        تطبیق می‌خورند (L.NEW) یا خانوادهٔ اشباع‌اند (R.NEW) — هیچ‌کدام
        بارکدِ دقیق نیستند → ۱۳ قطعهٔ تأییدشده."""
        self.assertEqual(self.report['n_parts'], 15)
        self.assertEqual(self.report['n_joints'], 42)
        self.assertEqual(self.report['n_approved_parts'], 13)
        self.assertLess(self.report['n_approved_joints'], 42)
        self.assertGreater(self.report['n_approved_joints'], 0)

    def test_scenario1_barcode_match_is_approved(self):
        """تطبیق بارکدِ دقیق → قطعهٔ تأییدشده با اثر انگشت فایل.

        فقط file_id == Part.f3 تأیید خودکار است (اصلاح حیاتی ۲ — §۶)."""
        # یک قطعهٔ بارکدِ دقیق: فایل و f3 یکی‌اند
        ap = next(p for p in self.doc['parts']
                  if p['source'].get('kind') == 'scx'
                  and p['status'] == 'approved')
        self.assertEqual(ap['source']['file'], ap['barcode'])
        self.assertTrue(ap['source']['sha256'])
        self.assertEqual(self.shas_before[ap['source']['file'] + '.scx'],
                         ap['source']['sha256'])
        # چند قطعهٔ دیگر هم بارکدِ دقیق و تأییدشده‌اند (کف/سقف/طبقه‌ها/…)
        approved_scx = [p for p in self.doc['parts']
                        if p['status'] == 'approved' and p['source']['kind'] == 'scx']
        self.assertGreaterEqual(len(approved_scx), 12)

    def test_scenario1b_prefix_match_is_only_proposed(self):
        """پیشوند بارکد (نسخه‌های L.NEW/R.NEW) دیگر تأیید خودکار نیست.

        وادارها با پیشوند بارکدِ ردیف BOM تطبیق می‌خورند نه بارکدِ دقیق —
        انتخاب نسخهٔ فیزیکی از داده قابل تصمیم نیست → needs_confirmation
        + کاندیداها (مأموریت §۶)."""
        sides = [p for p in self.doc['parts'] if p['role'] == 'panel_v']
        self.assertEqual(len(sides), 2)
        for s in sides:
            self.assertEqual(s['status'], 'proposed')
            self.assertTrue(s['needs_confirmation'])
            self.assertNotEqual(s['source']['file'], s['barcode'])
            # فایل، پسوندِ بارکدِ ردیف است (خانوادهٔ بارکد)
            self.assertTrue(s['source']['file'].startswith(s['barcode'] + '.'))
        # اتصال‌های وادارهای پیشنهادی همگی پیشنهادی‌اند — نه تأییدشده (§۴)
        for s in sides:
            rel = [j for j in self.doc['joints']
                   if s['id'] in (j['a']['part'], j['b']['part'])]
            self.assertTrue(rel)
            self.assertTrue(all(j['status'] == 'proposed' for j in rel))

    def test_scenario2_saturated_family_is_proposed(self):
        """وادارها: L.NEW با پیشوند بارکدِ ردیفِ آزاد و R.NEW خانوادهٔ
        اشباع — هر دو فقط پیشنهاد.

        ردیف‌های وادار (.0.1 و .0.2) هم‌اندازه با بارکد متفاوت‌اند؛ تعیین
        اینکه کدام فایل کدام ردیف است از داده درنمی‌آید →
        needs_confirmation + کاندیدا (الزام §۶: پیشوند/خانواده فقط پیشنهاد)."""
        amb = self.report['ambiguity']
        kinds = sorted(a['kind'] for a in amb)
        self.assertEqual(kinds, ['barcode_family', 'family'])
        prop = next(p for p in self.doc['parts']
                    if p['role'] == 'panel_v' and p['id'].endswith('r_new'))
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

    # ── r88 (ایراد دادهٔ بازبینی): اورراید قدیمی در بوت‌استرپ ────────
    def _build_override(self, n=3, break_one=False):
        from product.drill_archive import analyze
        an = analyze(self.p)
        by_name = {pn.name: pn for pn in an['panels']}

        def _hole(h):
            return {'kind': h.kind, 'face': h.face, 'x': h.x, 'y': h.y,
                    'dia': h.dia, 'depth': h.depth, 'z': h.z,
                    'width': h.width, 'end_x': h.end_x, 'end_y': h.end_y}
        out = []
        for c in an['conns'][:n]:
            pa = by_name[c['part_a']['name']]
            pb = by_name[c['part_b']['name']]
            holes_a = [pa.holes[c['_ia']]]
            if c.get('_ja') is not None:
                holes_a.append(pa.holes[c['_ja']])
            holes_b = [pb.holes[c['_ib']]]
            entry_b = [_hole(h) for h in holes_b]
            if break_one and not out:
                # مختصات ویرایش‌شده: دیگر روی هیچ سوراخ واقعی نمی‌نشیند
                entry_b[0]['x'] = entry_b[0]['x'] + 50
            out.append({
                'id': str(len(out) + 1), 'kind': c['kind'],
                'desc': c['desc'],
                'part_a': {'name': pa.name,
                           'holes': [_hole(h) for h in holes_a]},
                'part_b': {'name': pb.name, 'holes': entry_b},
            })
        return out, an

    def test_legacy_drill_connections_applied_in_bootstrap_mandatory(self):
        """تست اجباری: اورراید ذخیره‌شدهٔ طراح (drill_connections) پیش از
        تبدیل اعمال می‌شود — نسخهٔ ویرایش‌شده در پیش‌نویس گم نمی‌شود.

        طراح در ویرایشگر قدیمی همهٔ اتصال‌ها به‌جز ۳ تای اول را حذف
        کرده؛ بوت‌استرپ باید همان ۳ اتصال (با ارجاع پایدار سوراخ‌ها،
        حتی سوراخ دوم سر) را به نقشه بیاورد."""
        override, _an = self._build_override(n=3)
        p2 = Product.objects.create(
            name='اورراید قدیمی', category=self.p.category, slug='ovr-old')
        p2.bom.set([pb for pb in self.p.bom.all()])
        p2.drill_connections = override
        p2.save(update_fields=['drill_connections'])
        report, errors = bootstrap_product_blueprint(p2)
        self.assertEqual(report['legacy_override']['applied'], True)
        self.assertEqual(report['legacy_override']['n_applied'], 3)
        self.assertEqual(report['legacy_override']['unmapped'], [])
        doc = draft_revision(p2).data
        self.assertEqual(len(doc['joints']), 3)
        # ارجاع پایدار + سوراخ‌های سر (r84) از خودِ آرشیو
        an_conns = _an['conns'][:3]
        for j, c in zip(doc['joints'], an_conns):
            self.assertEqual(j['a']['holes'][0], f"h{c['_ia'] + 1}")
            if c.get('_ja') is not None:
                self.assertEqual(len(j['a']['holes']), 2)
                self.assertEqual(j['a']['holes'][1], f"h{c['_ja'] + 1}")
        # اسکیمای سالم + solve سالم (اتصال‌های حذف‌شده، قید نیستند)
        from geometry.core.schema import validate_blueprint as _v
        _, errs = _v(doc)
        self.assertEqual(errs, [])
        from geometry.core.solve import solve as _s
        res = _s(doc)
        self.assertTrue(res['ok'])
        # فایل‌های آرشیو دست‌نخورده (سناریوی ۱۵ همچنان)
        self.assertEqual(_fixture_files('dayan32'), self.shas_before)

    def test_legacy_override_unmapped_hole_reported_mandatory(self):
        """تست اجباری: سوراخِ اوررایدی که روی سوراخ واقعی قطعه نمی‌نشیند
        (مختصات ویرایش‌شده) حدس زده نمی‌شود — گزارش می‌شود و بقیه اعمال."""
        override, _an = self._build_override(n=3, break_one=True)
        p2 = Product.objects.create(
            name='اورراید شکسته', category=self.p.category, slug='ovr-bad')
        p2.bom.set([pb for pb in self.p.bom.all()])
        p2.drill_connections = override
        p2.save(update_fields=['drill_connections'])
        report, errors = bootstrap_product_blueprint(p2)
        self.assertEqual(report['legacy_override']['applied'], True)
        self.assertEqual(report['legacy_override']['n_applied'], 2)
        unmapped = report['legacy_override']['unmapped']
        self.assertEqual(len(unmapped), 1)
        self.assertIn('نمی‌نشیند', unmapped[0]['reason'])
        self.assertEqual(len(draft_revision(p2).data['joints']), 2)

    def test_alternates_reported(self):
        self.assertEqual({a['file'] for a in self.report['alternates']},
                         {'32.60.200.2000.0x600.0.1',
                          '32.60.200.2000.0x600.0.2'})


class BootstrapAmbiguityTest(TestCase):
    """سناریوی ۲: ابعاد یکسان، بارکد متفاوت — فقط پیشنهاد، هرگز قطعی."""

    @override_settings(DR_SOURCE_DIR=str(FIX / 'dayan32'))
    def test_unowned_size_match_file_stays_out_of_geometry(self):
        """P0 اختلاط — فایلِ بی‌رابطهٔ بارکدی، هم‌اندازه هم که باشد،
        وارد هندسه نمی‌شود (Fail Closed)؛ ابهام با کاندیدها گزارش می‌شود.

        بارکد یکی از طبقه‌های ۵۸۱×۲۸۸ را پاک می‌کنیم → فایلش دیگر هیچ
        رابطهٔ بارکدی ندارد؛ پیش از این با تطبیق ابعادی به همان ردیف
        می‌چسبید (و می‌توانست فایل محصول دیگری با ابعاد مشابه باشد!)."""
        p = _product(['melamin.CUT', '3mm.CUT'], 'dayan32')
        shelf = ProductBOM.objects.get(
            product=p, part__f3='32.60.200.581.0x288.0.7')
        shelf.part.f3 = ''
        shelf.part.save(update_fields=['f3'])
        report, _errors = bootstrap_product_blueprint(p)
        doc = draft_revision(p).data
        # فایل مبهم: در گزارش مالکیت با کاندیدهای هم‌اندازه، بدون گره خوردن
        ambs = report['ownership']['ambiguous']
        amb = next(a for a in ambs
                   if a['file'] == '32.60.200.581.0x288.0.7')
        self.assertGreaterEqual(len(amb['candidates']), 1)
        # هیچ قطعه‌ای در سند به این فایل ارجاع ندارد
        self.assertFalse(any(
            (q.get('source') or {}).get('file')
            == '32.60.200.581.0x288.0.7' for q in doc['parts']))
        # اتصالی که فایلش را گم کرده کمتر از ۴۲ است (طبقهٔ بی‌فایل حذف شد)
        self.assertLess(len(doc['joints']), 42)

    @override_settings(DR_SOURCE_DIR=str(FIX / 'dayan32'))
    def test_misaligned_or_size_joint_is_not_approved(self):
        """P0 اختلاط: فایلِ بی‌بارکد (اتصالش سالم هم که بود) به‌کلی بیرون
        می‌ماند — پیش از این با تطبیق ابعادی می‌چسبید و اتصال proposed
        می‌گرفت؛ حالا اصلاً وارد هندسه نمی‌شود تا گره‌ای سالم جا بگذارد."""
        p = _product(['melamin.CUT', '3mm.CUT'], 'dayan32')
        shelf = ProductBOM.objects.get(
            product=p, part__f3='32.60.200.581.0x288.0.7')
        shelf.part.f3 = ''
        shelf.part.save(update_fields=['f3'])
        report, _ = bootstrap_product_blueprint(p)
        doc = draft_revision(p).data
        fid = '32.60.200.581.0x288.0.7'
        # نه فایل در سند است، نه اتصالی از آن ساخته شد
        self.assertFalse(any((q.get('source') or {}).get('file') == fid
                             for q in doc['parts']))
        part_ids = {q['id'] for q in doc['parts']}
        related = [j for j in doc['joints']
                  if j['a']['part'] not in part_ids
                  or j['b']['part'] not in part_ids]
        self.assertEqual(related, [])
        # و کمبود فایل صادقانه گزارش شد
        amb = next((a for a in report['ownership']['ambiguous']
                    if a['file'] == fid), None)
        self.assertIsNotNone(amb)
        self.assertLess(len(doc['joints']), 42)

    @override_settings(DR_SOURCE_DIR=str(FIX / 'dayan32'))
    def test_duplicate_bom_rows_reported_no_wrong_row_id_mandatory(self):
        """تست اجباری (r88 — ایراد دادهٔ بازبینی): یک Part در دو ردیف BOM.

        نگاشت part_id→pk مبهم است؛ ردیف قطعی انتخاب نمی‌شود (bom_row_id
        نوشته نمی‌شود)، ابهام در گزارش می‌آید — نه این‌که بی‌صدا آخرین
        ردیف گره بخورد."""
        p = _product(['melamin.CUT', '3mm.CUT'], 'dayan32')
        pb = ProductBOM.objects.filter(product=p).first()
        dup_part = pb.part
        ProductBOM.objects.create(product=p, part=dup_part,
                                  quantity=1)
        report, _errors = bootstrap_product_blueprint(p)
        ambs = report.get('bom_row_ambiguity') or []
        self.assertEqual(len(ambs), 1)
        self.assertEqual(ambs[0]['part_id'], dup_part.pk)
        self.assertEqual(len(ambs[0]['rows']), 2)
        self.assertIn('چند ردیف', ambs[0]['reason'])
        doc = draft_revision(p).data
        # هیچ قطعه‌ای به ردیفِ یکی از دو ردیف تکراری گره نخورده
        for q in doc['parts']:
            if q.get('bom_part_id') == dup_part.pk:
                self.assertNotIn('bom_row_id', q)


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
