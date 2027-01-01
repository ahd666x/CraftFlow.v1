# -*- coding: utf-8 -*-
"""ساختارهای تایپ‌شدهٔ سند نقشهٔ هندسی (Blueprint) — فاز ۱.

شش موجودیت مأموریت (ProductPartInstance/PartGeometry/DrillFeature/
AssemblyConnection/GeometryConstraint/ParametricParameter) این‌جا
dataclass می‌شوند، نه جدول دیتابیس (توجیه در سند معماری §۴-۱):
هندسه درختی است و solve() به همهٔ داده یک‌جا در حافظه نیاز دارد.

قراردادهای اسکیمای v2 (ادامهٔ v1 — اسناد v1 همچنان معتبرند):
- همهٔ اعداد میلی‌متر؛ هر فیلد «عدد یا عبارت» است (float یا رشتهٔ عبارت).
- مختصات سوراخ همیشه در سیستم محلی قطعه (مبنا = همان scx کارگاه).
- «Wd» بُعد دوم قطعه است (هم‌نام با Frame.Wd) تا با پارامتر بدنهٔ W
  که پهنای کل محصول است قاطی نشود؛ L/Wd/T نام‌های رزرو عبارت‌ها هستند.
- i و n داخل قطعه‌های چندتایی: i از صفر (قرارداد model3d_recipes)،
  n = تعداد کل نمونه‌ها.
- شناسه‌ها (parts[].id, holes[].k, joints[].id, instances[].id)
  پایدار و مرجع‌اند؛ نام نمایشی فقط برچسب است.

جداسازی Part و Instance (اصلاح حیاتی ۱ — مأموریت §۴):
- Part = مشخصات پایهٔ قطعه (اهداف مشترک: ابعاد، سوراخ‌ها، بارکد،
  فایل سوراخ‌کاری، ردیف BOM) — «Part != ProductPartInstance».
- instances[] روی Part = نمونه‌های مستقل: هر نمونه لنگر، جهت‌گیری،
  وضعیت و قواعد سوراخِ خودش را دارد؛ اتصال‌ها به «نمونه» می‌چسبند
  (joints[].a/b.inst، ref.inst) نه به قطعهٔ پایه.
- سند v1 (بدون instances[]): همان رفتار قبلی — نمونه‌ها از qty
  مشتق می‌شوند و ارجاع‌ها به قطعهٔ تک‌نمونه محدودند. مهاجرت لازم
  نیست؛ اسناد موجود دست‌نخورده معتبر می‌مانند.
"""

from __future__ import annotations

from dataclasses import dataclass, field

SCHEMA_VERSION = 1


@dataclass
class Param:
    """پارامتر پارامتریک محصول (ParametricParameter)."""
    key: str
    label: str
    expr: float | str                 # مقدار پیش‌فرض: عدد یا عبارت از پارامترهای قبلی
    min: float | str
    max: float | str
    body: str | None = None           # 'W' | 'H' | 'D' — پارامتر بدنهٔ محصول
    count: bool = False               # پارامتر شمارشی (مثل تعداد طبقه)
    visible: bool = True              # در فروشگاه به مشتری نمایش داده شود


@dataclass
class Hole:
    """یک سوراخ/شیار در سیستم محلی قطعه (DrillFeature — مأموریت §۵).

    همهٔ مختصات در سیستم محلی قطعه‌اند؛ مختصات جهانی هرگز جایگزین ذخیره
    نمی‌شود و همیشه از Transform نمونه + مختصات محلی محاسبه می‌شود.

    rule — وضعیت سوراخ در تغییر اندازه (مأموریت §۷):
      fixed     ثابت در سیستم محلی قطعه؛ x و y باید عدد خام باشند
      edge      فاصلهٔ ثابت از لبهٔ نام‌برده (ref.edge ∈ 1..4، 4=u=0، 3=u=L، 2=v=0، 1=v=Wd)
      param     با عبارتی از پارامترهای محصول می‌جنبد
      joint     از مختصات مشترک اتصال مشتق می‌شود (ref.joint/ref.axis)
      part_ref  از ویژگی قطعهٔ دیگر مشتق می‌شود (ref.part/ref.prop/ref.axis)
    سوراخِ استخراج‌شده از فایل دریل که هنوز رابطه‌ای برایش تعریف نشده
    = fixed (ثابت محلی) — نه رابطهٔ پارامتریک.

    through — وضعیت عبوری/کور (None = از عمق و ضخامت استنباط می‌شود).
    src — منبع استخراج (مثلاً 'scx:<file_id>' یا 'manual'؛ خالی = نامشخص).
    """
    k: str
    kind: str = 'drill'               # drill / pocket / groove
    face: str = '6'
    x: float | str = 0.0
    y: float | str = 0.0
    dia: float | str | None = None
    depth: float | str | None = None
    z: float | str | None = None      # آفست ضخامت برای سوراخ‌های لبه‌ای
    width: float | str | None = None
    end_x: float | str | None = None
    end_y: float | str | None = None
    rule: str = 'fixed'
    ref: dict = field(default_factory=dict)
    tag: str = ''
    status: str = 'proposed'
    origin: str = 'auto'
    through: bool | None = None       # True=عبوری، False=کور، None=استنباط
    src: str = ''                     # منبع: scx:<file> / manual / ''


