# -*- coding: utf-8 -*-
"""تست یکپارچگی استودیو با موتور هندسی (فاز ۲ — گام آخر).

اثبات می‌شود:
- صفحهٔ استودیو برای محصولِ نقشه‌دار از solve بازنگری تغذیه می‌شود
  (نه از تحلیل لحظه‌ای آرشیو) — یک منبع حقیقت؛
- پیلود نقشه با پیلود r55 هم‌پایه است (برابری مکان‌ها/فاصله‌ها)؛
- دکمه‌های بوت‌استرپ/تأیید/بازگشت کار می‌کنند و مسیرهای قدیمی برای
  محصول بی‌نقشه دست‌نخورده‌اند.
"""

import copy
import json
from pathlib import Path

from django.test import TestCase, override_settings
from django.urls import reverse

from geometry.core.solve import solve
from geometry.payload import blueprint_studio_payload
from geometry.services import (approve_revision, bootstrap_product_blueprint,
                               draft_revision, approved_revision,
                               rollback_revision, save_revision)
from product.drill_archive import archive_payload
from product.models import Product

FIX = Path(__file__).resolve().parents[2] / 'product' / 'tests' / 'fixtures' / 'drill'


def _product(cut_names, sample, slug):
    from product.cut_import import materialize_cutlists, parse_cutlist
    from product.models import ProductCategory
    cat, _ = ProductCategory.objects.get_or_create(name='هندسه-صفحه')
    p = Product.objects.create(name=f'صفحه {sample}', category=cat, slug=slug)
    cls = []
    for name in cut_names:
        r = parse_cutlist(name, (FIX / sample / name).read_bytes())
        cls.extend(r if isinstance(r, list) else [r])
    materialize_cutlists(p, cls)
    return p


def _fresh_state(p):
    """وضعیت تازهٔ موتور از DB — نمونهٔ قدیمی محصول کش geometry_def دارد."""
    from geometry.models import ProductDefinition
    from product.models import Product
    fresh = Product.objects.get(pk=p.pk)
    defn = ProductDefinition.objects.get(product_id=p.pk)
    return fresh, defn


def _admin(client):
    from django.contrib.auth.models import User
    u = User.objects.create_superuser('geo_admin', 'g@b.c', 'x')
    client.force_login(u)
    return u


