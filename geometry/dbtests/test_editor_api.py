# -*- coding: utf-8 -*-
"""تست API ویرایشگر هندسی (مرحلهٔ دوم ممیزی — r72).

سناریوهای ممیزی:
  - GET سند ویرایش: مبنای پیش‌نویس/تأییدشده + فهرست آیتم‌های مبهم
  - پیش‌نمایش solve بدون ذخیره (هیچ رکوردی ساخته نمی‌شود)
  - ذخیره = بازنگری تازه (پیش‌نویس)؛ نسخهٔ تأییدشده هرگز تغییر نمی‌کند
  - ویرایشگر قدیمی drill_connections منبع ذخیرهٔ نقشه نیست
  - تأیید آیتم‌به‌آیتم با شناسهٔ پایدار → بازنگری origin=item_ok
  - بعد از تأیید همهٔ آیتم‌ها + تأیید بازنگری، گرهٔ تولید (r68) باز می‌شود
"""

import copy
import json

from django.test import TestCase
from django.urls import reverse

from geometry.services import (RevisionError, approved_revision,
                               draft_revision, machine_files_for,
                               save_revision)
from geometry.tests._fixtures import cabinet
from product.models import Product, ProductCategory


def _product(name='ویرایشگر'):
    cat, _ = ProductCategory.objects.get_or_create(name='دستهٔ هندسه')
    return Product.objects.create(name=name, category=cat,
                                  slug=f'geo-edit-{name}')


def _admin(client):
    from django.contrib.auth.models import User
    client.force_login(User.objects.create_superuser('ed_admin', 'e@b.c', 'x'))


def _get_doc(r):
    return json.loads(r.content.decode('utf-8'))


def _fresh(product):
    """نمونهٔ تازهٔ محصول — رابطهٔ geometry_def کش‌شدهٔ نمونهٔ قبلی کهنه است."""
    return Product.objects.get(pk=product.pk)


class EditorGetTest(TestCase):
    """GET سند ویرایش — درِ ورود ویرایشگر."""

    def setUp(self):
        self.p = _product()
        save_revision(self.p, cabinet(), 'bootstrap')
        from geometry.services import (approve_revision, clear_draft,
                                       draft_revision)
        # تأیید با اورراید: آیتم‌های مبهم فیکسچر عمداً می‌مانند تا فهرست
        # آن‌ها در ویرایشگر دیده شود (تأیید آیتم، جریان جداگانهٔ UI است)
        approve_revision(self.p, draft_revision(self.p),
                         override_reason='تست: آیتم‌های مبهم عمدی‌اند')
        clear_draft(self.p)   # حالت «فقط نسخهٔ تأییدشده، بدون پیش‌نویس»
        _admin(self.client)
        self.url = reverse('product_geometry_edit', args=[self.p.pk])

    def test_document_and_unapproved_lists(self):
        r = self.client.get(self.url)
        self.assertEqual(r.status_code, 200)
        data = _get_doc(r)
        self.assertTrue(data['ok'])
        self.assertEqual(data['shown'], 'approved')   # پیش‌نویسی نیست
        self.assertEqual(data['revision'], 1)
        doc = data['doc']
        self.assertEqual(len(doc['parts']), 8)
        self.assertEqual(len(doc['joints']), 4)
        # آیتم‌های مبهم فیکسچر: قطعه‌های بی‌وضعیت (پیش‌فرض proposed) —
        # تأیید بازنگری وضعیت آیتم‌ها را عوض نمی‌کند (تأیید آیتم جدا است)
        self.assertIn('p_shelf2', [pid for pid, _ in data['unapproved_parts']])
        self.assertIn('p_door', [pid for pid, _ in data['unapproved_parts']])
        self.assertEqual(data['unapproved_joints'], [])   # اتصال‌ها تأییدشده‌اند
        self.assertEqual(data['schema_errors'], [])

    def test_draft_wins_over_approved(self):
        doc = copy.deepcopy(cabinet())
        doc['params'][1]['expr'] = 2100
        save_revision(_fresh(self.p), doc, 'edit')
        r = self.client.get(self.url)
        data = _get_doc(r)
        self.assertEqual(data['shown'], 'draft')
        self.assertEqual(data['revision'], 2)
        # سند پیش‌نویس ملاک ویرایش است، نه نسخهٔ تأییدشده
        self.assertEqual(data['doc']['params'][1]['expr'], 2100)

    def test_requires_login(self):
        from django.contrib.auth.models import User
        User.objects.filter(username='ed_admin').delete()
        self.client.logout()
        self.assertEqual(self.client.get(self.url).status_code, 302)

    def test_404_without_blueprint(self):
        p2 = _product('بی‌نقشه')
        r = self.client.get(reverse('product_geometry_edit', args=[p2.pk]))
        self.assertEqual(r.status_code, 404)


