# -*- coding: utf-8 -*-
"""تست بازگشت ابعاد — سناریوی ۲۶ مأموریت: ۲۰۰۰ → ۲۲۰۰ → ۲۰۰۰.

هندسهٔ برگشتی باید با هندسهٔ اولیه یکسان باشد (تعیّن و بازگشت‌پذیری
قواعد): سوراخ ثابت همان‌جا، سوراخ وابسته به قاعده برگشته، اتصال‌ها
سالم. این نیمهٔ گم‌شدهٔ سناریوی اصلی §۹ بود.
"""

import json

from django.test import TestCase, override_settings

from geometry.core.solve import solve
from geometry.services import bootstrap_product_blueprint, draft_revision

from .test_bootstrap_real import FIX, _product


@override_settings(DR_SOURCE_DIR=str(FIX / 'dayan32'))
class SizeRoundTripTest(TestCase):
    """کمد واقعی ۳۲×۶۰×۲۰۰: H=۲۰۰۰ → H=۲۲۰۰ → H=۲۰۰۰."""

    def setUp(self):
        self.p = _product(['melamin.CUT', '3mm.CUT'], 'dayan32')
        bootstrap_product_blueprint(self.p)
        from ._helpers import approve_all_blueprint_items
        approve_all_blueprint_items(self.p)
        self.doc = draft_revision(self.p).data

    def test_2200_then_back_to_2000_is_identical(self):
        base = solve(self.doc)
        self.assertTrue(base['ok'], base['errors'])
        up = solve(self.doc, {'H': 2200})
        self.assertTrue(up['ok'], up['errors'])
        back = solve(self.doc, {'H': 2000})
        self.assertTrue(back['ok'], back['errors'])
        # تعیّن کامل: برگشت به اندازهٔ اولیه همان هندسه را می‌دهد
        self.assertEqual(
            json.dumps(base, sort_keys=True),
            json.dumps(back, sort_keys=True),
            'بازگشت به ابعاد قبلی باید هندسهٔ اولیه را عیناً بازتولید کند')
        # و در ۲۲۰۰ واقعاً چیزی جابه‌جا شده بود (نه اینکه هیچ تغییری نباشد)
        self.assertNotEqual(
            json.dumps(base, sort_keys=True),
            json.dumps(up, sort_keys=True))

    def test_up_and_back_keep_all_joints_aligned(self):
        """هم‌راستایی سوراخ‌ها در هر سه اندازه برقرار می‌ماند (§۹-۹)."""
        for given in ({}, {'H': 2200}, {'H': 2000}):
            res = solve(self.doc, given)
            self.assertTrue(res['ok'], res['errors'])
            bad = [j['id'] for j in res['joints'] if not j['ok']]
            self.assertEqual(bad, [], f'اتصال شکسته در {given or "پیش‌فرض"}')
