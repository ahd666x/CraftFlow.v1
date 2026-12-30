# -*- coding: utf-8 -*-
"""تست‌های بوت‌استرپ نمونه‌ها — اصلاح حیاتی ۱ (مأموریت §۴، تست ۷).

سناریوهای اصلی:
- ردیف BOM با quantity بیشتر از فایل‌های آرشیو (طبقهٔ ×۳ با یک فایل):
  نمونه‌های اضافی دیگر گم نمی‌شوند — به‌صورت proposed و loose ساخته
  می‌شوند و گره تولید تا تأیید طراح بسته می‌ماند.
- فایل‌های هم‌بایتِ یک قطعه (جفت آینه‌ای با فایل یکسان) → یک Part با
  دو Instance صریح؛ اتصال‌ها با inst به نمونهٔ مشخص.
- تغییر ارتفاع: نمونهٔ طبقهٔ واقعی با قاعدهٔ خودش می‌جنبد؛ نمونهٔ
  loose دست‌نخورده می‌ماند.
"""

import json
import shutil
import tempfile
from pathlib import Path

from django.test import TestCase, override_settings

from geometry.core.schema import validate_blueprint
from geometry.core.solve import solve
from geometry.services import (approve_blueprint_items,
                               bootstrap_product_blueprint,
                               draft_revision, machine_files_for)
from product.models import ProductBOM

from .test_bootstrap_real import FIX, _product

SHELF_BC = '32.60.200.581.0x288.0.7'   # طبقهٔ ثابت (۶ کانال الیت)


def _tmp_copy(sample, drop=(), copies=()):
    """کپی موقت فیکسچر: حذف فایل‌ها + نسخه‌های هم‌بایت تازه.

    copies = [(منبع, نام‌های تازه)] — فایل منبع با نام‌های تازه کپی
    می‌شود تا جفت هم‌بایت ساخته شود."""
    tmp = Path(tempfile.mkdtemp(prefix='cf-inst-'))
    for f in (FIX / sample).glob('*.scx'):
        if f.name not in drop:
            shutil.copy(f, tmp / f.name)
    for src, names in copies:
        for n in names:
            shutil.copy(FIX / sample / src, tmp / n)
    for f in (FIX / sample).glob('*.CUT'):
        shutil.copy(f, tmp / f.name)
    return tmp


