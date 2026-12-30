"""Evaluation metrics: fact coverage, exact McNemar test, and cluster-resampled paired bootstrap."""
from __future__ import annotations

import math
import random
from collections import defaultdict


def coverage(support: dict[str, list[str]], docs: list[str]) -> tuple[int, int, bool]:
    """Return (facts_covered, total_facts, all_facts_covered) for a document list."""
    have = set(docs)
    n = len(support)
    cov = sum(1 for keys in support.values() if have & set(keys))
    return cov, n, n > 0 and cov == n


def mcnemar_exact(b: int, c: int) -> float:
    """Two-sided exact McNemar p-value on discordant pair counts (b, c)."""
    n = b + c
    if n == 0:
        return 1.0
    k = min(b, c)
    tail = sum(math.comb(n, i) for i in range(k + 1)) / (2 ** n)
    return min(1.0, 2 * tail)


def paired_bootstrap(
    a: list[float],
    b: list[float],
    clusters: list[str],
    n_boot: int = 10000,
    seed: int = 0,
) -> tuple[float, float, float]:
    """Mean difference (a - b) and 95% percentile CI via cluster bootstrap."""
    if not (len(a) == len(b) == len(clusters)):
        raise ValueError("a, b, and clusters must have equal length")
    if not a:
        return float("nan"), float("nan"), float("nan")
    sums: dict[str, float] = defaultdict(float)
    counts: dict[str, int] = defaultdict(int)
    for x, y, c in zip(a, b, clusters):
        sums[c] += x - y
        counts[c] += 1
    keys = list(sums)
    s = [sums[k] for k in keys]
    n = [counts[k] for k in keys]
    point = sum(s) / sum(n)
    rng = random.Random(seed)
    m = len(keys)
    stats = []
    for _ in range(n_boot):
        idx = [rng.randrange(m) for _ in range(m)]
        stats.append(sum(s[i] for i in idx) / sum(n[i] for i in idx))
    stats.sort()
    return point, stats[int(0.025 * n_boot)], stats[int(0.975 * n_boot) - 1]


def rate(xs) -> float:
    xs = list(xs)
    return sum(xs) / len(xs) if xs else float("nan")
