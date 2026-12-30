# -*- coding: utf-8 -*-
"""فیکسچر نقشهٔ کابینت دستی — آزمون کامل هستهٔ فاز ۱.

ساختار (هم‌خوان با کمد کارگاهی): دو وادار + کف + طبقهٔ ثابت (با ۴ اتصال
الیت) + دو طبقهٔ شناور چندنمونه‌ای + طبقهٔ مرجع + درب + یک قطعهٔ بی‌لنگر.

عددهای کلیدی (پیش‌محاسبه‌شده با دست برای راستی‌آزمایی تست‌ها):
  پیش‌فرض W=320 H=2000 D=600 T=16 plinth=60 shelf1_y=484 shelf2_y=1200
  وادار چپ pos=(8, 1000, 300) size=(16, 2000, 600)
  کف       pos=(160, 68, 300) size=(288, 16, 600)
  طبقهٔ ۱  pos=(160, 484, 310) size=(288, 16, 580)
  درب      pos=(160, 1030, 608) size=(320, 1940, 16)
  هر ۴ اتصال dist = 0 (خط محور کانال از پایه می‌گذرد)
"""

from __future__ import annotations


def cabinet(all_approved=False):
    """نقشهٔ سالم کامل — هر پنج وضعیت سوراخ و هر شش لنگر را می‌پوشاند.

    all_approved=True: وضعیت همهٔ قطعه‌ها/اتصال‌ها/سوراخ‌ها «approved» می‌شود —
    برای تست‌های چرخهٔ نسخه (§۱۲: تأیید با آیتم مبهم ممکن نیست). پیش‌فرض
    False تا ویرایشگر فهرست آیتم‌های مبهم را ببیند."""
    def side_holes(sides):
        # سوراخ‌های وادار: پایه‌ها روی صورت داخلی (۶)
        holes = [
            # ثابت: هرگز با تغییر اندازه نمی‌جنبد
            {'k': 'h_fix_bot', 'kind': 'drill', 'face': '6',
             'x': 35, 'y': 50, 'dia': 10, 'depth': 12, 'rule': 'fixed'},
            # وابسته به اتصال: مختصات x از coord اتصال می‌آید
            {'k': 'h_shelf1', 'kind': 'drill', 'face': '6',
             'x': 'shelf1_y', 'y': 37, 'dia': 10, 'depth': 12,
             'rule': 'joint', 'ref': {'joint': 'j1' if sides == 'l' else 'j2',
                                      'axis': 'y'}},
            {'k': 'h_bot', 'kind': 'drill', 'face': '6',
             'x': 'plinth + thick/2', 'y': 50, 'dia': 10, 'depth': 12,
             'rule': 'joint', 'ref': {'joint': 'j3' if sides == 'l' else 'j4',
                                      'axis': 'y'}},
            # شیار پشت‌کار: وابسته به لبهٔ تهِ v (پشت)
            {'k': 'g_back', 'kind': 'groove', 'face': '6',
             'x': 'plinth + thick', 'y': 0, 'end_x': 'H - thick', 'end_y': 'D - 20',
             'width': 4, 'depth': 10,
             'rule': 'edge', 'ref': {'edge': '1', 'dist': 20}},
        ]
        return holes

    doc = {
        'schema_version': 1,
        'units': 'mm',
        'params': [
            {'key': 'W', 'label': 'پهنا', 'expr': 320, 'min': 150,
             'max': 3200, 'body': 'W'},
            # r87 (ایراد ۷ بازبینی): گرهٔ تأیید، حل در حالت‌های مرزی و
            # گوشه‌های ترکیبی را هم می‌خواهد — کمینهٔ H باید جای همهٔ
            # طبقه‌ها (شامل shelf3 در ۱۸۰۰) را داشته باشد؛ کمینهٔ ناسازگار
            # یعنی نقشهٔ سالمِ به‌ظاهر که در اندازهٔ سفارشی مشتری می‌شکند.
            {'key': 'H', 'label': 'ارتفاع', 'expr': 2000, 'min': 1900,
             'max': 3200, 'body': 'H'},
            {'key': 'D', 'label': 'عمق', 'expr': 600, 'min': 150,
             'max': 1200, 'body': 'D'},
            {'key': 'thick', 'label': 'ضخامت ورق', 'expr': 16, 'min': 8, 'max': 25},
            {'key': 'plinth', 'label': 'ارتفاع پاسنگ', 'expr': 60,
             'min': 0, 'max': 200},
            {'key': 'shelf1_y', 'label': 'ارتفاع طبقهٔ ثابت', 'expr': 484,
             'min': 100, 'max': 'H - 100'},
            {'key': 'shelf2_y', 'label': 'شروع طبقه‌های شناور', 'expr': 1200,
             'min': 100, 'max': 'H - 400'},
        ],
        'parts': [
            {'id': 'p_side_l', 'name': 'وادار چپ', 'role': 'panel_v',
             'size': {'L': 'H', 'Wd': 'D', 'T': 'thick'},
             'anchor': {'kind': 'side', 'side': 'left'},
             'source': {'kind': 'bom'}, 'barcode': 'x600.0.2.L',
             'status': 'approved', 'holes': side_holes('l')},
            {'id': 'p_side_r', 'name': 'وادار راست', 'role': 'panel_v',
             'size': {'L': 'H', 'Wd': 'D', 'T': 'thick'},
             'anchor': {'kind': 'side', 'side': 'right'},
             'source': {'kind': 'bom'}, 'barcode': 'x600.0.2.R',
             'status': 'approved', 'holes': side_holes('r')},
            {'id': 'p_bottom', 'name': 'کف', 'role': 'bottom',
             'size': {'L': 'D', 'Wd': 'W - 2*thick', 'T': 'thick'},
             'anchor': {'kind': 'joint',
                        'joint': {'id': 'j3', 'axis': 'y'},
                        'pos': {'x': 'W/2', 'z': 'D/2'}},
             'orient': {'u': [0, 0, -1], 'v': [1, 0, 0], 'n6': [0, 1, 0]},
             'source': {'kind': 'bom'}, 'status': 'approved',
             'holes': [
                 # کانال‌های لبهٔ راست/چپ کف — پهنای کف وابسته به لبه
                 {'k': 'h_ch_l', 'kind': 'pocket', 'face': '2',
                  'x': 50, 'y': 0, 'z': 'thick/2', 'dia': 8, 'depth': 35,
                  'rule': 'edge', 'ref': {'edge': '2', 'dist': 0}},
                 {'k': 'h_ch_r', 'kind': 'pocket', 'face': '1',
                  'x': 50, 'y': 0, 'z': 'thick/2', 'dia': 8, 'depth': 35,
                  'rule': 'edge', 'ref': {'edge': '1', 'dist': 0}},
             ]},
            {'id': 'p_shelf1', 'name': 'طبقهٔ ثابت', 'role': 'shelf',
             'size': {'L': 'W - 2*thick', 'Wd': 'D - 20', 'T': 'thick'},
             'anchor': {'kind': 'joint',
                        'joint': {'id': 'j1', 'axis': 'y'},
                        'pos': {'x': 'W/2', 'z': 'D - Wd/2'}},
             'orient': {'u': [1, 0, 0], 'v': [0, 0, -1], 'n6': [0, 1, 0]},
             'source': {'kind': 'bom'}, 'status': 'approved',
             'holes': [
                 {'k': 'h_ch_l', 'kind': 'pocket', 'face': '4',
                  'x': 0, 'y': 37, 'z': 'thick/2', 'dia': 8, 'depth': 35,
                  'rule': 'edge', 'ref': {'edge': '4', 'dist': 0}},
                 {'k': 'h_ch_r', 'kind': 'pocket', 'face': '3',
                  'x': 0, 'y': 37, 'z': 'thick/2', 'dia': 8, 'depth': 35,
                  'rule': 'edge', 'ref': {'edge': '3', 'dist': 0}},
                 # علامت ثابت روی طبقه — با تغییر اندازه جابه‌جا نمی‌شود
                 {'k': 'h_m1', 'kind': 'drill', 'face': '6',
                  'x': 100, 'y': 100, 'dia': 2, 'depth': 2, 'rule': 'fixed'},
             ]},
            # طبقه‌های شناور: یک تعریف، دو نمونه — pos با i جابه‌جا می‌شود
            {'id': 'p_shelf2', 'name': 'طبقهٔ شناور', 'role': 'shelf',
             'qty': 2,
             'size': {'L': 'W - 2*thick', 'Wd': 'D - 20', 'T': 'thick'},
             'anchor': {'kind': 'plane',
                        'pos': {'x': 'W/2',
                                'y': 'shelf2_y + i*300',
                                'z': 'D - Wd/2'}},
             'orient': {'u': [1, 0, 0], 'v': [0, 0, -1], 'n6': [0, 1, 0]},
             'source': {'kind': 'bom'}},
            {'id': 'p_shelf3', 'name': 'طبقهٔ مرجع', 'role': 'shelf',
             'size': {'L': 'W - 2*thick', 'Wd': 'D - 20', 'T': 'thick'},
             'anchor': {'kind': 'plane',
                        'pos': {'x': 'W/2', 'y': 'shelf2_y + 600',
                                'z': 'D - Wd/2'}},
             'orient': {'u': [1, 0, 0], 'v': [0, 0, -1], 'n6': [0, 1, 0]},
             'source': {'kind': 'bom'},
             'holes': [
                 # وابسته به قطعهٔ دیگر: روی محور z به مرکز وادار چپ می‌نشیند
                 {'k': 'h_pr', 'kind': 'drill', 'face': '6',
                  'x': 'L/2', 'y': 'Wd/2', 'dia': 2, 'depth': 2,
                  'rule': 'part_ref',
                  'ref': {'part': 'p_side_l', 'prop': 'center',
                          'axis': 'z'}},
             ]},
            {'id': 'p_door', 'name': 'درب', 'role': 'door',
             'size': {'L': 'H - plinth', 'Wd': 'W', 'T': 'thick'},
             'anchor': {'kind': 'front',
                        'pos': {'x': 'W/2', 'y': 'plinth + L/2',
                                'z': 'D + T/2'}},
             'orient': {'u': [0, 1, 0], 'v': [1, 0, 0], 'n6': [0, 0, 1]},
             'source': {'kind': 'bom'},
             'holes': [
                 # جای دستگیره: ۴۰ بالاتر از روی طبقهٔ ثابت — با طبقه می‌جنبد
                 {'k': 'h_handle', 'kind': 'drill', 'face': '6',
                  'x': 0, 'y': 50, 'dia': 2, 'depth': 2,
                  'rule': 'part_ref',
                  'ref': {'part': 'p_shelf1', 'prop': 'hi',
                          'axis': 'y', 'off': 40}},
             ]},
            {'id': 'p_loose1', 'name': 'تسمهٔ یدکی', 'role': 'part',
             'size': {'L': 200, 'Wd': 60, 'T': 16},
             'anchor': {'kind': 'loose'},
             'source': {'kind': 'bom'}},
        ],
        'joints': [
            {'id': 'j1', 'kind': 'confirmat', 'desc': 'طبقهٔ ثابت ↔ وادار چپ',
             'a': {'part': 'p_shelf1', 'hole': 'h_ch_l'},
             'b': {'part': 'p_side_l', 'hole': 'h_shelf1'},
             'coord': {'expr': 'shelf1_y'}, 'status': 'approved',
             'confidence': 'high'},
            {'id': 'j2', 'kind': 'confirmat', 'desc': 'طبقهٔ ثابت ↔ وادار راست',
             'a': {'part': 'p_shelf1', 'hole': 'h_ch_r'},
             'b': {'part': 'p_side_r', 'hole': 'h_shelf1'},
             'coord': {'expr': 'shelf1_y'}, 'status': 'approved',
             'confidence': 'high'},
            {'id': 'j3', 'kind': 'confirmat', 'desc': 'کف ↔ وادار چپ',
             'a': {'part': 'p_bottom', 'hole': 'h_ch_l'},
             'b': {'part': 'p_side_l', 'hole': 'h_bot'},
             'coord': {'expr': 'plinth + thick/2'}, 'status': 'approved',
             'confidence': 'high'},
            {'id': 'j4', 'kind': 'confirmat', 'desc': 'کف ↔ وادار راست',
             'a': {'part': 'p_bottom', 'hole': 'h_ch_r'},
             'b': {'part': 'p_side_r', 'hole': 'h_bot'},
             'coord': {'expr': 'plinth + thick/2'}, 'status': 'approved',
             'confidence': 'high'},
        ],
        'constraints': [
            {'kind': 'flush', 'a': 'p_shelf1.2', 'b': 'body.front'},
            {'kind': 'edge_dist', 'part': 'p_shelf1', 'edge': 'back',
             'dist': 20},
            {'kind': 'equal', 'of': ['j1.coord', 'j2.coord']},
            {'kind': 'between', 'part': 'p_shelf3',
             'above': 'floor', 'below': 'ceiling'},
            {'kind': 'symmetry', 'of': ['p_side_l', 'p_side_r'],
             'axis': 'x', 'about': 'W/2'},
        ],
        'meta': {'origin': 'manual-test'},
    }
    if all_approved:
        for _p in doc.get('parts') or []:
            _p['status'] = 'approved'
            for _h in _p.get('holes') or []:
                _h['status'] = 'approved'
        for _j in doc.get('joints') or []:
            _j['status'] = 'approved'
    return doc


def cabinet_approved():
    """نقشهٔ سالم کاملاً-تأییدشده — میان‌بر cabinet(all_approved=True)."""
    return cabinet(all_approved=True)