def unapproved_items_of(product):
    from geometry.services import approved_revision, draft_revision, \
        unapproved_items
    rev = draft_revision(product) or approved_revision(product)
    _errors, (parts, _joints, _holes) = unapproved_items(rev)
    return parts


def approve_all_ambiguities(client, url, product):
    """تأیید همهٔ قطعه‌ها و سوراخ‌های مبهم از مسیر API — مثل دکمهٔ
    «تأیید همه» استودیو (r83: سوراخ‌ها هم جزو آیتم‌ها هستند)."""
    from geometry.services import approved_revision, draft_revision, \
        unapproved_items
    rev = draft_revision(product) or approved_revision(product)
    _e, (parts, _joints, holes) = unapproved_items(rev)
    if parts:
        r = client.post(url, data=json.dumps(
            {'kind': 'part', 'ids': [pid for pid, _ in parts]}),
            content_type='application/json')
        assert _get_doc(r)['ok']
    if holes:
        r = client.post(url, data=json.dumps(
            {'kind': 'hole', 'ids': [hid for hid, _ in holes]}),
            content_type='application/json')
        assert _get_doc(r)['ok']


class ManualJointFixMandatoryTest(TestCase):
    """تست اجباری مرحلهٔ ۴ ممیزی: اصلاح دستی اتصال → Revision.

    سناریوی واقعی کارگاه: طراح اتصال طبقهٔ ثابت (j1) را ۱۲۰میلی بالا
    می‌برد؛ چون اتصال مقابل (j2) همان عبارت مشترک را ندارد، در solve
    می‌شکند (پیش‌نمایش خطا می‌دهد). اصلاح از ویرایشگر (عبارت j2 هم
    +۱۲۰) → بازنگری تازه؛ تأیید → اتصال‌ها سالم؛ نسخهٔ قبل دست‌نخورده."""

    def setUp(self):
        self.p = _product('اصلاح-اتصال')
        self.doc = cabinet()
        save_revision(self.p, copy.deepcopy(self.doc), 'bootstrap')
        from geometry.services import approve_revision, draft_revision
        approve_revision(self.p, draft_revision(self.p),
                         override_reason='تست: آیتم‌های مبهم عمدی‌اند')
        _admin(self.client)
        self.url_save = reverse('product_geometry_edit_save',
                                args=[self.p.pk])
        self.url_edit = reverse('product_geometry_edit', args=[self.p.pk])

    def _post(self, url, body):
        return self.client.post(url, data=json.dumps(body),
                                content_type='application/json')

    def _joint(self, data, jid):
        return next(j for j in data['doc']['joints'] if j['id'] == jid)

    def test_manual_joint_fix_is_a_revision(self):
        # ۱) ویرایش اول: جابه‌جایی j1 بدون j2 → پیش‌نویسِ solve-شکسته
        doc = copy.deepcopy(self.doc)
        next(j for j in doc['joints'] if j['id'] == 'j1')['coord'] = \
            {'expr': 'shelf1_y + 120'}
        r = self._post(self.url_save, {'doc': doc})
        self.assertTrue(_get_doc(r)['ok'])
        data = _get_doc(self.client.get(self.url_edit))
        self.assertEqual(data['shown'], 'draft')
        self.assertEqual(self._joint(data, 'j1')['coord']['expr'],
                         'shelf1_y + 120')
        # پیش‌نمایش صادقانه: j2 می‌شکند (اتصال تأییدشدهٔ ناهم‌راستا)
        r = self._post(
            reverse('product_geometry_edit_preview', args=[self.p.pk]),
            {'doc': data['doc']})
        pre = _get_doc(r)
        self.assertFalse(pre['ok'])
        self.assertTrue(any('هم‌راستا' in e['message'] or 'j2' in e['where']
                            for e in pre['errors']), pre['errors'])

        # ۲) اصلاح از ویرایشگر: عبارت مشترک j2 هم +۱۲۰
        fix = data['doc']
        self._joint({'doc': fix}, 'j2')['coord'] = {'expr': 'shelf1_y + 120'}
        r2 = self._post(self.url_save, {'doc': fix})
        out = _get_doc(r2)
        self.assertTrue(out['ok'])
        self.assertEqual(out['schema_errors'], [])
        self.assertEqual(out['revision'], 3)      # بازنگری تازه، نه تغییر
        # نسخهٔ تأییدشدهٔ اول (#۱) هرگز تغییر نکرد
        self.assertEqual(approved_revision(self.p).number, 1)

        # ۳) تأیید بازنگری اصلاح → اتصال‌ها سالم؛ گرهٔ proposed جداگانه
        from geometry.services import (approve_blueprint_items,
                                       approve_revision, machine_files_for)
        p2 = Product.objects.get(pk=self.p.pk)
        # گرهٔ §۱۲: بازنگری ویرایش‌شده هنوز آیتم مبهم دارد → بدون دلیل
        # اورراید رد می‌شود
        with self.assertRaises(RevisionError):
            approve_revision(p2, draft_revision(p2))
        approve_revision(p2, draft_revision(p2),
                         override_reason='اصلاح اتصال فوری؛ آیتم‌ها بعداً')
        outcome = machine_files_for(Product.objects.get(pk=self.p.pk))
        _f, _m, errors = outcome
        # هنوز proposedها مانع تولیدند (r68) — اما هیچ خطای اتصالی نیست:
        # جابه‌جایی ۱۲۰میلی با اصلاح ویرایشگر کاملاً سالم شد
        self.assertTrue(errors)
        self.assertTrue(all('proposed' in e['message'] for e in errors),
                        errors)
        # تأیید آیتم‌های مبهم باقی‌مانده (جریان ویرایشگر) + فعال‌سازی
        # r83: سوراخ‌های مبهم هم تأیید می‌شوند (ایراد ۲ بازبینی)
        approve_blueprint_items(
            p2, 'part',
            [pid for pid, _ in
             unapproved_items_of(Product.objects.get(pk=self.p.pk))])
        from geometry.services import unapproved_items as _ui
        _e, (_ps, _js, _hs) = _ui(draft_revision(p2))
        if _hs:
            approve_blueprint_items(
                p2, 'hole', [hid for hid, _ in _hs])
        p3 = Product.objects.get(pk=self.p.pk)
        approve_revision(p3, draft_revision(p3))
        files, manifest, errors = machine_files_for(
            Product.objects.get(pk=self.p.pk))
        self.assertEqual(errors, [])
        self.assertTrue(all(c['status']['ok']
                            for c in manifest['connections']),
                        [c['id'] for c in manifest['connections']
                         if not c['status']['ok']])
        # اتصال‌ها روی مختصات جدید نشسته‌اند (طبقه ۱۲۰میلی بالاتر)
        j1 = next(c for c in manifest['connections'] if c['id'] == 'j1')
        self.assertAlmostEqual(j1['status']['dist_mm'], 0.0)
        j2 = next(c for c in manifest['connections'] if c['id'] == 'j2')
        self.assertAlmostEqual(j2['status']['dist_mm'], 0.0)


