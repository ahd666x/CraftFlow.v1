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
    ثبت می‌شود (نادیده‌گرفتن هشدار بدون ردی ممنوع است)."""
    defn = get_definition(product)
    if rev is None:
        rev = defn.draft
    _check_rev(defn, rev)
    res = solve(rev.data)
    if not res['ok']:
        raise RevisionError(
            'تأیید ممکن نیست؛ solve خطا دارد: '
            + '؛ '.join(e['message'] for e in res['errors'][:5]))
    errors, (parts, joints, holes) = unapproved_items(rev)
    extremes = check_blueprint_extremes(rev.data, values=res['params'])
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
    defn.save(update_fields=['approved', 'status', 'updated_at'])
    _log_event(defn, 'approve_override' if ((errors or extremes)
                                            and override_reason)
               else 'approve', rev=rev, user=user,
               note=override_reason or '')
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
    مرز، شرط «تأیید تازه» است نه «بازگرداندن»."""
    defn = get_definition(product)
    _check_rev(defn, target)
    res = solve(target.data)
    if not res['ok']:
        raise RevisionError(
            'بازگشت ممکن نیست؛ نسخهٔ هدف در solve خطا دارد: '
            + '؛ '.join(e['message'] for e in res['errors'][:5]))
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
    خروجی: (گزارش بوت‌استرپ، خطاهای اسکیما).
    """
    from product.drill_archive import analyze
    analysis = analyze(product)
    if analysis is None:
        raise RevisionError('فایل scx در آرشیو سوراخکاری نیست')
    sha_map = _archive_sha_map(analysis)
    row_map = _bom_row_map(product)
    # r88 (ایراد دادهٔ بازبینی): اورراید قدیمی طراح (drill_connections)
    # پیش از تبدیل اعمال می‌شود — پیش از این نسخهٔ ویرایش‌شده در پیش‌نویس
    # گم می‌شد. سوراخِ اورراید که روی سوراخ واقعی قطعه ننشیند گزارش
    # می‌شود (override_unmapped)؛ حدس زدن ممنوع.
    legacy = (product.drill_connections
              if isinstance(product.drill_connections, list) else None)
    if legacy:
        from .core.assemble import apply_legacy_override
        conns, orep = apply_legacy_override(analysis, legacy)
        if conns is not None:
            analysis = dict(analysis, conns=conns)
            report_override = {'applied': True, **orep}
        else:
            report_override = {'applied': False, **orep}
    else:
        report_override = None
    doc, report = blueprint_from_analysis(analysis, sha256_map=sha_map,
                                          bom_row_map=row_map)
    if report_override is not None:
        report['legacy_override'] = report_override
    amb_rows = _bom_row_ambiguity(product)
    if amb_rows:
        report['bom_row_ambiguity'] = amb_rows
    # فاز ۳: ارتقای پیش‌نویس به قواعد پارامتریک (اول راستی‌آزمایی بعد
    # استخراج). اگر اسکیما خراب شد، پیش‌نویس خام جایگزین می‌شود — بوت‌استرپ
    # هرگز بهخاطر استخراج شکست‌خورده فرو نمی‌ریزد.
    from .core.parametrize import parametrize_blueprint
    summary = parametrize_blueprint(analysis['panels'], doc)
    report['parametrize'] = summary
    _, perr = validate_blueprint(doc)
    if perr:
        doc, _ = blueprint_from_analysis(analysis, sha256_map=sha_map,
                                         bom_row_map=row_map)
        report['parametrize_reverted'] = True
        report['parametrize'] = dict(
            summary, skipped=summary['skipped'] + [
                'استخراج برگشت خورد: خطای اسکیما پس از پارامتری‌سازی'])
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
    """تأیید آیتم‌به‌آیتم قطعه/اتصال/سوراخ مبهم (الزام ممیزی: تأیید صریح طراح).

    مرز همان unapproved_items است: هر آیتمی که approved نیست (proposed یا
    بی‌وضعیت) با تأیید صریح طراح approved می‌شود؛ آیتم‌های تأییدشده لمس
    نمی‌شوند؛
    سوراخ با شناسهٔ «part_id/k» تأیید می‌شود (r83 — ایراد ۲ بازبینی:
    سوراخ تازهٔ ویرایشگر هم باید گرهٔ تأیید صریح داشته باشد)؛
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
        # «part_id/k» → سوراخ k قطعهٔ part_id (همان قالبِ آیتم‌های
        # unapproved_items)
        wanted = {}
        for x in ids:
            if '/' not in x:
                continue
            pid, k = x.split('/', 1)
            wanted.setdefault(pid, set()).add(k)
        for p in doc.get('parts') or []:
            for h in p.get('holes') or []:
                if (p.get('id') in wanted
                        and h.get('k') in wanted[p['id']]
                        and h.get('status') != 'approved'):
                    h['status'] = 'approved'
                    changed += 1
    else:
        key = 'parts' if kind == 'part' else 'joints'
        for item in doc.get(key) or []:
            # همان مرز unapproved_items: هر وضعیتی جز approved یعنی هنوز
            # تأییدنشده (اسکیما وضعیت غایب را proposed می‌خواند)
            if item.get('id') in ids and item.get('status') != 'approved':
                item['status'] = 'approved'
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
    """قطعه‌ها/اتصال‌ها/سوراخ‌های هنوز-تأییدنشدهٔ یک نقشه (الزام §۴ مأموریت).

    خروجی: (خطاهای قابل‌نمایش، فهرست‌ها). قطعهٔ proposed یعنی تطبیقِ مبهم با
    BOM؛ اتصال proposed یعنی تشخیص خودکارِ تأییدنشده؛ سوراخ proposed (مثل
    سوراخ تازهٔ ویرایشگر) تا تأیید صریح طراح به خروجی ماشین راه نمی‌یابد
    (r83 — ایراد ۲ بازبینی: پیش از این سوراخ‌ها از گره خارج بودند).
    شناسهٔ سوراخ = «part_id/k»."""
    parts, joints, holes = [], [], []
    for p in rev.data.get('parts') or []:
        pid = p.get('id')
        if p.get('status') != 'approved':
            parts.append((pid, p.get('name') or pid))
        for h in p.get('holes') or []:
            if h.get('status') != 'approved':
                holes.append((f'{pid}/{h.get("k")}',
                              f'{p.get("name") or pid} · سوراخ {h.get("k")}'))
    joints = [(j.get('id'), j.get('desc') or j.get('id'))
              for j in rev.data.get('joints') or []
              if j.get('status') != 'approved']
    errors = []
    for pid, name in parts:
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
        errors.append({'where': f'parts[{pid}].holes[{k}]',
                       'message': f'سوراخ {k} در «{name.rsplit(" · ", 1)[0]}» '
                                  'هنوز تأیید نشده (proposed) — پیش از تولید '
                                  'فایل، از استودیو تأییدش کنید'})
    return errors, (parts, joints, holes)


def machine_files_for(product, given=None, rev=None):
    """فایل‌های scx/CUT/connections.json برای اندازهٔ خواسته‌شده.

    فقط از نسخهٔ تأییدشده (منبع واحد تولید)؛ بدون نقشه → None (مسیر قدیمی
    دایان۳۲ فعال می‌ماند). solve خطادار → فایل تولید نمی‌شود و خطاها
    برمی‌گردند — خروجیِ معیوبِ بی‌صدا ممنوع (الزام §۷ مأموریت).
    r68: قطعه/اتصالِ proposed هم خروجی را می‌بندد (ایراد ممیزی ۳) —
    «محصول دارای قطعهٔ مبهم نباید خروجی تولیدی بگیرد».
    r85 (ایراد ۴ بازبینی): rev = بازنگری پین‌شدهٔ سفارش — خروجی سفارش
    از همان نسخهٔ زمان سفارش می‌آید، نه نسخهٔ فعلی محصول."""
    if rev is not None:
        _check_rev(get_definition(product), rev)
    else:
        rev = approved_revision(product)
    if rev is None:
        return None
    errors, _items = unapproved_items(rev)
    if errors:
        return None, None, errors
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
    return files, manifest, []
