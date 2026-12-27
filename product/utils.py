# product/utils.py - اضافه کردن تابع assign_task_to_worker برای درگ‌اند‌دراپ

import re
import json
import math
import logging
import traceback
from datetime import datetime, time, timedelta
from collections import defaultdict, deque
from copy import copy
from dataclasses import dataclass
from decimal import Decimal

import time as _time
import jdatetime
from django.db import transaction
from django.db.models import Exists, OuterRef, Prefetch, Q, Max
from django.contrib.auth.models import User
from django.utils import timezone

DEFAULT_TASK_DURATION_MINUTES = 60

from .models import (
    ProductionTask,
    OrderItem,
    ProductionLog,
    ProductionEvent,
    PaintingProcess,
    PaintingStage,
    WorkerProfile,
    PaintingAssignmentRule,
    Material,
    Color,
    ColorCode,
    Holiday,
    create_paint_tasks,
)

logger = logging.getLogger(__name__)


# Phase 3: Daily Material Queue sync hook
def _sync_queue_for_task_ids(task_ids, extra_dates=()):
    """Best-effort sync of DailyMaterialQueue for affected dates."""
    try:
        from inventory.services import sync_queue_for_tasks
        return sync_queue_for_tasks(task_ids, extra_dates=extra_dates)
    except Exception:
        logger.exception('_sync_queue_for_task_ids: sync failed')
        return []


def _sync_queue_for_date(date):
    """Best-effort sync of DailyMaterialQueue for a single date."""
    try:
        from inventory.services import sync_queue_for_date
        return sync_queue_for_date(date)
    except Exception:
        logger.exception('_sync_queue_for_date: sync failed')
        return []


def log_production_event(task, event_type, user=None, old_status='', new_status='',
                         old_worker=None, new_worker=None, quantity=0):
    """ثبت متمرکز رویداد تولید - همیشه از این تابع استفاده شود، نه ساخت مستقیم ProductionEvent"""
    if task is None or task.order_id is None:
        return None
    try:
        return ProductionEvent.objects.create(
            task=task,
            order=task.order,
            order_item=task.order_item,
            station_name=task.station_name,
            event_type=event_type,
            quantity=quantity,
            old_status=old_status,
            new_status=new_status,
            old_worker=old_worker,
            new_worker=new_worker,
            user=user,
        )
    except Exception:
        logger.exception("خطا در ثبت ProductionEvent (نادیده گرفته شد تا جریان اصلی مختل نشود)")


def consume_material_for_task(task):
    """
    در Engine B هیچ مصرف خودکاری هنگام تکمیل تسک رخ نمی‌دهد.

    کسر بابت تولید فقط از یک مسیر انجام می‌شود:
    ``DailyMaterialQueue → execute_daily_delivery``.

    اگر این تابع کاری می‌کرد، بسته‌ای که انبار از صف روزانه بیرون داده دوباره کم
    می‌شد. برای همین عمداً بی‌اثر است؛ نقطهٔ تماس باقی مانده تا فراخوانی‌های
    قدیمی (مثل ``ProductionTask.save``) نشکنند.
    """
    return None


def _get_task_actual_color_code(task):
    """کد رنگ سفارش برای بخش رنگی تسک را با fallback به رنگ پیش‌فرض محصول می‌یابد."""
    if not task.order_item_id or not task.color_part:
        return None

    color_obj = task.order_item.ordercolor.filter(part=task.color_part).first()
    if color_obj and color_obj.code and color_obj.code != 'nan':
        return str(color_obj.code)

    code = _parse_default_colors(task.order_item.product).get(task.color_part)
    return str(code) if code and code != 'nan' else None


class PaintingMaterialResolutionError(Exception):
    """
    یک ``PaintingMaterialRequirement`` نتوانست به یک ``RawMaterial`` واقعی و
    یکتا تبدیل شود.

    عمداً silent fallback ندارد: نه به اسلات، نه به ماده دیگری و نه به NULL.
    """

    def __init__(self, *, requirement, process, color_code, reason):
        self.requirement = requirement
        self.process = process
        self.color_code = color_code
        self.reason = reason
        super().__init__(str(self))

    def __str__(self):
        return (
            f'نیاز نقاشی #{self.requirement.pk} قابل نگاشت به ماده اولیه واقعی '
            f'نیست (process={self.process_id} color_code={self.color_code!r}): '
            f'{REASON_LABELS.get(self.reason, self.reason)}'
        )

    @property
    def process_id(self):
        return self.process.pk if self.process is not None else None

    @property
    def slot_raw_material_id(self):
        return self.requirement.raw_material_id if self.requirement is not None else None

    def as_dict(self):
        return {
            'requirement_id': self.requirement.pk if self.requirement is not None else None,
            'process_id': self.process_id,
            'slot_raw_material_id': self.slot_raw_material_id,
            'color_code': self.color_code,
            'reason': self.reason,
            'label': REASON_LABELS.get(self.reason, self.reason),
        }


class PaintingMaterialNote:
    """هشدار غیرمسدودکننده دربارهٔ کیفیت دادهٔ نگاشت (نه دربارهٔ خود ماده)."""

    def __init__(self, *, requirement, process, color_code, reason):
        self.requirement = requirement
        self.process = process
        self.color_code = color_code
        self.reason = reason

    def __str__(self):
        return (
            f'نیاز نقاشی #{self.requirement.pk}: '
            f'{NOTE_LABELS.get(self.reason, self.reason)}'
        )

    def as_dict(self):
        return {
            'requirement_id': self.requirement.pk if self.requirement is not None else None,
            'process_id': self.process.pk if self.process is not None else None,
            'slot_raw_material_id': (
                self.requirement.raw_material_id
                if self.requirement is not None else None
            ),
            'color_code': self.color_code,
            'reason': self.reason,
            'label': NOTE_LABELS.get(self.reason, self.reason),
        }


REASON_LABELS = {
    'missing_color_variant': 'برای این کد رنگ در PaintingColorMaterialVariant نگاشتی ثبت نشده است.',
    'missing_color_code': 'کد رنگ واقعی سفارش قابل تشخیص نیست، پس اسلات رنگ‌وابسته resolve نمی‌شود.',
}

NOTE_LABELS = {
    'material_outside_process_catalog': (
        'ماده اولیه در کاتالوگ PaintingProcessMaterial این روند تعریف نشده است؛ '
        'نیاز به همان مادهٔ FK حل شد اما داده کاتالوگ ناقص است.'
    ),
}


def _load_process_material_state(process_id):
    """
    وضعیت کاتالوگ مواد یک روند، یک‌بار برای کل batch.

    Returns (variant_slots, catalog_ids, variant_map_for_code) as a loader
    that only queries the variant table when a colour code is actually needed.
    """
    from .models import PaintingProcessMaterial

    catalog_ids = set(
        PaintingProcessMaterial.objects.filter(process_id=process_id)
        .values_list('raw_material_id', flat=True)
    )
    variant_slots = set(
        PaintingProcessMaterial.objects.filter(
            process_id=process_id, is_color_variant=True
        ).values_list('raw_material_id', flat=True)
    )
    return variant_slots, catalog_ids


def _load_variant_map(process_id, color_code):
    """{slot_raw_material_id: RawMaterial واقعی} برای یک کد رنگ مشخص."""
    from .models import PaintingColorMaterialVariant

    if not color_code:
        return {}
    return {
        v.process_material.raw_material_id: v.raw_material
        for v in PaintingColorMaterialVariant.objects.filter(
            process_material__process_id=process_id,
            process_material__is_color_variant=True,
            color_code=color_code,
        ).select_related('raw_material', 'process_material')
    }


def resolve_painting_raw_material(requirement, *, process, color_code, state=None):
    """
    تنها مسیر canonical برای تبدیل یک ``PaintingMaterialRequirement`` به
    ``RawMaterial`` واقعی.

    قاعده:
      * اسلات رنگ‌وابسته → فقط از ``PaintingColorMaterialVariant`` همان کد رنگ.
      * هر مادهٔ دیگر → خودِ FK ذخیره‌شده ماده واقعی است (بدون تغییر).

    اگر ماده در کاتالوگ روند ثبت نشده باشد resolve متوقف نمی‌شود، ولی یک
    ``PaintingMaterialNote`` برگردانده می‌شود تا نقص داده قابل گزارش باشد؛
    در آن حالت هیچ ماده حدسی ساخته نمی‌شود.

    این تابع هیچ چیز را در حافظه mutate نمی‌کند و چیزی ذخیره نمی‌کند؛
    ``requirement.raw_material`` همیشه همان FK ذخیره‌شده در DB می‌ماند و
    ماده واقعی جداگانه برگردانده می‌شود.

    ``state`` فقط برای batch است تا کاتالوگ روند یک‌بار خوانده شود.
    """
    raw_material, _note = resolve_painting_raw_material_with_note(
        requirement, process=process, color_code=color_code, state=state,
    )
    return raw_material


def resolve_painting_raw_material_with_note(requirement, *, process, color_code,
                                            state=None, variant_map=None):
    """
    همان ``resolve_painting_raw_material`` ولی با گزارش ``(raw, note)``.

    ``note`` فقط برای نقص دادهٔ کاتالوگ است و هرگز باعث حذف نیاز نمی‌شود.
    """
    if requirement is None or requirement.raw_material_id is None:
        raise PaintingMaterialResolutionError(
            requirement=requirement, process=process, color_code=color_code,
            reason='material_not_in_process_catalog',
        )

    if state is None:
        state = _load_process_material_state(process.pk)
    variant_slots, catalog_ids = state
    raw_id = requirement.raw_material_id

    note = None
    if raw_id not in catalog_ids:
        # داده کاتالوگ ناقص است، ولی FK موجود هنوز یک ماده واقعی یکتاست؛
        # بنابراین نیاز حذف نمی‌شود و فقط گزارش می‌شود.
        note = PaintingMaterialNote(
            requirement=requirement, process=process,
            color_code=color_code, reason='material_outside_process_catalog',
        )

    if raw_id not in variant_slots:
        return requirement.raw_material, note

    if not color_code:
        raise PaintingMaterialResolutionError(
            requirement=requirement, process=process, color_code=color_code,
            reason='missing_color_code',
        )

    if variant_map is None:
        variant_map = _load_variant_map(process.pk, color_code)
    real = variant_map.get(raw_id)
    if real is None:
        raise PaintingMaterialResolutionError(
            requirement=requirement, process=process, color_code=color_code,
            reason='missing_color_variant',
        )
    return real, note


def resolve_painting_requirements(process, requirements, color_code, *, strict=False):
    """
    لیست requirementها را با تنها resolver بالا به ماده واقعی نگاشت می‌کند.

    Returns ``(resolved, errors)`` که هر عضو ``resolved`` یک dict با کلیدهای
    ``requirement``، ``raw_material`` و ``note`` است. requirementهای
    resolve‌نشده فقط در ``errors`` گزارش می‌شوند (بدون ساخت ماده اشتباه)؛
    در حالت ``strict=True`` اولین خطا raise می‌شود.
    """
    resolved, errors = [], []
    requirements = list(requirements)
    state = _load_process_material_state(process.pk) if requirements else None
    variant_map = None
    for requirement in requirements:
        try:
            if variant_map is None:
                variant_map = _load_variant_map(process.pk, color_code)
            raw, note = resolve_painting_raw_material_with_note(
                requirement, process=process, color_code=color_code,
                state=state, variant_map=variant_map,
            )
        except PaintingMaterialResolutionError as exc:
            if strict:
                raise
            errors.append(exc)
            continue
        resolved.append({
            'requirement': requirement, 'raw_material': raw, 'note': note,
        })
    return resolved, errors


def get_resolved_painting_requirements_for_task(task):
    """
    تنها نقطهٔ ورودِ صف روزانه به نیاز نقاشی.

    Returns ``(resolved, errors, context)``:
        resolved: [{'requirement': ..., 'raw_material': ...}] — ماده واقعی
        errors:   [PaintingMaterialResolutionError] — قابل ردیابی
        context:  {'process_id', 'stage_id', 'product_id', 'color_part', 'color_code'}

    هیچ requirementای در صورت resolve نشدن به مادهٔ اشتباه تبدیل نمی‌شود.
    """
    context = {
        'process_id': None, 'stage_id': None, 'product_id': None,
        'color_part': task.color_part, 'color_code': None,
    }
    if task.station_name != 'paint' or not task.painting_stage_id:
        return [], [], context
    if not task.order_item_id or not task.order_item.product_id:
        return [], [], context
    if not task.color_part:
        return [], [], context

    process = task.painting_stage.process
    context['process_id'] = process.pk
    context['stage_id'] = task.painting_stage_id
    context['product_id'] = task.order_item.product_id

    from .models import PaintingMaterialRequirement

    requirements = list(
        PaintingMaterialRequirement.objects.filter(
            process_id=process.pk,
            product_id=context['product_id'],
            color_part=task.color_part,
        ).filter(
            Q(stage_id=task.painting_stage_id) | Q(stage__isnull=True)
        ).select_related('raw_material')
    )

    color_code = _get_task_actual_color_code(task)
    context['color_code'] = color_code
    resolved, errors = resolve_painting_requirements(
        process, requirements, color_code,
    )
    return resolved, errors, context


def get_painting_material_requirements_for_task(task):
    """
    سازگاری با مصرف‌کننده‌های قدیمی: لیست requirementها با
    ``raw_material`` موقتاً روی مادهٔ واقعی تنظیم‌شده.

    این mutation فقط روی instance در حافظه است و هرگز ``save`` نمی‌شود؛
    مسیر canonical همان ``resolve_painting_raw_material`` است.
    """
    resolved, _errors, _context = get_resolved_painting_requirements_for_task(task)
    out = []
    for entry in resolved:
        requirement = entry['requirement']
        requirement.raw_material = entry['raw_material']
        out.append(requirement)
    return out


def get_painting_material_requirements_for_item_colorpart(order_item, color_part):
    """
    فرمول مصرف مواد برای (آیتم سفارش + بخش رنگی)، مستقل از اینکه چند Task/مرحله
    دارد. روند نقاشی از روی کد رنگ واقعی این بخش تعیین می‌شود.
    """
    if not order_item or not color_part:
        return None, []

    # 1. کد رنگ واقعی این بخش رنگی
    color_obj = order_item.ordercolor.filter(part=color_part).first()
    actual_code = None
    if color_obj and color_obj.code and color_obj.code != 'nan':
        actual_code = str(color_obj.code)
    if not actual_code:
        code = _parse_default_colors(order_item.product).get(color_part)
        actual_code = str(code) if code and code != 'nan' else None
    if not actual_code:
        return None, []

    # 2. روند نقاشی متناظر با این کد رنگ
    process = get_painting_process_for_color(actual_code)
    if not process:
        return None, []

    # 3. فرمول‌های ثبت‌شده برای (روند، محصول، بخش رنگی)
    from .models import PaintingMaterialRequirement

    requirements = list(
        PaintingMaterialRequirement.objects.filter(
            process_id=process.pk,
            product_id=order_item.product_id,
            color_part=color_part,
        ).select_related('raw_material')
    )

    # 4. نگاشت به مادهٔ واقعی از همان resolver مشترک استفاده می‌کند
    resolved, _errors = resolve_painting_requirements(
        process, requirements, actual_code,
    )

    out = []
    for entry in resolved:
        requirement = entry['requirement']
        requirement.raw_material = entry['raw_material']
        out.append(requirement)

    return process, out


# ===================================================================
#   کش‌های سراسری
# ===================================================================

FALLBACK_HEX_MAP = {
    '1': '#efe9df', '2': '#ded2ba', '3': '#c9b896', '4': '#b89968',
    '5': '#9c7b4f', '6': '#7a5c3a', '7': '#5c4530', '8': '#3f3226',
    '9': '#2b2119', '10': '#1a1512',
    'جناغی': '#8a6a45', 'بتنی': '#9c9c94',
}
FALLBACK_MATERIAL_MAP = {
    '1': 'kham', '2': 'kham', '3': 'kham', '4': 'kham', '5': 'kham',
    '6': 'kham', '7': 'kham', '8': 'balot', '9': 'gerdo', '10': 'gerdo',
    'بتنی': 'botoni', 'جناغی': 'kham', '11': 'balot',
}

