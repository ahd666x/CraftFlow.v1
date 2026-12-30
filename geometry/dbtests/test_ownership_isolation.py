# -*- coding: utf-8 -*-
"""تست‌های اجباری P0 — اختلاط قطعات/اتصال‌های محصولات در آرشیو مشترک.

۱۲ سناریوی مأموریت (§۱۳) روی فیکسچرهای واقعی کارگاه:
  ۱  آرشیو مشترک سه محصول — بوت‌استرپ هر کدام فقط دادهٔ خودش
  ۲  قطعات هم‌بعدِ بین محصولات — تطبیق ابعادی فایل خارجی را وصل نمی‌کند
  ۳  نسخه‌های L.NEW/R.NEW خودی حفظ؛ نسخهٔ بارکدِ محصول دیگر رد
  ۴  فایل ناشناس → گزارش خارج از محدوده، بدون قطعهٔ مستقل/بدنه/اتصال
  ۵  چندکاندیدی → ابهام ثبت، نه انتخاب شانسی
  ۶  اتصال قدیمی از محصول دیگر (drill_connections) → رد صریح
  ۷  اتصال با یک سر خودی و یک سر خارجی → هرگز تأیید نمی‌شود
  ۸  رشد آرشیو با فایل‌های خارجی بیشتر → بوت‌استرپ مجدد پاک می‌ماند
  ۹  اصلاحات دستی در بوت‌استرپ مجدد حفظ؛ دادهٔ خارجی منتقل نمی‌شود
  ۱۰ سه محصول مستقل، هر کدام درست
  ۱۱ نقشهٔ آلوده تأیید/انتشار/تولید/اسکن را می‌بندد
  ۱۲ مسیرهای قدیمی (dayan32 و laundry) سالم می‌مانند

نقش فیکسچرها: dayan32 = km1 (دایان ۳۲)، laundry = km6 (فایل‌های واقعی
km6.* — همان‌هایی که در شواهد کاربر به km1 نشت کرده بودند)، فایل km5 =
رونوشتی با ابعاد عین وادارهای km1 (۲۰۰۰×۶۰۰ — همان
km5.2000.0x600.0.1 گزارش کاربر).
"""

import copy
import shutil
import tempfile
from pathlib import Path

from django.conf import settings
from django.test import TestCase, override_settings

from geometry.core.schema import validate_blueprint
from geometry.core.solve import solve
from geometry.services import (RevisionError, approve_revision,
                               approved_revision, bootstrap_product_blueprint,
                               draft_revision, machine_files_for,
                               save_revision, set_published)
from product.drill_archive import analyze
from product.models import Part, Product, ProductBOM

FIX = Path(__file__).resolve().parents[2] / 'product' / 'tests' / 'fixtures' / 'drill'


def _shared_dir(extra=()):
    """آرشیو مشترک سه محصول: dayan32 (km1) + laundry (km6) + فایل km5."""
    tmp = Path(tempfile.mkdtemp(prefix='cf-shared-'))
    for f in (FIX / 'dayan32').glob('*.scx'):
        shutil.copy(f, tmp / f.name)
    for f in (FIX / 'laundry').glob('*.scx'):
        shutil.copy(f, tmp / f.name)
    # فایل km5: هم‌بعدِ وادارهای km1 (عین فایل شاهد کاربر)
    shutil.copy(FIX / 'dayan32' / '32.60.200.2000.0x600.0.1.scx',
                tmp / 'km5.2000.0x600.0.1.scx')
    shutil.copy(FIX / 'dayan32' / '32.60.200.2000.0x600.0.1.scx',
                tmp / 'km5.2000.0x600.0.2.L.NEW.scx')   # نسخهٔ بارکد km5
    for name in extra:
        shutil.copy(tmp / name[0], tmp / name[1])
    return tmp


def _rm(testcase, d):
    testcase.addCleanup(shutil.rmtree, d, ignore_errors=True)


def _km1(tag='own-km1'):
    """محصول دایان ۳۲ (km1) از CUT واقعی."""
    from product.cut_import import materialize_cutlists, parse_cutlist
    from product.models import ProductCategory
    cat, _ = ProductCategory.objects.get_or_create(name='اختلاط-P0')
    p = Product.objects.create(name=f'دایان ۳۲ {tag}', category=cat,
                               slug=tag)
    cls = []
    for name in ('melamin.CUT', '3mm.CUT'):
        r = parse_cutlist(name, (FIX / 'dayan32' / name).read_bytes())
        cls.extend(r if isinstance(r, list) else [r])
    materialize_cutlists(p, cls)
    return p


