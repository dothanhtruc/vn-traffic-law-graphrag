"""Hậu kiểm v2 (M18): nhãn không phải số, thay số chặt, kết luận có nguồn, sửa nhãn trích dẫn."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from trafficlaw.pipeline.answer import (
    AnswerConfig,
    AnswerOut,
    keep_clean_parts,
    load_answer_config,
    scan_numbers_v2,
)
from trafficlaw.verify.citations import CitableSource
from trafficlaw.verify.numbers import AllowedNumbers, NumberFact, NumberIssue
from trafficlaw.verify.v2 import (
    drop_uncited_conclusion,
    filter_issues,
    resolve_citation_v2,
    strip_markers,
    strip_source_codes,
    substitute_numbers,
    support,
    years_in,
)

ROOT = Path(__file__).resolve().parents[2]
D = date(2026, 1, 1)
K3 = "ND168-2024/D6/K3"


def _fact(i: str, val: str, unit: str | None, *, src: str = "S1", kind: str = "van_ban", **kw):
    return NumberFact(
        id=i,
        kind=kind,
        values=[val],
        unit=unit,
        rendered=f"{val} {unit or ''}",
        description="",
        source=src,
        unit_id=kw.get("unit_id", ""),
        span="",
    )


def _out(*points: tuple[str, list[str]], conclusion: str = "") -> AnswerOut:
    return AnswerOut(
        status="answered",
        points=[{"text": t, "sources": s, "numbers": []} for t, s in points],  # type: ignore[misc]
        conclusion=conclusion,
    )


ALLOWED = AllowedNumbers()


def test_label_numbers_are_not_legal_numbers_and_codes_after_labels_are_rejected() -> None:
    _, v = scan_numbers_v2(_out(("Áp dụng Nhóm 1 và hạng 2.", ["S1"])), {}, ALLOWED, set())
    assert v == {}
    t = {"N2": _fact("N2", "1", None)}
    _, v = scan_numbers_v2(_out(("Áp dụng Nhóm {N2}.", ["S1"])), t, ALLOWED, set())
    assert [i.kind for i in v["p0"]] == ["nhan_bang_ma"]


@pytest.mark.parametrize("text", ["khoản 500.000 đồng", "mục 30 ngày", "nhóm 3 người", "mức 5%"])
def test_quantities_after_label_words_are_still_violations(text: str) -> None:
    tok = next(w for w in text.replace("%", "").split() if w[0].isdigit())
    i = text.index(tok)
    iss = [NumberIssue(kind="chu_so", text=tok, start=i, end=i + len(tok))]
    assert filter_issues(text, iss, set()) == iss


def test_year_only_allowed_when_verbatim_in_sources() -> None:
    assert years_in(["Bộ luật Hình sự năm 2015"]) == {2015}
    out = _out(("Theo Bộ luật năm 2015 và năm 2099.", ["S1"]))
    _, v = scan_numbers_v2(out, {}, ALLOWED, {2015})
    assert [i.text for i in v["p0"]] == ["năm 2099"]


def test_substitution_requires_unique_code_same_value_unit_and_cited_source() -> None:
    def run(table: list[NumberFact], text: str = "Lưu trong 03 năm.", sids=("S1",)) -> str:
        i = text.index("03")
        iss = [NumberIssue(kind="chu_so", text="03", start=i, end=i + 2)]
        return substitute_numbers(text, iss, table, set(sids))[0]

    f = _fact("N1", "3", "năm")
    assert run([f]) == "Lưu trong {N1}."
    assert run([f, _fact("N2", "3", "năm")]) == "Lưu trong 03 năm."  # hai mã → không đoán
    assert run([_fact("N1", "3", "tháng")]) == "Lưu trong 03 năm."
    assert run([f], sids=("S2",)) == "Lưu trong 03 năm."
    assert run([f], text="Lưu 03 bản.") == "Lưu 03 bản."  # không đơn vị
    assert run([_fact("N1", "3", "năm", kind="tuoc_quyen")]) == "Lưu trong 03 năm."


@pytest.mark.parametrize(("tok", "unit"), [("800.000", "đồng"), ("02", "điểm")])
def test_fines_and_points_are_never_substituted(tok: str, unit: str) -> None:
    text = f"Bị {tok} {unit}."
    iss = [NumberIssue(kind="chu_so", text=tok, start=3, end=3 + len(tok))]
    f = _fact("N1", str(int(tok.replace(".", ""))), unit)
    assert substitute_numbers(text, iss, [f], {"S1"}) == (text, [])


def test_markers_removed_and_number_inside_becomes_code() -> None:
    assert strip_markers("⟦{N1}⟧") == "{N1}"
    t = {"N1": _fact("N1", "3", "năm")}
    out, v = scan_numbers_v2(_out(("Lưu trong ⟦03 năm⟧.", ["S1/b"])), t, ALLOWED, set())
    assert out.points[0].text == "Lưu trong {N1}." and v == {}
    assert out.points[0].numbers == ["N1"]


def test_repair_only_changes_parts_with_violations() -> None:
    a = _out(("Sạch.", ["S1"]), ("Phạt 9 đồng.", ["S1"]), conclusion="KL.")
    b = _out(("Bị đổi.", ["S1"]), ("Phạt {N1}.", ["S1"]), conclusion="KL khác.")
    b = b.model_copy(update={"status": "insufficient"})
    viol = {"p1": [NumberIssue(kind="chu_so", text="9", start=5, end=6)]}
    r = keep_clean_parts(a, viol, b)
    assert [p.text for p in r.points] == ["Sạch.", "Phạt {N1}."]
    assert r.conclusion == "KL." and r.status == "answered"
    assert keep_clean_parts(a, viol, _out(("Một ý.", ["S1"]))).points[0].text == "Một ý."


def test_conclusion_with_number_of_uncited_source_is_dropped() -> None:
    t = {"N1": _fact("N1", "60", "km/h", src="S1"), "N2": _fact("N2", "50", "km/h", src="S2")}
    assert drop_uncited_conclusion("Ô tô {N1}. Xe gắn máy {N2}.", t, {"S1"}) == ("Ô tô {N1}.", 1)


SRC = {"S1": CitableSource("S1", "c", K3, "NĐ 168", frozenset({"ND168-2024/D6/K16/a"}))}


def _cite(store, ref: str, point: str, text: str, facts=None):
    return resolve_citation_v2(
        ref, SRC, store, D, validity_filter=True, point=point, source_texts={"S1": text},
        facts=facts or {},
    )  # fmt: skip


def test_valid_label_unchanged(mini_store) -> None:
    c = _cite(mini_store, "S1/a", "x y z", "")
    assert (c.status, c.unit_id) == ("ok", f"{K3}/a")


def test_article_prefix_stripped(mini_store) -> None:
    assert _cite(mini_store, "S1/K6/a", "x y", "").unit_id == f"{K3}/a"
    assert _cite(mini_store, "S1/D6", "x y", "").unit_id == K3
    # điểm không tồn tại trong chunk → không nhận
    assert _cite(mini_store, "S1/K6/y", "x y", "").status == "diem_khong_ton_tai"


def test_bare_point_matches_number_used_by_the_claim(mini_store) -> None:
    f = _fact("N1", "4", "điểm", kind="tru_diem", unit_id="ND168-2024/D6/K16/a")
    # chunk không có Điểm ⇒ nhãn "a" chỉ có thể là Điểm nêu số (nối bằng BI_TRU_DIEM)
    src = {"S1": CitableSource("S1", "c", "LUAT36-2024/D6/K1", "NĐ 168", SRC["S1"].fact_units)}

    def mk(ref: str, point: str):
        return resolve_citation_v2(
            ref, src, mini_store, D, validity_filter=True, point=point, source_texts={"S1": ""},
            facts={"N1": f},
        )  # fmt: skip

    c = mk("S1/a", "Bị trừ {N1}.")
    assert (c.status, c.unit_id) == ("ok_bang_so", "ND168-2024/D6/K16/a")
    assert not mk("S1/z", "Bị trừ {N1}.").valid  # nhãn khác Điểm nêu số
    assert not mk("S1/a", "Bị trừ điểm.").valid  # ý không dùng con số đó


def test_fallback_to_source_needs_support_and_own_numbers(mini_store) -> None:
    text = "người điều khiển xe chạy quá tốc độ quy định trên đường"
    ok = _cite(mini_store, "S1/y", "Người điều khiển xe chạy quá tốc độ quy định.", text)
    assert (ok.status, ok.unit_id, ok.valid) == ("ok_cap_nguon", K3, True)
    bad = _cite(mini_store, "S1/y", "Xe gắn máy được đi tối đa trong khu dân cư.", text)
    assert bad.status == "diem_khong_ton_tai" and not bad.valid
    other = {"N1": _fact("N1", "5", "km", src="S2")}
    point = "Người điều khiển xe chạy quá tốc độ quy định {N1}."
    assert not _cite(mini_store, "S1/y", point, text, other).valid
    assert support("", text) == 0.0


def test_flag_off_keeps_old_prompt_hash() -> None:
    """Tắt (mặc định của lớp, mọi run M12–M14) ⇒ không có khoá ``verify_v2`` trong hash."""
    old = AnswerConfig()
    assert old.verify_v2 is False and "verify_v2" not in old.behaviour_dump()
    dev = load_answer_config(ROOT / "configs/dev_tuning/answer_verify2.yaml")
    main = load_answer_config(ROOT / "configs/answer.yaml")
    assert dev.verify_v2 and main.verify_v2  # M19: bật mặc định trong answer.yaml
    assert dev.behaviour_dump() == main.behaviour_dump()  # đúng cấu hình đã đo trên dev


@pytest.mark.parametrize(
    "text",
    ["nhóm 3 triệu đồng", "khoản 2 triệu đồng", "mục 2 tỷ", "mẫu 5 kg", "hạng 2 điểm", "1/3 năm"],
)
def test_quantity_hidden_behind_reference_word_is_detected(text: str) -> None:
    _, v = scan_numbers_v2(_out((f"Phạt {text}.", ["S1"])), {}, ALLOWED, set())
    assert [i.kind for i in v["p0"]] == ["chu_so"]


@pytest.mark.parametrize(
    "text",
    [
        "khoản 2 điểm a Điều 6",
        "Điều 7 người lái xe phải chấp hành",
        "điểm a khoản 2 Điều 6, Điều 7",
        "Nghị định 168/2024/NĐ-CP",
        "Phụ lục 2",
    ],
)
def test_real_references_are_not_flagged(text: str) -> None:
    assert scan_numbers_v2(_out((text, ["S1"])), {}, ALLOWED, set())[1] == {}


@pytest.mark.parametrize("text", ["từ 03 năm đến 05 năm", "03-05 năm", "03 đến 05 năm"])
def test_range_ends_are_not_substituted(text: str) -> None:
    t = {"N1": _fact("N1", "3", "năm"), "N2": _fact("N2", "5", "năm")}
    out, v = scan_numbers_v2(_out((text, ["S1"])), t, ALLOWED, set())
    assert out.points[0].text == text and v


def test_short_point_never_falls_back_to_source() -> None:
    assert support("Có quy định.", "Có quy định này.") == 0.0


def test_no_validity_filter_keeps_out_of_effect_flag(mini_store) -> None:
    """A2: nhãn sửa được nhưng unit hết hiệu lực → giữ, gắn cờ (không coi là ``ok``)."""
    old = date(2020, 1, 1)
    kw = {"point": "x", "source_texts": {}, "facts": {}}
    a2 = resolve_citation_v2("S1/D6", SRC, mini_store, old, validity_filter=False, **kw)
    assert (a2.status, a2.valid) == ("het_hieu_luc_khong_loc", True)
    g = resolve_citation_v2("S1/D6", SRC, mini_store, old, validity_filter=True, **kw)
    assert not g.valid


@pytest.mark.parametrize(
    ("text", "want"),
    [
        ("Điều 13 của Luật này. S1/1", "Điều 13 của Luật này."),
        ("bị phạt {N1} (theo S1/a).", "bị phạt {N1}."),
        ("Phạt (theo S1, S2/K3/a).", "Phạt."),
        ("[S2] Phạt {N1}.", "Phạt {N1}."),
        ("Theo S1, mức phạt {N1}.", "Theo S1, mức phạt {N1}."),
        ("Đường cao tốc (CT.01).", "Đường cao tốc (CT.01)."),
        ("Mẫu (S) 2", "Mẫu (S) 2"),
    ],
)
def test_raw_source_codes_are_removed_only_when_detached(text: str, want: str) -> None:
    assert strip_source_codes(text) == want


def test_concise_prompt_differs_from_answer_only_in_rule_2() -> None:
    from trafficlaw.llm.prompt_loader import load_prompt

    def split(name: str) -> tuple[str, str]:
        t = load_prompt(name).text
        i, j = t.index("2. `points`"), t.index("**Mỗi ý phải có ít nhất một nguồn**")
        return t[:i], t[j:]

    assert split("answer") == split("answer_concise")


@pytest.mark.parametrize("name", ["concise", "noextra"])
def test_m19_variants_change_exactly_one_thing(name: str) -> None:
    d = ROOT / "configs/dev_tuning"
    a = load_answer_config(d / "answer_verify2.yaml").behaviour_dump()
    b = load_answer_config(d / f"answer_{name}.yaml").behaviour_dump()
    flat = lambda x, p="": (  # noqa: E731
        {k2: v2 for k, v in x.items() for k2, v2 in flat(v, f"{p}{k}.").items()}
        if isinstance(x, dict)
        else {p: x}
    )
    fa, fb = flat(a), flat(b)
    diff = {k for k in fa | fb if fa.get(k) != fb.get(k)}
    assert diff == {"concise": {"prompt."}, "noextra": {"context.max_graph_extra."}}[name]
