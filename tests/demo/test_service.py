"""M15 — dịch vụ demo: ngày áp dụng, nửa đêm, khoá cache, tuần tự, phát lại, riêng tư, lỗi."""

from __future__ import annotations

import json
import threading
import time
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from trafficlaw.demo.config import Sample
from trafficlaw.demo.service import (
    MSG_INTERNAL,
    MSG_REPLAY_MISS,
    MSG_REPLAY_STALE,
    DemoInputError,
    parse_as_of,
)
from trafficlaw.demo.view import MSG_ERROR, MSG_FORMAT
from trafficlaw.llm.providers.fake import bad_json, server_error
from trafficlaw.pipeline.runner import AnswerCache, cache_fingerprint, demo_key
from trafficlaw.retrieval.rerank import FakeReranker
from trafficlaw.utils.jsonl import read_jsonl

ROOT = Path(__file__).resolve().parents[2]
Q = "Người lái xe ô tô chạy quá tốc độ từ 05 km/h đến dưới 10 km/h bị phạt bao nhiêu?"
Q_DATED = "Trước 01/01/2026 người lái xe ô tô chạy quá tốc độ bị phạt bao nhiêu?"


# ---- điểm 1: ngày nêu trong câu hỏi


def test_blank_date_uses_date_in_question(make) -> None:
    a = make().ask(Q_DATED, "")
    assert a.view is not None
    assert a.view.as_of == date(2025, 12, 31) and "câu hỏi" in a.view.as_of_label
    assert a.result is not None and a.result.as_of_param is None


def test_date_box_wins_and_is_announced(make) -> None:
    a = make().ask(Q_DATED, "01/09/2026")
    assert a.view.as_of == date(2026, 9, 1) and "ô «Áp dụng" in a.view.as_of_label
    assert "ngay_trong_cau_khong_dung" in [w.code for w in a.view.warnings]


def test_blank_vs_explicit_today_are_different_entries(make) -> None:
    svc = make()
    blank = svc.ask(Q_DATED, "")
    today = svc.ask(Q_DATED, "30/11/2026")
    assert blank.view.as_of != today.view.as_of and not today.view.cached


def test_baseline_uses_date_decided_by_g(make) -> None:
    a = make().ask(Q_DATED, "", compare=True)
    assert a.baseline is not None and a.baseline.as_of == date(2025, 12, 31) == a.view.as_of


def test_multiple_dates_fall_back_to_today_with_warning(make) -> None:
    a = make().ask("Từ 01/01/2025 và từ 01/07/2026 mức phạt quá tốc độ của ô tô?", "")
    assert a.view.as_of == date(2026, 11, 30)
    assert "ngay_trong_cau_khong_dung" in [w.code for w in a.view.warnings]


# ---- điểm 2: qua nửa đêm


def test_midnight_rolls_over_everywhere(make) -> None:
    day = [date(2026, 11, 30)]
    svc = make(clock=lambda: day[0])
    assert svc.ask(Q, "").view.as_of == date(2026, 11, 30)
    day[0] = date(2026, 12, 1)
    a = svc.ask(Q, "")
    assert a.view.as_of == date(2026, 12, 1) and not a.view.cached
    assert svc.ctx.today == svc.ctx.retrieval.analyzer.today == date(2026, 12, 1)


def test_today_is_vietnam_time(dcfg) -> None:
    # 18:00 UTC = 01:00 hôm sau ở Việt Nam
    assert dcfg.today(datetime(2026, 11, 30, 18, tzinfo=UTC)) == date(2026, 12, 1)
    assert dcfg.today(datetime(2026, 11, 30, 16, tzinfo=UTC)) == date(2026, 11, 30)


# ---- điểm 3: khoá cache


def _mutate(svc, what: str) -> None:
    ctx, r = svc.ctx, svc.ctx.retrieval
    rc = r.cfg = r.cfg.model_copy(deep=True)
    if what == "llm_revision":
        ctx.serve["revision"] = "rev-khac"
    elif what == "embedding_revision":
        rc.models[rc.model_key].revision = "khac"
    elif what == "reranker_revision":
        rc.rerankers[rc.reranker_key].revision = "khac"
    elif what == "expand":
        rc.expand.max_chunks += 1
    elif what == "system":
        rc.configs["G"].final_k += 1
    elif what == "rrf":
        rc.rrf_k += 1
    elif what == "catalog":
        r.meta["catalog_sha256"] = "khac"
    elif what == "graph":
        r.meta["graph_data_hash"] = "khac"
    elif what == "data_version":
        ctx.data_version = "khac"
    elif what == "model_id":
        ctx.model_id = "khac"
    elif what == "prompt":
        ctx.cfg = ctx.cfg.model_copy(update={"max_points": 3})
    elif what == "llm_params":
        ctx.llm_params = {"seed": 7}
    else:
        raise AssertionError(what)


