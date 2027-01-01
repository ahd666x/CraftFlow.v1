# -*- coding: utf-8 -*-
"""سرویس بازنگری‌ها — تنها مسیر مجاز نوشتن در مدل‌های geometry (فاز ۲).

قواعد (سند §۳-۴ و §۸-۲):
- هر اصلاح = بازنگری تازه؛ بازنگری موجود هرگز تغییر نمی‌کند.
- تأیید فقط وقتی مجاز است که solve در پارامترهای پیش‌فرض بدون خطا باشد —
  «هیچ اتصال نامطمئنی به‌عنوان تأییدشده ذخیره نمی‌شود» (مأموریت §۴)؛
  خطای solve یعنی اتصال تأییدشدهٔ شکسته یا هندسهٔ نامعتبر.
- بازگشت = بازنگری تازه با origin=rollback و parent=نسخهٔ هدف (ممیزی حفظ
  می‌شود؛ دادهٔ قدیمی دست‌نخورده می‌ماند).
"""

from __future__ import annotations

import copy
import hashlib

from .core.assemble import blueprint_from_analysis
from .core.schema import validate_blueprint
from .core.solve import solve
from .models import GeometryRevision, ProductDefinition


class RevisionError(ValueError):
    """خطای قابل‌نمایش به کاربر."""


class ConcurrentSaveError(RevisionError):
    """ذخیرهٔ هم‌زمان (r86 — ایراد ۶ بازبینی): مبنای ویرایش عوض شده.

    فراخوان باید سند تازه را بخواند و تغییر را دوباره اعمال کند —
    بازنویسی بی‌صدای کارِ کاربر دیگر ممنوع است. HTTP = 409 Conflict."""


def get_definition(product, create=True) -> ProductDefinition | None:
    defn = getattr(product, 'geometry_def', None)
    if defn is not None or not create:
        return defn
    return ProductDefinition.objects.create(product=product)


def approved_revision(product) -> GeometryRevision | None:
    defn = getattr(product, 'geometry_def', None)
    if defn is None or defn.approved_id is None:
        return None
    return defn.approved


def published_revision(product) -> GeometryRevision | None:
    """نسخهٔ منتشرشده در فروشگاه — پین‌شده در زمان انتشار.

    بازبینی r83 (ایراد ۱ کاربر): فروشگاه نباید «نسخهٔ تأییدشدهٔ فعال» را
    بخواند؛ وگرنه تأیید نسخهٔ جدید، نمایش فروشگاه را بی‌انتشارِ صریح عوض
    می‌کند. انتشار، همان نسخهٔ تأییدشدهٔ لحظهٔ انتشار را پین می‌کند."""
    defn = getattr(product, 'geometry_def', None)
    if defn is None or defn.published_id is None:
        return None
    return defn.published


def set_published(product, on: bool, user=None, repin=True) -> None:
    """انتشار/خروج — فقط از نسخهٔ تأییدشده (§۲)؛ رویداد ثبت می‌شود.

    انتشار (repin=True): published ← نسخهٔ تأییدشدهٔ فعلی (پین تازه).
    فعال‌سازی مجدد (repin=False، مثل toggle بعد از خروج): همان نسخهٔ
    پین‌شده قبلی نشان داده می‌شود — جابه‌جایی به نسخهٔ تازه فقط با
    انتشار صریح. خروج: نمایش خاموش؛ پین نگه داشته می‌شود."""
    defn = get_definition(product)
    if on:
        if defn.published_id is not None and not repin:
            pass            # همان نسخهٔ پین‌شده دوباره نمایش می‌یابد
        elif defn.approved_id is None:
            raise RevisionError(
                'انتشار ممکن نیست: نسخهٔ تأییدشده‌ای فعال نیست؛ ابتدا '
                'پیش‌نویس را تأیید کنید.')
        else:
            # P0 (اختلاط — §۱۱): انتشارِ نسخهٔ آلوده به قطعهٔ محصول دیگر
            # مسدود است — نسخهٔ قدیمیِ تأییدشدهٔ پیش از اصلاح هم نمی‌تواند
            # بی‌بررسی دوباره فعال شود.
            from product.ownership import ownership_errors
            own_errs = ownership_errors(product, defn.approved.data)
            if own_errs:
                raise RevisionError(
                    'انتشار ممکن نیست؛ نسخهٔ تأییدشدهٔ فعلی قطعه‌ای دارد '
                    'که به فایلِ متعلق به محصول دیگر ارجاع می‌دهد: '
                    + '؛ '.join(e['message'] for e in own_errs[:5])
                    + ' — نسخهٔ پاک را بوت‌استرپ/تأیید و بعد منتشر کنید')
            defn.published = defn.approved
            defn.save(update_fields=['published', 'updated_at'])
    from product.models import Product
    Product.objects.filter(pk=product.pk).update(model3d_enabled=on)
    product.model3d_enabled = on      # نمونهٔ درون‌حافظه هم به‌روز شود
    _log_event(defn, 'publish' if on else 'unpublish',
               rev=defn.published if on else defn.approved, user=user)


def draft_revision(product) -> GeometryRevision | None:
    defn = getattr(product, 'geometry_def', None)
    if defn is None or defn.draft_id is None:
        return None
    return defn.draft


def _next_number(defn: ProductDefinition) -> int:
    last = (GeometryRevision.objects.filter(definition=defn)
            .order_by('-number').values_list('number', flat=True).first())
    return (last + 1) if last else 1


def save_revision(product, doc, origin='edit', user=None,
                  approve=False, base_revision=None,
                  ) -> tuple[GeometryRevision, list]:
    """اعتبارسنجی → ذخیرهٔ بازنگری تازه (پیش‌نویس).

    doc: دیکشنری نقشه. خروجی: (بازنگری، خطاهای اسکیما).
    با approve=True در صورت سلامت، همان بازنگری تأییدشدهٔ فعال هم می‌شود.

    r86 (ایراد ۶ بازبینی — ذخیرهٔ هم‌زمان):
    - کل عملیات در یک تراکنش با قفل سطر تعریف (select_for_update) —
      تخصیص شمارهٔ نسخه و به‌روزرسانی پیش‌نویس اتمیک است؛ دو ذخیرهٔ
      هم‌زمان روی یک محصول دیگر شمارهٔ تکراری/زنجیرهٔ شکسته نمی‌سازند.
    - base_revision = شمارهٔ بازنگریِ مبنای ویرایش (آنچه ویرایشگر
      خوانده). اگر در این میان ذخیرهٔ دیگری پیش‌نویس را جلو برده باشد،
      ذخیره با ConcurrentSaveError رد می‌شود — بازنویسی بی‌صدا ممنوع.
    """
    if not isinstance(doc, dict):
        raise RevisionError('سند نقشه باید آبجکت JSON باشد')
    _, errors = validate_blueprint(doc)
    if not doc.get('parts'):
        # نقشهٔ بدون قطعه بی‌معناست — ذخیره نمی‌شود
        raise RevisionError('نقشه باید دست‌کم یک قطعه داشته باشد')
    from django.db import transaction
    with transaction.atomic():
        # قفل تعریف: تخصیص شماره و نوشتن پیش‌نویس، سریال می‌شود
        defn = (ProductDefinition.objects
               .select_for_update()
               .filter(pk=get_definition(product).pk).first())
        if base_revision is not None:
            cur = defn.draft.number if defn.draft_id else (
                defn.approved.number if defn.approved_id else None)
            if cur != base_revision:
                raise ConcurrentSaveError(
                    f'تغییر هم‌زمان: سند شما بر بازنگری #{base_revision} '
                    f'نشسته ولی مبنای فعلی '
                    f'{"#" + str(cur) if cur else "نسخه‌ای ندارد"} است؛ '
                    'ابتدا سند تازه را بخوانید و تغییرتان را دوباره اعمال '
                    'کنید.')
        number = _next_number(defn)
        parent = defn.draft                # زنجیرهٔ ممیزی از پیش‌نویس قبلی
        rev = GeometryRevision.objects.create(
            definition=defn, number=number,
            schema_version=doc.get('schema_version', 1),
            data=doc, origin=origin, parent=parent, created_by=user,
        )
        defn.draft = rev
        defn.save(update_fields=['draft', 'updated_at'])
        # نمونهٔ کش‌شدهٔ فراخوان (product.geometry_def) هم به‌روز شود —
        # سطرِ قفل‌شده نمونهٔ دیگری است و کش کهنه، draft_revision را
        # می‌شکند (هم‌گامی درون‌فرایندی، مستقل از تراکنش)
        cached = getattr(product, 'geometry_def', None)
        if cached is not None and cached.pk == defn.pk and cached is not defn:
            cached.draft_id = rev.pk
        if approve:
            try:
                approve_revision(product, rev, user)
            except RevisionError:
                pass                  # پیش‌نویس ماند؛ تأیید جداگانه انجام شود
    return rev, errors


