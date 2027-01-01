# -*- coding: utf-8 -*-
"""تست یکپارچه‌سازی فاز ۴ — خروجی ماشین‌کاری و نمایش مشتری از موتور.

سناریوهای مأموریت:
  ۱۳ تولید فایل ماشین‌کاری در ۳ اندازه (وابسته‌ها طبق قاعده، ثابت‌ها عین کارگاه)
  ۱۴ برابری نمایش مشتری با هندسهٔ موتور مرکزی
  ۱۵ تغییرناپذیری فایل آرشیو (sha256 قبل/بعد)
+ بازگشتی: مسیر دایان۳۲/رسپی برای محصولات بی‌نقشه دست‌نخورده.
"""

import hashlib
import io
import json
import re
import zipfile
from pathlib import Path

from django.test import TestCase, override_settings
from django.urls import reverse

from geometry.core.solve import solve
from geometry.core.solve import _SIDE_TOL_MM
from geometry.services import (approve_revision, bootstrap_product_blueprint,
                               draft_revision, machine_files_for,
                               approved_revision, save_revision)
from product.models import Product

FIX = Path(__file__).resolve().parents[2] / 'product' / 'tests' / 'fixtures' / 'drill'


def _product(cut_names, sample, slug):
    from product.cut_import import materialize_cutlists, parse_cutlist
    from product.models import ProductCategory
    cat, _ = ProductCategory.objects.get_or_create(name='هندسه-فاز۴')
    p = Product.objects.create(name=f'فاز۴ {sample}', category=cat, slug=slug)
    cls = []
    for name in cut_names:
        r = parse_cutlist(name, (FIX / sample / name).read_bytes())
        cls.extend(r if isinstance(r, list) else [r])
    materialize_cutlists(p, cls)
    return p


def _fixture_shas(sample):
    return {f.name: hashlib.sha256(f.read_bytes()).hexdigest()
            for f in sorted((FIX / sample).glob('*.scx'))}


def _admin(client):
    from django.contrib.auth.models import User
    u = User.objects.create_superuser('p4_admin', 'p@b.c', 'x')
    client.force_login(u)
    return u


def _machining_lines(text):
    return sorted(re.findall(r'<Machining [^>]+/>', text))


def _side_entry(manifest):
    """ورودی مانیفست وادار چپِ بارکدی — کلید مانیفست id است نه نام (r71)."""
    return next(v for v in manifest['panels'].values()
                if v['role'] == 'panel_v'
                and v['name'].endswith('۲'))