@pytest.mark.parametrize(
    "what",
    [
        "llm_revision", "embedding_revision", "reranker_revision", "expand", "system", "rrf",
        "catalog", "graph", "data_version", "model_id", "prompt", "llm_params",
    ],
)  # fmt: skip
def test_cache_key_changes_with_each_component(make, what: str) -> None:
    svc = make()
    d = date(2026, 11, 30)
    before = demo_key(Q, None, d, cache_fingerprint(svc.ctx, "G"))
    assert before == demo_key(Q, None, d, cache_fingerprint(svc.ctx, "G"))
    _mutate(svc, what)
    assert demo_key(Q, None, d, cache_fingerprint(svc.ctx, "G")) != before


def test_cache_key_date_part(make) -> None:
    fp = cache_fingerprint(make().ctx, "G")
    d1, d2 = date(2026, 11, 30), date(2026, 12, 1)
    assert demo_key(Q, None, d1, fp) != demo_key(Q, None, d2, fp)
    assert demo_key(Q, d1, d1, fp) == demo_key(Q, d1, d2, fp) != demo_key(Q, None, d1, fp)
    assert demo_key("  XE  máy?", d1, d1, fp) == demo_key("xe máy?", d1, d1, fp)


def test_second_ask_is_cached_and_keeps_graph(make) -> None:
    svc = make()
    a, b = svc.ask(Q, "01/03/2026"), svc.ask("  " + Q.upper() + " ", "01/03/2026")
    assert not a.view.cached and b.view.cached
    assert b.view.graph is not None and b.view.graph.edges
    assert b.view.graph == a.view.graph


# ---- điểm 4: truy hồi dùng lại, không chạy hai lần


def test_retrieve_runs_once_per_question(make, monkeypatch) -> None:
    svc = make()
    r = svc.ctx.retrieval
    calls = []
    orig = r.retrieve

    def spy(*a, **k):
        calls.append(a)
        return orig(*a, **k)

    monkeypatch.setattr(r, "retrieve", spy)
    a = svc.ask(Q, "")
    assert a.view is not None and len(calls) == 1


# ---- lỗi: không cache, không lộ chi tiết


def test_llm_error_not_cached(make, tmp_path) -> None:
    svc = make(steps=[server_error(), server_error()])
    a = svc.ask(Q, "")
    assert a.view.state == "error" and a.view.message == MSG_ERROR and not a.view.points
    assert svc.cache.entries() == []


def test_format_error_not_cached_and_raw_text_hidden(make) -> None:
    svc = make(steps=[bad_json(), bad_json()])
    a = svc.ask(Q, "")
    assert a.view.state == "error" and a.view.message == MSG_FORMAT
    assert svc.cache.entries() == []
    assert a.result.llm_text and a.result.llm_text not in a.view.model_dump_json()


def test_analyzer_llm_error_not_cached_and_warned(make, monkeypatch) -> None:
    svc = make()
    an = svc.ctx.retrieval.analyzer
    orig = an.analyze
    monkeypatch.setattr(
        an, "analyze", lambda *a, **k: orig(*a, **k).model_copy(update={"llm_status": "error"})
    )
    a = svc.ask(Q, "")
    assert "phan_tich_llm_loi" in [w.code for w in a.view.warnings]
    assert svc.cache.entries() == []


def test_exception_message_is_generic(make, monkeypatch, caplog) -> None:
    svc = make()

    def boom(*a, **k):
        raise RuntimeError("C:/bi/mat/duong_dan " + Q)

    monkeypatch.setattr(svc.ctx.retrieval, "retrieve", boom)
    a = svc.ask(Q, "")
    assert a.view is None and a.error == MSG_INTERNAL
    assert "bi/mat" not in caplog.text and Q not in caplog.text
    assert not svc._lock.locked()


