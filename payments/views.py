"""
ویوهای پرداخت.

نکته‌ی کلیدی: در این پروژه `Order` مالکیت تولید است و `generate_tasks()`
روی آن فراخوانی می‌شود. بنابراین پرداخت باید *بعد* از ایجاد تسک‌ها
اندام بگیرد — وگرنه سفارش در حالت `draft` می‌ماند و هیچ کارگاهی نمی‌داند
چه چیزی باید بسازد.
"""
from django.shortcuts import get_object_or_404, redirect, render
from django.contrib.auth.decorators import login_required
from django.conf import settings
from django.db import transaction
from django.utils import timezone
from django.contrib import messages

from product.models import Order
from .models import Payment, PaymentMethod, Transaction
from .gateways import PaymentGatewayFactory


def _display_methods():
    """
    روش‌های پرداخت قابل‌نمایش به مشتری.

    ردیف‌های فعال PaymentMethod (مدیریت از پنل ادمین) ملاک‌اند؛ اگر ادمین هنوز
    هیچ ردیفی نساخته باشد، با درگاه پیش‌فرضِ تنظیمات رفتار قدیمی حفظ می‌شود تا
    تسویه هیچ‌وقت خالی نماند.
    """
    methods = PaymentMethod.active_methods()
    if methods:
        return methods
    default = getattr(settings, 'DEFAULT_PAYMENT_GATEWAY', 'zarinpal')
    if default in (PaymentGatewayFactory._gateways or {}):
        return [PaymentMethod(name='پرداخت آنلاین', gateway_code=default)]
    return []


def _finish_payment(request, payment, result):
    """پس از verify موفق، پرداخت، تراکنش و سفارش را تکمیل می‌کند."""
    order = payment.order

    payment.status = 'success'
    payment.transaction_id = result.get('ref_id', '')
    payment.paid_at = timezone.now()
    payment.save()

    Transaction.objects.create(
        payment=payment,
        amount=payment.amount,
        ref_id=result.get('ref_id', ''),
        card_pan=result.get('card_pan', ''),
    )

    if order.status == 'cancelled':
        # پول دریافت شده و ثبت شد، اما سفارش لغوشده نباید دوباره زنده شود یا تولید بخورد.
        if request is not None:
            messages.warning(
                request,
                'این سفارش قبلاً لغو شده بود؛ پرداخت شما ثبت شد. لطفاً با پشتیبانی تماس بگیرید.',
            )
        return redirect('storefront:order_detail', order_id=order.id)

    order.status = 'paid'
    order.paid_at = payment.paid_at
    order.save(update_fields=['status', 'paid_at'])

    # Generate production tasks after successful payment
    result = order.generate_tasks()
    if not result.get('success'):
        messages.warning(
            request,
            f"پرداخت موفق، اما صدور سند با مشکل مواجه شد: {result.get('error')}",
        )

    # پیامک وضعیت به مشتری — بعد از commit تراکنش پرداخت؛ تکراری هم دوباره نمی‌رود
    if order.tasks.exists():
        from product.customer_notifications import schedule_notify
        schedule_notify('paid', order)

    return redirect('storefront:order_detail', order_id=order.id)


@login_required
def payment_create(request, order_id):
    order = get_object_or_404(Order, id=order_id, user=request.user)
    if order.status == 'cancelled':
        messages.error(request, 'این سفارش لغو شده است و قابل پرداخت نیست.')
        return redirect('storefront:order_detail', order_id=order.id)
    if order.status in ('paid', 'shipped', 'delivered'):
        messages.error(request, 'این سفارش قبلاً پرداخت شده است.')
        return redirect('storefront:order_detail', order_id=order.id)

    payment, created = Payment.objects.get_or_create(
        order=order,
        defaults={
            'amount': order.final_amount,
            'gateway': getattr(settings, 'DEFAULT_PAYMENT_GATEWAY', 'zarinpal'),
        },
    )
    if not created and payment.status == 'success':
        return redirect('storefront:order_detail', order_id=order.id)
    if not created and payment.amount != order.final_amount:
        # مبلغ سفارش بعد از ساخت Payment عوض شده؛ بدون هم‌گام‌سازی، کاربر مبلغ قدیمی را
        # در درگاه می‌پردازد و verify بعد از پرداخت به‌خاطر ناهم‌خوانی مبلغ رد می‌شود.
        # کد authority قبلی هم به مبلغ قدیمی وصل است و باطل می‌شود.
        payment.amount = order.final_amount
        payment.authority = ''
        payment.status = 'pending'
        payment.save(update_fields=['amount', 'authority', 'status'])

    if request.method == 'POST':
        # انتخاب روش پرداخت: اولویت با method_id (روش‌های تعریف‌شده در پنل)؛
        # پارامتر قدیمی gateway فقط برای سازگاری و حالت بدون ردیفِ ادمین است.
        method = None
        method_id = request.POST.get('method_id')
        if method_id:
            method = PaymentMethod.objects.filter(id=method_id, is_active=True).first()
            if method is None:
                return render(request, 'payments/payment_error.html',
                              {'error': 'روش پرداخت انتخاب‌شده معتبر یا فعال نیست.', 'order': order})
            gateway_name = method.gateway_code
        else:
            gateway_name = request.POST.get('gateway', payment.gateway)

        allowed_gateways = getattr(PaymentGatewayFactory, '_gateways', {}) or {}
        if gateway_name not in allowed_gateways:
            return render(request, 'payments/payment_error.html',
                          {'error': 'درگاه پرداخت انتخاب‌شده معتبر نیست.', 'order': order})
        payment.gateway = gateway_name
        payment.save(update_fields=['gateway'])

        gateway = PaymentGatewayFactory.get(payment.gateway)
        result = gateway.pay(request, payment)
        if result.get('success'):
            return redirect(result['url'])

        return render(request, 'payments/payment_error.html',
                      {'error': result.get('error'), 'order': order})

    # GET request - show payment method selection
    return render(request, 'payments/payment_create.html',
                  {'order': order, 'payment': payment, 'methods': _display_methods()})


