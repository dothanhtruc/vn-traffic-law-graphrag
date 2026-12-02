"""Chấm tay câu trả lời của một cấu hình (người chấm, không phải model): chọn mẫu, phiếu, tổng hợp.

- Mẫu: phân tầng theo loại câu trong ``judge_200`` (bỏ ``ngoai_pham_vi``), chia theo tỷ lệ (phần dư
  lớn nhất), trong tầng xếp theo ``sha256(seed:khoá:qid)`` — tất định, **không** nhìn điểm judge.
- Mỗi câu ba phán đoán: ``diem_nguon`` (chấm theo nguyên văn văn bản, **trước** khi thấy đáp án),
  ``dap_an`` (đáp án tham chiếu đúng/sai/không chắc so với nguyên văn), ``diem_dap_an`` (chấm theo
  đáp án, cùng thang với judge). Judge chỉ được so với ``diem_dap_an``.
- Phiếu không chứa điểm judge, nguồn gốc câu, đáp án của người khác. Nhãn gắn ``answer_hash``.
"""

from __future__ import annotations

import hashlib
import random
import statistics
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from itertools import combinations
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from trafficlaw.eval.stats import bootstrap_mean_ci, cohen_kappa

Score = Literal[0, 1, 2]


class HumanLabel(BaseModel):
    model_config = ConfigDict(extra="forbid")
    qid: str
    answer_hash: str
    diem_nguon: Score | None
    """``None`` = không đủ căn cứ để chấm từ nguyên văn được đưa."""
    dap_an: Literal["dung", "sai", "khong_chac"]
    diem_dap_an: Score
    ghi_chu: str = ""


class HumanFile(BaseModel):
    """File một người chấm xuất từ phiếu."""

    model_config = ConfigDict(extra="forbid")
    format: Literal["human-check-1"]
    sample_sha256: str
    nguoi_cham: str = Field(min_length=1)
    tu_cham: bool
    """Người chấm xác nhận tự chấm, không dùng AI, không xem điểm judge, không trao đổi."""
    labels: list[HumanLabel]


class LabelError(ValueError):
    pass


def _rank(seed: int, key: str, qid: str) -> str:
    return hashlib.sha256(f"{seed}:{key}:{qid}".encode()).hexdigest()


def draw_sample(types: Mapping[str, str], n: int, *, seed: int, key: str) -> list[str]:
    """``types``: qid → loại câu. Trả qid theo thứ tự xáo tất định."""
    groups: dict[str, list[str]] = defaultdict(list)
    for q, ty in types.items():
        groups[ty].append(q)
    total = len(types)
    n = min(n, total)
    quota = {g: n * len(v) / total for g, v in groups.items()} if total else {}
    take = {g: int(x) for g, x in quota.items()}
    left = n - sum(take.values())
    for g in sorted(quota, key=lambda g: (-(quota[g] - take[g]), g))[:left]:
        take[g] += 1
    chosen = [
        q
        for g, qs in groups.items()
        for q in sorted(qs, key=lambda q: _rank(seed, key, q))[: take[g]]
    ]
    return sorted(chosen, key=lambda q: _rank(seed, key + ":order", q))


def grader_order(qids: Sequence[str], grader: str, *, seed: int) -> list[str]:
    """Mỗi người một thứ tự (giảm ảnh hưởng thứ tự/mệt mỏi)."""
    out = sorted(qids)
    random.Random(f"{seed}:{grader}").shuffle(out)
    return out


def check_files(
    files: Sequence[HumanFile], sample_sha256: str, hashes: Mapping[str, str]
) -> list[str]:
    """Lỗi → ``LabelError``; trả cảnh báo (chưa chấm đủ)."""
    names = [f.nguoi_cham.strip().lower() for f in files]
    if len(set(names)) != len(names):
        raise LabelError("hai file cùng một người chấm")
    warn = []
    for f in files:
        if not f.tu_cham:
            raise LabelError(f"{f.nguoi_cham}: chưa xác nhận tự chấm")
        if f.sample_sha256 != sample_sha256:
            raise LabelError(f"{f.nguoi_cham}: file thuộc mẫu khác")
        dup = [q for q, k in Counter(x.qid for x in f.labels).items() if k > 1]
        if dup:
            raise LabelError(f"{f.nguoi_cham}: câu chấm hai lần {dup}")
        for x in f.labels:
            if x.qid not in hashes:
                raise LabelError(f"{f.nguoi_cham}: {x.qid} không có trong mẫu")
            if x.answer_hash != hashes[x.qid]:
                raise LabelError(f"{f.nguoi_cham}: {x.qid} chấm trên câu trả lời khác")
        if len(f.labels) < len(hashes):
            warn.append(f"{f.nguoi_cham}: mới chấm {len(f.labels)}/{len(hashes)} câu")
    if len(files) > 1:
        sets = [{x.model_dump_json() for x in f.labels} for f in files]
        for (i, a), (j, b) in combinations(enumerate(sets), 2):
            if a == b and len(a) > 5:
                raise LabelError(
                    f"{files[i].nguoi_cham} và {files[j].nguoi_cham}:"
                    " nhãn giống hệt nhau (chép file?)"
                )
    return warn