@override_settings(DR_SOURCE_DIR=str(FIX / 'dayan32'))
class MachineFilesTest(TestCase):
    """سناریوهای ۱۳ و ۱۵ — خروجی در ۳ اندازه از نسخهٔ تأییدشده."""

    def setUp(self):
        self.p = _product(['melamin.CUT', '3mm.CUT'], 'dayan32', 'p4-dayan32')
        bootstrap_product_blueprint(self.p)
        # طراح آیتم‌های مبهم بوت‌استرپ را تأیید و نسخه را فعال می‌کند
        # (ویرایشگر r72+؛ گرهٔ §۱۲: تأیید با آیتم مبهم ممکن نیست)
        from geometry.dbtests._helpers import approve_all_blueprint_items
        approve_all_blueprint_items(self.p)
        self.shas_before = _fixture_shas('dayan32')
        self.doc = approved_revision(self.p).data

    def _files_for(self, given=None):
        outcome = machine_files_for(self.p, given)
        self.assertIsNotNone(outcome)
        files, manifest, errors = outcome
        self.assertEqual(errors, [])
        return files, manifest

    def test_default_size_file_set(self):
        files, manifest = self._files_for()
        scx = [n for n in files if n.endswith('.scx')]
        self.assertEqual(len(scx), 15)
        self.assertIn('melamin.CUT', files)
        self.assertIn('3mm.CUT', files)
        self.assertEqual(manifest['family'], 'blueprint')
        self.assertEqual(manifest['fid'], '32.60.200')
        self.assertEqual(len(manifest['connections']), 42)
        self.assertTrue(all(c['status']['ok'] for c in manifest['connections']))
        self.assertTrue(all(re.match(r'^32\.60\.200\.', n) for n in scx))

    def test_joint_side_holes_survive_archive_to_blueprint_mandatory(self):
        """تست اجباری (r84 — ایراد ۳ بازبینی): سوراخ دومِ سر اتصال.

        آرشیو پیچ الیت را «کانال + سر روی یک قطعه + پایه روی قطعهٔ عمود»
        می‌بیند؛ تبدیل به Blueprint باید هر دو سوراخِ سمت کانال را در
        a.holes نگه دارد (پیش از این _ja دور ریخته می‌شد) و مانیفست
        ماشین مثل مسیر قدیمی ۲ سوراخ در part_a نشان دهد. جابه‌جایی سرِ
        پیچ از محور کانال باید اتصال را در solve بشکند."""
        from geometry.core.schema import validate_blueprint
        doc = approved_revision(self.p).data
        bp, errors = validate_blueprint(doc)
        self.assertEqual(errors, [])
        multi = [j for j in bp.joints
                 if (j.a.get('holes') or [j.a.get('hole')])[1:] ]
        # دایان۳۲ اتصال‌های چندسوراخی دارد (کانال + سر) — وگرنه تست
        # چیزی را اثبات نمی‌کند
        self.assertTrue(multi, 'اتصال چندسوراخی در بوت‌استرپ نیست؟')
        for j in multi:
            self.assertIn(j.a['hole'], j.a['holes'])
            self.assertEqual(len(j.a['holes']), 2)
            self.assertEqual(len(j.b['holes']), 1)
        # مانیفست ماشین: part_a همان اتصال‌ها ۲ سوراخ محلی دارند (برابری
        # با plan_to_connections قدیمی)
        files, manifest = self._files_for()
        by_bid = {c['id']: c for c in manifest['connections']}
        solved = solve(doc)
        for j in multi:
            c = next(c for c in solved['joints'] if c['id'] == j.id)
            m = by_bid.get(c['id']) or next(
                m for m in manifest['connections']
                if m['desc'] == c['desc'])
            self.assertEqual(len(m['part_a']['holes']),
                             len(j.a['holes']), m['id'])
            self.assertEqual(len(m['part_b']['holes']), 1)

        # سناریوی کارگاه: طراح سرِ پیچ (سوراخ دوم سر a) را ۳۰میلی از
        # محور کانال جابه‌جا می‌کند → اتصال باید بشکند (پیش از r84 فقط
        # سوراخ اصلی مقایسه می‌شد و جابه‌جایی سر بی‌اثر بود)
        import copy as _copy
        from geometry.core.solve import solve as _solve
        doc2 = _copy.deepcopy(doc)
        n_broken = 0
        for part in doc2['parts']:
            for j in doc2['joints']:
                if j['a']['part'] != part['id']:
                    continue
                extra = [k for k in (j['a'].get('holes') or [])
                         if k != j['a']['hole']]
                for k in extra:
                    h = next((h for h in part['holes'] if h['k'] == k), None)
                    if h is None:
                        continue
                    if isinstance(h['y'], (int, float)):
                        h['y'] = h['y'] + 30
                        n_broken += 1
        self.assertTrue(n_broken)
        res = _solve(doc2)
        # اتصال‌های تأییدشدهٔ شکسته → solve خطا می‌دهد (طراح نمی‌تواند
        # نسخهٔ معیوب را تأیید کند) و خود اتصال هم ok نیست
        self.assertFalse(res['ok'])
        self.assertTrue(any('هم‌راستا' in e['message'] for e in res['errors']))
        bad = [c for c in res['joints'] if not c['ok']]
        self.assertTrue(bad, 'جابه‌جایی سر پیچ اتصال را نشکست؟')
        self.assertTrue(all(c['dist_mm'] > _SIDE_TOL_MM for c in bad))
        # حالت کنترل: بدون جابه‌جایی، همین نقشه سالم است
        res_ok = _solve(doc)
        self.assertTrue(res_ok['ok'])
        self.assertTrue(all(c['ok'] for c in res_ok['joints']))

    def test_scx_structural_validation_mandatory(self):
        """تست اجباری مرحلهٔ ۴: هر فایل SCX تولیدی در هر سه اندازه باید
        XML خوش‌ساختِ قالب کارگاه باشد: قالب Root/Panel مثل فایل آرشیو،
        شناسه/ابعاد منطبق بر مانیفست، Outline چهارنقطه‌ای، تعداد Machining
        = سوراخ‌های نمونه، همهٔ مختصات داخل مستطیل قطعه.
        محدودیت صریح: خود نرم‌افزار ماشین‌کاری در محیط توسعه نیست — این
        تست ساختار قالب را عین فایل کارگاه راستی‌آزمایی می‌کند."""
        import xml.etree.ElementTree as ET
        TOL = 0.01
        for given, fid in ((None, '32.60.200'),
                          ({'H': 2200.0}, '32.60.220'),
                          ({'D': 620.0}, '32.62.200')):
            files, manifest = self._files_for(given)
            self.assertEqual(manifest['fid'], fid)
            scx_names = [n for n in files if n.endswith('.scx')]
            self.assertEqual(len(scx_names), len(manifest['panels']))
            by_file = {v['file']: v for v in manifest['panels'].values()}
            for name in scx_names:
                root = ET.fromstring(files[name].encode('utf-8'))
                self.assertEqual(root.tag, 'Root', name)
                self.assertEqual(root.get('Cad'), 'BuiltInCad', name)
                self.assertEqual(root.get('version'), '2.0', name)
                panels = root.findall('./Project/Panels/Panel')
                self.assertEqual(len(panels), 1, name)
                pn = panels[0]
                entry = by_file[name[:-4]]
                self.assertTrue(name.startswith(fid + '.'), name)
                self.assertEqual(pn.get('ID'), name[:-4])
                self.assertAlmostEqual(float(pn.get('Length')),
                                       entry['length'], delta=TOL)
                self.assertAlmostEqual(float(pn.get('Width')),
                                       entry['width'], delta=TOL)
                self.assertAlmostEqual(float(pn.get('Thickness')),
                                       entry['thickness'], delta=TOL)
                L, Wd = entry['length'], entry['width']
                outline = pn.findall('./Outline/Point')
                self.assertEqual(
                    [(float(o.get('X')), float(o.get('Y'))) for o in outline],
                    [(L, Wd), (0, Wd), (0, 0), (L, 0)], name)
                mach = pn.findall('./Machines/Machining')
                self.assertEqual(len(mach), entry['holes'], name)
                for m in mach:
                    x, y = float(m.get('X')), float(m.get('Y'))
                    self.assertTrue(-TOL <= x <= L + TOL, (name, x, L))
                    self.assertTrue(-TOL <= y <= Wd + TOL, (name, y, Wd))
                    self.assertIn(m.get('Type'), ('1', '2', '4'))
                    self.assertIn(m.get('Face'), ('1', '2', '3', '4', '5', '6'))
            # CUT: هر نمونه یک Shape با همان ابعاد برش
            dims = {(round(v['length'], 1), round(v['width'], 1))
                    for v in manifest['panels'].values()}
            n_shapes = 0
            for name in (n for n in files if n.endswith('.CUT')):
                cut_root = ET.fromstring(files[name].encode('utf-16'))
                # AutoCUT xmlns دارد → Shape فضای‌نامی است
                shapes = cut_root.findall(
                    './/{http://www.King-stone.com}Shape')
                n_shapes += len(shapes)
                for sh in shapes:
                    self.assertIn((float(sh.get('X')), float(sh.get('Y'))),
                                  dims, (name, sh.get('X'), sh.get('Y')))
            self.assertEqual(n_shapes, len(manifest['panels']))

    def test_fixed_holes_identical_across_three_sizes(self):
        """سناریوی ۱۳: سوراخ fixed (سوزن Ø5 وادار) عین فایل کارگاه در هر سه اندازه."""
        files0, m0 = self._files_for()
        files_h, m_h = self._files_for({'H': 2200.0})
        files_d, m_d = self._files_for({'D': 620.0})
        side_e = _side_entry(m0)
        side_eh = _side_entry(m_h)
        side_ed = _side_entry(m_d)
        # یک سوراخ fixed واقعی از سند: سوزن طبقهٔ شناور (هیچ اتصالی ندارد)
        side_doc = next(q for q in self.doc['parts']
                        if q['id'] == side_e['part'])
        fixed = next(h for h in side_doc['holes']
                    if h['rule'] == 'fixed' and h['kind'] == 'drill')
        # نام فایل هر اندازه از مانیفست همان اندازه (ابعاد در نام است)
        f0 = files0[side_e['file'] + '.scx']
        fh = files_h[side_eh['file'] + '.scx']
        fd = files_d[side_ed['file'] + '.scx']
        self.assertIn('2200.0x600.0', side_eh['file'])
        # در اندازهٔ پیش‌فرض نام فایل همان فایل آرشیو است (ابعاد برابر) —
        # خطِ ماشینیِ سوراخ ثابت باید در فایل مبدأ کارگاه هم عیناً باشد
        # فایل مبدأ کارگاه از source قطعه (شماره‌گذاری کارگاه با موتور فرق دارد)
        orig_name = side_doc['source']['file'] + '.scx'
        orig = (FIX / 'dayan32' / orig_name).read_text()
        pat_x = re.escape(f'X="{_fmt(fixed["x"])}"')
        pat_y = re.escape(f'Y="{_fmt(fixed["y"])}"')
        line0 = [ln for ln in _machining_lines(f0)
                 if re.search(pat_x, ln) and re.search(pat_y, ln)]
        self.assertEqual(len(line0), 1)
        self.assertIn(line0[0], _machining_lines(orig))     # عین فایل کارگاه
        for other in (fh, fd):
            self.assertIn(line0[0], _machining_lines(other))
        # فایل آرشیو تغییر نکرده (سناریوی ۱۵)
        self.assertEqual(_fixture_shas('dayan32'), self.shas_before)

    def test_dependent_pilots_move_by_rule(self):
        """پایهٔ وابستهٔ سقف در H=2200 در مختصات محلی وادار ۲۱۹۲ شد (قاعده)."""
        _, m0 = self._files_for()
        _, m_h = self._files_for({'H': 2200.0})
        self.assertEqual(m_h['fid'], '32.60.220')
        side_e = _side_entry(m0)
        top_conn = next(c for c in m0['connections']
                        if c['desc'].startswith('melamin 600.0x288.0 ۲'))
        # وادارِ بارکدی u=y → مختصات محلی پایه = مقدار coord جهانی
        self.assertEqual(top_conn['part_b']['holes'][0]['x'], 1992.0)
        top_conn_h = next(c for c in m_h['connections']
                          if c['id'] == top_conn['id'])
        self.assertEqual(top_conn_h['part_b']['holes'][0]['x'], 2192.0)
        self.assertEqual(top_conn_h['status']['dist_mm'], 0.0)
        # همهٔ ۴۲ اتصال در هر سه اندازه سالم
        for given in ({}, {'H': 2200.0}, {'D': 620.0}):
            _, m = self._files_for(given)
            self.assertTrue(all(c['status']['ok'] for c in m['connections']),
                            [c['id'] for c in m['connections']
                             if not c['status']['ok']])

    def test_broken_size_refuses_files(self):
        """اندازه‌ای که هندسه را می‌شکند: خروجی تولید نمی‌شود — نه بی‌صدا.

        r89: با بازهٔ فروشِ از-نیازِ سند (کمینهٔ پهنا ۳۲۰)، این اندازه در
        مرز تولید با «خارج از بازهٔ قابل ساخت» رد می‌شود — همان گره با
        پیام دقیق‌تر؛ اندازهٔ داخل بازه که هندسه بشکند، همان «بیرون بدنه»."""
        outcome = machine_files_for(self.p, {'W': 100.0})
        files, manifest, errors = outcome
        self.assertIsNone(files)
        self.assertTrue(errors)
        self.assertTrue(any(
            'خارج از بازه' in e['message'] or 'بیرون بدنه' in e['message']
            or 'هم‌راستا' in e['message'] for e in errors), errors)

    def test_broken_draft_does_not_touch_approved_output(self):
        """پیش‌نویس خراب (بدون تأیید) خروجی نسخهٔ تأییدشده را خراب نمی‌کند."""
        import copy
        doc = copy.deepcopy(self.doc)
        j = next(x for x in doc['joints'] if x['status'] == 'approved')
        a_part = next(q for q in doc['parts'] if q['id'] == j['a']['part'])
        hole = next(h for h in a_part['holes'] if h['k'] == j['a']['hole'])
        hole['x'] = float(hole['x']) + 30
        save_revision(self.p, doc, origin='manual')
        files, manifest = self._files_for()
        self.assertEqual(len(manifest['connections']), 42)
        self.assertTrue(all(c['status']['ok'] for c in manifest['connections']))

    def test_zip_endpoint_three_sizes(self):
        _admin(self.client)
        url = reverse('product_drillgen_zip', args=[self.p.pk])
        for qs in ('', '?h=220', '?d=62'):
            r = self.client.get(url + qs)
            self.assertEqual(r.status_code, 200, qs)
            self.assertEqual(r['Content-Type'], 'application/zip')
            with zipfile.ZipFile(io.BytesIO(r.content)) as zf:
                inner = zf.namelist()
                self.assertTrue(any(n.endswith('.scx') for n in inner), qs)
                self.assertIn('connections.json', inner)
                manifest = json.loads(zf.read('connections.json'))
                self.assertEqual(manifest['family'], 'blueprint')

    def test_manifest_endpoint(self):
        _admin(self.client)
        r = self.client.get(reverse('product_drillgen_manifest', args=[self.p.pk]))
        self.assertEqual(r.status_code, 200)
        data = r.json()
        self.assertTrue(data['ok'])
        self.assertEqual(data['manifest']['family'], 'blueprint')
        self.assertEqual(len(data['manifest']['connections']), 42)

    def test_duplicate_instances_no_collision_mandatory(self):
        """تست اجباری مرحلهٔ ۴: شناسهٔ نمونه‌های تکراری نباید تداخل کند.

        سناریوی ممیزی ۶: قطعهٔ qty=2 → دو نمونه با نام همسان؛ مانیفستِ
        کلید-به-نام یک ورودی را با ورودی دیگر بازنویسی می‌کرد (اتلاف داده).
        اکنون: نام‌های نمایشی یکتا + کلید مانیفست = شناسهٔ پایدار نمونه."""
        import copy
        from geometry.dbtests._helpers import approve_all_blueprint_items
        from geometry.services import (approved_revision, approve_revision,
                                        draft_revision, save_revision,
                                        machine_files_for)
        doc = copy.deepcopy(approved_revision(self.p).data)
        doc['parts'].append({
            'id': 'p_guide_pair', 'name': 'راهنمای کشو', 'role': 'part',
            'qty': 2, 'size': {'L': 100, 'Wd': 100, 'T': 16},
            'anchor': {'kind': 'plane',
                       'pos': {'x': 'W/2', 'y': '1500 + i*300'}},
            'orient': {'u': [1, 0, 0], 'v': [0, 1, 0], 'n6': [0, 0, 1]},
            'source': {'kind': 'bom'}, 'status': 'approved',
        })
        save_revision(self.p, doc, origin='manual')
        # r87: بازهٔ مرزی دادهٔ واقعی → اوررایدِ دارای دلیل
        approve_revision(self.p, draft_revision(self.p),
                         override_reason='بازهٔ کارگاهی پذیرفته شد')
        approve_all_blueprint_items(self.p)
        files, manifest, errors = machine_files_for(self.p)
        self.assertEqual(errors, [])
        pair = [v for v in manifest['panels'].values()
                if v['name'].startswith('راهنمای کشو')]
        self.assertEqual(len(pair), 2, manifest['panels'].keys())
        # نام‌های نمایشی یکتا و کلیدها (id) متمایز
        names = [v['name'] for v in pair]
        self.assertEqual(len(set(names)), 2)
        self.assertEqual(len({v['id'] for v in pair}), 2)
        # فایل‌های scx جدا برای هر نمونه + ورودی‌های CUT هر دو
        self.assertEqual(len({v['file'] for v in pair}), 2)
        for v in pair:
            self.assertIn(v['file'] + '.scx', files)
        cut = files['melamin.CUT']
        self.assertEqual(cut.count('راهنمای کشو'), 2)

    def test_legacy_dayan32_path_untouched(self):
        """محصول drill_family بدون نقشه: همان zip دایان۳۲ r53."""
        p2 = _product(['melamin.CUT', '3mm.CUT'], 'dayan32', 'p4-legacy')
        p2.drill_family = 'dayan32'
        p2.length, p2.width, p2.height = 32, 60, 200
        p2.save()
        _admin(self.client)
        r = self.client.get(reverse('product_drillgen_zip', args=[p2.pk]))
        self.assertEqual(r.status_code, 200)
        with zipfile.ZipFile(io.BytesIO(r.content)) as zf:
            self.assertTrue(any(n.endswith('.scx') for n in zf.namelist()))
        r = self.client.get(reverse('product_drillgen_manifest', args=[p2.pk]))
        self.assertEqual(r.json()['manifest']['family'], 'dayan32')

    def test_proposed_hole_blocks_machine_output_mandatory(self):
        """تست اجباری (r83 — ایراد ۲ بازبینی): سوراخ proposed از گره خارج نیست.

        سوراخ تازهٔ ویرایشگر به‌طور پیش‌فرض proposed است؛ (۱) تأیید بازنگری
        بدون اورراید رد می‌شود؛ (۲) خروجی ماشینِ نسخهٔ فعالِ دارای سوراخ
        مبهم (تأییدشده با اوررایدِ دارای دلیل) بسته می‌ماند؛ (۳) تأیید
        صریح همان سوراخ («part_id/k») گره را باز می‌کند. پیش از این فقط
        قطعه/اتصال کنترل می‌شد و سوراخ مبهم به خروجی راه می‌یافت."""
        import copy
        from geometry.services import (RevisionError, approve_blueprint_items,
                                       approve_revision, draft_revision,
                                       save_revision, unapproved_items)
        doc = copy.deepcopy(approved_revision(self.p).data)
        part = doc['parts'][0]
        part['holes'].append({
            'k': 'h_new_1', 'kind': 'drill', 'face': '6', 'rule': 'fixed',
            'x': 50, 'y': 50, 'dia': 8, 'depth': 12, 'origin': 'manual',
            'status': 'proposed',
        })
        save_revision(self.p, doc, origin='manual')
        # (۱) گرهٔ تأیید: بدون اورراید رد می‌شود و نسخهٔ فعال عوض نمی‌شود
        with self.assertRaises(RevisionError) as ctx:
            approve_revision(self.p, draft_revision(self.p))
        self.assertIn('سوراخ', str(ctx.exception))
        self.assertNotIn(
            'h_new_1',
            (approved_revision(self.p).data['parts'][0]['holes'][-1]
             .get('k') or ''))
        # نسخهٔ فعال سالم است → خروجی ماشین همچنان کار می‌کند (اثر پیش‌نویس
        # مبهم بر تولید صفر است)
        self._files_for()
        # (۲) اوررایدِ دارای دلیل نسخه را فعال می‌کند اما گرهٔ تولید مستقل
        # است (r68): سوراخ مبهم → بدون فایل
        approve_revision(self.p, draft_revision(self.p),
                         override_reason='تأیید موقت با سوراخ در بازبینی')
        errors, (parts, joints, holes) = unapproved_items(
            approved_revision(self.p))
        self.assertEqual((len(parts), len(joints)), (0, 0))
        self.assertEqual(len(holes), 1)
        self.assertEqual(holes[0][0], f"{part['id']}/h_new_1")
        self.assertIn('h_new_1', holes[0][1])
        self.assertIn('parts[%s].holes[h_new_1]' % part['id'],
                      [e['where'] for e in errors])
        outcome = machine_files_for(self.p)
        self.assertIsNone(outcome[0])
        self.assertTrue(outcome[2])
        # (۳) تأیید صریح همان سوراخ گره را باز می‌کند
        rev, n = approve_blueprint_items(
            self.p, 'hole', [f"{part['id']}/h_new_1"])
        self.assertEqual(n, 1)
        approve_revision(self.p, rev,
                         override_reason='بازهٔ کارگاهی پذیرفته شد')
        errors2, lists2 = unapproved_items(approved_revision(self.p))
        self.assertEqual((errors2, lists2), ([], ([], [], [])))
        files, manifest = self._files_for()
        self.assertIn('melamin.CUT', files)

    def test_approve_item_endpoint_accepts_hole_kind(self):
        """API تأیید آیتم با kind=hole و شناسهٔ «part_id/k» (r83)."""
        import copy
        from geometry.services import approve_revision, draft_revision, \
            save_revision
        doc = copy.deepcopy(approved_revision(self.p).data)
        part = doc['parts'][0]
        part['holes'].append({
            'k': 'h_door_pin', 'kind': 'drill', 'face': '6', 'rule': 'fixed',
            'x': 60, 'y': 60, 'dia': 5, 'depth': 10, 'origin': 'manual',
            'status': 'proposed',
        })
        save_revision(self.p, doc, origin='manual')
        _admin(self.client)
        # تأیید بازنگری با اورراید تا نسخهٔ فعالِ دارای سوراخ مبهم ساخته
        # شود؛ گرهٔ تولید باید بسته بماند
        approve_revision(self.p, draft_revision(self.p),
                         override_reason='برای تست API سوراخ')
        self.assertIsNone(machine_files_for(self.p)[0])
        r = self.client.post(
            reverse('product_geometry_approve_item', args=[self.p.pk]),
            data=json.dumps({'kind': 'hole',
                             'ids': [f"{part['id']}/h_door_pin"]}),
            content_type='application/json')
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertTrue(body['ok'])
        self.assertEqual(body['approved'], 1)
        # بازنگری item_ok پیش‌نویس است؛ فهرست بازگشتی (از همان پیش‌نویس)
        # باید دیگر سوراخ مبهمی نداشته باشد.
        self.assertEqual(body['unapproved_holes'], [])
        # تأیید پیش‌نویس → گره تولید باز می‌شود
        # (نمونهٔ تازه: ویو با نمونهٔ خودش پیش‌نویس را عوض کرده)
        p_fresh = Product.objects.get(pk=self.p.pk)
        approve_revision(p_fresh, draft_revision(p_fresh),
                         override_reason='بازهٔ کارگاهی پذیرفته شد')
        outcome = machine_files_for(Product.objects.get(pk=self.p.pk))
        self.assertIsNotNone(outcome)
        files, manifest, errors = outcome
        self.assertEqual(errors, [])
        self.assertIn('melamin.CUT', files)
        # kind نامعتبر → 400
        r2 = self.client.post(
            reverse('product_geometry_approve_item', args=[self.p.pk]),
            data=json.dumps({'kind': 'bogus', 'ids': ['x']}),
            content_type='application/json')
        self.assertEqual(r2.status_code, 400)