class EditorPreviewTest(TestCase):
    """پیش‌نمایش زنده — validate + solve بدون هیچ نوشتن."""

    def setUp(self):
        self.p = _product('پیش‌نمایش')
        save_revision(self.p, cabinet(), 'bootstrap')
        _admin(self.client)
        self.url = reverse('product_geometry_edit_preview', args=[self.p.pk])
        self.url_save = reverse('product_geometry_edit_save', args=[self.p.pk])

    def _n_rev(self):
        from geometry.models import GeometryRevision
        return GeometryRevision.objects.filter(
            definition__product=self.p).count()

    def test_move_part_preview_moves_scene(self):
        """جابه‌جایی قطعه در پیش‌نمایش دیده می‌شود؛ اتصال سالم می‌ماند."""
        doc = copy.deepcopy(cabinet())
        # طبقهٔ ثابت با اتصال j1 (coord=shelf1_y) بالا می‌رود
        for p in doc['params']:
            if p['key'] == 'shelf1_y':
                p['expr'] = 700
        r = self.client.post(self.url, data=json.dumps({'doc': doc}),
                             content_type='application/json')
        self.assertEqual(r.status_code, 200)
        data = _get_doc(r)
        self.assertTrue(data['ok'])
        self.assertEqual(data['report']['shown'], 'preview')
        shelf = next(x for x in data['panels'] if x['name'] == 'طبقهٔ ثابت')
        self.assertEqual(shelf['pos'][1], 700.0)
        self.assertTrue(all(c['status']['ok'] for c in data['connections']),
                        [c['id'] for c in data['connections']
                         if not c['status']['ok']])
        # پیش‌نمایش هیچ رکوردی نمی‌سازد
        self.assertEqual(self._n_rev(), 1)

    def test_preview_with_given_h2200_moves_dependent(self):
        """مثال الزامی مأموریت: ارتفاع ۲۰۰۰→۲۲۰۰ — بدون ذخیره."""
        doc = copy.deepcopy(cabinet())
        r = self.client.post(
            self.url,
            data=json.dumps({'doc': doc, 'given': {'H': 2200.0}}),
            content_type='application/json')
        data = _get_doc(r)
        self.assertTrue(data['ok'])
        self.assertEqual(data['bounds']['h'], 2200.0)
        side = next(x for x in data['panels'] if x['name'] == 'وادار چپ')
        self.assertEqual(side['length'], 2200.0)
        self.assertTrue(all(c['status']['ok'] for c in data['connections']))
        self.assertEqual(self._n_rev(), 1)

    def test_preview_broken_doc_returns_errors_no_write(self):
        doc = copy.deepcopy(cabinet())
        doc['joints'][0]['a']['hole'] = 'h_nist'
        r = self.client.post(self.url, data=json.dumps({'doc': doc}),
                             content_type='application/json')
        self.assertEqual(r.status_code, 200)
        data = _get_doc(r)
        self.assertFalse(data['ok'])
        self.assertTrue(any('سوراخ' in e['message'] for e in data['errors']),
                        data['errors'])
        self.assertEqual(self._n_rev(), 1)

    def test_preview_bad_json(self):
        r = self.client.post(self.url, data='not json',
                             content_type='application/json')
        self.assertEqual(r.status_code, 400)

    def test_preview_requires_existing_blueprint(self):
        p2 = _product('بی‌نقشه')
        r = self.client.post(
            reverse('product_geometry_edit_preview', args=[p2.pk]),
            data=json.dumps({'doc': cabinet()}),
            content_type='application/json')
        self.assertEqual(r.status_code, 404)