def _check_rev(defn, rev):
    if rev is None or rev.definition_id != defn.pk:
        raise RevisionError('بازنگری متعلق به این محصول نیست')


def _log_event(defn, action, rev=None, user=None, note=''):
    """ثبت رویداد ممیزی چرخهٔ نسخه (مأموریت §۲/§۱۲)."""
    from .models import ApprovalEvent
    ApprovalEvent.objects.create(
        definition=defn, revision=rev, user=user, action=action, note=note)


def approve_revision(product, rev=None, user=None,
                     override_reason=None) -> GeometryRevision:
    """تأیید یک بازنگری — سخت‌گیرانه (مأموریت §۱۲).

    شرایط:
    - solve در پارامترهای پیش‌فرض سالم باشد (اتصال تأییدشدهٔ شکسته = رد)؛
    - قطعه/اتصال «proposed» (مبهم) باقی نمانده باشد — نسخه‌ای که آیتم مؤثرش
      هنوز تأییدنشده است بدون تأیید صریح وارد تولید/انتشار نمی‌شود.
    - r87 (ایراد ۷ بازبینی): نقشه در حالت‌های مرزی (کمینه/بیشینهٔ هر پارامتر
      بدنه و گوشه‌های ترکیبی) هم باید حل شود — هشدار مرزی شرط تأیید است،
      نه فقط پیام پیش‌نمایش؛ نسخهٔ معیوب در اندازهٔ سفارشی مشتری بی‌صدا به
      تولید نمی‌رسد.

    اورراید مدیریتی فقط با دلیل صریح؛ کاربر، دلیل و زمان در ApprovalEvent
    ثبت می‌شود (نادیده‌گرفتن هشدار بدون ردی ممنوع است).

    P0 (اختلاط — §۱۱): خطای مالکیت مسدودکننده است، نه هشدار — نسخه‌ای که
    قطعه‌اش به فایل خارج از مجموعهٔ مجازِ این محصول ارجاع دارد هرگز
    تأیید نمی‌شود (اگر فایل مال دیگری است، دلیلش در پیام می‌آید)."""
    defn = get_definition(product)
    if rev is None:
        rev = defn.draft
    _check_rev(defn, rev)
    res = solve(rev.data)
    if not res['ok']:
        raise RevisionError(
            'تأیید ممکن نیست؛ solve خطا دارد: '
            + '؛ '.join(e['message'] for e in res['errors'][:5]))
    from product.ownership import ownership_errors
    own_errs = ownership_errors(product, rev.data)
    if own_errs:
        # گرهٔ مالکیت — بدون اورراید؛ فایلِ محصول دیگر به تولید نمی‌رسد
        raise RevisionError(
            'تأیید ممکن نیست؛ این نسخه قطعه‌ای دارد که به فایلِ متعلق به '
            'محصول دیگر ارجاع می‌دهد: '
            + '؛ '.join(e['message'] for e in own_errs[:5]))
    errors, (parts, joints, holes) = unapproved_items(rev)
    extremes = check_blueprint_extremes(rev.data, values=res['params'])
    # ── r90 (تعمیر خودکار بازهٔ قدیمی): اصلاح r88 فقط بوت‌استرپ تازه را
    # پوشش می‌داد؛ پیش‌نویس‌های موجود با min=100 هاردکدِ قدیم همچنان در
    # گرهٔ مرزی می‌مانند و کاربر بی‌راهنما رها می‌شود («باز هم انتشار پیدا
    # نمی‌کند»). بازهٔ ناممکن پیش از رد، از نیازهای خود سند تعمیر و به‌صورت
    # بازنگری صریح (origin=range_fix) ثبت می‌شود — زنجیرهٔ ممیزی سالم؛ اگر
    # تعمیر گره را باز نکرد، همان پیام صادقانهٔ قبل برقرار است.
    range_note = ''
    if extremes and not override_reason:
        from .core.assemble import repair_body_param_ranges
        repaired_doc, changes = repair_body_param_ranges(rev.data)
        if repaired_doc is not None:
            from .core.solve import solve as _solve
            if _solve(repaired_doc)['ok'] \
                    and not check_blueprint_extremes(repaired_doc,
                                                    values=res['params']):
                old_rev = rev
                rev = GeometryRevision.objects.create(
                    definition=defn, number=_next_number(defn),
                    schema_version=old_rev.schema_version,
                    data=repaired_doc, origin='range_fix', parent=old_rev,
                    created_by=user)
                draft_fixed = False
                if defn.draft_id == old_rev.pk:
                    # پیش‌نویس هم روی نسخهٔ تعمیرشده می‌مانَد تا ویرایش بعدی
                    # دوباره از بازهٔ قدیمی شروع نشود
                    defn.draft = rev
                    draft_fixed = True
                extremes = []
                range_note = 'بازهٔ پارامترهای بدنه تعمیر شد: ' + '، '.join(
                    f'{c["param"]}: {c["was"][0]}–{c["was"][1]}'
                    f' ← {c["now"][0]}–{c["now"][1]}' for c in changes)
    if (errors or extremes) and not override_reason:
        head = ('تأیید ممکن نیست؛ این نسخه هنوز '
                f'{len(parts)} قطعه، {len(joints)} اتصال و '
                f'{len(holes)} سوراخ تأییدنشده (proposed) دارد. '
                'ابتدا از استودیو آیتم‌ها را تأیید کنید؛ برای تأیید با '
                'این وضعیت، «دلیل اورراید» الزامی است. '
                + '؛ '.join(e['message'] for e in errors[:3])) if errors else (
            'تأیید ممکن نیست؛ نقشه در حالت‌های مرزی حل نمی‌شود '
            '(بازهٔ پارامترها یا قواعد را اصلاح کنید؛ برای پذیرش '
            'آگاهانهٔ بازه، «دلیل اورراید» الزامی است): ')
        raise RevisionError(head + '؛ '.join(extremes[:4]))
    defn.approved = rev
    defn.status = 'approved'
    if range_note and draft_fixed:
        defn.save(update_fields=['approved', 'status', 'draft', 'updated_at'])
    else:
        defn.save(update_fields=['approved', 'status', 'updated_at'])
    _log_event(defn, 'approve_override' if ((errors or extremes)
                                            and override_reason)
               else 'approve', rev=rev, user=user,
               note=override_reason or range_note)
    return rev


