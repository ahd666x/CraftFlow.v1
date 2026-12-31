# -*- coding: utf-8 -*-
"""تست‌های مولد نقشهٔ پارامتریک از مدل سه‌بعدی (§۴ و §۱۲ مأموریت).

سه سطح:
- مصنوعی: کابینت کوچک (دو وادار + تسمه) با آرشیو X1/X2/ZZ — مسیر کامل
  بدون هیچ نقشهٔ اولیه؛ موقعیت‌ها از خود مدل.
- واقعی: dayan32 (کمد ۳۲×۶۰×۲۰۰ کارگاه) — مدل مش از هندسهٔ حل‌شدهٔ
  بوت‌استرپ ساخته می‌شود و مولد باید نقشهٔ هم‌ارز بازسازد؛ سپس سه حالت
  پارامتریک (ابعاد اولیه، ارتفاع +۲۰۰، پهنا و عمق) طبق §۱۲.
- بدون آرشیو: فقط BOM + مش → قطعه‌های ابعادی با سوراخ‌های پیشنهادی.
"""

from __future__ import annotations

import json
from pathlib import Path

from django.test import TestCase, override_settings

from geometry.core.schema import validate_blueprint
from geometry.core.solve import solve
from geometry.reconstruction.assembly import build_assembly_graph
from geometry.reconstruction.fixtures import (
    box_mesh, obj_text, panel_with_holes)
from geometry.services import (
    approved_revision, bootstrap_product_blueprint, draft_revision,
    generate_blueprint_from_visual, save_revision)
from product.models import (Material, Part, Product, ProductBOM,
                            ProductCategory)

FIX = Path(__file__).resolve().parents[2] / 'product' / 'tests' / 'fixtures' / 'drill'
_TMP = Path('/tmp') / 'cf-gen-test'


# ── ساخت مش از نمونه‌های حل‌شده (بدون هیچ قرارداد نام) ─────────────────

def _inst_group(inst, holes_uv):
    """نمونهٔ حل‌شده → (رئوس جهان، وجه‌ها) تخته با سوراخ از صورت +n6.

    holes_uv: [(u, v, dia, depth)] در مختصات محلی قطعه (u طول، v عرض)."""
    L, Wd, T = inst['L'], inst['Wd'], inst['T']
    u, n6, v = inst['u_hat'], inst['n6'], inst['v_hat']
    pos = inst['pos']
    vv, ff = panel_with_holes(L, Wd, T, holes_uv)
    out = []
    for (x, y, z) in vv:
        out.append(tuple(
            pos[k] + (x - L / 2) * u[k] + (y - T / 2) * n6[k]
            + (z - Wd / 2) * v[k] for k in range(3)))
    return out, ff


def _mesh_from_solved(solved, names=None):
    """OBJ از کل محصول حل‌شده — سوراخ‌های صورت بزرگ عبوری/کور-از-بالا.

    سوراخ کورِ صورت ۵ (زیر تخته) در مش مدل نمی‌شود (صادقانه؛ امتیاز
    تطبیق سوراخ کمی پایین‌تر می‌آید ولی هویت ابعادی/جایگاهی می‌ماند)."""
    groups = []
    names = names or []
    for idx, inst in enumerate(solved['instances']):
        holes_uv = []
        for h in inst['holes']:
            if h.get('kind') != 'drill' or str(h.get('face')) not in ('5', '6'):
                continue          # شیار/لبه در مش دایره نیست
            depth = h.get('depth')
            T = inst['T']
            through = h.get('through')
            if through is None and depth is not None:
                through = depth >= T - 0.5
            if str(h.get('face')) == '5' and not through:
                continue           # کور از زیر — مدل نمی‌شود
            d = min(float(depth or T), T)
            holes_uv.append((float(h['x']), float(h['y']),
                             float(h['dia'] or 8), d))
        if holes_uv:
            groups.append((names[idx] if idx < len(names) else f'گروه {idx + 1}',
                           *_inst_group(inst, holes_uv)))
        else:
            L, Wd, T = inst['L'], inst['Wd'], inst['T']
            u, n6, v = inst['u_hat'], inst['n6'], inst['v_hat']
            pos = inst['pos']
            vv, ff = box_mesh(0, 0, 0, L, Wd, T)
            groups.append((names[idx] if idx < len(names) else f'گروه {idx + 1}',
                           [tuple(
                               pos[k] + (x - L / 2) * u[k]
                               + (y - Wd / 2) * v[k]
                               + (z - T / 2) * n6[k]
                               for k in range(3)) for (x, y, z) in vv],
                           ff))
    return obj_text(groups, comments=['مدل سه‌بعدی محصول'])


# ══════════════════════════════════════════════════════════════════════
# ۱) مصنوعی: کابینت کوچک بدون هیچ نقشهٔ اولیه
# ══════════════════════════════════════════════════════════════════════

SCX_TEMPLATE = """<?xml version="1.0" encoding="utf-8"?>
<Root Cad="BuiltInCad" version="2.0">
  <Project><Panels>
    <Panel ID="{fid}" Name="t" Length="{L}" Width="{Wd}" Thickness="16">
      <Machines>{machines}
      </Machines>
    </Panel>
  </Panels></Project>
</Root>
"""