_PAINT_PROCESS_CACHE = None
_PAINT_PROCESS_CACHE_TS = 0
_PAINT_WORKER_CACHE = None
_PAINT_WORKER_CACHE_TS = 0
_COLOR_HEX_CACHE = None
_COLOR_HEX_CACHE_TS = 0
_COLOR_MATERIAL_CACHE = None
_COLOR_MATERIAL_CACHE_TS = 0
_COLOR_CODE_CHOICES_CACHE = None
_COLOR_CODE_CHOICES_CACHE_TS = 0

_CACHE_TTL_SECONDS = 300


def get_color_code_choices():
    """Return ([code, code] pairs) from ColorCode records.

    Falls back to a hardcoded list when no ColorCode records exist yet
    (e.g. before the seed data migration has run).  The result is cached
    and invalidated by ``invalidate_caches``.
    """
    global _COLOR_CODE_CHOICES_CACHE, _COLOR_CODE_CHOICES_CACHE_TS
    if _COLOR_CODE_CHOICES_CACHE is None or (_time.time() - _COLOR_CODE_CHOICES_CACHE_TS) > _CACHE_TTL_SECONDS:
        qs = ColorCode.objects.filter(is_active=True).order_by('code')
        if qs.exists():
            _COLOR_CODE_CHOICES_CACHE = [(str(c.code), str(c.code)) for c in qs]
        else:
            _COLOR_CODE_CHOICES_CACHE = [(str(i), str(i)) for i in range(1, 11)] + [('جناغی', 'جناغی'), ('بتنی', 'بتنی')]
        _COLOR_CODE_CHOICES_CACHE_TS = _time.time()
    return _COLOR_CODE_CHOICES_CACHE



def invalidate_caches():
    global _PAINT_PROCESS_CACHE, _PAINT_WORKER_CACHE, _COLOR_HEX_CACHE, _COLOR_MATERIAL_CACHE, _COLOR_CODE_CHOICES_CACHE
    global _PAINT_PROCESS_CACHE_TS, _PAINT_WORKER_CACHE_TS, _COLOR_HEX_CACHE_TS, _COLOR_MATERIAL_CACHE_TS, _COLOR_CODE_CHOICES_CACHE_TS
    _PAINT_PROCESS_CACHE = None
    _PAINT_PROCESS_CACHE_TS = 0
    _PAINT_WORKER_CACHE = None
    _PAINT_WORKER_CACHE_TS = 0
    _COLOR_HEX_CACHE = None
    _COLOR_HEX_CACHE_TS = 0
    _COLOR_MATERIAL_CACHE = None
    _COLOR_MATERIAL_CACHE_TS = 0
    _COLOR_CODE_CHOICES_CACHE = None
    _COLOR_CODE_CHOICES_CACHE_TS = 0
    logger.info("کش‌های نقاشی پاک شدند.")


def cancel_unissued_paint_material_requests(pairs):
    """
    Engine A حذف شده است: دیگر «درخواست پیش‌نویس مواد» وجود ندارد.

    کاری که این تابع قبلاً می‌کرد — لغو درخواست‌های تحویل‌نشده — در Engine B
    معنا ندارد، چون صف روزانه از برنامه *مشتق* می‌شود و با حذف یا تغییر تسک
    خودش به‌روز می‌شود (سیگنال‌های ``inventory.signals``). بنابراین این تابع فقط
    یک نقطهٔ تماسِ بی‌اثر است تا فراخوانی‌های قدیمی نشکنند.
    """
    return None


def _get_process_cache():
    global _PAINT_PROCESS_CACHE, _PAINT_PROCESS_CACHE_TS
    if _PAINT_PROCESS_CACHE is None or (_time.time() - _PAINT_PROCESS_CACHE_TS) > _CACHE_TTL_SECONDS:
        _PAINT_PROCESS_CACHE = {}
        for p in PaintingProcess.objects.filter(is_active=True).prefetch_related('stages'):
            for code in (p.color_codes or []):
                _PAINT_PROCESS_CACHE[str(code)] = p
        _PAINT_PROCESS_CACHE_TS = _time.time()
    return _PAINT_PROCESS_CACHE


def get_color_hex_map():
    """Build a cache mapping color code → hex_code from ColorCode records.

    Falls back to FALLBACK_HEX_MAP for codes that have no ColorCode entry.
    The cache is invalidated whenever a Color or ColorCode instance is saved
    (via ``invalidate_caches``).
    """
    global _COLOR_HEX_CACHE, _COLOR_HEX_CACHE_TS
    if _COLOR_HEX_CACHE is None or (_time.time() - _COLOR_HEX_CACHE_TS) > _CACHE_TTL_SECONDS:
        _COLOR_HEX_CACHE = dict(FALLBACK_HEX_MAP)
        for code, hex_code in ColorCode.objects.filter(is_active=True, hex_code__gt='').values_list('code', 'hex_code'):
            if code and hex_code:
                _COLOR_HEX_CACHE[str(code)] = hex_code
        _COLOR_HEX_CACHE_TS = _time.time()
    return _COLOR_HEX_CACHE


def get_color_material_map():
    """Build a cache mapping color code → material_name from ColorCode records.

    Falls back to FALLBACK_MATERIAL_MAP for codes that have no ColorCode entry.
    """
    global _COLOR_MATERIAL_CACHE, _COLOR_MATERIAL_CACHE_TS
    if _COLOR_MATERIAL_CACHE is None or (_time.time() - _COLOR_MATERIAL_CACHE_TS) > _CACHE_TTL_SECONDS:
        _COLOR_MATERIAL_CACHE = dict(FALLBACK_MATERIAL_MAP)
        for code, material_name in ColorCode.objects.filter(is_active=True, material_name__gt='').values_list('code', 'material_name'):
            if code and material_name:
                _COLOR_MATERIAL_CACHE[str(code)] = material_name
        _COLOR_MATERIAL_CACHE_TS = _time.time()
    return _COLOR_MATERIAL_CACHE


def _get_worker_cache():
    global _PAINT_WORKER_CACHE, _PAINT_WORKER_CACHE_TS
    if _PAINT_WORKER_CACHE is None or (_time.time() - _PAINT_WORKER_CACHE_TS) > _CACHE_TTL_SECONDS:
        try:
            _PAINT_WORKER_CACHE = []
            workers_qs = WorkerProfile.objects.filter(
                stage='paint',
                is_available=True
            ).select_related('user')
            for w in workers_qs:
                user = w.user
                skill_priority = {}
                if isinstance(w.skill_priority, dict):
                    skill_priority = {k: int(v) for k, v in w.skill_priority.items() if str(v).isdigit()}
                _PAINT_WORKER_CACHE.append({
                    'user_id': user.id,
                    'skills': list(
                        {token.strip() for s in (w.skills or []) for token in str(s).split() if token.strip()}
                    ) if isinstance(w.skills, list) else [],
                    'skill_priority': skill_priority,
                    'full_name': f"{user.first_name} {user.last_name}".strip() or user.username,
                })
            logger.debug(f"کش کارگران: {len(_PAINT_WORKER_CACHE)} کارگر بارگذاری شد.")
        except Exception as e:
            logger.exception("خطا در بارگذاری کش کارگران")
            _PAINT_WORKER_CACHE = []
        _PAINT_WORKER_CACHE_TS = _time.time()
    return _PAINT_WORKER_CACHE if isinstance(_PAINT_WORKER_CACHE, list) else []


# ===================================================================
#   جایگزین امن برای eval
# ===================================================================
def _safe_eval(expr, allowed_names):
    try:
        from simpleeval import simple_eval
        return simple_eval(expr, names=allowed_names)
    except ImportError:
        import ast
        import operator
        ops = {
            ast.Add: operator.add,
            ast.Sub: operator.sub,
            ast.Mult: operator.mul,
            ast.Div: operator.truediv,
            ast.USub: operator.neg,
        }

        def _eval_node(node):
            if isinstance(node, ast.Constant):
                return node.value
            if isinstance(node, ast.Name):
                if node.id not in allowed_names:
                    raise ValueError(f"متغیر غیرمجاز: {node.id}")
                return allowed_names[node.id]
            if isinstance(node, ast.BinOp):
                return ops[type(node.op)](_eval_node(node.left), _eval_node(node.right))
            if isinstance(node, ast.UnaryOp):
                return ops[type(node.op)](_eval_node(node.operand))
            raise ValueError(f"عبارت غیرمجاز")

        tree = ast.parse(expr, mode='eval')
        return _eval_node(tree.body)


# ===================================================================
#   توابع کمکی عمومی
# ===================================================================

# product/utils.py - بالای فایل در بخش توابع کمکی

def is_working_day(jalali_date):
    """
    تعیین می‌کند که آیا تاریخ جلالی داده‌شده یک روز کاری است.
    روزهای جمعه (weekday==6) و تاریخ‌های موجود در جدول Holiday تعطیل محسوب می‌شوند.
    در jdatetime: شنبه=0, یکشنبه=1, دوشنبه=2, سه‌شنبه=3, چهارشنبه=4, پنجشنبه=5, جمعه=6
    """
    if not isinstance(jalali_date, jdatetime.date):
        jalali_date = jdatetime.date.today()
    # جمعه
    if jalali_date.weekday() == 6:  # جمعه در jdatetime
        return False
    # تعطیلات رسمی
    gregorian = jalali_date.togregorian()
    return not Holiday.objects.filter(date=gregorian).exists()



def get_material_for_color(color_code, mapping=None):
    if not isinstance(mapping, dict):
        mapping = None
    name = mapping.get(color_code) if mapping else None
    if not name:
        name = get_color_material_map().get(str(color_code))
    if name:
        material, _ = Material.objects.get_or_create(name=name, thickness=16)
        return material
    return None


def parse_size_string(size_str):
    """Parse a size string like '50', '50x30' or '50x30x40' into a dict.

    A single number is treated as length only (legacy 1D format).
    Two numbers → {'length', 'width'} (2D legacy format).
    Three numbers → {'length', 'width', 'height'} (3D format).
    """
    if not size_str:
        return {}
    nums = re.findall(r'\d+', size_str)
    if len(nums) == 1:
        return {'length': int(nums[0])}
    if len(nums) >= 2:
        result = {'length': int(nums[0]), 'width': int(nums[1])}
        if len(nums) >= 3:
            result['height'] = int(nums[2])
        return result
    return {}


_RULE_TARGET_RE = re.compile(r'^\s*(length|width|height)\s*:\s*(.+)$')
# Match the first standalone axis name (not part of a *_diff variable).
_STANDALONE_AXIS_RE = re.compile(r'\b(length|width|height)(?![a-zA-Z_])')


def apply_size_adjustment(original_length, original_width, original_height, diff_dict, rule, errors=None):
    """Apply a size-adjustment rule to a part's dimensions.

    The rule is a simple arithmetic expression evaluated with `simpleeval`
    (or a safe AST fallback). Allowed names:
        length, width, height, length_diff, width_diff, height_diff

    Multi-axis rules are supported. A rule chunk prefixed with
    ``length:``, ``width:`` or ``height:`` explicitly targets that axis.
    Without a prefix the target is inferred from the first standalone axis
    name appearing in the expression (e.g. ``width + width_diff`` targets
    ``width``), defaulting to ``length`` when no axis name is found.

    Multiple chunks may be separated by ``;`` or newlines, e.g.::

        length + length_diff ; width + width_diff

    Each chunk is evaluated against the *original* dimensions and the
    provided diff dict; later chunks see the results of earlier ones.
    """
    dims = {
        'length': float(original_length or 0),
        'width': float(original_width or 0),
        'height': float(original_height or 0),
    }
    if not rule or not diff_dict:
        return dims['length'], dims['width'], dims['height']

    names = dict(dims)
    for axis in ('length', 'width', 'height'):
        names[f'{axis}_diff'] = float(diff_dict.get(f'{axis}_diff', 0))

    for chunk in re.split(r'[;\n]', rule):
        chunk = chunk.strip()
        if not chunk:
            continue
        m = _RULE_TARGET_RE.match(chunk)
        if m:
            target, expr = m.group(1), m.group(2)
        else:
            expr = chunk
            # Infer the target axis from the first standalone axis name in
            # the expression so ``width + width_diff`` targets width, not
            # length. ``length_diff`` is skipped because it is followed by
            # ``_`` which fails the negative lookahead.
            axis_match = _STANDALONE_AXIS_RE.search(expr)
            target = axis_match.group(1) if axis_match else 'length'
        try:
            dims[target] = float(_safe_eval(expr, names))
        except Exception as e:
            logger.error(f"خطا در قانون اندازه '{chunk}': {e}")
            if errors is not None:
                errors.append(f"«{chunk}»: {e}")
    return dims['length'], dims['width'], dims['height']


def update_barcode_size(original_barcode, new_length, new_width, order_item_id=None):
    if not original_barcode:
        return original_barcode

    def format_dimension(value):
        value = Decimal(str(value)).quantize(Decimal('0.1'))
        if value == value.to_integral_value():
            return format(value, 'f').split('.')[0]
        return format(value, 'f')

    new_size = f"{format_dimension(new_length)}x{format_dimension(new_width)}"
    # فقط آخرین قطعهٔ بعد از نقطه (بخش اندازه) جایگزین می‌شود؛ وگرنه رجکس قدیمی
    # ارقامِ کد محصول را هم می‌بلعید: k.33.1900x460 → k.{size} به‌جای k.33.{size}
    size_re = re.compile(r'^\d+(?:\.\d+)?x\d+(?:\.\d+)?$')
    segments = original_barcode.split('.')
    if segments and size_re.match(segments[-1]):
        segments[-1] = new_size
        barcode = '.'.join(segments)
    else:
        barcode = f"{original_barcode}.{new_size}"
    if order_item_id:
        barcode = f"{barcode}.item{order_item_id}"
    return barcode


def build_part_barcode(product_code, length, width):
    """بارکد خودکار قطعه با الگوی «کد محصول.طولxعرض» (مثل k.33.1920x470).

    بدون کد محصول فقط «طولxعرض» می‌سازد؛ ابعاد ناقص → رشتهٔ خالی.
    قالب ابعاد هم‌خوان با update_barcode_size و bom-editor.js است.
    """
    def format_dimension(value):
        try:
            value = Decimal(str(value)).quantize(Decimal('0.1'))
        except Exception:
            return ''
        if value == value.to_integral_value():
            return format(value, 'f').split('.')[0]
        return format(value, 'f')

    xs, ys = format_dimension(length), format_dimension(width)
    if not xs or not ys:
        return ''
    size = f'{xs}x{ys}'
    code = (product_code or '').strip()
    return f'{code}.{size}' if code else size


def fill_missing_barcodes(product):
    """خودترمیمی: قطعات BOM محصول که بارکد ندارند، هنگام ذخیرهٔ محصول بارکد می‌گیرند."""
    code = (getattr(product, 'code', '') or '').strip()
    if not code:
        return 0
    filled = 0
    for bom in product.bom.select_related('part'):
        part = bom.part
        if part and not (part.f3 or '').strip() and part.length is not None and part.width is not None:
            barcode = build_part_barcode(code, part.length, part.width)
            if barcode:
                part.f3 = barcode
                part.save(update_fields=['f3'])
                filled += 1
    return filled


def _parse_default_colors(product):
    default = product.default_colors or {}
    if isinstance(default, str):
        try:
            default = json.loads(default) or {}
        except (json.JSONDecodeError, TypeError):
            default = {}
    return default


def get_unique_color_codes_for_item(item):
    codes = set()
    for c in item.ordercolor.all():
        if c.code and c.code != 'nan':
            codes.add(str(c.code))
    if not codes:
        for code in _parse_default_colors(item.product).values():
            if code and code != 'nan':
                codes.add(str(code))
    return list(codes)


