# product/management/commands/backfill_order_item_on_tasks.py
"""
بک‌فیلد فیلد order_item روی ProductionTask‌هایی که خالی است ولی part دارد.

ترتیب قواعد (r30: دو جایگزین جدید برای تسک‌های قدیمی):
۱) از روی part.f3 با regex \.item(\d+)$ عدد order_item_id استخراج می‌شود —
   دقیق‌ترین شواهد؛ فقط وقتی آیتم همان سفارش باشد پذیرفته می‌شود.
۲) اگر سفارش فقط یک آیتم داشته باشد، همان آیتم ملاک است.
۳) در سفارش‌های چندآیتمی، قطعه (یا قطعهٔ پایهٔ آن) با فرمول ساخت (BOM)
   محصولات آیتم‌های همان سفارش سنجیده می‌شود؛ اگر فقط یکی از آیتم‌ها این
   قطعه را در BOM داشته باشد، همان آیتم ملاک است. برهم‌خوردنِ چند معنا → رد.

تسک‌هایی که هیچ قاعده‌ای رویشان جواب ندهد دست‌نخورده می‌مانند (فقط شمرده
می‌شوند) تا دادهٔ مبهم با حدس پر نشود.
"""
from django.core.management.base import BaseCommand
from django.db.models import Q
import re

from product.models import ProductionTask, OrderItem, ProductBOM


class Command(BaseCommand):
    help = 'بک‌فیلد فیلد order_item روی تسک‌هایی که part دارند ولی order_item خالی است'

    def add_arguments(self, parser):
        parser.add_argument(
            '--dry-run',
            action='store_true',
            help='فقط گزارش می‌دهد بدون ذخیره در دیتابیس'
        )

    def handle(self, *args, **options):
        dry_run = options['dry_run']
        tasks = ProductionTask.objects.filter(
            Q(order_item__isnull=True) & Q(part__isnull=False)
        ).select_related('order', 'part', 'part__base_part')

        total = tasks.count()
        self.stdout.write(f"تعداد تسک‌های قابل بررسی: {total}")

        # نقشهٔ آیتم‌های هر سفارش (برای جایگزین «تک‌آیتمی»)
        items_by_order = {}
        for item in OrderItem.objects.only('id', 'order_id', 'product_id').order_by('id'):
            items_by_order.setdefault(item.order_id, []).append(item)

        # کشِ نگاشت «قطعهٔ پایه → مجموعهٔ محصولات» (برای جایگزین BOM)
        base_part_products = {}
        for bom_part_id, product_id in ProductBOM.objects.values_list('part_id', 'product_id'):
            base_part_products.setdefault(bom_part_id, set()).add(product_id)

        updated = 0
        skipped = 0
        by_rule = {'f3': 0, 'single_item': 0, 'bom': 0}
        for task in tasks:
            order_item = None
            rule = None

            # قاعدهٔ ۱ — پسوند بارکد
            match = re.search(r'\.item(\d+)$', task.part.f3 or '')
            if match:
                candidate = items_by_order.get(task.order_id, [])
                wanted = int(match.group(1))
                candidate = next((i for i in candidate if i.id == wanted), None)
                if candidate is not None:
                    order_item, rule = candidate, 'f3'

            # قاعدهٔ ۲ — سفارش تک‌آیتمی
            if order_item is None:
                candidates = items_by_order.get(task.order_id, [])
                if len(candidates) == 1:
                    order_item, rule = candidates[0], 'single_item'

            # قاعدهٔ ۳ — تطبیق قطعهٔ پایه با BOM آیتم‌های همان سفارش
            if order_item is None:
                base_id = task.part.base_part_id or task.part_id
                products = base_part_products.get(base_id, set())
                candidates = [
                    i for i in items_by_order.get(task.order_id, [])
                    if i.product_id in products
                ]
                if len(candidates) == 1:
                    order_item, rule = candidates[0], 'bom'

            if order_item is None:
                skipped += 1
                continue

            if dry_run:
                self.stdout.write(
                    f"Task {task.id}: order={task.order_id} item={order_item.id} (قاعده: {rule})"
                )
            else:
                task.order_item = order_item
                task.save(update_fields=['order_item'])

            updated += 1
            by_rule[rule] += 1

        mode = '--dry-run' if dry_run else ''
        self.stdout.write(
            self.style.SUCCESS(
                f"تعداد {updated} رکورد اصلاح شد "
                f"(بارکد: {by_rule['f3']}، سفارش تک‌آیتمی: {by_rule['single_item']}، "
                f"BOM: {by_rule['bom']})؛ {skipped} رکورد مبهم/غیرقابل‌تشخیص ماند "
                f"({mode} {'حالت آزمایشی' if dry_run else 'حالت اجرایی'})."
            )
        )
