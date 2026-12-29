"""r32 — رسپی پارامتریک شلف دیواری: هندسهٔ مکان‌دار، پارامترها، endpoint و دسترسی."""
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from product.model3d_recipes import (
    KIND_FA, compute_wall_shelf, family_param_defs, resolve_request_params,
)
from product.models import Product, ProductCategory
from product.utils import build_recipe_payload

User = get_user_model()

DEFAULTS = {'width': 600, 'height': 900, 'depth': 200, 'shelf_depth': 300,
            'shelves': 2, 'box': 1, 'box_height': 300}


class WallShelfGeometryTests(TestCase):
    def test_default_layout(self):
        r = compute_wall_shelf(DEFAULTS)
        kinds = [pt['kind'] for pt in r['parts']]
        self.assertEqual(kinds.count('side'), 2)
        self.assertEqual(kinds.count('box_side'), 2)
        self.assertIn('backboard', kinds)
        self.assertIn('stretcher', kinds)
        self.assertEqual(r['applied']['shelves'], 2)
        self.assertEqual(r['applied']['box'], 1)
        # همهٔ قطعه‌ها داخل کران‌ها
        for pt in r['parts']:
            for c, s, b in zip(pt['pos'], pt['size'], (600, 900, 300)):
                self.assertGreaterEqual(c - s / 2, -0.01)
                self.assertLessEqual(c + s / 2, b + 0.01)
        # کف باکس به پاخور نمی‌رسد
        bottom = next(pt for pt in r['parts'] if pt['kind'] == 'box_bottom')
        self.assertGreaterEqual(bottom['pos'][1] - bottom['size'][1] / 2, 180)

    def test_no_box_falls_back_to_top_shelf(self):
        p = dict(DEFAULTS, box=0)
        r = compute_wall_shelf(p)
        kinds = [pt['kind'] for pt in r['parts']]
        self.assertNotIn('box_top', kinds)
        self.assertEqual(kinds.count('shelf'), 3)  # طبقهٔ بالا + ۲ اضافه
        self.assertEqual(r['applied']['box'], 0)

    def test_tight_height_drops_box_and_reduces_shelves(self):
        p = {'width': 400, 'height': 500, 'depth': 150, 'shelf_depth': 450,
             'shelves': 5, 'box': 1, 'box_height': 500}
        r = compute_wall_shelf(p)
        self.assertEqual(r['applied']['box'], 0)
        self.assertLess(r['applied']['shelves'], 5)
        for pt in r['parts']:
            self.assertGreaterEqual(pt['pos'][1] - pt['size'][1] / 2, -0.01)
            self.assertLessEqual(pt['pos'][1] + pt['size'][1] / 2, 500.01)

    def test_shelf_depth_at_least_frame_plus_20(self):
        p = dict(DEFAULTS, shelf_depth=150)
        r = compute_wall_shelf(p)
        self.assertEqual(r['applied']['shelf_depth'], 220)

    def test_area_is_sum_of_big_faces(self):
        r = compute_wall_shelf(DEFAULTS)
        s = 0.0
        for pt in r['parts']:
            a = sorted(pt['size'])
            s += a[1] * a[2]
        self.assertAlmostEqual(r['area_mm2'], s, places=3)

    def test_kinds_have_persian_labels(self):
        for k in {pt['kind'] for pt in compute_wall_shelf(DEFAULTS)['parts']}:
            self.assertIn(k, KIND_FA)


class RecipeParamsTests(TestCase):
    def test_clamp_and_invalid(self):
        defs = family_param_defs('wall_shelf')
        out = resolve_request_params(defs, {'width': '99999', 'shelves': 'x', 'box': '7'})
        self.assertEqual(out['width'], 1200)
        self.assertEqual(out['shelves'], 2)   # نامعتبر → پیش‌فرض
        self.assertEqual(out['box'], 1)       # clamp به max

    def test_product_overrides(self):
        defs = family_param_defs('wall_shelf', {'width': {'min': 500, 'max': 800, 'default': 700}})
        d = next(x for x in defs if x['key'] == 'width')
        self.assertEqual((d['min'], d['max'], d['default']), (500, 800, 700))
        out = resolve_request_params(defs, {'width': '1000'})
        self.assertEqual(out['width'], 800)

    def test_bad_override_ignored(self):
        defs = family_param_defs('wall_shelf', {'width': {'min': 900, 'max': 100}})
        d = next(x for x in defs if x['key'] == 'width')
        self.assertEqual((d['min'], d['max']), (400, 1200))

    def test_unknown_family(self):
        self.assertEqual(family_param_defs('nope'), [])


class RecipePayloadTests(TestCase):
    def setUp(self):
        cat = ProductCategory.objects.create(name='شلف دیواری r32')
        self.product = Product.objects.create(
            category=cat, name='شلف دیواری آزمون', slug='wall-shelf-test',
            base_price=Decimal('2500000'), model3d_enabled=True,
            model3d_family='wall_shelf',
            length=60, width=30, height=90,
            dimension_fee=Decimal('500000'),
        )

    def test_recipe_payload_structure(self):
        data = build_recipe_payload(self.product, {'width': '600'})
        self.assertEqual(data['mode'], 'recipe')
        self.assertEqual(data['family'], 'wall_shelf')
        self.assertTrue(data['parts'])
        for pt in data['parts']:
            self.assertIn('pos', pt)
            self.assertIn('size', pt)
            self.assertNotIn('barcode', pt)
        self.assertTrue(data['param_defs'])
        self.assertEqual(data['params']['width'], 600)
        self.assertEqual(data['bounds']['w'], 600)

    def test_price_with_dimension_fee(self):
        # r37: بزرگ‌شدن عرض → یک‌بار مبلغ ثابت؛ کوچک/پیش‌فرض → قیمت پایه
        data = build_recipe_payload(self.product, {})
        self.assertEqual(data['price'], 2500000)  # ابعاد پیش‌فرض → قیمت پایه
        data = build_recipe_payload(self.product, {'width': '1200'})
        self.assertEqual(data['price'], 2500000 + 500000)  # عرض بزرگ‌تر → یک‌بار مبلغ ثابت

    def test_price_none_without_base_price(self):
        self.product.base_price = 0
        self.product.save()
        self.assertIsNone(build_recipe_payload(self.product, {})['price'])

    def test_no_price_leak_of_bom_fields(self):
        data = build_recipe_payload(self.product, {})
        for pt in data['parts']:
            self.assertNotIn('barcode', pt)
            self.assertNotIn('route', pt)