def rollback_revision(product, target: GeometryRevision,
                      user=None) -> GeometryRevision:
    """بازگشت به نسخهٔ قبلی = بازنگری تازه با دادهٔ هدف (بدون تخریب تاریخچه).

    r69 (ایراد ممیزی ۴): هدف باید solve-سالم باشد — گرهٔ r68 پیش از این
    فقط تولید را می‌بست و rollback نسخهٔ معیوب را فعال می‌کرد.
    گرهٔ آیتم‌های مبهم همان تأیید است (§۱۳): بازگشت به نسخه‌ای با
    قطعه/اتصال proposed بدون اورراید رد می‌شود.
    r87: گرهٔ حالت‌های مرزی عمداً این‌جا نیست — بازگرداندنِ نسخهٔ
    قبلاً-تأییدشده (با پذیرشِ ثبت‌شدهٔ بازه) نباید پذیرش تازه بخواهد؛
    مرز، شرط «تأیید تازه» است نه «بازگرداندن».
    P0 (اختلاط): گرهٔ مالکیت این‌جا هم هست — بازگشت به نسخهٔ آلوده به
    قطعهٔ محصول دیگر، آن نسخه را دوباره فعال می‌کرد؛ مسدود است."""
    defn = get_definition(product)
    _check_rev(defn, target)
    res = solve(target.data)
    if not res['ok']:
        raise RevisionError(
            'بازگشت ممکن نیست؛ نسخهٔ هدف در solve خطا دارد: '
            + '؛ '.join(e['message'] for e in res['errors'][:5]))
    from product.ownership import ownership_errors
    own_errs = ownership_errors(product, target.data)
    if own_errs:
        raise RevisionError(
            'بازگشت ممکن نیست؛ نسخهٔ هدف قطعه‌ای دارد که به فایل متعلق '
            'به محصول دیگر ارجاع می‌دهد: '
            + '؛ '.join(e['message'] for e in own_errs[:5]))
    errors, _items = unapproved_items(target)
    if errors:
        raise RevisionError(
            'بازگشت ممکن نیست؛ نسخهٔ هدف دارای قطعه/اتصال/سوراخ '
            'تأییدنشده (proposed) است: '
            + '؛ '.join(e['message'] for e in errors[:3]))
    doc = dict(target.data)
    number = _next_number(defn)
    rev = GeometryRevision.objects.create(
        definition=defn, number=number,
        schema_version=target.schema_version,
        data=doc, origin='rollback', parent=target, created_by=user,
    )
    defn.approved = rev
    defn.status = 'approved'
    defn.draft = rev
    defn.save(update_fields=['approved', 'status', 'draft', 'updated_at'])
    _log_event(defn, 'rollback', rev=rev, user=user)
    return rev


def clear_draft(product):
    """پاک‌کردن پیش‌نویس (تأییدشده دست نمی‌خورد)."""
    defn = getattr(product, 'geometry_def', None)
    if defn is None:
        return
    defn.draft = None
    defn.save(update_fields=['draft', 'updated_at'])


def revision_list(product):
    defn = getattr(product, 'geometry_def', None)
    if defn is None:
        return []
    return list(GeometryRevision.objects.filter(definition=defn))


def solve_approved(product, given=None) -> dict | None:
    """solve نسخهٔ منتشرشدهٔ فروشگاه — «منبع واحد» نمایش مشتری (M3).

    r83 (ایراد ۱): فروشگاه نسخهٔ «منتشرشده» را می‌خواند نه تأییدشدهٔ
    فعال — تأیید نسخهٔ جدید نمایش را عوض نمی‌کند. منتشرشده نبود = None."""
    rev = published_revision(product)
    if rev is None:
        return None
    return solve(rev.data, given)


# ── ادغام اصلاحات دستی هنگام بوت‌استرپ مجدد (اصلاح حیاتی ۵ — §۱۰) ──────

def _item_key(item):
    return item.get('id')


def _hole_identity(h):
    """هویت محتوایی سوراخ برای انتقال تأیید — مختصات و ابعاد خام."""
    def num(v):
        return round(float(v), 2) if isinstance(v, (int, float)) else v
    return tuple(num(h.get(f)) for f in ('x', 'y', 'dia', 'depth'))


def _joint_identity(j):
    """هویت اتصال: دو سر با نمونه و سوراخ."""
    def side(s):
        return (s.get('part'), s.get('inst'), s.get('hole'))
    return (side(j.get('a') or {}), side(j.get('b') or {}))


