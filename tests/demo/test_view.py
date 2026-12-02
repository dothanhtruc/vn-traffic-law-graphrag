"""M15 — nguyên văn theo phiên bản, cảnh báo, đồ thị con, hiển thị (verify, escape)."""

from __future__ import annotations

import json
import re
from datetime import date, timedelta

import pytest

from tests.demo.conftest import TODO
from trafficlaw.demo.graph_view import GEdge, GNode, GraphView, to_svg
from trafficlaw.demo.provision import provision
from trafficlaw.demo.render import (
    render_answer,
    render_baseline,
    render_error,
    render_graph,
    render_provision,
    render_sources,
)
from trafficlaw.demo.view import MSG_EMPTY, build_view
from trafficlaw.demo.warnings import StaleUnit, load_stale, stale_for
from trafficlaw.llm.providers.fake import ok
from trafficlaw.pipeline.answer import PointResult
from trafficlaw.verify.citations import Citation

Q = "Người lái xe ô tô chạy quá tốc độ từ 05 km/h đến dưới 10 km/h bị phạt bao nhiêu?"
M = "ND168-2024/D6/K3/m"
K3 = "ND168-2024/D6/K3"
EVIL = "<script>alert(1)</script><img src=x onerror=alert(2)>\"'"


def _ask(svc, d="01/09/2026", **kw):
    a = svc.ask(Q, d, **kw)
    assert a.error is None, a.error
    return a


# ---- nguyên văn đúng phiên bản


def test_provision_of_point_m_at_four_milestones(mini_store) -> None:
    """Điểm m: hiệu lực riêng 01/01/2026, sửa từ 15/08/2026."""
    p = provision(mini_store, M, date(2025, 1, 1))
    assert not p.found and "chưa có hiệu lực" in p.message and not p.blocks
    for d in (date(2026, 1, 1), date(2026, 7, 1), date(2026, 8, 14)):
        p = provision(mini_store, M, d)
        assert p.blocks[-1].version_id == M + "@v0"
        assert "thiết bị an toàn phù hợp cho trẻ em" in p.blocks[-1].text
        assert [h.future for h in p.history if h.type == "SUA_DOI" and "điểm m" in h.unit] == [True]
    p = provision(mini_store, M, date(2026, 8, 15))
    assert p.blocks[-1].version_id == M + "@v1"
    assert "thiết bị an toàn" not in p.blocks[-1].text
    assert [h.future for h in p.history if "điểm m" in h.unit] == [False]
    assert [v.current for v in p.versions] == [False, True]


def test_every_unit_matches_version_at(mini_store) -> None:
    for d in (date(2025, 1, 1), date(2026, 1, 1), date(2026, 7, 1), date(2026, 8, 15)):
        for lab in ("Dieu", "Khoan", "Diem"):
            for n in mini_store.nodes_by_label(lab):
                p = provision(mini_store, n.id, d)
                v = mini_store.version_at(n.id, d)
                assert p.found == (v is not None), (n.id, d)
                main = [b for b in p.blocks if b.role == "chinh"]
                assert [b.version_id for b in main] == ([v.id] if v else [])
                for b in p.blocks:
                    assert b.version_id == mini_store.version_at(b.unit_id, d).id


def test_provision_has_lead_in_and_children(mini_store) -> None:
    p = provision(mini_store, K3, date(2025, 1, 1))
    roles = [b.role for b in p.blocks]
    assert roles[:2] == ["cha", "chinh"] and set(roles[2:]) == {"con"}
    assert M not in [b.unit_id for b in p.blocks]  # chưa hiệu lực
    assert M in [b.unit_id for b in provision(mini_store, K3, date(2026, 1, 1)).blocks]


def test_repealed_unit_is_reported(mini_dir) -> None:
    from trafficlaw.graph.embedded import EmbeddedStore
    from trafficlaw.graph.store import GraphNode

    st = EmbeddedStore.from_dir(mini_dir)
    v = st.get_node(M + "@v1")
    st.upsert_nodes([GraphNode(v.id, v.label, {**v.props, "status": "repealed", "text": ""})])
    p = provision(st, M, date(2026, 9, 1))
    assert not p.found and "bãi bỏ" in p.message and not p.blocks
    assert "bãi bỏ" in render_provision(p)


def test_unknown_unit(mini_store) -> None:
    p = provision(mini_store, "ND168-2024/D999", date(2026, 1, 1))
    assert not p.found and "không có trong dữ liệu" in p.message


# ---- cảnh báo


