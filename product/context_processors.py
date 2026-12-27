"""شمارندهٔ اعلان‌های خوانده‌نشده برای نوار بالای پنل."""


def notification_badge(request):
    user = getattr(request, 'user', None)
    if user is None or not getattr(user, 'is_authenticated', False):
        return {}
    try:
        unread = user.notifications.filter(is_read=False).count()
    except Exception:
        return {}
    return {'unread_notifications': unread}