def _merge_manual_edits(new_doc, old_doc, product=None, allowed_files=None):
    """انتقال امن اصلاحات دستی/تأییدها از مبنای قبلی به سند تازه.

    مبنای «دست» طراح هرگز با تحلیل تازه بی‌صدا بازنویسی نمی‌شود:
    - آیتم‌های origin=manual (قطعه/اتصال/سوراخ/نمونه) عیناً منتقل
      می‌شوند — طراح ساخته‌شان کرده و تحلیل آرشیو مالک آن‌ها نیست.
    - تأییدها (status=approved روی آیتم‌های خودکار) فقط با تطابق
      هویت منتقل می‌شوند؛ محتوای عوض‌شده = تعارض، نه انتقال.

    P0 (اختلاط — §۱۰): انتقال هم مالکیت را چک می‌کند. قطعهٔ دستی که به
    فایلِ خارج از مجموعهٔ مجازِ این محصول اشاره کند منتقل نمی‌شود —
    کارِ دستی روی فایل محصول دیگر نباید وارد هندسهٔ این محصول شود
    (گزارش conflict، نه انتقال). اتصال دستی هم فقط وقتی منتقل می‌شود
    که هر دو سرش بعد از انتقال در سند وجود داشته باشند.
    خروجی: (carried, conflicts) — بدون تغییر new_doc اگر خالی."""
    carried = {'parts': [], 'joints': [], 'holes': [], 'instances': []}
    conflicts = []
    old_parts = {p.get('id'): p for p in old_doc.get('parts') or []}
    new_parts = {p.get('id'): p for p in new_doc.get('parts') or []}

    # ۱) قطعه‌های دستی: جایگزین هم‌شناسه یا افزودن — با چک مالکیت فایل
    for pid, op in old_parts.items():
        if op.get('origin') != 'manual':
            continue
        f = ((op.get('source') or {}).get('file') or '').strip()
        if allowed_files is not None and f and f not in allowed_files:
            conflicts.append({
                'item': f'parts[{pid}]', 'kind': 'part',
                'reason': f'قطعهٔ دستی به فایل «{f}» اشاره دارد که در '
                          'مجموعهٔ مجاز این محصول نیست — ویرایشِ روی '
                          'فایل محصول دیگر منتقل نشد'})
            continue
        if pid in new_parts:
            new_doc['parts'][next(i for i, q in enumerate(new_doc['parts'])
                                  if q['id'] == pid)] = copy.deepcopy(op)
        else:
            new_doc['parts'].append(copy.deepcopy(op))
        carried['parts'].append(pid)

    # ۲) سوراخ‌های دستی روی قطعه‌های موجود
    for pid, op in old_parts.items():
        if pid not in new_parts:
            continue
        np = new_parts[pid]
        by_k = {h.get('k'): i for i, h in enumerate(np.get('holes') or [])}
        for h in op.get('holes') or []:
            if h.get('origin') != 'manual':
                continue
            k = h.get('k')
            if k in by_k:
                np['holes'][by_k[k]] = copy.deepcopy(h)
            else:
                np['holes'].append(copy.deepcopy(h))
            carried['holes'].append(f'{pid}/{k}')
        # بازنویسی/سوراخ‌های دستی سطح نمونه (v2)
        old_insts = {it.get('id'): it for it in op.get('instances') or []}
        for it in np.get('instances') or []:
            oi = old_insts.get(it.get('id'))
            if not oi:
                continue
            for k, r in (oi.get('hole_rules') or {}).items():
                if r.get('origin') == 'manual':
                    it.setdefault('hole_rules', {})[k] = copy.deepcopy(r)
                    carried['holes'].append(f'{pid}/{k}@{it["id"]}')
            for h in oi.get('extra_holes') or []:
                if h.get('origin') == 'manual':
                    it.setdefault('extra_holes', []).append(
                        copy.deepcopy(h))
                    carried['holes'].append(
                        f'{pid}/{h.get("k")}@{it["id"]}')

    # ۳) اتصال‌های دستی: جایگزین/افزودن با ارجاع‌های معتبر — هر دو سر
    # باید بعد از انتقال قطعه‌ها در سند تازه وجود داشته باشند (P0:
    # اتصال به قطعهٔ حذف‌شده/خارجی منتقل نمی‌شود، گزارش می‌شود)
    old_joints = {j.get('id'): j for j in old_doc.get('joints') or []}
    new_joints = {j.get('id'): j for j in new_doc.get('joints') or []}
    live_ids = {p.get('id') for p in new_doc.get('parts') or []}
    for jid, oj in old_joints.items():
        if oj.get('origin') != 'manual':
            continue
        a = (oj.get('a') or {}).get('part')
        b = (oj.get('b') or {}).get('part')
        if a not in live_ids or b not in live_ids:
            conflicts.append({
                'item': f'joints[{jid}]', 'kind': 'joint',
                'reason': 'دو سر اتصال دستی در تحلیل تازه وجود ندارد '
                          '(قطعهٔ حذف‌شده یا خارج از مجموعهٔ مجاز)؛ '
                          'اتصال منتقل نشد'})
            continue
        if jid in new_joints:
            new_doc['joints'][next(i for i, q in
                                    enumerate(new_doc['joints'])
                                    if q['id'] == jid)] = copy.deepcopy(oj)
        else:
            new_doc['joints'].append(copy.deepcopy(oj))
        carried['joints'].append(jid)

    # ۴) نمونه‌های دستی (v2): لنگر/جهت‌گیری طراح‌شده
    for pid, op in old_parts.items():
        if pid not in new_parts or op.get('origin') == 'manual':
            continue    # قطعهٔ دستی کامل منتقل شد؛ نمونه‌هایش هم با آن
        old_insts = {it.get('id'): it for it in op.get('instances') or []}
        np = new_parts[pid]
        for it in np.get('instances') or []:
            oi = old_insts.get(it.get('id'))
            if oi is None or oi.get('origin') != 'manual':
                continue
            it['anchor'] = copy.deepcopy(oi.get('anchor') or it['anchor'])
            if oi.get('orient') is not None:
                it['orient'] = copy.deepcopy(oi['orient'])
            it['origin'] = 'manual'
            carried['instances'].append(f'{pid}@{it["id"]}')

    # ۵) انتقال تأییدها فقط با تطابق هویت — تغییر محتوا = تعارض
    for pid, op in old_parts.items():
        np = new_parts.get(pid)
        if np is None:
            continue
        if op.get('status') == 'approved' and np.get('status') != 'approved':
            same = (op.get('source') or {}) == (np.get('source') or {}) \
                and op.get('barcode') == np.get('barcode')
            if same:
                np['status'] = 'approved'
            else:
                conflicts.append(
                    {'item': f'parts[{pid}]', 'kind': 'part',
                     'reason': 'محتوای قطعه در تحلیل تازه فرق دارد؛ '
                               'تأیید قبلی منتقل نشد'})
        # سوراخ‌ها: تأیید با تطابق مختصات
        new_holes = {h.get('k'): h for h in np.get('holes') or []}
        for oh in op.get('holes') or []:
            if oh.get('status') != 'approved' or oh.get('origin') != 'auto':
                continue
            nh = new_holes.get(oh.get('k'))
            if nh is None:
                continue
            if _hole_identity(oh) == _hole_identity(nh):
                nh['status'] = 'approved'
            else:
                conflicts.append(
                    {'item': f'parts[{pid}].holes[{oh.get("k")}]',
                     'kind': 'hole',
                     'reason': 'مختصات/ابعاد سوراخ در تحلیل تازه فرق '
                               'دارد؛ تأیید قبلی منتقل نشد'})
        # نمونه‌ها: تأیید با تطابق لنگر
        old_insts = {it.get('id'): it for it in op.get('instances') or []}
        for it in np.get('instances') or []:
            oi = old_insts.get(it.get('id'))
            if oi is None or oi.get('status') != 'approved':
                continue
            if (oi.get('anchor') or {}) == (it.get('anchor') or {}):
                it['status'] = 'approved'
            else:
                conflicts.append(
                    {'item': f'parts[{pid}].instances[{it.get("id")}]',
                     'kind': 'instance',
                     'reason': 'جای‌گذاری نمونه در تحلیل تازه فرق دارد؛ '
                               'تأیید قبلی منتقل نشد'})

    new_joints = {j.get('id'): j for j in new_doc.get('joints') or []}
    for jid, oj in old_joints.items():
        nj = new_joints.get(jid)
        if nj is None or oj.get('status') != 'approved' \
                or oj.get('origin') != 'auto':
            continue
        if _joint_identity(oj) == _joint_identity(nj):
            nj['status'] = 'approved'
        else:
            conflicts.append(
                {'item': f'joints[{jid}]', 'kind': 'joint',
                 'reason': 'دو سر اتصال در تحلیل تازه فرق دارد؛ '
                           'تأیید قبلی منتقل نشد'})
    return carried, conflicts


# ── بوت‌استرپ از آرشیو سوراخکاری (فاز ۲ — سند §۵) ─────────────────────

def _archive_sha_map(analysis) -> dict:
    """اثر انگشت فایل‌های مبدأ — فایل فقط خوانده می‌شود (سناریوی ۱۵)."""
    from product.drill_archive import archive_dir
    out = {}
    d = archive_dir()
    for pn in analysis['panels']:
        fid = pn.file_id
        if not fid or fid in out:
            continue
        path = d / f'{fid}.scx'
        if path.exists():
            out[fid] = hashlib.sha256(path.read_bytes()).hexdigest()
    return out


def _bom_row_map(product) -> dict:
    """part_id → ردیف BOM؛ ردیف‌های تکراری گزارش و کنار گذاشته می‌شوند.

    r88 (ایراد دادهٔ بازبینی): اگر یک Part در چند ردیف BOM آمده باشد،
    نگاشت part_id→pk مبهم است — نگاشت قدیمی بی‌صدا «آخرین ردیف» را
    برمی‌داشت و قطعه به ردیف اشتباه گره می‌خورد. ردیف مبهم انتخاب
    نمی‌شود (bom_row_id نوشته نمی‌شود) و در گزارش بوت‌استرپ فهرست
    می‌شود (bom_row_ambiguity)."""
    out, seen, dup = {}, {}, []
    for pb in product.bom.all():
        pid = pb.part_id
        if pid in seen:
            if pid not in [d['part_id'] for d in dup]:
                dup.append({'part_id': pid,
                             'rows': [seen[pid], pb.pk],
                             'reason': 'یک Part در چند ردیف BOM — '
                                       'ردیف قطعی نیست'})
            else:
                dup[[d['part_id'] for d in dup].index(pid)][
                    'rows'].append(pb.pk)
            out[pid] = None
            continue
        seen[pid] = pb.pk
        out[pid] = pb.pk
    return {k: v for k, v in out.items() if v is not None}


def _bom_row_ambiguity(product) -> list:
    """فهرست part_idهایی که در چند ردیف BOM‌اند (برای گزارش)."""
    seen, dup = {}, []
    for pb in product.bom.all():
        if pb.part_id in seen:
            if pb.part_id not in dup:
                dup.append(pb.part_id)
        else:
            seen[pb.part_id] = pb.pk
    out = []
    for pid in dup:
        out.append({'part_id': pid,
                    'rows': [pb.pk for pb in product.bom.all()
                             if pb.part_id == pid],
                    'reason': 'یک Part در چند ردیف BOM — ردیف قطعی نیست؛ '
                              'bom_row_id نوشته نشد'})
    return out


