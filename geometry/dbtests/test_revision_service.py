# -*- coding: utf-8 -*-
"""تست سرویس بازنگری‌ها — ماندگاری، تغییرناپذیری، تأیید و بازگشت (فاز ۲).

این تست‌ها به Django/DB نیاز دارند؛ برای همین در geometry/dbtests هستند
(نه geometry/tests که بدون Django اجرا می‌شوند).
"""

import copy

from django.test import TestCase

from geometry.core.solve import solve
from geometry.services import (RevisionError, approve_revision,
                               clear_draft, draft_revision,
                               approved_revision, get_definition,
                               rollback_revision, revision_list,
                               save_revision, solve_approved)
from geometry.tests._fixtures import cabinet, cabinet_approved
from product.models import Product, ProductCategory


def _product(name='محصول نمونه'):
    cat, _ = ProductCategory.objects.get_or_create(name='دستهٔ هندسه')
    return Product.objects.create(name=name, category=cat, slug=f'geo-{name}')


class RevisionLifecycleTest(TestCase):
    def setUp(self):
        self.p = _product()
        # چرخهٔ نسخه روی سند کاملاً-تأییدشده — گرهٔ §۱۲: تأیید بازنگریِ
        # دارای آیتم مبهم ممکن نیست (فیکسچر cabinet پیش‌فرض ۴ قطعهٔ بی‌وضعیت دارد)
        self.doc = cabinet_approved()

    def test_save_and_numbers(self):
        r1, errs = save_revision(self.p, copy.deepcopy(self.doc), 'bootstrap')
        self.assertEqual(errs, [])
        self.assertEqual(r1.number, 1)
        self.assertEqual(r1.origin, 'bootstrap')
        self.assertEqual(draft_revision(self.p), r1)
        self.assertIsNone(approved_revision(self.p))
        r2, _ = save_revision(self.p, copy.deepcopy(self.doc), 'edit')
        self.assertEqual(r2.number, 2)

    def test_revision_is_immutable(self):
        r1, _ = save_revision(self.p, copy.deepcopy(self.doc))
        r1.data['params'][0]['expr'] = 999
        with self.assertRaises(RuntimeError):
            r1.save()
        # رکورد دوم با parent=r1 → حذف r1 زنجیره را می‌شکند
        r2, _ = save_revision(self.p, copy.deepcopy(self.doc), 'edit')
        self.assertEqual(r2.parent, r1)
        with self.assertRaises(RuntimeError):
            r1.delete()

    def test_save_revision_parent_chain(self):
        r1, _ = save_revision(self.p, copy.deepcopy(self.doc), 'bootstrap')
        doc2 = copy.deepcopy(self.doc)
        doc2['meta'] = {'note': 'ویرایش ۲'}
        r2, _ = save_revision(self.p, doc2, 'edit')
        # زنجیره در services از روی draft قبلی زده می‌شود؛ این‌جا صریح:
        self.assertNotEqual(r2.pk, r1.pk)

    def test_approve_requires_clean_solve(self):
        doc = copy.deepcopy(self.doc)
        # یک اتصال تأییدشده را کج می‌کنیم → تأیید باید رد شود
        hole = doc['parts'][0]['holes'][1]
        hole.update(rule='param', x='shelf1_y + 3', ref={})
        save_revision(self.p, doc, 'bootstrap')
        with self.assertRaises(RevisionError):
            approve_revision(self.p)
        self.assertIsNone(approved_revision(self.p))
        self.assertEqual(get_definition(self.p).status, 'draft')

    def test_approve_clean_doc(self):
        save_revision(self.p, copy.deepcopy(self.doc), 'bootstrap')
        rev = approve_revision(self.p)
        self.assertEqual(approved_revision(self.p), rev)
        self.assertEqual(get_definition(self.p).status, 'approved')

    # ── r87 (ایراد ۷ بازبینی): حالت‌های مرزی شرط تأیید است ──────────
    def test_approve_blocked_by_extremes_until_override_mandatory(self):
        """تست اجباری: نقشه‌ای که فقط در اندازهٔ فعلی سالم است رد می‌شود.

        کمینهٔ H ناسازگار (طبقهٔ مرجع بیرون بدنه در H کوچک) → تأیید بدون
        اورراید رد؛ نسخهٔ فعال نمی‌شود؛ با اوررایدِ دارای دلیل فعال می‌شود
        و رویداد approve_override ثبت می‌شود."""
        from geometry.models import ApprovalEvent
        from geometry.services import RevisionError
        doc = copy.deepcopy(self.doc)
        for p in doc['params']:
            if p['key'] == 'H':
                p['min'] = 150        # shelf3 در ۱۸۰۰ بیرون بدنه می‌افتد
        save_revision(self.p, doc, 'bootstrap')
        with self.assertRaises(RevisionError) as ctx:
            approve_revision(self.p)
        self.assertIn('مرزی', str(ctx.exception))
        self.assertIsNone(approved_revision(self.p))
        self.assertEqual(get_definition(self.p).status, 'draft')
        # هشدار مرزی در پیش‌نمایش هم دیده می‌شود (بلافاصله، نه در تولید)
        from geometry.services import preview_blueprint
        solved, errs = preview_blueprint(self.p, doc)
        self.assertEqual(errs, [])
        self.assertTrue(any('مرزی' in w for w in solved['warnings']),
                        solved['warnings'])
        # اوررایدِ دارای دلیل: فعال می‌شود و ممیزی ثبت می‌شود
        rev = approve_revision(
            self.p, override_reason='بازهٔ سفارش با عملیات محدود است')
        self.assertEqual(approved_revision(self.p), rev)
        ev = ApprovalEvent.objects.filter(
            definition=get_definition(self.p), action='approve_override',
            revision=rev).first()
        self.assertIsNotNone(ev)
        self.assertIn('بازهٔ سفارش', ev.note)

    def test_approve_blocked_by_corner_combination_mandatory(self):
        """تست اجباری: گوشهٔ ترکیبی (W کمینه + H کمینه) چک می‌شود.

        محورها جداگانه سالم‌اند اما ترکیب مرزی می‌شکند — pre-r87 این حالت
        اصلاً چک نمی‌شد. سوراخی با عبارت ترکیبیِ W و H روی وادار چپ:
        در هر تک‌محور داخل بدنه می‌ماند ولی در گوشهٔ (W,H)کمینه بیرون
        می‌افتد (پارازیتِ چند-پارامتری)."""
        from geometry.services import RevisionError, check_blueprint_extremes
        from geometry.core.solve import solve as _solve
        doc = copy.deepcopy(self.doc)
        for part in doc['parts']:
            if part['id'] == 'p_side_l':
                part['holes'].append({
                    'k': 'h_corner', 'kind': 'drill', 'face': '6',
                    'x': 'H/2 + 920 + (320 - W)*0.35', 'y': 30,
                    'dia': 5, 'depth': 10, 'rule': 'param', 'ref': {},
                    'status': 'approved'})
        save_revision(self.p, doc, 'bootstrap')
        # خودِ سند در پیش‌فرض و تک‌محورها سالم است
        self.assertTrue(_solve(doc)['ok'])
        for key, v in (('W', 150.0), ('H', 1900.0)):
            self.assertTrue(_solve(doc, {key: v})['ok'],
                            f'تک‌محور {key}={v} باید سالم باشد')
        # ... ولی گوشهٔ (Wکمینه، Hکمینه) می‌شکند
        self.assertFalse(_solve(doc, {'W': 150.0, 'H': 1900.0})['ok'])
        warns = check_blueprint_extremes(
            doc, values=_solve(doc)['params'])
        corner = [w for w in warns if 'گوشهٔ مرزی' in w]
        self.assertTrue(corner, warns)
        self.assertTrue(all('W=150' in w and 'H=1900' in w for w in corner))
        with self.assertRaises(RevisionError) as ctx:
            approve_revision(self.p)
        self.assertIn('گوشهٔ مرزی', str(ctx.exception))
        self.assertIsNone(approved_revision(self.p))

    def test_rollback_creates_new_revision(self):
        r1, _ = save_revision(self.p, copy.deepcopy(self.doc), 'bootstrap')
        approve_revision(self.p, r1)
        doc2 = copy.deepcopy(self.doc)
        doc2['params'][5]['expr'] = 600      # shelf1_y = 600
        r2, _ = save_revision(self.p, doc2, 'edit')
        approve_revision(self.p, r2)
        # بازگشت به نسخهٔ ۱
        r3 = rollback_revision(self.p, r1)
        self.assertEqual(r3.origin, 'rollback')
        self.assertEqual(r3.parent, r1)
        self.assertEqual(r3.number, 3)
        self.assertEqual(approved_revision(self.p), r3)
        # دادهٔ هدف عیناً فعال شد (نسخهٔ تأییدشدهٔ فعال)
        from geometry.core.solve import solve as _solve
        res = _solve(approved_revision(self.p).data)
        self.assertEqual(res['params']['shelf1_y'], 484.0)
        # تاریخچه دست‌نخورده
        self.assertEqual(len(revision_list(self.p)), 3)

    def test_rollback_refuses_proposed_items_mandatory(self):
        """الزام §۱۳: بازگشت به نسخهٔ دارای قطعه/اتصال proposed رد می‌شود —
        گرهٔ آیتم مبهم همان تأیید است (وگرنه نسخهٔ فعال با آیتم مبهم ساخته
        می‌شد)."""
        r1, _ = save_revision(self.p, copy.deepcopy(self.doc))
        approve_revision(self.p, r1)
        # نسخهٔ ۲: سند سالم اما با یک قطعهٔ proposed (الزام §۱۲ یعنی
        # approve_revision خودش رد می‌کند — پس فقط در تاریخچه می‌نشیند)
        doc2 = copy.deepcopy(self.doc)
        doc2['parts'][0]['status'] = 'proposed'
        r2, _ = save_revision(self.p, doc2, 'edit')
        with self.assertRaises(RevisionError) as ctx:
            rollback_revision(self.p, r2)
        self.assertIn('تأییدنشده', str(ctx.exception))
        self.assertIn('proposed', str(ctx.exception))
        # نسخهٔ فعال همان قبلی است
        self.assertEqual(approved_revision(self.p).pk, r1.pk)

    def test_rollback_refuses_broken_revision_mandatory(self):
        """تست اجباری مرحلهٔ ۴: نسخهٔ خراب نباید با rollback فعال شود.

        سناریوی ممیزی ۴: بازنگری با اتصال تأییدشدهٔ کاملاً کج (+۵۰۰میلی) →
        rollback به آن باید رد شود و نسخهٔ تأییدشدهٔ سالم فعال بماند."""
        import copy
        from geometry.services import (RevisionError, approve_revision,
                                        rollback_revision)
        r1, _ = save_revision(self.p, copy.deepcopy(self.doc))
        approve_revision(self.p, r1)
        good_data = copy.deepcopy(approved_revision(self.p).data)
        # بازنگری معیوب (هرگز تأیید نمی‌شود؛ فقط در تاریخچه می‌نشیند)
        doc = copy.deepcopy(self.doc)
        j = next(x for x in doc['joints'] if x['status'] == 'approved')
        # شکستن از مسیر ارجاع: کانال → علامت ثابت (مثل سناریوی شماره‌گذاری
        # اشتباه کارگاه)؛ سوراخ‌های rule=edge/param از قاعده حل می‌شوند پس
        # تغییر خام x بی‌اثر است — ارجاع اشتباه سوراخ است که solve را می‌شکند
        j['a']['hole'] = 'h_m1'
        r_bad, _ = save_revision(self.p, doc, origin='manual')
        with self.assertRaises(RevisionError) as ctx:
            rollback_revision(self.p, r_bad)
        self.assertIn('solve خطا دارد', str(ctx.exception))
        # نسخهٔ فعال همان سالمِ قبلی است — بایت‌به‌بایت
        active = approved_revision(self.p)
        self.assertEqual(active.data, good_data)
        # rollback به نسخهٔ سالم همچنان کار می‌کند
        r3 = rollback_revision(self.p, r1)
        self.assertEqual(r3.origin, 'rollback')

    def test_clear_draft_keeps_approved(self):
        r1, _ = save_revision(self.p, copy.deepcopy(self.doc))
        approve_revision(self.p, r1)
        clear_draft(self.p)
        self.assertIsNone(draft_revision(self.p))
        self.assertEqual(approved_revision(self.p), r1)

    def test_solve_approved_none_without_revision(self):
        self.assertIsNone(solve_approved(self.p))

    def test_bad_document_rejected(self):
        with self.assertRaises(RevisionError):
            save_revision(self.p, {'params': [], 'parts': []})

    def test_foreign_revision_rejected(self):
        other = _product('محصول دیگر')
        r, _ = save_revision(self.p, copy.deepcopy(self.doc))
        with self.assertRaises(RevisionError):
            approve_revision(other, r)
        with self.assertRaises(RevisionError):
            rollback_revision(other, r)


if __name__ == '__main__':
    import unittest
    unittest.main()
