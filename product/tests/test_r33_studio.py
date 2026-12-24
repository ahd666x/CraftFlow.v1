"""r33 — استودیو اسمبل: مقیّم امن عبارت‌ها، محاسبهٔ رسپی قابل‌ویرایش،
payload، endpointهای صفحه/پیش‌نمایش/ذخیره و دسترسی."""
import json
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from product.model3d_expr import ExprError, eval_count, eval_expr
from product.model3d_recipes import (
    STARTER_RECIPE, WALL_SHELF_RECIPE_TEMPLATE, compute_studio_recipe,
    resolve_studio_params, validate_studio_recipe, check_recipe_at_extremes,
)
from product.models import Product, ProductCategory
from product.utils import build_studio_payload

User = get_user_model()


class ExprTests(TestCase):
    def test_arithmetic_and_precedence(self):
        self.assertEqual(eval_expr('2+3*4', {}), 14)
        self.assertEqual(eval_expr('(2+3)*4', {}), 20)
        self.assertEqual(eval_expr('-width/2', {'width': 600}), -300)
        self.assertEqual(eval_expr('10/4', {}), 2.5)

    def test_funcs_and_ifexp(self):
        self.assertEqual(eval_expr('min(width, 500)', {'width': 800}), 500)
        self.assertEqual(eval_expr('max(width, 500)', {'width': 400}), 500)
        self.assertEqual(eval_expr('floor(7/2)', {}), 3)
        self.assertEqual(eval_expr('abs(0 - 9)', {}), 9)
        self.assertEqual(eval_expr('5 if box else 3', {'box': 1}), 5)
        self.assertEqual(eval_expr('5 if box else 3', {'box': 0}), 3)
        self.assertEqual(eval_expr('1 if width > 100 else 0', {'width': 600}), 1)

    def test_unknown_name(self):
        with self.assertRaises(ExprError):
            eval_expr('widht/2', {'width': 600})  # غلط املایی

    def test_division_by_zero(self):
        with self.assertRaises(ExprError):
            eval_expr('10/0', {})
        with self.assertRaises(ExprError):
            eval_expr('width/(shelves-1)', {'width': 10, 'shelves': 1})

    def test_rejects_non_numeric(self):
        with self.assertRaises(ExprError):
            eval_expr("__import__('os').system('x')", {})
        with self.assertRaises(ExprError):
            eval_expr('().__class__', {})
        with self.assertRaises(ExprError):
            eval_expr('[1,2][0]', {})
        with self.assertRaises(ExprError):
            eval_expr('open("f")', {})
        with self.assertRaises(ExprError):
            eval_expr("'abc'", {})

    def test_count(self):
        self.assertEqual(eval_count('2*box', {'box': 1}), 2)
        self.assertEqual(eval_count('1-box', {'box': 1}), 0)
        self.assertEqual(eval_count('-3', {}), 0)
        self.assertEqual(eval_count('999999', {}), 300)  # سقف


