"""Mô hình hiển thị → HTML. Mọi chuỗi từ câu hỏi/LLM/văn bản đi qua :func:`esc`."""

from __future__ import annotations

from collections.abc import Sequence
from html import escape

from trafficlaw.demo.config import vn_date
from trafficlaw.demo.graph_view import to_svg
from trafficlaw.demo.provision import HistoryItem, ProvisionView
from trafficlaw.demo.view import AnswerView, BaselineView, SourceView
from trafficlaw.demo.warnings import DemoWarning

STATUS_LABEL = {"active": "còn nguyên", "amended": "đã bị sửa", "repealed": "bãi bỏ"}
HISTORY_LABEL = {"SUA_DOI": "Sửa đổi, bổ sung", "BAI_BO": "Bãi bỏ", "THAY_THE": "Thay thế"}

CSS = """
.tl-card{border:1px solid #d1d5db;border-radius:10px;padding:14px 16px;background:#fff;
 color:#111827;line-height:1.55;font-size:15px}
.tl-card *{color:inherit}
.tl-q{font-weight:600;margin-bottom:6px}
.tl-meta{font-size:13px;color:#4b5563 !important;margin:2px 0 8px}
.tl-warn{background:#fef3c7;border-left:4px solid #d97706;padding:6px 10px;margin:6px 0;
 font-size:14px}
.tl-info{background:#e0f2fe;border-left:4px solid #0284c7;padding:6px 10px;margin:6px 0;
 font-size:14px}
.tl-ref{background:#f3f4f6;border-left:4px solid #6b7280;padding:8px 12px;margin:6px 0}
.tl-point{margin:10px 0}
.tl-cite{margin:4px 0 4px 14px;border:1px solid #bfdbfe;border-radius:8px;background:#eff6ff}
.tl-cite>summary{cursor:pointer;padding:4px 10px;font-size:13.5px;color:#1d4ed8 !important}
.tl-prov{padding:6px 14px 12px;background:#fff;border-radius:0 0 8px 8px}
.tl-text{white-space:pre-wrap;margin:4px 0}
.tl-cha{color:#6b7280 !important}
.tl-chinh{background:#fef9c3;padding:2px 4px}
.tl-con{margin-left:16px}
.tl-small{font-size:12.5px;color:#4b5563 !important}
.tl-table{border-collapse:collapse;width:100%;font-size:13.5px}
.tl-table th,.tl-table td{border:1px solid #d1d5db;padding:5px 8px;text-align:left;
 vertical-align:top}
.tl-table th{background:#f3f4f6}
.tl-b0{border:2px dashed #b91c1c}
.tl-b0h{background:#fee2e2;color:#7f1d1d !important;font-weight:700;padding:8px 10px;
 margin-bottom:8px}
.tl-bad{color:#b91c1c !important;font-weight:600}
.tl-banner{background:#7f1d1d;color:#fff;font-weight:700;padding:8px 12px;border-radius:8px}
.tl-scroll{overflow-x:auto}
"""


def esc(s: object) -> str:
    return escape(str(s), quote=True)


def _warnings(ws: Sequence[DemoWarning]) -> str:
    return "".join(
        f'<div class="tl-{"info" if w.level == "info" else "warn"}">'
        f"{'ℹ️' if w.level == 'info' else '⚠️'} {esc(w.text)}</div>"
        for w in ws
    )


def _hist(items: Sequence[HistoryItem]) -> str:
    if not items:
        return ""
    rows = []
    for h in items:
        what = esc(h.unit) if h.unit else "cả văn bản"
        fut = " <b>(sau ngày áp dụng)</b>" if h.future else ""
        rows.append(
            f"<li>{esc(HISTORY_LABEL.get(h.type, h.type))} {what} — {esc(h.doc)}, từ"
            f" {esc(vn_date(h.effective_from) if h.effective_from else 'không rõ ngày')}{fut}</li>"
        )
    return f'<div class="tl-small"><b>Lịch sử sửa đổi</b><ul>{"".join(rows)}</ul></div>'


