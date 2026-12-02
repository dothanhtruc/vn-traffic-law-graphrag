"""M15 × hậu kiểm v2 (M18–M19): trích dẫn ``ok_cap_nguon`` và câu mọi ý bị loại hiển thị đúng."""

from __future__ import annotations

import json
import re

from trafficlaw.demo.render import render_answer
from trafficlaw.demo.view import MSG_EMPTY, REFUSAL_LABEL
from trafficlaw.pipeline.answer import NO_POINT_TEXT

Q = "Người lái xe ô tô chạy quá tốc độ từ 05 km/h đến dưới 10 km/h bị phạt bao nhiêu?"


def _s1_line(first: str) -> str:
    """Dòng dài nhất trong nguyên văn của S1 (không chứa chữ số — tránh dò số)."""
    block = first.split("[S1] ", 1)[1].split("\n[S2] ", 1)[0]
    body = block.split("Nội dung:\n", 1)[1]
    head = r"^\S+\)\s*|^\d+\.\s*|^Điều \d+[a-z]?\.\s*"
    lines = [re.sub(head, "", x) for x in body.split("\n")]
    lines = [x for x in lines if not re.search(r"\d", x) and len(x.split()) >= 8]
    return max(lines, key=len)


def test_v2_is_on_by_default(make) -> None:
    assert make().ctx.cfg.verify_v2 is True


def test_whole_source_citation(make) -> None:
    """Nhãn điểm sai (``S1/zz``) nhưng ý bám nguồn ⇒ ``ok_cap_nguon``: trích cả khoản, không phải
    trích qua bảng số."""

    def resp(req) -> str:
        first = req.messages[0].content
        pt = {"text": _s1_line(first) + ".", "sources": ["S1/zz"], "numbers": []}
        return json.dumps({"status": "answered", "points": [pt], "conclusion": ""})

    a = make(resp).ask(Q, "01/09/2026")
    assert a.error is None
    (c,) = [c for c in a.result.points[0].citations]
    assert c.status == "ok_cap_nguon" and c.valid
    v = a.view
    assert v.state == "answered" and len(v.points) == 1
    (cv,) = v.points[0].citations
    assert cv.whole_source and not cv.via_number
    assert cv.unit_id == a.result.sources[0].unit_id  # cấp khoản/đoạn của nguồn, không phải điểm
    assert "/zz" not in cv.unit_id and cv.unit_id in v.provisions
    html = render_answer(v)
    assert "cả khoản (nhãn điểm mô hình ghi không khớp)" in html
    assert "nối qua đồ thị" not in html


def test_all_points_dropped_is_not_a_refusal(make) -> None:
    """Mô hình trả lời nhưng mọi ý mất trích dẫn ⇒ pipeline đổi sang ``insufficient`` + kết luận cố
    định; giao diện báo "không còn ý có nguồn", không giả làm từ chối hay ngoài phạm vi."""

    def resp(req) -> str:
        pts = [{"text": "Ý không có nguồn thật.", "sources": ["S98"], "numbers": []}]
        return json.dumps({"status": "answered", "points": pts, "conclusion": "Kết luận bịa."})

    a = make(resp).ask(Q, "01/09/2026")
    assert a.result.answer_status == "insufficient"
    assert a.result.conclusion == NO_POINT_TEXT
    v = a.view
    assert v.state == "empty" and v.message == MSG_EMPTY
    assert not v.points and not v.conclusion
    html = render_answer(v)
    assert MSG_EMPTY in html
    for msg in REFUSAL_LABEL.values():
        assert msg not in html
    assert NO_POINT_TEXT not in html and "Kết luận bịa" not in html
    assert "y_bi_bo" in [w.code for w in v.warnings]


def test_model_refusal_still_shown_as_refusal(make) -> None:
    for st in ("insufficient", "out_of_scope"):

        def resp(req, st=st) -> str:
            return json.dumps({"status": st, "points": [], "conclusion": "Không có căn cứ."})

        v = make(resp).ask(Q, "01/09/2026").view
        assert v.state == "refused" and v.message == REFUSAL_LABEL[st]
