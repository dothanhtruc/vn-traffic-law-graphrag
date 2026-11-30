"""Chạy ``answer()`` hàng loạt, resume được (M12 chạy thử trên val; M13 giai đoạn ``generate``).

- Khoá kết quả (CLAUDE.md mục 10): ``(config_name, qid, model_id, prompt_hash)``. Bản ghi ``ok`` /
  ``format_error`` là xong; ``error`` (lỗi mạng/hết retry) chạy lại ở lần sau.
- Truy hồi chạy **tuần tự** trước (``RetrievalContext`` không dùng chung giữa luồng; local chỉ đọc
  cache); gọi LLM song song ``workers`` luồng, chỉ luồng chính ghi JSONL (flush từng dòng).
- ``AnswerCache`` (demo M15, mục 12): khoá = câu hỏi chuẩn hoá + ngày (hoặc "không chọn ngày"
  kèm hôm nay) + ``cache_fingerprint`` (LLM, prompt, dữ liệu, truy hồi, embedding, reranker).
"""

from __future__ import annotations

import contextlib
import hashlib
import logging
import re
import threading
import unicodedata
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any, NamedTuple

from pydantic import BaseModel, ConfigDict

from trafficlaw.graph.store import canonical_json
from trafficlaw.llm.parallel import map_parallel
from trafficlaw.llm.types import QuotaExhaustedError
from trafficlaw.pipeline.answer import AnswerContext, AnswerResult, answer
from trafficlaw.retrieval.retrieve import RetrievalResult
from trafficlaw.utils.jsonl import JsonlWriter, done_keys, read_jsonl

logger = logging.getLogger(__name__)

KEY_FIELDS = ("config_name", "qid", "model_id", "prompt_hash")
DONE_STATUSES = ("ok", "format_error")


@dataclass(frozen=True)
class Query:
    qid: str
    question: str
    as_of: date | None


@dataclass
class RunStats:
    n_total: int = 0
    n_skipped: int = 0
    n_written: int = 0
    statuses: Counter[str] = field(default_factory=Counter)
    stopped: str | None = None


def done_answer_keys(path: str | Path) -> set[tuple[Any, ...]]:
    return done_keys(path, KEY_FIELDS, where=lambda r: r.get("status") in DONE_STATUSES)


def latest_results(path: str | Path) -> dict[tuple[Any, ...], dict[str, Any]]:
    """Bản ghi mới nhất theo khoá (bản ``ok``/``format_error`` thắng ``error`` cũ)."""
    out: dict[tuple[Any, ...], dict[str, Any]] = {}
    for r in read_jsonl(path):
        k = tuple(r.get(f) for f in KEY_FIELDS)
        prev = out.get(k)
        if (
            prev is None
            or prev.get("status") not in DONE_STATUSES
            or r.get("status") in (DONE_STATUSES)
        ):
            out[k] = r
    return out


def run_answers(
    queries: Sequence[Query],
    config_name: str,
    ctx: AnswerContext,
    out_path: str | Path,
    *,
    retrievals: Mapping[str, RetrievalResult] | None = None,
    workers: int = 1,
    use_llm_analyzer: bool = True,
    progress: Callable[[int, int], None] | None = None,
) -> RunStats:
    """Trả lời các câu chưa có kết quả xong; ghi ``AnswerResult`` vào ``out_path``."""
    st = RunStats(n_total=len(queries))
    ph = ctx.prompt_hash(config_name)
    done = done_answer_keys(out_path)
    todo = [q for q in queries if (config_name, q.qid, ctx.model_id, ph) not in done]
    st.n_skipped = len(queries) - len(todo)
    jobs: list[tuple[Query, RetrievalResult | None]] = []
    for q in todo:
        r = None
        if not ctx.is_no_rag(config_name):
            r = (retrievals or {}).get(q.qid)
            if r is None:
                if ctx.retrieval is None:
                    raise ValueError(
                        f"{q.qid}: thiếu kết quả truy hồi và không có RetrievalContext"
                    )
                r = ctx.retrieval.retrieve(
                    q.question, q.as_of, config_name, qid=q.qid, use_llm=use_llm_analyzer
                )
        jobs.append((q, r))

    def work(job: tuple[Query, RetrievalResult | None]) -> AnswerResult:
        q, r = job
        return answer(q.question, q.as_of, config_name, ctx, qid=q.qid, retrieval=r)

    with JsonlWriter(out_path) as w:
        for i, (_job, res) in enumerate(map_parallel(jobs, work, workers), 1):
            if isinstance(res, QuotaExhaustedError):
                st.stopped = str(res)
                break
            w.write(res.model_dump(mode="json"))
            st.n_written += 1
            st.statuses[res.status] += 1
            if progress:
                progress(i, len(jobs))
    return st


# --------------------------------------------------------------------------- cache demo


def normalize_question(q: str) -> str:
    s = unicodedata.normalize("NFC", q).lower()
    return re.sub(r"\s+", " ", s).strip()


