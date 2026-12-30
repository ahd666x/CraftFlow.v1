# -*- coding: utf-8 -*-
"""تست‌های ادغام بوت‌استرپ مجدد — اصلاح حیاتی ۵ (مأموریت §۱۰، تست ۱۵).

اجرای مجدد تحلیل آرشیو نباید اصلاحات دستی کاربر را حذف کند:
- آیتم‌های origin=manual (قطعه/اتصال/سوراخ/نمونه) منتقل می‌شوند.
- تأییدها فقط با تطابق هویت منتقل می‌شوند؛ تغییر محتوا = تعارض
  گزارش‌شده، نه انتقال بی‌صدا.
- نسخهٔ تأییدشده/منتشرشده هرگز جایگزین نمی‌شود؛ نتیجه = پیش‌نویس تازه.
"""

from django.test import TestCase, override_settings

from geometry.core.schema import validate_blueprint
from geometry.services import (approved_revision, bootstrap_product_blueprint,
                               draft_revision, save_revision)

from .test_bootstrap_real import FIX, _product

import copy


@override_settings(DR_SOURCE_DIR=str(FIX / 'dayan32'))
class RebootstrapMergeTest(TestCase):
    def setUp(self):
        self.p = _product(['melamin.CUT', '3mm.CUT'], 'dayan32')
        report, _errors = bootstrap_product_blueprint(self.p)
        self.doc = draft_revision(self.p).data
        self.first_rev_no = draft_revision(self.p).number

    def _reboot(self):
        return bootstrap_product_blueprint(self.p)

    def test_manual_part_survives_rebootstrap(self):
        """قطعهٔ دستی طراح (مثل یک تسمهٔ تزئینی) در بوت‌استرپ مجدد گم نمی‌شود."""
        doc = copy.deepcopy(self.doc)
        doc['parts'].append({
            'id': 'p_trim_manual', 'name': 'تسمهٔ تزئینی', 'role': 'part',
            'qty': 1, 'size': {'L': 300, 'Wd': 40, 'T': 16},
            'holes': [], 'anchor': {'kind': 'loose'},
            'source': {'kind': 'bom'}, 'origin': 'manual',
        })
        save_revision(self.p, doc, origin='manual')
        report, _ = self._reboot()
        new_doc = draft_revision(self.p).data
        self.assertIn('p_trim_manual', [p['id'] for p in new_doc['parts']])
        trim = next(p for p in new_doc['parts'] if p['id'] == 'p_trim_manual')
        self.assertEqual(trim['origin'], 'manual')
        self.assertEqual(trim['name'], 'تسمهٔ تزئینی')
        self.assertEqual(report['merge']['carried']['parts'],
                         ['p_trim_manual'])

    def test_manual_joint_edit_survives_rebootstrap(self):
        """ویرایش دستی اتصال (مثلاً تعویض سوراخ سر) منتقل می‌شود."""
        doc = copy.deepcopy(self.doc)
        j = copy.deepcopy(doc['joints'][0])
        j['id'] = 'j_manual_fix'
        j['origin'] = 'manual'
        j['status'] = 'approved'
        j['desc'] = 'اصلاح دستی طراح'
        doc['joints'][0] = j
        save_revision(self.p, doc, origin='edit')
        report, _ = self._reboot()
        new_doc = draft_revision(self.p).data
        kept = next((q for q in new_doc['joints']
                     if q['id'] == 'j_manual_fix'), None)
        self.assertIsNotNone(kept)
        self.assertEqual(kept['origin'], 'manual')
        self.assertEqual(kept['desc'], 'اصلاح دستی طراح')

    def test_manual_hole_survives_rebootstrap(self):
        """سوراخ دستی روی قطعهٔ موجود منتقل می‌شود (origin=manual)."""
        doc = copy.deepcopy(self.doc)
        part = doc['parts'][0]
        part['holes'].append({
            'k': 'h_manual_grip', 'kind': 'drill', 'face': '6',
            'x': 111, 'y': 222, 'dia': 8, 'depth': 12, 'rule': 'fixed',
            'origin': 'manual',
        })
        save_revision(self.p, doc, origin='edit')
        report, _ = self._reboot()
        new_doc = draft_revision(self.p).data
        part2 = next(q for q in new_doc['parts']
                     if q['id'] == part['id'])
        hole = next((h for h in part2['holes']
                     if h.get('k') == 'h_manual_grip'), None)
        self.assertIsNotNone(hole)
        self.assertEqual(hole['origin'], 'manual')
        self.assertEqual(hole['x'], 111)

    def test_approval_carries_on_identical_content_only(self):
        """تأیید آیتم فقط با تطابق هویت منتقل می‌شود؛ تغییر محتوا = تعارض."""
        # طراح وادارِ پیشنهادی (barcode_family) را تأیید می‌کند
        doc = copy.deepcopy(self.doc)
        part = next(p for p in doc['parts'] if p.get('role') == 'panel_v')
        part['status'] = 'approved'
        for h in part['holes']:
            h['status'] = 'approved'
        for j in doc['joints']:
            if part['id'] in (j['a']['part'], j['b']['part']):
                j['status'] = 'approved'
        save_revision(self.p, doc, origin='item_ok')
        # بوت‌استرپ مجدد: محتوای همان وادار از آرشیو همان است → تأیید
        # منتقل می‌شود (بدون نیاز به تأیید مجدد)
        report, _ = self._reboot()
        new_doc = draft_revision(self.p).data
        part2 = next(p for p in new_doc['parts'] if p['id'] == part['id'])
        self.assertEqual(part2['status'], 'approved')

    def test_rebootstrap_conflict_reported_when_content_changes(self):
        """اگر محتوای آیتمِ تأییدشده در تحلیل تازه عوض شده باشد، تأیید
        بی‌صدا منتقل نمی‌شود — تعارض گزارش می‌شود."""
        doc = copy.deepcopy(self.doc)
        part = next(p for p in doc['parts'] if p.get('role') == 'panel_v')
        part['status'] = 'approved'
        for h in part['holes']:
            h['status'] = 'approved'
        for j in doc['joints']:
            if part['id'] in (j['a']['part'], j['b']['part']):
                j['status'] = 'approved'
        save_revision(self.p, doc, origin='item_ok')
        # ادعای تأییدِ سوراخ با مختصات جابه‌جاشده — بوت‌استرپ تازه همان
        # مختصات آرشیو را می‌آورد؛ انتقال تأیید روی محتوای متفاوت
        # نباید بی‌صدا انجام شود
        base = copy.deepcopy(draft_revision(self.p).data)
        part2 = next(p for p in base['parts'] if p['id'] == part['id'])
        part2['holes'][0]['x'] = 777
        save_revision(self.p, base, origin='edit')
        report, _ = self._reboot()
        merge = report.get('merge') or {}
        self.assertTrue(any(c['kind'] == 'hole'
                            for c in merge.get('conflicts', [])))

    def test_rebootstrap_never_touches_approved(self):
        """نسخهٔ تأییدشده با بوت‌استرپ مجدد جایگزین نمی‌شود (§۱۰-۷)."""
        from geometry.dbtests._helpers import approve_all_blueprint_items
        approve_all_blueprint_items(self.p)
        approved_data = copy.deepcopy(approved_revision(self.p).data)
        self._reboot()
        self.assertEqual(approved_revision(self.p).data, approved_data)
        # نتیجهٔ بوت‌استرپ = پیش‌نویس تازه (نه نسخهٔ فعال)
        self.assertIsNotNone(draft_revision(self.p))

    def test_merged_doc_is_valid(self):
        doc = copy.deepcopy(self.doc)
        doc['parts'].append({
            'id': 'p_trim_manual', 'name': 'تسمه', 'role': 'part',
            'qty': 1, 'size': {'L': 300, 'Wd': 40, 'T': 16},
            'holes': [], 'anchor': {'kind': 'loose'},
            'source': {'kind': 'bom'}, 'origin': 'manual',
        })
        save_revision(self.p, doc, origin='manual')
        self._reboot()
        _, errors = validate_blueprint(draft_revision(self.p).data)
        self.assertEqual(errors, [])
