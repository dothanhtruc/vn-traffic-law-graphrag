"""Dịch vụ demo: kiểm đầu vào → ``answer_cached`` (truy hồi tuần tự) → view; phát lại; đánh giá.

Riêng tư (người dùng chốt 30/11/2026): câu hỏi của người xem chỉ ở bộ nhớ; chỉ **câu mẫu** được ghi
xuống ``answer_cache.jsonl``, chỉ khi người xem bấm đánh giá mới ghi ``feedback.jsonl``. Log không
chứa câu hỏi. (``demo.env`` tắt cache LLM / file analyzer / cache vector trên đĩa.)
"""

from __future__ import annotations

import logging
import threading
import unicodedata
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Literal

from trafficlaw.demo.config import DemoConfig, Sample
from trafficlaw.demo.view import (
    AnswerView,
    BaselineView,
    build_baseline_view,
    build_view,
    view_record,
)
from trafficlaw.demo.warnings import StaleUnit
from trafficlaw.pipeline.answer import AnswerContext, AnswerResult
from trafficlaw.pipeline.runner import (
    AnswerCache,
    CachedAnswer,
    CacheEntry,
    answer_cached,
    cache_fingerprint,
    normalize_question,
)
from trafficlaw.utils.jsonl import append_jsonl
from trafficlaw.verify.citations import doc_label

logger = logging.getLogger(__name__)

MSG_INTERNAL = "Hệ thống gặp lỗi khi xử lý câu hỏi này. Hãy thử lại."
MSG_REPLAY_MISS = (
    "Chế độ phát lại chỉ có các câu hỏi mẫu đã ghi (đúng câu và đúng ngày trong danh sách mẫu);"
    " câu này không có bản ghi nên không trả lời."
)
MSG_REPLAY_STALE = (
    "Bản ghi của câu này được tạo với dữ liệu hoặc mô hình khác cấu hình hiện hành nên không phát"
    " lại."
)


class DemoInputError(ValueError):
    """Đầu vào sai — thông điệp hiện cho người xem."""


