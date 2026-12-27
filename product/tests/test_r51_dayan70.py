"""r51 — نمای سه‌بعدی کمد دایان۷۰: چینش کشوها (کلاف، درب کشو، کفه کشو)،
درب‌های پهلو‌به‌پهلو و زون طبقه‌ها.

دنیای آزمون کپیِ همان BOM واقعی دیتابیس کاربر است (کمد ۷۰×۶۰×۲۰۰ با
۱۲ کلاف کشو، ۳ درب کشو، کفه کشو، دو لنگهٔ درب و دو طبقه) تا باگ «کلاف‌های
کشو و درب کشوها و درب‌ها درست اسمبل نشد» روی همان داده بسته شود.
"""
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse

from product.models import (Material, Part, Product, ProductBOM,
                            ProductCategory)
from product.utils import build_model3d_payload


def _make_dayan70():
    """همان BOM کمد دایان۷۰ دیتابیس واقعی: ۷۰×۶۰×۲۰۰، ورق ۱۶ و ۳ میلی‌متر."""
    cat = ProductCategory.objects.create(name='کمد')
    melamin = Material.objects.create(name='melamin', thickness=Decimal('16.0'))
    hdf = Material.objects.create(name='3mm', thickness=Decimal('3.0'))
    product = Product.objects.create(
        category=cat, name='دایان70سانتیمتر', code='km3',
        length=70, width=60, height=200,
        model3d_enabled=True,
    )

    def part(name, l, w, mat):
        return Part.objects.create(
            material=mat, name=name,
            length=Decimal(str(l)), width=Decimal(str(w)),
            pname='دایان70سانتیمتر',
        )

    for name, l, w, mat, qty in (
        ('سقف', '668', '600', melamin, 1),
        ('کلاف کشو', '610', '150', melamin, 1),
        ('کلاف کشو', '610', '150', melamin, 1),
        ('کلاف کشو', '610', '150', melamin, 1),
        ('کلاف کشو', '500', '150', melamin, 1),
        ('کلاف کشو', '500', '150', melamin, 1),
        ('کلاف کشو', '500', '150', melamin, 1),
        ('کلاف کشو', '500', '150', melamin, 1),
        ('کلاف کشو', '500', '150', melamin, 1),
        ('کلاف کشو', '500', '150', melamin, 1),
        ('وادار', '2000', '600', melamin, 1),
        ('وادار', '2000', '600', melamin, 1),
        ('درب', '1331', '348.5', melamin, 1),
        ('درب', '1331', '348.5', melamin, 1),
        ('کفه', '668', '600', melamin, 1),
        ('طبقه', '668', '580', melamin, 1),
        ('طبقه', '668', '580', melamin, 1),
        ('پشتبند', '668', '250', melamin, 1),
        ('پشتبند', '668', '250', melamin, 1),
        ('پشتبند', '668', '250', melamin, 1),
        ('درب کشو', '700', '200', melamin, 1),
        ('درب کشو', '700', '200', melamin, 1),
        ('درب کشو', '700', '200', melamin, 1),
        ('پاسنگ', '668', '60', melamin, 1),
        ('پاسنگ', '668', '60', melamin, 1),
        ('کلاف کشو', '484', '80', melamin, 1),
        ('کلاف کشو', '484', '80', melamin, 1),
        ('کلاف کشو', '484', '80', melamin, 1),
        ('پشت کار', '1924', '684', hdf, 1),
        ('کفه کشو', '625', '500', hdf, 1),
    ):
        ProductBOM.objects.create(product=product, part=part(name, l, w, mat),
                                  quantity=qty)
    return product, melamin, hdf