@dataclass
class Instance:
    """یک نمونهٔ مستقل از یک Part در مونتاژ (ProductPartInstance — §۴).

    Part مشخصات پایه را نگه می‌دارد (ابعاد/سوراخ/بارکد)؛ هر نمونه
    مستقلاً جای‌گیری، جهت‌گیری، وضعیت تأیید و قواعد سوراخ خودش را دارد.
    دو نمونهٔ یک قطعه هندسه و فایل سوراخ‌کاری مشترک دارند اما موقعیت،
    اتصال‌ها و وابستگی‌های مستقل.

    hole_rules — بازنویسی per-instance قاعدهٔ سوراخ‌های مشترک:
      {hole_k: {'rule', 'ref', 'status', 'origin', 'tag'}}؛ هندسهٔ سوراخ
      (x/y/dia/depth) مالِ قطعهٔ پایه است و بازنویسی نمی‌شود.
    extra_holes — سوراخ‌های اختصاصی همین نمونه (خارج از مشترک‌ها).
    i/n — شمارهٔ ترتیب و تعداد نمونه‌های همان قطعه (برای عبارت‌ها).
    """
    id: str
    anchor: dict = field(default_factory=dict)
    orient: dict | None = None        # {'u','v','n6'}؛ None = پیش‌فرض لنگر
    hole_rules: dict = field(default_factory=dict)
    extra_holes: list = field(default_factory=list)
    status: str | None = None         # None = ارث از قطعهٔ پایه
    origin: str = 'auto'
    i: int = 0                        # شمارهٔ نمونه (از صفر) — در solve پر می‌شود
    n: int = 1                        # تعداد نمونه‌های همان قطعه


@dataclass
class Part:
    """مشخصات پایهٔ قطعه (PartGeometry + دادهٔ BOM) — فاز v2.

    در v1 این ساختار هم‌زمان «قطعه» و «نمونهٔ یگانه» بود (anchor/orient
    روی خود قطعه، نمونه‌ها از qty مشتق). در v2:
    - بدون instances[]: دقیقاً همان v1 (رفتار و اعتبارسنجی قدیم).
    - با instances[]: anchor/orient ممنوع روی قطعه و الزامی روی هر
      نمونه؛ joints/ref ها با inst به نمونهٔ مشخص ارجاع می‌دهند.
    anchor — قاعدهٔ جای‌گیری (سند §۶-۳)؛ kind برچسبِ قصد است و مختصات از
    این اولویت حل می‌شود: pos > joint > side > مرکز بدنه.
    """
    id: str
    name: str = ''
    role: str = 'part'
    qty: int | str = 1                # عدد یا عبارت (با i/n در حوزهٔ خودش) — v1
    size: dict = field(default_factory=dict)     # {'L','Wd','T'} عدد یا عبارت
    holes: list = field(default_factory=list)    # شامل شیارها (kind='groove')
    anchor: dict = field(default_factory=dict)
    orient: dict | None = None        # {'u','v','n6'} بردارهای واحد محورها
    instances: list = field(default_factory=list)   # [Instance] — v2
    source: dict = field(default_factory=dict)   # {'kind':'scx'|'bom', 'file', 'sha256'}
    # درب فرم‌رفتگی (مأموریت درب): قاب + پنل فرورفته — اعداد یا عبارت
    # از پارامترها. kind='recess': frame پهنای قاب، depth عمق فرورفتگی،
    # mid پهنای ریل وسط (اختیاری، 0 = بدون ریل).
    profile: dict = field(default_factory=dict)
    # برنامهٔ CNC قطعه (پارامتریک): متن G-code + محور طول فایل و طول
    # مبنای آن. در سفارش با cnc_resizer به اندازهٔ جدید کشیده می‌شود.
    cnc: dict = field(default_factory=dict)
    barcode: str = ''
    bom_part_id: int | None = None
    bom_row_id: int | None = None
    status: str = 'proposed'
    origin: str = 'auto'