def _km5():
    """محصول دوم: وادار ۲۰۰۰×۶۰۰ با بارکد km5 (هم‌بعد با وادار km1)."""
    from product.models import Material, ProductCategory
    cat, _ = ProductCategory.objects.get_or_create(name='اختلاط-P0')
    mat, _ = Material.objects.get_or_create(name='melamin',
                                             defaults={'thickness': 16})
    p = Product.objects.create(name='محصول km5', category=cat, slug='own-km5')
    part = Part.objects.create(name='وادار km5', f2='وادار',
                               f3='km5.2000.0x600.0.1',
                               length=2000, width=600, material=mat)
    ProductBOM.objects.create(product=p, part=part, quantity=1)
    return p


def _km6():
    """محصول سوم: لاندری (km6) از CUT واقعی."""
    from product.cut_import import materialize_cutlists, parse_cutlist
    from product.models import ProductCategory
    cat, _ = ProductCategory.objects.get_or_create(name='اختلاط-P0')
    p = Product.objects.create(name='لاندری', category=cat, slug='own-km6')
    r = parse_cutlist('melamin.CUT',
                      (FIX / 'laundry' / 'melamin.CUT').read_bytes())
    materialize_cutlists(p, r if isinstance(r, list) else [r])
    return p


def _doc_files(doc):
    """فایل‌های مرجع‌شده در سند — برای اثبات نبود دادهٔ خارجی."""
    return {(p.get('source') or {}).get('file') or '' for p in doc['parts']} - {''}


def _foreign_part(template, file_id, pid):
    """قطعهٔ «آلوده» شبیه نسخه‌های قدیمی — کپی یک قطعهٔ سالم با فایل
    خارجی؛ نمونه‌های صریح حذف می‌شوند تا شناسهٔ نمونه تکراری نشود.
    لنگر دور از بدنه + یک سوراخ ثابت → solve سالم می‌ماند تا «گرهٔ
    مالکیت» همان چیزی باشد که تولید را می‌بندد، نه خطای هندسه."""
    q = copy.deepcopy(template)
    q['id'] = pid
    q['name'] = file_id
    q['barcode'] = file_id
    q['source'] = {'kind': 'scx', 'file': file_id}
    # نقش جلو نیست تا «هم‌پوشانی جلو» جدا از مالکیت، حل را نشکند؛
    # هدف این تست گرهٔ مالکیت است، نه هندسه
    q['role'] = 'shelf'
    q['anchor'] = {'kind': 'plane', 'pos': {'x': 100, 'y': 100, 'z': 1500}}
    q['status'] = 'approved'
    q['holes'] = [{'k': 'h_for', 'kind': 'drill', 'face': '5',
                  'x': 50, 'y': 50, 'dia': 8, 'depth': 12,
                  'rule': 'fixed', 'status': 'approved'}]
    q.pop('instances', None)
    q.pop('bom_part_id', None)
    q.pop('bom_row_id', None)
    return q


# ── ۱ + ۲ + ۳: آرشیو مشترک؛ قطعهٔ هم‌بعد؛ نسخه‌ها ─────────────────────

