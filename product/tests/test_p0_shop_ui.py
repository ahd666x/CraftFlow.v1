# -*- coding: utf-8 -*-
"""تست‌های اجباری P0 — رابط فروشگاه (§۱۸-دستگاه G مأموریت).

  ۳۷ متن P0/کامنت داخلی در HTML نهایی نیست
  ۳۸ هیچ کامنت قالبی در HTML عمومی نشت نکرده
  ۳۹ مشتری joints[j29]/جزئیات Solver نمی‌بیند (API تفکیک مخاطب)
  ۴۰ مدیر گزارش کامل می‌بیند
  ۴۱ خطای Viewer فرم خرید را نمی‌شکند
  ۴۲ W/H/D نمایش با Backend یکی است (نگاشت length↔W و width↔D)
  ۴۳ محاسبه قیمت Frontend و Backend یکی است
  ۴۴ قیمت صفر فقط وقتی واقعاً تعریف شده (وگرنه وضعیت صریح)
"""

import copy
from pathlib import Path

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.urls import reverse

from geometry.core.solve import solve
from geometry.services import (bootstrap_product_blueprint, draft_revision,
                               published_revision, set_published)
from product.models import Product, ProductCategory

FIX = Path(__file__).resolve().parents[2] / 'product' / 'tests' / 'fixtures' / 'drill'


def _engine_product(slug='p0-ui-dayan'):
    """محصول موتورِ هندسی دایان۳۲ با نسخهٔ منتشرشدهٔ سالم."""
    from product.cut_import import materialize_cutlists, parse_cutlist
    cat, _ = ProductCategory.objects.get_or_create(name='P0-UI')
    p = Product.objects.create(name='UI دایان', category=cat, slug=slug,
                               base_price=1_500_000)
    cls = []
    for name in ('melamin.CUT', '3mm.CUT'):
        r = parse_cutlist(name, (FIX / 'dayan32' / name).read_bytes())
        cls.extend(r if isinstance(r, list) else [r])
    materialize_cutlists(p, cls)
    return p


def _publish_old_style_broken(p):
    """نسخهٔ منتشرشده‌ای که در plinth=208 خطای هم‌راستایی دارد
    (سبک قدیمِ استخراج — عین سناریوی solve_failed کاربر)."""
    bootstrap_product_blueprint(p)
    doc = draft_revision(p).data
    parts = {q['id']: q for q in doc['parts']}
    for j in doc['joints']:
        pa = parts[j['a']['part']]
        if pa.get('role') != 'post':
            continue
        def _raw_rule(h):
            return 'param' if (isinstance(h.get('x'), str)
                               or isinstance(h.get('y'), str)) else 'fixed'
        j['coord'] = {'expr': 30}
        for k in (j['a'].get('holes') or [j['a'].get('hole')]):
            for h in pa.get('holes') or []:
                if h.get('k') == k:
                    h['rule'] = _raw_rule(h)
                    h['ref'] = {}
        pb = parts[j['b']['part']]
        for h in pb.get('holes') or []:
            if h.get('k') == j['b'].get('hole'):
                h['rule'] = _raw_rule(h)
                h['ref'] = {}
    # همهٔ آیتم‌ها تأیید تا ناهم‌راستایی خطای solve شود (نه هشدار)
    for q in doc['parts']:
        q['status'] = 'approved'
        for h in q.get('holes') or []:
            h['status'] = 'approved'
    for j in doc['joints']:
        j['status'] = 'approved'
    from geometry.services import save_revision
    rev, errs = save_revision(p, doc, origin='manual')
    from geometry.dbtests._helpers import approve_all_blueprint_items
    approve_all_blueprint_items(p)
    set_published(p, True)
    return rev


