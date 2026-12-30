# -*- coding: utf-8 -*-
"""تست لایهٔ نگاشت هندسهٔ ظاهری (مرحلهٔ سوم ممیزی — r74).

محدودیت صریح: در مخزن هیچ مدل واقعی SketchUp نیست؛ خروجی OBJ این
تست‌ها صوری است — از خود solve ساخته می‌شود تا قرارداد نام‌گذاری و
راستی‌آزمایی راستی‌آزمایی شود. اعتبارسنجی با فایل واقعی SketchUp
کارگاه همچنان باز است (گزارش ممیزی).
"""

import json

from django.test import TestCase
from django.urls import reverse

from geometry.core.solve import solve
from geometry.services import save_revision
from geometry.tests._fixtures import cabinet
from geometry.visual import (MAX_OBJ_BYTES, VisualMapError,
                            import_visual_map, parse_obj_groups)
from product.models import Product, ProductCategory


def _product(name='نگاشت'):
    cat, _ = ProductCategory.objects.get_or_create(name='دستهٔ هندسه')
    return Product.objects.create(name=name, category=cat,
                                  slug=f'geo-vis-{name}')


def _box_obj(inst):
    """باکس نمونهٔ solve به‌شکل گروه OBJ با قرارداد شناسهٔ پایدار."""
    px, py, pz = inst['pos']
    sx, sy, sz = [s / 2 for s in inst['size']]
    vs = [(px + dx * sx, py + dy * sy, pz + dz * sz)
          for dx in (-1, 1) for dy in (-1, 1) for dz in (-1, 1)]
    lines = [f'g cf__inst__{inst["id"]}'] + [
        f'v {x} {y} {z}' for x, y, z in vs]
    return lines


def _obj_from_solve(doc, tweak=None, skip=None, extra=None,
                    use_name_for=None, shift=None):
    """خروجی OBJ صوری از solve — با تغییرات آزمایشی.

    tweak/skip/extra/use_name_for/shift: توابعی روی فهرست خط‌ها برای
    ساختن سناریوهای ناهم‌خوانی."""
    solved = solve(doc)
    assert solved['ok'], solved['errors']
    lines = ['# صادرهٔ آزمایشی از خود موتور']
    for inst in solved['instances']:
        if skip and skip(inst):
            continue
        if use_name_for and use_name_for(inst):
            body = _box_obj(inst)
            body[0] = f'g {inst["name"]}'      # فقط نام نمایشی (تطبیق ضعیف)
            lines += body
        else:
            g = _box_obj(inst)
            if shift and shift(inst):
                g = g[:1] + [
                    f'v {float(l.split()[1]) + 100} {l.split()[2]} '
                    f'{l.split()[3]}' for l in g[1:]]
            lines += g
    if extra:
        lines += ['g cf__inst__p_nist',
                  'v 0 0 0', 'v 10 10 10']      # گروه بی-تطبیق
    out = '\n'.join(lines) + '\n'
    if tweak:
        out = tweak(out)
    return out