@dataclass
class Joint:
    """اتصال دو قطعه با تعریف واحد مختصات (AssemblyConnection — سند §۷-۱).

    coord.expr در سیستم محلی هر دو قطعه به یک معنا ارزیابی می‌شود؛ پایهٔ
    قطعهٔ b و جای قطعهٔ a (از راه anchor) هر دو از همین عبارت می‌آیند، پس
    جابه‌جایی اتصال ساختوری است، نه نتیجهٔ جست‌وجو.
    """
    id: str
    kind: str = 'confirmat'           # confirmat / edge / pin
    a: dict = field(default_factory=dict)   # {'part','hole'} — سمتِ کانال/گیرنده
    b: dict = field(default_factory=dict)   # {'part','hole'} — سمتِ پایه/ورود پیچ
    coord: dict = field(default_factory=dict)   # {'expr': عدد یا عبارت}
    axis: str = ''                    # محور جهانی مختصات مشترک ('x'|'y'|'z')
    desc: str = ''
    status: str = 'proposed'
    origin: str = 'auto'
    confidence: str = 'med'           # high / med / low


@dataclass
class Constraint:
    """قید هندسی (GeometryConstraint) — پس از هر solve ارزیابی می‌شود.

    kind ∈ flush | edge_dist | floor_dist | equal | between | symmetry
    (ساختار فیلدهای هر kind در schema.py اعتبارسنجی می‌شود.)
    """
    kind: str
    data: dict = field(default_factory=dict)


@dataclass
class Blueprint:
    """سند کامل نقشهٔ هندسی — ورودی solve و واحد ذخیره در GeometryRevision."""
    schema_version: int = SCHEMA_VERSION
    params: list = field(default_factory=list)
    parts: list = field(default_factory=list)
    joints: list = field(default_factory=list)
    constraints: list = field(default_factory=list)
    meta: dict = field(default_factory=dict)

    # ── سریال‌سازی ────────────────────────────────────────────────
    def to_dict(self) -> dict:
        """معادل JSON کامل سند — همین در GeometryRevision.data ذخیره می‌شود."""
        return {
            'schema_version': self.schema_version,
            'units': 'mm',
            'params': [{
                'key': p.key, 'label': p.label, 'expr': p.expr,
                'min': p.min, 'max': p.max, 'body': p.body,
                'count': p.count, 'visible': p.visible,
            } for p in self.params],
            'parts': [self._part_dict(q) for q in self.parts],
            'joints': [{
                'id': j.id, 'kind': j.kind, 'a': dict(j.a), 'b': dict(j.b),
                'coord': dict(j.coord), 'axis': j.axis, 'desc': j.desc,
                'status': j.status, 'origin': j.origin,
                'confidence': j.confidence,
            } for j in self.joints],
            'constraints': [{'kind': c.kind, **c.data}
                            for c in self.constraints],
            'meta': dict(self.meta),
        }

    @staticmethod
    def _part_dict(q: Part) -> dict:
        out = {
            'id': q.id, 'name': q.name, 'role': q.role, 'qty': q.qty,
            'size': dict(q.size),
            'holes': [dict(h.__dict__) for h in q.holes],
            'source': dict(q.source),
            'barcode': q.barcode,
            'bom_part_id': q.bom_part_id, 'bom_row_id': q.bom_row_id,
            'status': q.status, 'origin': q.origin,
        }
        if q.profile:
            out['profile'] = dict(q.profile)
        if q.cnc:
            out['cnc'] = dict(q.cnc)
        if q.instances:
            # v2: شمار نمونه‌ها = خود instances[]؛ qty مفهوم v1 است و
            # نمی‌شود تا ابهام پارس مجدد نویسد — لنگر/جهت‌گیری هم مالِ
            # نمونه‌هاست و سطح قطعه خالی می‌ماند
            out.pop('qty')
            out['instances'] = [{
                'id': it.id, 'anchor': dict(it.anchor),
                'orient': dict(it.orient) if it.orient else None,
                'hole_rules': {k: dict(v) for k, v in it.hole_rules.items()},
                'extra_holes': [dict(h.__dict__) for h in it.extra_holes],
                'status': it.status, 'origin': it.origin,
            } for it in q.instances]
        else:
            out['anchor'] = dict(q.anchor)
            out['orient'] = dict(q.orient) if q.orient else None
        return out