@override_settings(DR_SOURCE_DIR=str(FIX / 'laundry'))
class StudioBlueprintModeTest(TestCase):
    """محصول نقشه‌دار: صحنه از سند می‌آید؛ مسیر آرشیو خاموش است."""

    def setUp(self):
        self.p = _product(['melamin.CUT'], 'laundry', 'studio-laundry')
        _admin(self.client)

    def _get(self):
        return self.client.get(reverse('product_assemble_studio',
                                       args=[self.p.pk]))

    def test_without_blueprint_legacy_path(self):
        """قبل از بوت‌استرپ: مسیر قدیمی فعّال + کارت ورود موتور دیده می‌شود
        (r66 — پیش از این دکمهٔ شروع از صفحه مخفی بود)."""
        r = self._get()
        self.assertEqual(r.status_code, 200)
        html = r.content.decode()
        self.assertIn('موتور هندسی محصول', html)      # کارت ورود
        self.assertIn('ساخت نقشه از آرشیو', html)      # دکمهٔ بوت‌استرپ
        self.assertIn('geo-intro-card', html)
        self.assertIn('تحلیل آرشیو سوراخکاری', html)    # مسیر قدیمی فعّال
        self.assertIn('id="drill-save"', html)         # ویرایشگر قدیمی باز

    def test_after_bootstrap_page_uses_blueprint(self):
        bootstrap_product_blueprint(self.p)
        r = self._get()
        self.assertEqual(r.status_code, 200)
        html = r.content.decode()
        self.assertIn('موتور هندسی محصول', html)
        self.assertIn('پیش‌نویس بازنگری', html)
        # کارت تحلیل آرشیو خاموش — دیگر تحلیل لحظه‌ای نمایش داده نمی‌شود
        self.assertNotIn('تحلیل آرشیو سوراخکاری', html)
        # ویرایشگر قدیمی در حالت نقشه قفل است
        self.assertIn('حالت نقشه — ویرایش از طریق بازنگری', html)
        self.assertNotIn('id="drill-save"', html)

    def test_blueprint_payload_matches_r55(self):
        """پیلود نقشه هم‌پایهٔ r55: مکان/اندازهٔ پنل‌ها و فاصلهٔ اتصال‌ها."""
        bootstrap_product_blueprint(self.p)
        rev = draft_revision(self.p)
        payload = blueprint_studio_payload(self.p, solve(rev.data), rev)
        self.assertIsNotNone(payload)
        self.assertEqual(payload['family'], 'blueprint')
        arc = archive_payload(self.p)
        by_name = {pn['name']: pn for pn in arc['panels']}
        self.assertEqual(len(payload['panels']), len(arc['panels']))
        for panel in payload['panels']:
            ref = by_name[panel['name']]
            for k in range(3):
                self.assertAlmostEqual(panel['pos'][k], ref['pos'][k], places=1)
                self.assertAlmostEqual(panel['size'][k], ref['size'][k], places=1)
        arc_d = sorted(round(c['status']['dist_mm'], 1)
                       for c in arc['connections'])
        bp_d = sorted(round(c['status']['dist_mm'], 1)
                      for c in payload['connections'])
        self.assertEqual(bp_d, arc_d)
        # شناسه‌های نمایشی عددی (قرارداد کارگاه)
        self.assertTrue(all(c['id'].isdigit() for c in payload['connections']))

    def test_bootstrap_button_creates_draft(self):
        r = self.client.post(reverse('product_geometry_bootstrap',
                                     args=[self.p.pk]))
        self.assertEqual(r.status_code, 302)
        self.assertIsNotNone(draft_revision(self.p))

    def test_approve_button_blocked_with_ambiguous_items(self):
        """الزام §۱۲: بوت‌استرپ dayan32 آیتم مبهم دارد → دکمهٔ تأیید بدون
        اورراید رد می‌شود؛ تأیید آیتم‌ها (جریان ویرایشگر) گره را باز می‌کند."""
        with override_settings(DR_SOURCE_DIR=str(FIX / 'dayan32')):
            p = _product(['melamin.CUT', '3mm.CUT'], 'dayan32',
                         'studio-dayan-gate')
            bootstrap_product_blueprint(p)
            r = self.client.post(reverse('product_geometry_approve',
                                         args=[p.pk]))
            self.assertEqual(r.status_code, 302)
            _f, defn = _fresh_state(p)
            self.assertIsNone(defn.approved)          # گرهٔ آیتم مبهم
            msgs = [str(m) for m in r.wsgi_request._messages]
            self.assertTrue(any('تأیید ممکن نیست' in m for m in msgs), msgs)
            # جریان واقعی طراح: تأیید همهٔ آیتم‌ها از ویرایشگر → فعال‌سازی
            from geometry.dbtests._helpers import approve_all_blueprint_items
            approve_all_blueprint_items(p)
            r2 = self.client.post(reverse('product_geometry_approve',
                                          args=[p.pk]))
            self.assertEqual(r2.status_code, 302)
            _f2, defn2 = _fresh_state(p)
            self.assertIsNotNone(defn2.approved)
            self.assertEqual(defn2.status, 'approved')

    def test_approve_button_activates(self):
        bootstrap_product_blueprint(self.p)
        # r87: دادهٔ واقعی لباسشویی بازهٔ مرزی دارد؛ جریان واقعی طراح =
        # اوررایدِ دارای دلیل (فرم همان چیزی را می‌فرستد که UI می‌گیرد)
        r = self.client.post(reverse('product_geometry_approve',
                                     args=[self.p.pk]),
                             {'override_reason': 'بازهٔ کارگاهی پذیرفته شد'})
        self.assertEqual(r.status_code, 302)
        fresh, defn = _fresh_state(self.p)
        self.assertIsNotNone(defn.approved)
        self.assertEqual(defn.status, 'approved')
        # پیام موفقیت
        msgs = [str(m) for m in r.wsgi_request._messages]
        self.assertTrue(any('تأیید' in m for m in msgs))
        # و رویداد ممیزی ثبت شد — r89: با بازهٔ فروشِ از-نیازِ سند، لباسشویی
        # دیگر مرزی نمی‌شکند → رویداد «approve» ساده؛ اگر طراح بازهٔ خراب
        # پذیرفته باشد همان «approve_override» با دلیل. هر دو رد ممیزی‌اند.
        from geometry.models import ApprovalEvent
        self.assertTrue(ApprovalEvent.objects.filter(
            definition=defn,
            action__in=('approve', 'approve_override')).exists())

    def test_approve_refused_when_solve_broken(self):
        """اتصال تأییدشدهٔ شکسته → تأیید از UI هم رد می‌شود (الزام §۴)."""
        bootstrap_product_blueprint(self.p)
        doc = copy.deepcopy(draft_revision(self.p).data)
        approve_revision(self.p,              # نسخهٔ سالم تأیید شد
                         override_reason='بازهٔ کارگاهی پذیرفته شد')
        # پیش‌نویس تازه با اتصال معیوبِ «تأییدشده»
        j = next(x for x in doc['joints'] if x['status'] == 'approved')
        a_part = next(q for q in doc['parts'] if q['id'] == j['a']['part'])
        hole = next(h for h in a_part['holes'] if h['k'] == j['a']['hole'])
        hole['x'] = float(hole['x']) + 30     # کانال ۳۰میلی جابه‌جا = شکست
        save_revision(self.p, doc, origin='manual')
        r = self.client.post(reverse('product_geometry_approve',
                                     args=[self.p.pk]))
        self.assertEqual(r.status_code, 302)
        # نسخهٔ تأییدشدهٔ قبلی هنوز فعال است — پیش‌نویس معیوب رد شد
        self.assertEqual(approved_revision(self.p).origin, 'bootstrap')
        self.assertEqual(
            len(approved_revision(self.p).data['joints']),
            len([x for x in doc['joints']]))

    def test_rollback_button_scenario16(self):
        """سناریوی ۱۶: بازگشت به نسخهٔ قبلی از UI — تاریخچه دست‌نخورده."""
        from geometry.services import get_definition
        bootstrap_product_blueprint(self.p)
        rev1 = draft_revision(self.p)
        # r87: بازهٔ مرزی دادهٔ واقعی → پذیرش آگاهانه با دلیل (ممیزی)
        approve_revision(self.p, rev1,
                         override_reason='بازهٔ کارگاهی پذیرفته شد')
        doc = copy.deepcopy(rev1.data)
        doc['params'][0]['expr'] = float(doc['params'][0]['expr']) + 10
        save_revision(self.p, doc, origin='edit')
        approve_revision(self.p, draft_revision(self.p),
                         override_reason='بازهٔ کارگاهی پذیرفته شد')
        self.assertEqual(approved_revision(self.p).number, 2)
        r = self.client.post(reverse('product_geometry_rollback', args=[self.p.pk]),
                             {'rev': '1'})
        self.assertEqual(r.status_code, 302)
        fresh, defn = _fresh_state(self.p)
        active = defn.approved
        self.assertEqual(active.origin, 'rollback')
        self.assertEqual(active.parent.number, 1)
        # دادهٔ فعال = دادهٔ نسخهٔ ۱؛ هر سه بازنگری در تاریخچه‌اند
        self.assertEqual(active.data['params'][0]['expr'],
                         rev1.data['params'][0]['expr'])
        self.assertEqual(defn.revisions.count(), 3)

    def test_draft_clear_button(self):
        bootstrap_product_blueprint(self.p)
        approve_revision(self.p,
                         override_reason='بازهٔ کارگاهی پذیرفته شد')
        r = self.client.post(reverse('product_geometry_draft_clear',
                                     args=[self.p.pk]))
        self.assertEqual(r.status_code, 302)
        fresh, defn = _fresh_state(self.p)
        self.assertIsNotNone(defn.approved)
        self.assertIsNone(defn.draft)

    def test_geometry_mode_hides_legacy_recipe_editor(self):
        """§۶ مأموریت: در حالت نقشه، تب «رسپی پارامتریک» و دکمهٔ «ذخیرهٔ
        رسپی» وجود ندارند — دو ویرایشگر مستقل برای یک محصول ممنوع است."""
        bootstrap_product_blueprint(self.p)
        r = self._get()
        self.assertEqual(r.status_code, 200)
        html = r.content.decode()
        self.assertNotIn('data-tab="recipe"', html)
        self.assertNotIn('id="btn-save"', html)
        self.assertNotIn('id="tab-recipe"', html)
        self.assertIn('id="tab-geo"', html)           # ویرایشگر واقعی هست
        # POST ذخیرهٔ رسپی قدیمی هم رد می‌شود (نه فقط فرم پنهان است)
        r2 = self.client.post(
            reverse('product_assemble_studio', args=[self.p.pk]),
            data=json.dumps({'recipe': {'params': [], 'parts': []}}),
            content_type='application/json')
        self.assertEqual(r2.status_code, 409)
        self.assertFalse(r2.json()['ok'])
        self.p.refresh_from_db()
        self.assertIsNone(self.p.model3d_recipe)
        # محصول قدیمی: هر دو سر جای خودشان
        p2 = self._legacy_product()
        r3 = self.client.get(
            reverse('product_assemble_studio', args=[p2.pk]))
        html3 = r3.content.decode()
        self.assertIn('data-tab="recipe"', html3)
        self.assertIn('id="btn-save"', html3)

    def test_geometry_mode_js_runtime_guards(self):
        """خطای شمارهٔ ۱ ممیزی: در حالت نقشه دکمه‌های ویرایشگر قدیمی نیستند،
        پس بایندهای drillstudio.js باید گارد داشته باشند (TypeError قبلی کل
        ماژول را می‌کشت و صحنه رندر نمی‌شد). این تست تلهٔ رگرسیون است؛
        اثبات کامل runtime با مرورگر headless در r67 اجرا شد (صفر خطای
        کنسول + ۱۷ آیتم لیست اتصال‌ها = اجرای کامل ماژول).
        """
        from pathlib import Path
        bootstrap_product_blueprint(self.p)
        r = self._get()
        html = r.content.decode()
        self.assertIn('window.__GEOMETRY_MODE__ = true', html)
        self.assertNotIn('id="drill-save"', html)          # دکمه حذف شده
        self.assertIn('drillstudio.js?v=', html)            # کش‌شکن حاضر
        js = Path('static/model3d/drillstudio.js').read_text(encoding='utf-8')
        self.assertIn("const saveBtnEl = document.getElementById('drill-save')",
                      js)
        self.assertIn('if (saveBtnEl)', js)                 # گارد ذخیره
        self.assertIn('if (resetBtnEl)', js)                 # گارد بازنشانی
        # در حالت قدیمی: پرچم false و دکمه‌ها حاضر
        p2 = self._legacy_product()
        r2 = self.client.get(
            reverse('product_assemble_studio', args=[p2.pk]))
        html2 = r2.content.decode()
        self.assertIn('window.__GEOMETRY_MODE__ = false', html2)
        self.assertIn('id="drill-save"', html2)

    def _legacy_product(self):
        from product.models import ProductCategory
        cat, _ = ProductCategory.objects.get_or_create(name='هندسه-قدیمی')
        p2 = Product.objects.create(name='قدیمی', category=cat,
                                    slug='studio-legacy-js', drill_family='dayan32',
                                    length=32, width=60, height=200)
        return p2

    def test_legacy_drill_family_product_unaffected(self):
        """محصول دایان۳۲ (drill_family) بدون نقشه: پیلود همان r53 است؛
        کارت ورود موتور فقط پیشنهادِ شروع است و چیزی را جابه‌جا نمی‌کند."""
        self.p.drill_family = 'dayan32'
        self.p.length, self.p.width, self.p.height = 32, 60, 200
        self.p.save()
        r = self._get()
        self.assertEqual(r.status_code, 200)
        html = r.content.decode()
        self.assertIn('window.__DRILL_FAMILY__ = "dayan32"', html)
        self.assertIn('geo-intro-card', html)          # پیشنهاد شروع (r66)


