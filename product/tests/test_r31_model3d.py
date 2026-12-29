"""r31 — نمای سه‌بعدی محصول: endpoint، نقش‌بندی فرمول ساخت، صفحات و دسترسی."""
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from product.models import (M3D_ROLE_CODES, Material, Part, Product,
                            ProductBOM, ProductCategory)
from product.utils import build_model3d_payload

User = get_user_model()


def _make_world():
    cat = ProductCategory.objects.create(name='کنسول')
    mat = Material.objects.create(name='MDF 16', thickness=Decimal('16.0'))
    product = Product.objects.create(
        category=cat, name='قفسه آزمون',
        length=120, width=40, height=180,
        model3d_enabled=True,
    )
    side = Part.objects.create(
        material=mat, name='پنل کنار', length=Decimal('1800'), width=Decimal('400'),
        pname='قفسه آزمون', routing_code='cut',
    )
    shelf = Part.objects.create(
        material=mat, name='طبقه', length=Decimal('1200'), width=Decimal('400'),
        pname='قفسه آزمون', routing_code='cut',
    )
    back = Part.objects.create(
        material=mat, name='پشت', length=Decimal('1200'), width=Decimal('1800'),
        pname='قفسه آزمون', routing_code='cut',
    )
    post = Part.objects.create(
        material=mat, name='پایه', length=Decimal('60'), width=Decimal('60'),
        pname='قفسه آزمون', routing_code='cut',
    )
    ProductBOM.objects.create(product=product, part=side, quantity=2)
    ProductBOM.objects.create(product=product, part=shelf, quantity=3)
    ProductBOM.objects.create(product=product, part=back, quantity=1)
    ProductBOM.objects.create(product=product, part=post, quantity=2, model3d_role='post')
    return product, mat


class Model3DPayloadTests(TestCase):
    def setUp(self):
        self.product, self.mat = _make_world()

    def _payload(self):
        return build_model3d_payload(self.product)

    def test_roles_inferred_from_product_dims(self):
        data = self._payload()
        roles = {p['name']: p['role'] for p in data['parts']}
        self.assertEqual(roles['پنل کنار'], 'panel_v')   # ۱۸۰۰×۴۰۰ ≈ H×D
        self.assertEqual(roles['طبقه'], 'shelf')          # ۱۲۰۰×۴۰۰ ≈ W×D
        self.assertEqual(roles['پشت'], 'back')            # ۱۲۰۰×۱۸۰۰ ≈ W×H
        self.assertEqual(roles['پایه'], 'post')           # نقش صریح

    def test_bounds_from_typed_product_dims(self):
        data = self._payload()
        self.assertEqual(data['bounds'], {'w': 1200.0, 'h': 1800.0, 'd': 400.0})

    def test_thickness_from_material(self):
        data = self._payload()
        self.assertTrue(all(p['t'] == 16.0 for p in data['parts']))

    def test_qty_and_no_sensitive_fields(self):
        data = self._payload()
        shelf = next(p for p in data['parts'] if p['name'] == 'طبقه')
        self.assertEqual(shelf['qty'], 3)
        raw = str(data)
        for bad in ('barcode', 'f3', 'routing', 'price', 'base_price'):
            self.assertNotIn(bad, raw)

    def test_explicit_role_overrides_auto(self):
        row = ProductBOM.objects.get(product=self.product, part__name='طبقه')
        row.model3d_role = 'back'
        row.save()
        data = self._payload()
        roles = {p['name']: p['role'] for p in data['parts']}
        self.assertEqual(roles['طبقه'], 'back')

    def test_hide_excludes_part(self):
        row = ProductBOM.objects.get(product=self.product, part__name='پشت')
        row.model3d_role = 'hide'
        row.save()
        data = self._payload()
        self.assertNotIn('پشت', {p['name'] for p in data['parts']})

    def test_bounds_fallback_without_product_dims(self):
        self.product.length = None
        self.product.width = None
        self.product.height = None
        self.product.save()
        data = self._payload()
        self.assertEqual(data['bounds']['w'], 1800.0)   # بلندترین بعد قطعات
        self.assertEqual(data['bounds']['d'], 400.0)    # باریک‌ترین

    def test_empty_bom_returns_none(self):
        product = Product.objects.create(
            category=ProductCategory.objects.first(), name='بی‌فرمول', model3d_enabled=True,
        )
        self.assertIsNone(build_model3d_payload(product))

    def test_roles_map_exported(self):
        data = self._payload()
        self.assertEqual(data['roles'], dict(M3D_ROLE_CODES))