class ParseObjTest(TestCase):
    """تجزیه‌گر OBJ — حداقلی و امن."""

    def test_groups_and_o_lines(self):
        text = ('v 1 2 3\n' 'g one\n' 'v 4 5 6\n' 'v 7 8 9\n'
                'o two\n' 'f 1 2 3\n' 'v 0 0 0\n')
        gs = parse_obj_groups(text)
        self.assertEqual([g['name'] for g in gs],
                         [None, 'one', 'two'])
        self.assertEqual(len(gs[1]['vertices']), 2)
        self.assertEqual(len(gs[2]['vertices']), 1)   # f نادیده گرفته شد

    def test_no_vertices_rejected(self):
        with self.assertRaises(VisualMapError):
            parse_obj_groups('# فقط کامنت\ng a\n')

    def test_size_cap(self):
        big = 'v 1 2 3\n' * (MAX_OBJ_BYTES // 8 + 10)
        with self.assertRaises(VisualMapError):
            import_visual_map(_product('بزرگ'), big)


class ImportVisualMapTest(TestCase):
    """نگاشت OBJ → نمونه‌های نقشه + زنجیرهٔ کامل + گزارش پوشش."""

    def setUp(self):
        self.p = _product()
        self.rev, _ = save_revision(self.p, cabinet(), 'bootstrap')
        self.doc = self.rev.data

    def _import(self, **kw):
        return import_visual_map(
            self.p, _obj_from_solve(self.doc, **kw))

    def test_full_chain_per_instance(self):
        """زنجیرهٔ ممیزی: مؤلفه → نمونه → قطعه → BOM → SCX برای هر نمونه.

        فیکسچر cabinet قطعه‌ها را از BOM می‌آورد (بدون فایل SCX)؛ برای
        اثبات حلقهٔ SCX، به وادار چپ یک فایل آرشیو نسبت می‌دهیم —
        همان شکل اسناد واقعی بوت‌استرپ (source: kind=scx)."""
        import copy
        doc = copy.deepcopy(self.doc)
        for p in doc['parts']:
            if p['id'] == 'p_side_l':
                p['source'] = {'kind': 'scx', 'file': 'x600.0.2.L'}
        p_fresh = Product.objects.get(pk=self.p.pk)
        save_revision(p_fresh, doc, 'edit')
        self.p = p_fresh
        stored = self._import()
        rep = stored['report']
        self.assertEqual(rep['n_matched'], rep['n_instances'])
        self.assertEqual(rep['n_unmatched'], 0)
        self.assertEqual(rep['n_missing'], 0)
        self.assertEqual(rep['n_weak_name_match'], 0)
        # نمونهٔ چندتایی: qty=2 → دو شناسهٔ پایدار جدا
        chain = {c['inst']: c for c in stored['chain']}
        self.assertIn('p_shelf2#1', chain)
        self.assertIn('p_shelf2#2', chain)
        # قطعهٔ وادار چپ: فایل SCX و سوراخ‌ها در زنجیره
        side = chain['p_side_l']
        self.assertEqual(side['part'], 'p_side_l')
        self.assertEqual(side['scx'], 'x600.0.2.L')
        self.assertTrue(side['holes'] >= 4)
        self.assertEqual(side['drift']['level'], 'ok')
        # bbox برای روکش صحنهٔ ویرایشگر (r75) — mm
        self.assertEqual(len(side['bbox']['lo']), 3)
        self.assertEqual(side['bbox']['size'], side['bbox']['size'])
        # ذخیره در تعریف محصول (نمونهٔ تازه — کشِ رابطهٔ کهنه نیست)
        from geometry.services import get_definition
        self.assertEqual(
            get_definition(Product.objects.get(pk=self.p.pk)).visual_map['report'],
            rep)

    def test_weak_name_match_warned(self):
        """گروهِ فقط-نامی = تطبیق ضعیف (مثل خانوادهٔ بوت‌استرپ)."""
        stored = self._import(use_name_for=lambda i: i['part'] == 'p_door')
        self.assertEqual(stored['report']['n_weak_name_match'], 1)
        door = next(c for c in stored['chain'] if c['part'] == 'p_door')
        self.assertEqual(door['match'], 'name')

    def test_unmatched_and_missing_reported(self):
        stored = self._import(skip=lambda i: i['part'] == 'p_loose1',
                             extra=True)
        rep = stored['report']
        self.assertEqual(rep['n_unmatched'], 1)   # cf__inst__p_nist
        self.assertEqual(rep['n_missing'], 1)      # p_loose1 بی‌تصویر
        self.assertEqual(rep['n_matched'], rep['n_instances'] - 1)
        self.assertIn('نقشه‌نشده', stored['unmatched'][0]['issue'])

    def test_drift_detected(self):
        """باکس جابه‌جاشده ۱۰۰میلی = دریفتِ bad گزارش می‌شود."""
        stored = self._import(shift=lambda i: i['part'] == 'p_bottom')
        bad = [c for c in stored['chain'] if c['drift']['level'] == 'bad']
        self.assertEqual(len(bad), 1)
        self.assertGreater(bad[0]['drift']['worst_mm'], 50.0)
        self.assertEqual(stored['report']['n_bad_drift'], 1)

    def test_blueprint_never_touched(self):
        before = json.dumps(self.rev.data, sort_keys=True)
        self._import(extra=True)
        self.rev.refresh_from_db()
        self.assertEqual(json.dumps(self.rev.data, sort_keys=True), before)
        # بازنگری تازه‌ای هم ساخته نمی‌شود — نگاشت ظاهری اصلاح نیست
        from geometry.models import GeometryRevision
        self.assertEqual(GeometryRevision.objects.filter(
            definition__product=self.p).count(), 1)

    def test_requires_blueprint_and_clean_solve(self):
        with self.assertRaises(VisualMapError):
            import_visual_map(_product('بی‌نقشه'), 'v 1 2 3\n')
        import copy
        broken = copy.deepcopy(cabinet())
        broken['joints'][0]['a']['hole'] = 'h_nist'
        save_revision(self.p, broken, 'edit')   # پیش‌نویس خراب مبنای نمایش
        with self.assertRaises(VisualMapError):
            import_visual_map(self.p, 'v 1 2 3\n')


class VisualEndpointTest(TestCase):
    """GET/POST لایهٔ نگاشت — درِ ورود از استودیو."""

    def setUp(self):
        self.p = _product('اندپوینت')
        save_revision(self.p, cabinet(), 'bootstrap')
        from django.contrib.auth.models import User
        self.client.force_login(
            User.objects.create_superuser('vis_admin', 'v@b.c', 'x'))
        self.url = reverse('product_geometry_visual', args=[self.p.pk])

    def test_post_import_and_get_report(self):
        obj_text = _obj_from_solve(cabinet())
        r = self.client.post(self.url, data=json.dumps({'obj': obj_text}),
                             content_type='application/json')
        self.assertEqual(r.status_code, 200)
        data = r.json()
        self.assertTrue(data['ok'])
        self.assertEqual(data['visual_map']['report']['n_unmatched'], 0)
        r2 = self.client.get(self.url)
        data2 = r2.json()
        self.assertTrue(data2['ok'])
        self.assertIn('summary', data2['visual_map']['report'])

    def test_post_plain_text_body(self):
        obj_text = _obj_from_solve(cabinet())
        r = self.client.post(self.url, data=obj_text,
                             content_type='text/plain')
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()['ok'])

    def test_post_bad_obj(self):
        r = self.client.post(self.url, data=json.dumps({'obj': ''}),
                             content_type='application/json')
        self.assertEqual(r.status_code, 400)

    def test_get_404_without_blueprint(self):
        p2 = _product('خالی')
        r = self.client.get(
            reverse('product_geometry_visual', args=[p2.pk]))
        self.assertEqual(r.status_code, 404)


    def test_studio_card_shows_report_and_import_door(self):
        """کارت موتور در استودیو: گزارش نگاشت + درِ ایمپورت OBJ."""
        from geometry.services import get_definition
        obj_text = _obj_from_solve(cabinet())
        self.client.post(self.url, data=json.dumps({'obj': obj_text}),
                         content_type='application/json')
        p_fresh = Product.objects.get(pk=self.p.pk)
        self.assertIsNotNone(get_definition(p_fresh).visual_map)
        r = self.client.get(
            reverse('product_assemble_studio', args=[self.p.pk]))
        self.assertEqual(r.status_code, 200)
        html = r.content.decode('utf-8')
        self.assertIn('هندسهٔ ظاهری (SketchUp/OBJ)', html)
        self.assertIn('geo-visual-file', html)
        summary = get_definition(p_fresh).visual_map['report']['summary']
        self.assertIn(summary.split('؛')[0].strip(), html)

    def test_requires_admin(self):
        from django.contrib.auth.models import User
        from django.test import Client
        c = Client()
        c.force_login(User.objects.create_user('plain', 'p@b.c', 'x'))
        r = c.get(self.url)
        # کاربر عادی → ریدایرکت (admin_required)
        self.assertEqual(r.status_code, 302)