@override_settings(DR_SOURCE_DIR=str(FIX / 'dayan32'))
class PublishFlowTest(TestCase):
    """الزام §۲: انتشار فقط از نسخهٔ تأییدشده؛ خروج آزاد (بدون حذف نقشه)؛
    هر دو اقدام در ApprovalEvent با کاربر/زمان ثبت می‌شوند."""

    def setUp(self):
        self.p = _product(['melamin.CUT', '3mm.CUT'], 'dayan32',
                         'studio-publish')
        bootstrap_product_blueprint(self.p)
        _admin(self.client)

    def _events(self):
        from geometry.models import ApprovalEvent
        return list(ApprovalEvent.objects.filter(
            definition__product=self.p).order_by('id'))

    def test_publish_requires_approved_revision(self):
        """فقط-پیش‌نویس: انتشار از هر دو درِ استودیو و صفحهٔ ساخت رد می‌شود."""
        r = self.client.post(reverse('product_geometry_publish',
                                     args=[self.p.pk]), {'on': '1'})
        self.assertEqual(r.status_code, 302)
        self.p.refresh_from_db()
        self.assertFalse(self.p.model3d_enabled)
        r2 = self.client.post(reverse('product_model3d_toggle',
                                      args=[self.p.pk]))
        self.p.refresh_from_db()
        self.assertFalse(self.p.model3d_enabled)
        msgs = [str(m) for m in r2.wsgi_request._messages]
        self.assertTrue(any('انتشار ممکن نیست' in m for m in msgs), msgs)

    def test_publish_after_approval_then_unpublish(self):
        from geometry.dbtests._helpers import approve_all_blueprint_items
        approve_all_blueprint_items(self.p)
        r = self.client.post(reverse('product_geometry_publish',
                                     args=[self.p.pk]), {'on': '1'})
        self.assertEqual(r.status_code, 302)
        self.p.refresh_from_db()
        self.assertTrue(self.p.model3d_enabled)
        # خروج از فروشگاه: نقشه سر جایش می‌ماند
        r2 = self.client.post(reverse('product_geometry_publish',
                                      args=[self.p.pk]), {'on': '0'})
        self.assertEqual(r2.status_code, 302)
        self.p.refresh_from_db()
        self.assertFalse(self.p.model3d_enabled)
        self.assertIsNotNone(approved_revision(self.p))
        # رویدادها: publish + unpublish ثبت شدند
        acts = [e.action for e in self._events()]
        self.assertIn('publish', acts)
        self.assertIn('unpublish', acts)

    def test_approved_but_unpublished_status_shown(self):
        """سناریوی ۳ مأموریت: تأییدشده اما منتشرنشده — استودیو وضعیت را
        درست نشان می‌دهد و دکمهٔ انتشار فعال است (§۲)."""
        from geometry.dbtests._helpers import approve_all_blueprint_items
        approve_all_blueprint_items(self.p)
        r = self._studio_page()
        html = r.content.decode()
        self.assertIn('تأییدشده اما منتشرنشده', html)
        self.assertIn('انتشار در فروشگاه', html)
        self.assertNotIn('خروج از فروشگاه', html)
        # پس از انتشار، وضعیت و دکمه برعکس می‌شوند
        self.client.post(reverse('product_geometry_publish',
                                 args=[self.p.pk]), {'on': '1'})
        html2 = self._studio_page().content.decode()
        self.assertIn('منتشرشده در فروشگاه', html2)
        self.assertIn('خروج از فروشگاه', html2)

    def test_preview_reports_extreme_size_warnings(self):
        """الزام §۷: بررسی نتیجه در ابعاد حداقل/حداکثر — پیش‌نمایش
        هشدارِ نقشهٔ مرزی‌شکن را می‌دهد و نقشهٔ سالم بی‌هشدار است.

        r89: بازهٔ فروش از نیازهای خود سند ساخته می‌شود (کمینهٔ H=۱۹۰۰
        برای لباسشویی چون سوراخ ثابت درب بالای بدنه است) — در این بازه
        مرزی شکسته نمی‌شود و هشداری نیست؛ برای اثبات همین سازوکار، بازهٔ
        مصنوعیِ خراب (کمینهٔ ۱۰۰) می‌گذاریم و هشدار را می‌بینیم."""
        bootstrap_product_blueprint(self.p)
        from geometry.services import draft_revision, preview_blueprint
        doc = draft_revision(self.p).data
        solved, errs = preview_blueprint(self.p, doc)
        self.assertEqual(errs, [])
        self.assertTrue(solved['ok'])
        # بازهٔ سالمِ از-نیازِ سند: هشدار مرزی نمی‌دهد
        self.assertFalse([w for w in solved['warnings'] if 'کمینه' in w],
                         solved['warnings'])
        # بازهٔ مصنوعیِ زیرِ نیاز سند: همان هشدار §۷ ظاهر می‌شود
        import copy
        doc2 = copy.deepcopy(doc)
        for p in doc2.get('params') or []:
            if p.get('body') == 'H':
                p['min'] = 100
        solved2, errs2 = preview_blueprint(self.p, doc2)
        self.assertEqual(errs2, [])
        self.assertTrue(solved2['ok'])
        self.assertTrue(any('کمینه' in w or 'بیشینه' in w
                            for w in solved2['warnings']),
                        solved2['warnings'])

    def _studio_page(self):
        return self.client.get(reverse('product_assemble_studio',
                                       args=[self.p.pk]))

    def test_publish_pins_revision_until_republish(self):
        """r83 (ایراد ۱ بازبینی): تأیید نسخهٔ جدید، نمایش فروشگاه را بی‌اجازه
        عوض نمی‌کند — فروشگاه فقط نسخهٔ «منتشرشده» (پین‌شده) را می‌خواند؛
        جابه‌جایی فقط با انتشار مجدد صریح."""
        import copy as _copy
        from geometry.dbtests._helpers import approve_all_blueprint_items
        from geometry.services import (approved_revision, draft_revision,
                                        published_revision, save_revision,
                                        set_published)
        approve_all_blueprint_items(self.p)
        set_published(self.p, True)
        pub1 = published_revision(self.p)
        self.assertEqual(pub1.number, approved_revision(self.p).number)
        self.assertEqual(self.p.model3d_enabled, True)
        # نسخهٔ تأییدشدهٔ جدید (ویرایش H)
        doc = _copy.deepcopy(draft_revision(self.p).data)
        for prm in doc['params']:
            if prm.get('body') == 'H':
                prm['expr'] = 2400
        save_revision(self.p, doc, origin='edit')
        approve_all_blueprint_items(self.p)   # آیتم‌ها سالم‌اند؛ فعال‌سازی
        self.assertGreater(approved_revision(self.p).number, pub1.number)
        # فروشگاه همچنان نسخهٔ پین‌شدهٔ قبلی را می‌خواند
        self.assertEqual(published_revision(self.p).pk, pub1.pk)
        r = self.client.get(
            reverse('product_model3d_json', args=[self.p.slug]))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()['revision'], pub1.number)
        self.assertEqual(r.json()['bounds']['h'], 2000.0)
        # انتشار مجدد صریح → نسخهٔ جدید در فروشگاه
        self.client.post(reverse('product_geometry_publish',
                                 args=[self.p.pk]), {'on': '1'})
        r2 = self.client.get(
            reverse('product_model3d_json', args=[self.p.slug]))
        self.assertEqual(r2.json()['revision'],
                         approved_revision(self.p).number)
        self.assertEqual(r2.json()['bounds']['h'], 2400.0)

    def test_publish_pins_survive_unpublish_reenable(self):
        """خروج و فعال‌سازی مجدد (toggle): همان نسخهٔ پین‌شده نمایش می‌یابد،
        نه بی‌اجازه نسخهٔ تأییدشدهٔ تازه."""
        from geometry.dbtests._helpers import approve_all_blueprint_items
        from geometry.services import (approved_revision,
                                        published_revision, set_published)
        approve_all_blueprint_items(self.p)
        set_published(self.p, True)
        pub1 = published_revision(self.p).pk
        # خروج از فروشگاه
        self.client.post(reverse('product_geometry_publish',
                                 args=[self.p.pk]), {'on': '0'})
        self.p.refresh_from_db()
        self.assertFalse(self.p.model3d_enabled)
        # تأیید نسخهٔ جدید در زمان خاموشی
        from geometry.services import RevisionError, approve_revision, \
            draft_revision, save_revision
        import copy as _copy
        doc = _copy.deepcopy(draft_revision(self.p).data)
        for prm in doc['params']:
            if prm.get('body') == 'H':
                prm['expr'] = 2600
        save_revision(self.p, doc, origin='edit')
        approve_all_blueprint_items(self.p)
        # فعال‌سازی مجدد از toggle (repin=False) → همان پین قبلی
        self.client.post(reverse('product_model3d_toggle',
                                 args=[self.p.pk]))
        from product.models import Product
        fresh = Product.objects.get(pk=self.p.pk)
        self.assertTrue(fresh.model3d_enabled)
        self.assertEqual(published_revision(fresh).pk, pub1)

    def test_unpublish_works_without_approval(self):
        """محصول منتشرشدهٔ بدون تأیید (وضعیت تاریخی): خروج آزاد است."""
        self.p.model3d_enabled = True
        self.p.save(update_fields=['model3d_enabled'])
        r = self.client.post(reverse('product_geometry_publish',
                                     args=[self.p.pk]), {'on': '0'})
        self.assertEqual(r.status_code, 302)
        self.p.refresh_from_db()
        self.assertFalse(self.p.model3d_enabled)

    def test_approve_override_logs_event(self):
        """اورراید §۱۲: تأیید با آیتم مبهم + دلیل → رویداد ثبت می‌شود."""
        from django.contrib.auth.models import User
        from geometry.services import approve_revision, draft_revision
        from geometry.models import ApprovalEvent
        u = User.objects.create_user('overrider')
        rev = approve_revision(self.p, draft_revision(self.p), user=u,
                                override_reason='دلیل تست اورراید')
        ev = ApprovalEvent.objects.filter(
            definition__product=self.p, action='approve_override').first()
        self.assertIsNotNone(ev)
        self.assertEqual(ev.revision_id, rev.pk)
        self.assertEqual(ev.note, 'دلیل تست اورراید')
        self.assertEqual(ev.user.username, 'overrider')

    def test_approve_without_override_rejected(self):
        from geometry.services import (RevisionError, approve_revision,
                                        draft_revision)
        with self.assertRaises(RevisionError) as ctx:
            approve_revision(self.p, draft_revision(self.p))
        self.assertIn('proposed', str(ctx.exception))
        self.assertIsNone(approved_revision(self.p))


    def test_geoeditor_rename_highlight_drag_present(self):
        """§۹ rename سوراخ + §۷ هایلایت خطای فیلد + §۸ درگ سه‌بعدی —
        ساختار ویرایشگر (geoeditor.js v8)."""
        js = Path('static/model3d/geoeditor.js').read_text(encoding='utf-8')
        # §۹: تغییر کنترل‌شدهٔ شناسهٔ سوراخ + به‌روزرسانی ارجاع اتصال
        # (r84: فهرست سوراخ‌های سر اتصال هم به‌روز می‌شود)
        self.assertIn('function _renameHole', js)
        self.assertIn('j[side].hole === oldK', js)       # ارجاع اتصال
        self.assertIn('j[side].holes.indexOf(oldK)', js)  # فهرست سر (r84)
        self.assertIn("kRe = /^[a-z][a-z0-9_]{0,31}$/", js)  # قالب شناسه
        self.assertIn('تکراری است', js)                  # یکتایی
        # §۷: هایلایت خطای فیلد — data-err-where + is-invalid
        self.assertIn('function applyErrorHighlights', js)
        self.assertIn("data-err-where", js)
        self.assertIn("'is-invalid'", js)
        self.assertIn('lastErrors = state.schema_errors', js)
        # §۸: درگ سه‌بعدی — نوشتن روی سند هندسی، نه فقط مدل نمایشی
        self.assertIn('function _writeDragToDoc', js)
        self.assertIn('setFromNormalAndCoplanarPoint', js)
        self.assertIn('controls.enabled = false', js)
        self.assertIn('anchor.pos', js)
        # قواعد لنگر در درگ: side/loose جابه‌جایی دستی ندارند
        self.assertIn('side: [],', js)
        self.assertIn('loose: [],', js)
        self.assertIn('joint: [\'x\', \'z\']', js)
        # r86 (ایراد ۶ بازبینی): ذخیرهٔ هم‌زمان — مبنای ویرایش ارسال و
        # 409 در UI مدیریت می‌شود
        self.assertIn('base_revision: state.revision', js)
        self.assertIn("r.status === 409", js)
        # r83: نوار وضعیت هم سوراخ‌های مبهم را می‌شمارد (گرهٔ تأیید) —
        # v2 (فاز ۲): شمارندهٔ مشترک، نمونه‌ها و سوراخ‌های سطح نمونه هم
        self.assertIn('function _pendingDocCount', js)
        self.assertIn('it.extra_holes', js)
        # فاز ۲ (اصلاح حیاتی ۱ در UI): انتخاب/ویرایش سطح نمونه + حفرهٔ واقعی
        self.assertIn('function resolveBid', js)
        self.assertIn('function selectInstance', js)
        self.assertIn('data-geo-inst=', js)
        self.assertIn('function renderInstanceEditor', js)
        self.assertIn('CylinderGeometry', js)          # حفرهٔ واقعی نه کره
        self.assertIn('TorusGeometry', js)             # حلقهٔ ورود سوراخ
        # §۵: نوع وابستگی سوراخ قابل انتخاب و مقدار آن قابل ویرایش است
        self.assertIn("data-hf=\"rule\"", js)
        self.assertIn('data-hf="ref.dist"', js)
        self.assertIn("data-hf=\"ref.joint\"", js)
        self.assertIn("data-hf=\"ref.part\"", js)
        # حالت عبوری/کور در ردیف سوراخ دیده می‌شود
        self.assertIn('عبوری', js)
        self.assertIn('کور', js)

    def test_geoeditor_wireframe_overlay_present(self):
        """r88 (ایراد ۵ بازبینی): روکش مدل ظاهری، مشِ واقعی را می‌کشد.

        اگر نگاشت وایرفریم داشته باشد، رئوس/یال‌های ذخیره‌شده رندر
        می‌شوند؛ وگرنه باکس مرزی (مؤلفهٔ سقف‌خورده)."""
        js = Path('static/model3d/geoeditor.js').read_text(encoding='utf-8')
        self.assertIn("c.wire?.v?.length", js)      # مش واقعی مقدم است
        self.assertIn('new THREE.BufferAttribute(pts, 3)', js)

    def test_rename_hole_via_revision_api(self):
        """رفتار §۹ در سطح موتور: تغییر شناسهٔ سوراخ با به‌روزرسانی ارجاع
        اتصال، در solve سالم می‌ماند و به‌عنوان بازنگری ذخیره می‌شود."""
        from geometry.services import (approved_revision, draft_revision,
                                       save_revision)
        from geometry.tests._fixtures import cabinet_approved
        from product.models import Product, ProductCategory
        cat, _ = ProductCategory.objects.get_or_create(name='هندسه-بازنویسی')
        p2 = Product.objects.create(name='بازنویسی', category=cat,
                                    slug='geo-rename-hole')
        save_revision(p2, cabinet_approved(), 'bootstrap')
        doc = draft_revision(p2).data
        # سوراخ h1 از وادار چپ در اتصال j1 ارجاع شده — تغییر کنترل‌شده:
        j1 = next(j for j in doc['joints'] if j['id'] == 'j1')
        old_hole = j1['a']['hole']
        side = next(q for q in doc['parts'] if q['id'] == j1['a']['part'])
        self.assertIn(old_hole, [h['k'] for h in side['holes']])
        for h in side['holes']:
            if h['k'] == old_hole:
                h['k'] = 'h_karxane'
        j1['a']['hole'] = 'h_karxane'      # ارجاع هم‌زمان به‌روز شد
        rev, errs = save_revision(p2, doc, 'edit')
        self.assertEqual(errs, [])
        from geometry.core.solve import solve
        res = solve(doc)
        self.assertTrue(res['ok'], res['errors'])
        self.assertTrue(all(j['ok'] for j in res['joints']),
                        'بازنویسی ارجاع اتصال، جفت‌شدن را حفظ نکرد')
        # نسخهٔ تأییدشده‌ای وجود ندارد — فقط پیش‌نویس تازه ساختیم
        self.assertEqual(approved_revision(p2), None)

    def test_geoeditor_ui_panels_present(self):
        """§۹ مأموریت — ساختار رابط ویرایشگر:
        جست‌وجو/فیلتر قطعه‌ها، گروه‌بندی و هایلایت پارامترها، نوار وضعیت."""
        bootstrap_product_blueprint(self.p)
        r = self.client.get(reverse('product_assemble_studio',
                                    args=[self.p.pk]))
        html = r.content.decode()
        # پنل قطعات: جست‌وجو + فیلتر نقش + فیلتر وضعیت
        self.assertIn('id="geo-parts-search"', html)
        self.assertIn('id="geo-parts-role"', html)
        self.assertIn('id="geo-parts-status"', html)
        self.assertIn('فقط تأییدنشده', html)
        # نوار وضعیت: انتخاب/solve/revision/انتشار/مبهم/dirty
        for bid in ['geo-sb-select', 'geo-sb-rev', 'geo-sb-solve',
                    'geo-sb-pending', 'geo-sb-params', 'geo-sb-dirty',
                    'geo-sb-pub']:
            self.assertIn(f'id="{bid}"', html, bid)
        self.assertIn('geo-statusbar', html)
        # وضعیت انتشار برای JS نوار وضعیت
        self.assertIn('window.__GEO_PUB_STATE__', html)
        js = Path('static/model3d/geoeditor.js').read_text(encoding='utf-8')
        self.assertIn('function updateStatusBar', js)
        self.assertIn('function changedParams', js)
        self.assertIn('function _filteredParts', js)
        self.assertIn('function wirePartsFilter', js)
        # گروه‌بندی پارامترها: بدنه جدا از وابسته‌ها
        self.assertIn('پارامترهای بدنه', js)
        self.assertIn('پارامترهای وابسته', js)
        self.assertIn('geo-param-changed', js)   # هایلایت ویرایش‌شده
        # پنل اتصال‌ها: وضعیت سلامت (سالم/خراب + فاصله) و سوراخ هر دو سر
        self.assertIn('geo-joint-editor', html)
        self.assertIn('خراب', js)               # نشانگر اتصال خراب
        self.assertIn('fillHoles', js)          # dropdown سوراخ هر طرف

    def test_geoeditor_full_editing_present(self):
        """ساختار ویرایشگر هندسی (§۷–§۹): ویرایش پارامترها (کلید/حدود/
        گام/واحد/visible/بدنه/شمارش)، ابعاد و نقش قطعه، سوراخ‌ها و ساخت/
        حذف اتصال — در حالت نقشه همه از بازنگری‌ها ذخیره می‌شوند."""
        js = Path('static/model3d/geoeditor.js').read_text(encoding='utf-8')
        # §۷ — پارامترها
        for needle in ['data-pf="key"', 'data-pf="min"', 'data-pf="max"',
                       'data-pf="step"', 'data-pf="visible"',
                       'data-pf="count"', 'geo-param-body-',
                       'geo-param-add', 'data-geo-param-del']:
            self.assertIn(needle, js, needle)
        # §۸ — قطعه: نقش، ابعاد L/Wd/T (id="geo-p-${f}")
        for needle in ['geo-p-role', 'id="geo-p-', 'geo-p-qty"']:
            self.assertIn(needle, js, needle)
        # §۹ — سوراخ‌ها: نوع/صورت/مختصات/حذف/افزودن
        for needle in ['data-hf="kind"', 'data-hf="face"', 'data-hf="dia"',
                       'data-hf="depth"', 'data-geo-hole-del',
                       'geo-hole-add']:
            self.assertIn(needle, js, needle)
        # §۹ — اتصال: ساخت/حذف
        self.assertIn('function createJoint', js)
        self.assertIn("id=\"geo-joint-del\"", js)
        # §۱۲ — اورراید با دلیل در تأیید ویرایشگر
        self.assertIn('override_reason', js)

    def test_geoeditor_instance_management_present(self):
        """§۶ مأموریت — مدیریت نمونه‌ها از UI: افزودن (با تبدیل صریح v1→v2)،
        تکثیر (بدون ارث‌بری اتصال)، حذف ایمن (بازبینی ارجاع‌ها قبل از حذف)."""
        js = Path('static/model3d/geoeditor.js').read_text(encoding='utf-8')
        for needle in ['function addInstance', 'function duplicateInstance',
                       'function deleteInstance', 'geo-part-add-inst',
                       'geo-inst-dup', 'geo-inst-del']:
            self.assertIn(needle, js, needle)
        # تکثیر: قواعد joint نمونهٔ مبدأ کپی نمی‌شوند (§۶-۲)
        self.assertIn("filter((h) => h.rule !== 'joint')", js)
        self.assertIn('hole_rules', js)     # کپی hole_rules ممنوع در تکثیر
        # حذف: بازبینی ارجاع‌ها — اتصال، part_ref، قید — قبل از حذف
        for needle in ['حذف نمونهٔ', 'استفاده شده', 'joints || []',
                       'constraints || []']:
            self.assertIn(needle, js, needle)
        # افزودن به قطعهٔ v1: انتقال لنگر به نمونهٔ اول + حذف فیلدهای ممنوع
        self.assertIn('delete p.anchor', js)
        self.assertIn('delete p.qty', js)
        # نمونهٔ تازه: پیشنهادی — نه تأییدشدهٔ خاموش
        self.assertIn("status: 'proposed'", js)

    def test_model3d_real_hole_rendering_present(self):
        """§۷ مأموریت — حفرهٔ واقعی روی مش: مسیر ExtrudeGeometry با
        shape.holes برای سوراخ‌های عبوری صورت ۵/۶ (روزنهٔ باز، نه پوشش)؛
        پنل‌های بدون سوراخ عبوری جعبه می‌مانند. قابلیت‌دیدگی QA با
        data-attribute شمارش می‌شود."""
        js = Path('static/model3d/model3d.js').read_text(encoding='utf-8')
        for needle in ['panelWithHoles', 'ExtrudeGeometry', 'shape.holes',
                       'm3dRealHoles', "h.face === '5' || h.face === '6'",
                       "h.through"]:
            self.assertIn(needle, js, needle)
        # قالب محلی u/v/n6 → جهان (ماتریس پایه، سازگار با جهت‌گیری‌های آینه)
        self.assertIn('makeBasis', js)

    def test_preview_endpoint_full_param_edit_roundtrip(self):
        """§۷/§۱۱ رفتاری: سند با پارامتر ویرایش‌شده (min/max/visible/step)
        در پیش‌نمایش پذیرفته می‌شود و اسلایدرها از همان قواعد می‌آیند."""
        bootstrap_product_blueprint(self.p)
        from geometry.payload import build_blueprint_payload
        from geometry.services import (approve_revision, preview_blueprint,
                                       solve_approved)
        # پارامتر پنهان → در فروشگاه نیست؛ در solve هست
        doc = draft_revision(self.p).data
        for prm in doc.get('params') or []:
            if prm.get('body') == 'W':
                prm['visible'] = False
        solved, errs = preview_blueprint(self.p, doc)
        self.assertEqual(errs, [])
        self.assertTrue(solved['ok'], solved['errors'])
        approve_revision(self.p, draft_revision(self.p),
                         override_reason='تست')
        from geometry.services import published_revision, set_published
        set_published(self.p, True)
        rev = published_revision(self.p)
        payload = build_blueprint_payload(self.p, solve_approved(self.p), rev)
        hidden = {prm['key'] for prm in doc['params']
                  if prm.get('visible') is False}
        for d in payload['param_defs']:
            self.assertNotIn(d['key'], hidden)      # §۱۶: پنهان نمایش نمی‌یابد
        self.assertTrue(hidden)                     # و واقعاً پنهانی هست


