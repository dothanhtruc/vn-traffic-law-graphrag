"""Fixture M15: ngữ cảnh đầy đủ với model giả trên mini_graph (như M11/M12)."""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from tests.retrieval.conftest import (  # noqa: F401
    cfg,
    make_ctx,
    mini_catalog,
    mini_dir,
    mini_store,
    tables,
)
from trafficlaw.demo.config import DemoConfig, load_demo_config
from trafficlaw.demo.service import DemoService
from trafficlaw.demo.warnings import load_stale
from trafficlaw.llm.client import LLMClient
from trafficlaw.llm.providers.fake import FakeClient
from trafficlaw.llm.retry import RetryPolicy
from trafficlaw.pipeline.answer import AnswerContext, load_answer_config
from trafficlaw.pipeline.runner import AnswerCache
from trafficlaw.retrieval.analyze import Analyzer

ROOT = Path(__file__).resolve().parents[2]
TODO = ROOT / "tests/fixtures/demo/amendment_todo.csv"
SERVE = {
    "served_model": "qwen3-14b-awq",
    "hf_repo": "Qwen/Qwen3-14B-AWQ",
    "revision": "rev-llm",
    "quantization": "awq_marlin",
    "vllm_version": "0.33.0",
}


def cite_all(req: Any) -> str:
    """Trả lời RAG: mỗi nguồn một ý (S1…S5); B0: một ý có số tự do + trích dẫn bịa."""
    first = req.messages[0].content
    if "`van_ban`" in first:
        point = {
            "text": "Phạt 123.456 đồng <b>B0</b>.",
            "citations": [
                {"van_ban": "168/2024/NĐ-CP", "dieu": "6", "khoan": "3", "diem": "a"},
                {"van_ban": "168/2024/NĐ-CP", "dieu": "999", "khoan": None, "diem": None},
            ],
        }
        return json.dumps({"status": "answered", "points": [point], "conclusion": ""})
    sids = [f"S{i}" for i in range(1, 6) if f"[S{i}] " in first]
    points = [{"text": f"Ý theo nguồn {s}.", "sources": [s], "numbers": []} for s in ()]
    points += [{"text": "Theo quy định của nguồn.", "sources": [s], "numbers": []} for s in sids]
    st = "answered" if points else "insufficient"
    return json.dumps({"status": st, "points": points[:6], "conclusion": "Xem các ý trên."})


@pytest.fixture(scope="session")
def dcfg() -> DemoConfig:
    return load_demo_config(ROOT / "configs/demo.yaml")


@pytest.fixture
def make(
    tmp_path: Path,
    cfg,  # noqa: F811
    mini_store,  # noqa: F811
    mini_catalog,  # noqa: F811
    tables,  # noqa: F811
    dcfg: DemoConfig,
) -> Callable[..., DemoService]:
    """``make(responder=, steps=, today=, cache=, replay=, with_client=)``."""

    def _make(
        responder: Any = cite_all,
        *,
        steps: list[Any] | None = None,
        today: date = date(2026, 11, 30),
        clock: Any = None,
        cache: AnswerCache | None = None,
        replay: bool = False,
        with_client: bool = True,
        reranker: Any = None,
        demo_cfg: DemoConfig | None = None,
    ) -> DemoService:
        # ngày lúc khởi động cố tình khác ngày của đồng hồ: service phải dùng đồng hồ
        an = Analyzer(tables, today=date(2020, 1, 1))
        rctx = make_ctx(
            tmp_path / "rctx", cfg, mini_store, mini_catalog, tables, analyzer=an,
            reranker=reranker,
        )  # fmt: skip
        client = None
        if with_client:
            fake = FakeClient(
                steps, responder=None if steps else responder, model_id="qwen3-14b-awq"
            )
            client = LLMClient(fake, retry=RetryPolicy(max_retries=0, sleep=lambda s: None))
        ctx = AnswerContext(
            load_answer_config(ROOT / "configs/answer.yaml"),
            store=mini_store,
            catalog=mini_catalog,
            retrieval=rctx,
            client=client,
            model_id="qwen3-14b-awq",
            today=date(2020, 1, 1),
            run_id="demo-test",
            data_version="test",
            serve=dict(SERVE),
            budget_profile="shared",
        )
        dc = demo_cfg or dcfg
        return DemoService(
            dc,
            ctx,
            cache if cache is not None else AnswerCache(None),
            stale=load_stale(TODO, mini_store, dc.stale_reasons, dc.stale_doc_reasons),
            clock=clock or (lambda: today),
            replay=replay,
            feedback_path=tmp_path / "feedback.jsonl",
        )

    return _make
