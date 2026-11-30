"""Dựng ``DemoService`` từ repo (I/O): ``live`` (máy thuê: vLLM + GPU), ``replay`` (local, không
GPU, không LLM), ``fake`` (mini_graph + model giả, chỉ để xem giao diện).

Khác ``scripts.answer``: không ghi câu hỏi của người xem xuống đĩa — client LLM tắt cache, kết
quả analyzer chỉ ở bộ nhớ, cache vector/điểm rerank ở thư mục tạm (xoá khi thoát). Model, prompt,
truy hồi, verify giữ nguyên.
"""

from __future__ import annotations

import atexit
import logging
import os
import shutil
import tempfile
from datetime import date
from pathlib import Path
from typing import Any, Literal

from trafficlaw.demo.config import DemoConfig
from trafficlaw.demo.service import DemoService
from trafficlaw.demo.warnings import load_stale
from trafficlaw.llm import LLMError, build_client, load_llm_config
from trafficlaw.llm.client import LLMClient
from trafficlaw.llm.retry import RetryPolicy
from trafficlaw.llm.serve import load_serve_config, probe, run_meta
from trafficlaw.pipeline.answer import AnswerContext, load_answer_config
from trafficlaw.pipeline.runner import AnswerCache
from trafficlaw.retrieval.analyze import LLMAnalysisStore
from trafficlaw.retrieval.config import load_retrieval_config
from trafficlaw.retrieval.retrieve import QueryEncoder, RetrievalContext
from trafficlaw.retrieval.retrieve_env import build_analyzer, build_context, paths_config
from trafficlaw.utils.env import load_dotenv
from trafficlaw.utils.git import git_commit

logger = logging.getLogger(__name__)
Mode = Literal["live", "replay", "fake"]


class DemoSetupError(RuntimeError):
    """Thiếu điều kiện để khởi động (thông điệp cho người vận hành)."""


class MemoryAnalysisStore(LLMAnalysisStore):
    """Kết quả analyzer chỉ ở bộ nhớ (file của M11 chứa nguyên văn câu hỏi)."""

    def __init__(self) -> None:
        self._rows: dict[str, dict[str, Any]] = {}

    def put(self, row: dict[str, Any]) -> None:
        self._rows[row["key"]] = row


def _tmp_dir() -> Path:
    d = Path(tempfile.mkdtemp(prefix="trafficlaw_demo_"))
    atexit.register(shutil.rmtree, d, ignore_errors=True)
    return d


def isolate_caches(rctx: RetrievalContext, work: Path) -> None:
    """Cache vector câu hỏi / điểm rerank của demo ở thư mục tạm."""
    rctx.encoder = QueryEncoder(rctx.cfg, lambda k: work / "vectors" / k, rctx.encoder.factory)
    rctx.rerank_dir = lambda k: work / "rerank" / k


def _live_client(root: Path, cfg: DemoConfig) -> tuple[LLMClient, str, dict[str, Any]]:
    load_dotenv(root / ".env")
    # máy thuê chỉ có VLLM_API_KEY (file env của gpu.sh)
    if not os.environ.get("LOCAL_LLM_API_KEY") and os.environ.get("VLLM_API_KEY"):
        os.environ["LOCAL_LLM_API_KEY"] = os.environ["VLLM_API_KEY"]
    llm_cfg = load_llm_config(root / "configs" / "llm.yaml")
    provider, model_id = llm_cfg.main.provider, llm_cfg.main.model_id
    pc = llm_cfg.providers[provider]
    key = os.environ.get(pc.api_key_env, "")
    if not model_id or not key:
        raise DemoSetupError(f"thiếu model_id hoặc {pc.api_key_env}")
    try:
        info = probe(pc.base_url, key)
    except LLMError as e:
        raise DemoSetupError(f"server LLM: {e}") from None
    served = [m["id"] for m in info["models"]]
    if model_id not in served:
        raise DemoSetupError(f"server đang phục vụ {served}, cần '{model_id}'")
    pc.timeout_s = cfg.llm_timeout_s
    client = build_client(llm_cfg, provider, model_id=model_id, root=root, use_cache=False)
    r = llm_cfg.retry
    client.retry = RetryPolicy(cfg.llm_max_retries, r.base_s, min(r.cap_s, 5.0), r.seed)
    return (
        client,
        model_id,
        run_meta(load_serve_config(root / "configs/serve.yaml"), model_id, info),
    )


