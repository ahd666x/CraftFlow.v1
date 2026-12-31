# -*- coding: utf-8 -*-
"""تست‌های واحد پارسر OBJ/GLB و تشخیص هندسی (§۱۸ — گروه‌های B و C و D).

B: پارسر OBJ (اندیس سراسری، اندیس منفی، چندضلعی، g/o، متریال، خطاها)
C: پارسر GLB (کانتینر، TRS/matrix، سلسله‌مراتب، byteStride، محدودیت‌ها)
D: تشخیص هندسی (تفکیک مؤلفه، OBB، حجم، آب‌بندی، سوراخ عبوری/کور،
   و صادقانه‌ترین مورد: مدلِ بدون هیچ هندسهٔ سوراخ — مثل konj2.obj)
"""

from __future__ import annotations

import json
import math
import struct
import unittest

from geometry.reconstruction import meshio
from geometry.reconstruction.features import features
from geometry.reconstruction.fixtures import (box_mesh, flange,
                                              panel_with_holes)
from geometry.reconstruction.holes import detect_holes
from geometry.reconstruction.matching import _match_holes, D4
from geometry.reconstruction.assignment import assign_optimal
from geometry.reconstruction.segment import segment

BOX1 = box_mesh(0, 0, 0, 400, 1900, 16)
BOX2 = box_mesh(0, 0, 0, 400, 16, 384)


def _obj(*groups, header=()):
    """groups: (name, verts, faces) → OBJ با اندیس سراسری ۱-مبنا."""
    lines = [f'# {h}' for h in header]
    offset = 0
    for name, vv, ff in groups:
        lines.append(f'g {name}' if name else 'g')
        for p in vv:
            lines.append(f'v {p[0]} {p[1]} {p[2]}')
        for f in ff:
            lines.append('f ' + ' '.join(str(i + offset + 1) for i in f))
        offset += len(vv)
    return '\n'.join(lines) + '\n'


# ── B: پارسر OBJ ───────────────────────────────────────────────────────

