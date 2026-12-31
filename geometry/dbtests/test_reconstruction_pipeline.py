# -*- coding: utf-8 -*-
"""تست‌های سرتاسری تشخیص هندسی (§۱۸) — گروه‌های A و E و D-صادقانه.

مهم‌ترین خواستهٔ مأموریت: تشخیص قطعه از OBJ/GLB نباید به نام گروه
(Mesh1/Mesh2/Group/Untitled) وابسته باشد. این‌جا سه آزمون استقلال از
نام اجرا می‌شود (تغییر نام، جابه‌جایی ترتیب، نام‌های بی‌معنا) و
تطبیق امضا با SCX + تخصیص بهینه + بازسازی اتصال سرتاسری را می‌سنجد.

مدل آزمایشی: دو وادار رو‌به‌رو (سوراخ ثابت + سوراخ اتصال جفت‌شده) +
یک تسمهٔ بی‌سوراخ — عین ساختار مینیمال کابینت؛ مش‌ها با نام‌های
بی‌معنا (Mesh 1 / Group 2 / Untitled) صادر می‌شوند تا هیچ مسیر
نام‌محوری پاس نشود.
"""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

from django.test import TestCase, override_settings

from geometry.core.solve import solve
from geometry.reconstruction.fixtures import (box_mesh, obj_text,
                                              panel_with_holes,
                                              rename_groups, reorder_groups)
from geometry.reconstruction.service import (
    GeometricImportError, analyze_visual_geometry)
from geometry.services import save_revision
from product.models import (Material, Part, Product, ProductBOM,
                            ProductCategory)

_TMP = Path(tempfile.mkdtemp(prefix='cf-recon-'))


# ── سند نقشهٔ آزمایشی ──────────────────────────────────────────────────

def _doc():
    """دو وادار روبه‌رو + تسمه؛ اتصال j1 از دو سوراخ رو‌به‌رو."""
    return {
        'schema_version': 1, 'units': 'mm',
        'params': [
            {'key': 'W', 'label': 'پهنا', 'expr': 600, 'min': 300,
             'max': 900, 'body': 'W'},
            {'key': 'thick', 'label': 'ضخامت ورق', 'expr': 16, 'min': 8,
             'max': 25},
            {'key': 'jy', 'label': 'ارتفاع اتصال', 'expr': 300, 'min': 50,
             'max': 500},
        ],
        'parts': [
            {'id': 'p_side_l', 'name': 'وادار چپ', 'role': 'panel_v',
             'size': {'L': 800, 'Wd': 500, 'T': 'thick'},
             'anchor': {'kind': 'plane', 'pos': {'x': 8, 'y': 400,
                                                 'z': 250}},
             'orient': {'u': [0, 1, 0], 'v': [0, 0, -1], 'n6': [1, 0, 0]},
             'source': {'kind': 'scx', 'file': 'X1'}, 'barcode': 'X1',
             'status': 'approved',
             'holes': [
                 {'k': 'h_fix', 'kind': 'drill', 'face': '6', 'x': 100,
                  'y': 50, 'dia': 10, 'depth': 12, 'rule': 'fixed'},
                 {'k': 'h_joint', 'kind': 'drill', 'face': '6', 'x': 'jy',
                  'y': 50, 'dia': 10, 'depth': 12, 'rule': 'joint',
                  'ref': {'joint': 'j1', 'axis': 'y'}},
             ]},
            {'id': 'p_side_r', 'name': 'وادار راست', 'role': 'panel_v',
             'size': {'L': 800, 'Wd': 500, 'T': 'thick'},
             'anchor': {'kind': 'plane', 'pos': {'x': 592, 'y': 400,
                                                 'z': 250}},
             'orient': {'u': [0, 1, 0], 'v': [0, 0, -1],
                        'n6': [-1, 0, 0]},
             'source': {'kind': 'scx', 'file': 'X2'}, 'barcode': 'X2',
             'status': 'approved',
             'holes': [
                 # سوراخ ثابت در سمت مقابل — قطعه‌ها از نظر هندسه متمایز
                 {'k': 'h_fix', 'kind': 'drill', 'face': '6', 'x': 700,
                  'y': 450, 'dia': 10, 'depth': 12, 'rule': 'fixed'},
                 {'k': 'h_joint', 'kind': 'drill', 'face': '6', 'x': 'jy',
                  'y': 50, 'dia': 10, 'depth': 12, 'rule': 'joint',
                  'ref': {'joint': 'j1', 'axis': 'y'}},
             ]},
            {'id': 'p_loose', 'name': 'تسمه', 'role': 'part',
             'size': {'L': 300, 'Wd': 60, 'T': 16},
             'anchor': {'kind': 'loose'},
             'source': {'kind': 'bom'}},
        ],
        'joints': [
            {'id': 'j1', 'kind': 'confirmat', 'desc': 'وادار چپ ↔ راست',
             'a': {'part': 'p_side_l', 'hole': 'h_joint'},
             'b': {'part': 'p_side_r', 'hole': 'h_joint'},
             'coord': {'expr': 'jy'}, 'status': 'approved',
             'confidence': 'high'},
        ],
        'constraints': [],
        'meta': {'origin': 'test-recon'},
    }


