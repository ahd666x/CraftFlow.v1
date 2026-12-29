# -*- coding: utf-8 -*-
"""وضعیت نمایش مدل سه‌بعدی محصول — مرجع واحد شرط نمایش (مأموریت §۳).

پیش از این، شرط «رسپی یا خانواده یا BOM» در قالب‌ها پراکنده بود و محصولِ
دارای نقشهٔ موتور هندسی (بدون رسپی قدیمی/BOM) نمایش نمی‌شد. این تابع
وضعیت را یک‌جا تعیین می‌کند:

- محصول موتور هندسی (geometry_def دارد): منبع هندسه فقط نسخهٔ تأییدشده و
  «منتشرشده» است؛ در نبود آن، ویجت رندر نمی‌شود و API خطای ساختاریافته
  می‌دهد — هرگز به رسپی قدیمی برنمی‌گردد (مأموریت §۱).
- محصول قدیمی: همان شرط سازگاری قبلی (خانواده یا رسپی یا BOM فرمول ساخت).
"""

def model3d_state(product) -> dict:
    """وضعیت نمایش سه‌بعدی محصول — خروجی:
    engine:      وارد موتور هندسی شده (geometry_def دارد)
    approved:    شمارهٔ نسخهٔ تأییدشدهٔ فعال (یا None)
    draft:       شمارهٔ پیش‌نویس در جریان (یا None)
    published:   model3d_enabled — کنترل نمایش عمومی
    viewable:    ویجت نمایش داده شود؟ (منتشرشده + منبع هندسه موجود)
    legacy_src:  محصول قدیمی منبع هندسهٔ قدیمی دارد (خانواده/رسپی/BOM)
    """
    defn = getattr(product, 'geometry_def', None)
    approved_no = defn.approved.number if defn and defn.approved_id else None
    draft_no = defn.draft.number if defn and defn.draft_id else None
    legacy_src = bool(getattr(product, 'model3d_family', '')
                      or getattr(product, 'model3d_recipe', None))
    if not legacy_src and getattr(product, 'pk', None):
        try:
            legacy_src = product.bom.exists()
        except Exception:
            legacy_src = False
    published = bool(product.model3d_enabled)
    engine = defn is not None
    if engine:
        viewable = published and approved_no is not None
    else:
        viewable = published and legacy_src
    return {
        'engine': engine,
        'approved': approved_no,
        'draft': draft_no,
        'published': published,
        'viewable': viewable,
        'legacy_src': legacy_src,
    }
