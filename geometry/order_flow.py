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
import os
import shutil
from pathlib import Path

from django.conf import settings

from .core.machine import machine_files
from .core.solve import solve
from .services import approved_revision

logger = logging.getLogger(__name__)


def order_drill_dir(order_item) -> Path:
    """پوشهٔ سوراخ‌کاری این آیتم سفارش — جدا از drillgen محصول."""
    return Path(settings.DATA_DIR) / 'geometry' / 'orders' / str(order_item.pk)


def _write_set(out: Path, files: dict, manifest: dict):
    """نوشتن اتمیک مجموعه (r70 — ایراد ممیزی ۵).

    پیش از این، بازنویسی روی پوشهٔ موجود فایل‌های اندازهٔ قبلی را نگه
    می‌داشت (اثبات ممیزی: تولید در H=220 سپس H=200 → ۳۳ فایل؛ ZIP هر دو
    اندازه را داشت — اپراتور می‌توانست اندازهٔ غلط را سوراخ‌کاری کند).

    الگو: نوشتن کامل در پوشهٔ موقت خواهرخوان → جابه‌جایی پوشه‌ها با rename
    (اتمیک در سطح سیستم‌عامل) → پاک‌کردن پوشهٔ قدیمی. شکست در میانهٔ نوشتن
    مجموعهٔ قبلی را دست‌نخورده می‌گذارد؛ پنجرهٔ بی‌فایل به یک rename
    محدود می‌شود و فایل منسوخ هرگز نمی‌ماند."""
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(out.name + '.tmp')
    old = out.with_name(out.name + '.old')
    shutil.rmtree(tmp, ignore_errors=True)
    shutil.rmtree(old, ignore_errors=True)
    tmp.mkdir(parents=True)
    for name, text in files.items():
        enc = 'utf-16' if name.endswith('.CUT') else 'utf-8'
        (tmp / name).write_text(text, encoding=enc)
    (tmp / 'connections.json').write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
    replaced = False
    if out.exists():
        os.rename(out, old)
        replaced = True
    try:
        os.rename(tmp, out)
    except OSError:
        if replaced and not out.exists():
            os.rename(old, out)          # بازگرداندن مجموعهٔ قبلی
        raise
    shutil.rmtree(old, ignore_errors=True)


def _body_given(order_item):
    """نسخهٔ تأییدشده + ابعاد سفارشی آیتم → پارامترهای بدنهٔ نقشه.

    فقط محورهایی که آیتم مقدار دارد؛ غایب = پیش‌فرض/قاعدهٔ نقشه.
    mapping عین dims_for: length→W، width→D، height→H."""
    rev = approved_revision(order_item.product)
    if rev is None:
        return None, None
    return rev, _body_given_for_rev(order_item, rev)


def body_given_for_dims(doc_params, length, width, height):
    """ابعاد (سانتی‌متر) → پارامترهای بدنهٔ سند داده‌شده (میلی‌متر).

    نگاشت مشترکِ مرز سبد/سفارش (P0): W ← length، D ← width، H ← height.
    محورِ بدون مقدار = پیش‌فرض/قاعدهٔ خود سند."""
    body_keys = {}
    for p in (doc_params or []):
        if p.get('body'):
            body_keys[p['body']] = p['key']
    if not body_keys:
        return {}
    mapping = {'W': length, 'D': width, 'H': height}
    given = {}
    for body, key in body_keys.items():
        raw = mapping.get(body)
        if raw in (None, ''):
            continue
        try:
            given[key] = float(raw) * 10.0        # سانتی‌متر → میلی‌متر
        except (TypeError, ValueError):
            continue
    return given


def _body_given_for_rev(order_item, rev):
    """ابعاد سفارشی آیتم (سانتی‌متر) → پارامترهای بدنهٔ «نسخهٔ داده‌شده».

    r85: برای بازنگری پین‌شدهٔ سفارش هم همین نگاشت اعمال می‌شود — ابعاد
    سفارش مال خودِ آیتم است، نه محصول."""
    return body_given_for_dims(rev.data.get('params'), order_item.length,
                               order_item.width, order_item.height)