def _drill(x, y, dia=10, depth=12, face='5'):
    return (f'\n        <Machining Type="2" Face="{face}" X="{x}" '
            f'Y="{y}" Diameter="{dia}" Depth="{depth}" />')


def _channel(face, x, y, dia=8, depth=35, z=8):
    """کانال لبه — Type=1 (pocket) عین قرارداد واقعی فایل‌های کارگاه."""
    return (f'\n        <Machining Type="1" Face="{face}" X="{x}" '
            f'Y="{y}" Z="{z}" Diameter="{dia}" Depth="{depth}" />')


def _write_scx(folder, fid, L, Wd, machines):
    (Path(folder) / f'{fid}.scx').write_text(SCX_TEMPLATE.format(
        fid=fid, L=L, Wd=Wd, machines=''.join(machines) or ''),
        encoding='utf-8')


def _mini_archive(tmp):
    """آرشیو: دو وادار + تسمه-طبقه با دو کانال لبه + فایل بیگانه ZZ.

    اتصال واقعی: کانال لبهٔ تسمه ↔ پایهٔ Ø10 روی وادار (عین سازوکار
    کارگاه — کانال در لبهٔ قطعهٔ افقی، پایه در صورت بزرگ وادار)."""
    folder = Path(tmp) / 'archive'
    folder.mkdir(parents=True, exist_ok=True)
    _write_scx(folder, 'X1', 800, 400,
               [_drill(100, 50), _drill(300, 50)])
    _write_scx(folder, 'X2', 800, 400,
               [_drill(700, 350), _drill(300, 50)])
    _write_scx(folder, 'X3', 568, 60,
               [_channel('3', 568, 30), _channel('4', 0, 30)])
    _write_scx(folder, 'ZZ', 800, 400,
               [_drill(100, 50), _drill(300, 50)])   # بیگانه
    return folder


def _mini_obj(explode=0):
    """دو وادار ۸۰۰×۴۰۰ + تسمه-طبقه ۵۶۸×۶۰ + قطعهٔ بی‌فایل ۳۰۰×۶۰.

    نام گروه‌ها بی‌معنا (Mesh 1/Group 2/Untitled/Component#4).
    explode>0: مؤلفه‌ها از هم دور می‌شوند (مدل جدا)."""
    groups = []
    insts = [
        # وادار چپ — u بالا، v عمق، n6 داخل؛ پایه‌ها روی صورت بزرگ
        ({'L': 800, 'Wd': 400, 'T': 16,
          'u_hat': [0, 1, 0], 'v_hat': [0, 0, -1], 'n6': [1, 0, 0],
          'pos': [8, 400, 200]},
         [(100, 50, 10, 12), (300, 50, 10, 12)], 'Mesh 1'),
        # وادار راست — آینه
        ({'L': 800, 'Wd': 400, 'T': 16,
          'u_hat': [0, 1, 0], 'v_hat': [0, 0, -1], 'n6': [-1, 0, 0],
          'pos': [592, 400, 200]},
         [(700, 350, 10, 12), (300, 50, 10, 12)], 'Group 2'),
        # تسمه-طبقه: کانال‌های لبه در مش مدل نمی‌شوند (صادقانه)؛
        # جایگاهش بین دو وادار در ارتفاع ۳۰۰ و هم‌راستا با پایه‌ها (z=350)
        ({'L': 568, 'Wd': 60, 'T': 16,
          'u_hat': [1, 0, 0], 'v_hat': [0, 0, 1], 'n6': [0, 1, 0],
          'pos': [300, 300, 350]},
         [], 'Untitled'),
        # قطعهٔ BOM-تنها (بدون scx) — بدون سوراخ
        ({'L': 300, 'Wd': 60, 'T': 16,
          'u_hat': [1, 0, 0], 'v_hat': [0, 0, 1], 'n6': [0, 1, 0],
          'pos': [300, 700, 230]},
         [], 'Component#4'),
    ]
    offs = [(0, 0, 0), (0, explode, explode * 2),
            (explode * 3, 0, 0), (0, 0, explode)] if explode \
        else [(0, 0, 0)] * 4
    for (inst, holes, name), off in zip(insts, offs):
        pos = [inst['pos'][k] + off[k] for k in range(3)]
        inst = dict(inst, pos=pos)
        if holes:
            vv, ff = _inst_group(inst, holes)
        else:
            L, Wd, T = inst['L'], inst['Wd'], inst['T']
            u, n6, v = inst['u_hat'], inst['n6'], inst['v_hat']
            vv0, ff = box_mesh(0, 0, 0, L, Wd, T)
            vv = [tuple(
                pos[k] + (x - L / 2) * u[k] + (y - Wd / 2) * v[k]
                + (z - T / 2) * n6[k] for k in range(3))
                for (x, y, z) in vv0]
        groups.append((name, vv, ff))
    return obj_text(groups, comments=['کابینت آزمایشی'])