@override_settings(DR_SOURCE_DIR='set-in-setUp')
class SharedArchiveIsolationTest(TestCase):
    """سناریوهای ۱، ۲، ۳ — بوت‌استرپ km1 در آرشیو مشترکِ سه محصول."""

    def setUp(self):
        self.d = _shared_dir()
        _rm(self, self.d)
        self.p = _km1()
        from django.test import override_settings as _ov
        with _ov(DR_SOURCE_DIR=str(self.d)):
            self.report, self.errors = bootstrap_product_blueprint(self.p)
            self.an = analyze(self.p)
        self.doc = draft_revision(self.p).data

    def test_s1_no_foreign_contamination(self):
        """۱: هیچ فایل/قطعه/اتصال km5 یا km6 وارد نقشهٔ km1 نمی‌شود."""
        files = _doc_files(self.doc)
        self.assertTrue(files, 'سند باید فایل داشته باشد')
        self.assertTrue(all(f.startswith('32.60.200')
                            for f in files), files)
        names = ' '.join(p['name'] for p in self.doc['parts'])
        self.assertNotIn('km6', names)
        self.assertNotIn('km5', names)
        # همان تعداد/ابعاد بوت‌استرپ تک‌محصولی
        self.assertEqual(self.report['n_parts'], 15)   # ۱۴ scx + پشت‌کار
        self.assertEqual(self.report['n_joints'], 42)
        b = self.report['bounds']
        self.assertEqual((b['w'], b['h'], b['d']), (320.0, 2000.0, 600.0))

    def test_s1_ownership_report_complete(self):
        """گزارش مالکیت: ۴۱ فایل → ۱۶ مال، ۲ مبهم، ۲۳ خارج از محدوده."""
        s = self.an['ownership']['summary']
        self.assertEqual(s['total'], 41)
        self.assertEqual(s['included'], 16)
        self.assertEqual(s['barcode'], 14)
        self.assertEqual(s['barcode_version'], 2)
        self.assertEqual(s['ambiguous'], 2)
        self.assertEqual(s['out_of_scope'], 23)
        oos = self.an['ownership']['out_of_scope']
        self.assertTrue(all(f['file'].startswith('km6')
                            for f in oos if not f['file'].startswith('km5')))

    def test_s2_same_dims_do_not_connect_foreign_file(self):
        """۲: فایل km5 (۲۰۰۰×۶۰۰ = عین وادارهای km1) به BOM km1 نمی‌چسبد."""
        files = _doc_files(self.doc)
        self.assertNotIn('km5.2000.0x600.0.1', files)
        amb = {f['file']: f for f in self.an['ownership']['ambiguous']}
        self.assertIn('km5.2000.0x600.0.1', amb)
        # کاندیدهای هم‌اندازه گزارش شده‌اند — ولی انتخاب نه
        self.assertGreaterEqual(
            len(amb['km5.2000.0x600.0.1']['candidates']), 1)

    def test_s3_own_versions_kept_foreign_versions_rejected(self):
        """۳: نسخه‌های L.NEW/R.NEW خودی در نقشه‌اند؛ نسخهٔ km5 رد شده."""
        files = _doc_files(self.doc)
        self.assertIn('32.60.200.2000.0x600.0.2.L.NEW', files)
        # نسخهٔ بارکدِ محصول دیگر (هم‌بعد) مالک نیست → مبهم، نه ورود
        self.assertNotIn('km5.2000.0x600.0.2.L.NEW', files)
        amb = {f['file'] for f in self.an['ownership']['ambiguous']}
        self.assertIn('km5.2000.0x600.0.2.L.NEW', amb)


# ── ۴: فایل ناشناس ───────────────────────────────────────────────────

@override_settings(DR_SOURCE_DIR='set-in-setUp')
class UnknownFileTest(TestCase):
    def setUp(self):
        self.d = _shared_dir()
        _rm(self, self.d)
        # فایل ناشناس: نه بارکد، نه هم‌بعدِ هیچ ردیف km1 (ابعاد ۱۵۰×۳۰۰)
        (self.d / 'unknown.777.0x111.0.1.scx').write_bytes(
            (FIX / 'laundry' / 'km6.300.0x150.0.17.scx').read_bytes())
        self.p = _km1()

    def test_s4_unknown_file_out_of_scope(self):
        from django.test import override_settings as _ov
        with _ov(DR_SOURCE_DIR=str(self.d)):
            report, _e = bootstrap_product_blueprint(self.p)
            an = analyze(self.p)
        doc = draft_revision(self.p).data
        # گزارش صریح
        oos = {f['file']: f for f in an['ownership']['out_of_scope']}
        self.assertIn('unknown.777.0x111.0.1', oos)
        # بدون قطعهٔ مستقل
        self.assertNotIn('unknown.777.0x111.0.1', _doc_files(doc))
        # بدون اثر بر بدنه و اتصال‌ها (همان اعداد آرشیو تمیز)
        bb = report['bounds']
        self.assertEqual((bb['w'], bb['h'], bb['d']),
                         (320.0, 2000.0, 600.0))
        self.assertEqual(report['n_joints'], 42)
        self.assertEqual(report['n_parts'], 15)

    def test_s4b_corrupt_file_reported(self):
        (self.d / 'broken.123.0x45.0.1.scx').write_text('این XML نیست')
        from django.test import override_settings as _ov
        with _ov(DR_SOURCE_DIR=str(self.d)):
            an = analyze(self.p)
        cor = [f['file'] for f in an['ownership']['corrupt']]
        self.assertIn('broken.123.0x45.0.1', cor)
        self.assertNotIn('broken.123.0x45.0.1', an['ownership']['allowed'])


# ── ۵: چندکاندیدی ────────────────────────────────────────────────────

