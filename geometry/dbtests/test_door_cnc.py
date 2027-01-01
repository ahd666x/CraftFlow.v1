# -*- coding: utf-8 -*-
"""مأموریت درب (بخش DB): تعمیر بازه در تأیید + پیلود فروشگاه + جریان سفارش.

- r90 «باز هم انتشار پیدا نمی‌کند»: پیش‌نویس‌های موجود با بازهٔ قدیمی
  ۱۰۰..۸۰۰۰ (الگوی کاربر واقعی) — تأیید بدون اورراید، بازه را از نیازهای
  خود سند تعمیر می‌کند، بازنگری origin=range_fix می‌سازد و ممیتی ثبت
  می‌کند؛ اگر تعمیر گره را باز نکند همان ردِ صادقانه باقی می‌ماند.
- پیلود فروشگاه: پروفایل درب می‌رسد، متن CNC (دادهٔ تولید) هرگز نمی‌رسد.
- جریان سفارش: سفارش اندازهٔ دلخواه → فایل .cnc کشیده‌شده در ZIP آیتم.
"""

import copy

from django.test import TestCase

from geometry.core.solve import solve
from geometry.payload import build_blueprint_payload
from geometry.services import (approve_revision, draft_revision,
                               get_definition, save_revision,
                               set_published)
from geometry.tests._fixtures import cabinet_approved
from product.models import Product, ProductCategory


def _product(name='محصول نمونه'):
    cat, _ = ProductCategory.objects.get_or_create(name='دستهٔ هندسه')
    return Product.objects.create(name=name, category=cat,
                                   slug=f'door-{abs(hash(name)) % 10 ** 9}')


def _legacy_ranges_doc():
    """سند سالمِ تأییدشده با بازهٔ هاردکد قدیم ۱۰۰..۸۰۰۰ — دقیقاً وضعیت
    پیش‌نویس ۴۵ کاربر (r88 فقط بوت‌استرپ تازه را تعمیر می‌کرد، نه این را)."""
    doc = copy.deepcopy(cabinet_approved())
    # سوراخ خام عددی روی وادار (مثل پین‌طبقه کاربر در ۱۷۸۵) — دلیل واقعی
    # شکست در کمینهٔ H
    doc['parts'][0]['holes'].append({
        'k': 'h_raw_pin', 'kind': 'drill', 'face': '6',
        'x': 1785.5, 'y': 37, 'dia': 5, 'depth': 12, 'rule': 'fixed',
        'status': 'approved'})
    doc['parts'][1]['holes'].append({
        'k': 'h_raw_pin', 'kind': 'drill', 'face': '6',
        'x': 1785.5, 'y': 37, 'dia': 5, 'depth': 12, 'rule': 'fixed',
        'status': 'approved'})
    for p in doc['params']:
        if p.get('body') in ('W', 'H', 'D'):
            p['min'] = 100
            p['max'] = 8000
    return doc