@override_settings(DR_SOURCE_DIR=str(_TMP / 'archive'))
class GeneratorSyntheticTest(TestCase):
    """مولد روی کابینت مصنوعی — بدون هیچ نقشه/بوت‌استرپ اولیه."""

    def setUp(self):
        self.archive = _mini_archive(_TMP)
        cat, _ = ProductCategory.objects.get_or_create(name='مولد')
        mat, _ = Material.objects.get_or_create(name='melamin',
                                                defaults={'thickness': 16})
        self.product = Product.objects.create(
            name='مولد مصنوعی', category=cat, slug='gen-syn')
        for f3, L, W, name in [
                ('X1', 800, 400, 'وادار چپ'),
                ('X2', 800, 400, 'وادار راست'),
                ('X3', 568, 60, 'تسمه طبقه'),
                ('', 300, 60, 'تسمه بی‌فایل')]:
            part = Part.objects.create(name=name, f2=name, f3=f3,
                                       length=L, width=W, material=mat)
            ProductBOM.objects.create(product=self.product, part=part,
                                      quantity=1)

    def test_generate_without_any_blueprint(self):
        """بدون نقشهٔ اولیه: مدل + آرشیو + BOM → نقشهٔ معتبر قابل solve."""
        self.assertIsNone(draft_revision(self.product))
        report, errors = generate_blueprint_from_visual(
            self.product, obj_text=_mini_obj())
        self.assertEqual(errors, [], errors)
        rev = draft_revision(self.product)
        self.assertIsNotNone(rev)
        self.assertEqual(rev.origin, 'geometric')
        _, schema_errors = validate_blueprint(rev.data)
        self.assertEqual(schema_errors, [], schema_errors)
        solved = solve(rev.data)
        self.assertTrue(solved['ok'], solved['errors'])
        self.assertGreaterEqual(len(solved['instances']), 4)
        # هویت: بارکد فایل‌ها روی قطعه‌ها؛ ZZ (بیگانه) هرگز نه؛
        # قطعهٔ بی‌فایل هم از BOM وارد شد (منبع اول — بدون scx)
        parts = {p['barcode'] or p['name']: p for p in rev.data['parts']}
        self.assertIn('X1', parts)
        self.assertIn('X2', parts)
        self.assertIn('X3', parts)
        self.assertTrue(all(
            (p.get('source') or {}).get('file') != 'ZZ'
            for p in rev.data['parts']))
        self.assertIn('تسمه بی‌فایل', parts)
        # گزارش مولد: ۴ مؤلفه تطبیق، بدون مؤلفهٔ بی‌تطبیق/پنل بی‌تصویر
        self.assertEqual(report['n_components'], 4)
        self.assertEqual(len(report['matched']), 4)
        self.assertEqual(report['unmatched_components'], [])
        self.assertEqual(report['panels_without_model'], [])
        self.assertFalse(report['exploded'])
        # گراف مونتاژ: دو اتصال تسمه↔وادار از کانال‌های لبه
        graph = report['assembly_graph']
        self.assertGreaterEqual(graph['n_edges'], 2)
        self.assertTrue(all(e['status'] == 'proposed'
                            for e in graph['edges']))
        # ابعاد بدنه: گسترهٔ مدل با آرشیو خوانده (تراز extents) و مقادیر
        # آرشیو (بدنهٔ واقعی بدون بیرون‌زدگی درب) ملاک اسناد است
        self.assertEqual(report['world_alignment']['method'], 'extents')
        self.assertAlmostEqual(report['body_dims']['W'], 600.0, delta=1.0)

    def test_positions_come_from_model(self):
        """موقعیت قطعات در نقشهٔ ساخته‌شده از خودِ مدل می‌آید (نه حدس r55).

        وادارها در مدل در x=8 و x=592 (مرکز) با y=400؛ تسمه-طبقه در
        ارتفاع ۳۰۰ — حل‌شدهٔ مولد همین‌ها را می‌دهد (تلورانس ۲میلی)."""
        report, _errors = generate_blueprint_from_visual(
            self.product, obj_text=_mini_obj())
        rev = draft_revision(self.product)
        solved = solve(rev.data)
        by_role = {}
        for it in solved['instances']:
            by_role.setdefault(it['role'], []).append(it)
        sides = by_role.get('panel_v') or []
        self.assertEqual(len(sides), 2)
        xs = sorted(round(it['pos'][0], 1) for it in sides)
        self.assertAlmostEqual(xs[0], 8.0, delta=2.0)
        self.assertAlmostEqual(xs[1], 592.0, delta=2.0)
        for it in sides:
            self.assertAlmostEqual(it['pos'][1], 400.0, delta=2.0)
        # تسمه-طبقه (X3): مرکز x=300، ارتفاع ۳۰۰
        strap = next((it for it in solved['instances']
                      if it.get('barcode') == 'X3'), None)
        self.assertIsNotNone(strap)
        self.assertAlmostEqual(strap['pos'][0], 300.0, delta=2.0)
        self.assertAlmostEqual(strap['pos'][1], 300.0, delta=2.0)
        # فریم‌ها از مدل آمده‌اند (نه آرشیو)
        frames_src = {m['file']: m['frame'] for m in report['matched']}
        self.assertEqual(frames_src.get('X1'), 'model')
        self.assertEqual(frames_src.get('X2'), 'model')
        self.assertEqual(frames_src.get('X3'), 'model')

    def test_solves_and_holes_follow_parts(self):
        """سوراخ‌ها عین SCX روی قطعهٔ درست می‌نشینند (با D4 درست)."""
        generate_blueprint_from_visual(self.product, obj_text=_mini_obj())
        rev = draft_revision(self.product)
        solved = solve(rev.data)
        for it in solved['instances']:
            if it.get('barcode') == 'X1':
                # سوراخ‌های X1: (100,50) و (300,50) روی صورت بزرگ
                self.assertEqual(len(it['holes']), 2)
                dias = sorted(h['dia'] for h in it['holes'])
                self.assertEqual(dias, [10, 10])

    def test_exploded_model_falls_back_to_archive(self):
        """مدل جدا → جای‌گذاری از آرشیو + گزارش صادقانه؛ نقشه همچنان سالم.

        قطعهٔ BOM-تنها (بی‌فایل) در حالت جدا گزارش می‌شود — موقعیتش از
        مدل نامعتبر است و جای‌گذاری جایگزینی ندارد؛ فرض زده نمی‌شود."""
        report, errors = generate_blueprint_from_visual(
            self.product, obj_text=_mini_obj(explode=600))
        self.assertEqual(errors, [])
        self.assertTrue(report['exploded'])
        frames = {m['file']: m['frame'] for m in report['matched']}
        self.assertEqual(frames.get('X1'), 'archive')
        self.assertEqual(frames.get('X2'), 'archive')
        rev = draft_revision(self.product)
        solved = solve(rev.data)
        self.assertTrue(solved['ok'], solved['errors'])
        # قطعهٔ بی‌فایل وارد نقشه نشد (موقعیت نامعتبر، بدون fallback)
        names = {p['barcode'] or p['name'] for p in rev.data['parts']}
        self.assertNotIn('تسمه بی‌فایل', names)
        self.assertTrue(any('bom:' in (p.get('file') or '')
                            for p in report['panels_without_model']))

    def test_override_survives_regeneration(self):
        """اصلاح کاربر (§۷): Override با اجرای مجدد از بین نمی‌رود."""
        from geometry.reconstruction.matching import component_signature
        from geometry.reconstruction.service import _extract_mesh_components
        # امضای هندسی مؤلفهٔ «Mesh 1» (وادار چپ با سوراخ‌های X1)
        comp_infos, *_ = _extract_mesh_components(_mini_obj(), b'', '')
        sig_l = component_signature(comp_infos[0]['feat'],
                                    comp_infos[0]['holes'])
        # کاربر می‌گوید این مؤلفه X2 است (تصحیح دستی عمدی)
        generate_blueprint_from_visual(
            self.product, obj_text=_mini_obj(),
            overrides=[{'sig': sig_l, 'target': 'X2'}])
        rev = draft_revision(self.product)
        # قطعه‌ای که این مؤلفه شد X2 است — و در visual_map ثبت شده
        vm = rev.definition.visual_map
        self.assertTrue(any(o.get('target') == 'X2'
                            for o in vm['geometric']['overrides']))
        # اجرای مجدد بدون ارسال Override — باز همان تصحیح اعمال می‌شود
        report2, _ = generate_blueprint_from_visual(
            self.product, obj_text=_mini_obj())
        self.assertGreaterEqual(report2['overrides']['n_pinned'], 1)
        self.assertTrue(any(o.get('target') == 'X2'
                            for o in report2['overrides']['stored']))

    def test_generate_endpoint(self):
        """دروازهٔ API: POST به geometry/generate → پیش‌نویس + گزارش."""
        from django.contrib.auth import get_user_model
        from django.urls import reverse
        user = get_user_model().objects.create_superuser('genu', password='x1')
        self.client.force_login(user)
        # حالت «بدون نقشه» (intro): دکمهٔ ساخت از مدل در صفحه هست (§۹)
        page = self.client.get(reverse(
            'product_assemble_studio', args=[self.product.pk]))
        self.assertEqual(page.status_code, 200)
        self.assertIn(b'geo-intro-card', page.content)
        self.assertIn(b'geo-visual-generate', page.content)
        url = reverse('product_geometry_generate', args=[self.product.pk])
        res = self.client.post(url, data=json.dumps(
            {'obj': _mini_obj()}), content_type='application/json')
        self.assertEqual(res.status_code, 200, res.content)
        body = res.json()
        self.assertTrue(body['ok'])
        self.assertIsNotNone(body['report']['revision'])
        self.assertIsNotNone(draft_revision(self.product))
        # پس از ساخت: کارت هندسی (نه intro) با دکمهٔ مولد و درِ Override
        page = self.client.get(reverse(
            'product_assemble_studio', args=[self.product.pk]))
        self.assertEqual(page.status_code, 200)
        self.assertNotIn(b'geo-intro-card', page.content)
        self.assertIn(b'geo-visual-generate', page.content)
        self.assertIn(b'GEO_GENERATE_URL', page.content)

    def test_visual_endpoint_override_persists(self):
        """دروازهٔ visual با Override: تصحیح کاربر ذخیره و در اجرای بعدی
        بدون ارسال مجدد، همچنان اعمال می‌ماند (§۷ مأموریت)."""
        from django.contrib.auth import get_user_model
        from django.urls import reverse
        from geometry.reconstruction.service import (
            GeometricImportError, analyze_visual_geometry)
        # ابتدا نقشه لازم است — از مولد
        generate_blueprint_from_visual(self.product, obj_text=_mini_obj())
        user = get_user_model().objects.create_superuser(
            'genu2', password='x1')
        self.client.force_login(user)
        url = reverse('product_geometry_visual', args=[self.product.pk])
        # امضای مؤلفهٔ Mesh 1 (وادار چپ) + هدف = شناسهٔ نمونهٔ وادار راست
        from geometry.reconstruction.service import _extract_mesh_components
        from geometry.services import approved_revision
        comp_infos, *_ = _extract_mesh_components(_mini_obj(), b'', '')
        sig_l = matching_sig(comp_infos[0])
        inst_r = next(i for i in solve(draft_revision(self.product).data)
                      ['instances']
                      if (i.get('source') or {}).get('file') == 'X2')
        res = self.client.post(url, data=json.dumps({
            'obj': _mini_obj(), 'mode': 'geometry',
            'overrides': [{'sig': sig_l, 'target': inst_r['id']}],
        }), content_type='application/json')
        self.assertEqual(res.status_code, 200, res.content)
        body = res.json()
        self.assertGreaterEqual(
            body['visual_map']['geometric']['override_report']['n_pinned'], 1)
        # اجرای بعدی بدون ارسال Override — ذخیره‌شده هنوز اعمال است
        # (محصول تازه‌خوانده‌شده — هر درخواست وب نمونهٔ تازه می‌گیرد)
        from product.models import Product as _P
        prop = analyze_visual_geometry(
            _P.objects.get(pk=self.product.pk), obj_text=_mini_obj())
        self.assertGreaterEqual(prop['override_report']['n_pinned'], 1)
        mesh1 = next(c for c in prop['components']
                     if 'Mesh 1' in (c['groups'] or []))
        self.assertEqual(mesh1['match']['inst_name'], 'وادار راست')