@override_settings(DR_SOURCE_DIR='set-in-setUp')
class MultiCandidateTest(TestCase):
    def setUp(self):
        self.d = _shared_dir()
        _rm(self, self.d)
        self.p = _km1()

    def test_s5_multi_match_is_ambiguity_not_random_pick(self):
        """دو ردیف هم‌بعد در BOM km1 + فایل خارجی هم‌بعد → فایل با همهٔ
        کاندیدها «مبهم» می‌شود و به هیچ‌کدام گره نمی‌خورد."""
        from product.models import Material
        mat = Material.objects.first()
        # ردیف دوم هم‌بعد (درب بلند) با بارکد خودش
        p2 = Part.objects.create(name='درب بلند', f2='درب',
                                  f3='32.60.200.2000.0x600.9.9',
                                  length=2000, width=600, material=mat)
        ProductBOM.objects.create(product=self.p, part=p2, quantity=1)
        from django.test import override_settings as _ov
        with _ov(DR_SOURCE_DIR=str(self.d)):
            report, _e = bootstrap_product_blueprint(self.p)
            an = analyze(self.p)
        doc = draft_revision(self.p).data
        amb = next(f for f in an['ownership']['ambiguous']
                   if f['file'] == 'km5.2000.0x600.0.1')
        # هر دو ردیف هم‌بند (خودی و تازه) کاندیدند — نه انتخاب شانسی
        cands = {c['barcode'] for c in amb['candidates']}
        self.assertIn('32.60.200.2000.0x600.9.9', cands)
        self.assertTrue(cands & {'32.60.200.2000.0x600.0.1',
                                 '32.60.200.2000.0x600.0.2'}, cands)
        self.assertGreaterEqual(len(cands), 2)
        self.assertNotIn('km5.2000.0x600.0.1', _doc_files(doc))
        # پنل فیزیکی وادار (۲۰۰۰×۶۰۰) همچنان از فایل‌های خودی است —
        # هر کدام از چهار فایل خودی که فیزیکی انتخاب شده باشد
        side_files = {'32.60.200.2000.0x600.0.1',
                     '32.60.200.2000.0x600.0.2',
                     '32.60.200.2000.0x600.0.2.L.NEW',
                     '32.60.200.2000.0x600.0.2.R.NEW'}
        self.assertTrue(side_files & _doc_files(doc), _doc_files(doc))
        self.assertTrue(all(f.startswith('32.60.200') for f in _doc_files(doc)))


# ── ۶: اورراید قدیمی خارجی ───────────────────────────────────────────

class LegacyOverrideForeignTest(TestCase):
    def setUp(self):
        self.d = _shared_dir()
        _rm(self, self.d)
        self._ov = override_settings(DR_SOURCE_DIR=str(self.d))
        self._ov.enable()
        self.addCleanup(self._ov.disable)
        self.p = _km1()

    def test_s6_foreign_legacy_connection_rejected(self):
        """drill_connections با نام قطعهٔ km6 → رد صریح + بدون جایگزینی
        بی‌صدای اتصال‌های خودکار."""
        self.p.drill_connections = [{
            'id': '1', 'kind': 'confirmat', 'desc': 'خارجی',
            'part_a': {'name': 'km6.430.0x293.5.10'},
            'part_b': {'name': 'km6.300.0x150.0.17'},
            # سوراخ‌های واقعیِ آن فایل‌ها — تا رد، به‌خاطر مالکیت باشد
            'holes': [],
        }, {
            'id': '2', 'kind': 'confirmat', 'desc': 'خودی',
            'part_a': {'name': 'وادار چپ', 'holes': []},
            'part_b': {'name': 'طبقه ۱', 'holes': []},
        }]
        self.p.save(update_fields=['drill_connections'])
        from django.test import override_settings as _ov
        with _ov(DR_SOURCE_DIR=str(self.d)):
            report, _e = bootstrap_product_blueprint(self.p)
        lo = report['legacy_override']
        self.assertFalse(lo['applied'])
        self.assertIn('اسمبل خودکار', lo.get('reason', ''))
        doc = draft_revision(self.p).data
        names = ' '.join(p['name'] for p in doc['parts'])
        self.assertNotIn('km6', names)
        # اتصال‌های خودکار حذف نشدند (جایگزینی بی‌صدا ممنوع)
        self.assertTrue(doc['joints'])

    def test_s6b_partial_override_applies_valid_and_reports_rejected(self):
        """اورراید با یک اتصال خودِ طراح معتبر: بخش معتبر اعمال می‌شود و
        ردّها گزارش می‌شوند — هیچ اتصالی بی‌سروصدا نمی‌ماند."""
        # اتصال معتبر از تحلیل واقعی: اولین اتصال خودکار را بردار
        from django.test import override_settings as _ov
        with _ov(DR_SOURCE_DIR=str(self.d)):
            bootstrap_product_blueprint(self.p)
        an0 = analyze(self.p)
        c = an0['conns'][0]
        self.p.drill_connections = [{
            'id': c['id'], 'kind': c.get('kind') or 'confirmat',
            'desc': 'خودی طراح',
            'part_a': {'name': c['part_a']['name'],
                       'holes': [{'x': h['x'], 'y': h['y'],
                                  'face': h['face'], 'kind': h['kind'],
                                  'dia': h['dia'], 'depth': h['depth']}
                                 for h in c['part_a']['holes']]},
            'part_b': {'name': c['part_b']['name'],
                       'holes': [{'x': h['x'], 'y': h['y'],
                                  'face': h['face'], 'kind': h['kind'],
                                  'dia': h['dia'], 'depth': h['depth']}
                                 for h in c['part_b']['holes']]},
        }, {
            'id': '99', 'kind': 'confirmat', 'desc': 'خارجی',
            'part_a': {'name': 'km6.430.0x293.5.10', 'holes': []},
            'part_b': {'name': 'km6.300.0x150.0.17', 'holes': []},
        }]
        self.p.save(update_fields=['drill_connections'])
        with _ov(DR_SOURCE_DIR=str(self.d)):
            report, _e = bootstrap_product_blueprint(self.p)
        lo = report['legacy_override']
        self.assertTrue(lo['applied'], lo)
        self.assertEqual(lo['n_applied'], 1)
        self.assertTrue(any('مجاز' in (u.get('reason') or '')
                            for u in lo['unmapped']), lo['unmapped'])