class AssetVersionConsistencyTest(TestCase):
    """مأموریت §۱۷ — نسخهٔ JS/CSS در فروشگاه و استودیو باید یکی باشد؛
    در ممیزی نسخه‌ها از هم جدا شده بود (partial ‏v38، استودیو ‏v39) و مرورگر
    می‌توانست فایل قدیمی را از کش بخواند."""

    def _versions(self, path, pattern):
        import re
        text = Path(path).read_text(encoding='utf-8')
        return re.findall(pattern, text)

    def test_model3d_js_version_same_everywhere(self):
        files = [
            'product/templates/partials/model3d.html',
            'product/templates/product_studio_assemble.html',
        ]
        found = []
        for f in files:
            found += self._versions(f, r'model3d\.js\'\s*%}\?v=(\d+)')
        self.assertTrue(found, 'ارجاعی به model3d.js پیدا نشد')
        self.assertEqual(len(set(found)), 1,
                         f'نسخهٔ model3d.js در قالب‌ها یکی نیست: {found}')

    def test_m3d_css_version_same_everywhere(self):
        files = [
            'product/templates/partials/model3d.html',
            'product/templates/product_studio_assemble.html',
        ]
        found = []
        for f in files:
            found += self._versions(f, r'm3d\.css\'\s*%}\?v=(\d+)')
        self.assertTrue(found, 'ارجاعی به m3d.css پیدا نشد')
        self.assertEqual(len(set(found)), 1,
                         f'نسخهٔ m3d.css در قالب‌ها یکی نیست: {found}')

    def test_model3d_js_error_paths_not_silent(self):
        """الزام §۱۴: مسیرهای خطا در JS ساختار مشخصی دارند — خروج بی‌صدا
        (!res.ok → return بدون نمایش) ممنوع است."""
        js = Path('static/model3d/model3d.js').read_text(encoding='utf-8')
        # کمک‌تابع‌های نمایش خطا حاضرند
        self.assertIn('function showM3dError', js)
        self.assertIn('function apiErrorItems', js)
        # مسیر جایگزین بدون IntersectionObserver
        self.assertIn(
            "!('IntersectionObserver' in window)) { start(); return; }", js)
        # بازاندازه‌گیری پس از آشکار شدن تب
        self.assertIn("'visibilitychange'", js)


if __name__ == '__main__':
    import unittest
    unittest.main()