SCX_TEMPLATE = """<?xml version="1.0" encoding="utf-8"?>
<Root Cad="BuiltInCad" version="2.0">
  <Project><Panels>
    <Panel ID="{fid}" Name="t" Length="{L}" Width="{Wd}" Thickness="16">
      <Machines>
        <Machining Type="2" Face="5" X="{x1}" Y="{y1}" Diameter="10" Depth="12" />
        <Machining Type="2" Face="5" X="{x2}" Y="{y2}" Diameter="10" Depth="12" />
      </Machines>
    </Panel>
  </Panels></Project>
</Root>
"""


def _write_scx(folder, fid, L, Wd, holes):
    xml = SCX_TEMPLATE.format(fid=fid, L=L, Wd=Wd,
                              x1=holes[0][0], y1=holes[0][1],
                              x2=holes[1][0], y2=holes[1][1])
    (Path(folder) / f'{fid}.scx').write_text(xml, encoding='utf-8')


def _archive(tmp=None):
    """آرشیو آزمایشی: X1/X2 مالِ این محصول + ZZ متعلق به محصول دیگر."""
    folder = Path(tmp or _TMP) / 'archive'
    folder.mkdir(parents=True, exist_ok=True)
    _write_scx(folder, 'X1', 800, 500, [(100, 50), (300, 50)])
    _write_scx(folder, 'X2', 800, 500, [(700, 450), (300, 50)])
    # فایل بیگانه: بارکدِ محصول دیگر — هرگز وارد تحلیل این محصول نمی‌شود
    _write_scx(folder, 'ZZ', 800, 500, [(100, 50), (300, 50)])
    return folder


# ── ساخت مش از نمونه‌های حل‌شده (بدون هیچ قرارداد نام) ────────────────

def _panel_group(inst, holes):
    """نمونهٔ حل‌شده → (رئوس جهان، وجه‌ها) تخته با سوراخ از صورت ۶."""
    L, Wd, T = inst['L'], inst['Wd'], inst['T']
    u, n6, v = inst['u_hat'], inst['n6'], inst['v_hat']
    pos = inst['pos']
    vv, ff = panel_with_holes(L, Wd, T, holes)
    out = []
    for (x, y, z) in vv:
        out.append(tuple(
            pos[k] + (x - L / 2) * u[k] + (y - T / 2) * n6[k]
            + (z - Wd / 2) * v[k] for k in range(3)))
    return out, ff