def parse_as_of(text: str | None) -> date | None:
    """``dd/mm/yyyy`` hoặc ``yyyy-mm-dd``; trống → ``None``."""
    s = (text or "").strip()
    if not s:
        return None
    for fmt in ("%d/%m/%Y", "%Y-%m-%d", "%d-%m-%Y"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    raise DemoInputError("Ngày áp dụng không đúng dạng ngày/tháng/năm (ví dụ 15/08/2026).")


@dataclass
class DemoAnswer:
    view: AnswerView | None = None
    baseline: BaselineView | None = None
    error: str | None = None
    result: AnswerResult | None = None
    """Kết quả gốc (bench đo độ trễ, không hiển thị)."""


class DemoService:
    def __init__(
        self,
        cfg: DemoConfig,
        ctx: AnswerContext,
        cache: AnswerCache,
        *,
        stale: Sequence[StaleUnit],
        clock: Callable[[], date] | None = None,
        replay: bool = False,
        feedback_path: Path | None = None,
    ) -> None:
        if ctx.retrieval is None:
            raise ValueError("demo cần RetrievalContext")
        self.cfg, self.ctx, self.cache = cfg, ctx, cache
        self.stale = list(stale)
        self.clock = clock or cfg.today
        self.replay = replay
        self.feedback_path = feedback_path
        self._lock = threading.Lock()
        self._fb_lock = threading.Lock()
        self.doc_labels = {k: doc_label(p) for k, p in ctx.docs.items()}
        self._samples = {(normalize_question(s.question), s.as_of): s for s in cfg.samples}

    # ---- đầu vào
    def _check(self, question: str) -> str:
        q = " ".join(unicodedata.normalize("NFC", question or "").split())
        if len(q) < self.cfg.min_question_chars:
            raise DemoInputError("Hãy nhập câu hỏi.")
        if len(q) > self.cfg.max_question_chars:
            raise DemoInputError(f"Câu hỏi quá dài (tối đa {self.cfg.max_question_chars} ký tự).")
        return q

    def sample_of(self, question: str, as_of: date | None) -> Sample | None:
        return self._samples.get((normalize_question(question), as_of))

    # ---- phát lại
    def _recorded(self, e: CacheEntry) -> str:
        tz = timezone(timedelta(hours=self.cfg.utc_offset_h))
        return datetime.fromisoformat(e.result.timestamp).astimezone(tz).strftime("%d/%m/%Y")

    def _find(self, question: str, as_of: date | None, config: str) -> CacheEntry | None:
        fp = cache_fingerprint(self.ctx, config)
        nq = normalize_question(question)
        hits = [
            e
            for e in self.cache.entries()
            if e.result.config_name == config
            and normalize_question(e.result.question) == nq
            and (e.result.as_of == as_of if e.retrieval is None else e.result.as_of_param == as_of)
        ]
        if not hits:
            raise DemoInputError(MSG_REPLAY_MISS)
        good = [e for e in hits if e.fingerprint == fp]
        if not good:
            raise DemoInputError(MSG_REPLAY_STALE)
        return max(good, key=lambda e: e.result.timestamp)

    # ---- chạy
    def _run(
        self, q: str, as_of: date | None, config: str, persist: bool, use_cache: bool
    ) -> tuple[CachedAnswer, str | None]:
        if self.replay:
            e = self._find(q, as_of, config)
            assert e is not None
            return CachedAnswer(e.result, e.retrieval, True), self._recorded(e)
        r = answer_cached(
            q,
            as_of,
            config,
            self.ctx,
            self.cache,
            today=self.clock(),
            lock=self._lock,
            persist=persist,
            use_cache=use_cache,
        )
        return r, None

    def ask(
        self,
        question: str,
        as_of_text: str | None = None,
        *,
        compare: bool = False,
        use_cache: bool = True,
    ) -> DemoAnswer:
        out = DemoAnswer()
        try:
            q = self._check(question)
            as_of = parse_as_of(as_of_text)
            persist = self.sample_of(q, as_of) is not None
            r, when = self._run(q, as_of, self.cfg.config, persist, use_cache)
            assert self.ctx.retrieval is not None
            out.result = r.result
            out.view = build_view(
                r.result,
                r.retrieval,
                store=self.ctx.store,
                catalog=self.ctx.catalog,
                doc_labels=self.doc_labels,
                stale=self.stale,
                cutoff=self.cfg.data_cutoff,
                sanctions=self.ctx.retrieval.sanctions,
                max_graph_nodes=self.cfg.graph.max_nodes,
                cached=r.hit,
                replay_from=when,
            )
        except DemoInputError as e:
            out.error = str(e)
            return out
        except Exception as e:  # không để traceback/đường dẫn lọt ra UI
            logger.error("lỗi khi trả lời: %s", type(e).__name__)
            out.error = MSG_INTERNAL
            return out
        if compare:
            out.baseline = self._baseline(q, r.result.as_of, persist, use_cache)
        return out

    def _baseline(self, q: str, as_of: date, persist: bool, use_cache: bool) -> BaselineView:
        """B0 không đọc ngày trong câu hỏi ⇒ dùng đúng ngày G đã quyết."""
        try:
            r, when = self._run(q, as_of, self.cfg.compare_config, persist, use_cache)
            return build_baseline_view(r.result, when)
        except DemoInputError as e:
            msg = str(e)
        except Exception as e:
            logger.error("lỗi khi chạy B0: %s", type(e).__name__)
            msg = MSG_INTERNAL
        return BaselineView(as_of=as_of, state="error", message=msg)

    # ---- đánh giá
    def feedback(self, view: AnswerView, rating: Literal["dung", "sai"], comment: str = "") -> None:
        if self.feedback_path is None:
            return
        rec: dict[str, Any] = {
            **view_record(view),
            "rating": rating,
            "comment": comment.strip()[: self.cfg.max_comment_chars],
            "at": datetime.now(UTC).isoformat(timespec="seconds"),
            "git_commit": self.ctx.git_commit,
        }
        with self._fb_lock:
            append_jsonl(self.feedback_path, rec)
