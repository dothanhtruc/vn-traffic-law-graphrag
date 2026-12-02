"""Đồ thị con của một câu trả lời → SVG (bố cục ba cột tất định, không JS, không tài nguyên ngoài).

Nút: nguồn ``S#`` (giữa); điều khoản lân cận mà truy hồi đã mở rộng tới từ nguồn (trái); chế tài /
trừ điểm / biện pháp và văn bản sửa đổi (phải). Mọi cạnh lấy từ ``GraphStore`` và đã lọc ``as_of``
(provenance của truy hồi chỉ dùng để chọn nút lân cận); riêng cạnh ``NEU_TAI`` là thuộc tính
``unit_id`` của nút chế tài. Nút lân cận không có cạnh nào được vẽ thì bỏ.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date
from html import escape

from pydantic import BaseModel, ConfigDict, Field

from trafficlaw.graph.store import SELF_REF_PROP, BaseGraphStore, GraphNode
from trafficlaw.pipeline.answer import AnswerResult
from trafficlaw.retrieval.catalog import is_same_or_related
from trafficlaw.retrieval.graph_expand import SANCTION_EDGES, SANCTION_LABELS
from trafficlaw.retrieval.retrieve import RetrievalResult
from trafficlaw.verify.citations import doc_label, full_label

EDGE_LABEL = {
    "DAN_CHIEU": "dẫn chiếu",
    "BI_XU_PHAT": "bị xử phạt",
    "BI_TRU_DIEM": "bị trừ điểm",
    "SUA_DOI": "sửa đổi",
    "BAI_BO": "bãi bỏ",
    "THAY_THE": "thay thế",
    "NEU_TAI": "nêu tại",
}
EDGE_COLOR = {
    "DAN_CHIEU": "#2563eb",
    "BI_XU_PHAT": "#b91c1c",
    "BI_TRU_DIEM": "#c2410c",
    "SUA_DOI": "#7c3aed",
    "BAI_BO": "#7c3aed",
    "THAY_THE": "#7c3aed",
    "NEU_TAI": "#6b7280",
}
KIND_COLOR = {
    "nguon": ("#dbeafe", "#1d4ed8"),
    "lan_can": ("#f3f4f6", "#6b7280"),
    "che_tai": ("#fee2e2", "#b91c1c"),
    "van_ban": ("#ede9fe", "#6d28d9"),
}
COLUMN = {"lan_can": 0, "nguon": 1, "che_tai": 2, "van_ban": 2}


class GNode(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    kind: str
    label: str
    tooltip: str


class GEdge(BaseModel):
    model_config = ConfigDict(extra="forbid")
    src: str
    dst: str
    type: str
    n: int = 1
    """Số cạnh trong đồ thị được gộp (nhiều Điểm của cùng Khoản)."""


class GraphView(BaseModel):
    model_config = ConfigDict(extra="forbid")
    as_of: date
    nodes: list[GNode] = Field(default_factory=list)
    edges: list[GEdge] = Field(default_factory=list)
    n_hidden: int = 0
    """Số nút bị ẩn do giới hạn."""


def _sanction_label(n: GraphNode) -> str:
    p = n.props
    if n.label == "DiemGPLX":
        return f"Trừ {p.get('so_diem')} điểm GPLX"
    return str(p.get("span") or p.get("name") or p.get("loai") or n.id)


def _doc(store: BaseGraphStore, unit: str) -> str:
    n = store.get_node(unit.split("/", 1)[0])
    return doc_label(n.props) if n is not None else unit


def build_graph_view(
    res: AnswerResult,
    retrieval: RetrievalResult | None,
    store: BaseGraphStore,
    sanctions: Mapping[str, Sequence[str]],
    *,
    max_nodes: int,
) -> GraphView:
    as_of = res.as_of
    view = GraphView(as_of=as_of)
    sids: dict[str, list[str]] = {}
    for s in res.sources:
        sids.setdefault(s.unit_id, []).append(s.sid)
    src_units = [u for u in sids if store.version_at(u, as_of) is not None]
    source_chunks = {s.chunk_id for s in res.sources}

    neigh: list[str] = []
    if retrieval is not None:
        cands = [
            p
            for p in retrieval.pool
            if p.unit_id not in sids
            and any(x.source == "graph" and x.seed in source_chunks for x in p.sources)
            and p.effective_from <= as_of
            and (p.effective_to is None or as_of <= p.effective_to)
            and store.version_at(p.unit_id, as_of) is not None
        ]
        cands.sort(key=lambda p: (-(p.rerank_score or 0.0), p.chunk_id))
        neigh = list(dict.fromkeys(p.unit_id for p in cands))

    # cạnh thật từ đồ thị, gộp về mức nút hiển thị
    raw: dict[tuple[str, str, str], int] = {}

    def add(a: str, b: str, t: str) -> None:
        if a != b:
            raw[(a, b, t)] = raw.get((a, b, t), 0) + 1

    shown = [*src_units, *neigh]
    sanction_ids: list[str] = []
    amend_docs: list[str] = []
    for u in shown:
        is_src = u in sids
        for su in store.subtree(u, as_of=as_of):
            v = store.version_at(su, as_of)
            if v is None:
                continue
            for e in store.out_edges(v.id, types=["DAN_CHIEU", *SANCTION_EDGES], as_of=as_of):
                if e.type == "DAN_CHIEU":
                    if SELF_REF_PROP in e.props or e.props.get("can_cu"):
                        continue
                    if "/" not in e.dst:
                        continue  # dẫn chiếu cấp văn bản
                    for w in shown:
                        # có ít nhất một đầu là nguồn (không vẽ lân cận ↔ lân cận)
                        if (is_src or w in sids) and is_same_or_related(w, e.dst):
                            add(u, w, e.type)
                    continue
                if is_src and e.dst not in sanction_ids:
                    sanction_ids.append(e.dst)
                add(u, e.dst, e.type)
            for sem in sanctions.get(su, ()):
                n = store.get_node(sem)
                if n is None or n.props.get("version_id") != v.id:
                    continue  # chế tài của phiên bản khác
                if is_src and sem not in sanction_ids:
                    sanction_ids.append(sem)
                add(sem, u, "NEU_TAI")
            if is_src:
                for e in store.amendments_of(su, as_of=as_of):
                    if e.src not in amend_docs:
                        amend_docs.append(e.src)
                    add(e.src, u, e.type)

    keep = [*src_units, *amend_docs, *sanction_ids]
    linked = {
        n
        for n in neigh
        if any(n in (a, b) and ({a, b} - {n}) <= {*src_units, *sanction_ids} for a, b, _t in raw)
    }
    order = [*keep, *[n for n in neigh if n in linked]]
    ids = order[:max_nodes]
    view.n_hidden = len(order) - len(ids)
    chosen = set(ids)
    edges = {k: n for k, n in raw.items() if k[0] in chosen and k[1] in chosen}
    touched = {x for a, b, _t in edges for x in (a, b)}
    for i in ids:
        n = store.get_node(i)
        if i in sids:
            lab = full_label(i, _doc(store, i))
            node = GNode(id=i, kind="nguon", label=f"{', '.join(sids[i])}: {lab}", tooltip=lab)
        elif i in amend_docs and n is not None:
            lab = doc_label(n.props)
            node = GNode(id=i, kind="van_ban", label=lab, tooltip=str(n.props.get("ten") or lab))
        elif n is not None and n.label in SANCTION_LABELS:
            lab = _sanction_label(n)
            node = GNode(id=i, kind="che_tai", label=lab, tooltip=lab)
        elif i in touched:
            lab = full_label(i, _doc(store, i))
            node = GNode(id=i, kind="lan_can", label=lab, tooltip=lab)
        else:
            continue
        view.nodes.append(node)
    view.edges = [GEdge(src=a, dst=b, type=t, n=n) for (a, b, t), n in sorted(edges.items())]
    return view


# --------------------------------------------------------------------------- SVG

_W, _H, _GAP_X, _GAP_Y, _PAD = 270, 44, 150, 16, 24


def _wrap(s: str, width: int = 40, lines: int = 2) -> list[str]:
    out: list[str] = []
    cur = ""
    for w in s.split():
        if cur and len(cur) + 1 + len(w) > width:
            out.append(cur)
            cur = w
        else:
            cur = f"{cur} {w}".strip()
    out.append(cur)
    if len(out) > lines:
        out = [*out[: lines - 1], out[lines - 1][: width - 1] + "…"]
    return out


def to_svg(view: GraphView) -> str:
    """SVG tĩnh; mọi nhãn được escape."""
    if not view.nodes:
        return "<p>Không có đồ thị con để hiển thị.</p>"
    cols: list[list[GNode]] = [[], [], []]
    for n in view.nodes:
        cols[COLUMN[n.kind]].append(n)
    used = [c for c in cols if c]
    height = max(len(c) for c in used) * (_H + _GAP_Y) + 2 * _PAD + 30
    width = len(used) * _W + (len(used) - 1) * _GAP_X + 2 * _PAD + 60
    pos: dict[str, tuple[float, float]] = {}
    for ci, col in enumerate(used):
        x = _PAD + 30 + ci * (_W + _GAP_X)
        top = (height - 30 - len(col) * (_H + _GAP_Y)) / 2
        for ri, n in enumerate(col):
            pos[n.id] = (x, top + ri * (_H + _GAP_Y))
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}"'
        f' width="{width}" style="max-width:100%;height:auto" role="img"'
        ' aria-label="Đồ thị con" font-family="sans-serif">',
        f'<rect width="{width}" height="{height}" fill="#ffffff"/>',
    ]
    for t in sorted({e.type for e in view.edges}):
        out.append(
            f'<marker id="m-{escape(t)}" viewBox="0 0 8 8" refX="8" refY="4" markerWidth="7"'
            f' markerHeight="7" orient="auto"><path d="M0,0 L8,4 L0,8 z"'
            f' fill="{EDGE_COLOR.get(t, "#374151")}"/></marker>'
        )
    labels = []
    for i, e in enumerate(view.edges):
        (x1, y1), (x2, y2) = pos[e.src], pos[e.dst]
        y1c, y2c = y1 + _H / 2, y2 + _H / 2
        if x1 < x2:
            a, b = x1 + _W, x2
            c1, c2 = a + _GAP_X / 2, b - _GAP_X / 2
        elif x1 > x2:
            a, b = x1, x2 + _W
            c1, c2 = a - _GAP_X / 2, b + _GAP_X / 2
        else:
            a = b = x1
            c1 = c2 = x1 - 46
        # lệch nhẹ để các cạnh song song không đè nhau
        dy = (i % 5 - 2) * 4
        color = EDGE_COLOR.get(e.type, "#374151")
        dash = ' stroke-dasharray="5 4"' if e.type == "NEU_TAI" else ""
        name = EDGE_LABEL.get(e.type, e.type) + (f" (×{e.n})" if e.n > 1 else "")
        out.append(
            f'<path d="M{a:.1f},{y1c + dy:.1f} C{c1:.1f},{y1c + dy:.1f} {c2:.1f},{y2c + dy:.1f}'
            f' {b:.1f},{y2c + dy:.1f}" fill="none" stroke="{color}" stroke-width="1.4"{dash}'
            f' marker-end="url(#m-{escape(e.type)})"><title>{escape(name)}</title></path>'
        )
        if e.n and x1 != x2:
            mx, my = (a + b) / 2, (y1c + y2c) / 2 + dy
            labels.append((mx, my, name, color))
    if len(labels) <= 14:
        for mx, my, name, color in labels:
            out.append(
                f'<text x="{mx:.1f}" y="{my - 3:.1f}" font-size="10" text-anchor="middle"'
                f' fill="{color}" stroke="#ffffff" stroke-width="3" paint-order="stroke">'
                f"{escape(name)}</text>"
            )
    for n in view.nodes:
        x, y = pos[n.id]
        fill, stroke = KIND_COLOR[n.kind]
        out.append(
            f'<g><title>{escape(n.tooltip)}</title><rect x="{x:.1f}" y="{y:.1f}" width="{_W}"'
            f' height="{_H}" rx="7" fill="{fill}" stroke="{stroke}"/>'
        )
        ls = _wrap(n.label)
        for li, ln in enumerate(ls):
            ty = y + _H / 2 + 4 + (li - (len(ls) - 1) / 2) * 14
            out.append(
                f'<text x="{x + 10:.1f}" y="{ty:.1f}" font-size="12" fill="#111827">'
                f"{escape(ln)}</text>"
            )
        out.append("</g>")
    lx = float(_PAD)
    for t in sorted({e.type for e in view.edges}):
        out.append(
            f'<line x1="{lx}" y1="{height - 16}" x2="{lx + 22}" y2="{height - 16}"'
            f' stroke="{EDGE_COLOR.get(t, "#374151")}" stroke-width="2"/>'
            f'<text x="{lx + 28}" y="{height - 12}" font-size="11" fill="#374151">'
            f"{escape(EDGE_LABEL.get(t, t))}</text>"
        )
        lx += 130
    out.append("</svg>")
    return "".join(out)