def get_item_color_assignments(item):
    assignments = []
    seen = set()
    order_colors = item.ordercolor.all()
    if order_colors.exists():
        for c in order_colors:
            if c.code and c.code != 'nan':
                key = (c.part, str(c.code))
                if key not in seen:
                    seen.add(key)
                    assignments.append(key)
    else:
        for part, code in _parse_default_colors(item.product).items():
            if code and code != 'nan':
                key = (part, str(code))
                if key not in seen:
                    seen.add(key)
                    assignments.append(key)
    return assignments


def get_painting_process_for_color(color_code):
    if not color_code:
        return None
    cache = _get_process_cache()
    return cache.get(str(color_code).strip())


def parse_jalali_date(date_str):
    if not date_str:
        return jdatetime.date.today()
    try:
        y, m, d = map(int, date_str.split('-'))
        return jdatetime.date(y, m, d)
    except (ValueError, TypeError) as e:
        raise ValueError(f"تاریخ نامعتبر: {date_str}") from e


# ===================================================================
#   استثناهای داخلی برای کنترل جریان زمان‌بندی زنجیره‌ای (cascade)
# ===================================================================
class _CascadeCannotFit(Exception):
    """وقتی درج/جابه‌جایی یک تسک در محدودهٔ روز کاری کارگر جا نمی‌شود."""
    def __init__(self, task, worker_id):
        self.task = task
        self.worker_id = worker_id


class _CascadeTooComplex(Exception):
    """وقتی تعداد جابه‌جایی‌های زنجیره‌ای از سقف ایمنی عبور می‌کند."""
    pass


class _CascadeCrossDayConflict(Exception):
    """وقتی جابه‌جایی باعث نامعتبر شدن مرحله‌ای در روز دیگر می‌شود (خارج از دامنهٔ cascade تک‌روزه)."""
    def __init__(self, task):
        self.task = task


MAX_CASCADE_STEPS = 100


# ===================================================================
#   کمکی‌های زنجیرهٔ مراحل یک قطعه (order_item + color_part)
# ===================================================================
def _get_item_ready_time(order_item_id, color_part, step_order, exclude_task_id=None):
    """
    زمانی که این قطعه/رنگ برای اجرای این مرحله آماده است،
    بر اساس پایان آخرین مرحلهٔ قبلیِ زمان‌بندی‌شده (روی هر کارگری) + زمان خشک‌شدن آن.
    """
    prev_task = ProductionTask.objects.filter(
        order_item_id=order_item_id,
        color_part=color_part,
        station_name='paint',
        step_order__lt=step_order,
        scheduled_end__isnull=False,
    ).exclude(pk=exclude_task_id).order_by('-step_order', '-scheduled_end').first()

    if prev_task:
        drying = prev_task.painting_stage.drying_time_minutes if prev_task.painting_stage else 0
        return prev_task.scheduled_end + timedelta(minutes=drying)
    return None


def _get_item_next_task(order_item_id, color_part, step_order, exclude_task_id=None):
    """نزدیک‌ترین مرحلهٔ بعدیِ زمان‌بندی‌شدهٔ همین قطعه/رنگ (برای بررسی وابستگی رو به جلو)."""
    return ProductionTask.objects.filter(
        order_item_id=order_item_id,
        color_part=color_part,
        station_name='paint',
        step_order__gt=step_order,
        scheduled_start__isnull=False,
    ).exclude(pk=exclude_task_id).select_related('painting_stage', 'order_item').order_by('step_order').first()


# ===================================================================
#   درج + جابه‌جایی دومینویی در برنامهٔ یک روز از یک کارگر
# ===================================================================
def _insert_and_cascade_worker_day(timeline, bounds, new_start, new_end, new_task_marker):
    """
    یک تسک جدید را در timeline درج می‌کند و تسک‌های بعدی را در صورت تداخل به جلو هل می‌دهد.
    وقفهٔ ناهار (bounds['break_start']..bounds['break_end']) کاملاً ثابت است: هیچ تسکی
    نمی‌تواند رویش بیفتد و خودش هرگز جابه‌جا نمی‌شود.
    """
    lunch_start, lunch_end = bounds['break_start'], bounds['break_end']

    # ناهار را از لیست قابل‌شیفت جدا می‌کنیم؛ خودش را جداگانه و بدون تغییر مدیریت می‌کنیم
    items = [list(row) for row in timeline if row[2] is not None]
    items.append([new_start, new_end, new_task_marker])
    items.sort(key=lambda r: r[0])

    pushed = []
    prev_end = bounds['start']

    for row in items:
        s, e, t = row
        old_s, old_e = s, e

        if s < prev_end:
            shift = prev_end - s
            s, e = s + shift, e + shift

        if s < lunch_end and e > lunch_start:
            shift = lunch_end - s
            s, e = s + shift, e + shift

        row[0], row[1] = s, e

        if (s, e) != (old_s, old_e) and t is not new_task_marker:
            pushed.append(t)

        if e > bounds['end']:
            raise _CascadeCannotFit(t if t is not new_task_marker else new_task_marker, None)

        prev_end = e

    # ردیف ثابت ناهار را دوباره اضافه می‌کنیم (بقیهٔ کد انتظار وجودش را دارد)
    items.append([lunch_start, lunch_end, None])
    items.sort(key=lambda r: r[0])

    return items, pushed


def _maybe_enqueue_successor(t, new_end, ref_date, changes, task_objects, queue):
    if not (t.order_item_id and t.color_part):
        return

    drying = t.painting_stage.drying_time_minutes if t.painting_stage else 0
    required_ready = new_end + timedelta(minutes=drying)

    succ = _get_item_next_task(t.order_item_id, t.color_part, t.step_order, exclude_task_id=t.pk)
    if not succ:
        return

    for i, (q_task, q_wid, q_min) in enumerate(queue):
        if q_task.pk == succ.pk:
            if q_min is None or required_ready > q_min:
                queue[i] = (q_task, q_wid, required_ready)
            return

    if succ.pk in changes:
        succ_wid, succ_start, _ = changes[succ.pk]
    else:
        succ_wid, succ_start = succ.assigned_worker_id, succ.scheduled_start

    if succ_start is not None and succ_start >= required_ready:
        return

    if succ_start is not None and timezone.localtime(succ_start).date() != ref_date:
        raise _CascadeCrossDayConflict(succ)

    task_objects.setdefault(succ.pk, succ)
    queue.append((succ, succ_wid, required_ready))


def _run_cascade_schedule(gregorian_date, initial_entries, exclude_task_ids=None, allow_overtime=False):
    """
    موتور مشترک درج + جابه‌جایی دومینویی برای یک روز مشخص (تقویم میلادی).

    initial_entries: لیستی از (task, worker_id, min_start) که باید (دوباره) در
                     برنامهٔ آن روز درج شوند.
    exclude_task_ids: شناسهٔ تسک‌هایی که نباید از حالت فعلیِ دیتابیس در timeline
                      بارگذاری شوند، چون خودشان در حال درج/جابه‌جایی مجددند.
    allow_overtime: آیا در صورت نیاز زمانبندی خارج از ساعت کاری رسمی مجاز است؟

    خروجی: (changes, task_objects)
        changes: dict از task_id -> (worker_id, start, end)
        task_objects: dict از task_id -> شیء ProductionTask (برای اعمال نهایی توسط فراخواننده)

    این تابع باید داخل transaction.atomic() فراخوانی شود؛ خودش قفل لازم روی
    تسک‌های همان روز می‌گیرد.
    """
    exclude_task_ids = set(exclude_task_ids or [])
    initial_ids = {t.pk for t, _, _ in initial_entries} | exclude_task_ids

    day_tasks = list(
        ProductionTask.objects.select_for_update().filter(
            station_name='paint',
            scheduled_start__date=gregorian_date,
            scheduled_start__isnull=False,
        ).exclude(pk__in=initial_ids).select_related('painting_stage', 'order_item')
    )

    task_objects = {t.pk: t for t, _, _ in initial_entries}
    for t in day_tasks:
        task_objects[t.pk] = t

    timelines = defaultdict(list)
    bounds_cache = {}

    def get_bounds(wid):
        if wid not in bounds_cache:
            bounds_cache[wid] = _worker_day_bounds(gregorian_date, worker_id=wid, allow_overtime=allow_overtime)
        return bounds_cache[wid]

    for t in day_tasks:
        wid = t.assigned_worker_id
        if wid is None:
            continue
        timelines[wid].append([t.scheduled_start, t.scheduled_end, t])

    changes = {}
    queue = deque(initial_entries)

    steps = 0
    while queue:
        steps += 1
        if steps > MAX_CASCADE_STEPS:
            raise _CascadeTooComplex()

        cur_task, wid, min_start = queue.popleft()
        bounds = get_bounds(wid)

        for tl in timelines.values():
            tl[:] = [row for row in tl if not (row[2] is not None and row[2].pk == cur_task.pk)]

        if not any(row[2] is None for row in timelines[wid]):
            timelines[wid].append([bounds['break_start'], bounds['break_end'], None])

        duration = cur_task.painting_stage.duration_minutes if cur_task.painting_stage else (cur_task.custom_duration_minutes or DEFAULT_TASK_DURATION_MINUTES)

        start_candidate = bounds['start']
        if min_start and min_start > start_candidate:
            start_candidate = min_start
        end_candidate = start_candidate + timedelta(minutes=duration)

        new_items, pushed = _insert_and_cascade_worker_day(
            timelines[wid], bounds, start_candidate, end_candidate, cur_task
        )
        timelines[wid] = new_items

        final_row = next(r for r in new_items if r[2] is cur_task)
        final_start, final_end = final_row[0], final_row[1]
        changes[cur_task.pk] = (wid, final_start, final_end)

        _maybe_enqueue_successor(
            cur_task, final_end, gregorian_date, changes, task_objects, queue
        )

        for pt in pushed:
            row = next(r for r in new_items if r[2] is pt)
            changes[pt.pk] = (wid, row[0], row[1])
            _maybe_enqueue_successor(
                pt, row[1], gregorian_date, changes, task_objects, queue
            )

    return changes, task_objects


# ===================================================================
#   توابع مربوط به کوئری‌های آماده نقاشی
# ===================================================================
def get_painting_ready_items_queryset(search=None, process_id=None):
    has_mon = ProductionLog.objects.filter(order_item=OuterRef('pk'), stage='mon')
    has_paint = ProductionLog.objects.filter(order_item=OuterRef('pk'), stage='paint')
    has_pack = ProductionLog.objects.filter(order_item=OuterRef('pk'), stage='packaging')
    has_unfinished = ProductionTask.objects.filter(
        order_item=OuterRef('pk'), station_name='paint', status__in=['pending', 'waiting']
    )
    has_any = ProductionTask.objects.filter(order_item=OuterRef('pk'), station_name='paint')

    qs = OrderItem.objects.annotate(
        has_mon=Exists(has_mon),
        has_paint=Exists(has_paint),
        has_pack=Exists(has_pack),
        has_unfinished=Exists(has_unfinished),
        has_any=Exists(has_any),
    ).filter(
        has_mon=True,
        has_paint=False,
        has_pack=False,
    ).filter(
        Q(has_unfinished=True) | Q(has_any=False)
    ).distinct().select_related('order', 'product', 'order__customer')

    if search:
        qs = qs.filter(
            Q(order__id__icontains=search) |
            Q(product__name__icontains=search) |
            Q(order__customer__name__icontains=search) |
            Q(order__number__icontains=search) |
            Q(order__user__username__icontains=search) |
            Q(order__user__first_name__icontains=search) |
            Q(order__user__last_name__icontains=search)
        )

    if process_id:
        qs = qs.filter(
            Q(paint_tasks__painting_stage__process_id=process_id) |
            Q(has_any=False)
        ).distinct()
    return qs


def get_unscheduled_ready_items(search=None, process_id=None):
    ready = get_painting_ready_items_queryset(search, process_id)
    has_scheduled = ProductionTask.objects.filter(
        order_item=OuterRef('pk'),
        station_name='paint',
        scheduled_start__isnull=False
    )
    return ready.annotate(_has_scheduled=Exists(has_scheduled)).filter(_has_scheduled=False)


def get_item_paint_preview(item):
    assignments = get_item_color_assignments(item)
    result = {
        'item_id': item.id,
        'color_codes': [f"{p}:{c}" for p, c in assignments],
        'processes': [],
        'unmatched_codes': [],
        'already_has_tasks': item.paint_tasks.filter(station_name='paint').exists(),
        'total_minutes': 0,
        'ok': True,
        'reason': None,
    }
    if not assignments:
        result['ok'] = False
        result['reason'] = 'no_color'
        return result

    for part_name, code in assignments:
        process = get_painting_process_for_color(code)
        if not process:
            result['unmatched_codes'].append(f"{part_name}:{code}")
            continue
        stages = process.stages.all()
        total = sum(s.duration_minutes for s in stages)
        result['processes'].append({
            'part': part_name,
            'color_code': code,
            'process_name': process.name,
            'stage_count': stages.count(),
            'total_minutes': total,
        })
        result['total_minutes'] += total

    if not result['processes']:
        result['ok'] = False
        result['reason'] = 'no_process_match'
    return result


def painting_nav_context():
    return {
        'today': jdatetime.date.today().strftime('%Y/%m/%d'),
        'unscheduled_ready_count': get_unscheduled_ready_items().count(),
    }


# ===================================================================
#   موتور زمان‌بندی نقاشی (Scheduler)
# ===================================================================

def _worker_day_bounds(gregorian_date, worker_id=None, profile=None, allow_overtime=False):
    """مرزهای یک روز کاری (۸:۰۰ تا ۱۶:۳۰ با استراحت ۱۲:۳۰–۱۳:۳۰)"""
    start_time = time(8, 0)
    end_time = time(16, 30)
    break_start_time = time(12, 30)
    break_end_time = time(13, 30)

    if profile is None and worker_id is not None:
        try:
            profile = WorkerProfile.objects.filter(user_id=worker_id).first()
        except Exception:
            logger.warning(f"خطا در خواندن پروفایل کارگر {worker_id}، استفاده از پیش‌فرض", exc_info=True)
            profile = None

    if profile:
        if profile.work_start:
            start_time = profile.work_start
        if profile.work_end and not allow_overtime:
            end_time = profile.work_end
        if profile.break_start:
            break_start_time = profile.break_start
        if profile.break_end:
            break_end_time = profile.break_end

    if allow_overtime:
        end_time = time(23, 59)

    return {
        'start': timezone.make_aware(datetime.combine(gregorian_date, start_time)),
        'end': timezone.make_aware(datetime.combine(gregorian_date, end_time)),
        'break_start': timezone.make_aware(datetime.combine(gregorian_date, break_start_time)),
        'break_end': timezone.make_aware(datetime.combine(gregorian_date, break_end_time)),
    }


# ===================================================================
#   قوانین تخصیص کارگر (PaintingAssignmentRule)
# ===================================================================

def _task_matches_rule(task, rule):
    """
    بررسی می‌کند که آیا یک تسک (ProductionTask) با قانون داده‌شده مطابقت دارد.
    """
    is_custom_task = not task.painting_stage and not task.order_item
    if is_custom_task:
        return False

    if rule.painting_stage is not None:
        if task.painting_stage_id != rule.painting_stage_id:
            return False

    if rule.process is not None:
        if not task.painting_stage or task.painting_stage.process_id != rule.process_id:
            return False

    if rule.color_codes:
        if not task.order_item or not task.color_part:
            return False

        rule_color_codes = rule.color_codes
        if isinstance(rule_color_codes, str):
            try:
                rule_color_codes = json.loads(rule_color_codes)
            except Exception:
                rule_color_codes = [rule_color_codes]
        if not isinstance(rule_color_codes, list):
            rule_color_codes = []

        if not rule_color_codes:
            return True

        item = task.order_item
        color_code = None

        try:
            color_obj = item.ordercolor.filter(
                part=task.color_part
            ).first()
            if color_obj and color_obj.code and color_obj.code != 'nan':
                color_code = str(color_obj.code)
        except Exception:
            pass

        if color_code is None:
            code = _parse_default_colors(item.product).get(task.color_part)
            if code and code != 'nan':
                color_code = str(code)

        if color_code is None or str(color_code) not in [str(c) for c in rule_color_codes]:
            return False

    return True