# ── GLB (فرمت تبادلی §۸ — r82) ──────────────────────────────────────
import base64
import struct


def _glb_from_solve(doc, tweak_groups=None, shift=None):
    """GLB صوری از solve — هر نمونه یک node با نام قراردادی؛ باکس از
    min/max دو رأس ساخته می‌شود (تجزیه‌گر فقط به همین دو نقطه نیاز دارد)."""
    solved = solve(doc)
    assert solved['ok'], solved['errors']
    nodes = []
    for inst in solved['instances']:
        px, py, pz = inst['pos']
        sx, sy, sz = [s / 2 for s in inst['size']]
        if shift and shift(inst):
            px += 100
        nodes.append({
            'name': f'cf__inst__{inst["id"]}',
            'mesh': len(nodes),
            'translation': [0.0, 0.0, 0.0],
        })
        # مش در فایل واقعی bufferView دارد؛ این‌جا فقط عین ساختار glTF
        nodes[-1]['_bounds'] = (
            (px - sx, py - sy, pz - sz), (px + sx, py + sy, pz + sz))
    if tweak_groups:
        nodes = tweak_groups(nodes)
    meshes, accessors = [], []
    for n in nodes:
        lo, hi = n.pop('_bounds')
        accessors.append({
            'bufferView': 0, 'componentType': 5126,
            'count': 8, 'type': 'VEC3',
            'min': list(lo), 'max': list(hi),
        })
        meshes.append({'primitives': [
            {'attributes': {'POSITION': len(accessors) - 1}}]})
    gltf = {
        'asset': {'version': '2.0'},
        'scene': 0, 'scenes': [{'nodes': list(range(len(nodes)))}],
        'nodes': nodes, 'meshes': meshes, 'accessors': accessors,
        'bufferViews': [{'buffer': 0, 'byteOffset': 0, 'byteLength': 96}],
        'buffers': [{'byteLength': 96}],
    }
    js = json.dumps(gltf).encode('utf-8')
    js += b' ' * ((4 - len(js) % 4) % 4)
    bin_chunk = b'\x00' * 96 + b'\x00' * ((4 - 96 % 4) % 4)
    out = struct.pack('<III', 0x46546C67, 2,
                      12 + 8 + len(js) + 8 + len(bin_chunk))
    out += struct.pack('<II', len(js), 0x4E4F534A) + js
    out += struct.pack('<II', len(bin_chunk), 0x004E4942) + bin_chunk
    return out