def test_stale_file_parsing(mini_store, dcfg) -> None:
    st = {
        s.unit_id: s
        for s in load_stale(TODO, mini_store, dcfg.stale_reasons, dcfg.stale_doc_reasons)
    }
    s = st["LUAT36-2024/D35/K2"]
    assert s.since == date(2026, 7, 1) and not s.detail.startswith("[^")
    assert st["ND158-2024/D21/K1"].since == date(2026, 8, 10)  # hiệu lực của ND218
    assert "ND168-2024/D53/K1" not in st  # lý do không thuộc danh sách
    assert "TT35-2024-BGTVT" in st
    with pytest.raises(FileNotFoundError):
        load_stale(TODO.with_name("khong_co.csv"), mini_store, dcfg.stale_reasons)


@pytest.mark.parametrize(
    ("unit", "d", "hit"),
    [
        ("LUAT36-2024/D35/K2", date(2026, 7, 1), True),
        ("LUAT36-2024/D35/K2", date(2026, 6, 30), False),
        ("LUAT36-2024/D35/K2/a", date(2026, 7, 1), True),  # con của Khoản lỗi thời
        ("LUAT36-2024/D35", date(2026, 7, 1), True),  # cha
        ("LUAT36-2024/D35/K1", date(2026, 7, 1), False),
        ("LUAT36-2024/D35/K20", date(2026, 7, 1), False),  # tiền tố chuỗi, không phải con
    ],
)
def test_stale_matching(unit, d, hit) -> None:
    st = [StaleUnit("LUAT36-2024/D35/K2", "ngoai_danh_muc", date(2026, 7, 1), "x")]
    assert bool(stale_for([unit], d, st)) == hit


def test_cutoff_warning_boundary(make, dcfg) -> None:
    svc = make()
    c = dcfg.data_cutoff
    assert c == date(2026, 11, 3)
    for d, want in ((c, False), (c + timedelta(days=1), True)):
        codes = [w.code for w in _ask(svc, d.strftime("%d/%m/%Y")).view.warnings]
        assert ("sau_moc_du_lieu" in codes) == want


def _rebuild(svc, res, ret=None, **kw):
    return build_view(
        res,
        ret,
        store=svc.ctx.store,
        catalog=svc.ctx.catalog,
        doc_labels=svc.doc_labels,
        stale=svc.stale,
        cutoff=svc.cfg.data_cutoff,
        sanctions=svc.ctx.retrieval.sanctions,
        max_graph_nodes=svc.cfg.graph.max_nodes,
        **kw,
    )


def _cite(unit: str, status: str = "ok") -> Citation:
    return Citation(ref="S1", status=status, sid="S1", unit_id=unit, label=unit)


@pytest.mark.parametrize(
    ("unit", "day", "on"),
    [
        ("LUAT36-2024/D35/K2", "01/09/2026", True),
        ("LUAT36-2024/D35/K2", "01/06/2026", False),
        ("LUAT36-2024/D35/K1", "01/09/2026", False),
    ],
)
def test_stale_warning_on_cited_unit_only(make, unit, day, on) -> None:
    svc = make()
    res = _ask(svc, day).result
    p = PointResult(text="Ý.", raw_text="Ý.", citations=[_cite(unit)], numbers=[])
    v = _rebuild(svc, res.model_copy(update={"points": [p], "citations": [_cite(unit)]}))
    w = [x for x in v.warnings if x.code == "khoan_loi_thoi"]
    assert bool(w) == on
    if on:
        assert "118/2025/QH15" in w[0].text and "01/07/2026" in w[0].text


def test_verify_warnings(make) -> None:
    svc = make()
    res = _ask(svc).result
    ver = res.verify.model_copy(
        update={
            "dropped_sentences": 2,
            "n_citations": 5,
            "n_citations_valid": 4,
            "n_points_raw": 3,
            "n_points_kept": 2,
            "repaired": True,
            "repair_status": "error",
        }
    )
    v = _rebuild(svc, res.model_copy(update={"verify": ver, "low_retrieval_score": True}))
    codes = {w.code for w in v.warnings}
    assert {
        "cau_bi_bo", "trich_dan_bi_bo", "y_bi_bo", "sua_so_loi", "nguon_it_lien_quan",
    } <= codes  # fmt: skip
    clean = {w.code for w in _rebuild(svc, res).warnings}
    assert not clean & {"cau_bi_bo", "trich_dan_bi_bo", "y_bi_bo", "sua_so_loi"}


# ---- chỉ hiện phần đã qua verify


def _digits(s: str) -> set[str]:
    return set(re.findall(r"\d[\d.,]*\d|\d", s))