class EditorSaveTest(TestCase):
    """ذخیره = بازنگری تازه؛ حفاظ نسخهٔ تأییدشده و زنجیرهٔ ممیزی."""

    def setUp(self):
        self.p = _product('ذخیره')
        save_revision(self.p, cabinet(), 'bootstrap')
        from geometry.services import approve_revision, draft_revision
        approve_revision(self.p, draft_revision(self.p),
                         override_reason='تست: آیتم‌های مبهم عمدی‌اند')
        _admin(self.client)
        self.url = reverse('product_geometry_edit_save', args=[self.p.pk])

    def _n_rev(self):
        from geometry.models import GeometryRevision
        return GeometryRevision.objects.filter(
            definition__product=self.p).count()

    def test_save_creates_draft_approved_untouched(self):
        approved_before = approved_revision(self.p)
        doc = copy.deepcopy(cabinet())
        for p in doc['params']:
            if p['key'] == 'shelf1_y':
                p['expr'] = 700
        r = self.client.post(self.url, data=json.dumps({'doc': doc}),
                             content_type='application/json')
        self.assertEqual(r.status_code, 200)
        data = _get_doc(r)
        self.assertTrue(data['ok'])
        self.assertEqual(data['schema_errors'], [])
        self.assertEqual(data['revision'], 2)
        # پیش‌نویس تازه مبنای نمایش است؛ نسخهٔ تأییدشده سر جایش
        draft = draft_revision(_fresh(self.p))
        self.assertEqual(draft.number, 2)
        self.assertEqual(draft.origin, 'edit')
        self.assertEqual(draft.parent.number, 1)   # زنجیرهٔ ممیزی
        self.assertEqual(draft.data['params'][5]['expr'], 700)
        self.assertEqual(approved_revision(self.p).pk, approved_before.pk)
        self.assertEqual(approved_revision(self.p).data['params'][5]['expr'],
                         484)

    def test_save_never_touches_legacy_drill_connections(self):
        """الزام ممیزی: ویرایشگر قدیمی منبع ذخیرهٔ نقشه نیست — ستون قدیمی
        drill_connections در این مسیر هرگز نوشته نمی‌شود."""
        doc = copy.deepcopy(cabinet())
        r = self.client.post(self.url, data=json.dumps({'doc': doc}),
                             content_type='application/json')
        self.assertTrue(_get_doc(r)['ok'])
        self.p.refresh_from_db()
        self.assertIsNone(self.p.drill_connections)
        self.assertEqual(self._n_rev(), 2)

    def test_save_rejects_doc_without_parts(self):
        r = self.client.post(self.url,
                             data=json.dumps({'doc': {'parts': []}}),
                             content_type='application/json')
        self.assertEqual(r.status_code, 400)
        self.assertFalse(_get_doc(r)['ok'])
        self.assertEqual(self._n_rev(), 1)

    def test_save_broken_draft_is_draft_not_approved(self):
        """پیش‌نویس جای آزمایش است: سند با خطای اسکیما ذخیره می‌شود اما
        تأییدشده نمی‌شود و صادقانه خطا برمی‌گرداند."""
        doc = copy.deepcopy(cabinet())
        doc['joints'][0]['a']['hole'] = 'h_nist'
        r = self.client.post(self.url, data=json.dumps({'doc': doc}),
                             content_type='application/json')
        self.assertEqual(r.status_code, 200)
        data = _get_doc(r)
        self.assertTrue(data['ok'])          # ذخیره شد (پیش‌نویس)
        self.assertTrue(data['schema_errors'])   # اما خطاها صادقانه گزارش شد
        self.assertEqual(draft_revision(_fresh(self.p)).number, 2)
        self.assertEqual(approved_revision(_fresh(self.p)).number, 1)

    # ── r86 (ایراد ۶ بازبینی): ذخیرهٔ هم‌زمان ──────────────────────
    def test_save_with_stale_base_revision_conflicts_409(self):
        """تست اجباری: ذخیره بر مبنای قدیمی → 409؛ کاربر دیگر بی‌صدا
        بازنویسی نمی‌شود و پیش‌نویسِ آن ذخیرهٔ دیگر دست‌نخورده می‌ماند."""
        # تب اول: مبنای تأییدشدهٔ #1 را می‌خواند
        base = approved_revision(self.p).number
        # تب دوم (هم‌زمان): پیش از تب اول ذخیره می‌کند → بازنگری #2
        doc2 = copy.deepcopy(cabinet())
        doc2['params'][5]['expr'] = 600
        r2 = self.client.post(self.url, data=json.dumps(
            {'doc': doc2, 'base_revision': base}),
            content_type='application/json')
        self.assertEqual(r2.status_code, 200)
        self.assertTrue(_get_doc(r2)['ok'])
        # تب اول حالا ذخیره می‌کند — مبنایش (#1) دیگر مبنای فعلی نیست
        doc1 = copy.deepcopy(cabinet())
        doc1['params'][5]['expr'] = 900
        r1 = self.client.post(self.url, data=json.dumps(
            {'doc': doc1, 'base_revision': base}),
            content_type='application/json')
        self.assertEqual(r1.status_code, 409)
        body = _get_doc(r1)
        self.assertFalse(body['ok'])
        self.assertTrue(body['conflict'])
        self.assertIn('هم‌زمان', body['errors'][0]['message'])
        self.assertEqual(body['revision'], 2)     # مبنای فعلی برای بازخوانی
        # پیش‌نویسِ تب دوم دست‌نخورده ماند (بدون بازنویسی بی‌صدا)
        draft = draft_revision(_fresh(self.p))
        self.assertEqual(draft.number, 2)
        self.assertEqual(draft.data['params'][5]['expr'], 600)
        self.assertEqual(self._n_rev(), 2)

    def test_save_with_current_base_revision_ok(self):
        """base_revision درست (همان مبنای فعلی) → ذخیرهٔ عادی."""
        doc = copy.deepcopy(cabinet())
        doc['params'][5]['expr'] = 700
        base = approved_revision(self.p).number
        r = self.client.post(self.url, data=json.dumps(
            {'doc': doc, 'base_revision': base}),
            content_type='application/json')
        self.assertEqual(r.status_code, 200)
        self.assertTrue(_get_doc(r)['ok'])
        self.assertEqual(draft_revision(_fresh(self.p)).number, 2)

    def test_save_base_revision_bad_type_rejected(self):
        doc = copy.deepcopy(cabinet())
        r = self.client.post(self.url, data=json.dumps(
            {'doc': doc, 'base_revision': 'یک'}),
            content_type='application/json')
        self.assertEqual(r.status_code, 400)

    def test_service_level_concurrent_save_error(self):
        """سطح سرویس: base_revision کهنه → ConcurrentSaveError (نه فقط 409
        HTTP)؛ تراکنش با قفل تعریف، شماره‌ها را اتمیک تخصیص می‌دهد."""
        from geometry.services import (ConcurrentSaveError, RevisionError,
                                        get_definition)
        base = approved_revision(self.p).number
        doc = copy.deepcopy(cabinet())
        doc['params'][5]['expr'] = 800
        with self.assertRaises(ConcurrentSaveError):
            save_revision(_fresh(self.p), doc, origin='edit',
                         base_revision=base - 1 if base > 1 else 999)
        # پیش از آن ذخیرهٔ معمولی بدون base هم باید کار کند (سازگاری)
        doc2 = copy.deepcopy(cabinet())
        doc2['params'][5]['expr'] = 650
        rev, errs = save_revision(_fresh(self.p), doc2, origin='edit')
        self.assertEqual(errs, [])
        self.assertEqual(rev.number, 2)