class GlbVisualMapTest(TestCase):
    """فرمت تبادلی GLB — همان قرارداد نام‌گذاری، همان گزارش پوشش."""

    def setUp(self):
        self.p = _product('GLB')
        save_revision(self.p, cabinet(), 'bootstrap')

    def test_parse_glb_groups_bounds(self):
        from geometry.visual import parse_glb_groups
        data = _glb_from_solve(cabinet())
        groups = parse_glb_groups(data)
        self.assertEqual(len(groups), 9)          # cabinet = ۹ نمونه (قطعه‌ای qty=۲ دارد)
        g0 = groups[0]
        self.assertTrue(g0['name'].startswith('cf__inst__'))
        lo, hi = g0['vertices']
        self.assertTrue(all(lo[i] <= hi[i] for i in range(3)))

    def test_import_glb_full_chain(self):
        stored = import_visual_map(self.p, glb_data=_glb_from_solve(
            cabinet()))
        self.assertEqual(stored['format'], 'glb')
        rep = stored['report']
        self.assertEqual(rep['n_matched'], rep['n_instances'])
        self.assertEqual(rep['n_unmatched'], 0)
        self.assertEqual(rep['n_missing'], 0)
        self.assertEqual(rep['n_bad_drift'], 0)
        # زنجیرهٔ کامل هر نمونه
        c = stored['chain'][0]
        for key in ('inst', 'part', 'bom_part_id', 'scx', 'holes'):
            self.assertIn(key, c)

    def test_glb_rejects_transformed_nodes(self):
        from geometry.visual import parse_glb_groups
        data = _glb_from_solve(
            cabinet(), tweak_groups=lambda ns: [
                {**ns[0], 'scale': [2, 2, 2]}] + ns[1:])
        with self.assertRaises(VisualMapError) as ctx:
            parse_glb_groups(data)
        self.assertIn('چرخش/مقیاس', str(ctx.exception))

    def test_endpoint_base64_json(self):
        from django.urls import reverse
        from django.contrib.auth.models import User
        self.client.force_login(
            User.objects.create_superuser('glb_admin', 'g@b.c', 'x'))
        url = reverse('product_geometry_visual', args=[self.p.pk])
        data = _glb_from_solve(cabinet())
        r = self.client.post(
            url,
            data=json.dumps({'glb': base64.b64encode(data).decode()}),
            content_type='application/json')
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()['ok'])
        self.assertEqual(r.json()['visual_map']['format'], 'glb')

    def test_endpoint_octet_stream(self):
        from django.urls import reverse
        from django.contrib.auth.models import User
        self.client.force_login(
            User.objects.create_superuser('glb_admin2', 'g2@b.c', 'x'))
        url = reverse('product_geometry_visual', args=[self.p.pk])
        data = _glb_from_solve(cabinet())
        r = self.client.post(url, data=data,
                             content_type='application/octet-stream')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()['visual_map']['report']['n_matched'], 9)

    def test_both_formats_rejected(self):
        with self.assertRaises(VisualMapError):
            import_visual_map(self.p, obj_text='g a\nv 1 2 3\n',
                              glb_data=b'\x00' * 16)
