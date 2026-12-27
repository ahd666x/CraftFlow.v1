"""موتور هشدار تاخیر ایستگاه‌ها.

هر آیتم سفارش با آخرین «گزارش تولید» (ProductionLog) خود مشخص می‌شود در
کدام ایستگاه است؛ اگر بیش از «حد هشدار (روز)» تنظیمات ادمین در همان
ایستگاه مانده باشد، یک هشدار تاخیر ساخته (فقط یک‌بار) و به کارگران همان
ایستگاه و همهٔ سوپریوزرها اعلان می‌رود.

اجرای دوره‌ای: کامند ``check_delay_alerts`` با cron (deploy/selvi-delay-check.cron)
و به‌صورت کمکی همان سوییپ هنگام باز شدن داشبورد هم صدا زده می‌شود تا بدون
cron هم هشدارها زنده بمانند. ساخت هشدار با get_or_create است پس اجرای
مکرر بی‌ضرر است.
"""
import logging

import jdatetime
from django.db.models import OuterRef, Subquery
from django.contrib.auth.models import User

from .models import (
    DelayAlert, DelaySettings, Notification, Order, OrderItem,
    ProductionLog, STATION_CHOICES,
)

logger = logging.getLogger(__name__)


def _stage_workers(stage):
    """کاربران فعالِ یک ایستگاه بر اساس پروفایل کارگر."""
    from .models import WorkerProfile
    return User.objects.filter(
        workerprofile__stage=stage, is_active=True,
    )


def _superusers():
    return User.objects.filter(is_superuser=True, is_active=True)


def _item_label(item):
    order_no = item.order.number or str(item.order.id)
    return f"{item.product.name} سفارش {order_no}"


def run_delay_sweep():
    """سوییپ هشدار تاخیر — برمی‌گرداند لیست هشدارهای تازه ساخته‌شده."""
    settings = DelaySettings.get_settings()
    if not settings.enabled:
        return []

    today = jdatetime.date.today()
    cutoff = today - jdatetime.timedelta(days=settings.threshold_days)

    latest_log = ProductionLog.objects.filter(
        order_item=OuterRef('pk'),
    ).order_by('-created_at', '-id')

    items = (
        OrderItem.objects
        .annotate(
            last_stage=Subquery(latest_log.values('stage')[:1]),
            last_date=Subquery(latest_log.values('created_at')[:1]),
        )
        .filter(last_stage__isnull=False, last_date__lte=cutoff)
        .exclude(last_stage='shipping')
        .exclude(order__status__in=list(Order.LOCKED_STATUSES) + ['completed'])
        .select_related('order', 'product')
    )

    created_alerts = []
    for item in items:
        days = (today - item.last_date).days
        alert, was_created = DelayAlert.objects.get_or_create(
            order_item=item,
            stage=item.last_stage,
            defaults={
                'entered_at': item.last_date,
                'days_in_stage': max(days, 0),
            },
        )
        if was_created:
            created_alerts.append(alert)
            _notify_alert(alert, item, days)

    return created_alerts


def _notify_alert(alert, item, days):
    """اعلان هشدار تاخیر به کارگران ایستگاه + همهٔ سوپریوزرها."""
    stage_name = dict(STATION_CHOICES).get(alert.stage, alert.stage)
    message = (
        f"هشدار تاخیر: «{_item_label(item)}» حدود {days} روز "
        f"در ایستگاه {stage_name} مانده است."
    )
    recipients = set()
    for user in _stage_workers(alert.stage):
        recipients.add(user.id)
    for user in _superusers():
        recipients.add(user.id)
    Notification.objects.bulk_create([
        Notification(
            recipient_id=uid,
            kind='delay_warning',
            message=message,
            delay_alert=alert,
        ) for uid in recipients
    ])


def notify_delay_answers(alert, answers):
    """اعلان ثبت پاسخ تاخیر: پاسخ‌ها به سوپریوزرها می‌رود؛ اگر سوپریوزر
    به‌جای ایستگاه پاسخ داده باشد، کارگران همان ایستگاه هم مطلع می‌شوند."""
    answers = list(answers)
    if not answers:
        return
    item = alert.order_item
    stage_name = dict(STATION_CHOICES).get(alert.stage, alert.stage)
    label = _item_label(item)
    summary = '؛ '.join(
        f"{(a.question_text or 'سوال')}: {a.selected_option}" for a in answers
    )
    actor_id = answers[0].answered_by_id
    if answers[0].on_behalf:
        message = (
            f"دلیل تاخیر «{label}» در ایستگاه {stage_name} توسط مدیر ثبت شد: {summary}"
        )
        recipients = {u.id for u in _stage_workers(alert.stage)}
        recipients |= {u.id for u in _superusers()}
    else:
        who = answers[0].answered_by.username if answers[0].answered_by else '—'
        message = (
            f"دلیل تاخیر «{label}» در ایستگاه {stage_name} توسط {who} ثبت شد: {summary}"
        )
        recipients = {u.id for u in _superusers()}
    recipients.discard(actor_id)
    Notification.objects.bulk_create([
        Notification(
            recipient_id=uid,
            kind='delay_answer',
            message=message,
            delay_alert=alert,
            delay_answer=answers[0],
        ) for uid in recipients
    ])