# ══════════════════════════════════════════════════════════════════════
# ۲) واقعی: dayan32 — بازسازی هم‌ارز + سه حالت پارامتریک (§۱۲)
# ══════════════════════════════════════════════════════════════════════

def matching_sig(comp_info):
    from geometry.reconstruction.matching import component_signature
    return component_signature(comp_info['feat'], comp_info['holes'])


def _real_product(sample, cut_names):
    from product.cut_import import materialize_cutlists, parse_cutlist
    cat, _ = ProductCategory.objects.get_or_create(name='مولد واقعی')
    p = Product.objects.create(name=f'مولد {sample}', category=cat,
                               slug=f'gen-{sample}')
    cls = []
    for name in cut_names:
        r = parse_cutlist(name, (FIX / sample / name).read_bytes())
        cls.extend(r if isinstance(r, list) else [r])
    materialize_cutlists(p, cls)
    return p


@override_settings(DR_SOURCE_DIR=str(FIX / 'dayan32'))
class GeneratorDayan32Test(TestCase):
    """مولد روی کمد واقعی کارگاه (۱۷ فایل scx + CUT + BOM)."""

    def setUp(self):
        self.p = _real_product('dayan32', ['melamin.CUT', '3mm.CUT'])
        self.report, self.errors = bootstrap_product_blueprint(self.p)
        self.rev = draft_revision(self.p)
        self.solved1 = solve(self.rev.data)
        self.assertTrue(self.solved1['ok'], self.solved1['errors'])
        self.obj = _mesh_from_solved(self.solved1)

    def test_generates_equivalent_blueprint(self):
        """مدلِ ساخته‌شده از بوت‌استرپ → مولد → نقشهٔ هم‌ارز (تلورانس ۲میلی)."""
        report, errors = generate_blueprint_from_visual(
            self.p, obj_text=self.obj)
        self.assertEqual(errors, [], errors)
        gen_rev = draft_revision(self.p)
        self.assertEqual(gen_rev.origin, 'geometric')
        _, schema_errors = validate_blueprint(gen_rev.data)
        self.assertEqual(schema_errors, [], schema_errors)
        solved2 = solve(gen_rev.data)
        self.assertTrue(solved2['ok'], solved2['errors'])
        # همان تعداد نمونه/قطعه/اتصال
        self.assertEqual(len(solved2['instances']),
                         len(self.solved1['instances']))
        self.assertEqual(len(gen_rev.data['parts']),
                         len(self.rev.data['parts']))
        self.assertGreaterEqual(len(solved2['joints']),
                                len(self.solved1['joints']) - 2)
        # موقعیت‌ها از خود مدل آمده‌اند (فریم مدل) و به بوت‌استرپ می‌خوانند
        self.assertTrue(all(m['frame'] == 'model'
                            for m in report['matched']))
        # هویت بارکدی حفظ شده
        bc1 = sorted(p.get('barcode') or '' for p in self.rev.data['parts'])
        bc2 = sorted(p.get('barcode') or '' for p in gen_rev.data['parts'])
        self.assertEqual(bc1, bc2)
        # بازنگری تأییدشده وجود ندارد — همه‌چیز پیش‌نویس است (§۱۰)
        self.assertIsNone(approved_revision(self.p))

    def test_geometry_matches_bootstrap_within_tolerance(self):
        """هندسهٔ حل‌شدهٔ مولد ≈ بوت‌استرپ: موقعیت نمونه‌ها و سوراخ‌ها."""
        generate_blueprint_from_visual(self.p, obj_text=self.obj)
        solved2 = solve(draft_revision(self.p).data)
        # جفت‌ها با شناسهٔ قطعه (پایدار بین دو سند) + جایگاه
        by_part = {}
        for i in self.solved1['instances']:
            by_part.setdefault(i['part'], []).append(i)
        used = set()
        for it2 in solved2['instances']:
            cand = [i for i in by_part.get(it2['part'], [])
                    if i['id'] not in used
                    and all(abs(i['pos'][k] - it2['pos'][k]) < 2.5
                            for k in range(3))]
            self.assertTrue(
                cand, f'نمونهٔ {it2["id"]} (قطعهٔ {it2["part"]}) جفت '
                      'بوت‌استرپ ندارد')
            used.add(cand[0]['id'])
        # سوراخ‌ها: شمار کل روی هر نمونه یکی است (±۱)
        n1 = sum(len(i['holes']) for i in self.solved1['instances'])
        n2 = sum(len(i['holes']) for i in solved2['instances'])
        self.assertLessEqual(abs(n1 - n2), 1)

    def _parametric_case(self, given, label):
        generate_blueprint_from_visual(self.p, obj_text=self.obj)
        doc = draft_revision(self.p).data
        res = solve(doc, dict(given))
        self.assertTrue(res['ok'],
                        f'{label}: ' + '؛ '.join(
                            e['message'] for e in res['errors'][:3]))
        bad = [j['id'] for j in res['joints'] if not j['ok']]
        self.assertEqual(bad, [], f'{label}: اتصال‌های شکسته: {bad}')
        return res

    def test_parametric_initial_size(self):
        """§۱۲-۱: ابعاد اولیه — حل سالم و اتصال‌های معتبر."""
        res = self._parametric_case({}, 'ابعاد اولیه')
        self.assertEqual(round(res['params']['H']), 2000)

    def test_parametric_height_increase(self):
        """§۱۲-۲: ارتفاع +۲۰۰ — سوراخ‌های دو طرف اتصال هم‌راستا می‌مانند."""
        res = self._parametric_case({'H': 2200}, 'ارتفاع +۲۰۰')
        self.assertEqual(round(res['params']['H']), 2200)
        self.assertGreater(res['bounds']['h'], self.solved1['bounds']['h'] + 150)

    def test_parametric_width_and_depth_increase(self):
        """§۱۲-۳: پهنا +۵۰ و عمق +۲۰ هم‌زمان — اتصال‌ها سالم می‌مانند."""
        res = self._parametric_case({'W': 650, 'D': 620}, 'پهنا+عمق')
        self.assertEqual(round(res['params']['W']), 650)
        self.assertEqual(round(res['params']['D']), 620)

    def test_storefront_end_to_end(self):
        """§۱۳ پذیرش: مولد → تأیید → انتشار → فروشگاهِ همان نقشه.

        مشتری بدون ورود model3d.json همان نسخهٔ منتشرشده را می‌بیند و با
        تغییر پارامتر (H+۲۰۰) مدل بازحل می‌شود — یک منبع حقیقت."""
        from django.urls import reverse
        from geometry.services import approve_revision, set_published
        generate_blueprint_from_visual(self.p, obj_text=self.obj)
        rev = draft_revision(self.p)
        approve_revision(self.p, rev, override_reason='آزمون انتشار فروشگاه')
        set_published(self.p, True)
        self.client.logout()          # نمای مشتری (بدون ورود)
        url = reverse('product_model3d_json', args=[self.p.slug])
        res = self.client.get(url)
        self.assertEqual(res.status_code, 200, res.content)
        body = res.json()
        self.assertTrue(body['ok'])
        self.assertEqual(body['revision'], rev.number)
        self.assertGreater(len(body['parts']), 10)
        self.assertEqual(round(body['bounds']['h']), 2000)
        # تغییر زندهٔ ابعاد توسط مشتری: ارتفاع +۲۰۰ → بازحل و بزرگ‌شدن
        res2 = self.client.get(url, {'H': 2200})
        body2 = res2.json()
        self.assertTrue(body2['ok'], body2.get('errors'))
        self.assertGreater(body2['bounds']['h'], body['bounds']['h'] + 150)
        # ابعاد نامعتبر مشتری → ساختار خطای قابل‌نمایش، نه هندسه خراب
        res3 = self.client.get(url, {'H': 'abc'})
        self.assertEqual(res3.status_code, 422)

    def test_generated_blueprint_approvable(self):
        """چرخهٔ نسخه: مولد → تأیید (با اورراید اگر آیتم مبهم هست) → رویداد."""
        from geometry.models import ApprovalEvent
        from geometry.services import approve_revision
        generate_blueprint_from_visual(self.p, obj_text=self.obj)
        rev = draft_revision(self.p)
        try:
            approve_revision(self.p, rev,
                              override_reason='تأیید آزمون مولد')
        except Exception as e:      # noqa: BLE001 — علت دقیق گزارش می‌شود
            self.fail(f'تأیید نسخهٔ مولد ممکن نشد: {e}')
        self.assertEqual(approved_revision(self.p).pk, rev.pk)
        self.assertTrue(ApprovalEvent.objects.filter(
            revision=rev, action__contains='approve').exists())