# ── ۷: اتصال دو سر ناهم‌محصول ───────────────────────────────────────

class MixedEndJointTest(TestCase):
    def setUp(self):
        self.d = _shared_dir()
        _rm(self, self.d)
        self._ov = override_settings(DR_SOURCE_DIR=str(self.d))
        self._ov.enable()
        self.addCleanup(self._ov.disable)
        self.p = _km1()

    def test_s7_mixed_end_joint_never_approved(self):
        """اتصالِ یک-سر-خودی/یک-سر-km6: نه در اسکیما، نه در تأیید."""
        from django.test import override_settings as _ov
        with _ov(DR_SOURCE_DIR=str(self.d)):
            bootstrap_product_blueprint(self.p)
        doc = draft_revision(self.p).data
        # قطعهٔ خارجی را دستی اضافه می‌کنیم (شبیه آلودگی قدیمی)
        km6_part = _foreign_part(doc['parts'][0], 'km6.1900.0x400.0.0',
                                 'p_km6_foreign')
        doc['parts'].append(km6_part)
        base = doc['parts'][0]
        doc['joints'].append({
            'id': 'jmix', 'kind': 'confirmat',
            'desc': 'خودی ↔ خارجی',
            'a': {'part': base['id'],
                  'hole': base['holes'][0]['k']},
            'b': {'part': 'p_km6_foreign',
                  'hole': km6_part['holes'][0]['k']},
            'coord': {'expr': 500},
        })
        # اسکیما سالم است (هر دو قطعه در سندند) — ولی گرهٔ مالکیت می‌بندد
        rev, errs = save_revision(self.p, doc, origin='manual')
        self.assertEqual(errs, [])
        with self.assertRaises(RevisionError) as cm:
            approve_revision(self.p, rev)
        self.assertIn('محصول دیگر', str(cm.exception))
        from product.ownership import ownership_errors
        oerrs = ownership_errors(self.p, rev.data)
        self.assertTrue(oerrs)


# ── ۸ + ۹: بوت‌استرپ مجدد و اصلاحات دستی ─────────────────────────────