@override_settings(DR_SOURCE_DIR=str(FIX / 'dayan32'))
class ShopUITest(TestCase):
    def setUp(self):
        from django.contrib.auth.models import Group, User
        self.buyer = User.objects.create_user('p0buy', 'b@b.c', 'x')
        self.buyer.groups.add(
            Group.objects.get_or_create(name='نماینده')[0])
        self.client.force_login(self.buyer)
        self.p = _engine_product()
        bootstrap_product_blueprint(self.p)
        from geometry.dbtests._helpers import approve_all_blueprint_items
        approve_all_blueprint_items(self.p)
        set_published(self.p, True)
        self.p.length = 32
        self.p.width = 60
        self.p.height = 200
        self.p.length_editable = True
        self.p.width_editable = True
        self.p.height_editable = True
        self.p.save()

    # ── ۳۷/۳۸: نشت کامنت داخلی ────────────────────────────────────
    def test_g37_no_internal_comments_in_html(self):
        """کامنت چندخطی {# #} در HTML نهایی نمی‌آید (علت نشت: لکسر جنگو
        کامنت تک‌خطی را با خط جدید تطبیق نمی‌داد و متن خام می‌آمد)."""
        r = self.client.get(reverse('storefront:product_detail',
                                     args=[self.p.slug]))
        self.assertEqual(r.status_code, 200)
        html = r.content.decode('utf-8')
        self.assertNotIn('P0 — پیکربندی موتور هندسی', html)
        self.assertNotIn('در لحظهٔ افزودن به سبد پین می‌کند', html)
        self.assertNotIn('{#', html)
        self.assertNotIn('{% comment', html)

    # ── ۳۹/۴۰: تفکیک مخاطب در خطای API ────────────────────────────
    def _broken_product(self):
        p2 = _engine_product(slug='p0-ui-broken')
        _publish_old_style_broken(p2)
        return p2

    def test_g39_public_solver_error_sanitized(self):
        p2 = self._broken_product()
        url = reverse('product_model3d_json', args=[p2.slug])
        r = self.client.get(url, {'plinth': 208})     # مشتری ناشناس
        self.assertEqual(r.status_code, 422)
        body = r.json()
        self.assertFalse(body['ok'])
        raw = r.content.decode('utf-8')
        for leak in ('joints[j', 'where', 'هم‌راستا نیست', 'Revision',
                     'revision', 'warnings', 'proposed'):
            self.assertNotIn(leak, raw, leak)
        self.assertEqual(
            body['error']['message'],
            'نمایش سه‌بعدی این محصول موقتاً با مشکل روبه‌رو شده است.')

    def test_g40_admin_sees_full_details(self):
        p2 = self._broken_product()
        User.objects.create_superuser('p0uiadm', 'a@b.c', 'x')
        self.client.login(username='p0uiadm', password='x')
        r = self.client.get(
            reverse('product_model3d_json', args=[p2.slug]),
            {'plinth': 208})
        self.assertEqual(r.status_code, 422)
        body = r.json()
        self.assertTrue(body['errors'])
        self.assertTrue(any('joints[' in e.get('where', '')
                            for e in body['errors']))
        self.assertIn('revision', body)

    def test_g40b_public_success_payload_no_engineering_warnings(self):
        url = reverse('product_model3d_json', args=[self.p.slug])
        r = self.client.get(url)
        self.assertEqual(r.status_code, 200)
        self.assertNotIn('warnings', r.json())
        # مدیر همان پاسخ را با هشدارها می‌گیرد (اگر باشد)
        User.objects.create_superuser('p0uiadm2', 'a2@b.c', 'x')
        self.client.login(username='p0uiadm2', password='x')
        r2 = self.client.get(url)
        self.assertEqual(r2.status_code, 200)

    # ── ۴۱: استقلال فرم خرید از خطای Viewer ───────────────────────
    def test_g41_buy_form_independent_of_viewer_error(self):
        p2 = self._broken_product()
        r = self.client.get(reverse('storefront:product_detail',
                                    args=[p2.slug]))
        html = r.content.decode('utf-8')
        # فرم افزودن به سبد با همهٔ فیلدهایش هست و دکمه disable نیست
        self.assertIn(f'/cart/add/{p2.pk}', html)
        self.assertIn('name="bp_params"', html)
        self.assertIn('name="length"', html)
        self.assertNotIn('disabled>افزودن به سبد', html)
        self.assertIn('افزودن به سبد', html)

    # ── ۴۲: W/H/D با Backend یکی ──────────────────────────────────
    def test_g42_whd_matches_backend(self):
        """پارامترهای پیکربندی‌گر (mm) == ابعاد حل‌شدهٔ سند؛ و نگاشت فرم
        سفارش (سانتی‌متر): length↔W، width↔D، height↔H — عین قرارداد
        سبد/سفارش (body_given_for_dims)."""
        rev = published_revision(self.p)
        res = solve(rev.data)
        self.assertTrue(res['ok'])
        b = res['bounds']
        params = {p['key']: p for p in
                  (rev.data.get('params') or [])}
        for key, bound in (('W', 'w'), ('H', 'h'), ('D', 'd')):
            self.assertAlmostEqual(float(params[key]['expr']),
                                   float(b[bound]), places=6, msg=key)
        from geometry.order_flow import body_given_for_dims
        # ۶۱۲سانت پهنا → W=6120 (تبدیل دقیق ×۱۰ — فیلد سفارش سانتی‌مترِ
        # صحیح است؛ مقدار mm پیش‌فرضِ سند باید مضرب ۱۰ باشد تا نمایش
        # اسلایدر با سفارش یکی شود — گام اسلایدر بدنه = ۱۰ تضمینش
        # می‌کند برای انتخاب مشتری)
        given = body_given_for_dims(rev.data.get('params'),
                                    length=612, width=40, height=190)
        self.assertAlmostEqual(given.get('W'), 6120.0)
        self.assertAlmostEqual(given.get('D'), 400.0)
        self.assertAlmostEqual(given.get('H'), 1900.0)

    def test_g42b_body_slider_step_is_cm_representable(self):
        """گام اسلایدر پارامترهای بدنه = ۱۰میلی‌متر — مقدار انتخابی
        مشتری همیشه در فیلد سانتی‌متری فرم قابل بازنمایی است."""
        from geometry.payload import build_blueprint_payload
        rev = published_revision(self.p)
        res = solve(rev.data)
        payload = build_blueprint_payload(self.p, res, rev)
        for d in payload['param_defs']:
            if d.get('body'):
                self.assertEqual(d['step'], 10, d['key'])

    # ── ۴۳: قیمت Frontend == Backend ──────────────────────────────
    def test_g43_price_parity_frontend_backend(self):
        """فرمول JS (dimensionPrice) عین calculate_dimension_price.
        فرمول JS این‌جا گام‌به‌گام بازسازی می‌شود."""
        from storefront.pricing import calculate_dimension_price
        base = 1_500_000
        percents = {'length': 2.0, 'width': 0.0, 'height': 1.5}
        fee = 200_000
        for (L, Wd, H, dL, dW, dH) in ((32, 60, 200, None, None, None),
                                       (32, 60, 200, 40, 60, 220),
                                       (32, 60, 200, 30, 50, 180),
                                       (32, 60, 200, 50, 70, 260)):
            # JS: diffPercent = Σ (مقدار − پیش‌فرض) × درصدِ همان محور
            diff = 0
            increased = False
            for axis, val, dflt, editable in (
                    ('length', dL, L, True), ('width', dW, Wd, True),
                    ('height', dH, H, True)):
                if val is None:
                    continue
                diff += (val - dflt) * percents[axis]
                if val > dflt and editable:
                    increased = True
            js_unit = base * (1 + diff / 100.0) + (fee if increased else 0)
            js_unit = max(0, int(js_unit + 0.5))  # Math.round
            py_unit = calculate_dimension_price(
                base_price=base,
                default_length=L, default_width=Wd, default_height=H,
                length_editable=True, width_editable=True,
                height_editable=True,
                length=dL, width=dW, height=dH,
                dimension_fee=fee,
                length_percent=percents['length'],
                width_percent=percents['width'],
                height_percent=percents['height'])
            self.assertEqual(js_unit, py_unit, (dL, dW, dH))

    # ── ۴۴: قیمت صفر فقط وقتی واقعاً تعریف شده ────────────────────
    def test_g44_unpriced_product_shows_status_not_zero(self):
        self.p.base_price = 0
        self.p.length_price_percent = 0
        self.p.width_price_percent = 0
        self.p.height_price_percent = 0
        self.p.dimension_fee = 0
        self.p.save()
        r = self.client.get(reverse('storefront:product_detail',
                                     args=[self.p.slug]))
        html = r.content.decode('utf-8')
        self.assertIn('قیمت‌گذاری نشده', html)
        # مجموع فقط داخل قالبِ شرطیِ priceDefined است (رندر مشتری)
        self.assertIn('x-if="priceDefined()"', html)
        self.assertIn('x-if="!priceDefined()"', html)
        # فرم خرید همچنان هست
        self.assertIn(f'/cart/add/{self.p.pk}', html)

    def test_g44b_priced_product_shows_total(self):
        r = self.client.get(reverse('storefront:product_detail',
                                     args=[self.p.slug]))
        html = r.content.decode('utf-8')
        self.assertIn('قیمت کل', html)
        self.assertIn('ریال', html)
        # هر دو قالب شرطی در HTML هستند؛ انتخاب با Alpine در مرورگر
        # انجام می‌شود (قیمت‌دار → مجموع، بدون قیمت → وضعیت)
        self.assertIn('x-if="priceDefined()"', html)

    def test_g44c_engine_labels_match_configurator(self):
        """برچسب فرم برای محصول موتوردار همان پیکربندی‌گر است (پهنا/عمق)."""
        r = self.client.get(reverse('storefront:product_detail',
                                     args=[self.p.slug]))
        html = r.content.decode('utf-8')
        self.assertIn('for="dim-length">پهنا<', html)
        self.assertIn('for="dim-width">عمق<', html)
        # محصول غیرموتوری برچسب طول/عرض می‌ماند
        p3 = Product.objects.create(
            name='ساده', category=self.p.category, slug='p0-plain',
            base_price=100)
        r3 = self.client.get(reverse('storefront:product_detail',
                                     args=[p3.slug]))
        h3 = r3.content.decode('utf-8')
        self.assertIn('for="dim-length">طول<', h3)
        self.assertIn('for="dim-width">عرض<', h3)