class Dayan70RoleTests(TestCase):
    """حدس نقش از نام قطعه — «درب کشو» نقش درب نمی‌گیرد."""

    def setUp(self):
        self.product, self.melamin, self.hdf = _make_dayan70()
        self.payload = build_model3d_payload(self.product)
        self.parts = self.payload['parts']

    def test_roles_from_names(self):
        roles = [p['role'] for p in self.parts]
        self.assertEqual(roles.count('drawer_front'), 3)   # درب کشو ×۳
        self.assertEqual(roles.count('drawer_box'), 12)    # کلاف کشو ×۱۲
        self.assertEqual(roles.count('drawer_bottom'), 1)  # کفه کشو
        self.assertEqual(roles.count('door'), 2)           # دو لنگهٔ درب
        self.assertEqual(roles.count('panel_v'), 2)
        self.assertEqual(roles.count('shelf'), 2)
        self.assertEqual(roles.count('back'), 4)           # پشتبند×۳ + پشت کار
        self.assertEqual(roles.count('stretcher'), 2)

    def test_drawer_roles_in_choices(self):
        self.assertIn('drawer_front', self.payload['roles'])
        self.assertIn('drawer_box', self.payload['roles'])
        self.assertIn('drawer_bottom', self.payload['roles'])


class Dayan70DrawerAssemblyTests(TestCase):
    """جعبهٔ هر کشو: دو دیوارهٔ کنار، دیوار پشت، ریل جلو، کفه و دو کلاف فلزی.

    کشوها بین کفه و زون درب پله‌ای بیرون کشیده می‌شوند (پایینی بیشتر) و
    لبه‌هایشان در نمای روبه‌رو بسته (x2d) رسم می‌شود."""

    def setUp(self):
        self.product, _, _ = _make_dayan70()
        self.payload = build_model3d_payload(self.product)
        self.boxes = self.payload['boxes']

    def _role(self, role):
        return [b for b in self.boxes if b['role'] == role]

    def test_three_fronts_stacked_full_width(self):
        fronts = self._role('drawer_front')
        self.assertEqual(len(fronts), 3)
        for b in fronts:
            self.assertEqual(b['size'][0], 700.0)          # تمام عرض
            self.assertEqual(b['size'][1], 200.0)
            self.assertEqual(b.get('x2d'), 350.0)          # بسته در نمای روبه‌رو
        ys = sorted(b['pos'][1] for b in fronts)
        self.assertEqual([round(y) for y in ys], [176, 378, 580])   # بالای کفه
        # هیچ لبهٔ کشو در زون درب نیست
        self.assertLess(max(ys) - 100, 682.0)

    def test_staggered_pullout_bottom_most(self):
        fronts = sorted(self._role('drawer_front'), key=lambda b: b['pos'][1])
        zs = [b['pos'][2] for b in fronts]
        self.assertGreater(zs[0], zs[1])                   # پایینی بیشتر بیرون
        self.assertGreater(zs[1], zs[2])
        for b in fronts:
            self.assertGreater(b['pos'][2], 600.0)         # همه بیرون کادر عمق

    def test_each_drawer_has_two_side_walls(self):
        sides = [b for b in self._role('drawer_box') if b['size'][0] <= 20]
        self.assertEqual(len(sides), 6)                    # ۲ دیواره × ۳ کشو
        xs = sorted({round(b['pos'][0]) for b in sides})
        self.assertEqual(xs, [36, 664])                    # چپ و راست
        for b in sides:
            self.assertEqual(b['size'][1], 150.0)          # بلندی جعبه = کلاف ۱۵۰
            self.assertEqual(b['size'][2], 500.0)          # عمق جعبه = کلاف ۵۰۰

    def test_back_wall_and_front_rail_per_drawer(self):
        backs = [b for b in self._role('drawer_box') if b['size'][0] > 400
                 and b['size'][1] > 100]
        rails = [b for b in self._role('drawer_box') if b['size'][1] < 100]
        self.assertEqual(len(backs), 3)                    # دیوار پشت ۶۱۰ هر کشو
        self.assertEqual(len(rails), 3)                    # ریل ۴۸۴×۸۰ هر کشو
        for b in backs:
            self.assertEqual(b['size'][0], 596.0)          # داخل عرض جعبه
        for b in rails:
            self.assertEqual((b['size'][0], b['size'][1]), (484.0, 80.0))
            # ریل جلو: جلوتر از دیوار پشت همان کشو
            back = next(x for x in backs
                        if abs(x['pos'][1] - b['pos'][1]) < 200)
            self.assertGreater(b['pos'][2], back['pos'][2])

    def test_metal_slides_decorative(self):
        slides = self._role('slide')
        self.assertEqual(len(slides), 6)                   # ۲ ریل × ۳ کشو
        xs = sorted({round(b['pos'][0]) for b in slides})
        self.assertEqual(xs, [22, 678])                    # بیرون دیوارهٔ جعبه
        self.assertNotIn('slide', [p['role'] for p in self.payload['parts']])

    def test_drawer_bottom_inside_first_box(self):
        bottoms = self._role('drawer_bottom')
        self.assertEqual(len(bottoms), 1)                  # BOM فقط یک کفه کشو
        b = bottoms[0]
        self.assertEqual(b['size'][1], 3.0)                # ورق ۳میلی افقی
        self.assertLess(b['pos'][1], 200.0)                # داخل کشوی پایین
        self.assertLess(b['size'][0], 625.1)               # داخل عرض جعبه

    def test_boxes_inside_bounds(self):
        import math
        W = self.payload['bounds']['w']
        H = self.payload['bounds']['h']
        D = self.payload['bounds']['d']
        for b in self.boxes:
            px, py, pz = b['pos']
            dx, dy, dz = b['size']
            ry = (b.get('rot') or [0, 0, 0])[1]
            if ry:
                c, s = abs(math.cos(math.radians(ry))), abs(math.sin(math.radians(ry)))
                dx, dz = dx * c + dz * s, dx * s + dz * c
            self.assertLessEqual(py + dy / 2, H + 1, b['name'])
            self.assertGreaterEqual(py - dy / 2, -1, b['name'])
            if not ry:
                self.assertLessEqual(px + dx / 2, W + 1, b['name'])
                self.assertLessEqual(pz + dz / 2, D + 260, b['name'])