@override_settings(DR_SOURCE_DIR='set-in-setUp')
class RebootstrapTest(TestCase):
    def setUp(self):
        self.d = _shared_dir()
        _rm(self, self.d)
        self.p = _km1()
        from django.test import override_settings as _ov
        with _ov(DR_SOURCE_DIR=str(self.d)):
            bootstrap_product_blueprint(self.p)

    def _boot(self):
        from django.test import override_settings as _ov
        with _ov(DR_SOURCE_DIR=str(self.d)):
            return bootstrap_product_blueprint(self.p)

    def test_s8_growing_archive_stays_clean(self):
        """آرشیو با فایل‌های خارجی بیشتر رشد می‌کند → بوت‌استرپ مجدد
        همچنان فقط دادهٔ خودی."""
        for i in range(3):
            shutil.copy(self.d / 'km6.1900.0x400.0.0.scx',
                        self.d / f'km6.1900.0x400.0.{9 + i}.scx')
        shutil.copy(self.d / 'km5.2000.0x600.0.1.scx',
                    self.d / 'km5.2000.0x600.0.3.R.NEW.scx')
        report, _e = self._boot()
        doc = draft_revision(self.p).data
        files = _doc_files(doc)
        self.assertTrue(all(f.startswith('32.60.200') for f in files))
        self.assertEqual(report['n_parts'], 15)
        self.assertEqual(report['n_joints'], 42)

    def test_s9_manual_edits_carried_foreign_not_transferred(self):
        """۹: جابه‌جایی دستی نمونه + تأیید حفظ می‌شوند؛ قطعهٔ دستیِ
        ارجاع‌دار به فایل خارجی منتقل نمی‌شود (conflict)."""
        doc = draft_revision(self.p).data
        # ویرایش دستی طراح: نمونهٔ اول طبقه را جابه‌جا کن
        shelf = next(q for q in doc['parts']
                     if (q.get('source') or {}).get('file')
                     == '32.60.200.581.0x288.0.7')
        if shelf.get('instances'):
            shelf['instances'][0]['anchor']['pos']['y'] = 999
            shelf['instances'][0]['origin'] = 'manual'
            iid = shelf['instances'][0]['id']
        else:
            shelf['anchor'] = {'kind': 'plane',
                               'pos': {'x': 160, 'y': 999, 'z': 300}}
            shelf['origin'] = 'manual'
            iid = None
        save_revision(self.p, doc, origin='manual')
        base_n = len(draft_revision(self.p).data['parts'])

        # آلودگی شبیه‌سازی: قطعهٔ دستی با فایل خارجی
        doc2 = draft_revision(self.p).data
        foreign = _foreign_part(doc2['parts'][0], 'km6.430.0x293.5.10',
                                'p_km6_manual')
        foreign['origin'] = 'manual'
        doc2['parts'].append(foreign)
        save_revision(self.p, doc2, origin='manual')

        report, _e = self._boot()
        new_doc = draft_revision(self.p).data
        # قطعهٔ خارجی منتقل نشد
        self.assertNotIn('p_km6_manual', {q['id'] for q in new_doc['parts']})
        files = _doc_files(new_doc)
        self.assertNotIn('km6.430.0x293.5.10', files)
        # ویرایش دستی خودی حفظ شد
        new_shelf = next(
            (q for q in new_doc['parts'] if q['id'] == shelf['id']), None)
        self.assertIsNotNone(new_shelf)
        if iid and new_shelf.get('instances'):
            moved = next(i for i in new_shelf['instances']
                         if i['id'] == iid)
            self.assertEqual(moved['anchor']['pos']['y'], 999)
        else:
            self.assertEqual(new_shelf['anchor']['pos']['y'], 999)
        # تعارضِ دادهٔ خارجی گزارش شد
        conflicts = (report.get('merge') or {}).get('conflicts') or []
        self.assertTrue(any('km6' in c.get('reason', '')
                            for c in conflicts), conflicts)


# ── ۱۰: سه محصول مستقل ───────────────────────────────────────────────

@override_settings(DR_SOURCE_DIR='set-in-setUp')
class ThreeProductsTest(TestCase):
    def test_s10_each_product_bootstraps_correctly(self):
        d = _shared_dir()
        _rm(self, d)
        km1, km5, km6 = _km1(), _km5(), _km6()
        from django.test import override_settings as _ov
        with _ov(DR_SOURCE_DIR=str(d)):
            r1, e1 = bootstrap_product_blueprint(km1)
            r5, e5 = bootstrap_product_blueprint(km5)
            r6, e6 = bootstrap_product_blueprint(km6)
        # km1: فقط فایل‌های خودش
        self.assertEqual(e1, [])
        self.assertEqual(r1['n_parts'], 15)
        self.assertEqual((r1['bounds']['w'], r1['bounds']['h'],
                          r1['bounds']['d']), (320.0, 2000.0, 600.0))
        # km5: فقط فایل خودش (رونوشت ۲۰۰۰×۶۰۰ با بارکد km5 — نسخهٔ
        # .2.L.NEW هم مالِ خودش است و یا فیزیکی است یا alt؛ هیچ فایل
        # dayan32/km6 داخل سند نیست)
        self.assertEqual(e5, [])
        d5 = draft_revision(km5).data
        f5 = _doc_files(d5)
        self.assertEqual(len(f5), 1)
        self.assertTrue(f5 <= {'km5.2000.0x600.0.1',
                               'km5.2000.0x600.0.2.L.NEW'}, f5)
        # km6: لاندری کامل — بدنهٔ ۴۳۰×۱۹۰۰×۴۰۰ و ۳۲ اتصال خودش
        self.assertEqual(e6, [])
        self.assertEqual((r6['bounds']['w'], r6['bounds']['h'],
                          r6['bounds']['d']), (430.0, 1900.0, 400.0))
        self.assertEqual(r6['n_joints'], 32)
        d6 = draft_revision(km6).data
        self.assertTrue(all(f.startswith('km6')
                            for f in _doc_files(d6)))
        # هندسهٔ km6 سالم حل می‌شود (و در km1 نیست)
        res6 = solve(d6)
        self.assertTrue(res6['ok'], res6['errors'])