def render_provision(p: ProvisionView) -> str:
    out = [f'<div class="tl-small">Phiên bản tại ngày {esc(vn_date(p.as_of))}</div>']
    if not p.found:
        out.append(f'<div class="tl-warn">⚠️ {esc(p.message)}</div>')
    main = next((b for b in p.blocks if b.role == "chinh"), None)
    if main is not None:
        out.append(
            f'<div class="tl-small">Áp dụng từ {esc(vn_date(main.effective_from))} đến'
            f" {esc(vn_date(main.effective_to))}</div>"
        )
    for b in p.blocks:
        own = ""
        if main is not None and b.role == "con" and b.effective_from != main.effective_from:
            own = f' <span class="tl-small">[từ {esc(vn_date(b.effective_from))}]</span>'
        out.append(f'<div class="tl-text tl-{esc(b.role)}">{esc(b.text)}{own}</div>')
    if len(p.versions) > 1 or not p.found:
        rows = "".join(
            f"<li>bản {v.version}: {esc(vn_date(v.effective_from))} →"
            f" {esc(vn_date(v.effective_to))} ({esc(STATUS_LABEL.get(v.status, v.status))})"
            f"{' ← đang xem' if v.current else ''}</li>"
            for v in p.versions
        )
        out.append(f'<div class="tl-small"><b>Các phiên bản</b><ul>{rows}</ul></div>')
    out.append(_hist(p.history))
    return f'<div class="tl-prov">{"".join(out)}</div>'


def _replay(when: str | None) -> str:
    if not when:
        return ""
    return (
        f'<div class="tl-info"><b>Phát lại từ bản ghi ngày {esc(when)}</b> — không có mô hình nào'
        " đang chạy.</div>"
    )


def render_answer(v: AnswerView) -> str:
    out = [
        f'<div class="tl-q">Hỏi: {esc(v.question)}</div>',
        f'<div class="tl-meta">Áp dụng pháp luật tại ngày <b>{esc(vn_date(v.as_of))}</b> —'
        f" {esc(v.as_of_label)}.</div>",
        _replay(v.replay_from),
        _warnings(v.warnings),
    ]
    if v.message:
        out.append(f'<div class="tl-ref">{esc(v.message)}</div>')
    for p in v.points:
        out.append(f'<div class="tl-point"><div class="tl-text">• {esc(p.text)}</div>')
        for c in p.citations:
            pv = v.provisions.get(c.unit_id)
            via = " — nêu mức áp dụng, nối qua đồ thị" if c.via_number else ""
            if c.whole_source:
                via = " — cả khoản (nhãn điểm mô hình ghi không khớp)"
            body = render_provision(pv) if pv is not None else ""
            out.append(
                f'<details class="tl-cite"><summary>📖 {esc(c.label)}{esc(via)}</summary>'
                f"{body}</details>"
            )
        out.append("</div>")
    if v.conclusion:
        out.append(f'<div class="tl-text"><b>Kết luận:</b> {esc(v.conclusion)}</div>')
    if v.numbers:
        rows = "".join(
            f"<tr><td>{esc(n.rendered)}</td><td>{esc(n.source)}</td><td>{esc(n.where)}</td></tr>"
            for n in v.numbers
        )
        out.append(
            '<details class="tl-small"><summary>Con số đã đối chiếu với nguồn</summary>'
            '<table class="tl-table"><tr><th>Con số</th><th>Nguồn</th><th>Nêu tại</th></tr>'
            f"{rows}</table></details>"
        )
    ms = " · ".join(f"{esc(k)}: {esc(m)}" for k, m in v.models)
    tail = " · lấy từ bộ nhớ đệm của phiên demo" if v.cached and not v.replay_from else ""
    out.append(f'<div class="tl-small">{ms}{tail}</div>')
    return f'<div class="tl-card">{"".join(out)}</div>'


