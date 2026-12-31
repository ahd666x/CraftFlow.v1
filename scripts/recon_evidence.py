# -*- coding: utf-8 -*-
"""شواهد تحلیل هندسی (§۲۰) — معادل konj2.obj و نمونه‌های سوراخ‌دار.

konj2.obj پیوست نشده (فقط متن مأموریت)؛ این اسکریپت معادل ساختگیِ
توصیف‌شده را می‌سازد: ۱۴ گروه جعبه‌مانند + ارجاع رأسی بین‌گروهی، بدون
هیچ هندسهٔ سوراخ — و نتیجهٔ صادقانهٔ خط لوله را چاپ می‌کند.
اجرای مستقل:  python scripts/recon_evidence.py  > out.txt
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from geometry.reconstruction import meshio
from geometry.reconstruction.segment import segment
from geometry.reconstruction.features import features
from geometry.reconstruction.fixtures import (box_mesh, obj_text,
                                              panel_with_holes)
from geometry.reconstruction.holes import detect_holes


def konj2_equivalent():
    """۱۴ گروه جعبه (ابعاد کارگاهی) + face ارجاعی به رأس گروه دیگر.

    توصیف مأموریت: «گروه ۳ به رأس ۵ گروه ۱ اشاره می‌کند» — همین رفتار
    با اندیس سراسری صادقانه پشتیبانی می‌شود."""
    groups = []
    x = 0.0
    for i in range(14):
        w = 400 if i % 2 else 288
        v, f = box_mesh(x, 0, 0, 288, w, 16)
        groups.append((f'Mesh {i + 1}', v, f))
        x += 288.5
    text = obj_text(groups, comments=['konj2 equivalent — no holes'])
    # گروه ۱۵: face با اندیس سراسریِ رئوس گروه ۱ (ارجاع بین‌گروهی)
    text += 'g Cross\nf 1 2 3\n'
    return text, len(groups) + 1


def panel_sample():
    v, f = panel_with_holes(600, 400, 16, [(100, 100, 8.0, 16.0),
                                           (500, 300, 5.0, 12.0)])
    return obj_text([('Mesh 1', v, f)])


def run(name, text):
    print(f'══ {name} ══')
    parsed = meshio.parse_obj(text)
    rep = parsed['parse_report']
    print(f'رئوس: {rep["n_vertices"]}؛ وجه‌ها: {rep["n_faces"]}؛ '
          f'گروه‌ها: {rep["n_groups"]}')
    seg = segment(parsed)
    print(f'مؤلفه‌های فیزیکی: {seg["parse_report"]["n_physical"]}')
    for n in seg['parse_report'].get('segment_notes') or []:
        print(' •', n)
    for comp in seg['components']:
        feat = features(comp)
        hd = detect_holes(comp, feat)
        print(f'  گروه {comp["groups"]}: {len(comp["vertices"])} رأس، '
              f'ابعاد {feat["dims_mm"]}، آب‌بند={feat["watertight"]}')
        print(f'    سوراخ: {len(hd["holes"])} — '
              + (', '.join(f'Ø{h["diameter"]}×{h["depth"]}'
                           f'{"عبوری" if h["through"] else "کور"}'
                           for h in hd['holes']) or '—'))
        for n in hd['notes']:
            print('    •', n)
    print()


if __name__ == '__main__':
    text, n = konj2_equivalent()
    run(f'konj2 معادل ساختگی ({n} گروه، فقط جعبه)', text)
    run('تختهٔ سوراخ‌دار (مثبت — عبوری + کور)', panel_sample())