@pytest.mark.parametrize("bad", ["", "  a ", "x" * 501])
def test_bad_question(make, bad: str) -> None:
    a = make().ask(bad, "")
    assert a.view is None and a.error


def test_parse_as_of() -> None:
    assert parse_as_of(" ") is None and parse_as_of(None) is None
    assert parse_as_of("15/08/2026") == parse_as_of("2026-08-15") == date(2026, 8, 15)
    for s in ("32/01/2026", "hôm qua", "2026"):
        with pytest.raises(DemoInputError):
            parse_as_of(s)


def test_date_before_all_data_is_explained(make) -> None:
    a = make().ask(Q, "01/01/2000")
    assert a.view is not None and not a.view.sources
    assert "khong_co_nguon" in [w.code for w in a.view.warnings]


# ---- điểm 5: truy hồi tuần tự


def test_concurrent_questions_retrieve_one_at_a_time(make) -> None:
    active, peak = [0], [0]
    guard = threading.Lock()

    class Slow(FakeReranker):
        def score(self, pairs, *, batch_size=32):
            with guard:
                active[0] += 1
                peak[0] = max(peak[0], active[0])
            time.sleep(0.05)
            with guard:
                active[0] -= 1
            return super().score(pairs, batch_size=batch_size)

    svc = make(reranker=Slow())
    out = []
    ts = [
        threading.Thread(target=lambda i=i: out.append(svc.ask(f"{Q} lần {i}", "")))
        for i in range(4)
    ]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert len(out) == 4 and all(a.view is not None for a in out)
    assert peak[0] == 1


# ---- riêng tư


def _with_sample(dcfg, q: str, as_of: date | None = None):
    return dcfg.model_copy(update={"samples": [Sample(id="m", group="g", question=q, as_of=as_of)]})


def test_only_samples_reach_disk(make, dcfg, tmp_path) -> None:
    p = tmp_path / "cache.jsonl"
    svc = make(cache=AnswerCache(p), demo_cfg=_with_sample(dcfg, Q))
    svc.ask("Câu riêng của người xem về tốc độ ô tô?", "", compare=True)
    svc.ask(Q, "01/03/2026")  # câu mẫu nhưng khác ngày mẫu
    assert not p.exists()
    svc.ask(Q, "", compare=True)
    rows = list(read_jsonl(p))
    assert [r["result"]["config_name"] for r in rows] == ["G", "B0"]
    assert all(r["result"]["question"] == Q for r in rows)


def test_feedback_written_only_on_click(make, tmp_path) -> None:
    svc = make()
    a = svc.ask(Q, "")
    f = tmp_path / "feedback.jsonl"
    assert not f.exists()
    svc.feedback(a.view, "sai", "thiếu ý " + "x" * 600)
    (r,) = read_jsonl(f)
    assert r["rating"] == "sai" and r["question"] == Q and len(r["comment"]) == 500
    assert r["as_of"] == "2026-11-30" and r["points"][0]["citations"]


def test_live_env_keeps_viewer_questions_off_disk(make, tmp_path) -> None:
    """Analyzer trong bộ nhớ; cache vector / rerank chuyển sang thư mục tạm, không mang theo cache
    cũ của repo."""
    from trafficlaw.demo.env import MemoryAnalysisStore, isolate_caches

    st = MemoryAnalysisStore()
    st.put({"key": "k", "question": "câu riêng"})
    assert st.get("k") and not hasattr(st, "path")
    svc = make()
    r = svc.ctx.retrieval
    old_rr = r.rerank_dir("x").parent
    work = tmp_path / "tam"
    isolate_caches(r, work)
    before = {p for p in tmp_path.rglob("*") if p.is_file() and work not in p.parents}
    assert svc.ask("Câu riêng về tốc độ ô tô?", "").view is not None
    after = {p for p in tmp_path.rglob("*") if p.is_file() and work not in p.parents}
    assert before == after and not old_rr.exists()
    assert list(work.rglob("*.npz")) and list(work.rglob("scores.jsonl"))


# ---- phát lại


@pytest.fixture
def recorded(make, dcfg, tmp_path):
    p = tmp_path / "cache.jsonl"
    dc = _with_sample(dcfg, Q)
    live = make(cache=AnswerCache(p), demo_cfg=dc).ask(Q, "", compare=True)
    return p, dc, live