class StudioComputeTests(TestCase):
    def setUp(self):
        self.norm, errs = validate_studio_recipe(WALL_SHELF_RECIPE_TEMPLATE)
        self.assertEqual(errs, [])

    def _vals(self, **over):
        return dict(resolve_studio_params(self.norm['params'], {}), **over)

    def test_sides_vertical_pair(self):
        r = compute_studio_recipe(self.norm, self._vals())
        sides = [p for p in r['parts'] if p['kind'] == 'side']
        self.assertEqual(len(sides), 2)
        self.assertEqual([s['pos'][0] for s in sides], [9.0, 591.0])
        for s in sides:
            self.assertEqual(s['size'][0], 18.0)   # عمودی: ضخامت در x
            self.assertEqual(s['size'][1], 900.0)

    def test_box_full_depth_walls(self):
        r = compute_studio_recipe(self.norm, self._vals())
        walls = [p for p in r['parts'] if p['kind'] == 'box_side']
        self.assertEqual(len(walls), 2)
        for w in walls:
            self.assertEqual(w['size'][2], 300.0)  # تمام‌عمق طبقه، نه فریم
            self.assertEqual(w['size'][1], 300.0)  # بین کف و سطح باکس

    def test_shelves_evenly_spread_between_stretcher_and_box(self):
        r = compute_studio_recipe(self.norm, self._vals())
        shelves = [p for p in r['parts'] if p['name'] == 'طبقهٔ اضافه']
        self.assertEqual(len(shelves), 2)
        ys = sorted(s['pos'][1] for s in shelves)
        self.assertAlmostEqual(ys[0], 238.33, places=1)
        self.assertAlmostEqual(ys[1], 305.67, places=1)

    def test_box_off_replaced_by_top_shelf(self):
        r = compute_studio_recipe(self.norm, self._vals(box=0))
        kinds = [p['kind'] for p in r['parts']]
        self.assertNotIn('box_top', kinds)
        self.assertEqual([p['name'] for p in r['parts']].count('طبقهٔ بالا'), 1)

    def test_index_variables_i_and_n(self):
        recipe = {'params': [
            {'key': 'w', 'label': 'طول', 'min': 10, 'max': 100, 'step': 1, 'default': 100, 'unit': ''},
        ], 'parts': [
            {'name': 'پ', 'kind': 'part', 'count': '3',
             'size': ['10', '10', '10'],
             'pos': ['i*(w/n)', '0', '0'], 'rot': [0, 0, 0]},
        ]}
        norm, errs = validate_studio_recipe(recipe)
        self.assertEqual(errs, [])
        r = compute_studio_recipe(norm, resolve_studio_params(norm['params'], {}))
        self.assertEqual([p['pos'][0] for p in r['parts']], [0.0, 33.33, 66.67])

    def test_count_zero_drops_part(self):
        r = compute_studio_recipe(self.norm, self._vals(shelves=0))
        self.assertEqual([p['name'] for p in r['parts']].count('طبقهٔ اضافه'), 0)

    def test_bounds_and_area(self):
        r = compute_studio_recipe(self.norm, self._vals())
        self.assertEqual(r['bounds'], {'w': 600.0, 'h': 900.0, 'd': 300.0})
        s = 0.0
        for p in r['parts']:
            a = sorted(p['size'])
            s += a[1] * a[2]
        self.assertAlmostEqual(r['area_mm2'], s, places=3)

    def test_expr_error_is_reported_not_raised(self):
        recipe = {'params': [
            {'key': 'w', 'label': 'طول', 'min': 10, 'max': 100, 'step': 1, 'default': 100, 'unit': ''},
        ], 'parts': [
            {'name': 'خراب', 'kind': 'part', 'count': '1',
             'size': ['w', 'w/0', '10'], 'pos': ['0', '0', '0'], 'rot': [0, 0, 0]},
        ]}
        norm, _ = validate_studio_recipe(recipe)
        r = compute_studio_recipe(norm, resolve_studio_params(norm['params'], {}))
        self.assertEqual(r['parts'], [])
        self.assertTrue(any(e['where'] == 'parts[0].size' for e in r['errors']))

    def test_extremes_check_catches_div_zero_at_max(self):
        recipe = {'params': [
            {'key': 'n', 'label': 'شمار', 'min': 0, 'max': 4, 'step': 1, 'default': 2, 'unit': ''},
        ], 'parts': [
            {'name': 'پ', 'kind': 'part', 'count': '1',
             'size': ['100/(n-1)', '10', '10'], 'pos': ['0', '0', '0'], 'rot': [0, 0, 0]},
        ]}
        norm, _ = validate_studio_recipe(recipe)
        errs = check_recipe_at_extremes(norm)
        self.assertTrue(errs)

    def test_validation_duplicate_key_and_reserved(self):
        recipe = {'params': [
            {'key': 'w', 'label': 'a', 'min': 0, 'max': 10, 'step': 1, 'default': 5, 'unit': ''},
            {'key': 'w', 'label': 'b', 'min': 0, 'max': 10, 'step': 1, 'default': 5, 'unit': ''},
            {'key': 'i', 'label': 'c', 'min': 0, 'max': 10, 'step': 1, 'default': 5, 'unit': ''},
            {'key': 'Bad', 'label': 'd', 'min': 0, 'max': 10, 'step': 1, 'default': 5, 'unit': ''},
        ], 'parts': []}
        _, errs = validate_studio_recipe(recipe)
        wheres = {e['where'] for e in errs}
        self.assertIn('params[1].key', wheres)
        self.assertIn('params[2].key', wheres)
        self.assertIn('params[3].key', wheres)

    def test_starter_recipe_valid(self):
        norm, errs = validate_studio_recipe(STARTER_RECIPE)
        self.assertEqual(errs, [])
        r = compute_studio_recipe(norm, resolve_studio_params(norm['params'], {}))
        self.assertEqual(len(r['parts']), 1)
        self.assertEqual(r['errors'], [])