class Dayan70DoorAndShelfZoneTests(TestCase):
    """دو لنگهٔ باریک پهلو‌به‌پهلو می‌نشیند (اولی باز از لولای چپ) و
    طبقه‌ها فقط در زون درب — نه وسط کشوها."""

    def setUp(self):
        self.product, _, _ = _make_dayan70()
        self.payload = build_model3d_payload(self.product)
        self.boxes = self.payload['boxes']

    def test_two_leaves_side_by_side(self):
        doors = [b for b in self.boxes if b['role'] == 'door']
        self.assertEqual(len(doors), 2)
        by_rot = {b['rot'][1]: b for b in doors}
        self.assertIn(-70.0, by_rot)
        self.assertIn(0.0, by_rot)
        # لنگهٔ باز: از لولای چپِ نیمهٔ خودش بیرون می‌چرخد
        opened = by_rot[-70.0]
        self.assertLess(opened['pos'][0], 160.0)
        self.assertGreater(opened['pos'][2], 600.0)
        self.assertEqual(opened['x2d'], 175.0)             # بسته: وسط نیمهٔ چپ
        closed = by_rot[0.0]
        self.assertEqual(closed['pos'][0], 525.0)          # وسط نیمهٔ راست
        self.assertEqual(closed['x2d'], 525.0)
        # هر دو لنگه هم‌سطح بالای کشوها تا زیر سقف
        for b in doors:
            self.assertGreater(b['pos'][1], 682.0)
            self.assertLess(b['pos'][1], 2000.0)

    def test_shelves_only_above_drawer_zone(self):
        shelves = [b for b in self.boxes if b['role'] == 'shelf']
        self.assertEqual(len(shelves), 2)
        for b in shelves:
            self.assertGreater(b['pos'][1], 682.0)         # بالای سه کشو (۶۸۲)
            self.assertEqual(b['size'][1], 16.0)           # افقی
        ys = sorted(b['pos'][1] for b in shelves)
        self.assertEqual(ys, sorted(ys))

    def test_plinth_and_floor_below_drawers(self):
        plinths = [b for b in self.boxes if b['role'] == 'stretcher']
        self.assertEqual(len(plinths), 2)
        for b in plinths:
            self.assertEqual(b['size'][1], 60.0)
            self.assertEqual(b['pos'][1], 30.0)
        bottom = next(b for b in self.boxes if b['role'] == 'bottom')
        self.assertEqual(bottom['pos'][1], 68.0)           # روی پاسنگ

    def test_endpoint_returns_boxes(self):
        res = self.client.get(reverse('product_model3d_json',
                                      args=[self.product.slug]))
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertTrue(data['boxes'])
        roles = [b['role'] for b in data['boxes']]
        self.assertIn('drawer_front', roles)
        self.assertIn('slide', roles)
