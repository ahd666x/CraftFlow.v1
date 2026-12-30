# -*- coding: utf-8 -*-
"""گاردهای مسیرهای Legacy — مأموریت §۱۳: مسیر قدیمی برای محصولِ موتوری
قابل‌شناسایی و صادقانه رد می‌شود، نه بی‌اثر و گمراه‌کننده.

- POST مانیفست قدیمی (drill_connections) روی محصول دارای نقشهٔ تأییدشده
  → 409؛ خروجی ماشین آن را نادیده می‌گرفت و کاربر گمان می‌کرد ذخیره شده.
"""

import json

from django.test import TestCase, override_settings
from django.urls import reverse

from geometry.services import bootstrap_product_blueprint, draft_revision

from .test_bootstrap_real import FIX, _product


def _admin(client):
    from django.contrib.auth.models import User
    u = User.objects.create_superuser('guard_admin', 'g@b.c', 'x')
    client.force_login(u)
    return u


@override_settings(DR_SOURCE_DIR=str(FIX / 'dayan32'))
class LegacyManifestGuardTest(TestCase):
    def setUp(self):
        self.p = _product(['melamin.CUT', '3mm.CUT'], 'dayan32')
        bootstrap_product_blueprint(self.p)
        from ._helpers import approve_all_blueprint_items
        approve_all_blueprint_items(self.p)
        self.client.force_login(_admin(self.client))

    def test_post_legacy_manifest_on_engine_product_is_409(self):
        """محصول موتوری: ذخیرهٔ connections قدیمی رد می‌شود (409) —
        مسیر درست = ویرایشگر بازنگری‌ها."""
        url = reverse('product_drillgen_manifest', args=[self.p.pk])
        r = self.client.post(url, data=json.dumps({'connections': []}),
                             content_type='application/json')
        self.assertEqual(r.status_code, 409)
        body = r.json()
        self.assertFalse(body['ok'])
        self.assertIn('ویرایشگر نقشهٔ هندسی', body['errors'][0])
        # GET همچنان مانیفست موتور را می‌دهد
        r = self.client.get(url)
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()['ok'])

    def test_post_legacy_manifest_on_legacy_product_still_works(self):
        """محصول بدون نقشه: مسیر قدیمی (دایان۳۲/آرشیو) دست‌نخورده است."""
        from product.models import Product
        legacy = Product.objects.create(
            name='قدیمی', category=self.p.category, slug='legacy-guard')
        legacy.bom.set([pb for pb in self.p.bom.all()])
        url = reverse('product_drillgen_manifest', args=[legacy.pk])
        r = self.client.post(url, data=json.dumps({'connections': []}),
                             content_type='application/json')
        self.assertNotEqual(r.status_code, 409)
