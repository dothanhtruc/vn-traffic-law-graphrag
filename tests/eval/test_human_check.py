"""Chấm tay: mẫu tất định, phiếu không lộ điểm judge, kiểm file nhãn, số so với tính tay."""

from __future__ import annotations

import json
import re

import pytest

from scripts.human_check import _path, render_form
from trafficlaw.eval.human_check import (
    HumanFile,
    LabelError,
    agreement,
    check_files,
    draw_sample,
    grader_order,
    summarize,
    without,
)

TYPES = {f"a{i}": "a" for i in range(60)} | {f"b{i}": "b" for i in range(40)}


def test_sample_is_stratified_and_deterministic() -> None:
    s = draw_sample(TYPES, 50, seed=42, key="k")
    assert len(s) == len(set(s)) == 50
    assert sum(q.startswith("a") for q in s) == 30
    assert s == draw_sample(dict(reversed(TYPES.items())), 50, seed=42, key="k")
    assert s != draw_sample(TYPES, 50, seed=43, key="k")
    assert len(draw_sample(TYPES, 500, seed=1, key="k")) == 100


def test_graders_get_different_order_same_items() -> None:
    a, b = (grader_order(list(TYPES), g, seed=42) for g in ("phieu_1", "phieu_2"))
    assert a != b and sorted(a) == sorted(b) == sorted(TYPES)


def _item(q: str, **kw: str) -> dict:
    return {"qid": q, "as_of": "01/01/2026", "question": "?", "reference": "r", "answer": "a",
            "answer_hash": f"h{q}", "texts": [], **kw}  # fmt: skip


def test_form_embeds_data_safely_and_has_no_judge_or_origin() -> None:
    html = render_form([_item("q1", question="</script><b>x</b>"), _item("q2")], "sha", 1)
    assert "</script><b>" not in html and "__DATA__" not in html
    m = re.search(r'<script id="data" type="application/json">(.*?)</script>', html, re.S)
    assert m
    data = json.loads(m.group(1))
    assert {i["question"] for i in data["items"]} == {"</script><b>x</b>", "?"}
    allowed = {"qid", "as_of", "question", "reference", "answer", "answer_hash", "texts"}
    assert all(set(i) == allowed for i in data["items"])
    assert "https://" not in html and "http://" not in html  # chạy không mạng


def test_path_label() -> None:
    assert _path("ND168-2024/D6/K4/a") == "Điều 6 khoản 4 điểm a"
    assert _path("LUAT36-2024/D3/đ") == "Điều 3 điểm đ"
    assert _path("X/D5/d") == "Điều 5 điểm d" and _path("X/D5/K1/k") == "Điều 5 khoản 1 điểm k"


H = {f"q{i}": f"h{i}" for i in range(8)}


def _file(name: str, scores: list[int], *, dap_an: str = "dung", **kw: object) -> HumanFile:
    labels = [
        {
            "qid": f"q{i}",
            "answer_hash": f"h{i}",
            "diem_nguon": s,
            "dap_an": dap_an,
            "diem_dap_an": s,
        }
        for i, s in enumerate(scores)
    ]
    base = {"format": "human-check-1", "sample_sha256": "S", "nguoi_cham": name, "tu_cham": True}
    return HumanFile.model_validate({**base, "labels": labels, **kw})


A, B = [2, 2, 1, 0, 2, 1, 0, 2], [2, 1, 1, 0, 2, 1, 1, 2]


def test_valid_files_and_incomplete_warning() -> None:
    assert check_files([_file("A", A), _file("B", B)], "S", H) == []
    assert "3/8" in check_files([_file("A", A[:3])], "S", H)[0]


@pytest.mark.parametrize(
    ("files", "msg"),
    [
        ([_file("A", A), _file(" a ", B)], "cùng một người"),
        ([_file("A", A, tu_cham=False)], "tự chấm"),
        ([_file("A", A, sample_sha256="X")], "mẫu khác"),
        ([_file("A", A), _file("B", A)], "giống hệt"),
    ],
)
def test_bad_files_rejected(files: list[HumanFile], msg: str) -> None:
    with pytest.raises(LabelError, match=msg):
        check_files(files, "S", H)


def test_changed_answer_unknown_and_duplicate_rejected() -> None:
    with pytest.raises(LabelError, match="câu trả lời khác"):
        check_files([_file("A", A)], "S", {**H, "q0": "moi"})
    with pytest.raises(LabelError, match="không có trong mẫu"):
        check_files([_file("A", A)], "S", {k: v for k, v in H.items() if k != "q0"})
    f = _file("A", A)
    f.labels.append(f.labels[0])
    with pytest.raises(LabelError, match="hai lần"):
        check_files([f], "S", H)


def test_agreement_hand_computed() -> None:
    x = agreement(list(zip(A, B, strict=True)), n_boot=100, seed=1)
    assert x and x["agree"] == 6 / 8
    # A: 2×4, 1×2, 0×2; B: 2×3, 1×4, 0×1 ⇒ pe = (4·3 + 2·4 + 2·1)/64 = 22/64.
    assert x["kappa"] == pytest.approx((0.75 - 22 / 64) / (1 - 22 / 64))
    # đúng/sai: khớp 7/8; pe = (4·3 + 4·5)/64 = 0,5.
    assert x["agree_binary"] == 7 / 8 and x["kappa_binary"] == pytest.approx(0.75)
    assert x["matrix"]["2-1"] == 1 and x["matrix"]["0-1"] == 1
    assert x["mean_diff"] == 0.0


def test_summary_uses_reference_score_for_judge_and_source_score_for_accuracy() -> None:
    f = _file("A", A)
    f.labels[0].diem_nguon = 0  # đúng theo đáp án, sai theo văn bản
    f.labels[1].diem_nguon = None
    f.labels[0].dap_an = "sai"
    judge = {f"q{i}": (s, "rule" if i == 7 else "llm") for i, s in enumerate(A)}
    s = summarize([f], judge, {q: "claude" for q in H}, n_boot=50, seed=1)
    p = s["per_grader"]["A"]
    assert p["voi_judge"]["agree"] == 1.0 and p["voi_judge"]["n"] == 8
    assert p["voi_judge_llm"]["n"] == 7
    assert p["dung_theo_dap_an"]["mean"] == 4 / 8
    assert p["dung_theo_nguon"]["n"] == 7 and p["dung_theo_nguon"]["mean"] == pytest.approx(2 / 7)
    assert p["khong_cham_duoc_theo_nguon"] == 1
    assert p["dap_an_theo_nguon_cau"] == {"claude": {"sai": 1, "dung": 7}}
    assert s["pairs"] == {}
    s2 = summarize([_file("A", A), _file("B", B)], judge, {}, n_boot=50, seed=1)
    assert s2["pairs"]["A | B"]["theo_dap_an"]["agree"] == 6 / 8


def test_without_exposed_items_keeps_original_untouched() -> None:
    f = _file("A", A)
    (g,) = without([f], {"q0", "q3"})
    assert [x.qid for x in g.labels] == ["q1", "q2", "q4", "q5", "q6", "q7"]
    assert len(f.labels) == 8
