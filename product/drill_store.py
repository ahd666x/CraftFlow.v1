# -*- coding: utf-8 -*-
"""ذخیره، بازتولید و تحویل فایل‌های سوراخ‌کاری محصولات.

فایل‌های هر محصول (۱۵ scx + دو CUT + connections.json) در
DATA_DIR/drillgen/<شناسهٔ محصول>/ نگه‌داری می‌شوند — بیرون از media تا
عموم به آن‌ها دسترسی نداشته باشند؛ تحویل فقط از مسیر ادمین انجام می‌شود.

تولید خودکار: با هر تغییر ابعاد پیش‌فرض محصول (سیگنال)، با ذخیرهٔ ویرایش
اتصال‌ها و با فرمان rebuild_dayan32_bom دوباره ساخته می‌شوند — بدون دخالت
دستی. ویرایش دستی مانیفست (Product.drill_connections) در هر تولید اعمال
می‌شود؛ اگر اتصال‌های ویرایش‌شده اعتبارسنجی را رد کنند، فایل‌ها بدون
اورراید ساخته می‌شوند و خطاها برگردانده می‌شود.
"""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from django.conf import settings
from django.http import HttpResponse

from .drillgen import (Dayan32Geometry, Dayan32Params,
                       apply_connection_overrides, build_connection_plan,
                       build_panels, generate_dayan32)

logger = logging.getLogger(__name__)

DRILL_FAMILY_DAYAN32 = 'dayan32'
DRILL_FAMILIES = {DRILL_FAMILY_DAYAN32: 'کمد دایان ۳۲'}

# بازهٔ مجاز ابعاد (میلی‌متر) برای تولید فایل سوراخ‌کاری
MIN_DIM_MM, MAX_DIM_MM = 150.0, 3200.0

FILENAME_RE = r'^[\w\u0600-\u06FF.\u200c\-]+\.(scx|CUT|json)$'


def drill_dir(product) -> Path:
    return Path(settings.DATA_DIR) / 'drillgen' / str(product.pk)


def _cm(value) -> float | None:
    """مقدار سانتی‌متری محصول → عدد؛ نامعتبر = None."""
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    return v if v > 0 else None


def _mm(cm_value: float) -> float:
    return float(cm_value) * 10.0


def dims_for(product, w_cm=None, h_cm=None, d_cm=None):
    """ابعاد (سانتی‌متر) از ورودی یا ابعاد پیش‌فرض محصول + خطاها.

    طول محصول = پهنای جلو (W)، عرض = عمق (D)، ارتفاع = ارتفاع (H)."""
    W = _cm(w_cm if w_cm not in (None, '') else product.length)
    D = _cm(d_cm if d_cm not in (None, '') else product.width)
    H = _cm(h_cm if h_cm not in (None, '') else product.height)
    errors = []
    for name, v in (('پهنا', W), ('عمق', D), ('ارتفاع', H)):
        if v is None:
            errors.append(f'{name} معتبر نیست')
        elif not (MIN_DIM_MM <= _mm(v) <= MAX_DIM_MM):
            errors.append(
                f'{name} باید {MIN_DIM_MM / 10:g} تا {MAX_DIM_MM / 10:g} '
                f'سانتی‌متر باشد')
    return W, D, H, errors


def params_for(product, w_cm=None, h_cm=None, d_cm=None):
    """پارامترهای دایان۳۲ (میلی‌متر) + خطاها."""
    W, D, H, errors = dims_for(product, w_cm=w_cm, h_cm=h_cm, d_cm=d_cm)
    if errors:
        return None, errors
    return Dayan32Params(W=_mm(W), D=_mm(D), H=_mm(H)), []


def fid_for(w_cm, d_cm, h_cm) -> str:
    """شناسهٔ فایل‌ها مثل فایل واقعی شما: 32.60.200 = پهنا.عمق.ارتفاع."""
    return f'{_cm(w_cm):g}.{_cm(d_cm):g}.{_cm(h_cm):g}'


def generate_files(product, w_cm=None, h_cm=None, d_cm=None):
    """تولید در حافظه: (فایل‌ها، مانیفست، خطاهای ابعاد).

    ویرایش دستی اتصال‌ها (اگر ذخیره شده) با اعتبارسنجی اعمال می‌شود؛ اگر
    اورراید رد شود، manifest['override_errors'] پر می‌شود و فایل‌ها با
    اتصال‌های محاسبه‌شده ساخته می‌شوند."""
    params, errors = params_for(product, w_cm=w_cm, h_cm=h_cm, d_cm=d_cm)
    if errors:
        return None, None, errors
    W, D, H, _ = dims_for(product, w_cm=w_cm, h_cm=h_cm, d_cm=d_cm)
    override = (product.drill_connections
                if isinstance(product.drill_connections, list) else None)
    files, manifest = generate_dayan32(
        params, fid_for(W, D, H), override_connections=override)
    return files, manifest, []