def _mesh_obj(solved, names=('Mesh 1', 'Group 2', 'Untitled')):
    """OBJ از کل کابینت آزمایشی — نام گروه‌ها بی‌معنا و بی‌قرارداد."""
    groups = []
    by_part = {}
    for inst in solved['instances']:
        by_part.setdefault(inst['part'], []).append(inst)
    side_l = by_part['p_side_l'][0]
    side_r = by_part['p_side_r'][0]
    loose = by_part['p_loose'][0]
    # سوراخ‌ها در مختصات محلی قطعه (u,v) — همان SCX
    groups.append((names[0], *_panel_group(side_l, [(100, 50, 10, 12),
                                                    (300, 50, 10, 12)])))
    groups.append((names[1], *_panel_group(side_r, [(700, 450, 10, 12),
                                                     (300, 50, 10, 12)])))
    lv, lf = box_mesh(0, 0, 0, 300, 60, 16)
    lx, ly, lz = loose['pos']
    sx, sy, sz = loose['size']
    groups.append((names[2],
                   [(lx - sx / 2 + x, ly - sy / 2 + y, lz - sz / 2 + z)
                    for (x, y, z) in lv], lf))
    return obj_text(groups, comments=['تست تشخیص هندسی'])


class _PipelineBase(TestCase):
    """محصول + نقشه + آرشیو SCX مال؛ solve سالم."""

    def setUp(self):
        self.archive = _archive()
        cat, _ = ProductCategory.objects.get_or_create(name='تشخیص هندسی')
        mat, _ = Material.objects.get_or_create(name='melamin',
                                                defaults={'thickness': 16})
        self.product = Product.objects.create(
            name='تشخیص هندسی', category=cat, slug='recon-e2e')
        for f3, L, W, qty, name in [
                ('X1', 800, 500, 1, 'وادار چپ'),
                ('X2', 800, 500, 1, 'وادار راست'),
                ('', 300, 60, 1, 'تسمه')]:
            part = Part.objects.create(name=name, f2=name, f3=f3,
                                       length=L, width=W, material=mat)
            ProductBOM.objects.create(product=self.product, part=part,
                                      quantity=qty)
        rev, errors = save_revision(self.product, _doc(), origin='test')
        self.assertEqual(errors, [])
        self.rev = rev

    def _analyze(self, obj_text_str):
        with override_settings(DR_SOURCE_DIR=str(self.archive)):
            return analyze_visual_geometry(self.product,
                                           obj_text=obj_text_str)

    def _pairs(self, proposal):
        """نام گروه → نام نمونهٔ تخصیص‌یافته (کلید پایدار بین اجراها —
        شناسهٔ مؤلفه صرفاً موضعی است و با ترتیب گروه‌ها عوض می‌شود)."""
        out = {}
        for c in proposal['components']:
            if c['match'].get('inst_name'):
                out[c['groups'][0]] = c['match']['inst_name']
        return out


