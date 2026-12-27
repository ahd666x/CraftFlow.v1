"""r50 — نمای سه‌بعدی کمد دایان۳۲ با مکانِ سرور + آپلود بافت متریال.

دنیای آزمون کپی همان کمد واقعی است (کمد۱: ۳۲×۶۰×۲۰۰ سانتی‌متر با وادار،
سقف، درب، کفه، طبقه، پشت‌بند، پاسنگ و پشت کار) تا رگرسیونِ چینش روی
همان داده‌ای که کاربر گزارش کرد بسته شود.
"""
from decimal import Decimal
from tempfile import TemporaryDirectory
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from product.models import (Material, Part, Product, ProductBOM,
                            ProductCategory)
from product.utils import build_model3d_payload


def _make_dayan32():
    """همان BOM کمد دایان۳۲ دیتابیس واقعی: ۳۲×۶۰×۲۰۰، ورق ۱۶ و ۳ میلی‌متر."""
    cat = ProductCategory.objects.create(name='کمد')
    melamin = Material.objects.create(name='melamin', thickness=Decimal('16.0'))
    hdf = Material.objects.create(name='3mm', thickness=Decimal('3.0'))
    product = Product.objects.create(
        category=cat, name='دایان32سانتیمتر', code='km1',
        length=32, width=60, height=200,
        model3d_enabled=True,
    )

    def part(name, l, w, mat):
        return Part.objects.create(
            material=mat, name=name,
            length=Decimal(l), width=Decimal(w),
            pname='دایان32سانتیمتر',
        )

    for name, l, w, mat in (
        ('وادار', '2000', '600', melamin),
        ('سقف', '288', '600', melamin),
        ('درب', '1940', '320', melamin),
        ('کفه', '600', '288', melamin),
        ('وادار', '2000', '600', melamin),
        ('طبقه', '581', '288', melamin),
        ('طبقه', '581', '288', melamin),
        ('طبقه', '581', '288', melamin),
        ('طبقه', '581', '288', melamin),
        ('پشت\u200cبند', '288', '250', melamin),
        ('پشت\u200cبند', '288', '250', melamin),
        ('پشت\u200cبند', '288', '250', melamin),
        ('پاسنگ', '288', '60', melamin),
        ('پاسنگ', '288', '60', melamin),
        ('پشت کار', '1924', '304', hdf),
    ):
        ProductBOM.objects.create(product=product, part=part(name, l, w, mat))
    return product, melamin, hdf


