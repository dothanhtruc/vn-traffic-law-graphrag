"""Cảnh báo của demo: mốc dữ liệu, Khoản lỗi thời (đọc từ ``amendment_todo.csv``), ngày áp dụng,
kết quả ``verify``."""

from __future__ import annotations

import csv
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict

from trafficlaw.demo.config import vn_date
from trafficlaw.graph.store import BaseGraphStore
from trafficlaw.pipeline.answer import AnswerResult
from trafficlaw.retrieval.analyze import QueryAnalysis
from trafficlaw.retrieval.catalog import is_same_or_related
from trafficlaw.verify.citations import full_label, unit_label

_EFF = re.compile(r"có hiệu lực[^“”]*?ngày (\d{1,2}) tháng (\d{1,2}) năm (\d{4})")


class DemoWarning(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: str
    level: Literal["info", "warn"] = "warn"
    text: str


@dataclass(frozen=True)
class StaleUnit:
    """Unit (hoặc cả văn bản, khi ``unit_id`` là mã văn bản) có thay đổi chưa đưa vào dữ liệu."""

    unit_id: str
    reason: str
    since: date | None
    detail: str

    def applies(self, as_of: date) -> bool:
        return self.since is None or as_of >= self.since


def _since(detail: str, source: str, store: BaseGraphStore) -> date | None:
    m = _EFF.search(detail)
    if m:
        return date(int(m[3]), int(m[2]), int(m[1]))
    doc = store.get_node(source.split("/", 1)[0])
    d = doc.props.get("hieu_luc_tu") if doc is not None and doc.label == "VanBan" else None
    return date.fromisoformat(str(d)) if d else None


def load_stale(
    path: str | Path,
    store: BaseGraphStore,
    reasons: Sequence[str],
    doc_reasons: Sequence[str] = (),
) -> list[StaleUnit]:
    """File thiếu → lỗi (không âm thầm bỏ cảnh báo)."""
    out = []
    with Path(path).open(encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            unit = r["unit_id"]
            if r["reason"] in doc_reasons and not unit:
                unit = r["doc_id"]
            elif r["reason"] not in reasons or not unit:
                continue
            detail = re.sub(r"^\[\^\d+\]\s*", "", r["detail"])
            since = _since(r["detail"], r["source_unit_id"], store)
            out.append(StaleUnit(unit, r["reason"], since, detail))
    return out


def stale_for(
    unit_ids: Iterable[str], as_of: date, stale: Sequence[StaleUnit]
) -> list[tuple[str, StaleUnit]]:
    """(unit được trích, thay đổi chưa có trong dữ liệu) — trùng, tổ tiên hoặc con cháu."""
    return [
        (u, s)
        for u in dict.fromkeys(unit_ids)
        for s in stale
        if s.applies(as_of) and is_same_or_related(u, s.unit_id)
    ]


def _date_warnings(res: AnswerResult, a: QueryAnalysis) -> list[DemoWarning]:
    others = [d for d in a.question_dates if d != res.as_of]
    if others and a.as_of_source != "cau_hoi":
        why = (
            "ô «Áp dụng tại ngày» được ưu tiên"
            if a.as_of_source == "tham_so"
            else "hệ thống không xác định được một ngày duy nhất"
        )
        text = (
            f"Câu hỏi có nêu ngày {', '.join(vn_date(d) for d in others)} nhưng câu trả lời áp"
            f" dụng ngày {vn_date(res.as_of)} ({why})."
        )
        return [DemoWarning(code="ngay_trong_cau_khong_dung", text=text)]
    if len(a.question_dates) > 1:
        text = f"Câu hỏi nêu nhiều ngày; câu trả lời chỉ áp dụng ngày {vn_date(res.as_of)}."
        return [DemoWarning(code="nhieu_ngay", text=text)]
    return []


def _verify_warnings(res: AnswerResult) -> list[DemoWarning]:
    v = res.verify
    codes = {i.code for i in v.issues}
    bad = v.n_citations - v.n_citations_valid
    lost = v.n_points_raw - v.n_points_kept
    rows = [
        (
            v.dropped_sentences > 0,
            "cau_bi_bo",
            f"Đã bỏ {v.dropped_sentences} câu chứa con số không kiểm được với nguồn.",
        ),
        (
            v.repaired and v.repair_status != "ok",
            "sua_so_loi",
            "Lượt sửa con số không thành công; phần chưa kiểm được đã bị bỏ.",
        ),
        (bad > 0, "trich_dan_bi_bo", f"Đã bỏ {bad} trích dẫn không hợp lệ."),
        (
            lost > 0,
            "y_bi_bo",
            f"Đã bỏ {lost} ý không còn nguồn hoặc nội dung kiểm được.",
        ),
        (
            "so_khong_thuoc_nguon_trich" in codes,
            "so_khac_nguon_trich",
            "Có con số lấy từ một nguồn khác với nguồn được trích; hãy đối chiếu bảng con số.",
        ),
        (
            "ma_so_lap" in codes,
            "ma_so_lap",
            "Có ý dùng lặp một con số; hãy đối chiếu nguyên văn.",
        ),
    ]
    return [DemoWarning(code=c, text=t) for cond, c, t in rows if cond]


def build_warnings(
    res: AnswerResult,
    analysis: QueryAnalysis | None,
    *,
    cutoff: date,
    stale: Sequence[StaleUnit],
    doc_labels: Mapping[str, str],
) -> list[DemoWarning]:
    out: list[DemoWarning] = []
    if res.as_of > cutoff:
        out.append(
            DemoWarning(
                code="sau_moc_du_lieu",
                text=f"Ngày áp dụng {vn_date(res.as_of)} sau mốc dữ liệu {vn_date(cutoff)}: văn"
                " bản ban hành hoặc sửa đổi sau mốc này chưa có trong hệ thống.",
            )
        )
    if analysis is not None:
        out += _date_warnings(res, analysis)
        if analysis.llm_status in ("error", "missing", "format_error"):
            out.append(
                DemoWarning(
                    code="phan_tich_llm_loi",
                    text="Bước phân tích câu hỏi bằng LLM không thành công; chỉ dùng luật có sẵn"
                    " (kết quả tìm kiếm có thể kém hơn).",
                )
            )
    if res.status != "ok":
        return out
    if res.retrieval is not None and not res.sources:
        out.append(
            DemoWarning(
                code="khong_co_nguon",
                text=f"Không có điều khoản nào trong dữ liệu có hiệu lực tại {vn_date(res.as_of)}.",
            )
        )
    cited = [c.unit_id for c in res.citations if c.unit_id and c.valid]
    for u, s in stale_for(cited, res.as_of, stale):
        doc = doc_labels.get(u.split("/", 1)[0], u.split("/", 1)[0])
        since = f"từ {vn_date(s.since)}" if s.since else "(không rõ từ ngày nào)"
        what = unit_label(s.unit_id) or "văn bản này"
        out.append(
            DemoWarning(
                code="khoan_loi_thoi",
                text=f"Nội dung trích {full_label(u, doc)} có thể đã LỖI THỜI: {what} có thay đổi"
                f" {since} mà dữ liệu chưa áp dụng — {s.detail}",
            )
        )
    if res.low_retrieval_score:
        out.append(
            DemoWarning(
                code="nguon_it_lien_quan",
                text="Các nguồn tìm được có điểm liên quan thấp (ngưỡng hiệu chỉnh trên reranker"
                " gốc, chưa hiệu chỉnh lại cho bản fine-tune — chỉ là tín hiệu gần đúng).",
            )
        )
    out += _verify_warnings(res)
    if any(s.truncated for s in res.sources):
        out.append(
            DemoWarning(
                code="nguon_bi_cat",
                level="info",
                text="Có nguồn dài bị cắt bớt khi đưa vào mô hình.",
            )
        )
    return out
