# -*- coding: utf-8 -*-
"""آرشیو سوراخکاری — خواندن scxهای واقعی کارگاه + تطبیق با BOM برش +
تشخیص خودکار نقش قطعه‌ها + اسمبل سه‌بعدی با الگوریتم پیش‌فرض.

جریان کار (به درخواست کارگاه):
    ۱) فایل‌های .scx از DR_SOURCE_DIR (آرشیو سوراخکاری، صفحهٔ
       /archive/upload/dr/) خوانده می‌شوند — همان خروجی dr-cut.py.
    ۲) هر فایل به قطعهٔ BOM گره می‌خورد: اول با بارکد (F3 در فایل CUT =
       Part.f3 = شناسهٔ فایل scx)، بعد با پیشوند بارکد (نسخه‌های
       L.NEW/R.NEW)، اگر نبود با ابعاد (±۱میلی‌متر در هر دو جهت).
       چند فایل می‌توانند نسخه‌های یک قطعه باشند؛ برای قطعه‌ای که دو
       عدد لازم دارد جفتِ آینه‌ای برگزیده می‌شود (وادار چپ/راست).
    ۳) نقش هر قطعه از هندسه تشخیص داده می‌شود — نسبت ابعاد با بدنه
       (پهنای داخل، عمق) + امضای ماشین‌کاری (شیار پشت‌کار، فنجان لولا،
       کانال لبه، پایهٔ Ø10، سوزن Ø5، علامت Ø2). نام قطعه در BOM فقط
       راهنما/هشدار است؛ ملاک هندسه است.
    ۴) اسمبل پیش‌فرض «تلاقی سوراخ‌ها»: جهت و جای هر قطعهٔ افقی طوری
       حل می‌شود که بیشترین کانال لبه‌اش روی پایه‌های وادار بیفتد —
       ردیف پایه‌های وادار ارتفاع طبقهٔ ثابت و پشت‌بند را می‌دهد؛ شیار
       پشت‌کار جهت عمق را؛ ردیف علامت Ø2 محور ریل کشو را؛ جفت‌علامت
       لولا جای درب را. چیزی که لنگر نداشت با چیدمان پیش‌فرض (کف روی
       پاسنگ، سقف زیر بام، درب‌ها روی جلو) می‌نشیند و در گزارش اعلام
       می‌شود.
    ۵) اتصال‌ها از تلاقی سوراخ‌ها در فضای جهانی: هر پیچ الیت = کانال
       Ø8×35 روی لبهٔ یک قطعه + پایهٔ Ø10 روی قطعهٔ عمود. فاصلهٔ پایه
       تا محور کانال ≤ PASS_TOL = سالم؛ تا SUSPECT_TOL = خرابِ قابل
       اصلاح در استودیو؛ بیشتر = کانال بی‌پایه (گزارش).
    ۶) خروجی = همان اسکیمای پیلود drill_studio (panels/connections/
       status) + گزارش تحلیل — استودیو اسمبل بدون تغییر رندر می‌کند.

شناسهٔ اتصال‌ها فقط عددی است (۱، ۲، …) — به درخواست کارگاه.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from django.conf import settings

from .drill_studio import (PASS_TOL_MM, Frame, _point_line_dist, hole_world)
from .drillgen import fa_num
# اندازهٔ جعبهٔ جهانی — همان تابع هسته؛ نام قدیمی حفظ شده (r58)
from geometry.core.frame import box_size as _box

# ── امضای سوراخ‌ها (همهٔ مقادیر میلی‌متر) ──────────────────────────────
DIA_HEAD = (13.0, 18.0)     # فنجان پیچ الیت Ø15×14
DIA_PILOT = (8.0, 12.5)     # پایهٔ Ø10×12 / Ø8
DIA_MARK = 3.0              # علائم Ø2 (لولا/کلاف) — اتصال نیستند
DIA_PIN = (4.0, 6.5)        # سوزن طبقهٔ شناور Ø5
CHANNEL_DEPTH = 25.0        # کانال لبهٔ Ø8×35 و عمیق‌تر
BACK_GROOVE_W = 4.6         # شیار پشت‌کار ۳/۴میل
THIN_GROOVE_W = 3.5         # شیار کفهٔ ۳میل کشو
T_DEF = 16.0
SUSPECT_TOL_MM = 25.0       # بالاتر از این لقی، کانال «بی‌پایه» حساب می‌شود
EPS = 3.0                   # تلورانس ابعاد (میلی‌متر)
TIGHT = 0.6                 # تلورانس «بعد = عمق کامل» (۳۹۸ ≠ ۴۰۰)
MIN_SIDE_H = 700.0          # کوتاه‌ترین وادار قابل تشخیص


class ArcHole:
    """سوراخ یک فایل scx — همان ویژگی‌هایی که hole_world می‌خواند."""

    def __init__(self, kind, face, x, y, dia=None, depth=None, z=None,
                 width=None, end_x=None, end_y=None, tag=''):
        self.kind = kind
        self.face = str(face)
        self.x = float(x or 0)
        self.y = float(y or 0)
        self.dia = dia
        self.depth = depth
        self.z = z
        self.width = width
        self.end_x = end_x
        self.end_y = end_y
        self.tag = tag


@dataclass
class ArcPanel:
    """یک قطعهٔ آرشیو: هندسهٔ scx + نقش تشخیصی + فریم اسمبل."""
    file_id: str
    length: float
    width: float
    thickness: float
    holes: list = field(default_factory=list)
    part_name: str = ''          # نام از BOM (f2/name)
    barcode: str = ''            # Part.f3
    role: str = 'part'
    role_fa: str = 'قطعه'
    evidence: list = field(default_factory=list)
    confidence: str = 'low'
    frame: Frame | None = None
    label: str = ''
    name: str = ''
    part: object = None           # قطعهٔ BOM (در تطبیق)
    bom_index: int = -1          # شمارهٔ ردیف BOM (برای شمارش تعداد)
    sub: str = ''                # زیرنقش کلاف کشو: side/back
    anchor: str = ''             # لنگر اسمبل: row/pin/hinge/slide/stack/structural
    alt_of: str = ''             # نسخهٔ جایگزینِ چه فایلی
    matched_by: str = ''         # مسیر تطبیق BOM: barcode / barcode_family /
                                 # family / bom — ابعاد دیگر مسیر تطبیق نیست
    ownership_status: str = 'included'   # مالکیت فایل نسبت به محصول:
                                 # included / ambiguous / out_of_scope /
                                 # corrupt — ملاک ورود به مراحل هندسی


# ── ۱) تجزیهٔ scx ─────────────────────────────────────────────────────
def parse_scx(path) -> ArcPanel:
    """خواندن یک فایل scx (خروجی dr-cut.py) → ArcPanel."""
    root = ET.parse(str(path)).getroot()
    p = root.find('.//Panel')
    if p is None:
        raise ValueError(f'{Path(path).name}: Panel یافت نشد')
    holes = []
    for m in root.findall('.//Machining'):
        t = str(m.get('Type') or '2')
        kind = {'1': 'pocket', '2': 'drill', '4': 'groove'}.get(t, 'drill')
        holes.append(ArcHole(
            kind, m.get('Face') or '5',
            m.get('X'), m.get('Y'),
            dia=float(m.get('Diameter')) if m.get('Diameter') else None,
            depth=float(m.get('Depth')) if m.get('Depth') else None,
            z=float(m.get('Z')) if m.get('Z') else None,
            width=float(m.get('Width')) if m.get('Width') else None,
            end_x=float(m.get('EndX')) if m.get('EndX') else None,
            end_y=float(m.get('EndY')) if m.get('EndY') else None,
        ))
    return ArcPanel(
        file_id=Path(path).stem,
        length=float(p.get('Length') or 0),
        width=float(p.get('Width') or 0),
        thickness=float(p.get('Thickness') or 16),
        holes=holes,
    )


def archive_dir() -> Path:
    return Path(str(getattr(settings, 'DR_SOURCE_DIR', '') or ''))


def list_scx() -> list[Path]:
    d = archive_dir()
    if not d.exists():
        return []
    return sorted(d.glob('*.scx'))


# ── ۲) تطبیق با BOM برش ───────────────────────────────────────────────
def _part_dims(part):
    """ابعاد قطعهٔ BOM به میلی‌متر (دادهٔ CUT میلی‌متر است)."""
    try:
        L = float(part.length or 0)
        W = float(part.width or 0)
    except (TypeError, ValueError):
        return 0.0, 0.0
    # دادهٔ سانتی‌متری قدیمی هم پذیرفته می‌شود
    if 0 < L < 50 and 0 < W < 50:
        L, W = L * 10, W * 10
    return L, W


def _part_thick(part) -> float:
    """ضخامت قطعهٔ BOM: اول عدد کدشده در نام متریال («3mm») چون فایل‌های
    CUT کارگاه Ply را برای همه ۱۰ می‌نویسند؛ بعد ضخامت ثبت‌شده."""
    try:
        m = re.match(r'^\s*(\d+(?:\.\d+)?)', str(part.material.name or ''))
        if m and 0 < float(m.group(1)) <= 6:
            return float(m.group(1))
        return float(part.material.thickness or 16)
    except Exception:
        return 16.0


def match_bom(panels: list[ArcPanel], product, ownership=None):
    """گره‌زدن فایل‌های scx به قطعه‌های BOM — مالکیت پیش از تطبیق (P0).

    Fail Closed: فقط فایل‌های با مالکیت ثابت (Included از
    resolve_product_archive_files — بارکد دقیق، نسخهٔ معتبر یا مانیفست)
    وارد تطبیق می‌شوند. تشابه ابعادی هرگز مالکیت نیست: فایل بدون رابطهٔ
    بارکدی/مانیفستی حتی اگر عیناً هم‌اندازهٔ ردیف BOM باشد به هیچ قطعه‌ای
    نمی‌چسبد — در گزارش مالکیت «ambiguous» ثبت می‌شود و تصمیم با طراح
    (مانیفست آرشیو) است، نه انتخاب شانسی موتور.

    مسیرهای تطبیقِ فایل مالک:
      barcode         file_id == Part.f3 (دقیق) — تنها مسیر تأیید خودکار
      barcode_family  نسخهٔ معتبر بارکد (پیشوند f3 + توکن نسخه / پسوند
                      f3 — مثل …0.2.L.NEW) — پیشنهاد
      family          نسخهٔ اضافهٔ بارکدِ مصرف‌شده — پیشنهاد (بدون قطعه)
    چند فایل می‌توانند به یک قطعهٔ BOM وصل شوند (نسخه‌ها)؛ انتخاب نسخهٔ
    فیزیکی در _select_versions انجام می‌شود.
    خروجی: (خروجی‌های match، فایل‌های بدون قطعه، قطعه‌های بدون فایل)"""
    from .ownership import resolve_product_archive_files, is_valid_version_of
    if ownership is None:
        ownership = resolve_product_archive_files(product, panels=panels)
    allowed = ownership['allowed']
    entries = []  # (اندیس، قطعه) — تعداد = quantity در BOM
    for pb in product.bom.select_related('part', 'part__material'):
        for _ in range(int(pb.quantity or 1)):
            entries.append((len(entries), pb.part))
    used = set()
    for pn in panels:
        pn.barcode = ''
        pn.part_name = ''
        pn.part = None
        pn.bom_index = -1
        pn.matched_by = ''
        # فایلِ بی‌مالکیت هرگز گره نمی‌خورد — حتی هم‌اندازه (Fail Closed)
        if pn.file_id not in allowed:
            pn.ownership_status = next(
                (f['status'] for f in ownership['files']
                 if f['file'] == pn.file_id), 'out_of_scope')
            continue
        pn.ownership_status = 'included'
        hit = None
        via = ''
        # ۱) بارکدِ دقیق — تنها مسیری که به تأیید خودکار می‌رسد
        for i, part in entries:
            if i in used:
                continue
            f3 = (getattr(part, 'f3', '') or '').strip()
            if f3 and pn.file_id == f3:
                hit = (i, part)
                via = 'barcode'
                break
        # ۲) نسخهٔ معتبر بارکد (پیشوند/پسوندِ دارای توکن مجاز) — پیشنهاد
        if hit is None:
            for i, part in entries:
                if i in used:
                    continue
                f3 = (getattr(part, 'f3', '') or '').strip()
                if f3 and is_valid_version_of(pn.file_id, f3):
                    hit = (i, part)
                    via = 'barcode_family'
                    break
        # (پیش از این: تطبیق ابعادی ±۱میلی‌متر فایل‌های بی‌بارکد را
        #  می‌چسباند — علت ریشه‌ای اختلاط محصولات؛ حذف شد. کاندید ابعادی
        #  فقط در گزارش مالکیت می‌آید: ambiguous.)
        # ۲-ب) مانیفست: اعلان صریح طراح — فایل مالک به ردیف اعلام‌شده
        # می‌چسبد (تصمیم انسانی ثبت‌شده، نه انتخاب موتور)
        if hit is None:
            fo = next((f for f in ownership['files']
                       if f['file'] == pn.file_id), None)
            if fo and fo.get('method') == 'manifest' and fo.get('part_id'):
                for i, part in entries:
                    if i in used or part.pk != fo['part_id']:
                        continue
                    hit = (i, part)
                    via = 'manifest'
                    break
        if hit is not None:
            i, part = hit
            used.add(i)
            pn.barcode = (getattr(part, 'f3', '') or '').strip()
            pn.part_name = (getattr(part, 'f2', '') or part.name or '').strip()
            pn.part = part
            pn.bom_index = i
            pn.matched_by = via
    # نسخهٔ جایگزین: فایل با پیشوند بارکدِ قطعه‌ای که قبلاً مصرف شده
    # (فقط نسخه‌های معتبر بارکدهای مجاز — رابطهٔ بارکدی، نه ابعادی)
    used_barcodes = {(getattr(part, 'f3', '') or '').strip()
                     for i, part in entries if i in used}
    for pn in panels:
        if pn.part is not None or pn.file_id not in allowed:
            continue
        for bc in used_barcodes:
            if bc and is_valid_version_of(pn.file_id, bc):
                pn.barcode = bc
                pn.alt_of = bc
                pn.matched_by = 'family'
                break
    left_files = [pn.file_id for pn in panels if pn.part is None and not pn.alt_of]
    left_parts = [part for i, part in entries if i not in used]
    return entries, left_files, left_parts


# ── ۳) تشخیص نقش ──────────────────────────────────────────────────────
NAME_HINTS = (
    ('درب کشو', 'drawer_front'), ('کلاف', 'drawer_box'),
    ('وادار', 'panel_v'), ('درب', 'door'), ('کف', 'bottom'), ('سقف', 'top'),
    ('طبقه', 'shelf'), ('پاسنگ', 'post'), ('پشت بند', 'back_rail'),
    ('پشت\u200cبند', 'back_rail'), ('پشت کار', 'back'), ('پشت\u200cکار', 'back'),
)

ROLE_FA = {
    'panel_v': 'وادار', 'bottom': 'کف', 'top': 'سقف', 'shelf': 'طبقه',
    'post': 'پاسنگ', 'back_rail': 'پشت\u200cبند', 'door': 'درب',
    'drawer_front': 'درب کشو', 'drawer_box': 'کلاف کشو', 'back': 'پشت\u200cکار',
    'part': 'قطعه', 'alt': 'نسخهٔ جایگزین',
}

HORZ_ROLES = ('bottom', 'top', 'shelf', 'back_rail', 'post')


def _is_pilot(h):
    return h.kind == 'drill' and bool(h.dia) and DIA_PILOT[0] <= h.dia <= DIA_PILOT[1]


def _is_mark(h):
    return h.kind == 'drill' and bool(h.dia) and h.dia < DIA_MARK


def _is_channel(h):
    return h.kind == 'pocket' and (h.depth or 0) >= CHANNEL_DEPTH


def _is_pin(h):
    return h.kind == 'drill' and bool(h.dia) and DIA_PIN[0] <= h.dia <= DIA_PIN[1] \
        and (h.depth or 0) >= 8


def _features(pn: ArcPanel) -> dict:
    holes = pn.holes
    return {
        'big': max(pn.length, pn.width),
        'small': min(pn.length, pn.width),
        'cup35': any(h.kind == 'drill' and h.dia and h.dia >= 30 for h in holes),
        'grooves': [h for h in holes if h.kind == 'groove'],
        'g_back': any(h.kind == 'groove' and h.width and h.width <= BACK_GROOVE_W
                      for h in holes),
        'g_thin': any(h.kind == 'groove' and h.width and h.width <= THIN_GROOVE_W
                      for h in holes),
        'channels': [h for h in holes if _is_channel(h)],
        'heads': [h for h in holes if h.kind == 'drill' and h.dia
                  and DIA_HEAD[0] <= h.dia <= DIA_HEAD[1]],
        'pilots': [h for h in holes if _is_pilot(h)],
        'marks': [h for h in holes if _is_mark(h)],
        'pins': [h for h in holes if _is_pin(h)],
        'any_hole': bool([h for h in holes if h.kind != 'groove']),
        'faces': Counter(str(h.face) for h in holes if h.kind != 'groove'),
    }


def _set(pn: ArcPanel, role, evidence, confidence):
    pn.role = role
    pn.role_fa = ROLE_FA.get(role, 'قطعه')
    pn.evidence = list(evidence)
    pn.confidence = confidence


def _near(a, b, tol=EPS):
    return bool(b) and abs(a - b) <= tol


def _other_dim(pn, IW):
    """قطعه‌ای که یک بُعدش ≈ پهنای داخل بدنه است → بُعد دیگرش، وگرنه None."""
    if abs(pn.length - IW) <= EPS:
        return pn.width
    if abs(pn.width - IW) <= EPS:
        return pn.length
    return None


def _dims_match(pn, a, b):
    return (abs(pn.length - a) <= EPS and abs(pn.width - b) <= EPS) or \
           (abs(pn.length - b) <= EPS and abs(pn.width - a) <= EPS)


def _mirror_score(a: ArcPanel, b: ArcPanel) -> int:
    """تعداد سوراخ‌های a که در b (آینه‌شده در scx-x یا scx-y) جفت می‌شوند."""
    best = 0
    for axis in ('x', 'y'):
        idx = defaultdict(int)
        for h in b.holes:
            x, y = (a.length - h.x, h.y) if axis == 'x' else (h.x, a.width - h.y)
            idx[(h.kind, round(h.dia or 0, 1), round(h.depth or 0, 1),
                 round(x, 1), round(y, 1))] += 1
        n = 0
        for h in a.holes:
            k = (h.kind, round(h.dia or 0, 1), round(h.depth or 0, 1),
                 round(h.x, 1), round(h.y, 1))
            if idx.get(k):
                idx[k] -= 1
                n += 1
        best = max(best, n)
    return best


def _completeness(pn: ArcPanel) -> tuple:
    """کامل‌ترین نسخه: سوراخ بیشتر، سپس نام NEW، سپس نام بلندتر."""
    return (len(pn.holes), 'NEW' in pn.file_id.upper(), len(pn.file_id))


def _pick_physical(group: list[ArcPanel], n: int):
    """انتخاب n قطعهٔ فیزیکی از نسخه‌های یک گروه؛ جفتِ آینه‌ای برای جفت‌ها."""
    group = sorted(group, key=lambda p: p.file_id)
    if len(group) <= n:
        return list(group), []
    if n == 2:
        best = None
        for i in range(len(group)):
            for j in range(i + 1, len(group)):
                s = _mirror_score(group[i], group[j])
                if best is None or s > best[0]:
                    best = (s, group[i], group[j])
        if best and best[0] >= 3:
            chosen = [best[1], best[2]]
            return chosen, [p for p in group if p not in chosen]
    ranked = sorted(group, key=_completeness, reverse=True)
    return ranked[:n], ranked[n:]


def _side_candidates(panels, feats):
    cands = [pn for pn in panels if pn.role == 'part'
             and feats[pn.file_id]['big'] >= MIN_SIDE_H
             and feats[pn.file_id]['small'] / max(feats[pn.file_id]['big'], 1) <= 0.5]
    with_g = [pn for pn in cands if feats[pn.file_id]['g_back']]
    cands = with_g or cands
    if not cands:
        return []
    H = max(feats[pn.file_id]['big'] for pn in cands)
    tallest = [pn for pn in cands if abs(feats[pn.file_id]['big'] - H) <= EPS]
    return _pick_physical(tallest, 2)[0]


def detect_roles(panels: list[ArcPanel]):
    """الگوریتم تشخیص و تحلیل: نقش هر قطعه از هندسه + گزارش شواهد."""
    feats = {pn.file_id: _features(pn) for pn in panels}
    for pn in panels:
        _set(pn, 'part', ['بدون امضای شناخته‌شده'], 'low')
    # ۱) پشت‌کار: ضخامت کم
    for pn in panels:
        if pn.thickness <= 6:
            _set(pn, 'back', ['ضخامت ≤ ۶ میلی‌متر'], 'high')
    # ۲) وادارها: بلندترین قطعه‌ها + شیار پشت‌کار
    sides = _side_candidates(panels, feats)
    side_dims = {tuple(sorted((round(pn.length, 1), round(pn.width, 1)))) for pn in sides}
    for pn in panels:
        if pn.role == 'part' and tuple(sorted((round(pn.length, 1), round(pn.width, 1)))) in side_dims:
            _set(pn, 'alt', ['نسخهٔ جایگزین وادار (همان ابعاد)'], 'low')
    for pn in sides:
        _set(pn, 'panel_v', [
            f'بلندترین قطعه ({feats[pn.file_id]["big"]:g}) + شیار پشت‌کار'], 'high')
    H = max((feats[pn.file_id]['big'] for pn in sides), default=0.0)
    D = Counter(round(feats[pn.file_id]['small']) for pn in sides).most_common(1)
    D = float(D[0][0]) if D else 0.0
    T = Counter(pn.thickness for pn in panels).most_common(1)[0][0]
    # ۳) پهنای داخل بدنه: قطعه‌ای با یک بعد ≈ عمق کامل (کف/سقف) → بعد دیگرش
    dims = Counter()
    for pn in panels:
        if pn.role != 'part':
            continue
        L, Wd = pn.length, pn.width
        if D and abs(L - D) <= TIGHT and abs(Wd - D) > TIGHT:
            dims[round(Wd, 1)] += 1
        elif D and abs(Wd - D) <= TIGHT and abs(L - D) > TIGHT:
            dims[round(L, 1)] += 1
    if not dims:
        # بدون کف/سقفِ عمق‌کامل: پرتکرارترین بُعدِ قطعه‌ها به‌جز عمق
        for pn in panels:
            if pn.role != 'part':
                continue
            for d in (pn.length, pn.width):
                if d >= 80 and not (D and abs(d - D) <= EPS):
                    dims[round(d, 1)] += 1
    IW = float(dims.most_common(1)[0][0]) if dims else 0.0
    if not IW:
        return feats
    # ۴) کف/سقف: عمق کامل × پهنای داخل (+ شیار پشت‌کار)
    bt = [pn for pn in panels if pn.role == 'part' and _dims_match(pn, D, IW)]
    grooved = [pn for pn in bt if feats[pn.file_id]['g_back']]
    bt = grooved or bt
    if len(bt) >= 2:
        def _bt_key(p):
            nm = p.part_name
            return (0 if 'کف' in nm else 1 if 'سقف' in nm else 2,
                    -len(feats[p.file_id]['pilots']), p.file_id)
        bt.sort(key=_bt_key)
        chosen, extra = bt[:2], bt[2:]
        more = len(feats[chosen[0].file_id]['pilots']) > len(feats[chosen[1].file_id]['pilots'])
        _set(chosen[0], 'bottom', [
            f'عمق کامل {D:g} × پهنای داخل {IW:g} + شیار پشت‌کار',
            'پایهٔ بیشتر = کف' if more else 'نیم‌جفت کف/سقف (ترتیب فایل)'], 'med')
        _set(chosen[1], 'top', [
            f'عمق کامل {D:g} × پهنای داخل {IW:g} + شیار پشت‌کار',
            'نیم‌جفت کف/سقف'], 'med')
        for pn in extra:
            _set(pn, 'shelf', ['عمق کامل بدون جای کف/سقف — طبقه'], 'low')
    # ۵) پاسنگ: پهنای داخل × نوار ≤ ۸۰
    for pn in panels:
        if pn.role != 'part':
            continue
        od = _other_dim(pn, IW)
        if od is not None and od <= 80:
            _set(pn, 'post', [f'نوار {IW:g}×{od:g} زیر کف (پاسنگ)'], 'med')
    # ۶) پشت‌بند: پهنای داخل × نوار بلندتر، با کانال دو سر
    for pn in panels:
        if pn.role != 'part':
            continue
        f = feats[pn.file_id]
        od = _other_dim(pn, IW)
        if od is not None and 80 < od < D - 40 and f['channels']:
            _set(pn, 'back_rail', [
                f'پهنای داخل {IW:g} × {od:g} + کانال دو سر = نوار پشت'], 'med')
    # ۷) طبقه: پهنای داخل × (عمق−۲۰)
    for pn in panels:
        if pn.role != 'part':
            continue
        f = feats[pn.file_id]
        od = _other_dim(pn, IW)
        if od is not None and _near(od, D - 20, 25) and od > 80:
            fixed = bool(f['channels'])
            _set(pn, 'shelf', [
                f'پهنای داخل {IW:g} × عمق داخل {od:g}',
                'کانال دو سر = طبقهٔ ثابت' if fixed else 'بدون سوراخ = طبقهٔ شناور'],
                'high' if fixed else 'med')
    # ۸) جلوها: یک بعد ≈ پهنای بیرونی بدنه (پهنای داخل + ۲ضخامت)
    W = IW + 2 * T
    for pn in panels:
        if pn.role != 'part':
            continue
        f = feats[pn.file_id]
        if _near(f['small'], W, 6):
            other = f['big']
        elif _near(f['big'], W, 6):
            other = f['small']
        else:
            continue
        if f['cup35']:
            _set(pn, 'door', [
                f'فنجان لولا Ø35 ×{sum(1 for h in pn.holes if h.dia and h.dia >= 30)}'], 'high')
        elif 150 <= other <= 600:
            _set(pn, 'drawer_front', [
                f'پهنای بدنه {W:g} + ارتفاع کشو {other:g} + '
                f'{len(f["pilots"])} پایهٔ کلاف'], 'med')
        else:
            _set(pn, 'door', [
                f'پهنای بدنه {W:g} × ارتفاع {other:g}، بدون فنجان لولا'], 'med')
    # ۹) کلاف کشو: قطعه‌های کوچک باقی‌مانده
    for pn in panels:
        if pn.role != 'part':
            continue
        f = feats[pn.file_id]
        if f['big'] <= 600 and (f['channels'] or f['g_thin'] or f['marks']):
            if f['g_thin'] and not f['marks']:
                pn.sub = 'back'
                ev = ['شیار کفهٔ ۳میل در طول = پشت/جلو کلاف']
            elif len(f['marks']) >= 3:
                pn.sub = 'side'
                ev = [f'علامت ریل Ø2 ×{len(f["marks"])} + کانال دو سر = دیوارهٔ کلاف']
            else:
                pn.sub = ''
                ev = [f'{len(f["channels"])} کانال لبهٔ Ø8 = قطعهٔ کلاف']
            _set(pn, 'drawer_box', ev, 'med')
    return feats


def _role_of_name(name: str) -> str | None:
    low = (name or '').lower()
    for key, role in NAME_HINTS:
        if key in low:
            return role
    return None


def _body_dims(panels):
    """(H, D, T, IW, W) از نقش‌های تشخیص‌داده‌شده.

    صحنهٔ خالی (هیچ پنل مالکی وارد نشده) = مقادیر پیش‌فرض؛ کرش نه."""
    sides = [pn for pn in panels if pn.role == 'panel_v']
    H = max((max(pn.length, pn.width) for pn in sides), default=1800.0)
    D = max((min(pn.length, pn.width) for pn in sides), default=400.0)
    t_common = Counter(pn.thickness for pn in panels).most_common(1)
    T = t_common[0][0] if t_common else T_DEF
    dims = Counter()
    for pn in panels:
        if pn.role not in ('bottom', 'top', 'shelf', 'post', 'back_rail'):
            continue
        if abs(pn.length - D) <= TIGHT and abs(pn.width - D) > TIGHT:
            dims[round(pn.width, 1)] += 1
        elif abs(pn.width - D) <= TIGHT and abs(pn.length - D) > TIGHT:
            dims[round(pn.length, 1)] += 1
    if not dims:
        for pn in panels:
            if pn.role not in ('bottom', 'top', 'shelf', 'post', 'back_rail'):
                continue
            for d in (pn.length, pn.width):
                if d >= 80 and abs(d - D) > EPS:
                    dims[round(d, 1)] += 1
    IW = float(dims.most_common(1)[0][0]) if dims else max(D - 2 * T, 100.0)
    return H, D, T, IW, IW + 2 * T


# ── ۴) اسمبل پیش‌فرض ──────────────────────────────────────────────────
def _dim_along(pn, axis):
    return pn.length if axis == 'x' else pn.width


def _groove_info(pn):
    g = next((h for h in pn.holes if h.kind == 'groove'), None)
    if g is None:
        return None
    ex = g.end_x if g.end_x is not None else g.x
    ey = g.end_y if g.end_y is not None else g.y
    if abs(ex - g.x) >= abs(ey - g.y):
        run, off = 'x', g.y
        c0, c1, L = min(g.x, ex), max(g.x, ex), pn.length
    else:
        run, off = 'y', g.x
        c0, c1, L = min(g.y, ey), max(g.y, ey), pn.width
    return {'run': run, 'off': off, 'c0': c0, 'c1': c1, 'L': L, 'face': str(g.face),
            'g': g}


def _hole_face(pn):
    """صورتِ سوراخ‌های قطعه (۵ یا ۶)."""
    faces = Counter(str(h.face) for h in pn.holes if h.kind != 'groove')
    if faces:
        return faces.most_common(1)[0][0]
    g = next((h for h in pn.holes if h.kind == 'groove'), None)
    return str(g.face) if g is not None else '5'


def _side_frame(pn, left, W, H, D, T):
    """فریم وادار: شیار پشت‌کار جهت عمق (لبهٔ نزدیک شیار = پشت) و بالا
    (انتهای شیار که به لبهٔ قطعه نزدیک‌تر است = بام) را می‌دهد؛ صورت
    سوراخ‌ها (۵ داخلی در km6، ۶ داخلی در دایان۳۲) نرمال را."""
    gi = _groove_info(pn)
    if gi is None:
        u_hat, v_hat = (0.0, 0.0, 1.0), (0.0, 1.0, 0.0)
    else:
        run, off = gi['run'], gi['off']
        off_dim = pn.width if run == 'x' else pn.length
        back_zero = off <= off_dim / 2              # لبهٔ scx=0 = پشت
        top_far = (gi['L'] - gi['c1']) < gi['c0']   # لبهٔ دور = بام
        h_hat = (0.0, 1.0, 0.0) if top_far else (0.0, -1.0, 0.0)
        d_hat = (0.0, 0.0, 1.0) if back_zero else (0.0, 0.0, -1.0)
        if run == 'x':      # scx x = ارتفاع، scx y = عمق
            u_hat, v_hat = h_hat, d_hat
        else:               # scx x = عمق، scx y = ارتفاع
            u_hat, v_hat = d_hat, h_hat
    n6 = (1.0, 0.0, 0.0) if left else (-1.0, 0.0, 0.0)   # به داخل کابینت
    if _hole_face(pn) == '5':                             # صورت ۵ = داخلی → نرمال بیرون
        n6 = (-n6[0], 0.0, 0.0)
    pos = (T / 2 if left else W - T / 2, H / 2, D / 2)
    pn.frame = Frame(pn.name or pn.file_id, pos,
                     _box(u_hat, pn.length, v_hat, pn.width, n6, pn.thickness),
                     u_hat, v_hat, n6)


def _iw_axis(pn, IW):
    if abs(pn.length - IW) <= EPS:
        return 'x'
    if abs(pn.width - IW) <= EPS:
        return 'y'
    return 'x' if abs(pn.length - IW) < abs(pn.width - IW) else 'y'


def _end_channels(pn, iw_axis):
    """کانال‌های روی دو سرِ محور پهنا → مختصات روی محور دیگر (lo = سر scx=0)."""
    other = 'y' if iw_axis == 'x' else 'x'
    lo_face, hi_face = ('4', '3') if iw_axis == 'x' else ('2', '1')
    out = {'lo': [], 'hi': []}
    for h in pn.holes:
        if not _is_channel(h):
            continue
        c = h.y if other == 'y' else h.x
        if str(h.face) == lo_face:
            out['lo'].append(c)
        elif str(h.face) == hi_face:
            out['hi'].append(c)
    return out


def _long_channels(pn, iw_axis):
    """کانال‌های روی دو لبهٔ بلند (لبه‌های موازی پهنا) → مختصات روی پهنا."""
    faces = ('2', '1') if iw_axis == 'x' else ('4', '3')
    return [h.y if iw_axis == 'y' else h.x for h in pn.holes
            if _is_channel(h) and str(h.face) in faces]


def _rows(pn):
    """ردیف‌های پایهٔ Ø10 یک وادار در فضای جهانی: ارتفاع → [عمق]."""
    rows = defaultdict(list)
    for h in pn.holes:
        if _is_pilot(h):
            w = hole_world(pn.frame, h)['world']
            rows[round(w[1])].append(w[2])
    return rows


def _match1(a_vals, b_vals, tol=PASS_TOL_MM):
    """تعداد جفت‌شدن یک‌به‌یکِ دو فهرست عدد (تلورانس میلی‌متر)."""
    pool = list(b_vals)
    n = 0
    for v in a_vals:
        best = None
        for i, w in enumerate(pool):
            if abs(w - v) <= tol and (best is None or abs(w - v) < abs(pool[best] - v)):
                best = i
        if best is not None:
            pool.pop(best)
            n += 1
    return n


def _depth_hat_from_groove(pn, iw_axis):
    """جهت عمق از شیار پشت‌کار: شیار نزدیک scx=0 → scx 0 = پشت (+z)."""
    gi = _groove_info(pn)
    if gi is None or gi['run'] != iw_axis:
        return None
    other = 'y' if iw_axis == 'x' else 'x'
    back_zero = gi['off'] <= _dim_along(pn, other) / 2
    return (0.0, 0.0, 1.0) if back_zero else (0.0, 0.0, -1.0)


def _horiz_frame(pn, iw_axis, iw_flip, other_hat, n6, center):
    iw_hat = (-1.0, 0.0, 0.0) if iw_flip else (1.0, 0.0, 0.0)
    if iw_axis == 'x':      # scx x = پهنا، scx y = محور دیگر
        u_hat, v_hat = iw_hat, other_hat
    else:                   # scx x = محور دیگر، scx y = پهنا
        u_hat, v_hat = other_hat, iw_hat
    pn.frame = Frame(pn.name or pn.file_id, list(center),
                     _box(u_hat, pn.length, v_hat, pn.width, n6, pn.thickness),
                     u_hat, v_hat, n6)


def _score_ends(pn, iw_axis, iw_flip, other_hat, center, kind, rowsL, rowsR, D):
    """جفت‌شدن کانال‌های دو سرِ پهنا با ردیف پایه‌های وادار روبه‌رو."""
    ends = _end_channels(pn, iw_axis)
    other = 'y' if iw_axis == 'x' else 'x'
    h = _dim_along(pn, other)
    score = 0
    lo_rows = rowsL if not iw_flip else rowsR
    hi_rows = rowsR if not iw_flip else rowsL
    for key, rows in (('lo', lo_rows), ('hi', hi_rows)):
        for c in ends[key]:
            if kind == 'depth':
                y, z = center[1], ((D - h) + c if other_hat[2] > 0 else D - c)
            else:
                y, z = (center[1] - h / 2 + c if other_hat[1] > 0
                        else center[1] + h / 2 - c), center[2]
            score += _match1([z], rows.get(round(y), []))
    return score




# ── ۴-ب) جای‌گذاری قطعه‌های افقی با تلاقی سوراخ‌ها ──────────────────────
@dataclass
class Asm:
    """زمینهٔ اسمبل: ابعاد بدنه + ردیف‌های پایهٔ وادارها + جای‌های اشغال‌شده."""
    W: float
    H: float
    D: float
    T: float
    IW: float
    plinth_h: float
    rowsL: dict = field(default_factory=dict)
    rowsR: dict = field(default_factory=dict)
    bottom_pilots: list = field(default_factory=list)   # (x, z) پایه‌های روی کف
    top_pilots: list = field(default_factory=list)      # (x, z) پایه‌های روی سقف
    taken: list = field(default_factory=list)      # مراکز (y, z) اشغال‌شده
    warnings: list = field(default_factory=list)
    left: object = None
    right: object = None
    slides: list = field(default_factory=list)
    hinges: list = field(default_factory=list)


def _score_long(pn, iw, flip, oh, center, asm: Asm):
    """کانال‌های لبهٔ بلند (موازی پهنا) → پایه‌های Ø10 روی صورت کف/سقف.
    لبه‌ای که کانال از آن وارد می‌شود باید روی کف یا سقف بنشیند؛ در حد
    «خرابِ قابل اصلاح» هم امتیاز می‌دهد تا جهتِ درست انتخاب شود."""
    other = 'y' if iw == 'x' else 'x'
    h = _dim_along(pn, other)
    faces = ('2', '1') if iw == 'x' else ('4', '3')
    longs = [hch for hch in pn.holes if _is_channel(hch) and str(hch.face) in faces]
    if not longs:
        return 0
    # لبهٔ کانال‌دار باید روی سطح کف (زیرِ کف = بالای پاسنگ، یا رویِ کف = محل
    # نشستن پشت‌بند) یا زیرِ سقف (پشت‌بند بالا) بنشیند
    bottom_planes = (asm.plinth_h, asm.plinth_h + asm.T)
    top_bottom = asm.H - asm.T
    score = 0
    for hch in longs:
        c_zero = str(hch.face) == faces[0]
        y_edge = (center[1] - h / 2) if (c_zero == (oh[1] > 0)) else (center[1] + h / 2)
        if any(abs(y_edge - bp) <= 2 for bp in bottom_planes):
            pilots = asm.bottom_pilots
        elif abs(y_edge - top_bottom) <= 2:
            pilots = asm.top_pilots
        else:
            continue
        c = hch.y if iw == 'y' else hch.x
        x = (asm.W - c) if flip else c
        if any(abs(x - px) <= SUSPECT_TOL_MM and abs(center[2] - pz) <= PASS_TOL_MM
               for px, pz in pilots):
            score += 1
    return score


def _place_horizontal(asm: Asm, pn: ArcPanel):
    """جهت و جای قطعهٔ افقی از بیشترین تلاقی کانال‌های لبه با پایه‌های وادار.

    خروجی: (center, iw_flip, other_hat, n6, score, anchor)"""
    iw = _iw_axis(pn, asm.IW)
    other = 'y' if iw == 'x' else 'x'
    h = _dim_along(pn, other)
    kind = 'depth' if pn.role in ('bottom', 'top', 'shelf') else 'height'
    g_face = (_groove_info(pn) or {}).get('face')
    if kind == 'depth' and pn.role in ('bottom', 'top'):
        dh = _depth_hat_from_groove(pn, iw)
        other_hats = [dh] if dh else [(0.0, 0.0, 1.0), (0.0, 0.0, -1.0)]
    elif kind == 'depth':
        other_hats = [(0.0, 0.0, 1.0), (0.0, 0.0, -1.0)]
    else:
        other_hats = [(0.0, 1.0, 0.0), (0.0, -1.0, 0.0)]
    # نرمال (فقط نمایشی): صورت سوراخ‌دار به داخل/رو به راننده باز است
    if pn.role == 'bottom':
        n6 = (0.0, 1.0, 0.0) if g_face != '5' else (0.0, -1.0, 0.0)
    elif pn.role == 'top':
        n6 = (0.0, -1.0, 0.0) if g_face != '5' else (0.0, 1.0, 0.0)
    elif pn.role == 'shelf':
        n6 = (0.0, 1.0, 0.0)             # صورت ۵ = زیر طبقه
    elif pn.role == 'post':
        n6 = (0.0, 0.0, -1.0)            # جلو: صورت ۵ = روبه‌رو؛ عقب در فریم نهایی
    else:
        n6 = (0.0, 0.0, -1.0)            # پشت‌بند: صورت ۵ = رو به داخل
    centers = []
    if pn.role == 'bottom':
        centers = [(asm.W / 2, asm.plinth_h + asm.T / 2, asm.D / 2, 'structural')]
    elif pn.role == 'top':
        centers = [(asm.W / 2, asm.H - asm.T / 2, asm.D / 2, 'structural')]
    elif pn.role == 'post':
        ph = asm.plinth_h or h
        centers = [(asm.W / 2, ph / 2, asm.D - asm.T / 2, 'front'),
                   (asm.W / 2, ph / 2, asm.T / 2, 'back')]
    elif pn.role == 'back_rail':
        ends = sorted(_end_channels(pn, iw)['lo'] + _end_channels(pn, iw)['hi'])
        ys = set()
        if len(ends) >= 2:
            span = ends[-1] - ends[0]
            for rows in (asm.rowsL, asm.rowsR):
                back = sorted(y for y, zs in rows.items() if any(z <= 25 for z in zs))
                for a, b in zip(back, back[1:]):
                    if abs((b - a) - span) <= 3:
                        ys.add(round(a - ends[0], 1))
                        ys.add(round(a - (h - ends[-1]), 1))
        centers = [(asm.W / 2, y0 + h / 2, asm.T / 2, 'row') for y0 in ys]
    elif pn.role == 'shelf':
        keys = sorted(set(asm.rowsL) | set(asm.rowsR))
        centers = [(asm.W / 2, y, asm.D - h / 2, 'row') for y in keys]
    best = None
    for center in centers:
        if any(abs(center[1] - t[0]) <= 2 and abs(center[2] - t[1]) <= 2 for t in asm.taken):
            continue
        for flip in (False, True):
            for oh in other_hats:
                s = _score_ends(pn, iw, flip, oh, center, kind, asm.rowsL, asm.rowsR, asm.D)
                s += _score_long(pn, iw, flip, oh, center, asm)
                if best is None or s > best[4]:
                    best = (center, flip, oh, n6, s, center[3])
    if best is None:
        center = centers[0] if centers else (asm.W / 2, asm.plinth_h + asm.T / 2, asm.D / 2, 'structural')
        best = (center, False, other_hats[0], n6, 0, center[3])
    return best


def _apply_horizontal(asm: Asm, pn: ArcPanel, r):
    center, flip, oh, n6, s, anchor = r
    if pn.role == 'post' and anchor == 'back':
        n6 = (0.0, 0.0, 1.0)          # پاسنگ عقب: صورت ۵ = پشت
    _horiz_frame(pn, _iw_axis(pn, asm.IW), flip, oh, n6, center[:3])
    pn.anchor = anchor if s > 0 else anchor + '-guess'
    asm.taken.append((center[1], center[2]))


# ── ۴-ج) جلوها: درب و درب کشو از ردیف لولا/ریل روی وادار ────────────────
def _front_axes(pn, W):
    """(محور پهنا، محور ارتفاع) در scx — بعدِ ≈ پهنای بیرونی بدنه = پهنا."""
    lw, ww = abs(pn.length - W) <= 6, abs(pn.width - W) <= 6
    if lw and not ww:
        return 'x', 'y'
    if ww and not lw:
        return 'y', 'x'
    return ('y', 'x') if pn.width >= pn.length else ('x', 'y')


def _front_h(pn, W):
    w_axis, h_axis = _front_axes(pn, W)
    return _dim_along(pn, h_axis)


def _front_frame(pn, center_y, asm: Asm, up_hat=None, width_hat=None):
    w_axis, h_axis = _front_axes(pn, asm.W)
    up_hat = list(up_hat or (0.0, 1.0, 0.0))
    width_hat = list(width_hat or (1.0, 0.0, 0.0))
    if h_axis == 'x':      # scx x = ارتفاع → u بالا؛ scx y = پهنا → v از چپ
        u_hat, v_hat = up_hat, width_hat
    else:                  # scx x = پهنا؛ scx y = ارتفاع
        u_hat, v_hat = width_hat, up_hat
    cups = [h for h in pn.holes if h.kind == 'drill' and h.dia and h.dia >= 30]
    inner_face = str(cups[0].face) if cups else None
    if inner_face == '5':       # فنجان روی صورت ۵ = صورت داخلی → نرمال به جلو
        n6 = (0.0, 0.0, 1.0)
    elif inner_face == '6':
        n6 = (0.0, 0.0, -1.0)
    else:                       # بدون فنجان: صورت ۵ = جلو
        n6 = (0.0, 0.0, -1.0)
    pn.frame = Frame(pn.name or pn.file_id, (asm.W / 2, center_y, asm.D + asm.T / 2),
                     _box(u_hat, pn.length, v_hat, pn.width, n6, pn.thickness),
                     u_hat, v_hat, n6)


def _mark_rows(pn, D):
    """ردیف‌های علامت Ø2 وادار → (ارتفاع محور ریل کشو، ارتفاع لولا)."""
    by_y = defaultdict(set)
    for h in pn.holes:
        if _is_mark(h):
            w = hole_world(pn.frame, h)['world']
            by_y[round(w[1])].add(round(w[2], 1))
    slides, hinges = [], []
    for y, zs in by_y.items():
        zs = sorted(zs)
        if len(zs) >= 3 and zs[-1] - zs[0] >= 100:
            slides.append(y)
        elif len(zs) >= 2 and max(zs) >= D - 60:
            hinges.append(y)
    # صفحهٔ لولا دو ردیف علامت دارد (±۱۵٫۸۵ دور مرکز) → مرکز لولا
    centers = []
    for y in sorted(hinges):
        if centers and y - centers[-1][-1] <= 40:
            centers[-1].append(y)
        else:
            centers.append([y])
    return sorted(slides), sorted(round(sum(c) / len(c)) for c in centers)


def _door_y0_from_hinges(pn, hinges, asm: Asm):
    """جای درب از جفت‌شدن فنجان‌های لولا با ردیف لولا روی وادار → (y0, up_hat) یا None."""
    cups = [h for h in pn.holes if h.kind == 'drill' and h.dia and h.dia >= 30]
    if not cups or len(hinges) < 2:
        return None
    _, h_axis = _front_axes(pn, asm.W)
    offs = sorted(round(h.x if h_axis == 'x' else h.y, 1) for h in cups)
    hh = sorted(hinges)[:len(offs)]
    if len(hh) < 2:
        return None
    Hh = _front_h(pn, asm.W)
    best = None
    for up in ((0.0, 1.0, 0.0), (0.0, -1.0, 0.0)):
        d = [hh[i] - (offs[i] if up[1] > 0 else Hh - offs[i]) for i in range(len(hh))]
        spread = max(d) - min(d)
        if best is None or spread < best[0]:
            best = (spread, sum(d) / len(d), up)
    if best[0] > 3:
        return None
    return best[1], best[2]


def _free_spans(y0, y1, spans, min_gap=20):
    gaps, cur = [], y0
    for a, b in sorted(spans):
        if a - cur > min_gap:
            gaps.append((cur, a))
        cur = max(cur, b)
    if y1 - cur > min_gap:
        gaps.append((cur, y1))
    return gaps


def _build_fronts(asm: Asm, panels, sides):
    """درب‌های کشو روی محور ریل، درب‌های لولادار روی ردیف لولا، بقیه در شکاف‌ها."""
    slides, hinges = [], []
    for s in sides[:2]:
        a, b = _mark_rows(s, asm.D)
        slides += a
        hinges += b
    slides, hinges = sorted(set(slides)), sorted(set(hinges))
    spans, openings = [], []
    rest = []
    dfronts = sorted((pn for pn in panels if pn.role == 'drawer_front'), key=lambda p: p.file_id)
    for i, pn in enumerate(dfronts):
        h = _front_h(pn, asm.W)
        if i < len(slides):
            yc = slides[i]
            _front_frame(pn, yc, asm)
            pn.anchor = 'slide'
            spans.append((yc - h / 2, yc + h / 2))
            openings.append((yc - h / 2, yc + h / 2))
        else:
            rest.append(pn)
    doors = sorted((pn for pn in panels if pn.role == 'door'), key=lambda p: p.file_id)
    for pn in doors:
        r = _door_y0_from_hinges(pn, hinges, asm)
        if r is None:
            rest.append(pn)
            continue
        y0, up = r
        _front_frame(pn, y0 + _front_h(pn, asm.W) / 2, asm, up_hat=up)
        pn.anchor = 'hinge'
        spans.append((y0, y0 + _front_h(pn, asm.W)))
    if rest:
        gaps = _free_spans(asm.plinth_h, asm.H, spans)
        rest.sort(key=lambda p: p.file_id)
        queue = list(rest)
        for gi, (a, b) in enumerate(gaps):
            cur = a
            while queue:
                h = _front_h(queue[0], asm.W)
                if cur + h > b + 1 and cur > a:
                    break
                pn = queue.pop(0)
                _front_frame(pn, cur + h / 2, asm)
                pn.anchor = 'stack'
                cur += h + 2
        for k, pn in enumerate(queue):      # جا نشد: روی بزرگ‌ترین شکاف/on the floor
            pn.anchor = 'stack'
            if gaps:
                a, b = max(gaps, key=lambda g: g[1] - g[0])
                _front_frame(pn, (a + b) / 2 + k * (_front_h(pn, asm.W) + 2), asm)
                asm.warnings.append(
                    f'«{pn.label or pn.file_id}» در شکاف آزاد جلو جا نشد — روی هم چیده شد')
            else:
                h = _front_h(pn, asm.W)
                _front_frame(pn, asm.H - h / 2 - k * (h + 2), asm)
        if any(pn.anchor == 'stack' for pn in rest):
            asm.warnings.append('چیدمان جلو بدون لنگر لولا/ریل: با ترتیب فایل در شکاف‌های آزاد')
    return openings, slides, hinges


# ── ۴-د) کلاف کشو: دیواره‌ها روی پایه‌های درب کشو، پشت بین دیواره‌ها ─────
def _box_up_hat(pn, default=(0.0, -1.0, 0.0)):
    """جهت scx-x قطعهٔ کلاف: شیار کفهٔ ۳میل نزدیک لبهٔ پایین است → آن لبه = پایین."""
    g = next((h for h in pn.holes if h.kind == 'groove' and h.width
              and h.width <= THIN_GROOVE_W), None)
    if g is None:
        return list(default)
    return (0.0, 1.0, 0.0) if g.x <= pn.length / 2 else (0.0, -1.0, 0.0)


def _pt(frame, cu, cv):
    """نقطهٔ (cu, cv) صفحهٔ میانی قطعه در فضای جهانی."""
    return [frame.pos[i] + (cu - frame.L / 2) * frame.u_hat[i]
            + (cv - frame.Wd / 2) * frame.v_hat[i] for i in range(3)]


def _build_drawer_boxes(asm: Asm, panels):
    fronts = [pn for pn in panels if pn.role == 'drawer_front' and pn.frame is not None]
    pool = sorted((pn for pn in panels if pn.role == 'drawer_box'), key=lambda p: p.file_id)
    used = set()
    unplaced = []
    for fr in fronts:
        w_axis, h_axis = _front_axes(fr, asm.W)
        groups = defaultdict(list)             # جای دیواره روی پهنای درب → ارتفاع‌های پایه
        for h in fr.holes:
            if _is_pilot(h):
                cw = h.x if w_axis == 'x' else h.y
                ch = h.x if h_axis == 'x' else h.y
                groups[round(cw, 1)].append(ch)
        groups = sorted(groups.items(), key=lambda kv: kv[0])
        sides_free = [b for b in pool if id(b) not in used and b.sub == 'side']
        backs_free = [b for b in pool if id(b) not in used and b.sub == 'back']
        if len(groups) < 2 or len(sides_free) < 2:
            unplaced.append(fr)
            continue
        back_hat = _box_up_hat(backs_free[0]) if backs_free else None
        placed = []
        for cw, chs in groups[:2]:
            s = sides_free.pop(0)
            used.add(id(s))
            end = next((h for h in s.holes if _is_channel(h) and str(h.face) in ('1', '2')), None)
            if end is None:
                placed = []
                break
            end_face = str(end.face)
            ch_side = [h.x for h in s.holes if _is_channel(h) and str(h.face) == end_face]
            # scx-x دیواره: ارتفاع؛ جهت آن از شیار کفه (یا هم‌جهت با پشت کلاف)
            up = _box_up_hat(s, back_hat or (0.0, -1.0, 0.0))
            sb = 1.0 if up[1] > 0 else -1.0
            # ارتفاع جهانی پایه‌های روی درب
            cu, cv = ((sum(chs) / len(chs), cw) if h_axis == 'x'
                      else (cw, sum(chs) / len(chs)))
            y_f = _pt(fr.frame, cu, cv)[1]
            ref = y_f - sb * (sum(ch_side) / len(ch_side))     # y جهانیِ لبهٔ x=0 دیواره
            depth_hat = (0.0, 0.0, -1.0) if end_face == '2' else (0.0, 0.0, 1.0)
            center = (fr.frame.pos[0] + (cw - fr.frame.Wd / 2) * fr.frame.v_hat[0]
                      if h_axis == 'x' else fr.frame.pos[0] + (cw - fr.frame.L / 2) * fr.frame.u_hat[0],
                      ref + sb * s.length / 2, asm.D - s.width / 2)
            n6 = (1.0, 0.0, 0.0) if center[0] < asm.W / 2 else (-1.0, 0.0, 0.0)
            s.frame = Frame(s.name or s.file_id, center,
                            _box(up, s.length, depth_hat, s.width, n6, s.thickness),
                            up, depth_hat, n6)
            s.anchor = 'drawer'
            placed.append(s)
        if len(placed) == 2 and backs_free:
            b = backs_free[0]
            used.add(id(b))
            s1, s2 = placed
            # پشت کلاف: scx-x = ارتفاع (۱۵۰)، scx-y = طول (۳۴۰) بین دو دیواره
            up = _box_up_hat(b, (0.0, -1.0, 0.0))
            sb = 1.0 if up[1] > 0 else -1.0
            s_up = (0.0, 1.0, 0.0) if s1.frame.u_hat[1] > 0 else (0.0, -1.0, 0.0)
            # هم‌ارتفاع با دیواره‌ها: لبهٔ x=150 دیواره = پایین ⇒ هم‌جهت با پشت
            y_center = s1.frame.pos[1]
            if (s_up[1] > 0) != (sb > 0):       # جهت‌های ناهمسان: مرکز ارتفاع یکسان می‌ماند
                y_center = s1.frame.pos[1]
            z_back = min(s1.frame.pos[2], s2.frame.pos[2]) - s1.frame.Wd / 2 + asm.T / 2
            b.frame = Frame(b.name or b.file_id,
                            (asm.W / 2, y_center, z_back),
                            _box(up, b.length, (1.0, 0.0, 0.0), b.width, (0.0, 0.0, 1.0), b.thickness),
                            up, (1.0, 0.0, 0.0), (0.0, 0.0, 1.0))
            b.anchor = 'drawer'
    for fr in unplaced:
        asm.warnings.append(
            f'درب کشو «{fr.label or fr.file_id}» پایهٔ کلاف یا دیوارهٔ کلاف ندارد — کلاف شماتیک')
    # کلاف‌های بدون درب: شماتیک کنار محصول
    for b in pool:
        if id(b) not in used:
            b.anchor = 'loose'


# ── ۴-ه) پشت‌کار ۳میل داخل شیار وادار ─────────────────────────────────
def _build_backs(asm: Asm, backs, sides):
    groove = None
    for s in sides[:2]:
        gi = _groove_info(s)
        if gi:
            w0 = hole_world(s.frame, gi['g'])['world']
            g2 = ArcHole('groove', gi['face'], gi['g'].end_x if gi['g'].end_x is not None else gi['g'].x,
                         gi['g'].end_y if gi['g'].end_y is not None else gi['g'].y)
            w1 = hole_world(s.frame, g2)['world']
            groove = (min(w0[1], w1[1]), max(w0[1], w1[1]), w0[2])
            break
    for i, pn in enumerate(backs):
        dims = sorted((pn.length, pn.width), reverse=True)
        h_dim, w_dim = dims[0], dims[1]
        if groove:
            y0, y1, zg = groove
            h = min(h_dim, y1 - y0)
            center = (asm.W / 2, y0 + h / 2, zg - 2 + pn.thickness / 2)
        else:
            h = min(h_dim, asm.H - 2 * asm.T)
            center = (asm.W / 2, asm.T + h / 2, pn.thickness / 2)
        width = min(w_dim, asm.IW + 16) if w_dim <= asm.IW + 16 else asm.IW + 16
        pn.frame = Frame(pn.name or pn.file_id, center, (width, h, pn.thickness),
                         (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))
        pn.anchor = 'groove' if groove else 'guess'


# ── ۴-و) اسمبل کامل ───────────────────────────────────────────────────
def _build_frames(panels, W, H, D, T):
    """فریم جهانی هر قطعه: وادارها با فرض چپ/راستِ بیشترین تلاقی، سپس
    قطعه‌های افقی روی ردیف پایه‌ها، جلوها روی لولا/ریل، کلاف‌ها روی
    درب کشو، پشت‌کار در شیار. خروجی: دهانه‌های کشو (y0, y1)."""
    IW = W - 2 * T
    _LOOSE_CURSOR[0] = 0.0
    posts = [pn for pn in panels if pn.role == 'post']
    plinth_h = min((min(pn.length, pn.width) for pn in posts), default=0.0)
    sides = [pn for pn in panels if pn.role == 'panel_v'][:2]
    if not sides:
        for pn in panels:
            _loose_frame(pn, W, H, D)
        return []
    if len(sides) == 1:
        sides = sides * 2
    # ۱) فرض چپ/راست وادارها
    best = None
    for left_pn, right_pn in ((sides[0], sides[1]), (sides[1], sides[0])):
        _side_frame(left_pn, True, W, H, D, T)
        _side_frame(right_pn, False, W, H, D, T)
        asm = Asm(W, H, D, T, IW, plinth_h, _rows(left_pn), _rows(right_pn))
        total = sum(_place_horizontal(asm, pn)[4] for pn in panels if pn.role in HORZ_ROLES)
        if best is None or total > best[0]:
            best = (total, left_pn, right_pn, asm)
    total, left_pn, right_pn, asm = best
    _side_frame(left_pn, True, W, H, D, T)
    _side_frame(right_pn, False, W, H, D, T)
    asm = Asm(W, H, D, T, IW, plinth_h, _rows(left_pn), _rows(right_pn))
    asm.left, asm.right = left_pn, right_pn
    # ۲) کف و سقف (ساختاری)، سپس پاسنگ/پشت‌بند/طبقهٔ ثابت روی ردیف‌ها
    order = {'bottom': 0, 'top': 1, 'post': 2, 'back_rail': 3, 'shelf': 4}
    horizontals = sorted((pn for pn in panels if pn.role in HORZ_ROLES),
                         key=lambda p: (order[p.role], -len(pn_holes_channels(p)), p.file_id))
    fixed_shelves, floating = [], []
    for pn in horizontals:
        r = _place_horizontal(asm, pn)
        if pn.role == 'shelf' and r[4] == 0:
            floating.append(pn)
            continue
        _apply_horizontal(asm, pn, r)
        if pn.role == 'bottom':
            asm.bottom_pilots = [(round(hole_world(pn.frame, h)['world'][0], 1),
                                  round(hole_world(pn.frame, h)['world'][2], 1))
                                 for h in pn.holes if _is_pilot(h)]
        if pn.role == 'top':
            asm.top_pilots = [(round(hole_world(pn.frame, h)['world'][0], 1),
                               round(hole_world(pn.frame, h)['world'][2], 1))
                              for h in pn.holes if _is_pilot(h)]
        if pn.role == 'shelf':
            fixed_shelves.append(pn)
    _place_floating(asm, floating, fixed_shelves)
    # ۳) جلوها، کلاف‌ها، پشت‌کار
    openings, slides, hinges = _build_fronts(asm, panels, [left_pn, right_pn])
    asm.slides, asm.hinges = slides, hinges
    _build_drawer_boxes(asm, panels)
    _build_backs(asm, [pn for pn in panels if pn.role == 'back'], [left_pn, right_pn])
    for pn in panels:                      # بقیه: کنار محصول روی زمین (نسخهٔ جایگزین نه)
        if pn.frame is None and pn.role != 'alt':
            _loose_frame(pn, W, H, D)
    return openings


def pn_holes_channels(pn):
    return [h for h in pn.holes if _is_channel(h)]


def _place_floating(asm: Asm, floating, fixed_shelves):
    """طبقه‌های شناور: روی ردیف سوزن Ø5 وادار؛ نبود → فاصلهٔ مساوی."""
    pins = set()
    for s_ in (asm.left, asm.right):
        if s_ is None:
            continue
        for h in s_.holes:
            if _is_pin(h):
                pins.add(round(hole_world(s_.frame, h)['world'][1]))
    pins = sorted(pins)
    n = len(floating)
    for i, pn in enumerate(floating):
        iw = _iw_axis(pn, asm.IW)
        other = pn.width if iw == 'x' else pn.length
        if pins:
            k = round((i + 1) * (len(pins) - 1) / (n + 1))
            y, pn.anchor = pins[k], 'pin'
        else:
            y0, y1 = asm.plinth_h + asm.T, asm.H - asm.T
            y = y0 + (y1 - y0) * (i + 1) / (n + 1)
            pn.anchor = 'stack'
            asm.warnings.append('طبقهٔ شناور بدون سوزن روی وادار — فاصلهٔ مساوی موقت')
        _horiz_frame(pn, iw, False, (0.0, 0.0, 1.0), (0.0, 1.0, 0.0),
                     (asm.W / 2, y, asm.D - other / 2))
    _ = fixed_shelves


_LOOSE_CURSOR = [0.0]


def _loose_frame(pn, W, H, D):
    h = min(pn.length, pn.width)
    x = _LOOSE_CURSOR[0]
    _LOOSE_CURSOR[0] += pn.length + 40
    pn.frame = Frame(pn.name or pn.file_id, (W + 40 + x + pn.length / 2, h / 2, D),
                     (pn.length, pn.width, pn.thickness),
                     (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))
    pn.anchor = 'loose'


# ── ۵) اتصال‌ها از تلاقی سوراخ‌ها ─────────────────────────────────────
def build_connections(panels: list[ArcPanel]):
    """پیچ الیت = کانال لبهٔ قطعهٔ اول + پایهٔ Ø10 روی قطعهٔ عمود.

    هر پایه فقط یک‌بار مصرف می‌شود (نزدیک‌ترین جفت اول). فاصلهٔ پایه تا
    محور کانال ≤ PASS_TOL = سالم؛ تا SUSPECT_TOL = خرابِ قابل اصلاح؛ بیشتر
    یا بدون پایه = کانال بی‌پایه.
    خروجی: (اتصال‌ها، کانال‌های بی‌پایه، ردیف‌های پایهٔ آزاد وادارها) —
    ردیف آزاد = ارتفاعی که هیچ پایه‌ای از آن مصرف نشده؛ مبنای «پیشنهاد
    جای‌گذاری نمونهٔ مازاد» در موتور هندسی (مأموریت §۶: پیشنهاد، نه حدس)."""
    active = [pn for pn in panels if pn.frame and pn.role not in ('back', 'alt')]
    world = {id(pn): [hole_world(pn.frame, h) for h in pn.holes] for pn in active}
    cands = []        # (کانال، قطعه، اندیس، فنجان)
    for pn in active:
        for i, ch in enumerate(pn.holes):
            if not _is_channel(ch):
                continue
            hw = world[id(pn)][i]
            base, axis = hw['world'], hw['dir']
            head = None
            for j, hd in enumerate(pn.holes):
                if hd is ch or not (hd.kind == 'drill' and hd.dia
                                    and DIA_HEAD[0] <= hd.dia <= DIA_HEAD[1]):
                    continue
                w2 = world[id(pn)][j]['world']
                d = _point_line_dist(w2, base, axis)
                proj = sum((w2[k] - base[k]) * axis[k] for k in range(3))
                if d <= 12.0 and -80.0 <= proj <= 40.0:
                    head = (j, hd)
                    break
            cands.append([pn, i, ch, head, None, 9e9])
    used_pilots = set()
    remaining = list(cands)
    while remaining:
        # بهترین جفت (کانال، پایهٔ آزاد) با کمترین فاصله
        best = None
        for c in remaining:
            pn, i, ch = c[0], c[1], c[2]
            base, axis = world[id(pn)][i]['world'], world[id(pn)][i]['dir']
            for qb in active:
                if qb is pn:
                    continue
                for j, ph in enumerate(qb.holes):
                    if not _is_pilot(ph) or (id(qb), j) in used_pilots:
                        continue
                    w2 = world[id(qb)][j]['world']
                    d = _point_line_dist(w2, base, axis)
                    proj = sum((w2[k] - base[k]) * axis[k] for k in range(3))
                    if proj < -40 or proj > 90 or d > SUSPECT_TOL_MM:
                        continue
                    if best is None or d < best[0]:
                        best = (d, c, qb, j, ph)
        if best is None:
            break
        d, c, qb, j, ph = best
        used_pilots.add((id(qb), j))
        c[4], c[5] = (qb, j, ph), d
        remaining.remove(c)
    conns, open_channels = [], []
    for pn, i, ch, head, pilot, d in cands:
        if pilot is None:
            open_channels.append(
                f'{pn.label or pn.name}: کانال Ø8 در x={ch.x:g} y={ch.y:g} '
                f'روی صورت {ch.face} — پایهٔ روبه‌رو روی محورش نیست')
            continue
        qb, j, ph = pilot
        ok = d <= PASS_TOL_MM
        conns.append({
            'id': '0',
            'kind': 'confirmat',
            'desc': f'{pn.label or pn.name} ↔ {qb.label or qb.name}',
            'part_a': {'name': pn.name, 'holes': [
                hole_world(pn.frame, ch),
                *([hole_world(pn.frame, head[1])] if head else [])]},
            'part_b': {'name': qb.name, 'holes': [hole_world(qb.frame, ph)]},
            'status': {'dist_mm': round(d, 2), 'ok': ok},
            '_files': (pn.file_id, qb.file_id),
            # اندیس سوراخ‌ها در pn.holes/qb.holes — برای موتور هندسی (r61)؛
            # رفتار استودیو/مانیفست قدیمی تغییری نمی‌کند
            '_ia': i, '_ja': head[0] if head else None, '_ib': j,
        })
    conns.sort(key=lambda c: (c['_files'][0], c['_files'][1],
                              c['part_a']['holes'][0]['y'] if c['part_a']['holes'] else 0))
    for i, c in enumerate(conns, 1):
        c['id'] = str(i)
    # پایه‌های بدون کانال (مانند پیچ از بیرون وادار به کف) — گزارش
    lonely = defaultdict(int)
    used_y = set()
    for pn in active:
        for j, ph in enumerate(pn.holes):
            if not _is_pilot(ph):
                continue
            y = round(hole_world(pn.frame, ph)['world'][1])
            if (id(pn), j) in used_pilots:
                used_y.add(y)          # این ارتفاع مصرف شده
            else:
                lonely[(pn.label or pn.name, y)] += 1
    lonely_rows = [f'{k[0]}: {n} پایهٔ Ø10 در ارتفاع {k[1]} — کانال روبه‌رو ندارد'
                   for k, n in sorted(lonely.items())]
    # ردیف آزاد وادارها: ارتفاعی که ≥۲ پایه دارد ولی هیچ‌کدام مصرف نشده —
    # مبنای «پیشنهاد جای‌گذاری نمونهٔ مازاد» (مأموریت §۶: پیشنهاد، نه حدس)
    side_rows = defaultdict(list)      # y → [z پایه‌ها]
    for pn in active:
        if pn.role != 'panel_v':
            continue
        for y, zs in _rows(pn).items():
            side_rows[y].extend(zs)
    free_rows = []
    for y, zs in sorted(side_rows.items()):
        if y in used_y or len(zs) < 2:
            continue
        free_rows.append({'y': float(y), 'z': float(sum(zs) / len(zs))})
    return conns, open_channels, lonely_rows, free_rows


def _apply_archive_override(panels: list[ArcPanel], conns, override):
    """ویرایش ذخیره‌شدهٔ طراح را روی اتصال‌ها اعمال می‌کند.

    همان قرارداد dayan32: هر شناسهٔ موجود جایگزین، تازه اضافه و غایب حذف
    می‌شود. سوراخ‌ها با مختصات scx همان قطعه می‌آیند."""
    by_name = {pn.name: pn for pn in panels}
    errors = []
    if not isinstance(override, list):
        return conns, ['connections باید آرایه باشد']
    keep = {}
    seen = set()
    for idx, c in enumerate(override, 1):
        if not isinstance(c, dict):
            errors.append(f'اتصال {idx}: باید آبجکت باشد')
            continue
        cid = str(c.get('id') or '').strip()
        if not cid or cid in seen:
            errors.append(f'اتصال {idx}: شناسهٔ نامعتبر/تکراری')
            continue
        seen.add(cid)

        def _holes(side):
            out = []
            for d in ((c.get(side) or {}).get('holes') or []):
                try:
                    out.append(ArcHole(
                        d.get('kind') or 'drill', d.get('face') or '5',
                        d.get('x'), d.get('y'), dia=d.get('dia'),
                        depth=d.get('depth'), z=d.get('z'),
                        width=d.get('width'), end_x=d.get('end_x'),
                        end_y=d.get('end_y')))
                except (TypeError, ValueError):
                    errors.append(f'{cid}: سوراخ نامعتبر')
            return out
        pa = c.get('part_a') or {}
        pb = c.get('part_b') or {}
        keep[cid] = {
            'id': cid,
            'kind': c.get('kind') or 'confirmat',
            'desc': str(c.get('desc') or ''),
            'part_a': {'name': str(pa.get('name') or ''), 'holes': _holes('part_a')},
            'part_b': {'name': str(pb.get('name') or ''), 'holes': _holes('part_b')},
            '_files': ('', ''),
        }
    if errors:
        return conns, errors
    out = []
    for cid, c in keep.items():
        pn = by_name.get(c['part_a']['name'])
        qb = by_name.get(c['part_b']['name'])
        # P0 (اختلاط): هر دو سر اتصال باید قطعه‌ای از مجموعهٔ مجازِ همین
        # محصول باشند — نامِ قطعهٔ محصول دیگر رد می‌شود، نه نمایشِ بی‌سوراخِ
        # «سالم». جابه‌جایی بی‌صدای اتصال هم ممنوع: اتصال ردشده حذف و
        # گزارش می‌شود؛ بقیهٔ اتصال‌های خودکار دست‌نخورده می‌مانند.
        if pn is None or qb is None or not pn.frame or not qb.frame:
            missing = c['part_a']['name'] if pn is None else \
                c['part_b']['name'] if qb is None else \
                f'{c["part_a"]["name"]} / {c["part_b"]["name"]}'
            errors.append(
                f'اتصال {cid}: قطعهٔ «{missing}» در مجموعهٔ مجاز این '
                'محصول نیست (مالکیت فایل ثابت نیست) — اتصال رد شد')
            continue
        holes_a = [hole_world(pn.frame, h) for h in c['part_a']['holes'] if pn and pn.frame]
        holes_b = [hole_world(qb.frame, h) for h in c['part_b']['holes'] if qb and qb.frame]
        cc = dict(c)
        cc['part_a'] = {'name': c['part_a']['name'], 'holes': holes_a}
        cc['part_b'] = {'name': c['part_b']['name'], 'holes': holes_b}
        st = {'dist_mm': None, 'ok': True}
        if holes_a and holes_b:
            ch = next((h for h in holes_a if h['kind'] == 'pocket'), None)
            if ch is not None:
                d = _point_line_dist(holes_b[0]['world'], ch['world'], ch['dir'])
                st = {'dist_mm': round(d, 2), 'ok': d <= PASS_TOL_MM}
        cc['status'] = st
        out.append(cc)
    if errors:
        # اتصال‌های ردشده (خارج از محدوده) گزارش می‌شوند؛ اتصال‌های معتبرِ
        # خودِ طراه اعمال شد — اسمبل خودکار جای آن‌ها را بی‌صدا نمی‌گیرد.
        return out, errors
    out.sort(key=lambda c: int(c['id']) if str(c['id']).isdigit() else 9999)
    for i, c in enumerate(out, 1):
        c['id'] = str(i)
    return out, []


# ── ۶) پیلود استودیو ──────────────────────────────────────────────────
def _select_versions(panels, entries=()):
    """از هر گروهِ (نقش، ابعاد) به تعداد BOM قطعهٔ فیزیکی؛ بقیه نسخهٔ جایگزین.

    تعداد لازم = تعداد ردیف‌های BOM با همان ابعاد (هر نسخهٔ فایل، حتی قدیمی،
    به همان ردیف می‌خورد؛ ملاک ابعاد ردیف BOM است نه اینکه کدام فایل ردیف را
    گرفته باشد)."""
    groups = defaultdict(list)
    for pn in panels:
        if pn.role in ('part', 'alt', 'back'):
            continue
        groups[tuple(sorted((round(pn.length, 1), round(pn.width, 1))))].append(pn)
    notes = []
    for key, group in groups.items():
        n = 0
        for _i, part in entries:
            L, Wd = _part_dims(part)
            if ((abs(L - key[0]) <= 1 and abs(Wd - key[1]) <= 1)
                    or (abs(Wd - key[0]) <= 1 and abs(L - key[1]) <= 1)):
                n += 1
        if not n:
            n = len(group)
        if len(group) > n:
            chosen, alts = _pick_physical(group, n)
            for a in alts:
                a.role, a.role_fa = 'alt', ROLE_FA['alt']
                a.evidence = [f'نسخهٔ جایگزینِ «{chosen[0].file_id}»']
                a.alt_of = chosen[0].file_id
        elif len(group) < n and entries:
            notes.append(f'{len(group)} فایل برای {n} قطعهٔ BOM «{group[0].part_name}» {key[0]:g}×{key[1]:g} — فایل تکرار استفاده شد')
    return notes


def analyze(product):
    """کل خط تولید تحلیل آرشیو — مالکیت پیش از هندسه (P0 اختلاط).

    ۰) مالکیت: تعلق تک‌تک فایل‌ها به «این» محصول تعیین می‌شود
       (resolve_product_archive_files). فقط فایل‌های Included وارد
       مراحل هندسی می‌شوند — فایل مبهم (کاندید ابعادی بدون رابطهٔ
       بارکدی) و خارج از محدوده (بدون هیچ رابطه) و خراب، از تشخیص
       نقش، ابعاد بدنه، فریم‌ها و اتصال‌ها بیرون می‌مانند و در گزارش
       مالکیت با دلیل آورده می‌شوند. تشابه ابعادی هرگز مالکیت نیست.
    ۱) تجزیه → تطبیق → نقش → نسخه‌ها → پشت‌کارهای BOM → نام‌گذاری →
       اسمبل → اتصال‌ها (روی مجموعهٔ مجاز).

    خروجی قطعه‌های خام برای دو مصرف‌کننده:
      - archive_payload: همان رفتار r55 (بعد از این تابع فقط اورراید/گزارش اضافه می‌کند)
      - geometry.core.assemble.blueprint_from_analysis: سند پیش‌نویس موتور هندسی
    بدون فایل → None."""
    files = list_scx()
    if not files:
        return None
    panels = []
    for f in files:
        try:
            panels.append(parse_scx(f))
        except (ValueError, ET.ParseError):
            continue          # فایل خراب — در گزارش مالکیت می‌آید
    from .ownership import resolve_product_archive_files
    own = resolve_product_archive_files(product, panels=panels, files=files)
    # فقط مجموعهٔ مجاز وارد مراحل هندسی می‌شود (Fail Closed)
    panels = [pn for pn in panels if pn.file_id in own['allowed']]
    entries, left_files, left_parts = match_bom(panels, product, ownership=own)
    version_notes = []
    if panels:
        # صحنهٔ خالی (هیچ فایل مالکی — مثلاً محصول بدون بارکدِ آرشیوی):
        # مراحل هندسی اجرا نمی‌شوند؛ گزارش مالکیت صادقانه می‌ماند
        detect_roles(panels)
        version_notes = _select_versions(panels, entries)
    # پشت‌کارهای ۳میل فقط در BOM هستند (فایل scx ندارند)
    thin_parts = []
    for part in left_parts:
        if _part_thick(part) <= 6:
            thin_parts.append(part)
            L, W2 = _part_dims(part)
            panels.append(ArcPanel(
                file_id='', length=L, width=W2, thickness=_part_thick(part),
                part_name=(getattr(part, 'f2', '') or part.name or '').strip(),
                part=part,
                role='back', role_fa=ROLE_FA['back'],
                evidence=['قطعهٔ نازک BOM بدون scx — پشت‌کار داخل شیار وادار'],
                confidence='high', matched_by='bom'))

    # نام یکتا برای هر قطعه: نام BOM + شمارهٔ ترتیب در همان نام
    name_count = Counter(pn.part_name or pn.file_id for pn in panels)
    seen = defaultdict(int)
    for pn in panels:
        base = pn.part_name or pn.file_id
        seen[base] += 1
        pn.name = base if name_count[base] == 1 else f'{base} {fa_num(seen[base])}'
        pn.label = pn.name

    H, D, T, IW, W = _body_dims(panels)
    openings = _build_frames(panels, W, H, D, T)
    conns, open_channels, lonely_rows, free_rows = build_connections(panels)
    return {
        'files': files, 'panels': panels, 'entries': entries,
        'left_files': left_files, 'left_parts': left_parts,
        'thin_parts': thin_parts, 'version_notes': version_notes,
        'ownership': own,
        'W': W, 'H': H, 'D': D, 'T': T, 'IW': IW,
        'openings': openings, 'conns': conns,
        'open_channels': open_channels, 'lonely_rows': lonely_rows,
        'free_rows': free_rows,
    }


def archive_payload(product):
    """پیلود کامل استودیو از آرشیو سوراخکاری؛ بدون فایل → None."""
    an = analyze(product)
    if an is None:
        return None
    panels = an['panels']
    left_files = an['left_files']
    left_parts = an['left_parts']
    thin_parts = an['thin_parts']
    version_notes = an['version_notes']
    W, H, D, T, IW = an['W'], an['H'], an['D'], an['T'], an['IW']
    openings = an['openings']
    conns, open_channels, lonely_rows = (an['conns'], an['open_channels'],
                                         an['lonely_rows'])
    files = an['files']
    override = (product.drill_connections
                if isinstance(product.drill_connections, list) else None)
    override_errors = []
    overridden = False
    if override:
        conns, override_errors = _apply_archive_override(panels, conns, override)
        overridden = True

    # گزارش تحلیل
    warnings = list(version_notes)
    own = an.get('ownership') or {}
    for fid in left_files:
        warnings.append(f'فایل «{fid}» به هیچ قطعهٔ BOM نخورد (بارکد/ابعاد)')
    for p in left_parts:
        if _part_thick(p) > 6:
            warnings.append(f'قطعهٔ BOM «{p.f2 or p.name}» فایل scx ندارد')
    # مالکیت فایل‌ها — دلیلِ درنیامدن هر فایل از هندسه (P0 اختلاط)
    if own:
        for f in own.get('ambiguous') or []:
            cands = '، '.join(
                c.get('name') or c.get('barcode') or ''
                for c in (f.get('candidates') or [])[:3])
            warnings.append(
                f'فایل «{f["file"]}» مبهم است — هم‌اندازهٔ '
                f'{"«" + cands + "»" if cands else "ردیف‌های BOM"} ولی '
                f'رابطهٔ بارکدی/مانیفستی ندارد؛ وارد هندسه نشد. '
                f'{f.get("reason") or ""}')
        for f in own.get('out_of_scope') or []:
            warnings.append(
                f'فایل «{f["file"]}» خارج از محدودهٔ این محصول است — '
                f'وارد هندسه نشد. {f.get("reason") or ""}')
        for f in own.get('corrupt') or []:
            warnings.append(
                f'فایل «{f["file"]}» خراب است — {f.get("reason") or ""}')
    role_warn = []
    for pn in panels:
        hint = _role_of_name(pn.part_name)
        if hint and hint != pn.role and pn.role not in ('part', 'alt'):
            role_warn.append(
                f'«{pn.part_name}»: نام BOM «{ROLE_FA.get(hint, hint)}» می‌گوید ولی هندسه '
                f'«{pn.role_fa}» تشخیص داد — ملاک هندسه بود')
    low = [pn for pn in panels if pn.confidence != 'high' and pn.role not in ('alt',)]
    if low:
        role_warn.append(f'تشخیص از هندسه (بدون نام BOM): {fa_num(len(low))} قطعه')
    for pn in panels:
        if pn.anchor.endswith('-guess') and pn.role in ('back_rail', 'shelf', 'post') \
                or pn.anchor == 'stack' and pn.role in ('door', 'drawer_front', 'shelf'):
            role_warn.append(f'«{pn.label}» بدون لنگر سوراخ — چیدمان پیش‌فرض ({pn.role_fa})')
    # هم‌پوشانی جلوها
    fronts = [pn for pn in panels if pn.role in ('door', 'drawer_front') and pn.frame]
    spans = sorted((pn.frame.pos[1] - pn.frame.size[1] / 2,
                    pn.frame.pos[1] + pn.frame.size[1] / 2, pn.label) for pn in fronts)
    for a, b in zip(spans, spans[1:]):
        if b[0] < a[1] - 1:
            warnings.append(
                f'هم‌پوشانی جلو: «{a[2]}» و «{b[2]}» در ارتفاع {b[0]:g}…{a[1]:g} روی هم می‌افتند')

    panel_list = []
    for pn in panels:
        if pn.role == 'alt':          # نسخهٔ جایگزین فقط در گزارش، نه در صحنه
            continue
        fr = pn.frame
        holes = [hole_world(fr, h) for h in pn.holes] if fr else []
        panel_list.append({
            'name': pn.name, 'label': pn.label, 'file': pn.file_id,
            'role': pn.role, 'role_fa': pn.role_fa,
            'length': pn.length, 'width': pn.width, 'thickness': pn.thickness,
            'pos': fr.pos if fr else [0, 0, 0],
            'size': fr.size if fr else [pn.length, pn.width, pn.thickness],
            'u_hat': fr.u_hat if fr else [1, 0, 0],
            'v_hat': fr.v_hat if fr else [0, 1, 0],
            'n6': fr.n6 if fr else [0, 0, 1],
            'holes': holes,
        })

    bad = [c['id'] for c in conns if not c['status']['ok']]
    report = {
        'source': 'archive',
        'files_found': len(files),
        'ownership': {
            'summary': (own.get('summary') or {}),
            'ambiguous': (own.get('ambiguous') or []),
            'out_of_scope': (own.get('out_of_scope') or []),
            'corrupt': (own.get('corrupt') or []),
            'parts_without_file': (own.get('parts_without_file') or []),
        } if own else {},
        'matched': [{'file': pn.file_id, 'part': pn.part_name,
                     'barcode': pn.barcode, 'role': pn.role_fa,
                     'role_code': pn.role, 'confidence': pn.confidence,
                     'evidence': pn.evidence, 'anchor': pn.anchor,
                     'pos': [round(v, 1) for v in pn.frame.pos] if pn.frame else None}
                    for pn in panels if pn.role != 'alt'],
        'alternates': [{'file': pn.file_id, 'of': pn.alt_of} for pn in panels if pn.role == 'alt'],
        'unmatched_files': left_files,
        'unmatched_parts': [f'{p.f2 or p.name} ({_part_dims(p)[0]:g}×{_part_dims(p)[1]:g})'
                            for p in left_parts],
        'back_parts': [f'{p.f2 or p.name}' for p in thin_parts],
        'role_warnings': role_warn,
        'open_channels': open_channels,
        'lonely_pilots': lonely_rows,
        'openings': [{'y0': o[0], 'y1': o[1]} for o in openings],
        'bounds': {'w': W, 'h': H, 'd': D, 't': T},
    }
    return {
        'ok': True,
        'family': 'archive',
        'fid': f'archive-{product.pk}',
        'bounds': {'w': W, 'h': H, 'd': D},
        'panels': panel_list,
        'connections': conns,
        'status': {'total': len(conns), 'bad': bad, 'bad_count': len(bad)},
        'overridden': overridden,
        'override_errors': override_errors,
        'report': report,
        'warnings': warnings,
    }
