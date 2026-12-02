"""Phiếu người viết câu hỏi (M19): điều khoản sạch, hai phần tách nhau, kiểm file."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest

from trafficlaw.eval.qa_human import (
    HFile,
    HumanFileError,
    check,
    form_item,
    longest_copy,
    plan,
    summarize,
    to_items,
    touches,
)
from trafficlaw.eval.qa_plan import Suggestion, representative_chunks
from trafficlaw.eval.qa_validate import GraphView, ValidateConfig
from trafficlaw.graph.embedded import EmbeddedStore
from trafficlaw.retrieval.chunking import iter_chunks

ROOT = Path(__file__).resolve().parents[2]
D = date(2026, 11, 3)
K3 = "ND168-2024/D6/K3"
NEED = {
    "dev": {"muc_phat": 2, "hanh_vi_cam_nghia_vu": 1},
    "khoa": {"muc_phat": 3, "hanh_vi_cam_nghia_vu": 1},
}


@pytest.fixture(scope="module")
def store(tmp_path_factory) -> EmbeddedStore:
    from trafficlaw.eval.smoke import copy_graph

    dst = tmp_path_factory.mktemp("g")
    return EmbeddedStore.from_dir(copy_graph(ROOT / "tests/fixtures/mini_graph", dst))


def _units(ss: list[Suggestion]) -> set[str]:
    return {u for s in ss for u in [*(s.gold_units or []), *(c.unit_id for c in s.chunks)]}


def test_plan_excludes_trained_test_and_dev_and_parts_are_disjoint(store) -> None:
    trained, test, dev = {"ND168-2024/D6/K1"}, {"ND168-2024/D6/K2"}, {"ND168-2024/D6/K4"}
    kw = {"trained": trained, "test_gold": test, "dev_gold": dev, "need": NEED, "spare": 1.0}
    got, _ = plan(store, **kw)
    d, k = _units(got["dev"]), _units(got["khoa"])
    assert d and k
    assert not any(touches(u, trained) for u in d | k)
    assert not any(touches(u, test) for u in d)
    assert not any(touches(u, dev) for u in k)
    assert not any(touches(u, d) for u in k)
    again, _ = plan(store, **kw)
    assert [[s.chunks[0].chunk_id for s in again[p]] for p in again] == [
        [s.chunks[0].chunk_id for s in got[p]] for p in got
    ]


def test_descendant_of_trained_unit_is_not_clean() -> None:
    assert touches("X/D1/K1/a", {"X/D1/K1"}) and touches("X/D1", {"X/D1/K1"})
    assert not touches("X/D1/K10", {"X/D1/K1"})


@pytest.fixture(scope="module")
def form(store) -> dict:
    chunk = next(
        c for c, _ in representative_chunks(list(iter_chunks(store)), D) if c.unit_id == K3
    )
    s = Suggestion("x", "muc_phat", "A", [chunk], [D])
    item = form_item(s, "dev-muc_phat-01", GraphView(store))
    return {"part": "dev", "form_sha256": "F", "items": [item]}


def test_form_item_offers_points_numbers_and_verbatim_text(form) -> None:
    it = form["items"][0]
    assert {K3, f"{K3}/a"} <= {g["unit"] for g in it["golds"]}
    assert {"value": 800000, "unit": "vnd"} in it["numbers"]
    assert it["blocks"][0]["text"].startswith("Điều 6.")
    assert set(it) == {"sid", "type", "dates", "blocks", "golds", "numbers"}  # không câu gợi ý


def _file(**kw) -> dict:
    ans = {
        "as_of": "2026-11-03",
        "answer": "Bị phạt từ 800.000 đồng đến 1.000.000 đồng.",
        "gold_units": [f"{K3}/a"],
        "numbers": [{"value": 800000, "unit": "vnd"}, {"value": 1000000, "unit": "vnd"}],
    }
    q = {"sid": "dev-muc_phat-01", "question": "Tôi lái ô tô vượt tốc độ 7 km/h bị phạt sao?"}
    base = {
        "format": "human-questions-1",
        "part": "dev",
        "form_sha256": "F",
        "nguoi_viet": "A",
        "tu_viet": True,
        "questions": [{**q, "answers": [{**ans, **kw.pop("ans", {})}], "note": ""}],
    }
    return {**base, **kw}


def _rows(form, store, **kw) -> list[dict]:
    return to_items(HFile.model_validate(_file(**kw)), form, GraphView(store).tier_of)


def test_valid_file_becomes_human_item_and_passes_validator(form, store) -> None:
    rows = _rows(form, store)
    assert rows[0]["qid"] == "h-dev-muc_phat-01" and rows[0]["source"] == "human"
    assert rows[0]["tier"] == "A" and rows[0]["required_numbers"][0]["value"] == 800000
    s = summarize(check(rows, form, store, [], ValidateConfig()))
    assert s.errors == [] and s.n_items == 1


@pytest.mark.parametrize(
    ("kw", "msg"),
    [
        ({"tu_viet": False}, "tự viết"),
        ({"form_sha256": "X"}, "không thuộc phiếu"),
        ({"part": "khoa"}, "không thuộc phiếu"),
        ({"ans": {"gold_units": ["ND168-2024/D7/K1"]}}, "ngoài phiếu"),
        ({"ans": {"as_of": "2025-01-01"}}, "ngày khác"),
    ],
)
def test_bad_files_rejected(form, store, kw, msg) -> None:
    with pytest.raises(HumanFileError, match=msg):
        _rows(form, store, **dict(kw))


def test_wrong_number_duplicate_and_verbatim_copy_are_reported(form, store) -> None:
    cfg = ValidateConfig()
    rows = _rows(form, store, ans={"numbers": [{"value": 777, "unit": "vnd"}]})
    errors = {c for _, c in summarize(check(rows, form, store, [], cfg)).errors}
    assert "so_khong_co_trong_van_ban" in errors
    ok = _rows(form, store)
    dup = summarize(check(ok, form, store, [ok[0]["question"]], cfg))
    assert ("h-dev-muc_phat-01", "gan_trung_cau_cu") in dup.errors
    words = form["items"][0]["blocks"][0]["text"].split()[4:20]
    copied = [{**ok[0], "question": " ".join(words) + "?"}]
    errors = {c for _, c in summarize(check(copied, form, store, [], cfg)).errors}
    assert "chep_nguyen_van" in errors


def test_longest_copy() -> None:
    assert longest_copy("xe máy đi vào", "Cấm xe máy đi ngược chiều") == 3
    assert longest_copy("", "a b") == 0


def test_summary_has_no_question_text(form, store) -> None:
    res = check(_rows(form, store), form, store, [], ValidateConfig())
    assert "vượt tốc độ" not in json.dumps(summarize(res).__dict__, ensure_ascii=False)


def test_form_html_is_offline_and_escapes() -> None:
    html = (ROOT / "src/trafficlaw/eval/question_form.html").read_text(encoding="utf-8")
    assert "http://" not in html and "https://" not in html and "innerHTML" not in html
    assert html.count("__DATA__") == 1


def test_gold_of_pair_must_be_effective_at_its_own_date(store) -> None:
    it = {
        "sid": "p",
        "type": "theo_thoi_diem",
        "dates": ["2026-06-30", "2026-07-01"],
        "blocks": [],
        "golds": [
            {"unit": K3, "label": "", "text": "", "dates": ["2026-06-30", "2026-07-01"]},
            {"unit": f"{K3}/a", "label": "", "text": "", "dates": ["2026-07-01"]},
        ],
        "numbers": [],
    }
    form = {"part": "dev", "form_sha256": "F", "items": [it]}

    def rows(first: str) -> list[dict]:
        ans = [
            {"as_of": d, "answer": x, "gold_units": [g], "numbers": []}
            for d, x, g in zip(it["dates"], "AB", [first, f"{K3}/a"], strict=True)
        ]
        f = _file(questions=[{"sid": "p", "question": "Hỏi?", "answers": ans, "note": ""}])
        return to_items(HFile.model_validate(f), form, GraphView(store).tier_of)

    got = rows(K3)
    assert [r["qid"] for r in got] == ["h-pa", "h-pb"] and {r["pair_id"] for r in got} == {"h-p"}
    with pytest.raises(HumanFileError, match="ngoài phiếu"):
        rows(f"{K3}/a")


@pytest.mark.parametrize(
    ("question", "code"),
    [
        ("Vi phạm khoản 3 thì phạt sao?", "neu_dieu_khoan"),
        ("Theo điểm a thì phạt sao?", "neu_dieu_khoan"),
        ("Nghị định 168/2024/NĐ-CP phạt sao?", "neu_dieu_khoan"),
        ("xe " * 41, "cau_hoi_dai"),
    ],
)
def test_style_rules(form, store, question, code) -> None:
    rows = [{**_rows(form, store)[0], "question": question.strip()}]
    res = check(rows, form, store, [], ValidateConfig())
    assert code in {c for _, c in summarize(res).errors}


@pytest.mark.parametrize("q", ["Tôi bị trừ mấy điểm bằng lái?", "Điều khiển xe say rượu bị sao?"])
def test_style_rules_do_not_flag_ordinary_words(form, store, q) -> None:
    rows = [{**_rows(form, store)[0], "question": q}]
    codes = {c for _, c in summarize(check(rows, form, store, [], ValidateConfig())).errors}
    assert "neu_dieu_khoan" not in codes


def test_ai_assisted_questions_are_not_imported_as_human(form, store) -> None:
    f = _file()
    f["questions"][0]["ai"] = True
    assert to_items(HFile.model_validate(f), form, GraphView(store).tier_of) == []


def test_suggestion_with_expired_passage_is_skipped(store, monkeypatch) -> None:
    """M9: đoạn thứ hai của gợi ý đa bước có thể đã hết hiệu lực tại ngày hỏi."""
    from dataclasses import replace

    import trafficlaw.eval.qa_human as m

    live = [c for c, _ in representative_chunks(list(iter_chunks(store)), D)]
    a, b = live[0], next(c for c in live if c.dieu_id != live[0].dieu_id)
    old = replace(b, effective_to=date(2025, 2, 28))

    def run(second):
        s = Suggestion("x", "da_buoc", "A", [a, second], [D], None, "", [a.unit_id])
        monkeypatch.setattr(m, "plan_suggestions", lambda *_: ([s], {}))
        return m.pick(store, "da_buoc", 1, lambda _u: True, set(), m.PlanConfig())

    assert len(run(b)) == 1
    assert run(old) == []


def test_drop_list_removes_whole_pair_and_rejects_unknown_ids() -> None:
    from scripts.human_questions import drop_rows

    rows = [
        {"qid": "h-a", "pair_id": None},
        {"qid": "h-ba", "pair_id": "h-b"},
        {"qid": "h-bb", "pair_id": "h-b"},
    ]
    assert [r["qid"] for r in drop_rows(rows, {"b": "lý do"})] == ["h-a"]
    with pytest.raises(HumanFileError, match="không có trong file"):
        drop_rows(rows, {"z": "lý do"})