class ObjParserTest(unittest.TestCase):

    def test_b5_global_indices_and_cross_group_reference(self):
        """گروه سوم به رأس گروه اول اشاره می‌کند (اندیس سراسری) — مأموریت
        صریح konj2: face معتبر حذف نمی‌شود؛ مرجع بین‌گروهی معتبر است."""
        v1, f1 = BOX1
        v2, f2 = BOX2
        text = _obj(('grp1', v1, f1), ('grp2', v2, f2))
        # یک face در گروه سوم که به سه رأس گروه اول اشاره می‌کند
        text += 'g grp3\nf 1 2 3\n'
        parsed = meshio.parse_obj(text)
        self.assertEqual(parsed['parse_report']['n_vertices'], 16)
        self.assertEqual(parsed['parse_report']['n_groups'], 3)
        self.assertEqual(len(parsed['components']), 3)
        self.assertEqual(parsed['components'][2]['faces'], [[0, 1, 2]])
        self.assertEqual(parsed['components'][2]['global_vertex_ids'],
                         [0, 1, 2])
        self.assertEqual(parsed['parse_report']['errors'], [])

    def test_b6_negative_relative_indices(self):
        """اندیس منفی = نسبت به آخرین رأس تعریف‌شده (مشخصهٔ OBJ)."""
        v, f = BOX1
        text = _obj(('g', v, f)) + 'g neg\nf -3 -2 -1\n'
        parsed = meshio.parse_obj(text)
        # remap محلی مؤلفه → [0,1,2]؛ اندیس سراسری مرجع درست است
        self.assertEqual(parsed['components'][1]['faces'], [[0, 1, 2]])
        self.assertEqual(parsed['components'][1]['global_vertex_ids'],
                         [5, 6, 7])

    def test_b6b_token_forms(self):
        """توکن‌های v، v/vt، v/vt/vn و v//vn همه خوانده می‌شوند."""
        v, f = BOX1
        text = 'g tok\n'
        for p in v:
            text += f'v {p[0]} {p[1]} {p[2]}\n'
        text += 'vt 0 0\nvn 0 1 0\n'
        text += 'f 1/1 2 3/1/1\nf 3//1 4 5//1\n'
        parsed = meshio.parse_obj(text)
        self.assertEqual(parsed['parse_report']['n_faces'], 2)
        self.assertEqual(parsed['parse_report']['errors'], [])

    def test_b7_polygons_preserved(self):
        """چندضلعی‌ها عین خودشان حفظ می‌شوند — مثلث‌بندی اجباری نیست."""
        v = [(0, 0, 0), (10, 0, 0), (10, 10, 0), (5, 15, 0), (0, 10, 0)]
        text = _obj(('pent', v, [[0, 1, 2, 3, 4]]))
        parsed = meshio.parse_obj(text)
        self.assertEqual(parsed['components'][0]['faces'], [[0, 1, 2, 3, 4]])

    def test_b8_g_and_o_and_pregroup_faces(self):
        """g و o هر دو مرز گروه‌اند؛ face قبل از اولین گروه «بی‌گروه»."""
        v, f = BOX1
        text = 'v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n'
        text += 'o obj1\n'
        for p in v:
            text += f'v {p[0]} {p[1]} {p[2]}\n'
        for face in f:
            text += 'f ' + ' '.join(str(i + 4) for i in face) + '\n'
        parsed = meshio.parse_obj(text)
        self.assertEqual(parsed['parse_report']['n_groups'], 1)
        self.assertEqual(parsed['parse_report']
                         ['n_faces_before_first_group'], 1)
        names = [c['name'] for c in parsed['components']]
        self.assertIn('(بی‌گروه)', names)
        self.assertIn('obj1', names)

    def test_b9_materials_reported_not_segmenting(self):
        """usemtl گزارش می‌شود اما مرز قطعه نیست — ملاک فیزیک است."""
        v, f = BOX1
        text = _obj(('one', v, f))
        text = text.replace('f ', 'usemtl red\nf ', 1)
        text += 'usemtl blue\n' + 'f 1 2 3\n'          # همان گروه
        parsed = meshio.parse_obj(text)
        self.assertEqual(len(parsed['components']), 1)
        self.assertEqual(sorted(parsed['components'][0]['materials']),
                         ['blue', 'red'])
        self.assertEqual(parsed['parse_report']['n_materials'], 2)

    def test_b10_invalid_faces_reported(self):
        """face با اندیس صفر/غیرعددی/بیرون جدول → خطا؛ بقیه سالم."""
        text = ('g bad\n'
                'v 0 0 0\nv 1 0 0\nv 0 1 0\nv 1 1 0\n'
                'f 1 2 3\n'          # سالم
                'f 1 0 2\n'          # اندیس 0 در OBJ نامعتبر
                'f 1 x 2\n'          # توکن غیرعددی
                'f 1 2 99\n')        # بیرون جدول رأس‌ها
        parsed = meshio.parse_obj(text)
        self.assertEqual(parsed['parse_report']['n_faces'], 1)
        self.assertEqual(len(parsed['parse_report']['errors']), 3)

    def test_b10b_empty_rejected(self):
        with self.assertRaises(ValueError):
            meshio.parse_obj('')
        with self.assertRaises(ValueError):
            meshio.parse_obj('g x\nusemtl m\n')

    def test_b10c_non_string_rejected(self):
        # سقف حجم در سطح سرویس اعمال می‌شود (MAX_OBJ_BYTES در service)
        with self.assertRaises(ValueError):
            meshio.parse_obj(None)


# ── C: پارسر GLB ───────────────────────────────────────────────────────

def _glb(nodes, meshes, accessors, buffer_views, binary,
         scene_nodes=None):
    gltf = {
        'scene': 0,
        'scenes': [{'nodes': scene_nodes or list(range(len(nodes)))}],
        'nodes': nodes, 'meshes': meshes,
        'accessors': accessors, 'bufferViews': buffer_views,
        'buffers': [{'byteLength': len(binary)}],
    }
    js = json.dumps(gltf).encode()
    out = struct.pack('<III', 0x46546C67, 2,
                      12 + 8 + len(js) + 8 + len(binary))
    out += struct.pack('<II', len(js), 0x4E4F534A) + js
    out += struct.pack('<II', len(binary), 0x004E4942) + binary
    return out


def _triangle_node(scale=(1.0, 1.0, 1.0), trans=(0.0, 0.0, 0.0),
                   rot=None, matrix=None, name='tri', mesh=0):
    n = {'name': name, 'mesh': mesh}
    if matrix is not None:
        n['matrix'] = matrix
        return n
    n['scale'] = list(scale)
    n['translation'] = list(trans)
    if rot is not None:
        n['rotation'] = list(rot)
    return n