class Model3DEndpointTests(TestCase):
    def setUp(self):
        self.product, _ = _make_world()
        self.url = reverse('product_model3d_json', args=[self.product.slug])

    def test_enabled_product_returns_json(self):
        res = self.client.get(self.url)
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertTrue(data['ok'])
        self.assertEqual(data['units'], 'mm')
        self.assertEqual(len(data['parts']), 4)

    def test_disabled_product_is_404(self):
        """غیرفعال = خطای ساختاریافتهٔ not_published (مأموریت §۴) —
        کد خطای قابل‌تفکیک به‌جای ۴۰۴ مبهم."""
        self.product.model3d_enabled = False
        self.product.save()
        r = self.client.get(self.url)
        self.assertEqual(r.status_code, 403)
        self.assertEqual(r.json()['error']['code'], 'not_published')

    def test_unknown_slug_is_404(self):
        self.assertEqual(self.client.get(reverse('product_model3d_json', args=['نامعلوم-۱۲۳'])).status_code, 404)

    def test_inactive_hidden_from_anonymous_visible_to_staff(self):
        self.product.is_active = False
        self.product.save()
        self.assertEqual(self.client.get(self.url).status_code, 404)
        User.objects.create_superuser('r31staff', 'r31@example.com', 'r31pass')
        self.client.login(username='r31staff', password='r31pass')
        self.assertEqual(self.client.get(self.url).status_code, 200)


class Model3DToggleTests(TestCase):
    def setUp(self):
        self.product, _ = _make_world()
        self.product.model3d_enabled = False
        self.product.save()
        self.url = reverse('product_model3d_toggle', args=[self.product.pk])

    def test_admin_can_toggle(self):
        User.objects.create_superuser('r31admin', 'r31admin@example.com', 'r31pass')
        self.client.login(username='r31admin', password='r31pass')
        res = self.client.post(self.url)
        self.assertIn(res.status_code, (302, 303))
        self.product.refresh_from_db()
        self.assertTrue(self.product.model3d_enabled)
        self.client.post(self.url)
        self.product.refresh_from_db()
        self.assertFalse(self.product.model3d_enabled)

    def test_anonymous_cannot_toggle(self):
        res = self.client.post(self.url)
        self.assertIn(res.status_code, (302, 303))
        self.product.refresh_from_db()
        self.assertFalse(self.product.model3d_enabled)

    def test_get_does_not_change_state(self):
        User.objects.create_superuser('r31admin2', 'r31a2@example.com', 'r31pass')
        self.client.login(username='r31admin2', password='r31pass')
        self.client.get(self.url)
        self.product.refresh_from_db()
        self.assertFalse(self.product.model3d_enabled)


class Model3DPageTests(TestCase):
    def setUp(self):
        self.product, _ = _make_world()

    def test_storefront_shows_3d_when_enabled(self):
        url = reverse('storefront:product_detail', args=[self.product.slug])
        html = self.client.get(url).content.decode()
        self.assertIn('class="m3d"', html)
        self.assertIn('model3d.js', html)

    def test_storefront_hides_3d_when_disabled(self):
        self.product.model3d_enabled = False
        self.product.save()
        url = reverse('storefront:product_detail', args=[self.product.slug])
        html = self.client.get(url).content.decode()
        self.assertNotIn('class="m3d"', html)

    def test_product_doc_shows_3d_when_enabled(self):
        User.objects.create_superuser('r31doc', 'r31doc@example.com', 'r31pass')
        self.client.login(username='r31doc', password='r31pass')
        url = reverse('instructions:product_doc', args=[self.product.pk])
        html = self.client.get(url).content.decode()
        self.assertIn('class="m3d"', html)