class Dayan32RoleTests(TestCase):
    def setUp(self):
        self.product, self.melamin, self.hdf = _make_dayan32()
        self.payload = build_model3d_payload(self.product)

    def _roles(self):
        return [p['role'] for p in self.payload['parts']]

    def test_roles_from_names(self):
        self.assertEqual(self._roles().count('panel_v'), 2)   # دو وادار
        self.assertEqual(self._roles().count('shelf'), 4)     # فقط طبقه‌ها
        self.assertEqual(self._roles().count('back'), 4)      # پشت‌بند×۳ + پشت کار
        self.assertIn('door', self._roles())
        self.assertIn('top', self._roles())
        self.assertIn('bottom', self._roles())
        self.assertEqual(self._roles().count('stretcher'), 2)  # پاسنگ‌ها

    def test_two_sides_left_and_right(self):
        """وادارِ راست دیگر غایب نیست: یک نمونه چپ، یک نمونه راست."""
        sides = [b for b in self.payload['boxes'] if b['role'] == 'panel_v']
        self.assertEqual(len(sides), 2)
        xs = sorted(b['pos'][0] for b in sides)
        self.assertEqual(xs, [8.0, 312.0])   # t/2 و W−t/2

    def test_shelves_horizontal_between_floor_and_top(self):
        shelves = [b for b in self.payload['boxes'] if b['role'] == 'shelf']
        self.assertEqual(len(shelves), 4)
        for b in shelves:
            self.assertEqual(b['size'][1], 16.0)          # افقی: ضخامت در y
            self.assertEqual(b['size'][2], 581.0)         # عمق واقعی ۵۸۱
        ys = [b['pos'][1] for b in shelves]
        self.assertEqual(ys, sorted(ys))                  # از پایین به بالا
        self.assertGreater(min(ys), 76.0)                 # بالای کفه
        self.assertLess(max(ys), 1984.0)                  # زیر سقف

    def test_top_and_bottom_horizontal(self):
        top = next(b for b in self.payload['boxes'] if b['role'] == 'top')
        self.assertEqual(top['pos'][1], 1992.0)
        self.assertEqual(top['size'][1], 16.0)
        bottom = next(b for b in self.payload['boxes'] if b['role'] == 'bottom')
        self.assertEqual(bottom['pos'][1], 68.0)          # روی پاسنگ ۶۰میلی

    def test_backboard_strips_same_layer_spread(self):
        """پشت‌بندها هم‌لایه (لبهٔ پشت) و پخش می‌شوند: اولی روی کفه، آخری زیر سقف."""
        strips = [b for b in self.payload['boxes']
                  if b['role'] == 'back' and b['name'] == 'پشت\u200cبند']
        self.assertEqual(len(strips), 3)
        for b in strips:
            self.assertEqual(b['size'][0], 288.0)         # پهنا در x
            self.assertEqual(b['size'][1], 250.0)         # بلندی در y
            self.assertEqual(b['size'][2], 16.0)
        self.assertEqual(len({b['pos'][2] for b in strips}), 1)   # هم‌لایه
        ys = [b['pos'][1] for b in strips]
        self.assertEqual(ys, sorted(ys))                  # از پایین به بالا
        self.assertAlmostEqual(ys[0] - 125.0, 76.0, places=1)    # پایینِ اولی روی کفه
        self.assertAlmostEqual(ys[-1] + 125.0, 1984.0, places=1)  # بالای آخری زیر سقف

    def test_back_panel_in_groove_in_front_of_strips(self):
        """پشت کار ۳میلی داخل شیار ۱۶میلی‌متری از لبهٔ پشت؛ جلوی پشت‌بندها."""
        full = next(b for b in self.payload['boxes'] if b['name'] == 'پشت کار')
        self.assertEqual(full['size'][2], 3.0)
        strips_z = next(b for b in self.payload['boxes']
                        if b['name'] == 'پشت\u200cبند')['pos'][2]
        self.assertGreater(full['pos'][2], strips_z)
        # صفحهٔ پشت از ۱۶ تا ۱۹ میلی‌متر از لبهٔ پشت (شیار ۱۶میلی‌متری)
        self.assertAlmostEqual(full['pos'][2] - full['size'][2] / 2, 16.0, places=1)

    def test_stretcher_plinth_at_bottom_front_and_back(self):
        rails = [b for b in self.payload['boxes'] if b['role'] == 'stretcher']
        self.assertEqual(len(rails), 2)
        for b in rails:
            self.assertEqual(b['size'][1], 60.0)          # عمودی، نه طبقه
            self.assertEqual(b['pos'][1], 30.0)
        zs = sorted(b['pos'][2] for b in rails)
        self.assertEqual(zs, [8.0, 592.0])                # عقب و جلو

    def test_single_door_open_from_left_hinge(self):
        door = next(b for b in self.payload['boxes'] if b['role'] == 'door')
        self.assertEqual(door['rot'][1], -70.0)
        self.assertGreater(door['pos'][2], 600.0)         # بیرونِ عمق، سمت بیننده
        self.assertLess(door['pos'][0], 160.0)            # متمایل به لولای چپ

    def test_bounds_and_no_sensitive_fields(self):
        self.assertEqual(self.payload['bounds'],
                         {'w': 320.0, 'h': 2000.0, 'd': 600.0})
        raw = str(self.payload)
        for bad in ('barcode', 'f3', 'routing', 'base_price'):
            self.assertNotIn(bad, raw)

    def test_parts_carry_material_id(self):
        mats = {p['mat'] for p in self.payload['parts']}
        self.assertEqual(mats, {self.melamin.pk, self.hdf.pk})

    def test_endpoint_returns_boxes(self):
        res = self.client.get(reverse('product_model3d_json',
                                      args=[self.product.slug]))
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertTrue(data['boxes'])
        self.assertIn('tex', data)


class MaterialTextureTests(TestCase):
    def setUp(self):
        self.product, self.melamin, self.hdf = _make_dayan32()

    def test_payload_tex_without_texture_is_none(self):
        payload = build_model3d_payload(self.product)
        self.assertEqual(payload['tex'][self.melamin.pk], None)

    def test_payload_tex_with_uploaded_texture(self):
        self.melamin.texture = SimpleUploadedFile(
            'walnut.jpg', b'fake-bytes', content_type='image/jpeg')
        # آدرس فقط به مسیر تکیه دارد؛ ذخیرهٔ واقعی فایل لازم نیست
        self.melamin.texture.name = 'material_textures/walnut.jpg'
        self.melamin.save()
        payload = build_model3d_payload(self.product)
        self.assertIn('material_textures/', payload['tex'][self.melamin.pk])

    def test_non_image_extension_rejected(self):
        self.melamin.texture = SimpleUploadedFile(
            'shell.txt', b'not-an-image', content_type='text/plain')
        with self.assertRaises(Exception):
            self.melamin.full_clean()


class TextureMediaAccessTests(TestCase):
    """بافت متریال باید مثل عکس محصول برای فروشگاهِ بدون ورود در دسترس باشد."""

    @override_settings(MEDIA_ROOT=None)
    def test_material_textures_prefix_is_public(self):
        from storefront.views import PUBLIC_MEDIA_PREFIXES
        self.assertIn('material_textures/', PUBLIC_MEDIA_PREFIXES)

    def test_public_media_view_serves_texture_without_login(self):
        from django.test import override_settings
        with TemporaryDirectory() as tmp:
            import os
            os.makedirs(os.path.join(tmp, 'material_textures'))
            with open(os.path.join(tmp, 'material_textures', 't.png'), 'wb') as f:
                f.write(b'png-bytes')
            with override_settings(MEDIA_ROOT=tmp):
                res = self.client.get('/media/material_textures/t.png')
            self.assertEqual(res.status_code, 200)