class QtySurplusInstancesTest(TestCase):
    """طبقهٔ ×۳ در BOM با فقط یک فایل دریل → سه نمونهٔ مستقل."""

    def setUp(self):
        self.tmp = _tmp_copy('dayan32')
        with override_settings(DR_SOURCE_DIR=str(self.tmp)):
            p = _product(['melamin.CUT', '3mm.CUT'], 'dayan32')
        # ردیف طبقهٔ .0.5 سه‌تایی می‌شود — فایل فقط یکی است
        ProductBOM.objects.filter(product=p, part__f3=SHELF_BC)\
            .update(quantity=3)
        self.product = p

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _boot(self):
        with override_settings(DR_SOURCE_DIR=str(self.tmp)):
            return bootstrap_product_blueprint(self.product)

    def test_extra_instances_created_not_lost(self):
        """تست ۷: نمونه‌های مازاد ساخته می‌شوند — نه گزارشِ گم‌شده.

        نمونهٔ اول فایل‌پشتیبان با لنگر واقعی است؛ نمونه‌های مازاد به‌صورت
        «پیشنهادی» می‌نشینند — ترجیحاً روی ردیف پایهٔ آزاد وادارها
        (پیشنهاد جای‌گذاری §۶) وگرنه loose کنار بدنه."""
        report, errors = self._boot()
        self.assertEqual(errors, [])
        doc = draft_revision(self.product).data
        _, verr = validate_blueprint(doc)
        self.assertEqual(verr, [])
        part = next(p for p in doc['parts'] if p.get('barcode') == SHELF_BC)
        self.assertIn('instances', part)
        self.assertEqual(len(part['instances']), 3)
        # نمونهٔ اول: فایل‌پشتیبان با لنگر واقعی
        self.assertNotEqual(part['instances'][0]['anchor']['kind'], 'loose')
        placements = []
        for it in part['instances'][1:]:
            self.assertEqual(it.get('status'), 'proposed')
            kind = it['anchor'].get('kind')
            self.assertIn(kind, ('absolute', 'loose'))
            if kind == 'absolute':
                # جای‌گذاری پیشنهادی: جهت‌گیری دارد و روی ردیف آزاد است
                self.assertIn('orient', it)
                placements.append(it['anchor']['pos']['y'])
        self.assertEqual(len(placements), 2, 'هر دو ردیف پایهٔ آزاد مصرف شود')
        # دو ردیف متمایز از ردیف طبقهٔ اصلی
        real_y = part['instances'][0]['anchor'].get('pos', {}).get('y')
        if real_y is not None:
            for y in placements:
                self.assertNotEqual(y, real_y)
        # گزارش بوت‌استرپ شفاف است
        self.assertEqual(len(report['extra_instances']), 1)
        self.assertEqual(report['extra_instances'][0]['count'], 2)
        self.assertTrue(all('inst' in p
                            for p in report['extra_instances'][0]['placements']))
        # سه نمونه در solve مستقل ظاهر می‌شوند
        res = solve(doc)
        self.assertTrue(res['ok'], res['errors'])
        insts = [i for i in res['instances'] if i['part'] == part['id']]
        self.assertEqual(len(insts), 3)

    def test_surplus_instances_gate_production_until_approved(self):
        """نمونهٔ proposed = گرهٔ تأیید و تولید؛ تأیید آیتم بازش می‌کند (§۴)."""
        from geometry.services import approve_revision, RevisionError
        self._boot()
        # تأیید نسخه تا وقتی نمونهٔ proposed هست رد می‌شود
        rev = draft_revision(self.product)
        with self.assertRaises(RevisionError) as ctx:
            approve_revision(self.product, rev)
        self.assertIn('نمونه', str(ctx.exception))
        # طراح نمونه‌ها را تأیید می‌کند
        doc = rev.data
        part = next(p for p in doc['parts'] if p.get('barcode') == SHELF_BC)
        approve_blueprint_items(
            self.product, 'part',
            [f'{part["id"]}@{it["id"]}' for it in part['instances']
             if it.get('status') == 'proposed'])
        doc2 = draft_revision(self.product).data
        part2 = next(p for p in doc2['parts'] if p.get('barcode') == SHELF_BC)
        # وضعیت مؤثر: None = ارث از وضعیت قطعه (barcode دقیق → approved)
        self.assertTrue(all((it.get('status') or part2['status']) == 'approved'
                             for it in part2['instances']))
        # اکنون گرهٔ «نمونه» باز است؛ طراح بقیهٔ آیتم‌های مبهم (وادارهای
        # barcode_family — اصلاح بارکد) را هم تأیید می‌کند
        from geometry.dbtests._helpers import approve_all_blueprint_items
        approve_all_blueprint_items(self.product)
        files, manifest, errors = machine_files_for(self.product)
        self.assertIsNotNone(files)
        self.assertEqual(errors, [])
        # سه نمونه در مانیفست، هر سه با شناسهٔ پایدار مستقل
        self.assertEqual(sum(1 for k in manifest['panels']
                              if k.startswith(part2['id'])), 3)

    def test_height_change_moves_real_instance_not_loose(self):
        """سناریوی §۹ روی نمونه‌ها: طبقهٔ واقعی با پارامتر خودش می‌جنبد؛
        نمونهٔ loose (هنوز جای‌گذاری‌نشده) دست‌نخورده می‌ماند."""
        self._boot()
        doc = draft_revision(self.product).data
        part = next(p for p in doc['parts'] if p.get('barcode') == SHELF_BC)
        # نمونهٔ فایل‌پشتیبان باید لنگر قاعده‌دار (joint) گرفته باشد
        real = part['instances'][0]
        self.assertEqual(real['anchor'].get('kind'), 'joint')
        res1 = solve(doc)
        # پارامتر طبقه را ۱۲۰میلی بالا می‌بریم — نمونهٔ واقعی همراهش
        # می‌جنبد، نمونه‌های loose سر جای خودشان می‌مانند
        key = real['anchor']['joint']['id']
        j = next(j for j in doc['joints'] if j['id'] == key)
        shelf_param = j['coord']['expr']
        self.assertIsInstance(shelf_param, str)      # مثل shelf1_y
        res2 = solve(doc, {shelf_param: 604})
        self.assertTrue(res2['ok'], res2['errors'])
        p1 = {i['id']: i['pos'] for i in res1['instances']
              if i['part'] == part['id']}
        p2 = {i['id']: i['pos'] for i in res2['instances']
              if i['part'] == part['id']}
        self.assertEqual(len(p1), 3)
        self.assertAlmostEqual(p2[real['id']][1], p1[real['id']][1] + 120,
                               delta=0.5)
        for it in part['instances'][1:]:
            self.assertEqual(p1[it['id']], p2[it['id']])