def bootstrap_product_blueprint(product, user=None,
                                approve=False) -> tuple[dict, list]:
    """ساخت پیش‌نویس نقشه از آرشیو+BOM → ذخیرهٔ بازنگری origin=bootstrap.

    - بدون فایل آرشیو → RevisionError.
    - نسخهٔ تأییدشده هرگز لمس نمی‌شود (بوت‌استرپ فقط پیش‌نویس می‌سازد).
    - r88: اورراید قدیمی drill_connections پیش از تبدیل اعمال می‌شود
      (نسخهٔ ویرایش‌شدهٔ طراح در پیش‌نویس گم نمی‌شود)؛ سوراخِ تطبیق‌نشده
      گزارش می‌شود، نه این‌که حدس زده شود.
    - اصلاح حیاتی ۵ (مأموریت §۱۰): اجرای مجدد بوت‌استرپ، اصلاحات
      دستی و تأییدهای مبنای فعلی (پیش‌نویس یا تأییدشده) را با ادغام
      امن حفظ می‌کند — آیتم‌های origin=manual عیناً منتقل می‌شوند،
      تأییدها فقط با تطابق هویت؛ تعارض‌ها گزارش می‌شوند و گزینهٔ
      بازگرداندن بازنگری قبلی همیشه هست.
    خروجی: (گزارش بوت‌استرپ، خطاهای اسکیما).
    """
    from product.drill_archive import analyze
    analysis = analyze(product)
    if analysis is None:
        raise RevisionError('فایل scx در آرشیو سوراخکاری نیست')
    own = analysis.get('ownership') or {}
    if not analysis['panels']:
        # فایل هست ولی هیچ فایلی مالکیتِ ثابتِ این محصول را ندارد —
        # بوت‌استرپِ «از فایل‌های هر محصول دیگر» ممنوع (Fail Closed)
        s = own.get('summary') or {}
        raise RevisionError(
            'هیچ فایل scx در آرشیو به این محصول تعلق ندارد '
            f"({s.get('total', 0)} فایل بررسی شد: "
            f"{s.get('ambiguous', 0)} مبهم، "
            f"{s.get('out_of_scope', 0)} خارج از محدوده، "
            f"{s.get('corrupt', 0)} خراب) — مالکیت فایل‌ها را با "
            'مانیفست آرشیو تعیین تکلیف کنید')
    sha_map = _archive_sha_map(analysis)
    row_map = _bom_row_map(product)
    panel_map = {}          # id(پنل) → (شناسهٔ Part، شناسهٔ Instance|None)
    # r88 (ایراد دادهٔ بازبینی): اورراید قدیمی طراح (drill_connections)
    # پیش از تبدیل اعمال می‌شود — پیش از این نسخهٔ ویرایش‌شده در پیش‌نویس
    # گم می‌شد. سوراخِ اورراید که روی سوراخ واقعی قطعه ننشیند گزارش
    # می‌شود (override_unmapped)؛ حدس زدن ممنوع.
    # P0 (اختلاط): اورراید فقط روی مجموعهٔ مجاز همین محصول اعمال می‌شود؛
    # اتصالِ ردشده (قطعهٔ بی‌مالکیت) هرگز بی‌صدا با اتصال خودکار دیگری
    # جایگزین نمی‌شود — اگر هیچ اتصالِ اورراید قابل اعتبارسنجی نبود،
    # اسمبل خودکار دست‌نخورده می‌مانَد و همه ردّها گزارش می‌شوند.
    legacy = (product.drill_connections
              if isinstance(product.drill_connections, list) else None)
    if legacy:
        from .core.assemble import apply_legacy_override
        conns, orep = apply_legacy_override(analysis, legacy)
        if conns and conns is not None:
            analysis = dict(analysis, conns=conns)
            report_override = {'applied': True, **orep}
        elif conns is None:
            report_override = {'applied': False, **orep}
        else:
            # هیچ اتصال معتبری از اورراید نماند — اسمبل خودکار نگه داشته
            # می‌شود؛ جایگزینیِ بی‌صدای کل اتصال‌ها با تهی ممنوع است.
            report_override = {
                'applied': False, **orep,
                'reason': 'هیچ اتصال اورراید قابل اعتبارسنجی نبود — '
                          'اسمبل خودکار دست‌نخورده ماند',
            }
    else:
        report_override = None
    doc, report = blueprint_from_analysis(analysis, sha256_map=sha_map,
                                          bom_row_map=row_map,
                                          panel_map=panel_map)
    if report_override is not None:
        report['legacy_override'] = report_override
    if own:
        report['ownership'] = {
            'summary': own.get('summary') or {},
            'ambiguous': own.get('ambiguous') or [],
            'out_of_scope': own.get('out_of_scope') or [],
            'corrupt': own.get('corrupt') or [],
            'parts_without_file': own.get('parts_without_file') or [],
        }
    amb_rows = _bom_row_ambiguity(product)
    if amb_rows:
        report['bom_row_ambiguity'] = amb_rows
    # فاز ۳: ارتقای پیش‌نویس به قواعد پارامتریک (اول راستی‌آزمایی بعد
    # استخراج). اگر اسکیما خراب شد، پیش‌نویس خام جایگزین می‌شود — بوت‌استرپ
    # هرگز بهخاطر استخراج شکست‌خورده فرو نمی‌ریزد.
    from .core.parametrize import parametrize_blueprint
    summary = parametrize_blueprint(analysis['panels'], doc,
                                    panel_map=panel_map)
    report['parametrize'] = summary
    _, perr = validate_blueprint(doc)
    if perr:
        doc, _ = blueprint_from_analysis(analysis, sha256_map=sha_map,
                                         bom_row_map=row_map,
                                         panel_map=panel_map)
        report['parametrize_reverted'] = True
        report['parametrize'] = dict(
            summary, skipped=summary['skipped'] + [
                'استخراج برگشت خورد: خطای اسکیما پس از پارامتری‌سازی'])
    # اصلاح حیاتی ۵ (§۱۰): پیش از ذخیره، اصلاحات دستی و تأییدهای مبنای
    # فعلی (پیش‌نویس یا تأییدشده) با ادغام امن منتقل می‌شوند. اگر ادغام
    # سند را نامعتبر کرد، سندِ ادغام‌نشده ذخیره می‌شود و تعارض‌ها +
    # شمارهٔ بازنگری مبنای دسترس‌پذیر گزارش می‌شوند — کار دستی در
    # تاریخچهٔ نسخه‌ها همیشه موجود است.
    base = editor_revision(product)
    if base is not None:
        base_rev, base_kind = base
        merged = copy.deepcopy(doc)
        carried, conflicts = _merge_manual_edits(
            merged, base_rev.data, product=product,
            allowed_files=(own.get('allowed') if own else None))
        _, merr = validate_blueprint(merged)
        if not merr:
            doc = merged
            report['merge'] = {
                'base_revision': base_rev.number, 'base': base_kind,
                'carried': carried, 'conflicts': conflicts,
            }
        elif carried.get('parts') or carried.get('joints') \
                or carried.get('holes') or carried.get('instances'):
            report['merge'] = {
                'base_revision': base_rev.number, 'base': base_kind,
                'applied': False,
                'carried': {'parts': [], 'joints': [], 'holes': [],
                             'instances': []},
                'conflicts': conflicts + [{
                    'item': '', 'kind': 'merge',
                    'reason': 'ادغام اصلاحات دستی سند نامعتبر می‌ساخت؛ '
                              f'تغییرات دستی در بازنگری #{base_rev.number} '
                              'موجودند — از ویرایشگر دوباره اعمال کنید'}],
            }
    rev, errors = save_revision(product, doc, origin='bootstrap', user=user)
    report['revision'] = rev.number
    if approve:
        try:
            approve_revision(product, rev, user)
            report['approved'] = True
        except RevisionError as e:
            report['approved'] = False
            report['approve_error'] = str(e)
    return report, errors


# ── بازسازی پارامتریک از مدل سه‌بعدی (§۴ مأموریت — فاز E) ─────────────