@login_required
def payment_verify(request):
    authority = request.GET.get('Authority')
    gateway_name = request.GET.get('gateway')
    payment = None

    if gateway_name == 'cash_on_delivery':
        payment_id = request.GET.get('payment_id')
        if payment_id:
            payment = get_object_or_404(Payment, id=payment_id, order__user=request.user)
        else:
            return redirect('cart:cart_detail')
    else:
        payment = get_object_or_404(
            Payment, authority=authority, order__user=request.user,
        )

    order = payment.order

    expected_amount = order.final_amount
    if payment.amount != expected_amount:
        payment.status = 'failed'
        payment.save()
        return render(request, 'payments/payment_error.html', {
            'error': f'مبلغ پرداخت ({payment.amount}) با مبلغ سفارش ({expected_amount}) مطابقت ندارد.',
            'order': order,
        })

    # پرداخت درب منزل: پول هنوز دریافت نشده، پس سفارش `paid` نمی‌شود و
    # Payment هم `pending` می‌ماند تا مدیر هنگام تحویل آن را تسویه کند.
    # اما تولید باید همین‌جا راه بیفتد؛ بدون generate_tasks() سفارش در
    # `draft` می‌ماند و هیچ کارگاهی نمی‌داند چه چیزی بسازد (همان قرارداد
    # `_finish_payment`). فراخوانی تکراری هم امن است: generate_tasks()
    # خودش تسک تکراری نمی‌سازد و این شرط هم فقط بار اول عبور می‌کند.
    if payment.gateway == 'cash_on_delivery':
        if not order.tasks.exists() and order.status not in Order.LOCKED_STATUSES:
            task_result = order.generate_tasks()
            if not task_result.get('success'):
                messages.warning(
                    request,
                    f"سفارش ثبت شد، اما صدور سند با مشکل مواجه شد: {task_result.get('error')}",
                )
        # پیامک وضعیت به مشتری — فقط اگر تولید واقعاً شروع شده باشد؛
        # تکراری (بازدید دوبارهٔ همین مسیر) دوباره پیامک نمی‌فرستد
        if order.tasks.exists():
            from product.customer_notifications import schedule_notify
            schedule_notify('cod', order)
        messages.success(
            request,
            'سفارش شما ثبت شد. مبلغ آن هنگام تحویل پرداخت خواهد شد.',
        )
        return redirect('storefront:order_detail', order_id=order.id)

    # Idempotency check - if already successfully paid, don't verify again
    if payment.status == 'success':
        return redirect('storefront:order_detail', order_id=order.id)

    gateway = PaymentGatewayFactory.get(payment.gateway)
    result = gateway.verify(request, payment)
    if result.get('success'):
        # دو callback هم‌زمان (رفرش/تلاش مجدد درگاه) هر دو verify موفق می‌گیرند؛
        # فقط اولی اجازهٔ تکمیل دارد و دومی پس از قفل، success را می‌بیند.
        with transaction.atomic():
            locked = Payment.objects.select_for_update().select_related('order').get(pk=payment.pk)
            if locked.status == 'success':
                return redirect('storefront:order_detail', order_id=locked.order_id)
            return _finish_payment(request, locked, result)

    payment.status = 'failed'
    payment.save()
    return render(request, 'payments/payment_error.html',
                  {'error': result.get('error'), 'order': order})