class StudioPayloadTests(TestCase):
    def setUp(self):
        cat = ProductCategory.objects.create(name='استودیو r33')
        self.product = Product.objects.create(
            category=cat, name='استودیویی آزمون', slug='studio-test',
            base_price=Decimal('2500000'), model3d_enabled=True,
            model3d_family='wall_shelf',
            model3d_recipe=WALL_SHELF_RECIPE_TEMPLATE,
            length=60, width=30, height=90,
            dimension_fee=Decimal('500000'),
        )

    def test_studio_wins_over_family(self):
        data = build_studio_payload(self.product, {})
        self.assertIsNotNone(data)
        self.assertEqual(data['mode'], 'recipe')
        self.assertEqual(data['source'], 'studio')

    def test_storefront_hides_hidden_params(self):
        data = build_studio_payload(self.product, {'width': '900'})
        keys = [d['key'] for d in data['param_defs']]
        self.assertIn('width', keys)
        self.assertNotIn('t', keys)          # ضخامت ورق پنهان است
        self.assertNotIn('back_h', keys)
        self.assertEqual(data['params']['width'], 900)

    def test_studio_mode_shows_all_params_and_errors(self):
        data = build_studio_payload(self.product, {}, studio=True)
        keys = [d['key'] for d in data['param_defs']]
        self.assertIn('t', keys)
        self.assertIn('errors', data)
        self.assertEqual(data['errors'], [])

    def test_legend_counts_instances(self):
        data = build_studio_payload(self.product, {})
        leg = {x['kind']: x['count'] for x in data['legend']}
        self.assertEqual(leg.get('side'), 2)
        self.assertEqual(leg.get('box_side'), 2)

    def test_price_follows_width(self):
        # r37: عرض بزرگ‌تر از پیش‌فرض → یک‌بار مبلغ ثابت به قیمت پایه اضافه می‌شود
        data = build_studio_payload(self.product, {'width': '1200'})
        self.assertEqual(data['price'], 2500000 + 500000)

    def test_empty_recipe_returns_none(self):
        self.product.model3d_recipe = {'params': [], 'parts': []}
        self.assertIsNone(build_studio_payload(self.product, {}))

    def test_no_parts_without_recipe(self):
        self.product.model3d_recipe = None
        self.assertIsNone(build_studio_payload(self.product, {}))