def _stored_geometric_overrides(product) -> list:
    """Overrideهای ذخیره‌شدهٔ کاربر (§۷ — با اجرای مجدد از بین نمی‌روند).

    پرس‌وجوی تازه از دیتابیس — کش رابطهٔ Django درون فرایند می‌تواند
    کهنه باشد (نوشتنِ فراخوان قبلی روی نمونهٔ دیگری از همان سطر)."""
    from .models import ProductDefinition
    defn = ProductDefinition.objects.filter(product=product).first()
    if defn is None:
        return []
    return [o for o in (((defn.visual_map or {}).get('geometric')
                        or {}).get('overrides') or [])
            if isinstance(o, dict) and (o.get('uid') or o.get('sig'))]


def generate_blueprint_from_visual(product, obj_text: str = '',
                                   glb_data: bytes = b'',
                                   dxf_text: str = '',
                                   user=None, overrides: list | None = None,
                                   ) -> tuple:
    """مدل سه‌بعدی + آرشیو + BOM → پیش‌نویس بازنگری origin=geometric.

    - مولد (blueprint_gen) سند و گزارش را می‌سازد؛ این‌جا ذخیرهٔ نسخه‌دار.
    - Overrideهای ذخیره‌شده با ورودی تازه ادغام می‌شوند (اصلاح کاربر با
      اجرای مجدد تشخیص از بین نمی‌رود — §۷ مأموریت).
    - اصلاحات دستی/تأییدهای مبنای فعلی با همان ادغام امن بوت‌استرپ
      منتقل می‌شوند (§۱۰)؛ بازنگری تأییدشده هرگز لمس نمی‌شود.
    - نتیجه همیشه «پیش‌نویس» است؛ تأیید/انتشار از همان چرخهٔ نسخه.
    خروجی: (گزارش مولد، خطاهای اسکیما)."""
    from .reconstruction.blueprint_gen import generate_from_model
    from .reconstruction.service import GeometricImportError
    # کلید ادغام = uid نمونه (تفکیک قطعات تکراری — سخت‌سازی §۲)؛
    # عقب‌رو: Overrideهای قدیمیِ فقط-امضا نگه داشته می‌شوند
    merged = {str(o.get('uid') or o.get('sig')): o
              for o in _stored_geometric_overrides(product)}
    for o in overrides or []:
        if isinstance(o, dict) and (o.get('uid') or o.get('sig')):
            merged[str(o.get('uid') or o.get('sig'))] = o
    overrides = list(merged.values())
    try:
        doc, report = generate_from_model(
            product, obj_text=obj_text, glb_data=glb_data,
            dxf_text=dxf_text, overrides=overrides)
    except GeometricImportError as e:
        raise RevisionError(str(e))
    if not doc.get('parts'):
        raise RevisionError(
            'هیچ قطعه‌ای از مدل/آرشیو ساخته نشد — مدل یا آرشیو این محصول '
            'قابل تحلیل نیست: ' + '؛ '.join(
                (report.get('frame_notes') or [])[:3]))
    # مالکیت فایل‌ها برای ادغام امن (P0): مجموعهٔ مجاز همین محصول
    from product.ownership import resolve_product_archive_files
    own = None
    try:
        own = resolve_product_archive_files(product)
    except Exception:
        own = None
    base = editor_revision(product)
    if base is not None:
        base_rev, base_kind = base
        merged_doc = copy.deepcopy(doc)
        carried, conflicts = _merge_manual_edits(
            merged_doc, base_rev.data, product=product,
            allowed_files=(own.get('allowed') if own else None))
        _, merr = validate_blueprint(merged_doc)
        if not merr:
            doc = merged_doc
            report['merge'] = {
                'base_revision': base_rev.number, 'base': base_kind,
                'carried': carried, 'conflicts': conflicts,
            }
        elif carried.get('parts') or carried.get('joints') \
                or carried.get('holes') or carried.get('instances'):
            report['merge'] = {
                'base_revision': base_rev.number, 'base': base_kind,
                'applied': False,
                'carried': {'parts': [], 'joints': [], 'holes': [],
                            'instances': []},
                'conflicts': conflicts + [{
                    'item': '', 'kind': 'merge',
                    'reason': 'ادغام اصلاحات دستی سند نامعتبر می‌ساخت؛ '
                              f'تغییرات دستی در بازنگری #{base_rev.number} '
                              'موجودند — از ویرایشگر دوباره اعمال کنید'}],
            }
    rev, errors = save_revision(product, doc, origin='geometric', user=user)
    report['revision'] = rev.number
    report['schema_errors'] = errors
    report['overrides'] = dict(report.get('overrides') or {},
                               stored=overrides)
    # پیشنهاد مولد + Overrideها در visual_map (آینه — نقشه خودش در بازنگری است)
    defn = get_definition(product)
    vm = dict(defn.visual_map or {})
    geo = dict(vm.get('geometric') or {})
    geo['overrides'] = overrides
    vm['geometric'] = geo
    vm['generated'] = report
    defn.visual_map = vm
    defn.save(update_fields=['visual_map', 'updated_at'])
    return report, errors


# ── ویرایشگر هندسی (مرحلهٔ دوم ممیزی — r72) ───────────────────────────

def editor_revision(product):
    """بازنگریِ مبنای ویرایش: پیش‌نویس اگر هست، وگرنه نسخهٔ تأییدشده.

    خروجی: None یا (بازنگری، 'draft' | 'approved')."""
    rev = draft_revision(product)
    if rev is not None:
        return rev, 'draft'
    rev = approved_revision(product)
    if rev is not None:
        return rev, 'approved'
    return None


def editor_state(product):
    """سند ویرایش + زمینهٔ بازبینی برای ویرایشگر (فقط خواندن).

    خروجی: None یا دکشنری با سند خام (لنگر/جهت/اتصال با شناسهٔ پایدار)،
    فهرست آیتم‌های هنوز-تأییدنشده و خطاهای اسکیمای سندِ فعلی."""
    base = editor_revision(product)
    if base is None:
        return None
    rev, shown = base
    doc = copy.deepcopy(rev.data)
    _errors, (parts, joints, holes) = unapproved_items(rev)
    _, schema_errors = validate_blueprint(doc)
    return {
        'revision': rev, 'shown': shown, 'doc': doc,
        'unapproved_parts': parts, 'unapproved_joints': joints,
        'unapproved_holes': holes,
        'schema_errors': schema_errors,
    }


def preview_blueprint(product, doc, given=None):
    """پیش‌نمایش نقشهٔ ویرایش‌شده بدون ذخیره — اعتبارسنجی + solve.

    همان محرکی که تأیید را می‌پاید: خطای اسکیما/اتصال پیش از ذخیره دیده
    می‌شود. هیچ رکوردی ساخته نمی‌شود.
    خروجی: (solved یا None، خطاهای اسکیما)."""
    if not isinstance(doc, dict):
        raise RevisionError('سند نقشه باید آبجکت JSON باشد')
    _, errors = validate_blueprint(doc)
    if errors:
        return None, errors
    solved = solve(doc, given)
    if solved['ok']:
        # الزام §۷: بررسی نتیجه در ابعاد حداقل/حداکثر پارامترهای بدنه —
        # خطای اندازه‌های مرزی به‌عنوان هشدار به طراح گزارش می‌شود؛
        # داوری اصلی همان solve اندازهٔ فعلی است
        extreme_warn = check_blueprint_extremes(doc, values=solved['params'])
        solved = dict(solved)
        solved['warnings'] = list(solved.get('warnings', [])) + extreme_warn
    return solved, []