def test_replay_returns_recorded_answer_without_models(make, recorded, monkeypatch) -> None:
    p, dc, live = recorded
    svc = make(cache=AnswerCache(p), demo_cfg=dc, replay=True, with_client=False)

    def no(*a, **k):
        raise AssertionError("phát lại không được truy hồi")

    monkeypatch.setattr(svc.ctx.retrieval, "retrieve", no)
    svc.clock = lambda: date(2027, 1, 15)  # phát lại vào ngày khác
    a = svc.ask(Q, "", compare=True)
    assert a.error is None and a.view.points == live.view.points
    assert a.view.as_of == date(2026, 11, 30) and a.view.replay_from
    assert a.baseline.replay_from and a.baseline.points == live.baseline.points
    assert a.view.graph == live.view.graph and a.view.provisions == live.view.provisions


def test_replay_refuses_unknown_question(make, recorded) -> None:
    p, dc, _ = recorded
    svc = make(cache=AnswerCache(p), demo_cfg=dc, replay=True, with_client=False)
    assert svc.ask("Câu khác hẳn về tốc độ?", "").error == MSG_REPLAY_MISS
    assert svc.ask(Q, "01/03/2026").error == MSG_REPLAY_MISS


def test_replay_refuses_stale_record(make, recorded) -> None:
    p, dc, _ = recorded
    svc = make(cache=AnswerCache(p), demo_cfg=dc, replay=True, with_client=False)
    svc.ctx.retrieval.meta["graph_data_hash"] = "khac"
    a = svc.ask(Q, "")
    assert a.view is None and a.error == MSG_REPLAY_STALE


def test_replay_label_is_date_of_record(make, recorded) -> None:
    p, dc, _ = recorded
    rows = list(read_jsonl(p))
    for r in rows:
        r["result"]["timestamp"] = "2026-12-05T20:00:00+00:00"  # = 06/12 giờ Việt Nam
    p.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), "utf-8")
    svc = make(cache=AnswerCache(p), demo_cfg=dc, replay=True, with_client=False)
    assert svc.ask(Q, "").view.replay_from == "06/12/2026"


# ---- câu mẫu


def test_samples_are_not_test_questions(dcfg) -> None:
    from trafficlaw.eval.textsim import near_pairs

    qs = [s.question for s in dcfg.samples]
    test = [r["question"] for r in read_jsonl(ROOT / "data/qa/test.jsonl")]
    assert len(test) >= 500
    assert near_pairs(qs, test, threshold=0.6) == []


def test_samples_unique_and_cover_groups(dcfg) -> None:
    keys = [(s.question, s.as_of) for s in dcfg.samples]
    assert 8 <= len(keys) <= 10 and len(set(keys)) == len(keys)
    assert len({s.id for s in dcfg.samples}) == len(keys)
    assert all(
        dcfg.min_question_chars <= len(s.question) <= dcfg.max_question_chars for s in dcfg.samples
    )


@pytest.mark.parametrize(
    ("verify_v2", "expected"),
    [
        # hậu kiểm v2 bật mặc định từ 02/12/2026: G của results/m19-test/summary.json
        (True, "8a3d9bfeaa788bb0ab87ed8bdc5954bb3af0b5182e0c37da248c505c38f52c08"),
        # tắt: G của results/m14-test/summary.json (M12–M14)
        (False, "b3f7cb7bd2fa8749498956380807327467692ee44881302b0bd0b92df6cd691c"),
    ],
)
def test_eval_prompt_hash_unchanged(verify_v2: bool, expected: str) -> None:
    """M15 không đổi ``prompt_hash`` của G hồ sơ default (file kết quả không commit)."""
    from trafficlaw.graph.embedded import EmbeddedStore
    from trafficlaw.pipeline.answer import AnswerContext, load_answer_config
    from trafficlaw.retrieval.catalog import ChunkCatalog

    cfg = load_answer_config(ROOT / "configs/answer.yaml")
    assert cfg.verify_v2 is True
    ctx = AnswerContext(
        cfg.model_copy(update={"verify_v2": verify_v2}),
        store=EmbeddedStore.from_dir(ROOT / "tests/fixtures/mini_graph"),
        catalog=ChunkCatalog([]),
        retrieval=None,
        client=None,
        today=date(2026, 11, 3),
    )
    assert ctx.prompt_hash("G") == expected
