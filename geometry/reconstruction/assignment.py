# -*- coding: utf-8 -*-
"""تخصیص سراسری بهینه مؤلفه↔نمونه (§۸) — الگوریتم مجارستانی، بدون حریص.

هیچ مؤلفه‌ای «به هر قیمتی» به نمونه‌ای نمی‌چسبد: جفت‌های زیر آستانهٔ
پذیرش (MIN_ACCEPT_SCORE) آزاد می‌مانند و ابهام (دو کاندید تقریباً
برابر) صادقانه گزارش می‌شود — نه انتخاب شانسی، نه هویت جعلی.
محدودیت تعداد خودکار رعایت می‌شود: هر نمونهٔ موتور حداکثر یک مؤلفه
می‌گیرد و هر نمونه در solve از قبل به تعداد quantity باز شده است.
"""

from __future__ import annotations

from .matching import AMBIGUITY_GAP, MIN_ACCEPT_SCORE


def hungarian(cost: list[list[float]]) -> list[int]:
    """کمینه‌سازی مجموع — الگوریتم مجارستانی با پتانسیل (O(n³)).

    ماتریس مربعی n×n؛ خروجی: برای هر سطر، ستون انتخابی. برای ماتریس
    مستطیل، فراخواننده با ستون‌های مجازی (هزینهٔ ۰) مربعی می‌کند."""
    n = len(cost)
    if n == 0:
        return []
    INF = float('inf')
    u = [0.0] * (n + 1)
    v = [0.0] * (n + 1)
    p = [0] * (n + 1)          # p[j] = سطرِ تخصیص‌یافته به ستون j
    way = [0] * (n + 1)
    for i in range(1, n + 1):
        p[0] = i
        j0 = 0
        minv = [INF] * (n + 1)
        used = [False] * (n + 1)
        while True:
            used[j0] = True
            i0 = p[j0]
            delta = INF
            j1 = -1
            for j in range(1, n + 1):
                if not used[j]:
                    cur = cost[i0 - 1][j - 1] - u[i0] - v[j]
                    if cur < minv[j]:
                        minv[j] = cur
                        way[j] = j0
                    if minv[j] < delta:
                        delta = minv[j]
                        j1 = j
            for j in range(n + 1):
                if used[j]:
                    u[p[j]] += delta
                    v[j] -= delta
                else:
                    minv[j] -= delta
            j0 = j1
            if p[j0] == 0:
                break
        while j0:
            j1 = way[j0]
            p[j0] = p[j1]
            j0 = j1
    out = [0] * n
    for j in range(1, n + 1):
        if p[j]:
            out[p[j] - 1] = j - 1
    return out


def assign_optimal(score_rows: list[list[float]],
                   accept: float = MIN_ACCEPT_SCORE,
                   gap: float = AMBIGUITY_GAP) -> dict:
    """ماتریس نمره (سطر = مؤلفهٔ مش) → تخصیص بهینه.

    خروجی: {'pairs': [(i, j, score)], 'unassigned': [i, …],
            'ambiguous': [{i, j, best, second, gap}], 'total': float}"""
    m = len(score_rows)
    n = len(score_rows[0]) if m else 0
    if m == 0 or n == 0:
        return {'pairs': [], 'unassigned': list(range(m)), 'ambiguous': [],
                'total': 0.0}
    # مربعی‌سازی: بزرگ‌ترین بعد، ستون/سطر مجازی با هزینهٔ ۱ (نمرهٔ ۰)
    size = max(m, n)
    cost = [[1.0 - (score_rows[i][j] if i < m and j < n else 0.0)
             for j in range(size)]
            for i in range(size)]
    for i in range(m, size):
        cost[i] = [0.0] * size
    col = hungarian(cost)
    pairs, unassigned, ambiguous = [], [], []
    for i, j in enumerate(col[:m]):
        if j >= n:
            unassigned.append(i)
            continue
        s = score_rows[i][j]
        if s < accept:
            unassigned.append(i)
            continue
        # ابهام: بهترین کاندید بعدی (ستون‌های دیگر) چقدر نزدیک است؟
        others = sorted((score_rows[i][k] for k in range(n) if k != j),
                        reverse=True)
        second = others[0] if others else 0.0
        if s - second < gap:
            ambiguous.append({
                'component': i, 'instance': j, 'best': round(s, 4),
                'second': round(second, 4), 'gap': round(s - second, 4)})
        pairs.append((i, j, s))
    return {'pairs': pairs, 'unassigned': unassigned,
            'ambiguous': ambiguous,
            'total': round(sum(p[2] for p in pairs), 4)}