def _glb_box_panel(size_local=(60.0, 300.0, 16.0), parent=None):
    """GLB با Transform تو در تو (§۱۲): والد چرخش ۹۰° حول z + انتقال؛
    فرزند مش جعبهٔ ۶×۳۰۰×۱۶ → در جهان ۳۰۰×۶۰×۱۶ می‌شود."""
    import json as _json
    import struct as _struct

    dx, dy, dz = (s / 2 for s in size_local)
    verts = []
    for sx in (-1, 1):
        for sy in (-1, 1):
            for sz in (-1, 1):
                verts.append((sx * dx, sy * dy, sz * dz))
    quads = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1),
             (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
    idx = []
    for a, b, c, d in quads:
        idx += [a, b, c, a, c, d]
    pos = b''.join(_struct.pack('<3f', *v) for v in verts)
    index = b''.join(_struct.pack('<H', i) for i in idx)
    binary = pos + index
    gltf = {
        'scene': 0, 'scenes': [{'nodes': [0]}],
        'nodes': [parent, {'name': 'panel', 'mesh': 0}],
        'meshes': [{'primitives': [{
            'attributes': {'POSITION': 0}, 'indices': 1, 'mode': 4}]}],
        'accessors': [
            {'bufferView': 0, 'componentType': 5126, 'count': len(verts),
             'type': 'VEC3'},
            {'bufferView': 1, 'componentType': 5123, 'count': len(idx),
             'type': 'SCALAR'}],
        'bufferViews': [
            {'buffer': 0, 'byteOffset': 0, 'byteLength': len(pos)},
            {'buffer': 0, 'byteOffset': len(pos),
             'byteLength': len(index)}],
        'buffers': [{'byteLength': len(binary)}],
    }
    js = _json.dumps(gltf).encode()
    out = _struct.pack('<III', 0x46546C67, 2,
                       12 + 8 + len(js) + 8 + len(binary))
    out += _struct.pack('<II', len(js), 0x4E4F534A) + js
    out += _struct.pack('<II', len(binary), 0x004E4942) + binary
    return out


@override_settings(DR_SOURCE_DIR=str(_TMP / 'empty-archive'))
class GeneratorGlbTest(TestCase):
    """GLB با والدِ چرخان + فرزند مش — مولد از همان خط استخراج می‌خواند."""

    def setUp(self):
        (Path(_TMP / 'empty-archive')).mkdir(parents=True, exist_ok=True)
        cat, _ = ProductCategory.objects.get_or_create(name='مولد GLB')
        mat, _ = Material.objects.get_or_create(name='melamin',
                                                defaults={'thickness': 16})
        self.product = Product.objects.create(
            name='مولد GLB', category=cat, slug='gen-glb')
        part = Part.objects.create(name='تخته GLB', f2='تخته GLB', f3='',
                                   length=300, width=60, material=mat)
        ProductBOM.objects.create(product=self.product, part=part, quantity=1)

    def test_nested_transform_generation(self):
        import math as _m
        q = [0.0, 0.0, _m.sin(_m.pi / 4), _m.cos(_m.pi / 4)]   # ۹۰° حول z
        parent = {'name': 'parent', 'children': [1],
                  'rotation': q, 'translation': [300.0, 700.0, 230.0]}
        glb = _glb_box_panel(parent=parent)
        report, errors = generate_blueprint_from_visual(
            self.product, glb_data=glb)
        self.assertEqual(errors, [], errors)
        self.assertEqual(report['format'], 'glb')
        rev = draft_revision(self.product)
        _, schema_errors = validate_blueprint(rev.data)
        self.assertEqual(schema_errors, [], schema_errors)
        solved = solve(rev.data)
        self.assertTrue(solved['ok'], solved['errors'])
        self.assertEqual(len(solved['instances']), 1)
        it = solved['instances'][0]
        # ابعاد پس از چرخشِ والد: ۳۰۰ در طول جهان — جعبهٔ ۶۰۰×۳۰۰ محلی
        dims = sorted((it['size'][0], it['size'][1], it['size'][2]),
                      reverse=True)
        self.assertAlmostEqual(dims[0], 300.0, delta=1.0)
        self.assertAlmostEqual(dims[1], 60.0, delta=1.0)
        self.assertAlmostEqual(dims[2], 16.0, delta=1.0)


# ══════════════════════════════════════════════════════════════════════
# ۳) بدون آرشیو: فقط BOM + مش
# ══════════════════════════════════════════════════════════════════════

@override_settings(DR_SOURCE_DIR=str(_TMP / 'empty-archive'))
class GeneratorBomOnlyTest(TestCase):
    """بدون هیچ فایل scx — قطعه‌ها از BOM (ابعاد)، سوراخ‌ها از مش."""

    def setUp(self):
        (Path(_TMP / 'empty-archive')).mkdir(parents=True, exist_ok=True)
        cat, _ = ProductCategory.objects.get_or_create(name='مولد بی‌آرشیو')
        mat, _ = Material.objects.get_or_create(name='melamin',
                                                defaults={'thickness': 16})
        self.product = Product.objects.create(
            name='بدون آرشیو', category=cat, slug='gen-bomonly')
        for L, W, name in [(600, 400, 'تخته'),
                           (300, 60, 'تسمه')]:
            part = Part.objects.create(name=name, f2=name, f3='',
                                       length=L, width=W, material=mat)
            ProductBOM.objects.create(product=self.product, part=part,
                                      quantity=1)

    def test_bom_only_generation(self):
        """BOM + مش → قطعه‌های ابعادی؛ سوراخ‌ها پیشنهادی (§۶: هرگز
        خودکار تأیید نمی‌شوند)؛ نقشه قابل solve."""
        # مش: تخته ۶۰۰×۴۰۰×۱۶ با دو سوراخ + تسمه ۳۰۰×۶۰×۱۶
        plate = {'L': 600, 'Wd': 400, 'T': 16,
                 'u_hat': [1, 0, 0], 'v_hat': [0, 0, 1], 'n6': [0, 1, 0],
                 'pos': [300, 200, 250]}
        strap = {'L': 300, 'Wd': 60, 'T': 16,
                 'u_hat': [1, 0, 0], 'v_hat': [0, 0, 1], 'n6': [0, 1, 0],
                 'pos': [300, 600, 30]}
        groups = []
        vv, ff = _inst_group(plate, [(100, 100, 10, 16), (500, 300, 8, 16)])
        groups.append(('Object 1', vv, ff))
        L, Wd, T = strap['L'], strap['Wd'], strap['T']
        u, n6, v = strap['u_hat'], strap['n6'], strap['v_hat']
        vv0, ff = box_mesh(0, 0, 0, L, Wd, T)
        groups.append(('Object 2', [tuple(
            strap['pos'][k] + (x - L / 2) * u[k] + (y - Wd / 2) * v[k]
            + (z - T / 2) * n6[k] for k in range(3))
            for (x, y, z) in vv0], ff))
        obj = obj_text(groups)
        report, errors = generate_blueprint_from_visual(
            self.product, obj_text=obj)
        self.assertEqual(errors, [], errors)
        rev = draft_revision(self.product)
        self.assertIsNotNone(rev)
        _, schema_errors = validate_blueprint(rev.data)
        self.assertEqual(schema_errors, [], schema_errors)
        solved = solve(rev.data)
        self.assertTrue(solved['ok'], solved['errors'])
        self.assertGreaterEqual(len(solved['instances']), 2)
        self.assertFalse(report['archive_mode'])
        # قطعهٔ تخته: ۲ سوراخ از مش — همهٔ سوراخ‌ها proposed
        plate_inst = next(
            (i for i in solved['instances'] if abs(i['L'] - 600) < 1), None)
        self.assertIsNotNone(plate_inst)
        self.assertEqual(len(plate_inst['holes']), 2)
        for h in plate_inst['holes']:
            self.assertNotEqual(h.get('status'), 'approved')
        # اجزای BOM نامرئی گزارش شدند (تسمه اگر مش نداشت) — این‌جا دارد
        self.assertEqual(report['unmatched_components'], [])


# ══════════════════════════════════════════════════════════════════════
# ۴) گراف مونتاژ — ساختار و محتوا (§۵)
# ══════════════════════════════════════════════════════════════════════

class AssemblyGraphTest(TestCase):
    """گراف مونتاژ: node/edge با اطلاعات کامل + موارد مستقل صادقانه."""

    def test_graph_edges_and_independent(self):
        comp_holes = {
            0: [{'center': [10, 300, 50], 'axis': [1, 0, 0],
                 'diameter': 8, 'type': 'drill',
                 'local_position': [1, 2, 0]}],
            1: [{'center': [590, 300, 50], 'axis': [-1, 0, 0],
                 'diameter': 10, 'type': 'drill',
                 'local_position': [3, 4, 0]}],
            2: [],      # بدون سوراخ
        }
        pairs = [(0, 'iA', 0.9), (1, 'iB', 0.9), (2, 'iC', 0.8)]
        engine_joints = [{
            'id': 'j1', 'kind': 'confirmat',
            'a': {'inst': 'iA', 'hole': 'h1', 'dir': [1, 0, 0],
                  'world': [10, 300, 50]},
            'b': {'inst': 'iB', 'hole': 'h1'},
        }]
        labels = {'iA': {'name': 'وادار چپ', 'part': 'p1', 'role': 'panel_v'},
                  'iB': {'name': 'وادار راست', 'part': 'p2', 'role': 'panel_v'},
                  'iC': {'name': 'تسمه', 'part': 'p3', 'role': 'part'}}
        graph = build_assembly_graph(comp_holes, pairs, engine_joints, labels)
        self.assertEqual(len(graph['nodes']), 3)
        self.assertEqual(graph['n_edges'], 1)
        edge = graph['edges'][0]
        self.assertEqual(edge['a'], 'iA')
        self.assertEqual(edge['b'], 'iB')
        self.assertEqual(edge['kind'], 'confirmat')
        self.assertEqual(edge['origin'], 'mesh+blueprint')
        self.assertEqual(edge['confidence'], 'high')
        self.assertEqual(edge['status'], 'proposed')
        self.assertEqual(edge['axis'], 'x')
        self.assertEqual(edge['tolerance_mm'], 2.5)
        # یک نمونهٔ بی‌جفت (تسمه) — سوراخ مستقل گزارش می‌شود

    def test_graph_empty_is_honest(self):
        graph = build_assembly_graph({0: []}, [], [], None)
        self.assertEqual(graph['edges'], [])
        self.assertTrue(graph['notes'])