class ApproveItemTest(TestCase):
    """تأیید آیتم‌به‌آیتم با شناسهٔ پایدار — بازنگری origin=item_ok."""

    def setUp(self):
        self.p = _product('تأیید-آیتم')
        save_revision(self.p, cabinet(), 'bootstrap')
        _admin(self.client)
        self.url = reverse('product_geometry_approve_item', args=[self.p.pk])

    def _n_rev(self):
        from geometry.models import GeometryRevision
        return GeometryRevision.objects.filter(
            definition__product=self.p).count()

    def _post(self, kind, ids):
        return self.client.post(
            self.url, data=json.dumps({'kind': kind, 'ids': ids}),
            content_type='application/json')

    def test_approve_part_flips_status(self):
        r = self._post('part', ['p_shelf2'])
        self.assertEqual(r.status_code, 200)
        data = _get_doc(r)
        self.assertTrue(data['ok'])
        self.assertEqual(data['approved'], 1)
        draft = draft_revision(_fresh(self.p))
        self.assertEqual(draft.origin, 'item_ok')
        statuses = {p['id']: p.get('status') for p in draft.data['parts']}
        self.assertEqual(statuses['p_shelf2'], 'approved')
        # بقیه دست‌نخورده: فیکسچر وضعیت را نمی‌نویسد (پیش‌فرض اسکیما =
        # proposed) — عوض‌نشدنی‌شان یعنی همان بی‌وضعیتی
        self.assertIn(statuses['p_shelf3'], (None, 'proposed'))
        # فهرست باقی‌مانده برای UI
        ids_left = [pid for pid, _ in data['unapproved_parts']]
        self.assertNotIn('p_shelf2', ids_left)
        self.assertIn('p_shelf3', ids_left)

    def test_approve_idempotent_no_new_revision(self):
        self._post('part', ['p_shelf2'])
        n = self._n_rev()
        r = self._post('part', ['p_shelf2'])   # دیگر proposed نیست
        data = _get_doc(r)
        self.assertTrue(data['ok'])
        self.assertEqual(data['approved'], 0)
        self.assertEqual(self._n_rev(), n)      # رکورد تازه = اتلاف ممیزی

    def test_invalid_kind_rejected(self):
        r = self._post('panel', ['p_shelf2'])
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self._n_rev(), 1)

    def test_approve_joints_by_stable_id(self):
        """تأیید اتصال با شناسهٔ پایدار نقشه (نه شمارهٔ نمایشی)."""
        r = self._post('joint', ['j1'])
        data = _get_doc(r)
        self.assertEqual(data['approved'], 0)   # j1 از اول تأییدشده بود
        self.assertEqual(self._n_rev(), 1)

    def test_full_approval_opens_production_gate(self):
        """تأیید همهٔ آیتم‌های مبهم + تأیید بازنگری → خروجی ماشین آزاد.

        r83: سوراخ‌های مبهم هم جزو آیتم‌ها هستند (ایراد ۲ بازبینی) — تا
        همهٔ قطعه/اتصال/سوراخ تأیید نشوند، گره باز نمی‌شود."""
        self._post('part', ['p_shelf2', 'p_shelf3', 'p_door', 'p_loose1'])
        self.assertEqual(self._n_rev(), 2)
        # همهٔ اتصال‌ها و سوراخ‌های مبهم را هم تأیید می‌کنیم (مثل کاری که
        # دکمهٔ «تأیید همه» استودیو می‌کند)
        from geometry.services import unapproved_items
        p_fresh = _fresh(self.p)
        _e, (parts, joints, holes) = unapproved_items(
            draft_revision(p_fresh))
        self.assertTrue(holes)      # سوراخ مبهم هست و باید تأیید شود
        r = self._post('hole', [hid for hid, _ in holes])
        data = _get_doc(r)
        self.assertTrue(data['ok'])
        self.assertEqual(data['approved'], len(holes))
        self.assertEqual(data['unapproved_holes'], [])
        p_fresh = _fresh(self.p)
        self.assertIsNone(approved_revision(p_fresh))   # هنوز تأییدنشده
        self.assertIsNone(machine_files_for(p_fresh))   # نسخهٔ تأییدشده نیست
        from geometry.services import approve_revision
        approve_revision(p_fresh, draft_revision(p_fresh))
        outcome = machine_files_for(_fresh(self.p))
        self.assertIsNotNone(outcome)
        files, manifest, errors = outcome
        self.assertEqual(errors, [])
        self.assertTrue(files)   # گره باز شد — خروجی تولید می‌شود
        self.assertTrue(manifest['connections'])

    def test_proposed_hole_blocks_approve_and_production(self):
        """r83 (ایراد ۲ بازبینی): سوراخ مبهم گرهٔ تأیید و تولید را می‌بندد.

        بدون تأیید صریح سوراخ: approve رد می‌شود؛ با اوررایدِ دارای دلیل
        نسخه فعال می‌شود اما خروجی ماشین همچنان بسته می‌ماند تا سوراخ
        صریحاً تأیید شود."""
        from geometry.services import (RevisionError, approve_revision,
                                       unapproved_items)
        p_fresh = _fresh(self.p)
        with self.assertRaises(RevisionError) as ctx:
            approve_revision(p_fresh, draft_revision(p_fresh))
        self.assertIn('سوراخ', str(ctx.exception))
        self.assertIsNone(approved_revision(p_fresh))
        # اورراید مدیریتی با دلیل صریح: نسخه فعال می‌شود (رد ممیزی ثبت
        # می‌شود) اما خروجی ماشین بسته می‌ماند (r68 — گره مستقل)
        approve_revision(p_fresh, draft_revision(p_fresh),
                         override_reason='تأیید موقت برای تست اورراید')
        self.assertIsNotNone(approved_revision(p_fresh))
        outcome = machine_files_for(_fresh(self.p))
        self.assertIsNone(outcome[0])       # فایلی تولید نشد
        self.assertTrue(outcome[2])        # خطاهای گره (سوراخ مبهم)
        where = [e['where'] for e in outcome[2]]
        self.assertTrue(any('.holes[' in w for w in where), where)
        # تأیید همهٔ سوراخ‌ها + قطعه‌ها → گره تولید باز می‌شود
        self._post('part', ['p_shelf2', 'p_shelf3', 'p_door', 'p_loose1'])
        p_fresh = _fresh(self.p)
        _e, (parts, joints, holes) = unapproved_items(
            draft_revision(p_fresh))
        self._post('hole', [hid for hid, _ in holes])
        p_fresh = _fresh(self.p)
        approve_revision(p_fresh, draft_revision(p_fresh))
        outcome = machine_files_for(_fresh(self.p))
        self.assertIsNotNone(outcome[0])
        self.assertEqual(outcome[2], [])
