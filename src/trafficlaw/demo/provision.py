"""Nguyên văn điều khoản đúng phiên bản tại ngày áp dụng + lịch sử (``GraphStore.version_at``)."""

from __future__ import annotations

from datetime import date

from pydantic import BaseModel, ConfigDict, Field

from trafficlaw.graph.store import BaseGraphStore
from trafficlaw.verify.citations import doc_label, full_label, unit_label

TEXT_LABELS = frozenset({"Dieu", "Khoan", "Diem", "PhuLuc"})


class Block(BaseModel):
    """Một đơn vị hiển thị; ``role``: ``cha`` (câu dẫn) | ``chinh`` | ``con``."""

    model_config = ConfigDict(extra="forbid")
    unit_id: str
    role: str
    text: str
    version_id: str
    effective_from: date | None
    effective_to: date | None


class HistoryItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type: str
    doc: str
    """Văn bản gây thay đổi."""
    unit: str
    """Đơn vị bị tác động (nhãn đọc được; rỗng = cả văn bản)."""
    effective_from: date | None
    future: bool
    """Có hiệu lực sau ngày áp dụng."""


class VersionRow(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: int
    effective_from: date | None
    effective_to: date | None
    status: str
    current: bool


class ProvisionView(BaseModel):
    model_config = ConfigDict(extra="forbid")
    unit_id: str
    label: str
    as_of: date
    found: bool
    message: str = ""
    blocks: list[Block] = Field(default_factory=list)
    versions: list[VersionRow] = Field(default_factory=list)
    history: list[HistoryItem] = Field(default_factory=list)


def _d(v: object) -> date | None:
    return date.fromisoformat(str(v)) if v else None


def _block(store: BaseGraphStore, unit: str, as_of: date, role: str) -> Block | None:
    v = store.version_at(unit, as_of)
    if v is None:
        return None
    return Block(
        unit_id=unit,
        role=role,
        text=str(v.props.get("text") or ""),
        version_id=v.id,
        effective_from=_d(v.props.get("effective_from")),
        effective_to=_d(v.props.get("effective_to")),
    )


def _history(
    store: BaseGraphStore, units: list[str], doc_id: str, as_of: date
) -> list[HistoryItem]:
    out: list[HistoryItem] = []
    for u in dict.fromkeys([*units, doc_id]):
        for e in store.amendments_of(u):
            # cấp văn bản: chỉ bãi bỏ/thay thế (SUA_DOI cấp văn bản đã có ở cấp Khoản)
            if u == doc_id and e.type == "SUA_DOI":
                continue
            ef = _d(e.props.get("effective_from"))
            src = store.get_node(e.src)
            out.append(
                HistoryItem(
                    type=e.type,
                    doc=doc_label(src.props) if src is not None else e.src,
                    unit="" if u == doc_id else unit_label(u),
                    effective_from=ef,
                    future=ef is not None and ef > as_of,
                )
            )
    return sorted(out, key=lambda h: (h.effective_from or date.min, h.unit, h.doc, h.type))


def _rows(store: BaseGraphStore, unit_id: str, current_id: str | None) -> list[VersionRow]:
    return [
        VersionRow(
            version=int(v.props.get("version", 0)),
            effective_from=_d(v.props.get("effective_from")),
            effective_to=_d(v.props.get("effective_to")),
            status=str(v.props.get("status")),
            current=v.id == current_id,
        )
        for v in store.versions(unit_id)
    ]


def provision(store: BaseGraphStore, unit_id: str, as_of: date) -> ProvisionView:
    """Câu dẫn của cha + nguyên văn unit và cây con, đều ở phiên bản hiệu lực tại ``as_of``."""
    doc_id = unit_id.split("/", 1)[0]
    doc = store.get_node(doc_id)
    out = ProvisionView(
        unit_id=unit_id,
        label=full_label(unit_id, doc_label(doc.props) if doc is not None else doc_id),
        as_of=as_of,
        found=False,
    )
    node = store.get_node(unit_id)
    if node is None or node.label not in TEXT_LABELS:
        out.message = "Điều khoản này không có trong dữ liệu của hệ thống."
        return out
    cur = store.version_at(unit_id, as_of)
    out.versions = _rows(store, unit_id, cur.id if cur is not None else None)
    anc = []
    for a in reversed(store.ancestors(unit_id)):
        n = store.get_node(a)
        if n is not None and n.label in TEXT_LABELS:
            anc.append(a)
    # cây con không lọc ngày: lịch sử nêu cả Điểm đã bị bãi bỏ hoặc chưa hiệu lực
    out.history = _history(store, [*anc, unit_id, *store.subtree(unit_id)], doc_id, as_of)
    if cur is None:
        starts = [r.effective_from for r in out.versions if r.effective_from]
        if store.version_at(unit_id, as_of, include_repealed=True) is not None:
            out.message = "Điều khoản này đã bị bãi bỏ tại ngày áp dụng."
        elif starts and min(starts) > as_of:
            out.message = "Điều khoản này chưa có hiệu lực tại ngày áp dụng."
        else:
            out.message = "Điều khoản này không có hiệu lực tại ngày áp dụng."
        return out
    out.found = True
    order = [(a, "cha") for a in anc] + [(unit_id, "chinh")]
    order += [(u, "con") for u in store.subtree(unit_id, as_of=as_of)[1:]]
    for u, role in order:
        b = _block(store, u, as_of, role)
        if b is not None:
            out.blocks.append(b)
    return out