# ── ۱۱: گرهٔ تولید ───────────────────────────────────────────────────

class ProductionGateTest(TestCase):
    """نقشهٔ آلوده: تأیید، انتشار، تولید مستقیم و سفارش همه بسته‌اند."""

    def setUp(self):
        _isolated = tempfile.mkdtemp(prefix='cf-gatedata-')
        self.d = _shared_dir()
        _rm(self, self.d)
        # گره‌های مالکیت/تولید بیرون از setUp هم آرشیو واقعی را می‌بینند
        from django.test import override_settings as _ov
        self._ov = _ov(DATA_DIR=_isolated, DR_SOURCE_DIR=str(self.d))
        self._ov.enable()
        self.addCleanup(shutil.rmtree, _isolated, ignore_errors=True)
        self.addCleanup(self._ov.disable)
        self.p = _km1()
        self.km6 = _km6()          # صاحب واقعی بارکدهای km6 — برای دلیل
        bootstrap_product_blueprint(self.p)
        from geometry.dbtests._helpers import approve_all_blueprint_items
        approve_all_blueprint_items(self.p)
        set_published(self.p, True)
        # قطعهٔ خارجی به نسخهٔ تأییدشدهٔ فعلی تزریق می‌شود (آلودگی)
        doc = copy.deepcopy(approved_revision(self.p).data)
        foreign = _foreign_part(doc['parts'][0], 'km6.1900.0x400.0.0',
                                'p_km6_leak')
        doc['parts'].append(foreign)
        rev, errs = save_revision(self.p, doc, origin='manual')
        self.assertEqual(errs, [])
        self.polluted = rev

    def test_s11_approval_blocked(self):
        with self.assertRaises(RevisionError) as cm:
            approve_revision(self.p, self.polluted)
        self.assertIn('محصول دیگر', str(cm.exception))

    def test_s11_publish_blocked(self):
        # نسخهٔ آلوده تأییدنشده می‌ماند → انتشار روی همان حالت می‌ماند؛
        # برای اثبات گره: آن را دستی approved می‌کنیم (دور زدن UI)
        from geometry.services import get_definition
        defn = get_definition(self.p)
        defn.approved = self.polluted
        defn.save(update_fields=['approved', 'updated_at'])
        with self.assertRaises(RevisionError) as cm:
            set_published(self.p, True)
        self.assertIn('محصول دیگر', str(cm.exception))

    def test_s11_machine_files_blocked(self):
        from geometry.services import get_definition
        defn = get_definition(self.p)
        defn.approved = self.polluted
        defn.save(update_fields=['approved', 'updated_at'])
        _files, _man, errors = machine_files_for(self.p)
        self.assertTrue(errors)
        self.assertIn('محصول دیگر', errors[0]['message'])

    def test_s11_order_files_blocked(self):
        """سفارش با پین روی نسخهٔ آلوده → تولید فایل و دانلود بسته."""
        from product.models import Customer, Order, OrderItem
        from geometry.models import OrderBlueprintPin
        from geometry.order_flow import ensure_order_drill_files
        from product.views import _order_ownership_blocked
        from django.contrib.auth.models import User
        admin = User.objects.filter(is_superuser=True).first() or \
            User.objects.create_superuser('g0', '0@b.c', 'x')
        cust, _ = Customer.objects.get_or_create(name='مشتری گره',
                                                 defaults={'phone': '09'})
        order = Order.objects.create(user=admin, customer=cust,
                                     number=f'P0-{self.p.pk}')
        item = OrderItem.objects.create(order=order, product=self.p,
                                        quantity=1)
        OrderBlueprintPin.objects.create(order_item=item,
                                         revision=self.polluted,
                                         source='order', params={})
        rep = ensure_order_drill_files(item)
        self.assertFalse(rep['ok'])
        self.assertEqual(rep['reason'], 'errors')
        self.assertIn('محصول دیگر', rep['errors'][0]['message'])
        blocked = _order_ownership_blocked(item)
        self.assertIsNotNone(blocked)
        # دانلود فایل سفارش هم بسته است (همکار داخلی ایستگاه)
        from django.test import Client
        from django.contrib.auth.models import Group, User
        from django.urls import reverse
        u = User.objects.create_user('g1', 'g@b.c', 'x', is_staff=True)
        u.groups.add(Group.objects.get_or_create(name='1')[0])
        c = Client()
        c.force_login(u)
        r = c.get(reverse('download_order_dr_file',
                          args=[item.pk, 'x.scx']))
        self.assertEqual(r.status_code, 403)
        self.assertIn('محصول دیگر', r.json()['error'])