class PaintingScheduler:
    def __init__(self, task_ids, target_date, initial_item_cursors=None, assignment_rules=None):
        self.task_ids = list(task_ids) if task_ids else []
        self.target_date = target_date if isinstance(target_date, jdatetime.date) else jdatetime.date.today()
        self.tasks = []
        self.workers = []
        self.worker_schedule = {}
        self.worker_load = {}
        self._loaded = False
        self._all_day_tasks = []
        self.initial_item_cursors = initial_item_cursors or {}

        # تاریخچهٔ کارگر-به-ازای-سفارش
        self._order_worker_history = defaultdict(set)

        # کش استثناهای محصولات (کارگرهای ممنوع)
        self._exclusion_map = {}

        # کش آیتم‌های ممنوعه برای هر کارگر
        self._excluded_items_map = {}

        # قوانین تخصیص کارگر (PaintingAssignmentRule)
        self.assignment_rules = assignment_rules or []

        # ردیابی کارگران تخصیص‌یافته به هر آیتم
        self._item_workers = defaultdict(set)

    def _load(self):
        try:
            logger.debug(f"_load شروع شد برای {self.target_date}")
            gregorian = self.target_date.togregorian()

            self._all_day_tasks = list(
                ProductionTask.objects.filter(
                    station_name='paint',
                    scheduled_start__date=gregorian,
                    scheduled_start__isnull=False,
                )
            )
            logger.debug(f"{len(self._all_day_tasks)} تسک موجود در این روز پیدا شد.")

            if self.task_ids:
                self.tasks = list(
                    ProductionTask.objects.filter(
                        id__in=self.task_ids,
                        station_name='paint',
                        status__in=['pending', 'waiting'],
                        scheduled_start__isnull=True,
                    ).select_related('painting_stage', 'order_item')
                    .order_by('order_item_id', 'step_order')
                )
            else:
                self.tasks = []
            logger.debug(f"{len(self.tasks)} تسک جدید برای زمان‌بندی بارگذاری شد.")

            workers_data = _get_worker_cache()
            if not isinstance(workers_data, list):
                logger.error(f"_get_worker_cache لیست برنگرداند: {type(workers_data)}")
                workers_data = []
            self.workers = [w for w in workers_data if isinstance(w, dict) and 'user_id' in w]
            logger.debug(f"{len(self.workers)} کارگر بارگذاری شدند.")

            self.worker_schedule = {}
            self.worker_load = {}
            for w in self.workers:
                wid = w.get('user_id')
                if wid is not None:
                    self.worker_schedule[wid] = []
                    self.worker_load[wid] = 0

            # محاسبه مرزهای per-worker (با ساعات کاری اختصاصی هر کارگر)
            self._worker_bounds = {}
            worker_ids = [w['user_id'] for w in self.workers if w.get('user_id')]
            profiles_by_id = {}
            if worker_ids:
                profiles = list(
                    WorkerProfile.objects.filter(user_id__in=worker_ids)
                    .prefetch_related('excluded_products', 'excluded_items')
                )
                profiles_by_id = {p.user_id: p for p in profiles}
                for profile in profiles:
                    excluded_ids = set(profile.excluded_products.values_list('id', flat=True))
                    self._exclusion_map[profile.user_id] = excluded_ids
                    self._excluded_items_map[profile.user_id] = set(
                        profile.excluded_items.values_list('id', flat=True)
                    )
            for wid in worker_ids:
                self._worker_bounds[wid] = _worker_day_bounds(
                    gregorian, worker_id=wid, profile=profiles_by_id.get(wid)
                )

            # افزودن بلوک ناهار (per-worker)
            for wid in self.worker_schedule:
                b = self._worker_bounds.get(wid)
                if b:
                    self.worker_schedule[wid].append(
                        (b['break_start'], b['break_end'], None)
                    )

            # پر کردن برنامه از تسک‌های موجود
            for task in self._all_day_tasks:
                wid = task.assigned_worker_id
                if wid in self.worker_schedule:
                    self.worker_schedule[wid].append((task.scheduled_start, task.scheduled_end, task))
                    duration = int((task.scheduled_end - task.scheduled_start).total_seconds() / 60)
                    self.worker_load[wid] = self.worker_load.get(wid, 0) + duration

            for wid in self.worker_schedule:
                self.worker_schedule[wid].sort(key=lambda x: x[0])

            # تاریخچهٔ کارگر-به-ازای-سفارش
            order_ids = {t.order_id for t in self.tasks if t.order_id is not None}
            if order_ids:
                history_qs = (
                    ProductionTask.objects
                    .filter(
                        order_id__in=order_ids,
                        station_name='paint',
                        assigned_worker__isnull=False,
                    )
                    .values_list('order_id', 'assigned_worker_id')
                    .distinct()
                )
                for order_id, worker_id in history_qs:
                    self._order_worker_history[order_id].add(worker_id)

            # NEW: پر کردن _item_workers از تسک‌های موجود در دیتابیس
            # فقط برای آیتم‌های مربوط به بچ فعلی
            item_ids_in_batch = {t.order_item_id for t in self.tasks if t.order_item_id}
            if item_ids_in_batch:
                existing_item_workers = (
                    ProductionTask.objects
                    .filter(
                        order_item_id__in=item_ids_in_batch,
                        station_name='paint',
                        assigned_worker__isnull=False,
                    )
                    .values_list('order_item_id', 'color_part', 'assigned_worker_id')
                )
                for item_id, color_part, wid in existing_item_workers:
                    if item_id and wid:
                        key = (item_id, color_part or '')
                        self._item_workers[key].add(wid)

            self._loaded = True
            logger.info(f"بارگذاری کامل شد: {len(self.tasks)} تسک جدید، {len(self._all_day_tasks)} تسک موجود")

        except Exception as e:
            logger.exception("خطا در _load")
            raise

    def _is_task_excluded_for_worker(self, worker_id, product_id, order_item_id):
        """بررسی ممنوعیت کارگر برای محصول یا آیتم خاص"""
        if product_id and product_id in self._exclusion_map.get(worker_id, set()):
            return True
        if order_item_id and order_item_id in self._excluded_items_map.get(worker_id, set()):
            return True
        return False

    def _find_gap(self, worker_id, duration, bounds, item_ready=None, prefer_early=False):
        if worker_id not in self.worker_schedule:
            return None

        intervals = sorted(self.worker_schedule[worker_id], key=lambda x: x[0])
        candidate = bounds['start']
        if item_ready and item_ready > candidate:
            candidate = item_ready

        best_start = None
        best_gap = timedelta.max

        for start, end, _ in intervals:
            if end <= candidate:
                continue
            if start > candidate:
                gap = start - candidate
                if gap >= timedelta(minutes=duration):
                    if prefer_early:
                        return candidate
                    if gap < best_gap:
                        best_gap = gap
                        best_start = candidate
                    if gap == timedelta(minutes=duration):
                        return candidate
            if end > candidate:
                candidate = end

        if bounds['end'] - candidate >= timedelta(minutes=duration):
            if prefer_early or best_start is None:
                return candidate
            if bounds['end'] - candidate < best_gap:
                best_start = candidate
            return best_start

        return best_start

    def _get_gap_size(self, worker_id, start, bounds):
        if worker_id not in self.worker_schedule:
            return None
        intervals = sorted(self.worker_schedule[worker_id], key=lambda x: x[0])
        for s, e, _ in intervals:
            if s > start:
                return int((s - start).total_seconds() / 60)
        return int((bounds['end'] - start).total_seconds() / 60)

    def _get_worker_load(self, worker_id):
        if worker_id not in self.worker_load:
            total = 0
            for start, end, task in self.worker_schedule.get(worker_id, []):
                if task is not None and start and end:
                    total += int((end - start).total_seconds() / 60)
            self.worker_load[worker_id] = total
        return self.worker_load.get(worker_id, 0)

    def _worker_rule_info(self, task):
        """
        برای یک تسک مشخص، وضعیت قوانین هر کارگر را برمی‌گرداند:
          - excluded: آیا قانون منع‌کننده‌ای برای این تسک وجود دارد؟
          - has_exclusive: آیا کارگر قانون محدودکننده‌ای دارد؟
          - matches_exclusive: آیا تسک با حداقل یک قانون محدودکننده‌ی این کارگر مطابقت دارد؟
        """
        is_custom_task = not task.painting_stage and not task.order_item
        info = {}
        for w in self.workers:
            wid = w.get('user_id')
            if wid is not None:
                info[wid] = {
                    'excluded': False,
                    'has_exclusive': False,
                    'matches_exclusive': False,
                }

        if is_custom_task:
            return info

        for rule in self.assignment_rules:
            if not rule.is_active:
                continue
            wid = rule.worker.user_id
            if wid not in info:
                continue

            task_matches = _task_matches_rule(task, rule)

            if rule.rule_type == 'exclusion' and task_matches:
                info[wid]['excluded'] = True

            if rule.rule_type == 'exclusive':
                info[wid]['has_exclusive'] = True
                if task_matches:
                    info[wid]['matches_exclusive'] = True

        return info

    def _select_worker(self, task, item_ready):
        try:
            is_custom_task = not task.painting_stage and not task.order_item
            skill = task.painting_stage.required_skill if task.painting_stage else None
            duration = task.painting_stage.duration_minutes if task.painting_stage else (task.custom_duration_minutes or DEFAULT_TASK_DURATION_MINUTES)
            is_short_task = duration <= 30

            product = task.order_item.product if task.order_item and task.order_item.product else None
            product_id = product.id if product else None

            item_id = task.order_item_id
            color_part = task.color_part or ''
            item_key = ('custom', task.id) if is_custom_task else (item_id, color_part)
            item_allowed_workers = None
            if item_id and len(self._item_workers.get(item_key, set())) >= 2:
                item_allowed_workers = self._item_workers.get(item_key, set())

            rule_info = self._worker_rule_info(task)

            candidates = []

            # تمرین اول: با قید کارگران چسبنده (item_allowed_workers)
            for w in self.workers:
                wid = w.get('user_id')
                if wid is None:
                    continue

                if rule_info[wid]['excluded']:
                    continue
                if rule_info[wid]['has_exclusive'] and not rule_info[wid]['matches_exclusive']:
                    continue

                if skill not in (w.get('skills') or []):
                    continue

                if item_allowed_workers is not None and wid not in item_allowed_workers:
                    if not rule_info[wid]['matches_exclusive']:
                        continue

                if self._is_task_excluded_for_worker(wid, product_id, task.order_item_id):
                    continue

                bounds = self._worker_bounds.get(wid)
                if bounds is None:
                    continue

                slot = self._find_gap(wid, duration, bounds, item_ready, prefer_early=is_short_task)
                if slot is None:
                    continue

                load = self._get_worker_load(wid)
                skill_priority = 0
                if skill and isinstance(w.get('skill_priority'), dict):
                    try:
                        skill_priority = int(w['skill_priority'].get(skill, 0))
                    except (TypeError, ValueError):
                        skill_priority = 0
                score = (slot - bounds['start']).total_seconds() / 60 + load * 50 - skill_priority * 50

                existing_worker_ids = self._order_worker_history.get(task.order_id, set())
                if wid in existing_worker_ids:
                    score -= 200

                for rule in self.assignment_rules:
                    if rule.is_active and rule.worker.user_id == wid and _task_matches_rule(task, rule):
                        if rule.rule_type in ('priority', 'exclusive'):
                            score -= rule.priority * 10
                            break

                if is_short_task:
                    gap_size = self._get_gap_size(wid, slot, bounds)
                    if gap_size and gap_size <= duration * 2:
                        score -= 40

                candidates.append((score, wid, slot))

            # اگر هیچ کاندیدی پیدا نشد و قید item_allowed_workers فعال بوده،
            # تمرین دوم بدون این قید (fallback) تا تسک گیر نکند
            if not candidates and item_allowed_workers is not None:
                logger.warning(
                    f"تسک {task.id} با قید کارگر چسبنده ({len(item_allowed_workers)} کارگر) "
                    f"هیچ کارگر مناسبی پیدا نکرد. تلاش مجاز بدون قید..."
                )
                for w in self.workers:
                    wid = w.get('user_id')
                    if wid is None:
                        continue

                    if rule_info[wid]['excluded']:
                        continue
                    if rule_info[wid]['has_exclusive'] and not rule_info[wid]['matches_exclusive']:
                        continue

                    if skill not in (w.get('skills') or []):
                        continue

                    if self._is_task_excluded_for_worker(wid, product_id, task.order_item_id):
                        continue

                    bounds = self._worker_bounds.get(wid)
                    if bounds is None:
                        continue

                    slot = self._find_gap(wid, duration, bounds, item_ready, prefer_early=is_short_task)
                    if slot is None:
                        continue

                    load = self._get_worker_load(wid)
                    skill_priority = 0
                    if skill and isinstance(w.get('skill_priority'), dict):
                        try:
                            skill_priority = int(w['skill_priority'].get(skill, 0))
                        except (TypeError, ValueError):
                            skill_priority = 0
                    score = (slot - bounds['start']).total_seconds() / 60 + load * 50 - skill_priority * 50

                    existing_worker_ids = self._order_worker_history.get(task.order_id, set())
                    if wid in existing_worker_ids:
                        score -= 200

                    for rule in self.assignment_rules:
                        if rule.is_active and rule.worker.user_id == wid and _task_matches_rule(task, rule):
                            if rule.rule_type in ('priority', 'exclusive'):
                                score -= rule.priority * 10
                                break

                    if is_short_task:
                        gap_size = self._get_gap_size(wid, slot, bounds)
                        if gap_size and gap_size <= duration * 2:
                            score -= 40

                    candidates.append((score, wid, slot))

            if not candidates:
                return None, None

            candidates.sort(key=lambda x: x[0])
            selected_score, selected_wid, selected_slot = candidates[0]
            logger.debug(
                f"انتخاب کارگر برای تسک {task.id}: کارگر {selected_wid} با امتیاز {selected_score:.1f}، اسلات {selected_slot}"
            )
            return selected_wid, selected_slot

        except Exception as e:
            logger.exception("خطا در _select_worker")
            raise

    def _assign_task(self, task, worker_id, start):
        try:
            duration = task.painting_stage.duration_minutes if task.painting_stage else DEFAULT_TASK_DURATION_MINUTES
            drying = task.painting_stage.drying_time_minutes if task.painting_stage else 0
            end = start + timedelta(minutes=duration)

            if worker_id not in self.worker_schedule:
                self.worker_schedule[worker_id] = []
            self.worker_schedule[worker_id].append((start, end, task))
            self.worker_schedule[worker_id].sort(key=lambda x: x[0])
            if task is not None:
                self.worker_load[worker_id] = self.worker_load.get(worker_id, 0) + duration

            task._assigned_worker_id = worker_id
            task._scheduled_start = start
            task._scheduled_end = end

            if task.order_id is not None:
                self._order_worker_history[task.order_id].add(worker_id)

            # NEW: بروزرسانی _item_workers در حافظه
            if task.order_item_id:
                key = (task.order_item_id, task.color_part or '')
                self._item_workers[key].add(worker_id)

            return end + timedelta(minutes=drying)

        except Exception as e:
            logger.exception("خطا در _assign_task")
            raise

    def build(self):
        try:
            if not self._loaded:
                self._load()

            if not self.tasks or not self.workers:
                return 0

            self.tasks.sort(key=lambda t: (t.order_item_id, t.step_order))

            scheduled = 0
            item_cursors = dict(self.initial_item_cursors)
            blocked_chains = set()

            for task in self.tasks:
                cursor_key = (task.order_item_id, task.color_part)

                if cursor_key in blocked_chains:
                    continue

                item_ready = item_cursors.get(cursor_key)

                wid, start = self._select_worker(task, item_ready)
                if wid is None:
                    if cursor_key not in blocked_chains:
                        logger.warning(
                            f"مرحله {task.painting_stage.name if task.painting_stage else task.id} "
                            f"برای آیتم {task.order_item_id} (بخش رنگی: {task.color_part}) "
                            f"زمان‌بندی نشد؛ بقیه‌ی مراحل این زنجیره در این اجرا رد می‌شوند."
                        )
                    blocked_chains.add(cursor_key)
                    continue

                next_ready = self._assign_task(task, wid, start)
                item_cursors[cursor_key] = next_ready
                scheduled += 1

            self._remaining_item_cursors = item_cursors

            logger.info(f"{scheduled} تسک از {len(self.tasks)} زمان‌بندی شد.")
            return scheduled

        except Exception as e:
            logger.exception("خطا در build")
            raise

    def apply(self):
        try:
            tasks_to_update = [t for t in self.tasks if hasattr(t, '_assigned_worker_id')]
            if not tasks_to_update:
                return 0

            for task in tasks_to_update:
                task.assigned_worker_id = getattr(task, '_assigned_worker_id', None)
                task.scheduled_start = getattr(task, '_scheduled_start', None)
                task.scheduled_end = getattr(task, '_scheduled_end', None)

            ProductionTask.objects.bulk_update(
                tasks_to_update,
                ['assigned_worker_id', 'scheduled_start', 'scheduled_end']
            )

            logger.info(f"{len(tasks_to_update)} تسک در دیتابیس به‌روزرسانی شد.")
            return len(tasks_to_update)

        except Exception as e:
            logger.exception("خطا در apply")
            raise

    def schedule(self):
        try:
            logger.info(f"شروع schedule برای {self.target_date} با {len(self.task_ids)} تسک")
            self._load()
            count = self.build()
            self.apply()
            logger.info(f"زمان‌بندی کامل شد: {count} تسک")
            return count, getattr(self, '_remaining_item_cursors', {})
        except Exception as e:
            logger.exception("خطا در schedule")
            raise