class IdenticalFilesGroupingTest(TestCase):
    """دو فایل هم‌بایتِ یک ردیف BOM → یک Part + دو Instance صریح."""

    def setUp(self):
        # فایل .0.5 حذف و دو نسخهٔ هم‌بایت (.L/.R) جای آن می‌نشیند
        stem = SHELF_BC
        self.tmp = _tmp_copy(
            'dayan32', drop={f'{stem}.scx'},
            copies=[(f'{stem}.scx', [f'{stem}.L.scx', f'{stem}.R.scx'])])
        with override_settings(DR_SOURCE_DIR=str(self.tmp)):
            p = _product(['melamin.CUT', '3mm.CUT'], 'dayan32')
        ProductBOM.objects.filter(product=p, part__f3=SHELF_BC)\
            .update(quantity=2)
        self.product = p

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_identical_files_share_one_spec(self):
        """Part != Instance: دو فایل هم‌بایت = یک spec + دو نمونهٔ مستقل."""
        with override_settings(DR_SOURCE_DIR=str(self.tmp)):
            report, errors = bootstrap_product_blueprint(self.product)
        self.assertEqual(errors, [])
        doc = draft_revision(self.product).data
        _, verr = validate_blueprint(doc)
        self.assertEqual(verr, [])
        # spec واحد برای هر دو فایل
        specs = [p for p in doc['parts'] if p.get('barcode') == SHELF_BC]
        self.assertEqual(len(specs), 1)
        part = specs[0]
        self.assertEqual(len(part.get('instances') or []), 2)
        # هر دو نمونه لنگر واقعی از آرشیو دارند (نه loose)
        for it in part['instances']:
            self.assertNotEqual(it['anchor'].get('kind'), 'loose')
        # اتصال‌های این قطعه به نمونهٔ مشخص اشاره می‌کنند
        rel = [j for j in doc['joints'] if j['a']['part'] == part['id']]
        self.assertTrue(rel)
        self.assertTrue(all(j['a'].get('inst') for j in rel))
        inst_ids = {it['id'] for it in part['instances']}
        self.assertTrue(all(j['a']['inst'] in inst_ids for j in rel))
        # solve: دو نمونهٔ مستقل از یک قطعه
        res = solve(doc)
        self.assertTrue(res['ok'], res['errors'])
        insts = [i for i in res['instances'] if i['part'] == part['id']]
        self.assertEqual(len(insts), 2)
        self.assertEqual(len({i['id'] for i in insts}), 2)
        # گزارش: هیچ نمونهٔ مازادی ساخته نشد (فایل‌ها خودشان دو تا بودند)
        self.assertEqual(report.get('extra_instances'), [])


class EditorRoundTripV2Test(TestCase):
    """سند v2 (با instances[]) از API ویرایشگر بی‌راند‌تریک می‌شود.

    ویرایشگر سند را می‌گیرد، هدفمند تغییر می‌دهد و همان را پس می‌دهد؛
    کلیدهای ناشناخته (instances) باید زنده بمانند و ذخیره/پیش‌نمایش
    بدون خطای اسکیما کار کند."""

    def setUp(self):
        self.tmp = _tmp_copy('dayan32')
        with override_settings(DR_SOURCE_DIR=str(self.tmp)):
            p = _product(['melamin.CUT', '3mm.CUT'], 'dayan32')
        ProductBOM.objects.filter(product=p, part__f3=SHELF_BC)\
            .update(quantity=3)
        with override_settings(DR_SOURCE_DIR=str(self.tmp)):
            bootstrap_product_blueprint(p)
        self.product = p
        from django.contrib.auth.models import User
        self.user = User.objects.create_superuser('rt', 'r@b.c', 'x')

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_get_preview_save_roundtrip(self):
        from django.test import Client
        from django.urls import reverse
        c = Client()
        c.force_login(self.user)
        # GET سند ویرایش
        r = c.get(reverse('product_geometry_edit', args=[self.product.pk]))
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertTrue(body['ok'])
        doc = body['doc']
        part = next(p for p in doc['parts'] if p.get('barcode') == SHELF_BC)
        self.assertEqual(len(part['instances']), 3)
        # پیش‌نمایش همان سند (دور کامل مثل ویرایشگر)
        r = c.post(reverse('product_geometry_edit_preview',
                           args=[self.product.pk]),
                   data=json.dumps({'doc': doc, 'given': {}}),
                   content_type='application/json')
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()['ok'], r.json().get('errors'))
        # ذخیره همان سند با base_revision
        r = c.post(reverse('product_geometry_edit_save',
                           args=[self.product.pk]),
                   data=json.dumps({'doc': doc, 'base_revision':
                                    body['revision']}),
                   content_type='application/json')
        self.assertEqual(r.status_code, 200)
        saved = r.json()
        self.assertTrue(saved['ok'], saved.get('schema_errors'))
        self.assertEqual(saved['schema_errors'], [])
        # نمونه‌ها زنده‌اند
        from geometry.services import draft_revision
        doc2 = draft_revision(self.product).data
        part2 = next(p for p in doc2['parts'] if p.get('barcode') == SHELF_BC)
        self.assertEqual(len(part2['instances']), 3)