@override_settings(DR_SOURCE_DIR=str(_TMP))
class GeometricPipelineTest(_PipelineBase):

    def test_full_pipeline_matches_without_names(self):
        """E2E: مش با نام‌های بی‌معنا → تطبیق درست با SCX + نمونه‌ها."""
        solved = solve(self.rev.data)
        self.assertTrue(solved['ok'], solved['errors'])
        proposal = self._analyze(_mesh_obj(solved))
        # همهٔ مؤلفه‌ها تطبیق خوردند — بدون هیچ نگاهی به نام گروه
        self.assertEqual(proposal['report']['n_components'], 3)
        self.assertEqual(proposal['report']['n_matched'], 3)
        self.assertEqual(proposal['report']['n_unmatched'], 0)
        self.assertEqual(proposal['report']['n_ambiguous'], 0)
        self.assertEqual(proposal['report']['n_missing'], 0)
        # نگاشت قطعه→نمونه: هر مؤلفه به نمونهٔ خودش
        by_group = {}
        for c in proposal['components']:
            by_group[c['groups'][0]] = c['match']['inst_name']
        self.assertEqual(by_group.get('Mesh 1'), 'وادار چپ')
        self.assertEqual(by_group.get('Group 2'), 'وادار راست')
        self.assertEqual(by_group.get('Untitled'), 'تسمه')
        # سوراخ‌ها: هر تخته ۲ سوراخ از SCX جفت شد
        for c in proposal['components']:
            if c['id'] != 'c2':          # تسمه بی‌سوراخ
                self.assertEqual(c['n_holes'], 2)
                self.assertEqual(c['match']['n_holes_matched'], 2)
        self.assertTrue(proposal['report']['has_hole_geometry'])
        self.assertEqual(proposal['report']['n_holes_found'], 4)

    def test_a1_rename_groups_same_result(self):
        """A1: تغییر نام گروه‌ها نباید نتیجه را عوض کند."""
        solved = solve(self.rev.data)
        mapping = {'Mesh 1': 'Untitled 7', 'Group 2': 'Mesh 2',
                   'Untitled': 'وادار چپ'}
        base = self._analyze(_mesh_obj(solved))
        renamed = self._analyze(rename_groups(_mesh_obj(solved), mapping))
        base_pairs = self._pairs(base)
        renamed_pairs = self._pairs(renamed)
        # هر گروهِ تغییرنام‌یافته باید به همان نمونهٔ قبل بنشیند
        for g, inst in base_pairs.items():
            self.assertEqual(renamed_pairs.get(mapping.get(g, g)), inst,
                            f'گروه «{g}» پس از تغییرنام جابه‌جا شد')
        self.assertEqual(len(renamed_pairs), len(base_pairs))
        self.assertEqual(base['report']['summary'],
                         renamed['report']['summary'])

    def test_a2_reorder_groups_same_result(self):
        """A2: جابه‌جایی ترتیب گروه‌ها (با شماره‌گذاری تازه رئوس) نباید
        نتیجه را عوض کند — اندیس‌های OBJ سراسری‌اند."""
        solved = solve(self.rev.data)
        base = self._analyze(_mesh_obj(solved))
        reordered = self._analyze(reorder_groups(_mesh_obj(solved)))
        self.assertEqual(self._pairs(base), self._pairs(reordered))

    def test_a3_mesh_names_like_exporters(self):
        """A3: نام‌های صادراتی رایج (Component#12/Object 3/بدون نام)."""
        solved = solve(self.rev.data)
        obj = _mesh_obj(solved, names=('Component#12', 'Object 3', ''))
        proposal = self._analyze(obj)
        self.assertEqual(proposal['report']['n_matched'], 3)
        by_group = {c['groups'][0]: c['match']['inst_name']
                    for c in proposal['components']}
        self.assertEqual(by_group.get('Component#12'), 'وادار چپ')
        self.assertEqual(by_group.get('Object 3'), 'وادار راست')

    def test_a4_ownership_foreign_scx_never_used(self):
        """A4/مالکیت: فایل ZZ (بارکد محصول دیگر) با وجود هم‌اندازگیِ
        عینی با X1 هرگز وارد تحلیل این محصول نمی‌شود (P0)."""
        proposal = self._analyze(_mesh_obj(solve(self.rev.data)))
        own = proposal['ownership']
        self.assertIn('X1', own['allowed'])
        self.assertIn('X2', own['allowed'])
        self.assertNotIn('ZZ', own['allowed'])
        zz = next(f for f in own['files'] if f['file'] == 'ZZ')
        self.assertNotEqual(zz['status'], 'included')
        # و هیچ مؤلفه‌ای به امضای ZZ وصل نشد
        for c in proposal['components']:
            self.assertNotEqual(c['match'].get('scx'), 'ZZ')

    def test_e_assembly_confirmed_and_exploded(self):
        """E: اتصال j1 از هم‌راستایی سوراخ‌ها تأیید؛ مدل جدا صادقانه."""
        solved = solve(self.rev.data)
        proposal = self._analyze(_mesh_obj(solved))
        asm = proposal['assembly']
        self.assertFalse(asm['exploded'])
        self.assertGreaterEqual(asm['n_mesh_joints'], 1)
        # جفت (چپ، راست) هم در مش هم در نقشه دیده شد
        pair = {'p_side_l', 'p_side_r'}
        self.assertTrue(any(set(p.split('/')) == pair
                            for p in asm['confirmed_instance_pairs']))

    def test_e_exploded_model_honest(self):
        """مدل جدا (پنل‌ها از هم دور) → اتصال از جایگاه بازسازی نمی‌شود
        و صادقانه گزارش می‌شود؛ امضای قطعه‌ها همچنان تطبیق می‌خورد."""
        solved = solve(self.rev.data)
        text = _mesh_obj(solved)
        # جابه‌جایی عمود بر محور اتصال (x) — جابه‌جایی در راستای خودِ
        # محور، هم‌محوری را حفظ می‌کرد و مدل جدا را نمی‌شکست
        lines = []
        cur_off = None
        offsets = {'Mesh 1': (0, 0, 0), 'Group 2': (0, 3000, 1500),
                   'Untitled': (0, 500, 900)}
        for ln in text.splitlines():
            s = ln.strip()
            if s.startswith('g '):
                cur_off = offsets.get(s[2:].strip(), (0, 0, 0))
                lines.append(ln)
            elif s.startswith('v ') and cur_off:
                x, y, z = s.split()[1:4]
                lines.append(f'v {float(x) + cur_off[0]} '
                             f'{float(y) + cur_off[1]} '
                             f'{float(z) + cur_off[2]}')
            else:
                lines.append(ln)
        proposal = self._analyze('\n'.join(lines) + '\n')
        self.assertTrue(proposal['assembly']['exploded'])
        self.assertEqual(proposal['report']['n_matched'], 3)
        self.assertIn('جدا', ' '.join(proposal['assembly']['notes']))

    def test_proposal_stored_not_revision(self):
        """نتایج پیشنهاد در visual_map ذخیره می‌شود؛ بازنگری دست‌نخورده."""
        from geometry.models import ProductDefinition
        solved = solve(self.rev.data)
        doc_before = json.dumps(self.rev.data, sort_keys=True)
        proposal = self._analyze(_mesh_obj(solved))
        defn = ProductDefinition.objects.get(product=self.product)
        self.assertIn('geometric', defn.visual_map)
        self.assertEqual(defn.visual_map['geometric']['report']
                         ['n_matched'], 3)
        self.assertEqual(proposal['revision'], self.rev.number)
        # بازنگری عیناً ثابت مانده (پیشنهاد هرگز نسخه را نمی‌نویسد)
        self.rev.refresh_from_db()
        self.assertEqual(json.dumps(self.rev.data, sort_keys=True),
                         doc_before)
        self.assertEqual(self.rev.number, proposal['revision'])

    def test_view_endpoint_geometry_mode(self):
        """دروازهٔ API: POST mode=geometry → پیشنهاد ذخیره؛ GET برمی‌گرداند."""
        from django.urls import reverse
        from django.contrib.auth import get_user_model
        user = get_user_model().objects.create_superuser(
            'reconu', password='x1')
        self.client.force_login(user)
        solved = solve(self.rev.data)
        url = reverse('product_geometry_visual', args=[self.product.pk])
        res = self.client.post(url, data=json.dumps(
            {'obj': _mesh_obj(solved), 'mode': 'geometry'}),
            content_type='application/json')
        self.assertEqual(res.status_code, 200, res.content)
        body = res.json()
        self.assertTrue(body['ok'])
        self.assertIn('geometric', body['visual_map'])
        got = self.client.get(url)
        self.assertIn('geometric', got.json()['visual_map'])

    def test_no_blueprint_error(self):
        """بدون نقشه → خطای فارسی قابل‌نمایش."""
        cat, _ = ProductCategory.objects.get_or_create(name='تشخیص هندسی')
        p2 = Product.objects.create(name='بدون نقشه', category=cat,
                                    slug='recon-nogeo')
        with self.assertRaises(GeometricImportError):
            analyze_visual_geometry(p2, obj_text='g a\nv 0 0 0\nv 1 0 0\n'
                                                 'v 0 1 0\nf 1 2 3\n')
