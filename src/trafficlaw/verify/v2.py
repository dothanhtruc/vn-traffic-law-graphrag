"""Hậu kiểm v2 (M18) — hàm thuần, bật bằng ``verify_v2`` trong ``answer.yaml`` (mặc định tắt).

Sửa các lỗi của M12/M13 tìm thấy khi chẩn đoán trên dev + val (không dùng test):

- ký hiệu ``⟦…⟧`` của bảng con số lọt vào câu trả lời → bỏ ký hiệu;
- nhãn phân loại ("Nhóm 1", "hạng 2") bị coi là con số pháp lý, lượt sửa thay bằng ``{N2}`` làm
  **đổi nghĩa** ("Nhóm 2" → "Nhóm 1") → nhãn không phải vi phạm; mã đứng ngay sau từ chỉ nhãn là
  vi phạm ``nhan_bang_ma``;
- số + đơn vị chép nguyên văn từ nguồn được trích của chính ý → đổi thành mã ``{N#}``, chỉ khi bảng
  con số của các nguồn đó có **đúng một** mã khớp cả giá trị lẫn đơn vị;
- mã nguồn thô ("S1/1", "(theo S1/a)") trong văn bản → bỏ (bản 01/12/2026);
- năm nêu nguyên văn trong nguồn ("Bộ luật … năm 2015") không phải vi phạm;
- lượt sửa viết lại cả những ý không vi phạm → giữ bản gốc của các ý đó (``keep_clean_parts``);
- kết luận nêu con số của nguồn không được ý nào còn lại trích → bỏ câu đó (trước đây chỉ gắn cờ).

Nhãn trích dẫn: xem :func:`resolve_citation_v2`.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from datetime import date

from trafficlaw.graph.store import BaseGraphStore
from trafficlaw.verify.citations import (
    CitableSource,
    Citation,
    CitationStatus,
    full_label,
    resolve_citation,
)
from trafficlaw.verify.numbers import (
    _UNIT_RE,
    NUM_RE,
    NumberFact,
    NumberIssue,
    dec_str,
    nfc,
    placeholders,
    split_sentences,
    to_decimal,
)

MIN_SUPPORT = 0.7
"""Tỷ lệ bigram âm tiết của ý có trong nguồn. Chọn trên val (M18): giữ 86% ý trích dẫn đúng, nhận
nhầm 9% cặp (ý, nguồn khác cùng câu hỏi)."""

MIN_BIGRAMS = 4
NODE_ONLY_UNITS = ("đồng", "điểm")
"""Tiền phạt, điểm trừ chỉ được lấy từ nút đồ thị: không tự thay từ số trong văn bản."""

_QTY_AFTER = r"\s*(?:trăm|nghìn|ngàn|triệu|tỷ|tỉ)(?![\wÀ-ỹ])"
_QTY_UNIT = (
    rf"(?:{_QTY_AFTER}|\s*%|\s+(?:đồng|km/h|km|kg|tấn|tuổi)(?![\wÀ-ỹ])"
    r"|\s+(?:tháng|năm|ngày)(?![\wÀ-ỹ])(?!\s+\d)|\s+điểm(?![\wÀ-ỹ])(?!\s+[a-zđ]\d?(?![\wÀ-ỹ])))"
)
"""Đại lượng sau số. Không tính: "khoản 2 điểm a", "Điều 5 tháng 1", "Điều 7 người lái xe"."""
_LABEL_WORDS = r"(?:nhóm|hạng|mẫu số|mẫu|phụ lục|điều|khoản|chương|mục)"
_LABEL_NUM_RE = re.compile(
    rf"(?<![\wÀ-ỹ]){_LABEL_WORDS}\s+\d+(?![.,]?\d)(?!{_QTY_AFTER})(?!{_UNIT_RE.pattern})", re.I
)
_LABEL_CODE_RE = re.compile(rf"(?<![\wÀ-ỹ]){_LABEL_WORDS}\s+\{{\s*N\d+\s*\}}", re.I)
_LABELLED_QTY_RE = re.compile(rf"(?<![\wÀ-ỹ]){_LABEL_WORDS}\s+(\d+(?:[.,]\d+)*){_QTY_UNIT}", re.I)
"""Lỗ hổng M12: "khoản 2 triệu đồng", "mẫu 5 kg" bị hiểu là dẫn chiếu nên không bị dò."""
_FRACTION_RE = re.compile(rf"(?<![\d/])\d+/\d+(?={_QTY_UNIT})", re.I)
"""Lỗ hổng M12: "1/3 năm" bị hiểu là số hiệu văn bản."""
_RANGE_BEFORE_RE = re.compile(r"(?:đến|tới|[-–])\s*$", re.I)
_RANGE_AFTER_RE = re.compile(r"\s*(?:đến|tới|[-–])(?![\wÀ-ỹ])", re.I)
_SREF = r"S\d+(?:/[KkDd]?\d*[a-zđ]?\d*)*"
_SOURCE_PAREN_RE = re.compile(
    rf"\s*[(\[]\s*(?:theo\s+|xem\s+|nguồn\s+)?{_SREF}(?:\s*[,;]\s*{_SREF})*\s*[)\]]", re.I
)
_SOURCE_TAIL_RE = re.compile(rf"([.;])\s+{_SREF}(?:\s*[,;]\s*{_SREF})*\s*\.?\s*$")
_YEAR_TEXT_RE = re.compile(r"\bnăm\s+(\d{4})\b", re.I)


def strip_markers(text: str) -> str:
    return text.replace("⟦", "").replace("⟧", "")


def strip_source_codes(text: str) -> str:
    """Bỏ mã nguồn thô LLM viết vào văn bản: trong ngoặc ("(theo S1/a)", "[S2]") hoặc đứng cuối câu
    ("… Điều 13. S1/1"). Mã nằm giữa câu (thành phần ngữ pháp) giữ nguyên."""
    return _SOURCE_TAIL_RE.sub(r"\1", _SOURCE_PAREN_RE.sub("", text)).strip()


def years_in(texts: Iterable[str]) -> set[int]:
    return {int(m.group(1)) for t in texts for m in _YEAR_TEXT_RE.finditer(nfc(t))}


def filter_issues(
    text: str, issues: Sequence[NumberIssue], source_years: set[int]
) -> list[NumberIssue]:
    """Bỏ vi phạm giả (nhãn phân loại, năm nguyên văn trong nguồn), thêm ``nhan_bang_ma``."""
    t = nfc(text)
    labels = [(m.start(), m.end()) for m in _LABEL_NUM_RE.finditer(t)]
    seen = {(i.start, i.end) for i in issues}
    hidden = [m.span(1) for m in _LABELLED_QTY_RE.finditer(t)]
    hidden += [m.span() for m in _FRACTION_RE.finditer(t)]
    out = []
    for i in issues:
        if i.kind == "chu_so" and any(a <= i.start and i.end <= b for a, b in labels):
            continue
        if i.kind == "ngay":
            m = _YEAR_TEXT_RE.fullmatch(i.text)
            if m and int(m.group(1)) in source_years:
                continue
        out.append(i)
    out += [
        NumberIssue(kind="nhan_bang_ma", text=m.group(0), start=m.start(), end=m.end())
        for m in _LABEL_CODE_RE.finditer(t)
    ]
    out += [
        NumberIssue(kind="chu_so", text=t[a:b], start=a, end=b)
        for a, b in hidden
        if (a, b) not in seen
    ]
    return sorted(out, key=lambda i: (i.start, i.end))


def substitute_numbers(
    text: str, issues: Sequence[NumberIssue], table: Iterable[NumberFact], sids: set[str]
) -> tuple[str, list[str]]:
    """Đổi ``03 năm`` → ``{N#}`` khi đúng một mã **số trong văn bản** (không phải khung phạt) của
    các nguồn được trích có cùng giá trị và đơn vị. Trả (text, mã đã thêm). Nhiều mã khớp (dù cùng
    giá trị) hoặc số không đơn vị → không đổi."""
    facts = [f for f in table if f.source in sids and f.kind == "van_ban" and f.unit]
    t = nfc(text)
    added: list[str] = []
    for i in sorted(issues, key=lambda i: -i.start):
        if i.kind != "chu_so" or not NUM_RE.fullmatch(i.text):
            continue
        d, u = to_decimal(i.text), _UNIT_RE.match(t, i.end)
        if d is None or u is None or u.group(1) in NODE_ONLY_UNITS:
            continue
        if _RANGE_BEFORE_RE.search(t[: i.start]) or _RANGE_AFTER_RE.match(t, u.end()):
            continue  # một đầu của khoảng: ghép hai số có thể tạo khoảng không có trong văn bản
        hit = [f for f in facts if f.values == [dec_str(d)] and f.unit == u.group(1)]
        if len(hit) != 1:
            continue
        t = t[: i.start] + "{" + hit[0].id + "}" + t[u.end() :]
        added.insert(0, hit[0].id)
    return t, added


def drop_uncited_conclusion(
    text: str, table: Mapping[str, NumberFact], cited: set[str]
) -> tuple[str, int]:
    """Bỏ câu của kết luận chứa mã số thuộc nguồn không ý nào còn lại trích."""
    kept, dropped = [], 0
    for s, e in split_sentences(text):
        seg = text[s:e]
        if any(n in table and table[n].source not in cited for n in placeholders(seg)):
            dropped += 1
        else:
            kept.append(seg)
    return "".join(kept).strip(), dropped


# --------------------------------------------------------------------------- trích dẫn


def _bigrams(text: str) -> set[tuple[str, str]]:
    s = re.findall(r"[^\W\d_]+", nfc(text).lower())
    return set(zip(s, s[1:], strict=False))


def support(point: str, source: str) -> float:
    """Tỷ lệ bigram âm tiết của ``point`` (bỏ mã số) có trong ``source``; ý quá ngắn → 0."""
    a = _bigrams(re.sub(r"\{\s*N\d+\s*\}", " ", point))
    return len(a & _bigrams(source)) / len(a) if len(a) >= MIN_BIGRAMS else 0.0


def resolve_citation_v2(
    ref: str,
    sources: Mapping[str, CitableSource],
    store: BaseGraphStore,
    as_of: date,
    *,
    validity_filter: bool,
    point: str,
    source_texts: Mapping[str, str],
    facts: Mapping[str, NumberFact],
) -> Citation:
    """Như M12; chỉ khi nhãn không khớp (``diem_khong_ton_tai``) mới thử, theo thứ tự:

    1. ``S2/K23/a`` với 23 là số **Điều** của chunk → điểm a của chunk; ``S2/K23`` → cả chunk;
    2. nhãn Điểm trùng Điểm nêu một con số mà ý **đang dùng** (cùng nguồn, duy nhất) →
       ``ok_bang_so``;
    3. nguồn đủ hỗ trợ từ vựng cho ý (``support`` ≥ ``MIN_SUPPORT``) và mọi mã số của ý thuộc nguồn
       đó → trích **cả chunk** (``ok_cap_nguon``), bỏ nhãn sai.

    Không khớp bước nào → giữ ``diem_khong_ton_tai``."""
    c = resolve_citation(ref, sources, store, as_of, validity_filter=validity_filter)
    if c.status != "diem_khong_ton_tai" or c.sid is None:
        return c
    src = sources[c.sid]
    label = ref.strip().strip("[]").partition("/")[2].replace(" ", "")
    toks = [x for x in label.split("/") if x]
    dieu = next((p[1:] for p in src.unit_id.split("/") if re.fullmatch(r"D\d+[a-z]?", p)), None)
    used = [facts[n] for n in placeholders(point) if n in facts]
    unit: str | None = None
    status: CitationStatus = "ok"
    if dieu and toks and re.fullmatch(rf"(?:[KkDd]|Điều|điều)?{dieu}", toks[0]):
        if len(toks) == 1:
            unit = src.unit_id
        else:
            cand = "/".join([src.unit_id, *toks[1:]])
            if cand in store.subtree(src.unit_id, as_of=as_of if validity_filter else None):
                unit = cand
    if unit is None and len(toks) == 1 and re.fullmatch(r"[a-zđ]\d*", toks[0]):
        hits = {
            f.unit_id
            for f in used
            if f.source == c.sid
            and f.unit_id in src.fact_units
            and f.unit_id.endswith("/" + toks[0])
        }
        if len(hits) == 1:
            unit, status = hits.pop(), "ok_bang_so"
    if (
        unit is None
        and support(point, source_texts.get(c.sid, "")) >= MIN_SUPPORT
        and all(f.source == c.sid for f in used)
    ):
        unit, status = src.unit_id, "ok_cap_nguon"
    if unit is None:
        return c
    if store.version_at(unit, as_of) is None:
        if validity_filter:
            return c
        status = "het_hieu_luc_khong_loc"  # A2: giữ và gắn cờ như M12
    return Citation(
        ref=ref,
        status=status,
        sid=c.sid,
        unit_id=unit,
        chunk_id=src.chunk_id,
        label=full_label(unit, src.doc_label),
    )


__all__ = [
    "MIN_SUPPORT",
    "drop_uncited_conclusion",
    "filter_issues",
    "resolve_citation_v2",
    "strip_markers",
    "strip_source_codes",
    "substitute_numbers",
    "support",
    "years_in",
]