@override_settings(DR_SOURCE_DIR=str(FIX / 'dayan32'))
class CustomerViewParityTest(TestCase):
    """سناریوی ۱۴ — نمایش مشتری = خروجی solve؛ هیچ نسخهٔ موازی."""

    def setUp(self):
        self.p = _product(['melamin.CUT', '3mm.CUT'], 'dayan32', 'p4-cust')
        self.p.model3d_enabled = True
        self.p.base_price = 1_000_000
        self.p.length, self.p.width, self.p.height = 32, 60, 200
        self.p.save()
        bootstrap_product_blueprint(self.p)
        # جریان واقعی طراح: تأیید همهٔ آیتم‌ها سپس فعال‌سازی نسخه (§۱۲)
        # و انتشار صریح (r83: فروشگاه فقط نسخهٔ پین‌شده را می‌خواند)
        from geometry.dbtests._helpers import approve_all_blueprint_items
        from geometry.services import set_published
        approve_all_blueprint_items(self.p)
        set_published(self.p, True)

    def _get(self, qs=''):
        return self.client.get(
            reverse('product_model3d_json', args=[self.p.slug]) + qs)

    def test_payload_parity_with_engine(self):
        r = self._get()
        self.assertEqual(r.status_code, 200)
        data = r.json()
        self.assertEqual(data['source'], 'blueprint')
        self.assertEqual(data['mode'], 'recipe')          # model3d.js بی‌تغییر
        solved = solve(approved_revision(self.p).data)
        self.assertEqual(len(data['parts']), len(solved['instances']))
        by_name = {i['name']: i for i in solved['instances']}
        for part in data['parts']:
            ref = by_name[part['name']]
            self.assertEqual(part['pos'], [round(v, 2) for v in ref['pos']])
            self.assertEqual(part['size'], [round(v, 2) for v in ref['size']])
            self.assertEqual(part['rot'], [0, 0, 0])
        self.assertEqual(data['bounds']['h'], 2000.0)
        # §۷ مأموریت — هندسهٔ سوراخ‌ها به مشتری می‌رسد: مختصات محلی مبناست
        # (تبدیل به جهان با axes/lwd روی کلاینت)؛ اما هیچ دادهٔ داخلی
        # کارگاه (وضعیت/منشأ/BOM/شناسهٔ اتصال) همراهش نمی‌آید.
        flat = json.dumps(data)
        self.assertIn('"holes"', flat)
        for part in data['parts']:
            self.assertIn('holes', part)
            for h in part['holes']:
                self.assertTrue(
                    {'k', 'kind', 'face', 'x', 'y', 'dia',
                     'depth', 'through'} <= set(h), h)
                self.assertNotIn('status', h)
                self.assertNotIn('origin', h)
                self.assertNotIn('ref', h)
        # اسلایدرها: پارامترها با کمینه/بیشینهٔ عددی
        defs = {d['key']: d for d in data['param_defs']}
        self.assertIn('H', defs)
        # r89: بازهٔ فروش از نیازهای خود سند می‌آید (نه ۱۰۰..۸۰۰0 هاردکد)؛
        # برای اسلایدر عددی است و بازه معتبر دارد
        self.assertIsInstance(defs['H']['min'], (int, float))
        self.assertIsInstance(defs['H']['max'], (int, float))
        self.assertLess(defs['H']['min'], defs['H']['max'])
        self.assertLessEqual(defs['H']['min'], 2000.0)   # کمینه زیر ارتفاع فعلی
        self.assertGreater(defs['H']['max'], 2000.0)    # بیشینه بالای فعلی
        self.assertEqual(defs['H']['value'], 2000.0)
        self.assertIsNotNone(data['price'])

    def test_payload_instance_identity_fields(self):
        """الزام §۵ مأموریت: هر نمونه شناسهٔ پایدار (iid)، قطعه، شاخص،
        ابعاد واقعی و بردارهای جهت‌گیری دارد — نام فقط عنوان نمایشی است."""
        r = self._get()
        self.assertEqual(r.status_code, 200)
        data = r.json()
        solved = solve(approved_revision(self.p).data)
        by_iid = {i['id']: i for i in solved['instances']}
        self.assertEqual(len(data['parts']), len(solved['instances']))
        for part in data['parts']:
            ref = by_iid[part['iid']]
            self.assertEqual(part['part'], ref['part'])
            self.assertEqual(part['i'], ref['i'])
            self.assertEqual(part['n'], ref['n'])
            self.assertEqual(part['lwd'], [ref['L'], ref['Wd'], ref['T']])
            self.assertEqual(part['axes']['u'], ref['u_hat'])
            self.assertEqual(part['axes']['v'], ref['v_hat'])
            self.assertEqual(part['axes']['n6'], ref['n6'])
            self.assertEqual(part['pos'], [round(v, 2) for v in ref['pos']])
            self.assertEqual(part['size'], [round(v, 2) for v in ref['size']])
            self.assertIn('bom', part)      # شناسهٔ BOM حتی اگر None باشد
            self.assertIn('mat', part)
        # نمونه‌های چندتایی iid مستقل دارند (r71 — نه بازنویسی با نام)
        iids = [p['iid'] for p in data['parts']]
        self.assertEqual(len(iids), len(set(iids)))
        # دو نمونهٔ هم‌نام (کشوهای دو) مستقل می‌مانند
        from collections import Counter
        names = Counter(p['name'] for p in data['parts'])
        self.assertTrue(all(c == 1 for c in names.values()))

    def test_param_change_drives_same_engine(self):
        """تغییر پارامتر در فروشگاه همان solve را اجرا می‌کند (سناریوی ۱۴)."""
        r = self._get('?H=2200')
        self.assertEqual(r.status_code, 200)
        data = r.json()
        self.assertEqual(data['bounds']['h'], 2200.0)
        solved = solve(approved_revision(self.p).data, {'H': 2200})
        self.assertEqual(len(data['parts']), len(solved['instances']))
        by_name = {i['name']: i for i in solved['instances']}
        for part in data['parts']:
            self.assertEqual(part['pos'], by_name[part['name']]['pos'])
        top = next(p for p in data['parts'] if p['kind'] == 'top')
        self.assertEqual(top['pos'][1], 2192.0)

    def test_blueprint_wins_over_recipe(self):
        """محصولِ هم رسپی‌دار هم نقشه‌دار: نقشه ملاک است — نه دو حقیقت."""
        self.p.model3d_recipe = {
            'params': [{'key': 'w', 'label': 'پهنا', 'expr': 500,
                        'min': 100, 'max': 900, 'step': 10, 'default': 500,
                        'unit': ''}],
            'parts': [{'name': 'جعبهٔ رسپی', 'kind': 'box_top', 'count': '1',
                       'size': ['w', 20, 200], 'pos': [0, 100, 0],
                       'rot': [0, 0, 0]}],
        }
        self.p.save(update_fields=['model3d_recipe'])
        r = self._get()
        self.assertEqual(r.json()['source'], 'blueprint')

    def test_payload_carries_material_texture(self):
        """§۱۱ مأموریت — متریال و بافت سطح در نمای مشتری موتور هندسی:
        هر قطعه «mat» = نام متریال می‌برد و «tex» نگاشتی با همان کلید
        است (قرارداد model3d.js: data.tex[mat])؛ متریال بی‌عکس = None
        یعنی بافت پیش‌فرض چوب — همان مسیر قدیم، این‌بار از نقشه."""
        import shutil
        import tempfile

        from django.core.files.uploadedfile import SimpleUploadedFile

        from product.models import Material
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        with override_settings(MEDIA_ROOT=tmp):
            mats = list(Material.objects.order_by('pk'))
            self.assertGreaterEqual(len(mats), 2,
                                    'دایان۳۲ باید دو متریال داشته باشد')
            with_tex, plain = mats[0], mats[1]
            with_tex.texture = SimpleUploadedFile(
                'walnut.jpg', b'\xff\xd8\xff\xe0' + b'\x00' * 64,
                content_type='image/jpeg')
            with_tex.save(update_fields=['texture'])
            r = self._get()
        self.assertEqual(r.status_code, 200)
        data = r.json()
        mats_used = {p['mat'] for p in data['parts'] if p['mat']}
        self.assertIn(with_tex.name, mats_used)
        self.assertIn(plain.name, mats_used)
        for m in mats_used:
            self.assertIn(m, data['tex'], f'متریال {m} در tex نیست')
        # آدرس عکسِ واقعیِ آپلودشده — نه مقدار جعلی
        self.assertEqual(data['tex'][with_tex.name],
                         with_tex.texture.url)
        self.assertIsNone(data['tex'][plain.name])   # بی‌عکس = چوب

    def test_model3d_recipe_mode_copies_mat(self):
        """رفع شکاف رندر: modelFromRecipe باید mat را به باکس‌ها کپی کند
        (مثل modelFromBoxes) وگرنه data.tex هرگز در فروشگاه نقشه دیده
        نمی‌شود و همه‌چیز با چوب پیش‌فرض رندر می‌شود."""
        js = Path('static/model3d/model3d.js').read_text(encoding='utf-8')
        start = js.index('function modelFromRecipe')
        body = js[start:js.index('function', start + 10)]
        self.assertIn('mat: p.mat', body)
        # متریال‌ساز هم باید mat قطعه را بخواند (قرارداد tex)
        self.assertIn('materialFor(b.role, b.mat)', js)

    def test_model3d_disabled_404(self):
        """غیرفعال = خطای ساختاریافتهٔ not_published (مأموریت §۴) —
        پاسخ ۴۰۴ مبهم جای خود را به کد خطای قابل‌تفکیک داده است."""
        self.p.model3d_enabled = False
        self.p.save(update_fields=['model3d_enabled'])
        r = self._get()
        self.assertEqual(r.status_code, 403)
        data = r.json()
        self.assertFalse(data['ok'])
        self.assertEqual(data['error']['code'], 'not_published')

    def test_draft_only_never_falls_back_to_legacy(self):
        """سناریوی ۲ مأموریت: محصولِ موتورِ فقط-پیش‌نویس با وجود رسپی قدیمی
        هرگز به رسپی برنمی‌گردد — خطای ساختاریافتهٔ no_approved_revision.

        P0 (§۱۵): جزئیات ساختاریافته (revision/errors) فقط برای مدیر؛
        مشتری عمومی همان پیام کاربرپسند را می‌گیرد — این‌جا هر دو
        مخاطب بررسی می‌شوند."""
        # این محصول رسپی قدیمی هم دارد؛ باز هم fallback ممنوع است
        self.p.model3d_recipe = {
            'params': [{'key': 'w', 'label': 'پهنا', 'expr': 500,
                        'min': 100, 'max': 900, 'step': 10, 'default': 500,
                        'unit': ''}],
            'parts': [{'name': 'جعبهٔ رسپی قدیمی', 'kind': 'box_top',
                       'count': '1', 'size': ['w', 20, 200],
                       'pos': [0, 100, 0], 'rot': [0, 0, 0]}],
        }
        # نسخهٔ تأییدشدهٔ فعال و انتشار را بردار — فقط پیش‌نویس می‌ماند
        # (r83: pin هم باید نباشد، وگرنه فروشگاه همان منتشرشده را می‌خواند)
        defn = self.p.geometry_def
        defn.approved = None
        defn.published = None
        defn.status = 'draft'
        defn.save(update_fields=['approved', 'published', 'status',
                                 'updated_at'])
        # مشتری عمومی: پیام کاربرپسند بدون جزئیات داخلی
        r = self._get()
        self.assertEqual(r.status_code, 409)
        data = r.json()
        self.assertFalse(data['ok'])
        self.assertEqual(data['error']['code'], 'not_published')
        self.assertNotIn('revision', data)
        self.assertNotIn('errors', data)
        self.assertNotIn('parts', data)
        self.assertNotIn('source', data)
        # مدیر: همان خطا با جزئیات ساختاریافتهٔ نسخه
        from django.contrib.auth import get_user_model
        get_user_model().objects.create_superuser('p4admin',
                                                  password='x1')
        self.client.login(username='p4admin', password='x1')
        r = self._get()
        self.assertEqual(r.status_code, 409)
        data = r.json()
        self.assertFalse(data['ok'])
        self.assertEqual(data['error']['code'], 'not_published')
        self.assertIsNone(data['revision']['approved'])
        self.assertIsNotNone(data['revision']['draft'])
        # پاسخ هندسهٔ موازی نمی‌دهد (نه parts و نه source قدیمی)
        self.assertNotIn('parts', data)
        self.assertNotIn('source', data)

    def test_bad_params_structured_error(self):
        """پارامتر ورودی نامعتبر → کد bad_params با خطاهای solve (§۴).

        P0 (§۱۵): جزئیات where فقط برای مدیر؛ مشتری پیام دوستانه می‌گیرد."""
        r = self._get('?H=abc')
        self.assertEqual(r.status_code, 422)
        data = r.json()
        self.assertFalse(data['ok'])
        self.assertEqual(data['error']['code'], 'bad_params')
        self.assertNotIn('errors', data)
        from django.contrib.auth import get_user_model
        get_user_model().objects.create_superuser('p4admin2',
                                                  password='x1')
        self.client.login(username='p4admin2', password='x1')
        r = self._get('?H=abc')
        self.assertEqual(r.status_code, 422)
        data = r.json()
        self.assertFalse(data['ok'])
        self.assertEqual(data['error']['code'], 'bad_params')
        self.assertTrue(any('H' in str(e.get('where', ''))
                            for e in data['errors']))

    def test_recipe_product_unaffected(self):
        """محصول فقط-رسپی (بدون نقشه): پیلود رسپی قدیمی — بازگشتی."""
        p2 = Product.objects.create(
            name='رسپی قدیمی', category_id=self.p.category_id,
            slug='p4-recipe-only', model3d_enabled=True)
        p2.model3d_recipe = {
            'params': [{'key': 'w', 'label': 'پهنا', 'expr': 500,
                        'min': 100, 'max': 900, 'step': 10, 'default': 500,
                        'unit': ''}],
            'parts': [{'name': 'جعبه', 'kind': 'box_top', 'count': '1',
                       'size': ['w', 20, 200], 'pos': [0, 100, 0],
                       'rot': [0, 0, 0]}],
        }
        p2.save()
        r = self.client.get(reverse('product_model3d_json', args=[p2.slug]))
        self.assertEqual(r.status_code, 200)
        data = r.json()
        self.assertEqual(data['mode'], 'recipe')
        self.assertNotEqual(data.get('source'), 'blueprint')


