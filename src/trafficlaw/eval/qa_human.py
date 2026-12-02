"""Câu hỏi do NGƯỜI viết (M19): gợi ý điều khoản, đọc file người viết xuất từ phiếu.

- Công cụ chỉ gợi ý **điều khoản**; câu hỏi, đáp án, gold do người viết (không LLM, không Claude).
- Mọi gold phải thuộc điều khoản **chưa dùng làm positive khi fine-tune** (M14): nếu không, cấu hình
  dùng embedding/reranker fine-tune được lợi so với cấu hình gốc.
- Hai phần tách file: ``dev`` (chỉnh cấu hình; không đụng gold test) và ``khoa`` (chỉ mở một lần ở
  lượt chạy test cuối; không đụng gold dev và điều khoản của phần ``dev``).

Hàm thuần, không I/O.
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from trafficlaw.eval.qa_plan import PlanConfig, Suggestion, plan_suggestions, suggested_numbers
from trafficlaw.eval.qa_schema import QAItem, RequiredNumber
from trafficlaw.eval.qa_validate import (
    GraphView,
    Issue,
    Targets,
    ValidateConfig,
    ValidateResult,
    validate_items,
)
from trafficlaw.eval.textsim import near_pairs
from trafficlaw.graph.store import BaseGraphStore, GraphNode
from trafficlaw.verify.citations import unit_label

FORMAT = "human-questions-1"
Part = Literal["dev", "khoa"]
PARTS: tuple[Part, ...] = ("dev", "khoa")

#: Số câu cần mỗi loại (``theo_thoi_diem`` tính theo cặp). Loại hiếm điều khoản sạch chọn trước.
NEED: dict[Part, dict[str, int]] = {
    "dev": {"tru_diem": 2, "so_sanh": 3, "muc_phat": 6, "theo_thoi_diem": 1, "da_buoc": 9,
            "hanh_vi_cam_nghia_vu": 3, "thu_tuc_tham_quyen": 5},
    "khoa": {"tru_diem": 4, "bien_phap": 4, "so_sanh": 8, "muc_phat": 10, "theo_thoi_diem": 2,
             "da_buoc": 12, "hanh_vi_cam_nghia_vu": 6, "thu_tuc_tham_quyen": 8},
}  # fmt: skip
SPARE = 1.5
"""Số gợi ý = ``ceil(NEED × SPARE)`` để người viết bỏ qua được gợi ý khó."""
N_OOS = {"dev": 0, "khoa": 4}
"""Số ô câu ngoài phạm vi (không có gợi ý điều khoản)."""


def related(a: str, b: str) -> bool:
    return a == b or a.startswith(b + "/") or b.startswith(a + "/")


def touches(unit: str, units: set[str]) -> bool:
    return any(related(unit, u) for u in units)


def _rank(key: str, s: str) -> str:
    return hashlib.sha256(f"42:human_q:{key}:{s}".encode()).hexdigest()


EXCLUDE_TITLE = (
    r"(?i)chuyển tiếp|phạm vi điều chỉnh|đối tượng áp dụng|hiệu lực|thi hành|tổ chức thực hiện"
    r"|thẩm quyền xử phạt|thẩm quyền của|quản lý nhà nước|lộ trình"
)
"""Tiêu đề Điều không gợi ý: khó viết thành câu hỏi của người dân."""


def _dates_chunks(s: Suggestion) -> list[tuple[date, list[Any]]]:
    if s.qtype == "theo_thoi_diem":
        return [(d, [c]) for d, c in zip(s.dates, s.chunks, strict=False)]
    return [(d, list(s.chunks)) for d in s.dates]


def extra_units(gv: GraphView, shown: Sequence[str], d: date) -> list[str]:
    """Unit nêu chế tài nối với các đoạn trên phiếu nhưng nằm ngoài các đoạn đó."""
    out: list[str] = []
    for n in _sanctions(gv, shown, d):
        u = str(n.props.get("unit_id"))
        if gv.unit(u) and not any(related(u, x) for x in [*shown, *out]):
            out.append(u)
    return out


def _units(s: Suggestion, gv: GraphView) -> list[str]:
    """Mọi unit người viết có thể chọn làm gold ở gợi ý này (gồm chế tài ngoài đoạn)."""
    out = [*(s.gold_units or [])]
    for d, chunks in _dates_chunks(s):
        shown = [c.unit_id for c in chunks]
        out += [*shown, *extra_units(gv, shown, d)]
    return list(dict.fromkeys(out))


def pick(
    store: BaseGraphStore,
    qtype: str,
    n: int,
    ok: Callable[[str], bool],
    used: set[str],
    cfg: PlanConfig,
) -> list[Suggestion]:
    """``n`` gợi ý loại ``qtype`` mà **mọi** unit đều qua ``ok`` và chưa dùng ở gợi ý khác. Chọn
    tất định theo sha256; ``used`` cập nhật tại chỗ."""
    targets = Targets(
        total=10**6,
        tier={"A": 70, "B": 20, "C": 5, "historical": 5},
        question_type={qtype: 10**6},
    )
    sugg, _ = plan_suggestions(store, targets, cfg, set())
    gv = GraphView(store)
    out: list[Suggestion] = []
    for s in sorted(sugg, key=lambda s: _rank(qtype, s.chunks[-1].chunk_id)):
        if len(out) >= n:
            break
        if s.qtype in ("da_buoc", "so_sanh") and len(s.chunks) < 2:
            continue  # đích là Phụ lục / không có đoạn thứ hai để đọc
        if any(not c.covers(d) for d, cs in _dates_chunks(s) for c in cs):
            continue  # đoạn thứ hai của đa bước có thể đã hết hiệu lực (lỗi lập gợi ý của M9)
        us = _units(s, gv)
        if not all(ok(u) for u in us) or any(touches(u, used) for u in us):
            continue
        if qtype == "theo_thoi_diem" and len(s.chunks) < 2:
            continue  # "trước mốc chưa có hiệu lực": đáp án từ chối, không viết
        used.update(us)
        out.append(s)
    return out


def plan(
    store: BaseGraphStore,
    *,
    trained: set[str],
    test_gold: set[str],
    dev_gold: set[str],
    need: Mapping[Part, Mapping[str, int]] = NEED,
    spare: float = SPARE,
    cfg: PlanConfig | None = None,
) -> tuple[dict[Part, list[Suggestion]], dict[str, Any]]:
    """Gợi ý cho hai phần. Cả hai ưu tiên điều khoản ngoài gold test **và** gold dev; thiếu thì
    ``dev`` lấy trong gold dev (không bao giờ chạm gold test), ``khoa`` lấy trong gold test (không
    bao giờ chạm gold dev; đếm ở ``khoa_trong_test``)."""
    cfg = replace(cfg or PlanConfig(), so_sanh_min=0.4, exclude_dieu_title=EXCLUDE_TITLE)
    used: set[str] = set()

    def clean(u: str) -> bool:
        return not touches(u, trained)

    def off_test(u: str) -> bool:
        return clean(u) and not touches(u, test_gold)

    def off_dev(u: str) -> bool:
        return clean(u) and not touches(u, dev_gold)

    out: dict[Part, list[Suggestion]] = {"dev": [], "khoa": []}
    stats: dict[str, Any] = {"thieu": {}, "khoa_trong_test": {}}
    types = list(dict.fromkeys([*need["khoa"], *need["dev"]]))
    for t in types:
        for part in PARTS:
            n = -(-int(need[part].get(t, 0) * spare * 100) // 100)
            if not n:
                continue
            if part == "dev":
                got = pick(store, t, n, lambda u: off_test(u) and off_dev(u), used, cfg)
                got += pick(store, t, n - len(got), off_test, used, cfg)
            else:
                got = pick(store, t, n, lambda u: off_dev(u) and off_test(u), used, cfg)
                more = pick(store, t, n - len(got), off_dev, used, cfg)
                stats["khoa_trong_test"][t] = len(more)
                got += more
            if len(got) < n:
                stats["thieu"][f"{part}:{t}"] = f"{len(got)}/{n}"
            out[part] += got
    return out, stats


# --------------------------------------------------------------------------- mục của phiếu


def _vn(d: date) -> str:
    return d.strftime("%d/%m/%Y")


def _so_hieu(gv: GraphView, unit: str) -> str:
    doc = unit.split("/")[0]
    return str(gv.doc(doc).get("so_hieu") or doc)


def _options(gv: GraphView, unit: str, d: date) -> list[dict[str, str]]:
    """Unit + Điểm/Khoản con hiệu lực tại ``d`` (ô chọn gold)."""
    out = []
    for u in gv.store.subtree(unit, as_of=d):
        if gv.unit(u) is None or (t := gv.text_at(u, d)) == "":
            continue
        label = f"{unit_label(u)} — {_so_hieu(gv, u)}"
        out.append({"unit": u, "label": label, "text": t})
    return out


def _sanctions(gv: GraphView, units: Sequence[str], d: date) -> list[GraphNode]:
    """Nút chế tài nối từ phiên bản hiệu lực của các unit (kể cả cây con)."""
    out: dict[str, GraphNode] = {}
    for u in units:
        for x in gv.store.subtree(u, as_of=d):
            v = gv.store.version_at(x, d)
            if v is None:
                continue
            for e in gv.store.out_edges(v.id, types=["BI_XU_PHAT", "BI_TRU_DIEM"], as_of=d):
                if (n := gv.store.get_node(e.dst)) is not None:
                    out[n.id] = n
    return [out[k] for k in sorted(out)]


def _stated(gv: GraphView, units: Sequence[str], d: date) -> list[GraphNode]:
    """Nút chế tài nêu ngay trong các đoạn (vd khoản trừ điểm)."""
    vids = {
        v.id
        for u in units
        for x in gv.store.subtree(u, as_of=d)
        if (v := gv.store.version_at(x, d)) is not None
    }
    out = [
        n
        for lab in ("CheTai", "DiemGPLX")
        for n in gv.store.nodes_by_label(lab)
        if n.props.get("version_id") in vids
    ]
    return sorted(out, key=lambda n: n.id)


def form_item(s: Suggestion, sid: str, gv: GraphView) -> dict[str, Any]:
    """Một gợi ý trên phiếu: nguyên văn theo từng ngày hỏi, ô gold, con số gợi ý (rule M8)."""
    blocks: list[dict[str, Any]] = []
    golds: dict[str, dict[str, Any]] = {}
    numbers: list[dict[str, Any]] = []
    for d, chunks in _dates_chunks(s):
        shown = [c.unit_id for c in chunks]
        for c in chunks:
            blocks.append(
                {"title": f"{_so_hieu(gv, c.unit_id)} — {unit_label(c.unit_id)}",
                 "date": _vn(d), "text": c.text}
            )  # fmt: skip
        sem = _sanctions(gv, shown, d)
        extra = extra_units(gv, shown, d)
        for u in extra:
            up = gv.store.get_nodes(gv.store.ancestors(u))
            parents = [a for a, n in up.items() if n.label in ("Dieu", "Khoan")]
            lead = [t for a in sorted(parents, key=len) if (t := gv.text_at(a, d))]
            body = [t for x in gv.store.subtree(u, as_of=d) if (t := gv.text_at(x, d))]
            blocks.append(
                {"title": f"Chế tài nối với đoạn trên: {_so_hieu(gv, u)} — {unit_label(u)}",
                 "date": _vn(d), "text": "\n".join([*lead, *body])}
            )  # fmt: skip
        for u in [*shown, *extra]:
            for o in _options(gv, u, d):
                golds.setdefault(o["unit"], {**o, "dates": []})["dates"].append(d.isoformat())
        for x in suggested_numbers([*_stated(gv, shown, d), *sem]):
            if x not in numbers:
                numbers.append(x)
    return {
        "sid": sid,
        "type": s.qtype,
        "dates": [d.isoformat() for d in s.dates],
        "blocks": blocks,
        "golds": list(golds.values()),
        "numbers": numbers,
    }


def oos_item(sid: str, d: date) -> dict[str, Any]:
    return {"sid": sid, "type": "ngoai_pham_vi", "dates": [d.isoformat()], "blocks": [],
            "golds": [], "numbers": []}  # fmt: skip


# --------------------------------------------------------------------------- file người viết


class HNumber(BaseModel):
    model_config = ConfigDict(extra="forbid")
    value: float
    unit: str


class HAnswer(BaseModel):
    """Đáp án tại một ngày (cặp ``theo_thoi_diem`` có hai)."""

    model_config = ConfigDict(extra="forbid")
    as_of: date
    answer: str
    gold_units: list[str] = Field(default_factory=list)
    numbers: list[HNumber] = Field(default_factory=list)


class HQuestion(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sid: str
    question: str
    answers: list[HAnswer] = Field(min_length=1, max_length=2)
    note: str = ""
    ai: bool = False
    """Người viết đánh dấu có AI hỗ trợ ⇒ không được ghi là câu người viết (không nhập)."""


class HFile(BaseModel):
    model_config = ConfigDict(extra="forbid")
    format: Literal["human-questions-1"]
    part: Part
    form_sha256: str
    nguoi_viet: str = Field(min_length=1)
    tu_viet: bool
    """Người viết xác nhận tự viết, không dùng AI."""
    questions: list[HQuestion]


class HumanFileError(ValueError):
    pass


def to_items(f: HFile, form: Mapping[str, Any], tier_of: Callable[[str], str | None]) -> list[dict]:
    """File người viết → dòng ``QAItem`` (chưa validate pháp lý). Sai khuôn → ``HumanFileError``."""
    if not f.tu_viet:
        raise HumanFileError("chưa xác nhận tự viết")
    if f.form_sha256 != form["form_sha256"] or f.part != form["part"]:
        raise HumanFileError("file không thuộc phiếu này")
    by = {x["sid"]: x for x in form["items"]}
    dup = [k for k, n in Counter(q.sid for q in f.questions).items() if n > 1]
    if dup:
        raise HumanFileError(f"trùng mã {dup}")
    rows: list[dict] = []
    for q in f.questions:
        if q.ai:
            continue
        it = by.get(q.sid)
        if it is None:
            raise HumanFileError(f"{q.sid} không có trong phiếu")
        if [a.as_of.isoformat() for a in q.answers] != it["dates"]:
            raise HumanFileError(f"{q.sid}: ngày khác phiếu")
        pair = len(q.answers) == 2
        for a, suf in zip(q.answers, "ab", strict=False):
            live = {g["unit"] for g in it["golds"] if a.as_of.isoformat() in g["dates"]}
            strange = [u for u in a.gold_units if u not in live]
            if strange:
                raise HumanFileError(f"{q.sid}: điều khoản ngoài phiếu {strange}")
            tiers = [t for u in a.gold_units if (t := tier_of(u))]
            item = QAItem(
                qid=f"h-{q.sid}" + (suf if pair else ""),
                question=q.question,
                as_of=a.as_of,
                question_type=it["type"],
                tier=tiers[0] if tiers else None,  # type: ignore[arg-type]
                answer=a.answer,
                gold_units=a.gold_units,
                required_numbers=[
                    RequiredNumber(
                        value=int(n.value) if n.value == int(n.value) else n.value,
                        unit=n.unit,  # type: ignore[arg-type]
                    )
                    for n in a.numbers
                ],
                source="human",
                pair_id=f"h-{q.sid}" if pair else None,
                notes=q.note or None,
            )
            rows.append(item.model_dump(mode="json"))
    return rows


COPY_LIMIT, WORD_LIMIT = 10, 40
"""Cùng ngưỡng với phiếu (``question_form.html``): câu người dân hỏi, không chép luật."""
_REF_RE = re.compile(
    r"(?<![^\W_])(?:điều|khoản)\s+\d|(?<![^\W_])điểm\s+[a-zđ](?![^\W_])|\d+/\d{4}/", re.I
)


def _syl(t: str) -> list[str]:
    return re.findall(r"[^\W_]+", unicodedata.normalize("NFC", t).lower())


def longest_copy(question: str, text: str) -> int:
    """Số âm tiết liên tiếp dài nhất của câu hỏi có nguyên trong văn bản."""
    a, b = _syl(question), _syl(text)
    best, prev = 0, [0] * (len(b) + 1)
    for x in a:
        cur = [0] * (len(b) + 1)
        for j, y in enumerate(b, 1):
            if x == y:
                cur[j] = prev[j - 1] + 1
                best = max(best, cur[j])
        prev = cur
    return best


def check(
    rows: Sequence[Mapping[str, Any]],
    form: Mapping[str, Any],
    store: BaseGraphStore,
    other_questions: Sequence[str],
    cfg: ValidateConfig,
    *,
    copy_limit: int = COPY_LIMIT,
) -> ValidateResult:
    """Validator M9 + gần trùng câu đã có (test/train/val/dev/phần kia) + chép nguyên văn."""
    res = validate_items(rows, "test", store, replace(cfg, targets=None))
    for i, _j, s in near_pairs(
        [it.question for it in res.items], other_questions, threshold=cfg.near_dup
    ):
        res.issues.append(
            Issue("error", "gan_trung_cau_cu", res.items[i].qid, f"cosine {s:.2f} với câu đã có")
        )
    text = {f"h-{x['sid']}": " ".join(b["text"] for b in x["blocks"]) for x in form["items"]}
    for it in res.items:
        base = it.pair_id or it.qid
        if (n := longest_copy(it.question, text.get(base, ""))) >= copy_limit:
            res.issues.append(
                Issue("error", "chep_nguyen_van", it.qid, f"{n} âm tiết liền trùng văn bản")
            )
        if len(it.question.split()) > WORD_LIMIT:
            res.issues.append(Issue("error", "cau_hoi_dai", it.qid, "quá dài"))
        if _REF_RE.search(it.question):
            res.issues.append(Issue("error", "neu_dieu_khoan", it.qid, "nêu số Điều/khoản"))
    return res


@dataclass(frozen=True)
class CheckSummary:
    """Tóm tắt **không chứa nội dung câu** (dùng được cho phần khoá)."""

    n_items: int
    types: dict[str, int]
    errors: list[tuple[str | None, str]]
    warnings: list[tuple[str | None, str]]


def summarize(res: ValidateResult) -> CheckSummary:
    return CheckSummary(
        len(res.items),
        dict(sorted(Counter(str(i.question_type) for i in res.items).items())),
        sorted({(i.qid, i.code) for i in res.issues if i.level == "error"}, key=str),
        sorted({(i.qid, i.code) for i in res.issues if i.level == "warning"}, key=str),
    )


__all__ = [
    "FORMAT",
    "NEED",
    "N_OOS",
    "PARTS",
    "HFile",
    "HumanFileError",
    "check",
    "form_item",
    "longest_copy",
    "oos_item",
    "pick",
    "plan",
    "related",
    "summarize",
    "to_items",
    "touches",
]