# ===================================================================
#   توابع عمومی زمان‌بندی
# ===================================================================

def _get_initial_item_cursors(item_ids):
    cursors = {}

    parts = (
        ProductionTask.objects
        .filter(order_item_id__in=item_ids, station_name='paint')
        .values_list('order_item_id', 'color_part')
        .distinct()
    )

    for item_id, color_part in parts:
        last_task = ProductionTask.objects.filter(
            order_item_id=item_id,
            color_part=color_part,
            station_name='paint',
            scheduled_end__isnull=False,
        ).order_by('-scheduled_end').first()

        if last_task:
            drying = last_task.painting_stage.drying_time_minutes if last_task.painting_stage else 0
            cursors[(item_id, color_part)] = last_task.scheduled_end + timedelta(minutes=drying)
        else:
            cursors[(item_id, color_part)] = None

    return cursors


def _get_active_assignment_rules():
    """دریافت لیست قوانین تخصیص فعال برای استفاده در زمان‌بندی."""
    try:
        return list(
            PaintingAssignmentRule.objects.filter(is_active=True)
            .select_related('worker', 'worker__user', 'painting_stage', 'painting_stage__process', 'process')
        )
    except Exception as e:
        logger.error(f"خطا در بارگذاری قوانین تخصیص: {e}")
        return []


def schedule_paint_tasks_for_items(item_ids, target_date, initial_item_cursors=None):
    if not item_ids:
        return 0, {}
    task_ids = list(
        ProductionTask.objects.filter(
            order_item_id__in=item_ids,
            station_name='paint',
            status__in=['pending', 'waiting'],
            scheduled_start__isnull=True,
        ).values_list('id', flat=True)
    )
    if not task_ids:
        return 0, {}

    sched = PaintingScheduler(task_ids, target_date, initial_item_cursors, assignment_rules=_get_active_assignment_rules())
    if not isinstance(sched, PaintingScheduler):
        logger.error(f"خطا: sched از نوع {type(sched)} است، انتظار PaintingScheduler داشتیم.")
        raise TypeError(f"sched باید از نوع PaintingScheduler باشد، اما {type(sched)} دریافت شد.")

    return sched.schedule()


def schedule_paint_items_auto(item_ids, start_date=None, max_days=100, initial_item_cursors=None):
    from inventory.services import queue_sync_scope

    if not item_ids:
        return 0, None, {}
    if start_date is None:
        start_date = jdatetime.date.today()

    remaining = list(
        ProductionTask.objects.filter(
            order_item_id__in=item_ids,
            station_name='paint',
            status__in=['pending', 'waiting'],
            scheduled_start__isnull=True,
        ).values_list('id', flat=True)
    )

    if not remaining:
        return 0, None, {}

    if initial_item_cursors is None:
        initial_item_cursors = _get_initial_item_cursors(item_ids)

    total = 0
    cur_date = start_date
    safety = 0
    item_cursors = dict(initial_item_cursors)

    # Phase 3: جمع‌آوری نیازهای روزانه و یک Sync در پایان (به‌جای Sync برای هر روز)
    with queue_sync_scope():
        while remaining and safety < max_days:
            if not is_working_day(cur_date):
                cur_date += jdatetime.timedelta(days=1)
                safety += 1
                continue

            sched = PaintingScheduler(remaining, cur_date, item_cursors, assignment_rules=_get_active_assignment_rules())
            cnt, new_cursors = sched.schedule()
            total += cnt
            item_cursors.update(new_cursors)

            remaining = list(
                ProductionTask.objects.filter(
                    id__in=remaining,
                    station_name='paint',
                    status__in=['pending', 'waiting'],
                    scheduled_start__isnull=True,
                ).values_list('id', flat=True)
            )
            cur_date += jdatetime.timedelta(days=1)
            safety += 1

    if remaining:
        logger.warning(f"{len(remaining)} تسک پس از {max_days} روز همچنان زمان‌بندی نشده‌اند.")

    return total, cur_date - jdatetime.timedelta(days=1), item_cursors


def auto_assign_paint_tasks(target_date=None):
    from inventory.services import queue_sync_scope

    if target_date is None:
        target_date = jdatetime.date.today()

    if not is_working_day(target_date):
        return 0

    tasks_qs = ProductionTask.objects.filter(
        station_name='paint',
        assigned_worker__isnull=True,
        status__in=['pending', 'waiting'],
        order_item__isnull=False,
        painting_stage__isnull=False,
    )
    if target_date:
        gregorian = target_date.togregorian()
        tasks_qs = tasks_qs.filter(
            Q(scheduled_start__isnull=True) | Q(scheduled_start__date=gregorian)
        )

    task_ids = list(tasks_qs.values_list('id', flat=True))
    if not task_ids:
        return 0

    item_ids = list(tasks_qs.values_list('order_item_id', flat=True).distinct())
    initial_cursors = _get_initial_item_cursors(item_ids)

    sched = PaintingScheduler(task_ids, target_date, initial_cursors, assignment_rules=_get_active_assignment_rules())
    with queue_sync_scope():
        cnt, _ = sched.schedule()
    return cnt


def create_and_schedule_items_for_date(item_ids, target_date=None):
    from inventory.services import queue_sync_scope

    with queue_sync_scope():
        return _create_and_schedule_items_for_date(item_ids, target_date)


def _create_and_schedule_items_for_date(item_ids, target_date=None):
    try:
        if target_date is None:
            target_date = jdatetime.date.today()
            logger.info("target_date None بود، تاریخ امروز جایگزین شد.")

        if not isinstance(target_date, jdatetime.date):
            logger.error(f"target_date از نوع {type(target_date)} است. جایگزین با امروز.")
            target_date = jdatetime.date.today()

        # ایجاد تسک‌های جدید
        items = OrderItem.objects.filter(pk__in=item_ids).prefetch_related('ordercolor', 'paint_tasks')
        created_items = []
        skipped = []
        new_tasks = []

        for item in items:
            if item.paint_tasks.filter(station_name='paint').exists():
                continue
            assignments = get_item_color_assignments(item)
            if not assignments:
                skipped.append({'item_id': item.id, 'reason': 'no_color'})
                continue
            base_step = 0
            any_created = False
            for part_name, color_code in assignments:
                process = get_painting_process_for_color(color_code)
                if not process:
                    continue
                create_paint_tasks(
                    tasks_list=new_tasks,
                    order=item.order,
                    quantity=item.quantity,
                    process=process,
                    base_step=base_step,
                    order_item=item,
                    color_part=part_name,
                )
                base_step += process.stages.count()
                any_created = True
            if any_created:
                created_items.append(item.id)
            else:
                skipped.append({'item_id': item.id, 'reason': 'no_process_match'})

        if new_tasks:
            created_tasks = ProductionTask.objects.bulk_create(new_tasks)
            # خودکارسازی درخواست مواد از انبار بر اساس فرمول ساخت (BOM)
            # برای برنامه‌ریزی آیتم‌های نقاشی
            req_result = auto_create_material_issues(created_tasks, purpose='production')
            if req_result['created']:
                logger.info(
                    f"create_and_schedule_items_for_date: {req_result['created']} "
                    f"درخواست مواد از انبار برای تسک‌های نقاشی جدید ایجاد شد."
                )

        # زمان‌بندی همه تسک‌ها
        all_item_ids = list(
            ProductionTask.objects.filter(
                order_item_id__in=item_ids,
                station_name='paint',
                status__in=['pending', 'waiting'],
                scheduled_start__isnull=True,
            ).values_list('order_item_id', flat=True).distinct()
        )

        if not all_item_ids:
            return {
                'scheduled_count': 0,
                'scheduled_date': target_date,
                'created_items': created_items,
                'skipped': skipped
            }

        initial_cursors = _get_initial_item_cursors(all_item_ids)

        cnt, last_date, _ = schedule_paint_items_auto(
            all_item_ids, target_date, max_days=100, initial_item_cursors=initial_cursors
        )


        # Phase 3: sync DailyMaterialQueue for all affected dates
        scheduled_task_ids = list(
            ProductionTask.objects.filter(
                order_item_id__in=item_ids,
                station_name='paint',
                scheduled_start__isnull=False,
            ).values_list('id', flat=True)
        )
        _sync_queue_for_task_ids(scheduled_task_ids)
        return {
            'scheduled_count': cnt,
            'scheduled_date': target_date,
            'created_items': created_items,
            'skipped': skipped
        }

    except Exception as e:
        logger.exception("خطا در create_and_schedule_items_for_date")
        raise


def repaint_item_ids_for_date(item_ids, target_date):
    items = OrderItem.objects.filter(pk__in=item_ids)
    task_ids = []
    for item in items:
        task_ids.extend(
            ProductionTask.objects.filter(
                order_item=item,
                station_name='paint',
                scheduled_start__date=target_date.togregorian(),
            ).values_list('pk', flat=True)
        )
    if task_ids:
        done = ProductionTask.objects.filter(pk__in=task_ids, status='done').count()
        if done:
            raise ValueError(f'{done} تسک قبلاً انجام شده و نمی‌تواند بازنشانی شود.')
        ProductionTask.objects.filter(pk__in=task_ids).delete()
    return create_and_schedule_items_for_date(item_ids, target_date)


# ===================================================================
#   تابع اختصاصی برای درگ‌اند‌دراپ (تخصیص دستی کارگر به تسک)
# ===================================================================

def assign_task_to_worker(task_id, worker_id, target_date=None, allow_overtime=False):
    """
    تخصیص پویا/دستی یک تسک نقاشی به یک کارگر (درگ‌اند‌دراپ در کانبان).
    در صورت نیاز، تسک‌های دیگر (همان کارگر یا کارگران دیگر که به لحاظ زنجیرهٔ مراحل
    وابسته‌اند) به‌صورت خودکار جابه‌جا می‌شوند تا نه تداخل زمانی رخ دهد و نه ترتیب مراحل
    نقض شود. اگر این کار در محدودهٔ همان روز ممکن نباشد، عملیات کاملاً لغو (rollback)
    و خطای شفاف برگردانده می‌شود.
    """
    try:
        target_date_obj = None
        if target_date is not None:
            if isinstance(target_date, jdatetime.date):
                target_date_obj = target_date.togregorian()
            elif isinstance(target_date, str):
                try:
                    y, m, d = map(int, target_date.split('-'))
                    target_date_obj = jdatetime.date(y, m, d).togregorian()
                except (ValueError, TypeError):
                    target_date_obj = None

        worker_id = int(worker_id)

        # ۱. دریافت تسک
        task = ProductionTask.objects.select_related(
            'painting_stage', 'order_item', 'order_item__product'
        ).filter(pk=task_id, station_name='paint').first()

        if not task:
            return {'ok': False, 'error': 'تسک یافت نشد'}
        if task.status == 'done':
            return {'ok': False, 'error': 'این تسک قبلاً انجام شده است'}

        # تسک‌های دلخواه مرحله یا آیتم استاندارد ندارند و مستقیماً به کارگر انتخاب‌شده اختصاص می‌یابند.
        is_custom_task = not task.painting_stage and not task.order_item

        # ۲. کارگر مقصد
        workers = _get_worker_cache()
        worker_data = next((w for w in workers if w['user_id'] == worker_id), None)
        if not worker_data:
            return {'ok': False, 'error': 'کارگر یافت نشد یا غیرفعال است'}

        # ۳. مهارت
        required_skill = task.painting_stage.required_skill if task.painting_stage else None
        if required_skill and required_skill not in (worker_data.get('skills') or []):
            return {
                'ok': False,
                'error': f'کارگر مهارت "{required_skill}" را ندارد. مهارت‌های فعلی: {", ".join((worker_data.get("skills") or []))}'
            }

        # ۳-ب. قوانین تخصیص؛ کارت‌های دلخواه مستقیماً و بدون محدودیت مرحله/محصول اختصاص می‌یابند.
        if not is_custom_task:
            active_rules = _get_active_assignment_rules()
            for rule in active_rules:
                if rule.worker.user_id == worker_id and rule.rule_type == 'exclusion' and _task_matches_rule(task, rule):
                    return {'ok': False, 'error': 'این کارگر طبق قانون منع شده است.'}

            has_exclusive = any(
                r.is_active and r.worker.user_id == worker_id and r.rule_type == 'exclusive' for r in active_rules
            )
            if has_exclusive:
                matches_exclusive = any(
                    r.is_active and r.worker.user_id == worker_id and r.rule_type == 'exclusive' and _task_matches_rule(task, r)
                    for r in active_rules
                )
                if not matches_exclusive:
                    return {'ok': False, 'error': 'این کارگر فقط مجاز به تسک‌های مطابق قانونش است.'}

        # ۴. استثناهای محصول/آیتم
        worker_profile = WorkerProfile.objects.filter(user_id=worker_id).first()
        if task.order_item and task.order_item.product:
            if worker_profile and worker_profile.excluded_products.filter(id=task.order_item.product.id).exists():
                return {'ok': False, 'error': f'این کارگر برای محصول "{task.order_item.product.name}" ممنوع است'}
        if task.order_item_id and worker_profile and worker_profile.excluded_items.filter(id=task.order_item_id).exists():
            return {'ok': False, 'error': f'کارگر برای این آیتم (شماره {task.order_item_id}) ممنوع شده است.'}

        # ۵. تعیین روز مرجع
        if task.scheduled_start:
            ref_date = timezone.localtime(task.scheduled_start).date()
        elif target_date_obj:
            ref_date = target_date_obj
        else:
            ref_date = timezone.localdate()

        ref_jalali = jdatetime.date.fromgregorian(date=ref_date)
        if not is_working_day(ref_jalali):
            return {'ok': False, 'error': 'امروز تعطیل رسمی است'}

        # ۶. زنجیرهٔ درج + جابه‌جایی دومینویی (از موتور مشترک استفاده می‌شود)
        old_worker_id = task.assigned_worker_id
        item_ready = None
        if task.order_item_id and task.color_part:
            item_ready = _get_item_ready_time(
                task.order_item_id, task.color_part, task.step_order, exclude_task_id=task.pk
            )

        initial_entries = [(task, worker_id, item_ready)]
        exclude_ids = [task.pk]

        try:
            with transaction.atomic():
                changes, task_objects = _run_cascade_schedule(
                    ref_date,
                    initial_entries,
                    exclude_task_ids=exclude_ids,
                    allow_overtime=allow_overtime,
                )

                # Phase 3: تاریخ قبلیِ تسک‌های جابه‌جاشده، پیش از mutate کردن
                # شیء‌ها؛ تا صف روز قبلی هم اصلاح شود (انتقال بین دو روز
                # باید روی هر دو صف و به‌صورت اتمیک انجام شود).
                from inventory.services import _work_date
                affected_dates = set()
                try:
                    affected_dates = {
                        _work_date(v)
                        for v in ProductionTask.objects.filter(
                            pk__in=list(changes.keys())
                        ).values_list('scheduled_start', flat=True)
                        if v is not None
                    }
                except Exception:
                    logger.exception('assign_task_to_worker: failed to read previous dates')

                to_update = []
                for pk, (wid, s, e) in changes.items():
                    t = task_objects[pk]
                    t.assigned_worker_id = wid
                    t.scheduled_start = s
                    t.scheduled_end = e
                    to_update.append(t)

                ProductionTask.objects.bulk_update(
                    to_update, ['assigned_worker_id', 'scheduled_start', 'scheduled_end']
                )

                if old_worker_id and old_worker_id != worker_id:
                    source_tasks_count = reschedule_worker_tasks_on_date(
                        old_worker_id,
                        jdatetime.date.fromgregorian(date=ref_date),
                        allow_overtime=allow_overtime,
                    )
                    try:
                        old_worker_obj = User.objects.filter(pk=old_worker_id).first()
                        worker_obj = User.objects.filter(pk=worker_id).first()
                        log_production_event(
                            task=task,
                            event_type='reassigned',
                            user=None,
                            old_worker=old_worker_obj,
                            new_worker=worker_obj,
                        )
                    except Exception:
                        logger.exception("خطا در ثبت رویداد reassigned")
                else:
                    source_tasks_count = 0

                dest_tasks_count = reschedule_worker_tasks_on_date(
                    worker_id,
                    jdatetime.date.fromgregorian(date=ref_date),
                    allow_overtime=allow_overtime,
                )

        except _CascadeCannotFit:
            if not allow_overtime:
                try:
                    with transaction.atomic():
                        _run_cascade_schedule(
                            ref_date,
                            initial_entries,
                            exclude_task_ids=exclude_ids,
                            allow_overtime=True,
                        )
                except (_CascadeCannotFit, _CascadeTooComplex, _CascadeCrossDayConflict):
                    return {
                        'ok': False,
                        'error': 'زمان‌بندی این تسک در این روز ممکن نیست.',
                    }

                return {
                    'ok': False,
                    'requires_overtime_confirmation': True,
                    'error': 'این تغییر باعث خروج از ساعت کاری می‌شود. آیا ادامه می‌دهید؟',
                }
            else:
                return {
                    'ok': False,
                    'error': 'زمان‌بندی این تسک حتی با اضافه‌کاری هم ممکن نیست.',
                }

        except _CascadeTooComplex:
            return {
                'ok': False,
                'error': 'زنجیرهٔ جابه‌جایی‌های ناشی از این تغییر خیلی پیچیده است. لطفاً به‌صورت مرحله‌ای جابه‌جا کنید.',
            }

        except _CascadeCrossDayConflict as e:
            return {
                'ok': False,
                'error': f'این جابه‌جایی باعث تداخل با مرحلهٔ بعدیِ همین قطعه در روز دیگری می‌شود (تسک {e.task.id}).',
            }

        final_start, final_end = changes[task.pk][1], changes[task.pk][2]

        # Phase 3: sync DailyMaterialQueue برای روزهای قبلی و جدید
        affected_ids = list(changes.keys())
        _sync_queue_for_task_ids(affected_ids, extra_dates=affected_dates)

        return {
            'ok': True,
            'scheduled_start': timezone.localtime(final_start).strftime('%H:%M'),
            'scheduled_end': timezone.localtime(final_end).strftime('%H:%M'),
            'shifted_tasks_count': len(changes) - 1 + source_tasks_count + dest_tasks_count,
        }

    except Exception as e:
        logger.exception("خطا در assign_task_to_worker")
        return {'ok': False, 'error': f'خطای داخلی: {str(e)}'}


