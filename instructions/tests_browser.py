"""تست‌های مرورگر دستورالعمل‌ها: گروه‌بندی بر اساس محصول و نمایش محصول‌های بدون دستورالعمل."""
from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from instructions.models import WorkInstruction
from instructions.tests import _base_data
from product.models import Part, Product


class KnowledgeBrowserGroupingTests(TestCase):
    """مرورگر: هر محصول با دستورالعمل‌های خودش، محصول بدون دستورالعمل هم دیده می‌شود."""

    @classmethod
    def setUpTestData(cls):
        _base_data(cls)
        cls.staff = User.objects.create_user('staffer4', password='x', is_staff=True)
        cls.other = Product.objects.create(category=cls.category, name='کنسول آرمان', base_price=1000)
        cls.empty = Product.objects.create(category=cls.category, name='محصول تازه', base_price=1000)
        WorkInstruction.objects.create(product=cls.product, station='cnc', title='دستورالعمل فیدان')
        WorkInstruction.objects.create(product=cls.other, station='pvc', kind=WorkInstruction.KIND_WARNING,
                                       title='دستورالعمل آرمان')
        part = Part.objects.create(material=cls.mdf_raw, name='قطعه جدا', pname='x',
                                   length=10, width=10, routing_code='cnc')
        WorkInstruction.objects.create(part=part, station='dr', title='دستورالعمل قطعه')

    def _page(self, params=None):
        self.client.force_login(self.staff)
        resp = self.client.get(reverse('instructions:browser'), params or {})
        self.assertEqual(resp.status_code, 200)
        names = lambda key: {g['product'].name: g for g in resp.context[key]}
        return resp, names('groups_with'), names('groups_empty')

    def test_products_with_instructions_first_empty_ones_separate(self):
        resp, with_ins, empty = self._page()
        self.assertEqual(set(with_ins), {'میز فیدان', 'کنسول آرمان'})
        self.assertEqual(set(empty), {'محصول تازه'})
        self.assertContains(resp, 'شروع نوشتن')
        self.assertContains(resp, 'محصولات بدون دستورالعمل (1)')

    def test_instructions_stay_under_their_own_product(self):
        _resp, with_ins, _empty = self._page()
        titles = {name: [i.title for st in g['stations'] for i in st['items']] for name, g in with_ins.items()}
        self.assertEqual(titles['میز فیدان'], ['دستورالعمل فیدان'])
        self.assertEqual(titles['کنسول آرمان'], ['دستورالعمل آرمان'])

    def test_collapsed_without_search_open_with_search(self):
        _resp, with_ins, _empty = self._page()
        self.assertFalse(any(g['open'] for g in with_ins.values()))
        _resp, with_ins, _empty = self._page({'q': 'آرمان'})
        self.assertEqual(set(with_ins), {'کنسول آرمان'})
        self.assertTrue(with_ins['کنسول آرمان']['open'])

    def test_search_matches_product_name_even_without_instructions(self):
        _resp, with_ins, empty = self._page({'q': 'تازه'})
        self.assertEqual(with_ins, {})
        self.assertEqual(set(empty), {'محصول تازه'})

    def test_no_match_shows_empty_message(self):
        resp, with_ins, empty = self._page({'q': 'چیزی-که-نیست'})
        self.assertEqual((with_ins, empty), ({}, {}))
        self.assertContains(resp, 'موردی پیدا نشد')

    def test_part_level_instructions_in_own_section(self):
        resp, with_ins, _empty = self._page()
        self.assertEqual([g['part'].name for g in resp.context['part_groups']], ['قطعه جدا'])
        self.assertContains(resp, 'دستورالعمل قطعه')
        titles = [i.title for g in with_ins.values() for st in g['stations'] for i in st['items']]
        self.assertNotIn('دستورالعمل قطعه', titles)