class ApproveRangeRepairTest(TestCase):
    """r90 — تعمیر خودکار بازهٔ قدیمی هنگام تأیید."""

    def setUp(self):
        self.p = _product('تعمیر بازه')
        self.doc = _legacy_ranges_doc()
        save_revision(self.p, self.doc, 'bootstrap')

    def test_legacy_ranges_block_without_repair(self):
        from geometry.services import check_blueprint_extremes
        res = solve(self.doc)
        warns = check_blueprint_extremes(self.doc, values=res['params'])
        self.assertTrue(warns)      # در H=100 حل نمی‌شود (سوراخ خام ۱۷۸۵)

    def test_approve_repairs_ranges_without_override(self):
        from geometry.models import ApprovalEvent
        draft = draft_revision(self.p)
        rev = approve_revision(self.p)          # بدون اورراید و بدون خطا
        self.assertNotEqual(rev.pk, draft.pk)
        self.assertEqual(rev.origin, 'range_fix')
        self.assertEqual(rev.parent, draft)
        hp = {q['key']: q for q in rev.data['params']}['H']
        # کمینهٔ H تا جای سوراخ خام (۱۷۸۵×۱.۴ → سقف ۲۰۰۰) بالا می‌رود
        self.assertGreaterEqual(hp['min'], 1800)
        self.assertLessEqual(hp['min'], hp['expr'])
        # دامنهٔ تعمیرشده واقعاً قابل ساخت است
        res = solve(rev.data, {'H': hp['min']})
        self.assertTrue(res['ok'], res['errors'])
        # زنجیرهٔ ممیزی: رویداد با متن تغییر ثبت شده است
        ev = ApprovalEvent.objects.filter(
            definition=get_definition(self.p), revision=rev,
            action='approve').first()
        self.assertIsNotNone(ev)
        self.assertIn('تعمیر', ev.note)
        # پیش‌نویس هم روی نسخهٔ تعمیرشده می‌مانَد (ویرایش بعدی دوباره از
        # بازهٔ قدیمی شروع نمی‌شود) — از DB تازه، نه از حافظه
        self.p.refresh_from_db()
        d2 = get_definition(self.p)
        self.assertEqual(d2.draft_id, rev.pk)

    def test_repair_only_widens_impossible_ranges(self):
        """بازهٔ سالمِ طراح دست نمی‌خورد — فقط دامنهٔ ناممکن باز می‌شود."""
        doc = copy.deepcopy(cabinet_approved())
        doc['parts'][0]['holes'].append({
            'k': 'h_raw_pin', 'kind': 'drill', 'face': '6',
            'x': 1785.5, 'y': 37, 'dia': 5, 'depth': 12, 'rule': 'fixed',
            'status': 'approved'})
        # بازهٔ مؤدبانهٔ طراح: W 280..900 (سالم — سند در W=280 حل می‌شود)
        doc['params'][0]['min'] = 280
        doc['params'][0]['max'] = 900
        save_revision(self.p, doc, 'bootstrap')
        rev = approve_revision(self.p)
        wp = {q['key']: q for q in rev.data['params']}['W']
        self.assertEqual((wp['min'], wp['max']), (280, 900))

    def test_unfixable_extremes_still_refuse(self):
        """گوشهٔ مرزی که تعمیر بازه هم بازش نمی‌کند → همان ردِ صادقانه."""
        from geometry.services import RevisionError
        doc = _legacy_ranges_doc()
        # سوراخ عبارت‌دار که از «نیازهای عددی» پنهان است و در کمینهٔ H
        # بیرون بدنه می‌ماند — تعمیر نمی‌تواند بفهمد و نمی‌بندد
        doc['parts'][0]['holes'].append({
            'k': 'h_expr', 'kind': 'drill', 'face': '6',
            'x': 'H/2 + 920 + (320 - W)*0.9', 'y': 30, 'dia': 5,
            'depth': 10, 'rule': 'param', 'ref': {}, 'status': 'approved'})
        save_revision(self.p, doc, 'bootstrap')
        with self.assertRaises(RevisionError) as ctx:
            approve_revision(self.p)
        self.assertIn('مرزی', str(ctx.exception))


class DoorPayloadTest(TestCase):
    """پیلود فروشگاه — پروفایل بله، متن CNC هرگز."""

    def setUp(self):
        self.p = _product('پیلود درب')
        self.doc = {
            'schema_version': 2, 'units': 'mm',
            'params': [
                {'key': 'W', 'label': 'پهنا', 'expr': 596, 'min': 400,
                 'max': 900, 'body': 'W'},
                {'key': 'H', 'label': 'ارتفاع', 'expr': 2000, 'min': 1000,
                 'max': 4000, 'body': 'H'},
                {'key': 'D', 'label': 'عمق', 'expr': 560, 'min': 300,
                 'max': 800, 'body': 'D'},
            ],
            'parts': [
                {'id': 'p_door', 'name': 'درب', 'role': 'door', 'qty': 1,
                 'size': {'L': 'W - 4', 'Wd': 'H - 4', 'T': 18},
                 'anchor': {'kind': 'absolute',
                            'pos': {'x': 'W/2', 'y': 'H/2', 'z': 'D/2'}},
                 'orient': {'u': [0, 1, 0], 'v': [1, 0, 0], 'n6': [0, 0, 1]},
                 'status': 'approved', 'holes': [],
                 'profile': {'kind': 'recess', 'frame': 70, 'depth': 8,
                             'mid': 90},
                 'cnc': {'text': 'G21\nG1 X0 Y0\nM2\n', 'axis': 'Wd',
                         'base': 2000, 'dia': 8}},
            ],
            'joints': [], 'constraints': [], 'meta': {},
        }
        self.rev, errs = save_revision(self.p, self.doc, 'bootstrap')
        self.assertEqual(errs, [])

    def test_payload_has_profile_not_cnc_text(self):
        approve_revision(self.p, self.rev)
        rev = get_definition(self.p).approved
        solved = solve(rev.data)
        payload = build_blueprint_payload(self.p, solved, rev,
                                           get_price=False)
        self.assertIsNotNone(payload)
        self.assertEqual(len(payload['parts']), 1)
        part = payload['parts'][0]
        self.assertEqual(part['kind'], 'door')
        self.assertEqual(part['profile']['frame'], 70.0)
        self.assertEqual(part['profile']['mid'], 90.0)
        self.assertNotIn('cnc', part)
        import json
        text = json.dumps(payload, ensure_ascii=False)
        self.assertNotIn('G21', text)      # متن برنامهٔ تولید به فروشگاه نمی‌رود
