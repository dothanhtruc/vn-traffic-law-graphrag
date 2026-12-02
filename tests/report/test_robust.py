"""Độ vững: hoán vị đảo dấu, MDE — so với giá trị tính tay / liệt kê đủ."""

from __future__ import annotations

import itertools

import pytest

from trafficlaw.eval.stats import wilcoxon_signed_rank
from trafficlaw.report.robust import min_detectable_diff, paired_diffs, sign_flip_p


def test_sign_flip_matches_full_enumeration() -> None:
    d = [0.5, 0.25, 0.25, -0.1, 0.4, 0.0, 0.0]
    nz = [x for x in d if x]
    sums = [
        abs(sum(s * x for s, x in zip(signs, nz, strict=True)))
        for signs in itertools.product((1, -1), repeat=len(nz))
    ]
    exact = sum(s >= abs(sum(nz)) - 1e-12 for s in sums) / len(sums)
    assert sign_flip_p(d, n=20000, seed=1) == pytest.approx(exact, abs=0.015)
    assert sign_flip_p([0.0, 0.0], n=10, seed=1) == 1.0


def test_many_small_losses_one_big_win() -> None:
    """Dạng số liệu G–A1: Wilcoxon rất nhỏ, hiệu trung bình thì không."""
    d = [-0.1] * 25 + [1.0] + [0.0] * 420
    assert wilcoxon_signed_rank(d, [0.0] * len(d)).p < 0.001
    assert sign_flip_p(d, n=5000, seed=42) > 0.05


def test_min_detectable_diff() -> None:
    assert min_detectable_diff(201, 46, alpha=0.05, power=0.8) == pytest.approx(0.0945, abs=5e-4)
    assert min_detectable_diff(201, 0, alpha=0.05, power=0.8) is None


def test_paired_diffs_only_common_questions() -> None:
    def r(q: str, v: float | None, k: str = "a") -> dict:
        return {"qid": q, "source_kind": k, "metrics": {"m": v}}

    g = [r("1", 1.0), r("2", None), r("3", 0.5, "b"), r("5", 1.0)]
    o = [r("3", 0.0, "b"), r("1", 0.5), r("2", 1.0), r("4", 1.0)]
    assert paired_diffs(g, o, "m") == [0.5, 0.5]
    assert paired_diffs(g, o, "m", lambda x: x["source_kind"] == "b") == [0.5]