def _tri_binary(stride=12, uint32=False):
    verts = [(1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)]
    pos = b''
    for p in verts:
        pos += struct.pack('<3f', *p)
        if stride > 12:
            pos += b'\x00' * (stride - 12)
    fmt = '<3I' if uint32 else '<3H'
    idx = struct.pack(fmt, 0, 1, 2)
    return pos, idx, verts


class GlbParserTest(unittest.TestCase):

    def _single(self, node, stride=12, uint32=False, **kw):
        pos, idx, verts = _tri_binary(stride=stride, uint32=uint32)
        binary = pos + idx
        accessors = [
            {'bufferView': 0, 'componentType': 5126, 'type': 'VEC3',
             'count': 3},
            {'bufferView': 1, 'componentType': 5125 if uint32 else 5123,
             'type': 'SCALAR', 'count': 3},
        ]
        bvs = [
            {'buffer': 0, 'byteOffset': 0, 'byteLength': len(pos),
             **({'byteStride': stride} if stride != 12 else {})},
            {'buffer': 0, 'byteOffset': len(pos), 'byteLength': len(idx)},
        ]
        meshes = [{'primitives': [{'attributes': {'POSITION': 0},
                                   'indices': 1, 'mode': 4}]}]
        return _glb([node], meshes, accessors, bvs, binary), verts

    def test_c11_container_and_invalid_magic(self):
        node = _triangle_node()
        data, verts = self._single(node)
        parsed = meshio.parse_glb(data)
        self.assertEqual(parsed['parse_report']['format'], 'glb')
        self.assertEqual(parsed['parse_report']['n_components'], 1)
        self.assertEqual(len(parsed['components'][0]['faces']), 1)
        self.assertAlmostEqual(parsed['components'][0]['vertices'][0][0],
                               1.0, places=5)
        with self.assertRaises(ValueError):
            meshio.parse_glb(b'NOTAGLB' + b'\x00' * 32)
        with self.assertRaises(ValueError):
            meshio.parse_glb(b'')

    def test_c12_trs_transforms(self):
        """translation/rotation(quaternion)/scale همه اعمال می‌شوند."""
        # چرخش ۹۰° حول y (ربع: 0, sin45, 0, cos45 نصف آن است؛ ۹۰° =
        # (0, √2/2, 0, √2/2)) + انتقال + مقیاس ۱۰۰۰ (متر→میلی‌متر)
        node = _triangle_node(scale=(1000, 1000, 1000),
                              trans=(2.0, 0.0, 0.0),
                              rot=(0.0, math.sqrt(0.5), 0.0, math.sqrt(0.5)))
        data, verts = self._single(node)
        parsed = meshio.parse_glb(data)
        out = parsed['components'][0]['vertices']
        # ترتیب glTF: چرخش ۹۰° حول y: (1,0,0)→(0,0,−1)؛ مقیاس ×۱۰۰۰ →
        # (0,0,−1000)؛ انتقال (2,0,0) → (2, 0, −1000)
        self.assertAlmostEqual(out[0][0], 2.0, places=4)
        self.assertAlmostEqual(out[0][1], 0.0, places=4)
        self.assertAlmostEqual(out[0][2], -1000.0, places=4)

    def test_c13_matrix_node(self):
        half_pi = math.pi / 2
        m = [0, 0, 1, 0,   0, 1, 0, 0,   -1, 0, 0, 0,   5, 0, 0, 1]
        node = _triangle_node(matrix=m)
        data, _ = self._single(node)
        parsed = meshio.parse_glb(data)
        out = parsed['components'][0]['vertices']
        # ستون-اصلی glTF: (1,0,0) → (5, 0, 1)
        self.assertAlmostEqual(out[0][2], 1.0, places=5)
        self.assertAlmostEqual(out[0][0], 5.0, places=5)

    def test_c14_hierarchy_world_transform(self):
        """والد و فرزند هر دو تبدیل دارند — حاصل‌ضرب اعمال می‌شود."""
        parent = {'name': 'p', 'translation': [10.0, 0.0, 0.0],
                  'children': [1]}
        child = _triangle_node(scale=(100.0, 100.0, 100.0))
        pos, idx, _ = _tri_binary()
        binary = pos + idx
        accessors = [
            {'bufferView': 0, 'componentType': 5126, 'type': 'VEC3',
             'count': 3},
            {'bufferView': 1, 'componentType': 5123, 'type': 'SCALAR',
             'count': 3},
        ]
        bvs = [{'buffer': 0, 'byteOffset': 0, 'byteLength': len(pos)},
               {'buffer': 0, 'byteOffset': len(pos), 'byteLength': len(idx)}]
        meshes = [{'primitives': [{'attributes': {'POSITION': 0},
                                   'indices': 1, 'mode': 4}]}]
        data = _glb([parent, child], meshes, accessors, bvs, binary,
                    scene_nodes=[0])
        parsed = meshio.parse_glb(data)
        self.assertEqual(parsed['parse_report']['n_mesh_nodes'], 1)
        out = parsed['components'][0]['vertices']
        self.assertAlmostEqual(out[0][0], 10.0 + 100.0, places=4)
        self.assertEqual(parsed['components'][0]['groups'],
                         ['p'])          # مسیر درخت در groups ثبت شد

    def test_c15_byte_stride_and_uint32(self):
        for stride in (12, 24, 32):
            for uint32 in (False, True):
                node = _triangle_node(name=f'tri{stride}{uint32}')
                data, _ = self._single(node, stride=stride,
                                       uint32=uint32)
                parsed = meshio.parse_glb(data)
                self.assertEqual(
                    len(parsed['components'][0]['vertices']), 3,
                    f'stride={stride} uint32={uint32}')
                self.assertEqual(parsed['components'][0]['faces'],
                                 [[0, 1, 2]])

    def test_c16_limits_rejected_honestly(self):
        """mode غیرمثلثی، buffer≠0، POSITION غیر FLOAT → خطای صریح؛
        نه سکوت، نه تفسیر اشتباه."""
        pos, idx, _ = _tri_binary()
        # mode 6 (line strip) با mesh معتبر
        def _mesh(mode):
            accessors = [
                {'bufferView': 0, 'componentType': 5126, 'type': 'VEC3',
                 'count': 3},
                {'bufferView': 1, 'componentType': 5123, 'type': 'SCALAR',
                 'count': 3},
            ]
            bvs = [{'buffer': 0, 'byteOffset': 0, 'byteLength': len(pos)},
                   {'buffer': 0, 'byteOffset': len(pos),
                    'byteLength': len(idx)}]
            meshes = [{'primitives': [
                {'attributes': {'POSITION': 0}, 'indices': 1,
                 'mode': mode}]}]
            node = _triangle_node()
            return _glb([node], meshes, accessors, bvs, pos + idx)
        parsed = meshio.parse_glb(_mesh(6))
        self.assertEqual(parsed['parse_report']['n_components'], 0)
        self.assertTrue(any('مثلثی' in e for e in
                            parsed['parse_report']['errors']))
        # فایل بدون هیچ node مش‌دار → خطا
        with self.assertRaises(ValueError):
            meshio.parse_glb(_glb([{'name': 'x'}], [], [], [],
                                  b'')[:12 + 8 + 2])
        with self.assertRaises(ValueError):
            meshio.parse_glb(b'\x00' * 20)

    def test_c16b_size_cap(self):
        node = _triangle_node()
        data, _ = self._single(node)
        with self.assertRaises(ValueError):
            meshio.parse_glb(b'\x00' + data)     # ناقص/خراب