def check_blueprint_extremes(doc, values):
    """حل نقشه در کمینه/بیشینهٔ پارامترهای بدنه — هشدارهای مرزی (§۷).

    برای هر پارامتری که body دارد (W/H/D)، solve در min و max آن اجرا
    می‌شود (بقیه در مقدار پیش‌فرض). خطای مرزی = هشدارِ قابل‌نمایش؛
    اندازهٔ فعلی دست‌نخورده می‌ماند (داوری با همان solve اصلی است).

    r87 (ایراد ۷ بازبینی): ترکیب گوشه‌های چند-پارامتری هم چک می‌شود —
    همهٔ ۲^n حالتِ (کمینه/بیشینه)×(W,H,D) با هم حل می‌شوند؛ نقشه‌ای که
    در هر محور جداگانه سالم است اما در گوشه (W کمینه + H کمینه) می‌شکند
    (مثلاً سوراخ ثابت درب) دیگر بی‌گزارش نمی‌ماند."""
    from itertools import product as _iproduct
    from .core.expr import ExprError, eval_expr
    warnings = []
    bounds = []          # [(key, body, min_v, max_v)]
    for p in doc.get('params') or []:
        key, body = p.get('key'), p.get('body')
        if not body:
            continue
        try:
            lo = float(eval_expr(p.get('min'), dict(values or {})))
            hi = float(eval_expr(p.get('max'), dict(values or {})))
        except (ExprError, TypeError, ValueError):
            continue
        if hi < lo:
            lo, hi = hi, lo
        bounds.append((key, body, lo, hi))
        for bound, v in (('min', lo), ('max', hi)):
            res = solve(doc, {key: v})
            if not res['ok']:
                msgs = '؛ '.join(e['message'] for e in res['errors'][:2])
                warnings.append(
                    f'در {("کمینه" if bound == "min" else "بیشینه")}ٔ {body} '
                    f'({key}={v:g}) نقشه حل نمی‌شود: {msgs}')
    # گوشه‌های چند-پارامتری: هر ترکیب (کمینه/بیشینه) از پارامترهای بدنه —
    # تک‌محوری بالا با بقیه در پیش‌فرض چک شد؛ گوشه‌ها همهٔ محورها را هم‌زمان
    # روی مرز می‌برند و پارازیتِ چند-پارامتری را می‌گیرند
    if len(bounds) >= 2:
        for combo in _iproduct(*[(lo, hi) for _, _, lo, hi in bounds]):
            given = {b[0]: v for b, v in zip(bounds, combo)}
            res = solve(doc, given)
            if not res['ok']:
                msgs = '؛ '.join(e['message'] for e in res['errors'][:2])
                corner = '، '.join(
                    f'{b[1]}={v:g}' for b, v in zip(bounds, combo))
                warnings.append(f'در گوشهٔ مرزی ({corner}) نقشه حل '
                               f'نمی‌شود: {msgs}')
    return warnings


def approve_blueprint_items(product, kind, ids, user=None):
    """تأیید آیتم‌به‌آیتم قطعه/اتصال/سوراخ/نمونهٔ مبهم (تأیید صریح طراح).

    مرز همان unapproved_items است: هر آیتمی که approved نیست (proposed یا
    بی‌وضعیت) با تأیید صریح طراح approved می‌شود؛ آیتم‌های تأییدشده لمس
    نمی‌شوند؛
    سوراخ با شناسهٔ «part_id/k» تأیید می‌شود (r83 — ایراد ۲ بازبینی:
    سوراخ تازهٔ ویرایشگر هم باید گرهٔ تأیید صریح داشته باشد)؛
    نمونه با «part_id@inst_id» (v2 — نمونهٔ اضافی بوت‌استرپ)؛
    هر تغییر = بازنگری تازه با origin=item_ok و parent=مبنای ویرایش —
    اسنپ‌شات تغییرناپذیر و زنجیرهٔ ممیزی سالم. مبنای تغییر: پیش‌نویس اگر
    هست وگرنه نسخهٔ تأییدشده (حاصل، پیش‌نویس تازه می‌شود؛ نسخهٔ فعال
    هرگز لمس نمی‌شود).
    خروجی: (بازنگری، تعداد تأییدشده‌ها)."""
    if kind not in ('part', 'joint', 'hole'):
        raise RevisionError('نوع آیتم فقط part، joint یا hole است')
    base = editor_revision(product)
    if base is None:
        raise RevisionError('این محصول هنوز نقشهٔ هندسی ندارد')
    base_rev, _shown = base
    if isinstance(ids, str):
        ids = [ids]
    ids = {x for x in (ids or []) if isinstance(x, str)}
    if not ids:
        raise RevisionError('شناسه‌ای برای تأیید داده نشد')
    doc = copy.deepcopy(base_rev.data)
    changed = 0
    if kind == 'hole':
        # «part_id/k» یا «part_id/k@inst» → سوراخ k (بازنویسی نمونه یا مشترک)
        wanted = {}
        for x in ids:
            if '/' not in x:
                continue
            pid, k = x.split('/', 1)
            wanted.setdefault(pid, set()).add(k)
        for p in doc.get('parts') or []:
            w = wanted.get(p['id'])
            if not w:
                continue
            for h in p.get('holes') or []:
                if h.get('k') in w and h.get('status') != 'approved':
                    h['status'] = 'approved'
                    changed += 1
            for it in p.get('instances') or []:
                iid = it.get('id')
                rules = it.setdefault('hole_rules', {})
                for h in it.get('extra_holes') or []:
                    if h.get('k') in w and h.get('status') != 'approved':
                        h['status'] = 'approved'
                        changed += 1
                for k in w:
                    kk = k.split('@', 1)
                    if len(kk) == 2 and kk[1] == iid:
                        r = rules.get(kk[0])
                        if r is not None and r.get('status') != 'approved':
                            r['status'] = 'approved'
                            changed += 1
    else:
        key = 'parts' if kind == 'part' else 'joints'
        for item in doc.get(key) or []:
            # همان مرز unapproved_items: هر وضعیتی جز approved یعنی هنوز
            # تأییدنشده (اسکیما وضعیت غایب را proposed می‌خواند)
            if item.get('id') in ids and item.get('status') != 'approved':
                item['status'] = 'approved'
                changed += 1
        if kind == 'part':
            # «part_id@inst_id» → وضعیت نمونهٔ صریح (v2)
            for p in doc.get('parts') or []:
                for it in p.get('instances') or []:
                    aid = f'{p.get("id")}@{it.get("id")}'
                    if aid in ids and it.get('status') != 'approved':
                        it['status'] = 'approved'
                        changed += 1
    if not changed:
        # هیچ‌کدام از شناسه‌ها proposed نبود — رکورد تازه یعنی اتلاف ممیزی
        return base_rev, 0
    rev, _errors = save_revision(product, doc, origin='item_ok', user=user)
    return rev, changed


# ── خروجی ماشین‌کاری از نقشهٔ تأییدشده (فاز ۴ — سند §۸-۳) ─────────────

def blueprint_body_given(product, cm_values):
    """مقادیر w/h/d سانتی‌متری ورودی (مثل کوئری zip) → پارامترهای بدنهٔ نقشه.

    فقط پارامترهایی که body دارند جابه‌جا می‌شوند (W/H/D)؛ بقیهٔ پارامترها
    با پیش‌فرض/قاعدهٔ خودشان حل می‌شوند. بدون نقشهٔ تأییدشده → None."""
    rev = approved_revision(product)
    if rev is None:
        return None
    given = {}
    cm_values = cm_values or {}
    for p in rev.data.get('params') or []:
        body = p.get('body')
        if not body:
            continue
        raw = cm_values.get({'W': 'w', 'H': 'h', 'D': 'd'}[body])
        if raw in (None, ''):
            continue
        try:
            given[p['key']] = float(raw) * 10.0     # سانتی‌متر → میلی‌متر
        except (TypeError, ValueError):
            continue
    return given