def cache_fingerprint(ctx: AnswerContext, config_name: str) -> dict[str, Any]:
    """Mọi thứ quyết định câu trả lời ngoài câu hỏi và ngày (M15): LLM đã ghim, prompt, dữ liệu,
    cấu hình truy hồi, embedding/reranker (repo + revision). Không đổi ``prompt_hash`` của đánh
    giá."""
    serve = ctx.serve or {}
    fp: dict[str, Any] = {
        "config": config_name,
        "model_id": ctx.model_id,
        "llm": {k: serve.get(k) for k in ("hf_repo", "revision", "quantization", "vllm_version")},
        "llm_params": ctx.llm_params,
        "prompt_hash": ctx.prompt_hash(config_name),
        "data_version": ctx.data_version,
    }
    r = ctx.retrieval
    if r is None:
        return fp
    fp["catalog_sha256"] = r.meta.get("catalog_sha256")
    fp["graph_data_hash"] = r.meta.get("graph_data_hash")
    if ctx.is_no_rag(config_name):
        return fp
    sc = r.cfg.system(config_name)
    dkey, rkey = r.cfg.dense_key(sc), r.cfg.reranker_key_for(sc)
    an = r.analyzer
    fp["retrieval"] = {
        "system": sc.model_dump(mode="json"),
        "rrf": [r.cfg.rrf_k, r.cfg.rrf_depth],
        "bm25": r.cfg.bm25.model_dump(mode="json"),
        "expand": (sc.expand or r.cfg.expand).model_dump(mode="json"),
        "analyzer": {
            "model_id": an.model_id,
            "prompt": getattr(an.prompt, "hash", None),
            "schema": an.schema_hash,
            "catalog": an.tables.catalog_hash(),
        },
    }
    if dkey is not None:
        m = r.cfg.spec(dkey)
        fp["embedding"] = [dkey, m.hf_repo, m.revision, m.max_seq_length, m.prompt("query")]
    if rkey is not None:
        rr = r.cfg.reranker(rkey)
        fp["reranker"] = [rkey, rr.hf_repo, rr.revision, rr.max_length]
    return fp


def demo_key(question: str, as_of: date | None, today: date, fingerprint: Mapping[str, Any]) -> str:
    """``as_of = None`` (không chọn ngày) khác với chọn đúng ngày hôm nay: khi không chọn, ngày
    nêu trong câu hỏi quyết định; kèm ``today`` vì mặc định là hôm nay."""
    when = as_of.isoformat() if as_of else f"auto@{today.isoformat()}"
    raw = canonical_json([normalize_question(question), when, dict(fingerprint)])
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


class CacheEntry(BaseModel):
    """Một câu trả lời đã lưu + phần truy hồi (UI cần cho đồ thị con)."""

    model_config = ConfigDict(extra="forbid")
    key: str
    today: date
    fingerprint: dict[str, Any]
    result: AnswerResult
    retrieval: RetrievalResult | None = None


class AnswerCache:
    """Cache câu trả lời cho demo (M15): chỉ lưu ``status = ok``. ``path = None`` → chỉ bộ nhớ;
    ``put(persist=False)`` → không ghi đĩa (câu hỏi của người xem)."""

    def __init__(self, path: str | Path | None = None) -> None:
        self.path = Path(path) if path is not None else None
        self._d: dict[str, CacheEntry] = {}
        self._lock = threading.Lock()
        if self.path is not None:
            for r in read_jsonl(self.path):
                e = CacheEntry.model_validate(r)
                self._d[e.key] = e

    def get(self, key: str) -> CacheEntry | None:
        return self._d.get(key)

    def entries(self) -> list[CacheEntry]:
        return list(self._d.values())

    def put(self, entry: CacheEntry, *, persist: bool = True) -> bool:
        if entry.result.status != "ok":
            return False
        with self._lock:
            self._d[entry.key] = entry
            if persist and self.path is not None:
                with JsonlWriter(self.path) as w:
                    w.write(entry.model_dump(mode="json"))
        return True


class CachedAnswer(NamedTuple):
    result: AnswerResult
    retrieval: RetrievalResult | None
    hit: bool


def answer_cached(
    question: str,
    as_of: date | None,
    config_name: str,
    ctx: AnswerContext,
    cache: AnswerCache,
    *,
    today: date | None = None,
    lock: threading.Lock | None = None,
    persist: bool = True,
    use_cache: bool = True,
) -> CachedAnswer:
    """Demo: trả từ cache nếu có, ngược lại truy hồi rồi sinh câu trả lời.

    - ``as_of`` được truyền nguyên (kể cả ``None``) xuống truy hồi: ngày nêu trong câu hỏi có tác
      dụng khi không chọn ngày. B0 không đọc ngày trong câu hỏi ⇒ nơi gọi truyền ngày G đã quyết.
    - ``today`` đặt lại cho **cả** ``ctx`` và analyzer (app chạy qua nửa đêm), trong cùng ``lock``
      với truy hồi (``RetrievalContext`` không an toàn đa luồng).
    - Không lưu câu lỗi, câu ``format_error``, hay câu mà analyzer LLM bị lỗi tạm thời.
    """
    today = today or ctx.today
    no_rag = ctx.is_no_rag(config_name)
    fp = cache_fingerprint(ctx, config_name)
    key = demo_key(question, as_of, today, fp)
    if use_cache and (e := cache.get(key)) is not None:
        return CachedAnswer(e.result, e.retrieval, True)
    ret: RetrievalResult | None = None
    if no_rag:
        res = answer(question, as_of or today, config_name, ctx)
    else:
        if ctx.retrieval is None:
            raise ValueError("cần RetrievalContext")
        with lock if lock is not None else contextlib.nullcontext():
            ctx.today = today
            ctx.retrieval.analyzer.today = today
            ret = ctx.retrieval.retrieve(question, as_of, config_name)
        res = answer(question, as_of, config_name, ctx, retrieval=ret)
    if ret is None or ret.analysis.llm_status != "error":
        cache.put(
            CacheEntry(key=key, today=today, fingerprint=fp, result=res, retrieval=ret),
            persist=persist,
        )
    return CachedAnswer(res, ret, False)


__all__ = [
    "DONE_STATUSES",
    "KEY_FIELDS",
    "AnswerCache",
    "CacheEntry",
    "CachedAnswer",
    "Query",
    "RunStats",
    "answer_cached",
    "cache_fingerprint",
    "demo_key",
    "done_answer_keys",
    "latest_results",
    "normalize_question",
    "run_answers",
]