def test_view_text_has_only_verified_numbers(make) -> None:
    """LLM viết số tự do ở cả hai lượt → câu chứa số bị bỏ; view không còn số đó."""

    def resp(req) -> str:
        first = req.messages[0].content
        sid = re.search(r"\[(S\d+)\] ", first)[1]
        fine = re.search(r"\{(N\d+)\} \[" + sid, first)
        txt = "Phạt tiền 777.777 đồng. " + (f"Mức là {{{fine[1]}}}." if fine else "Theo luật.")
        pts = [{"text": txt, "sources": [sid], "numbers": [fine[1]] if fine else []}]
        return json.dumps(
            {"status": "answered", "points": pts, "conclusion": "Tổng cộng 888.888 đồng."}
        )

    a = _ask(make(resp))
    assert "777.777" in a.result.llm_text and "888.888" in a.result.llm_text
    v = a.view
    shown = " ".join([*[p.text for p in v.points], v.conclusion])
    assert v.points and _digits(shown) <= _digits(a.result.answer)
    html = render_answer(v) + render_sources(v) + render_graph(v)
    assert "777.777" not in html and "888.888" not in html
    assert "777.777" not in v.model_dump_json()
    assert "cau_bi_bo" in [w.code for w in v.warnings]


def test_raw_llm_text_never_in_view(make) -> None:
    a = _ask(make())
    res = a.result.model_copy(
        update={
            "llm_text": "BIMAT-LLM",
            "llm_output": {"x": "BIMAT-LLM"},
            "repair_text": "BIMAT-LLM",
        }
    )
    assert "BIMAT" not in _rebuild(make(), res).model_dump_json()


def test_invalid_citations_hidden(make) -> None:
    def resp(req) -> str:
        pts = [
            {"text": "Ý một.", "sources": ["S1", "S99", "S1/zz"], "numbers": []},
            {"text": "Ý bịa nguồn.", "sources": ["S98"], "numbers": []},
        ]
        return json.dumps({"status": "answered", "points": pts, "conclusion": ""})

    v = _ask(make(resp)).view
    assert [p.text for p in v.points] == ["Ý một."]
    assert [c.sid for c in v.points[0].citations] == ["S1"]
    html = render_answer(v)
    assert "S99" not in html and "Ý bịa nguồn" not in html
    assert set(v.provisions) == {v.points[0].citations[0].unit_id}


def test_conclusion_without_sourced_points_is_hidden(make) -> None:
    body = {
        "status": "answered",
        "points": [{"text": "Ý.", "sources": ["S98"], "numbers": []}],
        "conclusion": "Kết luận không có nguồn.",
    }
    v = _ask(make(steps=[ok(json.dumps(body))])).view
    assert v.state == "empty" and v.message == MSG_EMPTY and not v.conclusion
    assert "Kết luận không có nguồn" not in render_answer(v)


@pytest.mark.parametrize("st", ["insufficient", "out_of_scope"])
def test_refusal_is_marked(make, st) -> None:
    body = {"status": st, "points": [], "conclusion": "Không có căn cứ."}
    v = _ask(make(steps=[ok(json.dumps(body))])).view
    assert v.state == "refused" and "từ chối" in render_answer(v)


def test_citation_expands_to_version_text(make, mini_store) -> None:
    v = _ask(make(), "01/09/2026").view
    html = render_answer(v)
    c = v.points[0].citations[0]
    ver = mini_store.version_at(c.unit_id, v.as_of)
    from trafficlaw.demo.render import esc

    assert esc(ver.props["text"]) in html and "<details" in html
    assert "01/09/2026" in html


def test_models_and_revision_shown(make) -> None:
    html = render_answer(_ask(make()).view)
    assert "qwen3-14b-awq @ rev-llm" in html and "Embedding" in html and "Reranker" in html


# ---- B0


def test_baseline_is_labelled_and_counts_numbers(make) -> None:
    b = _ask(make(), compare=True).baseline
    html = render_baseline(b)
    assert "không có nguồn, con số chưa kiểm chứng" in html
    assert b.n_free_numbers == 1 and "KHÔNG TỒN TẠI" in html
    assert "<b>B0</b>" not in html and "&lt;b&gt;B0&lt;/b&gt;" in html


def test_baseline_text_never_in_answer_panel(make) -> None:
    a = _ask(make(), compare=True)
    assert "123.456" in render_baseline(a.baseline)
    assert "123.456" not in render_answer(a.view) + render_sources(a.view) + render_graph(a.view)


# ---- escape


