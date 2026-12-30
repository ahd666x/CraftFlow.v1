# -*- coding: utf-8 -*-
"""هلپر مشترک تست‌های DB موتور هندسی.

approve_all_blueprint_items = همان کاری که ویرایشگر استودیو (r72+) برای
تأیید آیتم‌به‌آیتم می‌کند؛ در تست‌ها برای رسیدن به نقشهٔ کاملاً-تأییدشده
مثل کارِ واقعی طراح استفاده می‌شود. سوراخ‌ها هم تأیید می‌شوند (r83 —
گروه سوراخ هم در گرهٔ تأیید/تولید است).

r87 (ایراد ۷ بازبینی): گرهٔ تأیید حالت‌های مرزی را هم می‌بندد؛ برای
نقشهٔ واقعی دایان۳۲ که بازهٔ کامل ۱۰۰..۸۰۰۰ دارد و در کمینه‌ها نمی‌شود،
جریان واقعی طراح = پذیرش آگاهانهٔ بازهٔ کارگاهی با دلیل اورراید (ثبت
ApprovalEvent). گرهٔ خودِ مرزی در تست‌های اختصاصی رد/باز اثبات می‌شود.
"""

import copy


def approve_all_blueprint_items(product, user=None):
    """تأیید همهٔ قطعه‌ها/اتصال‌ها/سوراخ‌های نقشهٔ فعال — بازنگری تازه.

    اگر تنها مانع، هشدار حالت‌های مرزی باشد (آیتم‌ها همه سالم)، مثل
    طراح واقعی با «دلیل اورراید» می‌پذیرد — ممیزی ثبت می‌شود."""
    from geometry.services import (RevisionError, approve_revision,
                                   approved_revision, draft_revision,
                                   save_revision)
    base = draft_revision(product) or approved_revision(product)
    assert base is not None, 'نقشه‌ای برای تأیید نیست'
    doc = copy.deepcopy(base.data)
    for p in doc.get('parts') or []:
        p['status'] = 'approved'
        for h in p.get('holes') or []:
            h['status'] = 'approved'
        # v2: نمونه‌های صریح و سوراخ‌های سطح نمونه هم تأیید می‌شوند
        for it in p.get('instances') or []:
            it['status'] = 'approved'
            for r in (it.get('hole_rules') or {}).values():
                r['status'] = 'approved'
            for h in it.get('extra_holes') or []:
                h['status'] = 'approved'
    for j in doc.get('joints') or []:
        j['status'] = 'approved'
    rev, _errors = save_revision(product, doc, origin='manual', user=user)
    try:
        approve_revision(product, rev, user=user)
    except RevisionError as e:
        msg = str(e)
        if 'حالت‌های مرزی' in msg or 'مرزی' in msg:
            approve_revision(
                product, rev, user=user,
                override_reason='پذیرش بازهٔ کارگاهی محصول — تولید فقط '
                                'در اندازه‌های سفارش‌شده مجاز است')
        else:
            raise
    return rev