def reschedule_worker_tasks_on_date(worker_id, target_date, allow_overtime=False):
    """
    پس از ویرایش دستی، تمام تسک‌های یک کارگر در یک روز را با همان موتور cascade
    (درج + جابه‌جایی دومینویی) مورد استفاده در assign_task_to_worker، دوباره
    مرتب‌سازی و زمان‌بندی می‌کند. ترتیب مراحل حفظ می‌شود و در صورت نیاز، تسک‌های
    مرتبطِ همان قطعه روی کارگران دیگر نیز به‌صورت زنجیره‌ای هماهنگ می‌شوند.
    عملیات کاملاً اتمیک است: در صورت شکست، هیچ تغییری اعمال نمی‌شود.
    """
    try:
        if not isinstance(target_date, jdatetime.date):
            return 0

        if not is_working_day(target_date):
            return 0

        worker_id = int(worker_id)
        gregorian = target_date.togregorian()

        tasks = list(
            ProductionTask.objects.filter(
                station_name='paint',
                assigned_worker_id=worker_id,
                scheduled_start__date=gregorian,
                status__in=['pending', 'waiting'],
            ).select_related('painting_stage', 'order_item').order_by('order_item_id', 'step_order', 'id')
        )

        if not tasks:
            return 0

        try:
            with transaction.atomic():
                local_ready = {}
                initial_entries = []
                default_bounds = _worker_day_bounds(
                    gregorian, worker_id=worker_id, allow_overtime=allow_overtime
                )
                start_of_day = default_bounds['start']

                for task in tasks:
                    if task.order_item_id and task.color_part:
                        cursor_key = (task.order_item_id, task.color_part)
                        db_ready = _get_item_ready_time(
                            task.order_item_id, task.color_part, task.step_order, exclude_task_id=task.id
                        )
                    elif task.order_item_id:
                        cursor_key = ('item', task.order_item_id, task.id)
                        db_ready = None
                    else:
                        cursor_key = ('custom', task.id)
                        db_ready = None

                    local = local_ready.get(cursor_key)
                    candidates = [v for v in [db_ready, local] if v is not None]
                    item_ready = max(candidates) if candidates else None

                    initial_entries.append((task, worker_id, item_ready))

                    duration = task.painting_stage.duration_minutes if task.painting_stage else (task.custom_duration_minutes or DEFAULT_TASK_DURATION_MINUTES)
                    drying = task.painting_stage.drying_time_minutes if task.painting_stage else 0

                    effective_ready = item_ready if (item_ready and item_ready > start_of_day) else start_of_day
                    local_ready[cursor_key] = effective_ready + timedelta(minutes=duration + drying)

                # مرتب‌سازی بر اساس زمان آمادگی واقعی
                initial_entries.sort(key=lambda entry: entry[2] or start_of_day)

                changes, task_objects = _run_cascade_schedule(
                    gregorian, initial_entries, exclude_task_ids=[t.id for t in tasks],
                    allow_overtime=allow_overtime,
                )

                to_update = []
                for pk, (wid, s, e) in changes.items():
                    t = task_objects.get(pk)
                    if not t:
                        continue

                    if (t.assigned_worker_id, t.scheduled_start, t.scheduled_end) != (wid, s, e):
                        t.assigned_worker_id = wid
                        t.scheduled_start = s
                        t.scheduled_end = e
                        to_update.append(t)

                if to_update:
                    ProductionTask.objects.bulk_update(
                        to_update,
                        ['assigned_worker_id', 'scheduled_start', 'scheduled_end']
                    )

                    # Phase 3: sync DailyMaterialQueue برای روزهای قبلی و جدید
                    from inventory.services import _work_date
                    previous_dates = set()
                    for t in tasks:
                        d = _work_date(t.scheduled_start)
                        if d:
                            previous_dates.add(d)
                    _sync_queue_for_task_ids(
                        [t.pk for t in to_update],
                        extra_dates=previous_dates | {gregorian},
                    )

                return len(to_update)

        except (_CascadeCannotFit, _CascadeTooComplex, _CascadeCrossDayConflict) as e:
            logger.warning(f"reschedule_worker_tasks_on_date: cascade ناموفق برای کارگر {worker_id} در {target_date}: {e}")
            return 0

    except Exception:
        logger.exception("خطا در reschedule_worker_tasks_on_date")
        return 0


# ===================================================================
#   پیشرفت تسک‌های یک آیتم در یک ایستگاه
# ===================================================================

def get_item_task_progress_for_station(order_item_id, station_name):
    tasks = ProductionTask.objects.filter(
        order_item_id=order_item_id,
        station_name=station_name
    ).select_related('part', 'order_item__product__category').order_by('step_order')

    result = []
    for task in tasks:
        if task.part:
            part_name = task.part.name or task.part.f2 or task.part.f3 or 'قطعه'
            category_name = ''
            product_name = ''
            if task.order_item and task.order_item.product:
                product_name = task.order_item.product.name
                if task.order_item.product.category:
                    category_name = task.order_item.product.category.name
            elif task.part.pname:
                product_name = task.part.pname

            if category_name and product_name:
                label = f"{part_name} ({category_name} - {product_name})"
            elif category_name:
                label = f"{part_name} ({category_name})"
            elif product_name:
                label = f"{part_name} ({product_name})"
            else:
                label = part_name
        else:
            label = "—"

        result.append({
            'task_id': task.id,
            'order_item_id': task.order_item_id,
            'label': label,
            'download_label': (task.part.f3 or '') if task.part else '',
            'cnc_config_url': f"/cnc/?part_id={task.part_id}" if task.station_name == 'cnc' and task.part_id else '',
            'completed_quantity': task.completed_quantity,
            'quantity': task.quantity,
            'status': task.status,
        })
    return result


# ===================================================================
#   تکمیل خودکار پارت‌ها پس از اتمام مرحلهٔ CNC (r22)
# ===================================================================
#
#   ایستگاه‌هایی مثل پرس (prs) و نوارکاری (pvc) در عمل اسکن نمی‌زنند؛ در نتیجه
#   تسک‌های همان آیتم در این ایستگاه‌ها برای همیشه «آماده انجام/در انتظار»
#   می‌مانند و آیتم از لیست‌های «آماده انجام» صفحهٔ اسکن پاک نمی‌شود.
#
#   قانون: وقتی مرحلهٔ CNC یک آیتم تمام شده باشد (همهٔ تسک‌های CNC آن آیتم
#   «انجام‌شده» شده باشند، یا مرحلهٔ CNC آیتم ثبت شده باشد — ProductionLog)،
#   بقیهٔ تسک‌های معلق همان آیتم در ایستگاه‌های زیر خودکار «انجام‌شده» می‌شوند
#   تا آیتم از همهٔ لیست‌های اسکن خارج شود:
#
#       cut  (برش — قطعاً قبل از CNC انجام شده)
#       cnc  (تسک‌های جاماندهٔ خود CNC — پارت‌هایی که اسکن نشدند)
#       pvc  (نوارکاری — اسکن نمی‌زند)
#       prs  (پرس — اسکن نمی‌زند)
#
#   تسک‌های dr / mon / vacum دست‌نخورده می‌مانند (اسکن می‌زنند) و تسک‌های
#   نقاشی/بسته‌بندی/ارسال هم سیستم مستقل خودشان را دارند. تسک‌های سطح سفارش
#   (بدون order_item) هم خارج از این قانون‌اند.
#
#   فیلد پایین به‌راحتی قابل گسترش است؛ مثلاً اگر بعداً مونتاژ اول هم اسکن
#   نزد، کافی است 'mon' به آن اضافه شود.
AUTO_COMPLETE_STATIONS = ('cut', 'cnc', 'pvc', 'prs')


def cnc_stage_complete(order_item_id):
    """آیا مرحلهٔ CNC این آیتم سفارش تمام شده است؟

    تمام‌شده یعنی یکی از این دو:
      ۱) آیتم تسک CNC دارد و همهٔ آن‌ها «انجام‌شده»‌اند؛
      ۲) مرحلهٔ CNC آیتم ثبت شده است (ProductionLog stage='cnc') — در این حالت
         تسک‌های جاماندهٔ CNC قدیمی به حساب می‌آیند و باید بسته شوند.
    آیتم بدون هیچ تسک CNC و بدون لاگ، مرحلهٔ CNCِ تمام‌شده ندارد (False).
    """
    if not order_item_id:
        return False
    tasks = ProductionTask.objects.filter(
        order_item_id=order_item_id, station_name='cnc'
    )
    if tasks.exists() and not tasks.exclude(status='done').exists():
        return True
    return ProductionLog.objects.filter(
        order_item_id=order_item_id, stage='cnc'
    ).exists()


def auto_complete_item_after_cnc(order_item_id, user=None):
    """اگر مرحلهٔ CNC آیتم تمام شده باشد، تسک‌های معلق آن در ایستگاه‌های
    ``AUTO_COMPLETE_STATIONS`` را «انجام‌شده» ثبت می‌کند.

    ذخیرهٔ هر تسک همان جریان عادی «انجام‌شدن» را طی می‌کند (رویداد تولید،
    مصرف مواد، باز شدن گام بعدی زنجیرهٔ همان قطعه و به‌روزرسانی وضعیت سفارش).
    بازمی‌گرداند: تعداد تسک‌های بسته‌شده.
    """
    if not order_item_id or not cnc_stage_complete(order_item_id):
        return 0
    stale = ProductionTask.objects.filter(
        order_item_id=order_item_id,
        station_name__in=AUTO_COMPLETE_STATIONS,
    ).exclude(status='done')
    count = 0
    for task in stale:
        task.status = 'done'
        if user is not None and not task.scanned_by_id:
            task.scanned_by = user
        task.save()
        count += 1
    if count:
        logger.info(
            'auto_complete_after_cnc: آیتم %s — %s تسک معلق در ایستگاه‌های %s بسته شد',
            order_item_id, count, ','.join(AUTO_COMPLETE_STATIONS),
        )
    return count


def auto_close_stage_tasks(order_item_id, station_name, user=None):
    """r30 — بستن تسک‌های معلق «یک ایستگاه» از یک آیتم وقتی لاگ همان مرحله ثبت شده است.

    پس‌زمینه: ثبت مرحله با اسکن QR آیتم (scan_qr) قبلاً فقط «یک» تسک معلق را
    می‌بست؛ بقیهٔ قطعه‌های همان آیتم «آماده انجام» می‌ماندند — صفحهٔ سفارش
    مرحله را انجام‌شده نشان می‌داد (از روی ProductionLog) ولی تسک‌های قطعه‌ها
    معلق بودند و سفارش در برنامه‌ریزی برش دوباره ظاهر می‌شد (خطر برش دوباره).
    برای CNC همین مشکل با r22 حل شد؛ این تابع همان قانون را برای هر ایستگاه
    بر پایهٔ شواهد تعمیم می‌دهد.

    ملاک، شواهد ثبت‌شده است: فقط وقتی ProductionLog(order_item, stage=station)
    وجود داشته باشد، همهٔ تسک‌های غیر done همان آیتم در آن ایستگاه بسته می‌شوند.
    بازمی‌گرداند: تعداد تسک‌های بسته‌شده.
    """
    if not order_item_id or not station_name:
        return 0
    stale = ProductionTask.objects.filter(
        order_item_id=order_item_id, station_name=station_name,
    ).exclude(status='done')
    if not stale.exists():
        return 0
    if not ProductionLog.objects.filter(
        order_item_id=order_item_id, stage=station_name,
    ).exists():
        return 0
    count = 0
    for task in stale:
        task.status = 'done'
        if user is not None and not task.scanned_by_id:
            task.scanned_by = user
        task.save()
        count += 1
    if count:
        logger.info(
            'auto_close_stage_tasks: آیتم %s — %s تسک معلق ایستگاه %s بسته شد',
            order_item_id, count, station_name,
        )
    return count