def _no_live_html(s: str) -> None:
    assert "<script" not in s and "<img" not in s
    assert "&lt;script&gt;" in s


def test_escape_question_llm_and_errors(make) -> None:
    def resp(req) -> str:
        if "`van_ban`" in req.messages[0].content:
            pt = {"text": EVIL, "citations": []}
        else:
            pt = {"text": EVIL, "sources": ["S1"], "numbers": []}
        return json.dumps({"status": "answered", "points": [pt], "conclusion": EVIL})

    a = make(resp).ask(Q + EVIL, "", compare=True)
    html = render_answer(a.view)
    _no_live_html(html)
    assert html.count("&lt;script&gt;") >= 3  # câu hỏi, ý, kết luận
    _no_live_html(render_baseline(a.baseline))
    _no_live_html(render_error("lỗi", EVIL))


def test_escape_source_text_and_provision(make) -> None:
    v = _ask(make()).view
    v.sources[0].text = v.sources[0].label = v.sources[0].doc = EVIL
    v.sources[0].amendments = [EVIL]
    _no_live_html(render_sources(v))
    p = next(iter(v.provisions.values()))
    p.blocks[0].text = p.message = EVIL
    p.found = False
    _no_live_html(render_provision(p))


def test_escape_graph_labels() -> None:
    g = GraphView(
        as_of=date(2026, 1, 1),
        nodes=[
            GNode(id="a", kind="nguon", label=EVIL, tooltip=EVIL),
            GNode(id="b", kind="che_tai", label="x", tooltip=EVIL),
        ],
        edges=[GEdge(src="a", dst="b", type="BI_XU_PHAT")],
    )
    _no_live_html(to_svg(g))


# ---- đồ thị con


def _real_edges(store, sanctions, as_of):
    """(nút nguồn mức unit, đích, loại) hiệu lực tại ``as_of`` — tính độc lập với graph_view."""
    out = set()
    for t in ("DAN_CHIEU", "BI_XU_PHAT", "BI_TRU_DIEM", "SUA_DOI", "BAI_BO", "THAY_THE"):
        for e in store.edges_by_type(t):
            f, to = e.props.get("effective_from"), e.props.get("effective_to")
            if f and date.fromisoformat(f) <= as_of and (not to or as_of <= date.fromisoformat(to)):
                out.add((e.src.split("@")[0], e.dst, t))
    return out


@pytest.mark.parametrize("day", ["2025-01-01", "2026-01-01", "2026-07-01", "2026-08-15"])
def test_graph_edges_exist_and_in_effect(make, mini_store, day) -> None:
    d = date.fromisoformat(day)
    svc = make()
    g = _ask(svc, day).view.graph
    real = _real_edges(mini_store, svc.ctx.retrieval.sanctions, d)
    ids = {n.id for n in g.nodes}
    assert g.edges and len(g.nodes) <= svc.cfg.graph.max_nodes

    def rel(a: str, b: str) -> bool:
        return a == b or a.startswith(b + "/") or b.startswith(a + "/")

    for e in g.edges:
        assert e.src in ids and e.dst in ids
        if e.type == "NEU_TAI":
            ver = mini_store.get_node(mini_store.get_node(e.src).props["version_id"])
            assert rel(ver.props["unit_id"], e.dst)
            assert mini_store.version_at(ver.props["unit_id"], d).id == ver.id
        else:
            assert any(t == e.type and rel(s, e.src) and rel(x, e.dst) for s, x, t in real), e
    for n in g.nodes:
        if n.kind in ("nguon", "lan_can"):
            assert mini_store.version_at(n.id, d) is not None


def test_graph_amendment_appears_only_after_effective_date(make) -> None:
    svc = make()
    kinds = {}
    for day in ("2026-08-14", "2026-08-15"):
        kinds[day] = {n.id for n in _ask(svc, day).view.graph.nodes if n.kind == "van_ban"}
    assert "ND238-2026" not in kinds["2026-08-14"]
    assert "ND238-2026" in kinds["2026-08-15"]


def test_graph_deterministic_and_limited(make, dcfg) -> None:
    a, b = _ask(make()).view.graph, _ask(make()).view.graph
    assert to_svg(a) == to_svg(b) and a.n_hidden == 0
    small = dcfg.model_copy(update={"graph": dcfg.graph.model_copy(update={"max_nodes": 4})})
    c = _ask(make(demo_cfg=small)).view.graph
    assert len(c.nodes) <= 4 and c.n_hidden > 0
    assert f"Ẩn {c.n_hidden} nút" in render_graph(_ask(make(demo_cfg=small)).view)