class StorefrontWidgetTest(TestCase):
    """مأموریت §۳ — شرط نمایش ویجت از وضعیت موتور هندسی می‌آید (برچسب
    واحد model3d_state)، نه «رسپی یا خانواده یا BOM».

    سناریوهای ۲ و ۵ مأموریت: محصول نقشهٔ تأییدشده بدون رسپی/BOM نمایش
    می‌یابد؛ محصول فقط-پیش‌نویس نه (و نه fallback به رسپی قدیمی)."""

    @override_settings(DR_SOURCE_DIR=str(FIX / 'dayan32'))
    def _geometry_product(self, approve):
        p = _product(['melamin.CUT', '3mm.CUT'], 'dayan32', 'p4-widget')
        p.model3d_enabled = True
        p.save()
        bootstrap_product_blueprint(p)
        if approve:
            # جریان طراح (§۱۲): تأیید آیتم‌های مبهم، فعال‌سازی و انتشار
            from geometry.dbtests._helpers import approve_all_blueprint_items
            from geometry.services import set_published
            approve_all_blueprint_items(p)
            set_published(p, True)
            # برای «بدون BOM»، ردیف‌های BOM حذف می‌شوند — نقشه مستقل است
            p.bom.all().delete()
        return p

    def _page(self, slug):
        return self.client.get(
            reverse('storefront:product_detail', args=[slug]))

    def test_approved_without_bom_or_recipe_renders(self):
        """سناریوی ۵: نقشهٔ تأییدشده + بدون BOM/رسپی → ویجت هست."""
        p = self._geometry_product(approve=True)
        self.assertFalse(p.bom.exists())
        self.assertFalse(p.model3d_recipe)
        self.assertFalse(p.model3d_family)
        html = self._page(p.slug).content.decode('utf-8')
        self.assertIn('class="m3d"', html)
        self.assertIn('model3d.js', html)

    def test_draft_only_widget_hidden(self):
        """سناریوی ۲: فقط پیش‌نویس → ویجت رندر نمی‌شود (بدون fallback)."""
        p = self._geometry_product(approve=False)
        html = self._page(p.slug).content.decode('utf-8')
        self.assertNotIn('class="m3d"', html)

    def test_unpublished_approved_widget_hidden(self):
        """تأییدشده اما منتشرنشده → ویجت رندر نمی‌شود (وضعیت متمایز)."""
        p = self._geometry_product(approve=True)
        p.model3d_enabled = False
        p.save(update_fields=['model3d_enabled'])
        html = self._page(p.slug).content.decode('utf-8')
        self.assertNotIn('class="m3d"', html)

    def test_legacy_recipe_product_widget_renders(self):
        """محصول قدیمی بدون نقشه: مسیر سازگاری قبلی سالم است."""
        from product.models import ProductCategory
        cat = ProductCategory.objects.create(name='ویجت-قدیمی')
        p = Product.objects.create(
            name='قدیمی', category=cat, slug='p4-widget-legacy',
            model3d_enabled=True)
        p.model3d_recipe = {
            'params': [{'key': 'w', 'label': 'پهنا', 'expr': 500,
                        'min': 100, 'max': 900, 'step': 10, 'default': 500,
                        'unit': ''}],
            'parts': [{'name': 'جعبه', 'kind': 'box_top', 'count': '1',
                       'size': ['w', 20, 200], 'pos': [0, 100, 0],
                       'rot': [0, 0, 0]}],
        }
        p.save()
        html = self._page(p.slug).content.decode('utf-8')
        self.assertIn('class="m3d"', html)


def _fmt(v):
    v = round(float(v), 2)
    if v == int(v):
        return str(int(v))
    return ('%.2f' % v).rstrip('0').rstrip('.')


if __name__ == '__main__':
    import unittest
    unittest.main()