def kappa_ci(
    pairs: Sequence[tuple[int, int]], *, n_boot: int, seed: int
) -> tuple[float, float] | None:
    if len(pairs) < 2:
        return None
    rng = random.Random(seed)
    ks = []
    for _ in range(n_boot):
        s = [pairs[rng.randrange(len(pairs))] for _ in pairs]
        k = cohen_kappa([a for a, _ in s], [b for _, b in s])
        ks.append(k if k is not None else 0.0)
    ks.sort()
    return ks[int(0.025 * n_boot)], ks[min(n_boot - 1, int(0.975 * n_boot))]


def agreement(pairs: Sequence[tuple[int, int]], *, n_boot: int, seed: int) -> dict[str, Any] | None:
    if not pairs:
        return None
    b = [(int(x == 2), int(y == 2)) for x, y in pairs]
    return {
        "n": len(pairs),
        "agree": sum(x == y for x, y in pairs) / len(pairs),
        "kappa": cohen_kappa([x for x, _ in pairs], [y for _, y in pairs]),
        "kappa_ci": kappa_ci(pairs, n_boot=n_boot, seed=seed),
        "agree_binary": sum(x == y for x, y in b) / len(b),
        "kappa_binary": cohen_kappa([x for x, _ in b], [y for _, y in b]),
        "kappa_binary_ci": kappa_ci(b, n_boot=n_boot, seed=seed),
        "mean_diff": statistics.fmean(y - x for x, y in pairs),
        "matrix": {
            f"{x}-{y}": sum(p == (x, y) for p in pairs) for x in (0, 1, 2) for y in (0, 1, 2)
        },
    }


def _rate(vals: Sequence[float], *, n_boot: int, seed: int) -> dict[str, Any] | None:
    if not vals:
        return None
    return {
        "n": len(vals),
        "mean": statistics.fmean(vals),
        "ci": bootstrap_mean_ci(list(vals), n=n_boot, seed=seed),
    }


def summarize(
    files: Sequence[HumanFile],
    judge: Mapping[str, tuple[int, str]],
    source_kind: Mapping[str, str],
    *,
    n_boot: int,
    seed: int,
) -> dict[str, Any]:
    """``judge``: qid → (điểm, ``llm`` | ``rule``). Không gộp nhãn bất đồng thành một "sự thật"."""
    kw = {"n_boot": n_boot, "seed": seed}
    lab = {f.nguoi_cham: {x.qid: x for x in f.labels} for f in files}
    out: dict[str, Any] = {"graders": sorted(lab), "n_graders": len(lab)}
    per: dict[str, Any] = {}
    for g, xs in sorted(lab.items()):
        both = [q for q in xs if q in judge]
        llm = [q for q in both if judge[q][1] == "llm"]
        per[g] = {
            "n": len(xs),
            "dung_theo_nguon": _rate(
                [float(x.diem_nguon == 2) for x in xs.values() if x.diem_nguon is not None], **kw
            ),
            "khong_cham_duoc_theo_nguon": sum(x.diem_nguon is None for x in xs.values()),
            "dung_theo_dap_an": _rate([float(x.diem_dap_an == 2) for x in xs.values()], **kw),
            "judge_dung_cung_cau": _rate([float(judge[q][0] == 2) for q in both], **kw),
            "dap_an": dict(Counter(x.dap_an for x in xs.values())),
            "dap_an_theo_nguon_cau": {
                k: dict(Counter(x.dap_an for q, x in xs.items() if source_kind.get(q) == k))
                for k in sorted({source_kind.get(q, "?") for q in xs})
            },
            "voi_judge": agreement([(xs[q].diem_dap_an, judge[q][0]) for q in both], **kw),
            "voi_judge_llm": agreement([(xs[q].diem_dap_an, judge[q][0]) for q in llm], **kw),
        }
    out["per_grader"] = per
    pairs = {}
    for a, b in combinations(sorted(lab), 2):
        common = sorted(set(lab[a]) & set(lab[b]))
        nguon = [
            (x, y)
            for q in common
            if (x := lab[a][q].diem_nguon) is not None and (y := lab[b][q].diem_nguon) is not None
        ]
        pairs[f"{a} | {b}"] = {
            "n_common": len(common),
            "theo_dap_an": agreement(
                [(lab[a][q].diem_dap_an, lab[b][q].diem_dap_an) for q in common], **kw
            ),
            "theo_nguon": agreement(nguon, **kw),
            "cung_noi_dap_an_sai": sum(
                lab[a][q].dap_an == lab[b][q].dap_an == "sai" for q in common
            ),
        }
    out["pairs"] = pairs
    return out


def without(files: Sequence[HumanFile], qids: set[str]) -> list[HumanFile]:
    """Bản sao bỏ các câu người chấm có thể đã bị lộ điểm/nhãn (phân tích độ nhạy)."""
    return [
        f.model_copy(update={"labels": [x for x in f.labels if x.qid not in qids]}) for f in files
    ]


__all__ = [
    "HumanFile",
    "HumanLabel",
    "LabelError",
    "agreement",
    "check_files",
    "draw_sample",
    "grader_order",
    "kappa_ci",
    "summarize",
    "without",
]