def test_graph_ignores_document_level_reference(make, mini_dir) -> None:
    """Dẫn chiếu tới cả văn bản không được vẽ thành cạnh tới mọi Khoản của văn bản đó."""
    from trafficlaw.graph.embedded import EmbeddedStore
    from trafficlaw.graph.store import GraphEdge

    svc = make()
    base = _ask(svc, "2026-09-01")
    units = [n.id for n in base.view.graph.nodes if n.kind == "nguon"]
    assert len(units) >= 2
    svc.ctx.store = EmbeddedStore.from_dir(mini_dir)
    before = _rebuild(svc, base.result).graph.edges
    v = svc.ctx.store.version_at(units[0], date(2026, 9, 1))
    props = {"effective_from": "2025-01-01", "effective_to": None, "pham_vi": "van_ban_khac"}
    svc.ctx.store.upsert_edges([GraphEdge.make("DAN_CHIEU", v.id, units[1].split("/")[0], props)])
    assert _rebuild(svc, base.result).graph.edges == before


@pytest.fixture
def k3_case(make, mini_dir):
    """Câu trả lời có nguồn là khoản 3 Điều 6, đồ thị riêng để thêm cạnh/nút. ``graph(d, ...)``."""
    from trafficlaw.graph.embedded import EmbeddedStore

    svc = make()
    res = _ask(svc, "2026-09-01").result
    src = next(s for s in res.sources if s.unit_id == K3)
    svc.ctx.store = EmbeddedStore.from_dir(mini_dir)

    def graph(d: date):
        return _rebuild(svc, res.model_copy(update={"as_of": d, "sources": [src]})).graph

    return svc, graph


def _sanction(store, nid: str, version_id: str):
    from trafficlaw.graph.store import GraphNode

    props = {"unit_id": K3, "version_id": version_id, "loai": "phat_tien", "span": nid}
    store.upsert_nodes([GraphNode(nid, "CheTai", props)])


def test_graph_drops_expired_edge_of_current_version(k3_case) -> None:
    """Cạnh đi từ phiên bản đang hiệu lực nhưng bản thân cạnh đã hết hiệu lực → không vẽ."""
    from trafficlaw.graph.store import GraphEdge

    svc, graph = k3_case
    st = svc.ctx.store
    v = st.version_at(K3 + "/a", date(2026, 9, 1))
    _sanction(st, "CHETAI:cu", "khong-lien-quan")
    props = {"effective_from": "2025-01-01", "effective_to": "2026-06-30", "nguon": "dan_chieu"}
    st.upsert_edges([GraphEdge.make("BI_XU_PHAT", v.id, "CHETAI:cu", props)])
    has = {d: "CHETAI:cu" in {n.id for n in graph(d).nodes} for d in
           (date(2026, 6, 30), date(2026, 7, 1))}  # fmt: skip
    assert has == {date(2026, 6, 30): True, date(2026, 7, 1): False}


def test_graph_uses_version_in_effect(k3_case) -> None:
    """Điểm m có v0 (tới 14/08/2026) và v1: chỉ lấy cạnh của phiên bản hiệu lực."""
    from trafficlaw.graph.store import GraphEdge

    svc, graph = k3_case
    st = svc.ctx.store
    open_ended = {"effective_from": "2025-01-01", "effective_to": None, "nguon": "dan_chieu"}
    for n in ("v0", "v1"):
        _sanction(st, f"CHETAI:{n}", "khong-lien-quan")
        st.upsert_edges([GraphEdge.make("BI_XU_PHAT", f"{M}@{n}", f"CHETAI:{n}", open_ended)])

    def got(d: date) -> set[str]:
        return {n.id for n in graph(d).nodes} & {"CHETAI:v0", "CHETAI:v1"}

    assert got(date(2025, 12, 31)) == set()
    assert got(date(2026, 8, 14)) == {"CHETAI:v0"}
    assert got(date(2026, 8, 15)) == {"CHETAI:v1"}


def test_graph_sanction_stated_in_other_version_is_hidden(k3_case) -> None:
    svc, graph = k3_case
    cur = svc.ctx.store.version_at(K3, date(2026, 9, 1)).id
    for nid, ver in (("CHETAI:dung", cur), ("CHETAI:khac", K3 + "@v9")):
        _sanction(svc.ctx.store, nid, ver)
    svc.ctx.retrieval.sanctions = {K3: ["CHETAI:dung", "CHETAI:khac"]}
    ids = {n.id for n in graph(date(2026, 9, 1)).nodes}
    assert "CHETAI:dung" in ids and "CHETAI:khac" not in ids