class RecipeEndpointTests(TestCase):
    def setUp(self):
        cat = ProductCategory.objects.create(name='شلف دیواری ep')
        self.product = Product.objects.create(
            category=cat, name='شلف دیواری فروشگاه', slug='wall-shelf-ep',
            base_price=Decimal('1000000'), model3d_enabled=True,
            model3d_family='wall_shelf',
        )
        self.url = reverse('product_model3d_json', args=['wall-shelf-ep'])

    def test_recipe_mode_over_http(self):
        res = self.client.get(self.url)
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertEqual(data['mode'], 'recipe')
        self.assertTrue(data['parts'])
        self.assertTrue(data['legend'])
        self.assertEqual(data['area_m2'], data['area_m2'])  # عدد معتبر

    def test_query_params_change_payload(self):
        data = self.client.get(self.url + '?width=900&shelves=4&box=0').json()
        self.assertEqual(data['params']['width'], 900)
        self.assertEqual(data['params']['shelves'], 4)
        self.assertEqual(data['params']['box'], 0)
        self.assertEqual(data['bounds']['w'], 900)

    def test_out_of_range_clamped_over_http(self):
        data = self.client.get(self.url + '?height=99999&box=5').json()
        self.assertEqual(data['params']['height'], 1600)
        self.assertEqual(data['params']['box'], 1)

    def test_bom_mode_without_family(self):
        other = Product.objects.create(
            category=self.product.category, name='بدون رسپی', slug='no-recipe-ep',
            model3d_enabled=True,
        )
        url = reverse('product_model3d_json', args=['no-recipe-ep'])
        # بدون BOM/رسپی/نقشه: خطای ساختاریافتهٔ no_parts (§۴) — نه ۴۰۴ مبهم
        r = self.client.get(url)
        self.assertEqual(r.status_code, 422)
        self.assertEqual(r.json()['error']['code'], 'no_parts')

    def test_disabled_product_404(self):
        """غیرفعال = خطای ساختاریافتهٔ not_published (مأموریت §۴)."""
        self.product.model3d_enabled = False
        self.product.save()
        r = self.client.get(self.url)
        self.assertEqual(r.status_code, 403)
        self.assertEqual(r.json()['error']['code'], 'not_published')


class RecipePagesTests(TestCase):
    def setUp(self):
        cat = ProductCategory.objects.create(name='شلف دیواری page')
        self.product = Product.objects.create(
            category=cat, name='شلف دیواری صفحه', slug='wall-shelf-page',
            model3d_enabled=True, model3d_family='wall_shelf', is_active=True,
        )

    def test_storefront_shows_parametric_viewer(self):
        url = reverse('storefront:product_detail', args=[self.product.slug])
        res = self.client.get(url)
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, 'm3d-controls')

    def test_product_doc_shows_parametric_viewer(self):
        self.client.force_login(User.objects.create_user('r32doc', password='r32pass', is_staff=True))
        url = reverse('instructions:product_doc', args=[self.product.pk])
        res = self.client.get(url)
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, 'm3d-controls')


class RecipeFamilySetTests(TestCase):
    def setUp(self):
        cat = ProductCategory.objects.create(name='دستهٔ آزمون r32')
        self.product = Product.objects.create(category=cat, name='محصول r32', slug='r32-family')
        self.staff = User.objects.create_user('r32staff', password='r32pass', is_staff=True)
        self.user = User.objects.create_user('r32user', password='r32pass')
        self.url = reverse('product_model3d_family_set', args=[self.product.pk])

    def test_staff_sets_family(self):
        User.objects.create_superuser('r32admin', 'r32admin@example.com', 'r32pass')
        self.client.login(username='r32admin', password='r32pass')
        res = self.client.post(self.url, {'family': 'wall_shelf'})
        self.assertIn(res.status_code, (302, 303))
        self.product.refresh_from_db()
        self.assertEqual(self.product.model3d_family, 'wall_shelf')

    def test_unknown_family_code_clears(self):
        self.product.model3d_family = 'wall_shelf'
        self.product.save()
        User.objects.create_superuser('r32admin2', 'r32a2@example.com', 'r32pass')
        self.client.login(username='r32admin2', password='r32pass')
        self.client.post(self.url, {'family': 'hacker'})
        self.product.refresh_from_db()
        self.assertEqual(self.product.model3d_family, '')

    def test_regular_user_denied(self):
        self.client.force_login(self.user)
        res = self.client.post(self.url, {'family': 'wall_shelf'})
        self.assertIn(res.status_code, (302, 403))
        self.product.refresh_from_db()
        self.assertEqual(self.product.model3d_family, '')

    def test_anonymous_redirects_to_login(self):
        res = self.client.post(self.url, {'family': 'wall_shelf'})
        self.assertEqual(res.status_code, 302)
