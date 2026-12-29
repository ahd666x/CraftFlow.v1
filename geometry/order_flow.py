# -*- coding: utf-8 -*-
"""اتصال خودکار سفارش به موتور هندسی (فاز ۵ — برنامهٔ مهاجرت M6).

حلقهٔ آخر تولید (اشکال ۱-۲/۱۱ فاز صفر): سفارش با اندازهٔ سفارشی،
سوراخ‌کاری همان اندازه را می‌گیرد — قطعهٔ داینامیک با `size_adjustment_rule`
ابعاد برش را درست می‌کرد، اما فایل سوراخ‌کاری همیشه پیش‌فرض بود.

جریان: صدور دستور تولید (Order.generate_tasks) برای آیتمی که قطعه‌اش از
ایستگاه «dr» می‌گذرد → اگر محصول نقشهٔ تأییدشده دارد، مجموعهٔ scx/CUT/
connections.json برای «ابعاد همان آیتم» در DATA_DIR/geometry/orders/<pk>/
نوشته می‌شود. شکست موتور هرگز سفارش را نمی‌شکند — فقط هشدار (عین الگوی
CNC در همان تابع).

نگاشت ابعاد (همان قرارداد drill_store.dims_for):
    آیتم.length (cm) → W پهنا · آیتم.width (cm) → D عمق · آیتم.height (cm) → H
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

from django.conf import settings

from .core.machine import machine_files
from .core.solve import solve
from .services import approved_revision

logger = logging.getLogger(__name__)


def order_drill_dir(order_item) -> Path:
    """پوشهٔ سوراخ‌کاری این آیتم سفارش — جدا از drillgen محصول."""
    return Path(settings.DATA_DIR) / 'geometry' / 'orders' / str(order_item.pk)


def _body_given(order_item):
    """ابعاد سفارشی آیتم (سانتی‌متر) → پارامترهای بدنهٔ نقشه (میلی‌متر).

    فقط محورهایی که آیتم مقدار دارد؛ غایب = پیش‌فرض/قاعدهٔ نقشه.
    mapping عین dims_for: length→W، width→D، height→H."""
    rev = approved_revision(order_item.product)
    if rev is None:
        return None, None
    body_keys = {}
    for p in rev.data.get('params') or []:
        if p.get('body'):
            body_keys[p['body']] = p['key']
    if not body_keys:
        return rev, {}
    mapping = {'W': order_item.length, 'D': order_item.width,
               'H': order_item.height}
    given = {}
    for body, key in body_keys.items():
        raw = mapping.get(body)
        if raw in (None, ''):
            continue
        try:
            given[key] = float(raw) * 10.0        # سانتی‌متر → میلی‌متر
        except (TypeError, ValueError):
            continue
    return rev, given


def _write_set(out: Path, files: dict, manifest: dict):
    out.mkdir(parents=True, exist_ok=True)
    for name, text in files.items():
        enc = 'utf-16' if name.endswith('.CUT') else 'utf-8'
        (out / name).write_text(text, encoding=enc)
    (out / 'connections.json').write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')


def ensure_order_drill_files(order_item) -> dict:
    """تولید/به‌روزرسانی مجموعهٔ سوراخ‌کاری این آیتم — idempotent.

    خروجی (گزارش):
      {'ok': False, 'reason': 'no_blueprint'}        محصول نقشهٔ تأییدشده ندارد
      {'ok': False, 'reason': 'solve_errors', 'errors': [...]}
      {'ok': True, 'fid': …, 'n_files': …, 'dir': …, 'n_joints': …,
       'n_bad_joints': …, 'params': {…}}
    """
    rev, given = _body_given(order_item)
    if rev is None:
        return {'ok': False, 'reason': 'no_blueprint'}
    solved = solve(rev.data, given)
    if not solved['ok']:
        return {'ok': False, 'reason': 'solve_errors', 'errors': solved['errors']}
    if not solved.get('instances'):
        return {'ok': False, 'reason': 'solve_errors',
                'errors': [{'where': '', 'message': 'نقشه در این اندازه قطعه‌ای ندارد'}]}
    from product.models import Part
    part_ids = {p.get('bom_part_id') for p in rev.data.get('parts') or []
                if p.get('bom_part_id')}
    mat_map = {}
    if part_ids:
        mat_map = {pid: m for pid, m in Part.objects.filter(
            pk__in=part_ids).values_list('pk', 'material__name')}
    files, manifest = machine_files(
        solved, rev, materials_map=mat_map, label=order_item.product.name)
    out = order_drill_dir(order_item)
    _write_set(out, files, manifest)
    return {
        'ok': True,
        'fid': manifest['fid'],
        'dir': str(out),
        'n_files': len(files) + 1,                  # + connections.json
        'n_joints': len(manifest['connections']),
        'n_bad_joints': sum(1 for c in manifest['connections']
                            if not c['status']['ok']),
        'params': solved['params'],
    }


def stored_order_files(order_item) -> list[str]:
    out = order_drill_dir(order_item)
    if not out.exists():
        return []
    return sorted(p.name for p in out.iterdir() if p.is_file())


def order_drill_report(order_item) -> dict | None:
    """گزارش ذخیره‌شدهٔ این آیتم (مانیفست) — نبود = None."""
    path = order_drill_dir(order_item) / 'connections.json'
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except ValueError:
        return None


def order_drill_zip(order_item):
    """ZIP مجموعهٔ آیتم — اگر نبود، همان‌جا تولید می‌شود (سفارش‌های قدیمی)."""
    from product.drill_store import zip_response
    rep = ensure_order_drill_files(order_item)
    if not rep.get('ok'):
        return None, rep
    out = order_drill_dir(order_item)
    files = {}
    for p in sorted(out.iterdir()):
        if p.is_file() and p.name != 'connections.json':
            enc = 'utf-16' if p.name.endswith('.CUT') else 'utf-8'
            files[p.name] = p.read_text(encoding=enc)
    manifest = order_drill_report(order_item) or {}
    return zip_response(files, manifest, manifest.get('fid', 'order')), rep