class StudioEndpointTests(TestCase):
    def setUp(self):
        cat = ProductCategory.objects.create(name='endpoint r33')
        self.product = Product.objects.create(
            category=cat, name='شلف استودیو', slug='studio-endpoint',
            base_price=Decimal('1000000'), model3d_enabled=True,
            model3d_recipe=WALL_SHELF_RECIPE_TEMPLATE,
            length=60, width=30, height=90,
        )
        User = get_user_model()
        self.admin = User.objects.create_superuser('mx33', password='testpass')
        self.plain = User.objects.create_user('mx33p', password='testpass')

    def _post(self, url, payload, client=None):
        c = client or self.client
        return c.post(url, data=json.dumps(payload), content_type='application/json')

    def test_studio_page_requires_admin(self):
        url = reverse('product_assemble_studio', args=[self.product.id])
        self.assertEqual(self.client.get(url).status_code, 302)
        self.client.login(username='mx33p', password='testpass')
        self.assertEqual(self.client.get(url).status_code, 302)
        self.client.login(username='mx33', password='testpass')
        r = self.client.get(url)
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'استودیو اسمبل')
        self.assertContains(r, 'پارامترها')

    def test_preview_computes_without_saving(self):
        self.client.login(username='mx33', password='testpass')
        url = reverse('product_assemble_preview', args=[self.product.id])
        recipe = {'params': [
            {'key': 'w', 'label': 'طول', 'min': 100, 'max': 500, 'step': 10, 'default': 200, 'unit': ''},
        ], 'parts': [
            {'name': 'پ', 'kind': 'part', 'count': '1',
             'size': ['w', '100', '18'], 'pos': ['w/2', '50', '9'], 'rot': [0, 0, 0]},
        ]}
        r = self._post(url, {'recipe': recipe, 'params': {'w': 400}})
        self.assertEqual(r.status_code, 200)
        data = json.loads(r.content)
        self.assertEqual(data['mode'], 'recipe')
        self.assertEqual(data['bounds']['w'], 400)
        self.assertEqual(data['params']['w'], 400)
        self.assertIn('errors', data)
        self.product.refresh_from_db()
        # پیش‌نمایش ذخیره نکرده است: رسپی محصول همان قالب قبلی مانده
        self.assertEqual(self.product.model3d_recipe, WALL_SHELF_RECIPE_TEMPLATE)

    def test_save_persists_and_clears_family(self):
        self.client.login(username='mx33', password='testpass')
        url = reverse('product_assemble_studio', args=[self.product.id])
        recipe = {'params': [
            {'key': 'w', 'label': 'طول', 'min': 100, 'max': 500, 'step': 10, 'default': 300, 'unit': ''},
        ], 'parts': [
            {'name': 'پ', 'kind': 'part', 'count': '1',
             'size': ['w', '100', '18'], 'pos': ['w/2', '50', '9'], 'rot': [0, 0, 0]},
        ]}
        r = self._post(url, {'recipe': recipe})
        self.assertEqual(r.status_code, 200)
        self.product.refresh_from_db()
        self.assertEqual(self.product.model3d_family, '')
        self.assertEqual(self.product.model3d_recipe['parts'][0]['name'], 'پ')
        # حالا فروشگاه از رسپی استودیو می‌خواند — با پارامتر پنهانِ پنل مشتری نیست
        data = json.loads(self.client.get(
            reverse('product_model3d_json', args=[self.product.slug])).content)
        self.assertEqual(data['source'], 'studio')
        self.assertEqual(data['bounds']['w'], 300)

    def test_save_rejects_broken_expression(self):
        self.client.login(username='mx33', password='testpass')
        url = reverse('product_assemble_studio', args=[self.product.id])
        recipe = {'params': [
            {'key': 'w', 'label': 'طول', 'min': 100, 'max': 500, 'step': 10, 'default': 300, 'unit': ''},
        ], 'parts': [
            {'name': 'خراب', 'kind': 'part', 'count': '1',
             'size': ['w', 'w/0', '18'], 'pos': ['0', '0', '0'], 'rot': [0, 0, 0]},
        ]}
        r = self._post(url, {'recipe': recipe})
        self.assertEqual(r.status_code, 400)
        data = json.loads(r.content)
        self.assertFalse(data['ok'])
        self.assertTrue(data['errors'])
        self.product.refresh_from_db()
        self.assertEqual(self.product.model3d_recipe, WALL_SHELF_RECIPE_TEMPLATE)

    def test_save_rejects_unknown_param_name(self):
        self.client.login(username='mx33', password='testpass')
        url = reverse('product_assemble_studio', args=[self.product.id])
        recipe = {'params': [
            {'key': 'w', 'label': 'طول', 'min': 100, 'max': 500, 'step': 10, 'default': 300, 'unit': ''},
        ], 'parts': [
            {'name': 'پ', 'kind': 'part', 'count': '1',
             'size': [' nonexistent', '100', '18'], 'pos': ['0', '0', '0'], 'rot': [0, 0, 0]},
        ]}
        r = self._post(url, {'recipe': recipe})
        self.assertEqual(r.status_code, 400)

    def test_save_by_non_admin_blocked(self):
        url = reverse('product_assemble_studio', args=[self.product.id])
        r = self._post(url, {'recipe': {'params': [], 'parts': []}})
        self.assertIn(r.status_code, (302, 403))
        self.client.login(username='mx33p', password='testpass')
        r = self._post(url, {'recipe': {'params': [], 'parts': []}})
        self.assertIn(r.status_code, (302, 403))

    def test_empty_parts_save_removes_recipe(self):
        self.client.login(username='mx33', password='testpass')
        url = reverse('product_assemble_studio', args=[self.product.id])
        r = self._post(url, {'recipe': {'params': [], 'parts': []}})
        self.assertEqual(r.status_code, 200)
        self.product.refresh_from_db()
        self.assertIsNone(self.product.model3d_recipe)

    def test_storefront_json_works_with_studio_recipe(self):
        data = json.loads(self.client.get(
            reverse('product_model3d_json', args=[self.product.slug])).content)
        self.assertEqual(data['mode'], 'recipe')
        self.assertEqual(data['source'], 'studio')
        for pt in data['parts']:
            self.assertIn('pos', pt)
            self.assertIn('size', pt)