def ensure_order_drill_files(order_item) -> dict:
    """تولید/به‌روزرسانی مجموعهٔ سوراخ‌کاری این آیتم — idempotent.

    r68: از services.machine_files_for تغذیه می‌شود — گرهٔ قطعه/اتصالِ
    proposed و همهٔ اعتبارسنجی‌ها در همان یک نقطه اعمال می‌شود (پیش از این
    منطق تکراری بود و گره را دور می‌زد).

    r85 (ایراد ۴ بازبینی): اولین تولید موفق، نسخهٔ تأییدشدهٔ آن زمان را
    در OrderBlueprintPin پین می‌کند؛ تولید مجدد همین آیتم (مثلاً پس از
    پاک‌شدن پوشه یا دانلود دوبارهٔ ZIP) همیشه از همان نسخهٔ پین‌شده
    می‌آید — تغییر نقشهٔ محصول، فایل‌های سفارش قدیمی را با طراحی جدید
    بازنویسی نمی‌کند.

    P0 (منبع واحد نسخه و پارامتر): پینِ source='order' در «لحظهٔ ثبت
    سفارش» از سبد ساخته شده و پارامترهای انتخابی مشتری (نه فقط W/H/D)
    را حمل می‌کند — تولید از همان‌ها حل می‌کند. سفارش‌های قدیمی‌ترِ
    بدون پین، در اولین تولیدِ موفق پین پسینی (source='backfill') از
    نسخهٔ تأییدشدهٔ فعلی می‌گیرند؛ وضعیتشان در گزارش صریح است تا
    عملیات بتواند بازبینی کند — نه فرضِ بی‌صدای «نسخهٔ زمان سفارش».

    خروجی (گزارش):
      {'ok': False, 'reason': 'no_blueprint'}        محصول نقشهٔ تأییدشده ندارد
      {'ok': False, 'reason': 'errors', 'errors': [...]}
      {'ok': True, 'fid': …, 'n_files': …, 'dir': …, 'n_joints': …,
       'n_bad_joints': …, 'params': {…}, 'revision': N, 'pinned': bool,
       'pin_source': 'order'|'backfill', 'params_source': 'order'|'derived'}
    """
    from .models import OrderBlueprintPin
    pin = OrderBlueprintPin.objects.filter(order_item=order_item).first()
    pinned_rev = pin.revision if pin else None
    # پارامترها: اولویت با انتخاب ثبت‌شدهٔ مشتری (پین سبد/سفارش)؛ محورهای
    # بدنه همیشه از ابعاد آیتم (قرارداد قیمت و سفارش) بازنویسی می‌شوند.
    # پینِ بدون پارامتر (سفارش قدیمی) = مشتق از ابعاد، مثل r85.
    if pinned_rev is not None:
        rev = pinned_rev
        given = dict(pin.params or {})
        given.update(_body_given_for_rev(order_item, rev))
        params_source = 'order' if (pin.params or pin.source == 'order') \
            else 'derived'
    else:
        rev, given = _body_given(order_item)
        params_source = 'derived'
    if rev is None:
        return {'ok': False, 'reason': 'no_blueprint'}
    from .services import machine_files_for
    try:
        outcome = machine_files_for(order_item.product, given, rev=pinned_rev,
                                    rev_source='order_pin')
    except Exception as exc:
        # بازنگری پین‌شده به تعریف فعلی محصول نیست (ادغام/جابه‌جایی عجیب)
        return {'ok': False, 'reason': 'errors', 'errors': [
            {'where': '', 'message': f'نسخهٔ پین‌شدهٔ سفارش قابل استفاده '
                                      f'نیست: {exc}'}]}
    if outcome is None:
        return {'ok': False, 'reason': 'no_blueprint'}
    files, manifest, errors = outcome
    if errors:
        return {'ok': False, 'reason': 'errors', 'errors': errors}
    out = order_drill_dir(order_item)
    _write_set(out, files, manifest)
    if pinned_rev is None:
        # پین فقط بعد از تولید موفق ساخته می‌شود (سفارشی که هنوز فایل
        # نگرفته، تعهدی به نسخه‌ای ندارد) — پسینی و صریح، نه بی‌صدا
        OrderBlueprintPin.objects.get_or_create(
            order_item=order_item, defaults={'revision': rev})
    return {
        'ok': True,
        'fid': manifest['fid'],
        'dir': str(out),
        'n_files': len(files) + 1,                  # + connections.json
        'n_joints': len(manifest['connections']),
        'n_bad_joints': sum(1 for c in manifest['connections']
                            if not c['status']['ok']),
        'params': manifest.get('params', {}),
        'revision': rev.number,
        'pinned': pinned_rev is not None,
        'pin_source': pin.source if pin is not None else 'backfill',
        'params_source': params_source,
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