def auto_complete_stale_tasks(order_item_id, user=None):
    """r22 + r30 — بستن یک‌جای تسک‌های معلق آیتم بر اساس شواهد ثبت‌شده.

    - قانون r22: اگر مرحلهٔ CNC آیتم کامل شده باشد، معلق‌های cut/cnc/pvc/prs بسته می‌شوند.
    - قانون r30: اگر لاگ مرحلهٔ برش آیتم ثبت شده باشد، معلق‌های برش همان آیتم بسته می‌شوند.

    هر ذخیره همان جریان عادی «انجام‌شدن» را طی می‌کند (رویداد تولید، مصرف مواد،
    باز شدن گام بعدی زنجیرهٔ همان قطعه و به‌روزرسانی وضعیت سفارش). اجرای دوباره
    بی‌اثر است؛ جمع تعداد بسته‌شده‌ها بازگردانده می‌شود.
    """
    if not order_item_id:
        return 0
    closed = auto_complete_item_after_cnc(order_item_id, user=user)
    closed += auto_close_stage_tasks(order_item_id, 'cut', user=user)
    return closed


# ===================================================================
#   سیگنال‌ها
# ===================================================================
from django.db.models.signals import post_save, post_delete


def _invalidate_on_change(sender, **kwargs):
    invalidate_caches()


post_save.connect(_invalidate_on_change, sender=PaintingProcess)
post_delete.connect(_invalidate_on_change, sender=PaintingProcess)
post_save.connect(_invalidate_on_change, sender=WorkerProfile)
post_delete.connect(_invalidate_on_change, sender=WorkerProfile)
post_save.connect(_invalidate_on_change, sender=PaintingAssignmentRule)
post_delete.connect(_invalidate_on_change, sender=PaintingAssignmentRule)
post_save.connect(_invalidate_on_change, sender=ColorCode)
post_delete.connect(_invalidate_on_change, sender=ColorCode)


# ===================================================================
#   نیاز مواد از برنامه (Engine B)
# ===================================================================
#
#   در Engine B هیچ «درخواست مواد»ی ساخته نمی‌شود. نیاز هر روز از خودِ برنامهٔ
#   تولید مشتق می‌شود:
#
#       ProductionTask / ProductionDefect
#              -> inventory.services.aggregate_queue_requirements
#              -> DailyMaterialQueue
#              -> انباردار تحویل و بازگشت را ثبت می‌کند
#
#   یعنی نه ردیف پیش‌نویسی برای لغو کردن مانده و نه شمارش تکراری ممکن است: هر
#   واحد کار فقط یک‌بار شمرده می‌شود.
#
#   تابع‌های پایین فقط نقطه‌های تماس سازگار برای فراخوانی‌های قدیمی‌اند.


def sync_queue_for_tasks(tasks):
    """
    صف روزانهٔ تسک‌های داده‌شده را Sync می‌کند.

    در حالت عادی سیگنال‌های ``inventory.signals`` همین کار را خودکار انجام
    می‌دهند؛ این تابع برای جایی است که تسک‌ها با ``bulk_create`` ساخته
    می‌شوند و سیگنال ``post_save`` روی آن‌ها اجرا نشده است.
    """
    task_ids = [task.pk for task in tasks if getattr(task, 'pk', None)]
    if not task_ids:
        return 0
    try:
        from inventory.services import sync_queue_for_tasks as _sync
        _sync(task_ids)
    except Exception:
        logger.exception(
            'sync_queue_for_tasks: queue sync failed for %s tasks', len(task_ids))
        return 0
    return len(task_ids)


def auto_create_material_issues(tasks, requested_by=None, purpose='production'):
    """
    سازگاری با فراخوانی‌های قدیمی: هیچ درخواستی نمی‌سازد، فقط صف را Sync می‌کند.

    خروجی همان کلیدهای قبلی را نگه می‌دارد تا فراخوانی‌ها نشکنند، ولی
    ``created`` همیشه صفر است چون دیگر چیزی ساخته نمی‌شود.
    """
    task_list = list(tasks or [])
    sync_queue_for_tasks(task_list)
    return {
        'created': 0,
        'skipped': len(task_list),
        'deferred_to_daily_queue': len(task_list),
        'total_raw': None,
    }


# ------------------------------------------------------------------
# نمای سه‌بعدی محصول (الگوی عمومی بر پایهٔ فرمول ساخت)
# ------------------------------------------------------------------

# واژه‌های کارگاهی نام قطعه → نقش سه‌بعدی؛ حدس نقش اول از نام، اگر چیزی
# نگشت از نسبت ابعاد. نیم‌فاصله قبل از مقایسه به فاصلهٔ معمولی تبدیل می‌شود.
_M3D_NAME_RULES = (
    # کشوها اول: «درب کشو» و «کفه کشو» شامل «درب»/«کفه» هم هستند
    (('درب کشو',), 'drawer_front'),
    (('کفه کشو',), 'drawer_bottom'),
    (('کلاف',), 'drawer_box'),
    (('درب',), 'door'),
    (('وادار', 'وال', 'کنار', 'پهلو', 'دیواره'), 'panel_v'),
    (('سقف', 'آب نما', 'اب نما'), 'top'),
    (('کفه', 'کف'), 'bottom'),
    (('پاسنگ', 'پاخور', 'ریل'), 'stretcher'),
    (('پشت',), 'back'),
    (('طبقه', 'شلف'), 'shelf'),
    (('پایه',), 'post'),
)


def _m3d_norm(name):
    """نرمال‌سازی نام قطعه برای حدس نقش: نیم‌فاصله → فاصله، ی/ک عربی → فارسی."""
    s = (name or '').replace('\u200c', ' ').replace('\u200f', ' ').replace('\u200e', ' ')
    s = s.replace('ي', 'ی').replace('ك', 'ک')
    return ' '.join(s.split()).strip()


def _m3d_guess_role(name, l, w, t, W, H, D):
    """نقش سه‌بعدی قطعه: اول واژه‌های کارگاهی در نام؛ بعد فالبک ابعادی
    با ابعاد داخلی (منهای ضخامت ورق) تا تخته‌های بینِ کناره‌ها هم درست
    تشخیص داده شوند. صفحهٔ تمام‌جلو/پشت: ضخیم = درب، نازک = پشت."""
    norm = _m3d_norm(name)
    for keys, role in _M3D_NAME_RULES:
        if any(k in norm for k in keys):
            return role
    if not (W and H and D):
        return 'shelf' if l >= w else 'panel_v'

    def near(a, b):
        return abs(a - b) <= max(0.06 * max(a, b), 5.0)

    def fits(a, cands):
        return any(near(a, c) for c in cands)

    Wc = [W, max(W - 2 * t, 1)]
    Dc = [D, max(D - 2 * t, 1), max(D - t, 1)]
    Hc = [H, max(H - 2 * t, 1)]
    if (fits(l, Hc) and fits(w, Dc)) or (fits(w, Hc) and fits(l, Dc)):
        return 'panel_v'
    if (fits(l, Wc) and fits(w, Dc)) or (fits(w, Wc) and fits(l, Dc)):
        return 'shelf'
    if (fits(l, Hc) and fits(w, Wc)) or (fits(w, Hc) and fits(l, Wc)):
        return 'door' if t >= 10 else 'back'
    return 'shelf' if l >= w else 'panel_v'


def _m3d_width_of(l, w, W, t):
    """کدام بُعدِ قطعه «پهنای جلو» است؟ بُعدِ نزدیک‌تر به پهنای بیرونی/داخلی."""
    cands = (W, max(W - 2 * t, 1))
    if min(abs(l - c) for c in cands) <= min(abs(w - c) for c in cands):
        return l, w
    return w, l


def _m3d_strip_height(p, plinth_h, H):
    """بلندیِ نوار پشت‌بند (بُعدِ عمودی قطعهٔ کوتاه پشت)؛ برای پشتِ تمام‌قد None."""
    l, w = max(p['l'], p['w']), min(p['l'], p['w'])
    if l >= (H - plinth_h) * 0.9:
        return None          # پشتِ تمام‌قد (پشت کار)
    return w                 # نوار: بلندی = بُعدِ کوچک‌تر