def _real_context(
    root: Path, cfg: DemoConfig, today: date, *, live: bool
) -> tuple[AnswerContext, Path]:
    rcfg = load_retrieval_config(root / "configs" / "retrieval.yaml")
    client: LLMClient | None = None
    if live:
        client, model_id, serve = _live_client(root, cfg)
    else:
        mid = load_llm_config(root / "configs" / "llm.yaml").main.model_id
        if not mid:
            raise DemoSetupError("chưa chốt model_id (configs/llm.yaml main)")
        model_id = mid
        serve = run_meta(load_serve_config(root / "configs/serve.yaml"), model_id, None)
    an = build_analyzer(root, rcfg, today=today, llm=client, llm_model_id=model_id, strict=False)
    an.store = MemoryAnalysisStore()
    rctx = build_context(root, rcfg, an, gpu=live)
    isolate_caches(rctx, _tmp_dir())
    ctx = AnswerContext(
        load_answer_config(root / "configs" / "answer.yaml"),
        store=rctx.store,
        catalog=rctx.catalog,
        retrieval=rctx,
        client=client,
        model_id=model_id,
        today=today,
        run_id="demo",
        git_commit=git_commit(root),
        data_version=rctx.meta.get("data_version"),
        serve=serve,
        budget_profile=cfg.budget_profile,
        use_cache=False,
    )
    return ctx, root / paths_config(root)["amendment_todo"]


def _fake_context(root: Path, today: date) -> tuple[AnswerContext, Path]:
    from trafficlaw.eval.smoke import copy_graph, fake_answer_responder, fake_retrieval_context
    from trafficlaw.graph.embedded import EmbeddedStore
    from trafficlaw.llm.providers.fake import FakeClient

    work = _tmp_dir()
    store = EmbeddedStore.from_dir(copy_graph(root / "tests/fixtures/mini_graph", work / "graph"))
    rcfg = load_retrieval_config(root / "configs" / "retrieval.yaml")
    rctx = fake_retrieval_context(root, rcfg, store, work, today)
    fake = FakeClient(responder=fake_answer_responder, model_id="MODEL-GIA")
    ctx = AnswerContext(
        load_answer_config(root / "configs" / "answer.yaml"),
        store=store,
        catalog=rctx.catalog,
        retrieval=rctx,
        client=LLMClient(fake, retry=RetryPolicy(max_retries=0)),
        today=today,
        run_id="demo-fake",
        data_version="fake",
        budget_profile="shared",
    )
    return ctx, root / "tests/fixtures/demo/amendment_todo.csv"


def build_service(root: Path, cfg: DemoConfig, mode: Mode) -> DemoService:
    today = cfg.today()
    if mode == "fake":
        ctx, todo = _fake_context(root, today)
        cache, feedback = AnswerCache(None), None
    else:
        ctx, todo = _real_context(root, cfg, today, live=mode == "live")
        cache, feedback = AnswerCache(root / cfg.cache), root / cfg.feedback
    if mode == "replay" and not cache.entries():
        raise DemoSetupError(f"chưa có bản ghi phát lại ({cfg.cache})")
    stale = load_stale(todo, ctx.store, cfg.stale_reasons, cfg.stale_doc_reasons)
    return DemoService(
        cfg, ctx, cache, stale=stale, replay=mode == "replay", feedback_path=feedback
    )


def warm_up(svc: DemoService) -> None:
    """Nạp FAISS, embedder, reranker trước câu đầu tiên."""
    r = svc.ctx.retrieval
    assert r is not None
    sc = r.cfg.system(svc.cfg.config)
    dkey, rkey = r.cfg.dense_key(sc), r.cfg.reranker_key_for(sc)
    if dkey is not None:
        r.faiss(dkey)
        r.encoder.embedder(dkey)
    if rkey is not None:
        r.reranker(rkey)
