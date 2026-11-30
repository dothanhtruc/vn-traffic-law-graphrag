"""Kiểm tra độ vững của kết luận từ điểm từng câu (hàm thuần; không đổi kết quả M13).

- ``sign_flip_p``: kiểm định hoán vị đảo dấu trên **hiệu trung bình** (hai phía, Monte Carlo + 1).
  Wilcoxon kiểm thứ hạng của hiệu: nhiều hiệu rất nhỏ cùng dấu cũng ra p nhỏ dù trung bình gần 0.
- ``min_detectable_diff``: chênh lệch nhỏ nhất phát hiện được của tỷ lệ ghép cặp (McNemar, xấp xỉ
  chuẩn): ``(z_{1−α/2} + z_{power}) · √D / n`` với D = số cặp bất đồng quan sát được.
"""

from __future__ import annotations

import random
import statistics
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from trafficlaw.eval.stats import bootstrap_mean_ci

Row = Mapping[str, Any]


def paired_diffs(
    base: Sequence[Row],
    other: Sequence[Row],
    metric: str,
    keep: Callable[[Row], bool] = lambda _r: True,
) -> list[float]:
    """Hiệu base − other trên câu cả hai có giá trị (thứ tự của ``other``, như M13)."""
    b = {r["qid"]: r for r in base if keep(r)}
    out = []
    for r in other:
        if r["qid"] not in b:
            continue
        x, y = b[r["qid"]]["metrics"].get(metric), r["metrics"].get(metric)
        if x is not None and y is not None:
            out.append(float(x) - float(y))
    return out


def sign_flip_p(diffs: Sequence[float], *, n: int, seed: int) -> float:
    nz = [d for d in diffs if d]
    if not nz:
        return 1.0
    obs = abs(sum(nz))
    rng = random.Random(seed)
    hit = 0
    for _ in range(n):
        bits = rng.getrandbits(len(nz))
        s = sum(d if bits >> i & 1 else -d for i, d in enumerate(nz))
        hit += abs(s) >= obs - 1e-12
    return (hit + 1) / (n + 1)


def min_detectable_diff(n: int, discordant: int, *, alpha: float, power: float) -> float | None:
    """``None`` khi không có cặp bất đồng (không ước lượng được)."""
    if n <= 0 or discordant <= 0:
        return None
    z = statistics.NormalDist().inv_cdf
    return (z(1 - alpha / 2) + z(power)) * discordant**0.5 / n


def mean_ci(values: Sequence[float], *, n_boot: int, seed: int) -> dict[str, Any] | None:
    if not values:
        return None
    return {
        "n": len(values),
        "mean": statistics.fmean(values),
        "ci": bootstrap_mean_ci(values, n=n_boot, seed=seed),
    }


def judge_by_top5(
    rows: Sequence[Row], *, n_boot: int, seed: int
) -> dict[str, dict[str, Any] | None]:
    """Judge đúng hoàn toàn khi top-5 phủ **mọi** gold (``r@5`` = 1) / thiếu gold."""
    full: list[float] = []
    part: list[float] = []
    for r in rows:
        j, k = r["metrics"].get("judge_dung"), r["metrics"].get("r@5")
        if j is None or k is None:
            continue
        (full if k == 1.0 else part).append(float(j))
    return {
        "du": mean_ci(full, n_boot=n_boot, seed=seed),
        "thieu": mean_ci(part, n_boot=n_boot, seed=seed),
    }


__all__ = [
    "judge_by_top5",
    "mean_ci",
    "min_detectable_diff",
    "paired_diffs",
    "sign_flip_p",
]