def regenerate(product) -> Path | None:
    """بازنویسی مجموعهٔ ذخیره‌شده با ابعاد فعلی محصول؛ مسیر پوشه را می‌دهد."""
    if getattr(product, 'drill_family', '') != DRILL_FAMILY_DAYAN32:
        return None
    files, manifest, errors = generate_files(product)
    if errors or not files:
        logger.error('تولید سوراخ‌کاری محصول %s ناموفق: %s',
                     product.pk, errors or 'فایل خالی')
        return None
    out = drill_dir(product)
    out.mkdir(parents=True, exist_ok=True)
    # فایل‌های باطنهٔ اندازه‌های قبلی پاک می‌شوند تا با مجموعهٔ تازه قاطی نشوند
    for old in out.iterdir():
        if old.is_file() and old.name not in files \
                and old.name != 'connections.json':
            old.unlink()
    for name, text in files.items():
        enc = 'utf-16' if name.endswith('.CUT') else 'utf-8'
        (out / name).write_text(text, encoding=enc)
    (out / 'connections.json').write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2),
        encoding='utf-8')
    if manifest.get('override_errors'):
        logger.warning('ویرایش اتصال‌های محصول %s اعتبارسنجی نشد: %s',
                       product.pk, manifest['override_errors'])
    return out


def stored_files(product) -> list[str]:
    """فهرست فایل‌های ذخیره‌شدهٔ محصول."""
    out = drill_dir(product)
    if not out.exists():
        return []
    return sorted(p.name for p in out.iterdir() if p.is_file())


def read_stored(product, name: str) -> Path | None:
    """مسیر امنِ یک فایل ذخیره‌شده؛ نام فایل فقط الگوی مجاز."""
    if not re.match(FILENAME_RE, name):
        return None
    path = drill_dir(product) / name
    return path if path.exists() else None


def zip_response(files: dict, manifest: dict, fid: str) -> HttpResponse:
    """ZIP فایل‌های سوراخ‌کاری برای دانلود."""
    from io import BytesIO
    buf = BytesIO()
    with ZipFile(buf, 'w', ZIP_DEFLATED) as zf:
        for name, text in files.items():
            enc = 'utf-16' if name.endswith('.CUT') else 'utf-8'
            zf.writestr(name, text.encode(enc))
        zf.writestr('connections.json',
                    json.dumps(manifest, ensure_ascii=False, indent=2)
                    .encode('utf-8'))
    resp = HttpResponse(buf.getvalue(), content_type='application/zip')
    resp['Content-Disposition'] = f'attachment; filename="drill-{fid}.zip"'
    return resp


def validate_and_save_connections(product, connections):
    """ذخیرهٔ ویرایش دستی اتصال‌ها؛ خروجی (مانیفست تازه، خطاها).

    ویرایشِ قابل‌قبول ذخیره و فایل‌ها بازتولید می‌شود؛ آرایهٔ خالی یعنی
    بازگشت به اتصال‌های خودکار (پاک‌کردن ویرایش‌ها)؛ ویرایش خراب ذخیره
    نمی‌شود و خطاها برمی‌گردد."""
    params, errors = params_for(product)
    if errors:
        return None, errors
    if connections == []:
        product.drill_connections = None
        product.save(update_fields=['drill_connections'])
        path = regenerate(product)
        files, manifest, gen_errors = generate_files(product)
        if gen_errors or files is None:
            return None, gen_errors or ['تولید فایل‌ها ناموفق بود']
        manifest['saved'] = bool(path)
        manifest['reset'] = True
        return manifest, []
    if not isinstance(connections, list):
        return None, ['connections باید آرایه باشد']
    g = Dayan32Geometry(params)
    plan = build_connection_plan(g)
    panels = build_panels(g, plan)
    _, verrors = apply_connection_overrides(panels, plan, connections)
    if verrors:
        return None, verrors
    product.drill_connections = connections
    product.save(update_fields=['drill_connections'])
    path = regenerate(product)
    files, manifest, gen_errors = generate_files(product)
    if gen_errors or files is None:
        return None, gen_errors or ['تولید فایل‌ها ناموفق بود']
    manifest['saved'] = bool(path)
    return manifest, []
