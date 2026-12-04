"""فیلترهای ورودی نامعتبر در صفحات انبار برش نباید ۵۰۰ بدهند."""
from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse


class StockFilterInputTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_superuser('cut-filter-admin', 'a@example.test', 'pw')

    def setUp(self):
        self.client.force_login(self.admin)

    def test_history_with_non_numeric_material(self):
        response = self.client.get(reverse('cutting:history'), {'material': 'abc'})
        self.assertEqual(response.status_code, 200)

    def test_stock_list_with_garbage_filters(self):
        response = self.client.get(reverse('cutting:inventory'), {'material': 'abc', 'thickness': 'x'})
        self.assertEqual(response.status_code, 200)