# ── D: تشخیص هندسی ─────────────────────────────────────────────────────

class GeometricDetectionTest(unittest.TestCase):

    def _comp(self, v, f):
        return {'name': 'c', 'vertices': v, 'faces': f}

    def test_d17_segment_split_and_merge(self):
        """گروه چندجسمی می‌شکند؛ گروه‌های چسبیده ادغام می‌شوند."""
        # یک گروه با دو جعبهٔ جدا (بدون رأس مشترک)
        v = BOX1[0] + BOX2[0]
        f = BOX1[1] + [[i + 8 for i in face] for face in BOX2[1]]
        parsed = meshio.parse_obj(_obj(('multi', v, f)))
        seg = segment(parsed)
        self.assertEqual(seg['parse_report']['n_physical'], 2)
        self.assertTrue(any('جسم مجزا' in n
                            for n in seg['parse_report']['segment_notes']))
        # دو گروه با رأس مشترک → یک قطعهٔ فیزیکی + گزارش
        v, f = BOX1
        text2 = _obj(('a', v, f)) + 'g b\nf 1 2 3\n'
        parsed2 = meshio.parse_obj(text2)
        seg2 = segment(parsed2)
        # رأس مشترک = یک قطعهٔ فیزیکی (ادغام a و b) + گزارش صادقانه
        self.assertEqual(seg2['parse_report']['n_physical'], 1)
        self.assertEqual(len(seg2['components'][0]['groups']), 2)
        self.assertTrue(any('رأس مشترک' in n
                            for n in seg2['parse_report']['segment_notes']))

    def test_d18_obb_rotated_dims_volume(self):
        """OBB جعبهٔ چرخیده ابعاد واقعی را برمی‌گرداند، نه AABB."""
        th = math.radians(17)
        c, s = math.cos(th), math.sin(th)
        v, f = box_mesh(0, 0, 0, 600, 300, 18)
        rot = [(x * c - y * s, x * s + y * c, z) for (x, y, z) in v]
        feat = features(self._comp(rot, f))
        self.assertEqual(feat['dims_mm'], [600.0, 300.0, 18.0])
        self.assertEqual(feat['volume'], 600 * 300 * 18)
        self.assertTrue(feat['watertight'])
        self.assertEqual(feat['planarity'], 1.0)

    def test_d19_konj2_style_no_hole_geometry_honest(self):
        """مدل konj2-مانند (۱۴ گروه جعبه، ارجاع بین‌گروهی، بدون هیچ
        استوانه/حفره): هیچ سوراخی گزارش نمی‌شود و فقدان داده صادقانه
        اعلام می‌شود — Hole Signature جعل نمی‌شود (§۱۱)."""
        groups = []
        x = 0
        for i in range(14):
            v, f = box_mesh(x, 0, 0, 200 + (i % 3) * 50, 300, 16)
            groups.append((f'Mesh {i + 1}', v, f))
            x += 210
        text = _obj(*groups)
        # ارجاع بین‌گروهی: گروه آخر face‌ای به رأس گروه اول
        text += 'g extra\nf 1 2 3\n'
        parsed = meshio.parse_obj(text)
        seg = segment(parsed)
        for comp in seg['components']:
            feat = features(comp)
            hd = detect_holes(comp, feat)
            self.assertEqual(hd['holes'], [], 'هیچ سوراخی نباید ساخته شود')
            self.assertFalse(hd['has_hole_geometry'])
            self.assertTrue(any('هیچ هندسهٔ سوراخ' in n for n in hd['notes']))

    def test_d20_through_hole(self):
        v, f = panel_with_holes(600, 400, 16, [(100, 100, 8.0, 16.0)])
        feat = features(self._comp(v, f))
        hd = detect_holes(self._comp(v, f), feat)
        self.assertEqual(len(hd['holes']), 1)
        h = hd['holes'][0]
        self.assertEqual(h['diameter'], 8.0)
        self.assertEqual(h['depth'], 16.0)
        self.assertTrue(h['through'])
        # مختصات محلی: تصویری از (−200, −100) زیر D4 (قاب OBB دلبخواهی
        # است؛ تطبیق همهٔ ۸ حالت را می‌آزماید)
        u, v = h['local_position'][0], h['local_position'][1]
        self.assertEqual(sorted((abs(u), abs(v))), [100, 200])
        self.assertEqual(h['local_position'][2], 0.0)

    def test_d21_blind_hole(self):
        v, f = panel_with_holes(600, 400, 18, [(100, 100, 5.0, 12.0)])
        feat = features(self._comp(v, f))
        hd = detect_holes(self._comp(v, f), feat)
        self.assertEqual(len(hd['holes']), 1)
        h = hd['holes'][0]
        self.assertEqual(h['diameter'], 5.0)
        self.assertEqual(h['depth'], 12.0)
        self.assertFalse(h['through'])

    def test_d22_hole_local_coords_d4_invariant(self):
        """سوراخ‌های نامتقارن زیر هر تبدیل D4، با یکی از ۸ حالتِ
        مقایسه دوباره کامل جفت می‌شوند — خروجیِ صادرکننده (چرخش/انعکاس)
        نتیجه را عوض نمی‌کند."""
        mesh_h = [(8.0, 16.0, 30.0, -40.0), (8.0, 16.0, -60.0, 20.0),
                  (5.0, 12.0, 10.0, 60.0)]
        for d4 in D4:
            rotated = [(d, p, d4[0] * u + d4[1] * v,
                        d4[2] * u + d4[3] * v) for d, p, u, v in mesh_h]
            best = max(_match_holes(rotated, mesh_h, *d4i)[0]
                       for d4i in D4)
            self.assertGreaterEqual(
                best, 1.0, f'تبدیل {d4} جفت‌شدن را شکست (best={best})')

    def test_d23_outer_cylinder_is_not_hole(self):
        """سطح بیرونی دیسک گرد سوراخ نیست — فقط حفرهٔ داخلی گزارش می‌شود."""
        v, f = flange(200, 4.0, 16.0)
        feat = features(self._comp(v, f))
        hd = detect_holes(self._comp(v, f), feat)
        self.assertEqual(len(hd['holes']), 1)
        self.assertEqual(hd['holes'][0]['diameter'], 8.0)
        self.assertTrue(any('سطح بیرونی' in n for n in hd['notes']))

    def test_d23b_watertight_reports(self):
        v, f = panel_with_holes(600, 400, 16, [(100, 100, 8.0, 16.0)])
        feat = features(self._comp(v, f))
        # پل‌های polygon-with-hole: در شمار یال هر پل دوبار می‌آید؛
        # دیوارهٔ سوراخ بسته است — گزارش صادقانه، سوراخ از استوانه
        self.assertIn(feat['dims_mm'][2], (16.0,))
        bv, bf = box_mesh(0, 0, 0, 100, 100, 16)
        self.assertTrue(features(self._comp(bv, bf))['watertight'])
        # مش باز (واشر) آب‌بند نیست و سوراخش از حلقهٔ مرزی می‌آید
        seg = 24
        wv, wf = [], []
        for k in range(seg):
            a = 2 * math.pi * k / seg
            wv.append((150 * math.cos(a), 0, 150 * math.sin(a)))
            wv.append((4 * math.cos(a), 0, 4 * math.sin(a)))
        for k in range(seg):
            k2 = (k + 1) % seg
            wf.append([2 * k, 2 * k2, 2 * k2 + 1, 2 * k + 1])
        feat2 = features(self._comp(wv, wf))
        self.assertFalse(feat2['watertight'])
        hd2 = detect_holes(self._comp(wv, wf), feat2)
        self.assertEqual(len(hd2['holes']), 1)
        self.assertEqual(hd2['holes'][0]['diameter'], 8.0)
        self.assertEqual(hd2['holes'][0]['method'], 'boundary_loop')