def _m3d_place(parts, W, H, D):
    """چینش نمونه‌های قطعه (boxes) — مختصات mm، مبنا گوشهٔ پایین-عقب؛
    x به راست (پهنای جلو)، y به بالا، z به جلو. هر box:
    {'name','role','pos':[cx,cy,cz],'size':[dx,dy,dz],'rot':[rx,ry,rz],'mat'}.
    اسمبلِ مرورگر دیگر حدس نمی‌زند: صف‌بندی چپ/راست پنل‌ها، پشتِ چندلایه،
    ریل پایین، دربِ باز و پخش طبقه‌ها همه اینجا معلوم است."""
    boxes = []

    def push(name, role, pos, size, rot=(0, 0, 0), mat=None):
        boxes.append({
            'name': name, 'role': role,
            'pos': [round(v, 1) for v in pos],
            'size': [round(v, 1) for v in size],
            'rot': [round(v, 2) for v in rot],
            'mat': mat,
        })

    doors = [p for p in parts if p['role'] == 'door']
    tops = [p for p in parts if p['role'] == 'top']
    bottoms = [p for p in parts if p['role'] == 'bottom']
    stretchers = [p for p in parts if p['role'] == 'stretcher']
    backs = [p for p in parts if p['role'] == 'back']
    shelves = [p for p in parts if p['role'] == 'shelf']
    posts = [p for p in parts if p['role'] == 'post']
    panels = [p for p in parts if p['role'] == 'panel_v']
    drawers = [p for p in parts if p['role'] == 'drawer_front']
    dboxes = [p for p in parts if p['role'] == 'drawer_box']
    dbottoms = [p for p in parts if p['role'] == 'drawer_bottom']

    # زون پایین: ارتفاع پاسنگ/پاخور؛ با درب هم‌خوان می‌شود (کسر لنگه از بام)
    plinth_h = 0.0
    if stretchers:
        plinth_h = max(min(s['l'], s['w']) for s in stretchers)
    if doors:
        gap_h = H - max(max(d['l'], d['w']) for d in doors)
        if 0 < gap_h <= H / 3 and gap_h >= plinth_h:
            plinth_h = gap_h
    plinth_h = min(max(plinth_h, 0.0), H / 3)

    # پنل‌های عمودی (کنار): نمونهٔ اول چپ، دوم راست؛ اضافه‌ها لبهٔ پشت
    side_i = 0
    for p in panels:
        h_dim = min(max(p['l'], p['w']), H)
        d_dim = min(min(p['l'], p['w']), D)
        for _ in range(p['qty']):
            if side_i == 0:
                x = p['t'] / 2
            elif side_i == 1:
                x = W - p['t'] / 2
            else:
                x = W / 2 + (W * 0.18 if side_i % 2 else -W * 0.18)
            push(p['name'], 'panel_v', (x, h_dim / 2, D / 2),
                 (p['t'], h_dim, d_dim), mat=p['mat'])
            side_i += 1

    # سطح بالا: از بام به پایین انباشته؛ سطح پایین: روی ریل پایین رو به بالا
    y_top = H
    for p in tops:
        for _ in range(p['qty']):
            push(p['name'], 'top', (W / 2, y_top - p['t'] / 2, D / 2),
                 (min(W - 2 * p['t'], W), p['t'], D), mat=p['mat'])
            y_top -= p['t']
    y_bot = plinth_h
    for p in bottoms:
        for _ in range(p['qty']):
            push(p['name'], 'bottom', (W / 2, y_bot + p['t'] / 2, D / 2),
                 (min(W - 2 * p['t'], W), p['t'], D), mat=p['mat'])
            y_bot += p['t']

    # ── کشوها: بین کفه و زون درب. هر کشو جعبهٔ خودش را دارد: دیواره‌های کنار
    # (کلاف‌های هم‌بلندیِ جعبه)، دیوار پشت (درازترین کلافِ باقی‌مانده)،
    # ریل‌های جلو، کفهٔ نازک داخل جعبه و دو کلاف فلزی نقره‌ای بیرون دیواره‌ها.
    # کشوها پله‌ای بیرون کشیده می‌شوند تا کلاف و ریل دیده شود؛ لبه‌ها در
    # نمای روبه‌رو بسته رسم می‌شوند (x2d).
    drawers_y0 = y_bot
    drawer_slots = []
    for p in drawers:
        fw, fh = _m3d_width_of(p['l'], p['w'], W, p['t'])
        for _ in range(p['qty']):
            drawer_slots.append({
                'name': p['name'], 'w': min(fw, W), 'h': fh,
                't': p['t'], 'mat': p['mat'],
            })
    drawers_h = 0.0
    if drawer_slots:
        n_d = len(drawer_slots)
        drawers_h = sum(s['h'] + 2 for s in drawer_slots)

        box_insts = []
        for p in dboxes:
            for _ in range(p['qty']):
                box_insts.append({'name': p['name'], 'l': p['l'], 'w': p['w'],
                                  't': p['t'], 'mat': p['mat']})
        bottom_insts = []
        for p in dbottoms:
            for _ in range(p['qty']):
                bottom_insts.append({'name': p['name'], 'l': p['l'], 'w': p['w'],
                                     't': p['t'], 'mat': p['mat']})
        box_h = max((min(b['l'], b['w']) for b in box_insts), default=120.0)

        # جداسازی کلاف‌ها: کنار = بلندی نزدیک جعبه و طول کوتاه‌تر از عمق؛
        # درازترینِ باقی‌مانده = دیوار پشت؛ بقیه = ریل جلو
        sides, rest = [], []
        for b in box_insts:
            mx, mn = max(b['l'], b['w']), min(b['l'], b['w'])
            if mn >= 0.6 * box_h and mx <= 0.95 * D:
                sides.append(b)
            else:
                rest.append(b)
        rest.sort(key=lambda b: max(b['l'], b['w']), reverse=True)
        per_side = [[] for _ in range(n_d)]
        per_back = [[] for _ in range(n_d)]
        per_rail = [[] for _ in range(n_d)]
        per_bottom = [[] for _ in range(n_d)]
        for k, b in enumerate(sides):
            per_side[k % n_d].append(b)
        for k, b in enumerate(rest[:n_d]):
            per_back[k % n_d].append(b)
        for k, b in enumerate(rest[n_d:]):
            per_rail[k % n_d].append(b)
        for k, b in enumerate(bottom_insts):
            per_bottom[k % n_d].append(b)

        side_lens = sorted(max(b['l'], b['w']) for b in sides) or \
            [max(D - 47.0, 60.0)]
        box_depth = min(side_lens[len(side_lens) // 2], max(D - 18.0, 60.0))
        t_wall = sides[0]['t'] if sides else 16.0
        t_cab = panels[0]['t'] if panels else 16.0
        off = t_cab + 12 + t_wall / 2      # دیوارهٔ جعبه؛ بین دیوار کمد و ریل فلزی
        box_w_in = max(W - 2 * off - 2 * t_wall, 60.0)
        z0 = max(D - box_depth - 15.0, 0.0)

        run_y = drawers_y0
        for i, slot in enumerate(drawer_slots):
            pull = D * (0.12 + 0.12 * (n_d - 1 - i))
            box_bottom = run_y + 8
            push(slot['name'], 'drawer_front',
                 (W / 2, run_y + slot['h'] / 2, z0 + box_depth + slot['t'] / 2 + pull),
                 (slot['w'], slot['h'], slot['t']), mat=slot['mat'])
            boxes[-1]['x2d'] = W / 2
            # هر کلافِ کنار جای خودش: نمونهٔ اول چپ، دومی راست — نه تکراری
            side_pair = per_side[i]
            if side_pair:
                push(side_pair[0]['name'], 'drawer_box',
                     (off, box_bottom + box_h / 2, z0 + box_depth / 2 + pull),
                     (side_pair[0]['t'], box_h, box_depth), mat=side_pair[0]['mat'])
            if len(side_pair) > 1:
                push(side_pair[1]['name'], 'drawer_box',
                     (W - off, box_bottom + box_h / 2, z0 + box_depth / 2 + pull),
                     (side_pair[1]['t'], box_h, box_depth), mat=side_pair[1]['mat'])
            for b in per_back[i]:
                mx = max(b['l'], b['w'])
                push(b['name'], 'drawer_box',
                     (W / 2, box_bottom + box_h / 2, z0 + b['t'] / 2 + 4 + pull),
                     (min(mx, box_w_in), box_h, b['t']), mat=b['mat'])
            rail_y = box_bottom
            for b in per_rail[i]:
                mx, mn = max(b['l'], b['w']), min(b['l'], b['w'])
                push(b['name'], 'drawer_box',
                     (W / 2, rail_y + mn / 2, z0 + box_depth - b['t'] / 2 + pull),
                     (min(mx, box_w_in), mn, b['t']), mat=b['mat'])
                rail_y += mn + 2
            for b in per_bottom[i]:
                bmx, bmn = max(b['l'], b['w']), min(b['l'], b['w'])
                push(b['name'], 'drawer_bottom',
                     (W / 2, box_bottom + b['t'] / 2 + 1, z0 + box_depth / 2 + pull),
                     (min(bmx, box_w_in), b['t'], min(bmn, box_depth)), mat=b['mat'])
            slide_dz = box_depth + pull + 20.0
            for sx in (t_cab + 6, W - t_cab - 6):
                push('کلاف فلزی کشو', 'slide',
                     (sx, box_bottom + 34, z0 + box_depth / 2 + pull / 2 - 10),
                     (12.0, 38.0, slide_dz), mat=None)
            run_y += slot['h'] + 2

    # ریل پایین (پاسنگ/پاخور): عمودی در زون پایین؛ اول جلو، دوم عقب
    st_i = 0
    for p in stretchers:
        h_dim = min(min(p['l'], p['w']), plinth_h or H)
        w_dim = min(max(p['l'], p['w']), max(W - 2 * p['t'], 1))
        for _ in range(p['qty']):
            z = D - p['t'] / 2 if st_i % 2 == 0 else p['t'] / 2
            push(p['name'], 'stretcher', (W / 2, h_dim / 2, z),
                 (w_dim, h_dim, p['t']), mat=p['mat'])
            st_i += 1

    # پشت: لایه‌بندی از لبهٔ پشت به جلو بر پایهٔ ضخامت، ضخیم‌ترین جلوِ لبهٔ
    # پشت (پشت‌بند ۱۶میلی چسبیده به لبهٔ پشت)، نازک‌ترین داخل شیار (پشت کار
    # ۳میلی؛ شیارش ۱۶میلی‌متر از لبهٔ پشت است). نوارهای پشت‌بند: اولی روی
    # کفه، آخری چسبیده به زیر سقف و بقیه پخش مساوی؛ پشت کار تمام‌قد وسط زون.
    tops_total = sum(p['t'] * p['qty'] for p in tops)
    z_back = 0.0
    strip_i = 0
    by_t = {}
    for p in backs:
        by_t.setdefault(p['t'], []).append(p)
    strip_total = sum(
        p['qty'] for group in by_t.values() for p in group
        if _m3d_strip_height(p, plinth_h, H) is not None
    )
    for t_b, group in sorted(by_t.items(), reverse=True):
        for p in group:
            width, height = _m3d_width_of(p['l'], p['w'], W, p['t'])
            width, height = min(width, W), min(height, H)
            strip_h = _m3d_strip_height(p, plinth_h, H)
            full = strip_h is None
            for _ in range(p['qty']):
                z_c = z_back + t_b / 2
                if full:
                    y_c = plinth_h + (H - plinth_h) / 2
                else:
                    zone_lo = y_bot            # بالای کفه (بعد از همهٔ سطح‌های پایین)
                    zone_hi = H - tops_total   # زیر سقف
                    if strip_total <= 1:
                        y_c = (zone_lo + zone_hi) / 2
                    else:
                        step = (zone_hi - zone_lo - strip_h) / (strip_total - 1)
                        y_c = zone_lo + strip_h / 2 + strip_i * step
                    strip_i += 1
                push(p['name'], 'back', (W / 2, y_c, z_c),
                     (width, height, p['t']), mat=p['mat'])
        z_back += t_b

    # درب: زون درب بالای کشوهاست. لنگهٔ تنها باز از لولای چپ (۷۰°)؛ لنگه‌های
    # باریک (نصف عرض) پهلو‌به‌پهلو و لنگهٔ اول باز — مثل کمد دونگِ واقعی؛
    # لنگه‌های تمام‌عرض روی هم. همه در نمای روبه‌رو بسته رسم می‌شوند (x2d).
    doors_y0 = y_bot + drawers_h
    tops_total = sum(p['t'] * p['qty'] for p in tops)
    zone_h = max(H - tops_total - doors_y0, 60.0)
    leaves = []
    for p in doors:
        lh, lw = max(p['l'], p['w']), min(p['l'], p['w'])
        for _ in range(p['qty']):
            leaves.append({'name': p['name'], 'h': lh, 'w': lw,
                           't': p['t'], 'mat': p['mat']})
    n_door = len(leaves)
    side_by_side = n_door > 1 and max(le['w'] for le in leaves) <= 0.62 * W
    for i, le in enumerate(leaves):
        h_dim = min(le['h'], zone_h)
        w_dim = min(le['w'], W)
        y_c = doors_y0 + h_dim / 2
        if n_door == 1 or side_by_side:
            xc_closed = W / 2 if n_door == 1 else W / n_door * (i + 0.5)
            if i == 0:
                # لنگهٔ اول باز از لولای چپ تا داخل کمد پیدا باشد
                ang = math.radians(70)
                hinge_x = 0.0 if n_door == 1 else W / n_door * i
                cx = hinge_x + (w_dim / 2) * math.cos(ang)
                cz = D + (w_dim / 2) * math.sin(ang)
                rot_y = -70.0
            else:
                cx, cz, rot_y = xc_closed, D + le['t'] / 2, 0.0
            push(le['name'], 'door', (cx, y_c, cz),
                 (w_dim, h_dim, le['t']), rot=(0, rot_y, 0), mat=le['mat'])
            boxes[-1]['x2d'] = xc_closed
        else:
            y_c = doors_y0 + (i + 0.5) * zone_h / n_door
            push(le['name'], 'door', (W / 2, y_c, D + le['t'] / 2),
                 (w_dim, h_dim, le['t']), rot=(0, 0.0, 0), mat=le['mat'])

    # طبقه‌ها: فقط زون درب (بالای کشوها)، پخش یکنواخت؛ عمق تا لبهٔ جلو،
    # فقط به‌اندازهٔ پشتهٔ پشت عقب‌تر
    y_low = doors_y0
    y_high = H - sum(p['t'] * p['qty'] for p in tops)
    n = sum(p['qty'] for p in shelves)
    if shelves and n * shelves[0]['t'] < y_high - y_low:
        t_sh = shelves[0]['t']
        gap = (y_high - y_low - n * t_sh) / (n + 1)
        idx = 0
        for p in shelves:
            width, depth = _m3d_width_of(p['l'], p['w'], W, p['t'])
            width, depth = min(width, W), min(depth, max(D - z_back, 1))
            for _ in range(p['qty']):
                y_c = y_low + (idx + 1) * gap + idx * t_sh + t_sh / 2
                push(p['name'], 'shelf', (W / 2, y_c, z_back + depth / 2),
                     (width, t_sh, depth), mat=p['mat'])
                idx += 1

    # پایه‌ها: تا چهار گوشه، تمام‌قد
    for p in posts:
        xs = [p['l'] / 2, W - p['l'] / 2]
        zs = [p['w'] / 2, D - p['w'] / 2]
        for q in range(min(p['qty'] * 2, 4)):
            push(p['name'], 'post', (xs[q % 2], H / 2, zs[q // 2]),
                 (p['l'], H, p['w']), mat=p['mat'])

    return boxes


def build_model3d_payload(product):
    """دادهٔ JSON نمای سه‌بعدی: قطعات فرمول ساخت در سایز پیش‌فرض.

    نقش هر قطعه یا صریح است (model3d_role) یا با «خودکار» اول از نام قطعه
    (واژه‌های کارگاهی) و بعد از نسبت ابعاد حدس زده می‌شود. مکان و اندازهٔ
    هر نمونه سرور حساب می‌کند (boxes) تا اسمبل مرورگر حدس‌زدن مکان را کنار
    بگذارد. خروجی فقط مخصوص نمایش است: نام/نقش/ابعاد/مکان — بدون قیمت و بارکد.
    """
    from .models import M3D_ROLE_CODES

    rows = list(
        product.bom.select_related('part', 'part__material').order_by('id')
    )
    if not rows:
        return None

    def mm(v):
        return float(Decimal(str(v)).quantize(Decimal('0.1')))

    # ابعاد کلی (mm): طولِ جلو = W، عمق = D، ارتفاع = H
    W = float(product.length) * 10 if product.length else None
    D = float(product.width) * 10 if product.width else None
    H = float(product.height) * 10 if product.height else None

    parts = []
    for row in rows:
        role = row.model3d_role
        if role == 'hide':
            continue
        l, w = mm(row.part.length), mm(row.part.width)
        thickness = getattr(row.part.material, 'thickness', None)
        t = mm(thickness) if thickness else 16.0

        if role == 'auto':
            role = _m3d_guess_role(row.part.name, l, w, t, W, H, D)
        parts.append({
            'name': row.part.name,
            'role': role,
            'l': l, 'w': w, 't': t,
            'qty': int(row.quantity),
            'mat': row.part.material_id,
        })

    # ابعاد کلی نامشخص ← از خود قطعات (پهن‌ترین/بلندترین/باریک‌ترین)
    if not (W and H and D):
        longs = [max(p['l'], p['w']) for p in parts] or [300.0]
        # عمق از پنل/طبقه/درب؛ میانه تا یک قطعهٔ پرت جواب را خراب نکند
        depth_src = [min(p['l'], p['w']) for p in parts
                     if p['role'] in ('panel_v', 'shelf', 'door', 'back')]
        shorts = depth_src or [min(p['l'], p['w']) for p in parts] or [200.0]
        srt = sorted(shorts)
        mid = len(srt) // 2
        med = srt[mid] if len(srt) % 2 else (srt[mid - 1] + srt[mid]) / 2
        W = W or max(longs)
        H = H or max(longs)
        D = D or med
    W, H, D = max(W, 50.0), max(H, 50.0), max(D, 50.0)

    boxes = _m3d_place(parts, W, H, D)

    # بافت متریال‌ها: شناسهٔ متریال → آدرس عکس آپلودی (None = بافت پیش‌فرض چوب)
    tex = {}
    for p in parts:
        mid_ = p.get('mat')
        if not mid_ or mid_ in tex:
            continue
        m = Material.objects.filter(pk=mid_).first()
        if m is not None:
            tex[mid_] = m.texture.url if m.texture else None

    return {
        'ok': True,
        'units': 'mm',
        'product': {
            'name': product.name,
            'code': product.code or '',
            'default_size': product.default_size_display or '',
        },
        'bounds': {'w': W, 'h': H, 'd': D},
        'parts': parts,
        'boxes': boxes,
        'tex': tex,
        'roles': dict(M3D_ROLE_CODES),
    }


def build_recipe_payload(product, get_params):
    """دادهٔ JSON حالت «رسپی»: هندسه از پارامترها ساخته می‌شود و مکان هر
    قطعه از قبل معلوم است (خانوادهٔ ثبت‌شده در model3d_recipes).
    پارامترها از رشتهٔ جست‌وجو با clamp به بازهٔ مجاز می‌آیند؛ قیمت با
    همان موتور فروشگاه (storefront.pricing) حساب می‌شود."""

    from .model3d_recipes import FAMILIES, KIND_FA, family_param_defs, resolve_request_params
    from storefront.pricing import calculate_dimension_price

    fam = FAMILIES.get(product.model3d_family)
    if not fam:
        return None
    defs = family_param_defs(product.model3d_family, product.model3d_params)
    params = resolve_request_params(defs, get_params)
    res = fam['compute'](params)
    W, H, D = res['bounds']['w'], res['bounds']['h'], res['bounds']['d']

    price = None
    if product.base_price:
        price = calculate_dimension_price(
            product.base_price,
            product.length, product.width, product.height,
            product.length_editable, product.width_editable, product.height_editable,
            length=max(1, round(W / 10)), width=max(1, round(D / 10)),
            height=max(1, round(H / 10)),
            dimension_fee=product.dimension_fee,
            length_percent=product.length_price_percent,
            width_percent=product.width_price_percent,
            height_percent=product.height_price_percent,
        )

    legend = {}
    for pt in res['parts']:
        legend[pt['kind']] = legend.get(pt['kind'], 0) + pt['qty']

    defs_out = []
    for d in defs:
        d2 = dict(d)
        d2['value'] = res['applied'].get(d['key'], d['default'])
        defs_out.append(d2)

    return {
        'ok': True,
        'units': 'mm',
        'mode': 'recipe',
        'family': product.model3d_family,
        'product': {
            'name': product.name,
            'code': product.code or '',
            'default_size': product.default_size_display or '',
        },
        'bounds': res['bounds'],
        'params': res['applied'],
        'param_defs': defs_out,
        'parts': res['parts'],
        'legend': [
            {'kind': k, 'label': KIND_FA.get(k, k), 'count': v}
            for k, v in legend.items()
        ],
        'area_m2': round(res['area_mm2'] / 1e6, 2),
        'price': price,
    }


def build_studio_payload(product, given_params=None, studio=False):
    """دادهٔ JSON حالت «رسپی استودیو» — هندسه از رسپیِ قابل‌ویرایشِ طراح
    (Product.model3d_recipe) با عبارت‌های امن محاسبه می‌شود.
    given_params: مقادیر پارامتر از query فروشگاه یا POST استودیو.
    studio=True → همهٔ پارامترها (حتی پنهان) و فهرست خطاها برمی‌گردد.
    خروجی همان شکل build_recipe_payload است تا model3d.js بدون تغییر رندر کند."""
    from .model3d_recipes import (
        STUDIO_KINDS, KIND_FA, validate_studio_recipe, resolve_studio_params,
        compute_studio_recipe,
    )
    from storefront.pricing import calculate_dimension_price

    recipe = product.model3d_recipe
    if not isinstance(recipe, dict) or not recipe.get('parts'):
        return None
    normalized, struct_errors = validate_studio_recipe(recipe)
    if not normalized['params'] and not normalized['parts']:
        return None
    values = resolve_studio_params(normalized['params'], given_params)
    res = compute_studio_recipe(normalized, values)
    if not res['parts'] and (struct_errors or res['errors']) and not studio:
        # رسپی خراب روی فروشگاه چیزی نشان نمی‌دهد — در استودیو خطاها دیده می‌شوند
        return None
    W, H, D = res['bounds']['w'], res['bounds']['h'], res['bounds']['d']

    price = None
    if product.base_price and W > 0:
        price = calculate_dimension_price(
            product.base_price,
            product.length, product.width, product.height,
            product.length_editable, product.width_editable, product.height_editable,
            length=max(1, round(W / 10)), width=max(1, round(D / 10)),
            height=max(1, round(H / 10)),
            dimension_fee=product.dimension_fee,
            length_percent=product.length_price_percent,
            width_percent=product.width_price_percent,
            height_percent=product.height_price_percent,
        )

    legend = {}
    for pt in res['parts']:
        legend[pt['kind']] = legend.get(pt['kind'], 0) + pt['qty']
    kind_label = dict(STUDIO_KINDS)

    defs_out = []
    for d in normalized['params']:
        if not studio and not d.get('visible', True):
            continue
        d2 = dict(d)
        d2['value'] = values.get(d['key'], d['default'])
        defs_out.append(d2)

    payload = {
        'ok': True,
        'units': 'mm',
        'mode': 'recipe',
        'source': 'studio',
        'family': product.model3d_family or '',
        'product': {
            'name': product.name,
            'code': product.code or '',
            'default_size': product.default_size_display or '',
        },
        'bounds': res['bounds'],
        'params': res['applied'],
        'param_defs': defs_out,
        'parts': res['parts'],
        'legend': [
            {'kind': k, 'label': KIND_FA.get(k, kind_label.get(k, k)), 'count': v}
            for k, v in legend.items()
        ],
        'area_m2': round(res['area_mm2'] / 1e6, 2),
        'price': price,
    }
    if studio:
        payload['errors'] = struct_errors + res['errors']
    return payload