# ── ۱۲: مسیرهای قدیمی ───────────────────────────────────────────────

class LegacyPathTest(TestCase):
    def test_s12_legacy_products_still_work(self):
        """dayan32 و laundry تک‌محصولی: رفتار عین قبل از اصلاح."""
        from django.test import override_settings as _ov
        with _ov(DR_SOURCE_DIR=str(FIX / 'dayan32')):
            p = _km1()
            r1, e1 = bootstrap_product_blueprint(p)
        self.assertEqual(e1, [])
        self.assertEqual(r1['n_parts'], 15)
        self.assertEqual(r1['n_joints'], 42)
        self.assertEqual((r1['bounds']['w'], r1['bounds']['h'],
                          r1['bounds']['d']), (320.0, 2000.0, 600.0))
        res = solve(draft_revision(p).data)
        self.assertTrue(res['ok'], res['errors'])

        with _ov(DR_SOURCE_DIR=str(FIX / 'laundry')):
            q = _km6()
            r2, e2 = bootstrap_product_blueprint(q)
        self.assertEqual(e2, [])
        self.assertEqual((r2['bounds']['w'], r2['bounds']['h'],
                          r2['bounds']['d']), (430.0, 1900.0, 400.0))
        res2 = solve(draft_revision(q).data)
        self.assertTrue(res2['ok'], res2['errors'])

    def test_s12b_shared_vs_solo_km1_identical(self):
        """بوت‌استرپ km1 در آرشیو تنها و در آرشیو مشترک — یکسان."""
        from django.test import override_settings as _ov
        p_solo = _km1('own-km1-solo')
        with _ov(DR_SOURCE_DIR=str(FIX / 'dayan32')):
            solo, _ = bootstrap_product_blueprint(p_solo)
        d = _shared_dir()
        _rm(self, d)
        p_shared = _km1('own-km1-shared')
        with _ov(DR_SOURCE_DIR=str(d)):
            shared, _ = bootstrap_product_blueprint(p_shared)
        a = draft_revision(p_solo).data
        b = draft_revision(p_shared).data
        self.assertEqual(len(a['parts']), len(b['parts']))
        self.assertEqual(len(a['joints']), len(b['joints']))
        self.assertEqual(_doc_files(a), _doc_files(b))


# ── مانیفست: حل ابهام با اعلان صریح طراح ────────────────────────────

@override_settings(DR_SOURCE_DIR='set-in-setUp')
class ManifestResolutionTest(TestCase):
    def test_manifest_declares_ownership_of_ambiguous_file(self):
        """فایل مبهم با مانیفست طراح مالک می‌شود → وارد هندسه می‌شود؛
        بدون مانیفست، هرگز (راه حل ابهام برای طراح، نه حدس موتور)."""
        d = _shared_dir()
        _rm(self, d)
        p = _km1()
        # فایل یکی از طبقه‌ها را بی‌بارکد می‌کنیم → مبهم (کاندید ابعادی)
        shelf = ProductBOM.objects.get(product=p,
                                       part__f3='32.60.200.581.0x288.0.7')
        shelf.part.f3 = ''
        shelf.part.save(update_fields=['f3'])
        from django.test import override_settings as _ov
        with _ov(DR_SOURCE_DIR=str(d)):
            bootstrap_product_blueprint(p)
        doc = draft_revision(p).data
        self.assertNotIn('32.60.200.581.0x288.0.7', _doc_files(doc))
        # طراح تعیین تکلیف می‌کند: این فایل مال همین ردیف است
        p.archive_manifest = {'files': {
            '32.60.200.581.0x288.0.7': {
                'part_id': shelf.part_id,
                'note': 'طبقهٔ بازسازی‌شده کارگاهی'}}}
        p.save(update_fields=['archive_manifest'])
        with _ov(DR_SOURCE_DIR=str(d)):
            report, _e = bootstrap_product_blueprint(p)
        doc2 = draft_revision(p).data
        self.assertIn('32.60.200.581.0x288.0.7', _doc_files(doc2))
        s = report['ownership']['summary']
        self.assertGreaterEqual(s['manifest'], 1)