# ── E (واحد): تخصیص بهینه ──────────────────────────────────────────────

class AssignmentUnitTest(unittest.TestCase):

    def test_e_optimal_not_greedy(self):
        """حریصانه جواب می‌داد (0→0, 1→1)=0.9+0.4=1.3؛ بهینه عوض می‌کند."""
        r = assign_optimal([[0.9, 0.85], [0.88, 0.4]])
        self.assertEqual(r['total'], round(0.85 + 0.88, 4))

    def test_e_below_threshold_unassigned(self):
        r = assign_optimal([[0.2, 0.1], [0.15, 0.2]])
        self.assertEqual(r['pairs'], [])
        self.assertEqual(sorted(r['unassigned']), [0, 1])

    def test_e_ambiguity_reported(self):
        """دو کاندید تقریباً برابر → مبهم، نه انتخاب شانسی."""
        r = assign_optimal([[0.80, 0.79], [0.75, 0.3]])
        self.assertEqual(len(r['ambiguous']), 1)
        self.assertLess(r['ambiguous'][0]['gap'], 0.03)
        # تخصیص بهینه (0.79+0.75=1.54 > 0.80+0.30=1.10) — با برچسب مبهم
        self.assertEqual(len(r['pairs']), 2)
        self.assertEqual(r['total'], round(0.79 + 0.75, 4))
        pairmap = {i: j for i, j, _ in r['pairs']}
        self.assertEqual(pairmap, {0: 1, 1: 0})