def _source_row(s: SourceView) -> str:
    eff = f"{vn_date(s.effective_from)} → {vn_date(s.effective_to)}"
    state = "có hiệu lực" if s.in_effect else "KHÔNG có hiệu lực"
    am = "<br>".join(esc(a) for a in s.amendments) or "—"
    origin = "tìm kiếm" if s.origin == "top" else f"đồ thị ({s.edge_type or ''})"
    score = f"{s.score:.2f}" if s.score is not None else "—"
    stale = '<br><span class="tl-bad">có thể lỗi thời</span>' if s.stale else ""
    return (
        f"<tr><td>{esc(s.sid)}</td><td><details><summary>{esc(s.label)} — {esc(s.doc)}</summary>"
        f'<div class="tl-text">{esc(s.text)}</div></details></td>'
        f"<td>{esc(eff)}<br>{esc(state)}{stale}</td><td>{am}</td>"
        f"<td>{esc(origin)}</td><td>{esc(score)}</td></tr>"
    )


def render_sources(v: AnswerView | None) -> str:
    if v is None or not v.sources:
        return '<div class="tl-card">Chưa có nguồn.</div>'
    return (
        '<div class="tl-card tl-scroll"><table class="tl-table"><tr><th>Mã</th>'
        "<th>Điều khoản (bấm để xem)</th><th>Hiệu lực</th><th>Văn bản sửa đổi</th>"
        "<th>Đến từ</th><th>Điểm rerank</th></tr>"
        f'{"".join(_source_row(s) for s in v.sources)}</table><div class="tl-small">Điểm rerank là'
        " logit thô của mô hình, chỉ so được giữa các nguồn của cùng một câu hỏi. Nguồn là điều"
        " khoản đã đưa vào mô hình; không phải nguồn nào cũng được trích.</div></div>"
    )


def render_graph(v: AnswerView | None) -> str:
    if v is None or v.graph is None:
        return '<div class="tl-card">Chưa có đồ thị con.</div>'
    hid = f" Ẩn {v.graph.n_hidden} nút do giới hạn." if v.graph.n_hidden else ""
    return (
        f'<div class="tl-card tl-scroll">{to_svg(v.graph)}<div class="tl-small">Quan hệ có hiệu'
        f" lực tại {esc(vn_date(v.graph.as_of))}. Xanh: nguồn; xám: điều khoản lân cận truy hồi đã"
        f" mở rộng tới; đỏ: chế tài; tím: văn bản sửa đổi.{hid}</div></div>"
    )


def render_baseline(b: BaselineView | None) -> str:
    if b is None:
        return '<div class="tl-card">Chưa bật so sánh.</div>'
    out = [
        '<div class="tl-b0h">LLM KHÔNG RAG (B0): không có nguồn, con số chưa kiểm chứng. Chỉ để so'
        " sánh — không dùng làm câu trả lời.</div>",
        _replay(b.replay_from),
        f'<div class="tl-meta">Ngày áp dụng: {esc(vn_date(b.as_of))}</div>',
    ]
    if b.message:
        out.append(f'<div class="tl-ref">{esc(b.message)}</div>')
    for p in b.points:
        out.append(f'<div class="tl-point"><div class="tl-text">• {esc(p.text)}</div>')
        for c in p.citations:
            cls = "tl-small" if c.ok else "tl-small tl-bad"
            out.append(
                f'<div class="{cls}">Trích dẫn tự khai: {esc(c.label)} — {esc(c.status)}</div>'
            )
        if not p.citations:
            out.append('<div class="tl-small tl-bad">Không nêu trích dẫn.</div>')
        out.append("</div>")
    if b.conclusion:
        out.append(f'<div class="tl-text"><b>Kết luận (B0):</b> {esc(b.conclusion)}</div>')
    if b.state != "error":
        out.append(
            f'<div class="tl-small">Số chuỗi số không có căn cứ kiểm chứng:'
            f" <b>{b.n_free_numbers}</b></div>"
        )
    return f'<div class="tl-card tl-b0">{"".join(out)}</div>'


def render_error(message: str, question: str = "") -> str:
    q = f'<div class="tl-q">Hỏi: {esc(question)}</div>' if question else ""
    return f'<div class="tl-card">{q}<div class="tl-ref">{esc(message)}</div></div>'
