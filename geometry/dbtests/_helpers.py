# -*- coding: utf-8 -*-
"""هلپر مشترک تست‌های DB موتور هندسی.

approve_all_blueprint_items = همان کاری که ویرایشگر استودیو (r72+) برای
تأیید آیتم‌به‌آیتم می‌کند؛ در تست‌ها برای رسیدن به نقشهٔ کاملاً-تأییدشده
مثل کارِ واقعی طراح استفاده می‌شود. سوراخ‌ها هم تأیید می‌شوند (r83 —
گروه سوراخ هم در گرهٔ تأیید/تولید است).
"""

import copy


def approve_all_blueprint_items(product, user=None):
    """تأیید همهٔ قطعه‌ها/اتصال‌ها/سوراخ‌های نقشهٔ فعال — بازنگری تازه."""
    from geometry.services import (approve_revision, approved_revision,
                                    draft_revision, save_revision)
    base = draft_revision(product) or approved_revision(product)
    assert base is not None, 'نقشه‌ای برای تأیید نیست'
    doc = copy.deepcopy(base.data)
    for p in doc.get('parts') or []:
        p['status'] = 'approved'
        for h in p.get('holes') or []:
            h['status'] = 'approved'
    for j in doc.get('joints') or []:
        j['status'] = 'approved'
    rev, _errors = save_revision(product, doc, origin='manual', user=user)
    approve_revision(product, rev, user=user)
    return rev
