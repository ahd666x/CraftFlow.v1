# -*- coding: utf-8 -*-
"""آرشیو سوراخکاری — خواندن scxهای واقعی کارگاه + تطبیق با BOM برش +
تشخیص خودکار نقش قطعه‌ها + اسمبل سه‌بعدی با الگوریتم پیش‌فرض.

جریان کار (به درخواست کارگاه):
    ۱) فایل‌های .scx از DR_SOURCE_DIR (آرشیو سوراخکاری، صفحهٔ
       /archive/upload/dr/) خوانده می‌شوند — همان خروجی dr-cut.py.
    ۲) هر فایل به قطعهٔ BOM محصول گره می‌خورد: اول با بارکد (F3 در فایل
       CUT = Part.f3 = شناسهٔ فایل scx)، اگر بارکد نبود با ابعاد
       (طول×عرض در هر دو جهت، ±۱میلی‌متر).
    ۳) نقش هر قطعه از هندسه و ماشین‌کاری تشخیص داده می‌شود — درب (فنجان
       لولا Ø35)، وادار (بلند + شیار پشت‌کار)، کف/سقف (شیار + ۲ پایه)،
       طبقه (افقی بدون شیار)، پاسنگ/پشت‌بند (نوار باریک)، درب کشو
       (۴ پایهٔ گوشه)، کلاف کشو (کانال‌های لبهٔ متعدد)، پشت‌کار
       (ضخامت ≤۶میل). نام قطعه در BOM فقط برای هشدار ناسازگاری است؛
       هندسه ملاک است.
    ۴) چیدمان پیش‌فرض: وادار چپ/راست با تکیه بر جهت شیار (شیار = پشت)،
       کف روی پاسنگ، سقف زیر بلندترین نقطه، طبقه‌ها بین کف و سقف،
       پاسنگ جلو/عقب زیر کف، درب‌ها روی جلو از بالا، درب‌های کشو روی
       ردیف‌های علامت Ø2 کلاف، کلاف‌ها داخل دهانه، پشت‌کار داخل شیار.
    ۵) اتصال‌ها از تلاقی سوراخ‌ها در فضای جهانی: هر پیچ الیت = کانال
       Ø8×35 روی لبهٔ یک قطعه + فنجان Ø15×14 همان قطعه + پایهٔ Ø10 روی
       قطعهٔ عمود. فاصلهٔ پایه تا محور کانال ≤ PASS_TOL = سالم؛ بیش از
       آن = اتصال خراب که طراح در استودیو اصلاح می‌کند.
    ۶) خروجی = همان اسکیمای پیلود drill_studio (panels/connections/
       status) + گزارش تحلیل — استودیو اسمبل بدون تغییر رندر می‌کند.

شناسهٔ اتصال‌ها فقط عددی است (۱، ۲، …) — به درخواست کارگاه.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from django.conf import settings

from .drill_studio import (PASS_TOL_MM, Frame, _point_line_dist, hole_world)
from .drillgen import fa_num

# ── امضای سوراخ‌ها (همهٔ مقادیر میلی‌متر) ──────────────────────────────
DIA_HEAD = (13.0, 18.0)     # فنجان پیچ الیت Ø15×14
DIA_PILOT = (8.0, 12.5)     # پایهٔ Ø10×12 / Ø8
DIA_MARK = 3.0              # علائم Ø2 (لولا/کلاف) — اتصال نیستند
CHANNEL_DEPTH = 25.0        # کانال لبهٔ Ø8×35 و عمیق‌تر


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
    try:
        return float(part.material.thickness or 16)
    except Exception:
        return 16.0


def match_bom(panels: list[ArcPanel], product):
    """گره‌زدن فایل‌های scx به قطعه‌های BOM.

    خروجی: (خروجی‌های جدید match، فایل‌های بدون قطعه، قطعه‌های بدون فایل)"""
    entries = []  # (اندیس، قطعه) — تعداد = quantity در BOM
    for pb in product.bom.select_related('part', 'part__material'):
        for _ in range(int(pb.quantity or 1)):
            entries.append((len(entries), pb.part))
    used = set()
    for pn in panels:
        pn.barcode = ''
        pn.part_name = ''
        pn.part = None
        # ۱) بارکد: Part.f3 = شناسهٔ فایل scx
        hit = None
        for i, part in entries:
            if i in used:
                continue
            f3 = (getattr(part, 'f3', '') or '').strip()
            if f3 and (f3 == pn.file_id or pn.file_id.endswith(f3)
                       or f3.endswith(pn.file_id)):
                hit = (i, part)
                break
        # ۲) ابعاد (±۱میلی‌متر در هر دو جهت)
        if hit is None:
            for i, part in entries:
                if i in used:
                    continue
                L, W = _part_dims(part)
                if not L or not W:
                    continue
                if ((abs(L - pn.length) <= 1 and abs(W - pn.width) <= 1)
                        or (abs(L - pn.width) <= 1 and abs(W - pn.length) <= 1)):
                    hit = (i, part)
                    break
        if hit is not None:
            i, part = hit
            used.add(i)
            pn.barcode = (getattr(part, 'f3', '') or '').strip()
            pn.part_name = (getattr(part, 'f2', '') or part.name or '').strip()
            pn.part = part
    left_files = [pn.file_id for pn in panels if pn.part is None]
    left_parts = [part for i, part in entries if i not in used]
    return entries, left_files, left_parts


# ── ۳) تشخیص نقش ──────────────────────────────────────────────────────
NAME_HINTS = (
    ('وادار', 'panel_v'), ('درب کشو', 'drawer_front'), ('کلاف', 'drawer_box'),
    ('درب', 'door'), ('کف', 'bottom'), ('سقف', 'top'), ('طبقه', 'shelf'),
    ('پاسنگ', 'post'), ('پشت بند', 'post'), ('پشت\u200cبند', 'post'),
    ('پشت کار', 'back'), ('پشت\u200cکار', 'back'),
)

ROLE_FA = {
    'panel_v': 'وادار', 'bottom': 'کف', 'top': 'سقف', 'shelf': 'طبقه',
    'post': 'پاسنگ/پشت‌بند', 'door': 'درب', 'drawer_front': 'درب کشو',
    'drawer_box': 'کلاف کشو', 'back': 'پشت‌کار', 'part': 'قطعه',
}


def _features(pn: ArcPanel) -> dict:
    holes = pn.holes
    return {
        'big': max(pn.length, pn.width),
        'small': min(pn.length, pn.width),
        'cup35': any(h.kind == 'drill' and h.dia and h.dia >= 30 for h in holes),
        'grooves': [h for h in holes if h.kind == 'groove'],
        'g3': any(h.kind == 'groove' and h.width and h.width <= 4.5
                  for h in holes),
        'channels': [h for h in holes if h.kind == 'pocket'
                     and (h.depth or 0) >= CHANNEL_DEPTH],
        'heads': [h for h in holes if h.kind == 'drill' and h.dia
                  and DIA_HEAD[0] <= h.dia <= DIA_HEAD[1]],
        'pilots': [h for h in holes if h.kind == 'drill' and h.dia
                   and DIA_PILOT[0] <= h.dia <= DIA_PILOT[1]],
        'marks': [h for h in holes if h.kind == 'drill' and h.dia
                  and h.dia < DIA_MARK],
        'any_hole': bool([h for h in holes if h.kind != 'groove']),
    }


def detect_roles(panels: list[ArcPanel]):
    """الگوریتم تشخیص و تحلیل: نقش هر قطعه از هندسه + گزارش شواهد."""
    feats = {pn.file_id: _features(pn) for pn in panels}
    # ضخامت کم = پشت‌کار
    for pn in panels:
        f = feats[pn.file_id]
        if pn.thickness <= 6:
            _set(pn, 'back', ['ضخامت ≤ ۶ میلی‌متر'], 'high')
    # فنجان لولا = درب
    for pn in panels:
        if pn.role != 'part':
            continue
        f = feats[pn.file_id]
        if f['cup35']:
            _set(pn, 'door', ['فنجان لولا Ø35'], 'high')
    # وادار: بلند + شیار پشت‌کار
    for pn in panels:
        if pn.role != 'part':
            continue
        f = feats[pn.file_id]
        if f['big'] >= 800 and f['small'] / f['big'] <= 0.35 and f['g3']:
            _set(pn, 'panel_v', [
                f'نسبت ابعاد {f["small"]:g}/{f["big"]:g} + شیار پشت‌کار'], 'high')
    # درب کشو: ۴ پایهٔ گوشه + پهنای هم‌اندازهٔ بدنه (پیش از کف/سقف چک شود)
    inner0 = _modal_inner(panels, feats)
    for pn in panels:
        if pn.role != 'part':
            continue
        f = feats[pn.file_id]
        if len(f['pilots']) >= 4 and 240 <= f['big'] <= 440:
            _set(pn, 'drawer_front', ['۴ پایهٔ Ø10 گوشه‌ای + ارتفاع کشو'], 'med')
    # کلاف کشو: ریل کفهٔ کشو با شیار ۳میل و باریک (پیش از کف/سقف)
    for pn in panels:
        if pn.role != 'part':
            continue
        f = feats[pn.file_id]
        if f['g3'] and f['small'] <= 160:
            _set(pn, 'drawer_box', ['شیار ۳میل روی ریل باریک (کفهٔ کشو)'], 'med')
    # کف/سقف: افقی هم‌اندازهٔ داخل بدنه با شیار ۳میل و ماشین‌کاری کم
    for pn in panels:
        if pn.role != 'part':
            continue
        f = feats[pn.file_id]
        if f['g3'] and f['big'] >= 300 and len(pn.holes) <= 5 \
                and f['small'] / f['big'] > 0.5:
            _set(pn, 'bottom', [
                'شیار پشت‌کار + پایه‌های کم (کف/سقف قابل جابه‌جایی)'], 'med')
    # نوار باریک = پاسنگ/پشت‌بند
    for pn in panels:
        if pn.role != 'part':
            continue
        f = feats[pn.file_id]
        if f['small'] <= 100:
            _set(pn, 'post', ['عرض نوار ≤ ۱۰۰ میلی‌متر'], 'med')
    # کلاف کشو: کانال‌های لبهٔ متعدد، ابعاد کوچک
    for pn in panels:
        if pn.role != 'part':
            continue
        f = feats[pn.file_id]
        if len(f['channels']) >= 2 and f['big'] <= 450:
            _set(pn, 'drawer_box', [f'{len(f["channels"])} کانال لبهٔ Ø8'], 'med')
    # افقی بزرگ بدون شیار: درب (بی‌سوراخ و پهن‌تر از داخل بدنه) یا طبقه
    inner = _modal_inner(panels, feats)
    for pn in panels:
        if pn.role != 'part':
            continue
        f = feats[pn.file_id]
        if f['big'] >= 300 and f['small'] / f['big'] > 0.35:
            if not f['any_hole'] and f['big'] > inner + 8:
                _set(pn, 'door', [
                    f'بی‌سوراخ و پهنای {f["big"]:g} ≈ پهنای کل بدنه '
                    f'({inner + 32:g})'], 'med')
            else:
                _set(pn, 'shelf', [
                    f'افقی {f["big"]:g}×{f["small"]:g} بدون شیار'], 'med')
    # بقیه
    for pn in panels:
        if pn.role == 'part':
            _set(pn, 'part', ['بدون امضای شناخته‌شده'], 'low')
    # bottom در گروه دوتایی: یکی کف، دیگری سقف؛ مازاد طبقه می‌شود
    bottoms = [pn for pn in panels if pn.role == 'bottom']
    if len(bottoms) >= 2:
        ordered = sorted(bottoms, key=lambda x: x.file_id)
        _set(ordered[0], 'bottom', ordered[0].evidence + ['نیم‌جفت کف/سقف'],
             ordered[0].confidence)
        _set(ordered[1], 'top', ordered[1].evidence + ['نیم‌جفت کف/سقف'],
             ordered[1].confidence)
        for pn in ordered[2:]:
            _set(pn, 'shelf', pn.evidence + ['قطعهٔ اضافهٔ گروه کف/سقف'], 'med')
    # پاسنگ در گروه >۲: بقیه پشت‌بند می‌شوند
    posts = [pn for pn in panels if pn.role == 'post']
    if len(posts) > 2:
        for pn in posts[2:]:
            _set(pn, 'post', pn.evidence + ['نوار عمودی پشت'], 'med')
    # سانیتا: نقش‌های پشت‌کار از BOM هم می‌آیند (پایین‌تر در payload)
    return feats


def _set(pn: ArcPanel, role, evidence, confidence):
    pn.role = role
    pn.role_fa = ROLE_FA.get(role, 'قطعه')
    pn.evidence = list(evidence)
    pn.confidence = confidence


def _modal_inner(panels, feats) -> float:
    """پهنای داخل بدنه = مدِ طولِ قطعه‌های افقی (کف/طبقه)."""
    cand = [feats[pn.file_id]['big'] for pn in panels
            if feats[pn.file_id]['small'] / feats[pn.file_id]['big'] > 0.3
            and 200 <= feats[pn.file_id]['big'] <= 1200]
    if not cand:
        return 400.0
    return Counter(round(c) for c in cand).most_common(1)[0][0]


def _role_of_name(name: str) -> str | None:
    low = (name or '').lower()
    for key, role in NAME_HINTS:
        if key in low:
            return role
    return None


# ── ۴) چیدمان پیش‌فرض ─────────────────────────────────────────────────
def _build_frames(panels: list[ArcPanel], W, H, D, T):
    """فریم جهانی هر قطعه با الگوریتم پیش‌فرض بدنهٔ کابینت."""
    sides = [pn for pn in panels if pn.role == 'panel_v']
    # وادار چپ: شیار نزدیک scx-x=0 (u به جلو)؛ راست: شیار نزدیک x=L (u به عقب)
    for pn in sides:
        g = next((h for h in pn.holes if h.kind == 'groove'), None)
        gx = (g.x if g else pn.length / 2)
        from_back = gx <= pn.length / 2
        if from_back:
            u_hat, n6 = (0.0, 0.0, 1.0), (-1.0, 0.0, 0.0)
        else:
            u_hat, n6 = (0.0, 0.0, -1.0), (1.0, 0.0, 0.0)
        pn.frame = Frame(pn.name, (T / 2 if from_back else W - T / 2,
                                   H / 2, D / 2), (T, pn.width, pn.length),
                         u_hat, (0.0, 1.0, 0.0), n6)

    posts = [pn for pn in panels if pn.role == 'post']
    fronts = [pn for pn in panels if pn.role in ('door', 'drawer_front')]

    # پاسنگ جلو/عقب زیر کف؛ نوارهای بیشتر = پشت‌بند عمودی پشت
    plinth = max((min(pn.length, pn.width) for pn in posts), default=0) or T
    for i, pn in enumerate(posts[:2]):
        z = D - T / 2 if i == 0 else T / 2
        pn.frame = Frame(pn.name, (W / 2, plinth / 2, z),
                         (pn.width, pn.length, pn.thickness),
                         (0.0, -1.0, 0.0), (1.0, 0.0, 0.0), (0.0, 0.0, -1.0))
    for j, pn in enumerate(posts[2:]):
        n = max(len(posts) - 2, 1)
        zc = T + (D - 2 * T) * (j + 0.5) / n
        pn.frame = Frame(pn.name, (W / 2, plinth + (H - plinth) / 2, zc),
                         (pn.length, pn.width, pn.thickness),
                         (0.0, 1.0, 0.0), (1.0, 0.0, 0.0), (0.0, 0.0, -1.0))

    # کف/سقف: جهت v با شیار (شیار = پشت) لنگر می‌شود
    y_bot = plinth + T / 2
    y_top = H - T / 2
    for pn in panels:
        if pn.role == 'bottom':
            _horiz_frame(pn, (W / 2, y_bot, D / 2), (pn.length, T, pn.width))
        elif pn.role == 'top':
            _horiz_frame(pn, (W / 2, y_top, D / 2), (pn.length, T, pn.width))

    # طبقه‌ها: بین کف و سقف، موقتاً فاصلهٔ مساوی (در گزارش اعلام می‌شود)
    shelves = [pn for pn in panels if pn.role == 'shelf']
    span0, span1 = y_bot + T, y_top - T
    n = max(len(shelves), 1)
    for i, pn in enumerate(shelves):
        yc = span0 + (span1 - span0) * (i + 1) / (n + 1)
        _horiz_frame(pn, (W / 2, yc, D / 2), (pn.length, T, pn.width))

    # جلوها: دهانهٔ کشو از ردیف علامت Ø2 وادار؛ درب‌ها از بالا پر می‌شوند.
    # جهت محورها: بُعدی که ≈ پهنای کل بدنه (W) است روی x می‌افتد.
    openings = _drawer_openings(sides, plinth)
    dfronts = [pn for pn in fronts if pn.role == 'drawer_front']
    doors = [pn for pn in fronts if pn.role == 'door']
    for i, pn in enumerate(sorted(dfronts, key=lambda x: x.file_id)):
        if i < len(openings):
            y0, y1 = openings[i]
        else:
            y0, y1 = openings[-1] if openings else (plinth, plinth + pn.width)
            y0, y1 = y1, y1 + pn.width
        yc = (y0 + y1) / 2
        _front_frame(pn, (W / 2, yc, D + T / 2), W)
    y_cursor = H
    for pn in sorted(doors, key=lambda x: x.file_id):
        yc = y_cursor - pn.width / 2
        y_cursor -= pn.width + 2
        _front_frame(pn, (W / 2, yc, D + T / 2), W)

    # کلاف کشو: داخل دهانه‌ها پشت درب کشو (چیدمان موقت/شماتیک، پله‌ای در z)
    boxes = [pn for pn in panels if pn.role == 'drawer_box']
    for i, pn in enumerate(sorted(boxes, key=lambda x: x.file_id)):
        op = openings[i % len(openings)] if openings else (plinth, plinth + 300)
        yc = (op[0] + op[1]) / 2
        layer = i // max(len(openings), 1)
        zc = D - 60 - (layer % 4) * 90
        if i % 2 == 0:   # تخت افقی (کف/پشت کلاف کشو)
            pn.frame = Frame(pn.name, (W / 2, yc, zc),
                             (pn.width, pn.thickness, pn.length),
                             (1.0, 0.0, 0.0), (0.0, 0.0, -1.0), (0.0, 1.0, 0.0))
        else:            # عمودی (دیف دیوارهٔ کلاف)
            side = 1 if (i // 2) % 2 == 0 else -1
            pn.frame = Frame(pn.name,
                             (W / 2 + side * (W / 2 - pn.thickness / 2 - 8),
                              yc, zc),
                             (pn.thickness, pn.width, pn.length),
                             (0.0, 1.0, 0.0), (0.0, 0.0, -1.0),
                             (-side, 0.0, 0.0))

    # پشت‌کار: داخل شیار ۳میل (محور z از شیار وادار)
    backs = [pn for pn in panels if pn.role == 'back']
    gy = _groove_span(sides, plinth, H)
    for pn in backs:
        t = pn.thickness
        pn.frame = Frame(pn.name, (W / 2, (gy[0] + gy[1]) / 2, 18.0 + t / 2),
                         (pn.length, pn.width, t),
                         (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))

    # بقیه: کنار محصول روی زمین (قطعهٔ تشخیص‌نشده)
    x_cursor = 0.0
    for pn in panels:
        if pn.frame is None:
            h = min(pn.length, pn.width)
            pn.frame = Frame(pn.name, (x_cursor + pn.length / 2, h / 2, D + 120),
                             (pn.length, pn.width, pn.thickness),
                             (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))
            x_cursor += pn.length + 40
    return openings


def _front_frame(pn: ArcPanel, pos, W):
    """فریم جلو (درب/درب کشو): بُعدِ ≈ پهنای بدنه روی x، بقیه ارتفاع (y).
    size = گسترهٔ جهانی (x، y، z) — با جهت محورها هم‌راستاست."""
    if abs(pn.length - W) <= 5:
        # scx Length ≈ پهنای بدنه → روی x؛ scx Width = ارتفاع روی y
        u_hat, v_hat = (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)
        size = (pn.length, pn.width, pn.thickness)
    else:
        # scx Width ≈ پهنای بدنه → روی x؛ scx Length = ارتفاع روی y
        u_hat, v_hat = (0.0, 1.0, 0.0), (1.0, 0.0, 0.0)
        size = (pn.width, pn.length, pn.thickness)
    pn.frame = Frame(pn.name, pos, size, u_hat, v_hat, (0.0, 0.0, -1.0))


def _horiz_frame(pn: ArcPanel, pos, size):
    """فریم قطعهٔ افقی؛ شیار (اگر هست) به سمت پشت (z=0) لنگر می‌شود."""
    g = next((h for h in pn.holes if h.kind == 'groove'), None)
    if g is None:
        v_hat = (0.0, 0.0, 1.0)
    else:
        gy = g.y if g.end_y is None else (g.y + g.end_y) / 2
        v_hat = (0.0, 0.0, 1.0) if gy <= pn.width / 2 else (0.0, 0.0, -1.0)
    pn.frame = Frame(pn.name, pos, size, (1.0, 0.0, 0.0), v_hat, (0.0, 1.0, 0.0))


def _drawer_openings(sides, plinth):
    """دهانهٔ کشوها از ردیف علامت Ø2 (کلاف) روی وادارها — هر ردیف یک ریل."""
    rows = []
    for pn in sides:
        by_y = defaultdict(list)
        for h in pn.holes:
            if h.kind == 'drill' and h.dia and h.dia < DIA_MARK:
                by_y[round(h.y, 1)].append(h)
        rows += sorted(by_y)
    rows = sorted(set(rows))
    openings = []
    for i, r in enumerate(rows):
        y0 = r
        y1 = rows[i + 1] if i + 1 < len(rows) else r + 295.5
        openings.append((y0, y1))
    if not openings:
        openings.append((plinth, plinth + 295.5))
    return openings


def _groove_span(sides, plinth, H):
    """بازهٔ ارتفاعی شیار پشت‌کار از وادارها؛ نبود = تقریبی."""
    y0, y1 = plinth + T_DEF, H - T_DEF
    for pn in sides:
        g = next((h for h in pn.holes if h.kind == 'groove'), None)
        if g is not None:
            ys = [g.y] + ([g.end_y] if g.end_y is not None else [])
            lo, hi = min(ys), max(ys)
            # وادار v به بالا است؛ مختصات scx مستقیم ارتفاع جهانی
            if abs(hi - lo) > H / 2:
                lo, hi = hi, lo
            y0, y1 = lo, hi
            break
    return (y0, y1)


T_DEF = 16.0


# ── ۵) اتصال‌ها از تلاقی سوراخ‌ها ─────────────────────────────────────
SUSPECT_TOL_MM = 25.0    # بالاتر از این لقی، کانال «بی‌پایه» حساب می‌شود
BODY_ROLES = ('panel_v', 'bottom', 'top', 'post')


def build_connections(panels: list[ArcPanel]):
    """پیدا کردن اتصال‌های پیچ الیت از هندسهٔ جهانی + وضعیت جفت‌شدن.

    فقط قطعه‌های بدنه با جای ثابت (وادار/کف/سقف/پاسنگ) که لنگرشان از
    شیار/چیدمان پیش‌فرض قطعی است، در تطبیق سوراخ می‌آیند؛ طبقه/کشو/کلاف
    چیدمان شماتیک دارند و تطبیقشان بی‌معناست.

    کانال لبهٔ Ø8×35 قطعهٔ اول + فنجان Ø15 همان قطعه (نزدیک محور کانال) =
    دو سر پیچ؛ پایهٔ Ø10 روی قطعهٔ دیگر باید روی محور کانال باشد:
    فاصلهٔ ≤ PASS_TOL = سالم؛ تا SUSPECT_TOL = خراب (در استودیو اصلاح
    می‌شود)؛ بیشتر = کانال بی‌پایه (گزارش هشدار)."""
    conns = []
    open_channels = []
    world = {pn.name: [hole_world(pn.frame, h) for h in pn.holes]
             for pn in panels if pn.frame}
    body = [pn for pn in panels if pn.frame and pn.role in BODY_ROLES]
    for pn in body:
        for i, ch in enumerate(pn.holes):
            if ch.kind != 'pocket' or (ch.depth or 0) < CHANNEL_DEPTH:
                continue
            hw = world[pn.name][i]
            base = hw['world']
            axis = hw['dir']
            # فنجان Ø15 همان قطعه نزدیک محور کانال = سرِ پیچ
            head = None
            for j, hd in enumerate(pn.holes):
                if hd is ch or hd.kind != 'drill' or not hd.dia \
                        or not (DIA_HEAD[0] <= hd.dia <= DIA_HEAD[1]):
                    continue
                w2 = world[pn.name][j]['world']
                d = _point_line_dist(w2, base, axis)
                proj = sum((w2[k] - base[k]) * axis[k] for k in range(3))
                if d <= 12.0 and -80.0 <= proj <= 40.0:
                    head = (j, hd, w2)
                    break
            # پایه روی محور کانال در قطعهٔ دیگر
            best = None
            for qb in body:
                if qb is pn:
                    continue
                for j, ph in enumerate(qb.holes):
                    if ph.kind != 'drill' or not ph.dia \
                            or not (DIA_PILOT[0] <= ph.dia <= DIA_PILOT[1]):
                        continue
                    w2 = world[qb.name][j]['world']
                    d = _point_line_dist(w2, base, axis)
                    proj = sum((w2[k] - base[k]) * axis[k] for k in range(3))
                    if proj < -40 or proj > 90:
                        continue
                    if best is None or d < best[0]:
                        best = (d, qb, j, ph, w2)
            if best is None or best[0] > SUSPECT_TOL_MM:
                open_channels.append(
                    f'{pn.label}: کانال Ø8 در x={ch.x:g} y={ch.y:g} '
                    f'روی صورت {ch.face} — پایهٔ روبه‌رو روی محورش نیست')
                continue
            dist, qb, j, ph, w2 = best
            ok = dist <= PASS_TOL_MM
            desc = f'{pn.label or pn.name} ↔ {qb.label or qb.name}'
            conns.append({
                'id': str(len(conns) + 1),
                'kind': 'confirmat',
                'desc': desc,
                'part_a': {'name': pn.name, 'holes': [
                    hole_world(pn.frame, ch),
                    *([hole_world(pn.frame, head[1])] if head else [])]},
                'part_b': {'name': qb.name,
                           'holes': [hole_world(qb.frame, ph)]},
                'status': {'dist_mm': round(dist, 2), 'ok': ok},
                '_files': (pn.file_id, qb.file_id),
            })
    conns.sort(key=lambda c: (c['_files'][0], c['_files'][1],
                              c['part_a']['holes'][0]['y'] if c['part_a']['holes'] else 0))
    for i, c in enumerate(conns, 1):
        c['id'] = str(i)
    return conns, open_channels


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
            'part_a': {'name': str(pa.get('name') or ''),
                       'holes': _holes('part_a')},
            'part_b': {'name': str(pb.get('name') or ''),
                       'holes': _holes('part_b')},
            '_files': ('', ''),
        }
    if errors:
        return conns, errors
    out = []
    for cid, c in keep.items():
        pn = by_name.get(c['part_a']['name'])
        qb = by_name.get(c['part_b']['name'])
        holes_a = [hole_world(pn.frame, h) for h in c['part_a']['holes']
                   if pn and pn.frame]
        holes_b = [hole_world(qb.frame, h) for h in c['part_b']['holes']
                   if qb and qb.frame]
        cc = dict(c)
        cc['part_a'] = {'name': c['part_a']['name'], 'holes': holes_a}
        cc['part_b'] = {'name': c['part_b']['name'], 'holes': holes_b}
        st = {'dist_mm': None, 'ok': True}
        if holes_a and holes_b:
            ch = next((h for h in holes_a if h['kind'] == 'pocket'), None)
            if ch is not None:
                d = _point_line_dist(holes_b[0]['world'], ch['world'],
                                     ch['dir'])
                st = {'dist_mm': round(d, 2), 'ok': d <= PASS_TOL_MM}
        cc['status'] = st
        out.append(cc)
    out.sort(key=lambda c: int(c['id']) if str(c['id']).isdigit() else 9999)
    for i, c in enumerate(out, 1):
        c['id'] = str(i)
    return out, []


# ── ۶) پیلود استودیو ──────────────────────────────────────────────────
def archive_payload(product):
    """پیلود کامل استودیو از آرشیو سوراخکاری؛ بدون فایل → None."""
    files = list_scx()
    if not files:
        return None
    panels = []
    for f in files:
        try:
            panels.append(parse_scx(f))
        except (ValueError, ET.ParseError):
            continue
    if not panels:
        return None
    entries, left_files, left_parts = match_bom(panels, product)
    detect_roles(panels)
    # پشت‌کارهای ۳میل فقط در BOM هستند (فایل scx ندارند) — از BOM اضافه می‌شوند
    for part in left_parts:
        if _part_thick(part) <= 6:
            L, W2 = _part_dims(part)
            panels.append(ArcPanel(
                file_id='', length=L, width=W2,
                thickness=_part_thick(part),
                part_name=(getattr(part, 'f2', '') or part.name or '').strip(),
                role='back', role_fa=ROLE_FA['back'],
                evidence=['قطعهٔ نازک BOM بدون scx — پشت‌کار ۳میل داخل شیار'],
                confidence='high'))

    # نام یکتا برای هر قطعه: نام BOM + شمارهٔ ترتیب در همان نام
    name_count = Counter(pn.part_name or pn.file_id for pn in panels)
    seen = defaultdict(int)
    for pn in panels:
        base = pn.part_name or pn.file_id
        seen[base] += 1
        pn.name = base if name_count[base] == 1 else \
            f'{base} {fa_num(seen[base])}'
        pn.label = pn.name

    T = Counter(pn.thickness for pn in panels).most_common(1)[0][0]
    sides = [pn for pn in panels if pn.role == 'panel_v']
    H = max((max(pn.length, pn.width) for pn in sides), default=1800.0)
    D = max((min(pn.length, pn.width) for pn in sides), default=400.0)
    inner = _modal_inner(panels, {pn.file_id: _features(pn) for pn in panels})
    W = inner + 2 * T
    openings = _build_frames(panels, W, H, D, T)

    conns, open_channels = build_connections(panels)
    override = (product.drill_connections
                if isinstance(product.drill_connections, list) else None)
    override_errors = []
    overridden = False
    if override:
        conns, override_errors = _apply_archive_override(panels, conns, override)
        overridden = True

    # گزارش تحلیل
    warnings = []
    for fid in left_files:
        warnings.append(f'فایل «{fid}» به هیچ قطعهٔ BOM نخورد (بارکد/ابعاد)')
    thin_parts = []
    for p in left_parts:
        if _part_thick(p) <= 6:
            thin_parts.append(p)
        else:
            warnings.append(f'قطعهٔ BOM «{p.f2 or p.name}» فایل scx ندارد')
    role_warn = []
    for pn in panels:
        hint = _role_of_name(pn.part_name)
        if hint and hint != pn.role and pn.role != 'part':
            role_warn.append(
                f'«{pn.part_name}»: نام BOM نقش {ROLE_FA[hint]} می‌گوید ولی '
                f'هندسه {pn.role_fa} تشخیص داد — ملاک هندسه بود')
        if pn.confidence != 'high':
            role_warn.append(
                f'«{pn.label}» → {pn.role_fa} (اطمینان {pn.confidence}): '
                + '؛ '.join(pn.evidence))
    # هم‌پوشانی جلوها
    fronts = [pn for pn in panels if pn.role in ('door', 'drawer_front')
              and pn.frame]
    spans = sorted((pn.frame.pos[1] - pn.frame.size[1] / 2,
                    pn.frame.pos[1] + pn.frame.size[1] / 2, pn.label)
                   for pn in fronts)
    for a, b in zip(spans, spans[1:]):
        if b[0] < a[1] - 1:
            warnings.append(
                f'هم‌پوشانی جلو: «{a[2]}» و «{b[2]}» در ارتفاع '
                f'{b[0]:g}…{a[1]:g} روی هم می‌افتند')
    if any(pn.role == 'shelf' for pn in panels):
        role_warn.append('طبقه‌ها موقتاً با فاصلهٔ مساوی چیده شدند — '
                         'از ردیف پایهٔ وادار در استودیو تنظیم کن')

    panel_list = []
    for pn in panels:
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
        'matched': [{'file': pn.file_id, 'part': pn.part_name,
                     'barcode': pn.barcode, 'role': pn.role_fa,
                     'role_code': pn.role, 'confidence': pn.confidence,
                     'evidence': pn.evidence} for pn in panels],
        'unmatched_files': left_files,
        'unmatched_parts': [f'{p.f2 or p.name} ({_part_dims(p)[0]:g}×'
                            f'{_part_dims(p)[1]:g})' for p in left_parts],
        'back_parts': [f'{p.f2 or p.name}' for p in thin_parts],
        'role_warnings': role_warn,
        'open_channels': open_channels,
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
