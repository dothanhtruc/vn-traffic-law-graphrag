"""``AnswerResult`` → mô hình hiển thị (M15).

Chỉ lấy phần **đã qua verify** (``points``/``conclusion``/``citations`` hợp lệ/``numbers``); không
bao giờ lấy ``llm_text``/``llm_output``. B0 đi đường riêng (:func:`build_baseline_view`): con số chỉ
được đếm, không được kiểm, và trạng thái từng trích dẫn tự khai được hiện ra.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from trafficlaw.demo.config import vn_date
from trafficlaw.demo.graph_view import GraphView, build_graph_view
from trafficlaw.demo.provision import ProvisionView, provision
from trafficlaw.demo.warnings import DemoWarning, StaleUnit, build_warnings, stale_for
from trafficlaw.graph.store import BaseGraphStore
from trafficlaw.pipeline.answer import NO_POINT_TEXT, AnswerResult
from trafficlaw.retrieval.catalog import ChunkCatalog
from trafficlaw.retrieval.retrieve import RetrievalResult
from trafficlaw.verify.citations import Citation, full_label

AS_OF_LABEL = {
    "tham_so": "theo ô «Áp dụng tại ngày»",
    "cau_hoi": "đọc từ câu hỏi",
    "mac_dinh": "hôm nay (không chọn ngày, câu hỏi không nêu một ngày xác định)",
}
REFUSAL_LABEL = {
    "insufficient": "Hệ thống từ chối: các nguồn tìm được không đủ để trả lời.",
    "out_of_scope": "Hệ thống từ chối: câu hỏi ngoài phạm vi luật giao thông đường bộ.",
}
MSG_ERROR = "Mô hình ngôn ngữ không phản hồi. Hãy thử lại sau."
MSG_FORMAT = "Mô hình trả lời sai định dạng nên kết quả bị loại. Hãy thử diễn đạt lại câu hỏi."
MSG_EMPTY = "Không còn ý nào có nguồn kiểm được sau bước kiểm tra nên không hiển thị câu trả lời."

FREE_CITE_LABEL = {
    "ok": "điều khoản có thật và có hiệu lực (không có nghĩa là nội dung đúng)",
    "khong_ton_tai": "KHÔNG TỒN TẠI trong dữ liệu",
    "het_hieu_luc": "không có hiệu lực tại ngày áp dụng",
    "van_ban_khong_ro": "văn bản không có trong dữ liệu — không kiểm được",
}


class CitationView(BaseModel):
    model_config = ConfigDict(extra="forbid")
    label: str
    unit_id: str
    sid: str | None
    via_number: bool = False
    """Trích bằng con số nối qua đồ thị (``ok_bang_so``), không nằm trong chunk."""
    whole_source: bool = False
    """Hậu kiểm v2 (``ok_cap_nguon``): nhãn điểm của mô hình không khớp, trích cả khoản/đoạn."""
    """Trích bằng con số nối qua đồ thị (``ok_bang_so``), không nằm trong chunk."""


class PointView(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str
    citations: list[CitationView]


class NumberView(BaseModel):
    model_config = ConfigDict(extra="forbid")
    rendered: str
    source: str
    where: str
    description: str


class SourceView(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sid: str
    unit_id: str
    label: str
    doc: str
    effective_from: date
    effective_to: date | None
    in_effect: bool
    stale: bool
    origin: str
    """``top`` | ``graph``."""
    edge_type: str | None
    score: float | None
    amendments: list[str]
    text: str
    """Nguyên văn chunk (đúng trạng thái)."""


class AnswerView(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str
    as_of: date
    as_of_label: str
    config_name: str
    state: Literal["answered", "refused", "empty", "error"]
    message: str = ""
    points: list[PointView] = Field(default_factory=list)
    conclusion: str = ""
    numbers: list[NumberView] = Field(default_factory=list)
    sources: list[SourceView] = Field(default_factory=list)
    provisions: dict[str, ProvisionView] = Field(default_factory=dict)
    warnings: list[DemoWarning] = Field(default_factory=list)
    models: list[tuple[str, str]] = Field(default_factory=list)
    graph: GraphView | None = None
    cached: bool = False
    replay_from: str | None = None


class FreeCitationView(BaseModel):
    model_config = ConfigDict(extra="forbid")
    label: str
    status: str
    ok: bool


class BaselinePoint(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str
    citations: list[FreeCitationView]


class BaselineView(BaseModel):
    model_config = ConfigDict(extra="forbid")
    as_of: date
    state: Literal["answered", "refused", "error"]
    message: str = ""
    points: list[BaselinePoint] = Field(default_factory=list)
    conclusion: str = ""
    n_free_numbers: int = 0
    replay_from: str | None = None


def _cites(cs: Sequence[Citation]) -> list[CitationView]:
    out: dict[str, CitationView] = {}
    for c in cs:
        if c.valid and c.unit_id:
            out.setdefault(
                c.unit_id,
                CitationView(
                    label=c.label or c.unit_id,
                    unit_id=c.unit_id,
                    sid=c.sid,
                    via_number=c.status == "ok_bang_so",
                    whole_source=c.status == "ok_cap_nguon",
                ),
            )
    return list(out.values())


def _all_points_dropped(res: AnswerResult) -> bool:
    codes = {i.code for i in res.verify.issues}
    return not res.points and ("khong_con_y_nao" in codes or res.conclusion == NO_POINT_TEXT)


def _amendment(s: str, doc_labels: Mapping[str, str]) -> str:
    """``SUA_DOI:ND238-2026:2026-08-15`` (``SourceRef.amendments``) → chuỗi đọc được."""
    et, did, ef = s.split(":", 2)
    name = {"BAI_BO": "bãi bỏ", "THAY_THE": "thay thế"}.get(et, "sửa đổi/bổ sung")
    when = vn_date(date.fromisoformat(ef)) if ef != "None" else "không rõ ngày"
    return f"{name} bởi {doc_labels.get(did, did)} từ {when}"


def _models(res: AnswerResult, ret: RetrievalResult | None) -> list[tuple[str, str]]:
    s = res.serve or {}
    rev = str(s.get("revision") or "chưa ghim")
    out = [("LLM", f"{s.get('served_model') or res.model_id} @ {rev[:12]}")]
    if ret is not None and ret.embedding is not None:
        out.append(("Embedding", f"{ret.embedding.key} @ {str(ret.embedding.revision)[:12]}"))
    if ret is not None and ret.reranker is not None:
        out.append(("Reranker", f"{ret.reranker.key} @ {str(ret.reranker.revision)[:12]}"))
    return out


def build_view(
    res: AnswerResult,
    ret: RetrievalResult | None,
    *,
    store: BaseGraphStore,
    catalog: ChunkCatalog,
    doc_labels: Mapping[str, str],
    stale: Sequence[StaleUnit],
    cutoff: date,
    sanctions: Mapping[str, Sequence[str]],
    max_graph_nodes: int,
    cached: bool = False,
    replay_from: str | None = None,
) -> AnswerView:
    analysis = ret.analysis if ret is not None else None
    src = res.retrieval.as_of_source if res.retrieval is not None else "tham_so"
    view = AnswerView(
        question=res.question,
        as_of=res.as_of,
        as_of_label=AS_OF_LABEL.get(src, src),
        config_name=res.config_name,
        state="answered",
        warnings=build_warnings(
            res, analysis, cutoff=cutoff, stale=stale, doc_labels=dict(doc_labels)
        ),
        models=_models(res, ret),
        cached=cached,
        replay_from=replay_from,
    )
    if res.status != "ok":
        view.state = "error"
        view.message = MSG_FORMAT if res.status == "format_error" else MSG_ERROR
        return view
    for s in res.sources:
        view.sources.append(
            SourceView(
                sid=s.sid,
                unit_id=s.unit_id,
                label=s.label,
                doc=s.doc_label,
                effective_from=s.effective_from,
                effective_to=s.effective_to,
                in_effect=s.in_effect,
                stale=bool(stale_for([s.unit_id], res.as_of, stale)),
                origin=s.origin,
                edge_type=s.edge_type,
                score=s.score,
                amendments=[_amendment(a, doc_labels) for a in s.amendments],
                text=catalog.get(s.chunk_id).text,
            )
        )
    view.graph = build_graph_view(res, ret, store, sanctions, max_nodes=max_graph_nodes)
    if _all_points_dropped(res):
        # hậu kiểm v2: mô hình có trả lời nhưng mọi ý bị loại ⇒ insufficient + NO_POINT_TEXT;
        # không phải từ chối của mô hình, không hiện kết luận cố định đó như câu trả lời
        view.state, view.message = "empty", MSG_EMPTY
        return view
    if res.answer_status in REFUSAL_LABEL:
        view.state = "refused"
        view.message = REFUSAL_LABEL[str(res.answer_status)]
    elif not res.points:
        # kết luận không kèm ý nào có nguồn: số đã kiểm nhưng không có trích dẫn ⇒ không hiện
        view.state, view.message = "empty", MSG_EMPTY
        return view
    for p in res.points:
        view.points.append(PointView(text=p.text, citations=_cites(p.citations)))
    view.conclusion = res.conclusion
    desc = {f.id: f.description for f in res.number_table}
    for n in res.numbers:
        doc = doc_labels.get(n.unit_id.split("/", 1)[0], "")
        view.numbers.append(
            NumberView(
                rendered=n.rendered,
                source=n.source,
                where=full_label(n.unit_id, doc) if n.unit_id else "",
                description=desc.get(n.id, ""),
            )
        )
    for c in (c for p in view.points for c in p.citations):
        if c.unit_id not in view.provisions:
            view.provisions[c.unit_id] = provision(store, c.unit_id, res.as_of)
    return view


def build_baseline_view(res: AnswerResult, replay_from: str | None = None) -> BaselineView:
    """Khung so sánh B0 (không RAG) — văn bản LLM chưa kiểm, luôn kèm nhãn cảnh báo khi vẽ."""
    out = BaselineView(as_of=res.as_of, state="answered", replay_from=replay_from)
    if res.status != "ok":
        out.state = "error"
        out.message = MSG_FORMAT if res.status == "format_error" else MSG_ERROR
        return out
    if res.answer_status in REFUSAL_LABEL:
        out.state = "refused"
        out.message = "Mô hình tự chọn từ chối."
    out.n_free_numbers = res.verify.n_free_numbers
    out.conclusion = res.conclusion
    for p in res.points:
        out.points.append(
            BaselinePoint(
                text=p.text,
                citations=[
                    FreeCitationView(
                        label=c.label or c.ref,
                        status=FREE_CITE_LABEL.get(c.status, c.status),
                        ok=c.valid,
                    )
                    for c in p.citations
                ],
            )
        )
    return out


def view_record(view: AnswerView) -> dict[str, Any]:
    """Phần ghi kèm khi người xem bấm đánh giá."""
    return {
        "question": view.question,
        "as_of": view.as_of.isoformat(),
        "as_of_label": view.as_of_label,
        "config": view.config_name,
        "state": view.state,
        "points": [
            {"text": p.text, "citations": [c.unit_id for c in p.citations]} for p in view.points
        ],
        "conclusion": view.conclusion,
        "models": [list(m) for m in view.models],
        "replay_from": view.replay_from,
    }