def unapproved_items(rev):
    """قطعه‌ها/اتصال‌ها/سوراخ‌ها/نمونه‌های هنوز-تأییدنشدهٔ یک نقشه (§۴).

    خروجی: (خطاهای قابل‌نمایش، فهرست‌ها). قطعهٔ proposed یعنی تطبیقِ مبهم با
    BOM؛ اتصال proposed یعنی تشخیص خودکارِ تأییدنشده؛ سوراخ proposed (مثل
    سوراخ تازهٔ ویرایشگر) تا تأیید صریح طراح به خروجی ماشین راه نمی‌یابد
    (r83 — ایراد ۲ بازبینی: پیش از این سوراخ‌ها از گره خارج بودند).
    v2: نمونهٔ (instances[]) با وضعیت proposed هم گره است — نمونهٔ اضافیِ
    بوت‌استرپ (مازاد quantity) تا جای‌گذاری/تأیید طراح تولید نمی‌گیرد.
    شناسهٔ سوراخ = «part_id/k»؛ نمونه = «part_id@inst_id»."""
    parts, joints, holes = [], [], []
    for p in rev.data.get('parts') or []:
        pid = p.get('id')
        pname = p.get('name') or pid
        if p.get('status') != 'approved':
            parts.append((pid, pname))
        for h in p.get('holes') or []:
            if h.get('status') != 'approved':
                holes.append((f'{pid}/{h.get("k")}',
                              f'{pname} · سوراخ {h.get("k")}'))
        # نمونه‌های صریح (v2): وضعیت None = ارث از قطعه
        insts = p.get('instances') or []
        inst_status = {it.get('id'): (it.get('status')
                                      if it.get('status') is not None
                                      else p.get('status'))
                       for it in insts}
        for it in insts:
            iid = it.get('id') or ''
            st = inst_status.get(iid)
            if st != 'approved':
                parts.append((f'{pid}@{iid}', f'{pname} · نمونه {iid}'))
            for k, r in (it.get('hole_rules') or {}).items():
                if r.get('status') is not None and r.get('status') != 'approved':
                    holes.append((f'{pid}/{k}@{iid}',
                                  f'{pname} · نمونه {iid} · سوراخ {k}'))
            for h in it.get('extra_holes') or []:
                if h.get('status') != 'approved':
                    holes.append((f'{pid}/{h.get("k")}@{iid}',
                                  f'{pname} · نمونه {iid} · '
                                  f'سوراخ {h.get("k")}'))
    joints = [(j.get('id'), j.get('desc') or j.get('id'))
              for j in rev.data.get('joints') or []
              if j.get('status') != 'approved']
    errors = []
    for pid, name in parts:
        if '@' in pid:
            base, iid = pid.split('@', 1)
            errors.append({'where': f'parts[{base}].instances[{iid}]',
                           'message': f'نمونهٔ {iid} از «{name.rsplit(" · ", 1)[0]}» '
                                      'هنوز تأیید نشده (proposed) — پیش از '
                                      'تولید فایل، از استودیو تأییدش کنید'})
        else:
            errors.append({'where': f'parts[{pid}]',
                           'message': f'قطعهٔ «{name}» هنوز تأیید نشده '
                                      '(proposed) — پیش از تولید فایل، از '
                                      'استودیو تأییدش کنید'})
    for jid, desc in joints:
        errors.append({'where': f'joints[{jid}]',
                       'message': f'اتصال {jid} «{desc}» هنوز تأیید نشده '
                                  '(proposed) — پیش از تولید فایل، از '
                                  'استودیو تأییدش کنید'})
    for hid, name in holes:
        pid, k = hid.split('/', 1)
        if '@' in k:
            k, iid = k.split('@', 1)
            where = f'parts[{pid}].instances[{iid}]'
        else:
            where = f'parts[{pid}].holes[{k}]'
        errors.append({'where': where,
                       'message': f'سوراخ {k.split("@")[0]} در '
                                  f'«{name.rsplit(" · ", 1)[0]}» '
                                  'هنوز تأیید نشده (proposed) — پیش از تولید '
                                  'فایل، از استودیو تأییدش کنید'})
    return errors, (parts, joints, holes)


def machine_files_for(product, given=None, rev=None, rev_source=None):
    """فایل‌های scx/CUT/connections.json برای اندازهٔ خواسته‌شده.

    فقط از نسخهٔ تأییدشده (منبع واحد تولید)؛ بدون نقشه → None (مسیر قدیمی
    دایان۳۲ فعال می‌ماند). solve خطادار → فایل تولید نمی‌شود و خطاها
    برمی‌گردند — خروجیِ معیوبِ بی‌صدا ممنوع (الزام §۷ مأموریت).
    r68: قطعه/اتصالِ proposed هم خروجی را می‌بندد (ایراد ممیزی ۳) —
    «محصول دارای قطعهٔ مبهم نباید خروجی تولیدی بگیرد».
    r85 (ایراد ۴ بازبینی): rev = بازنگری پین‌شدهٔ سفارش — خروجی سفارش
    از همان نسخهٔ زمان سفارش می‌آید، نه نسخهٔ فعلی محصول.
    P0 (§۳-۴ قاعدهٔ ۶): rev_source در مانیفست ثبت می‌شود تا تولید مستقیم
    مدیریتی (approved_direct) با تولید سفارش (order_pin) اشتباه نشود.
    P0 (اختلاط — §۱۱): گرهٔ مالکیت — نسخه‌ای که قطعه‌اش به فایل خارج از
    مجموعهٔ مجازِ این محصول ارجاع دارد فایل تولیدی نمی‌گیرد؛ مسیر CNC
    (scx/CUT/ZIP) و فایل سفارش از همین یک نقطه بسته می‌شود."""
    if rev is not None:
        _check_rev(get_definition(product), rev)
    else:
        rev = approved_revision(product)
    if rev is None:
        return None
    errors, _items = unapproved_items(rev)
    if errors:
        return None, None, errors
    from product.ownership import ownership_errors
    own_errs = ownership_errors(product, rev.data)
    if own_errs:
        return None, None, own_errs
    # r89 (بازتولید مشکل کاربر): اندازهٔ خارج از بازهٔ فروش برای «تولید»
    # رد صریح است — solve برای پیش‌نمایش مرزها را نرم می‌گیرد (clamp)،
    # اما فایل ماشینِ اندازهٔ ناموجود هرگز خاموشه ساخته نمی‌شود (صداقت
    # §۷: نه فایل W=320 در پاسخ به سفارش W=100، نه خطای مبهم).
    if given:
        from .core.expr import ExprError, eval_expr
        vals = {}
        for p in rev.data.get('params') or []:
            try:
                vals[p['key']] = float(p.get('expr'))
            except (TypeError, ValueError):
                pass
        oob = []
        for k, v in given.items():
            spec = next((p for p in rev.data.get('params') or []
                        if p.get('key') == k), None)
            if not spec:
                continue
            try:
                lo = float(eval_expr(spec.get('min'), vals))
                hi = float(eval_expr(spec.get('max'), vals))
            except (ExprError, TypeError, ValueError):
                continue
            try:
                v = float(v)
            except (TypeError, ValueError):
                continue
            if v < lo - 1e-9 or v > hi + 1e-9:
                oob.append(
                    {'where': f'params[{k}]',
                     'message': (f'اندازهٔ {spec.get("label") or k} خارج از '
                                 f'بازهٔ قابل ساخت این محصول است '
                                 f'({lo:g} تا {hi:g}میلی‌متر؛ درخواست {v:g}) '
                                 '— سفارش قابل تولید نیست')})
        if oob:
            return None, None, oob
    solved = solve(rev.data, given)
    if not solved['ok']:
        return None, None, solved['errors']
    if not solved['instances']:
        return None, None, [
            {'where': '', 'message': 'نقشه در این اندازه قطعه‌ای ندارد'}]
    from .core.machine import machine_files
    from product.models import Part
    mat_map = {}
    part_ids = {p.get('bom_part_id') for p in rev.data.get('parts') or []
                if p.get('bom_part_id')}
    if part_ids:
        mat_map = {pid: m for pid, m in Part.objects.filter(
            pk__in=part_ids).values_list('pk', 'material__name')}
    files, manifest = machine_files(solved, rev, materials_map=mat_map,
                                    label=product.name)
    manifest['revision_source'] = rev_source or 'approved_direct'
    return files, manifest, []
