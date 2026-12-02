"""M18: chạy lại hậu kiểm (``verify``) trên phản hồi LLM **đã ghi** của một run — không GPU,
không gọi LLM, không ghi đè run gốc.

    python -m scripts.verify_replay --run m14-dev --config G --answer-config configs/... --out DIR

Phản hồi thứ hai (sửa số) lấy nguyên từ bản ghi: nếu v2 báo danh sách vi phạm khác thì đây chỉ là
**gần đúng** (lượt sửa thật có thể khác); nếu bản ghi không có lượt sửa mà v2 cần → ``error`` ở
lượt sửa (câu vi phạm bị bỏ). ``--expect-same``: phải dựng lại y hệt bản ghi (kiểm replay với cấu
hình cũ).
"""

from __future__ import annotations

import argparse
import logging
import sys
from collections.abc import Sequence
from datetime import date
from pathlib import Path
from typing import Any

from trafficlaw.graph.embedded import EmbeddedStore
from trafficlaw.llm.prompt_loader import load_prompt
from trafficlaw.llm.types import LLMResult
from trafficlaw.pipeline.answer import AnswerContext, AnswerResult, answer, load_answer_config
from trafficlaw.retrieval.catalog import ChunkCatalog
from trafficlaw.retrieval.retrieve import RetrievalResult

logger = logging.getLogger("verify_replay")


class RecordedClient:
    """Trả lần lượt phản hồi đã ghi của một câu."""

    repair_prompt = None

    def __init__(self, model_id: str) -> None:
        self.model_id = model_id
        self.repair_prompt = load_prompt("format_repair")
        self.steps: list[tuple[str, Any]] = []

    def load(self, rec: AnswerResult) -> None:
        self.steps = [(rec.llm_text, rec.llm_output)]
        if rec.repair_output is not None:
            self.steps.append((rec.repair_text or "", rec.repair_output))

    def generate(self, messages: Any, **_kw: Any) -> LLMResult:
        if not self.steps:
            return LLMResult(
                text="", parsed=None, model_id=self.model_id, provider="replay", status="error"
            )
        text, parsed = self.steps.pop(0)
        return LLMResult(
            text=text, parsed=parsed, model_id=self.model_id, provider="replay", status="ok"
        )


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", type=Path, default=Path.cwd(), help="gốc có data/ và results/")
    ap.add_argument("--run", required=True)
    ap.add_argument("--config", default="G")
    ap.add_argument("--answer-config", type=Path, required=True)
    ap.add_argument("--out", type=Path, default=None)
    ap.add_argument("--expect-same", action="store_true")
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    run = a.root / "results" / a.run
    rows = [
        AnswerResult.model_validate_json(x)
        for x in (run / f"answers_{a.config}.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    rets = {}
    for x in (run / f"retrieve_{a.config}.jsonl").read_text(encoding="utf-8").splitlines():
        r = RetrievalResult.model_validate_json(x)
        rets[r.qid] = r
    client = RecordedClient(rows[0].model_id)
    ctx = AnswerContext(
        load_answer_config(a.answer_config),
        store=EmbeddedStore.from_dir(a.root / "data/graph"),
        catalog=ChunkCatalog.load(a.root / "data/index/chunks.jsonl"),
        retrieval=None,
        client=client,
        today=date(2026, 11, 3),
        run_id=f"{a.run}-replay",
        data_version=rows[0].data_version,
    )
    out, diff, no_repair = [], [], 0
    for r in rows:
        if r.status != "ok":
            out.append(r)
            continue
        client.load(r)
        n = answer(r.question, r.as_of_param, a.config, ctx, qid=r.qid, retrieval=rets[r.qid])
        no_repair += n.verify.repair_status == "error"
        if n.answer != r.answer or n.answer_status != r.answer_status:
            diff.append(r.qid)
        out.append(n)
    logger.info("%s câu, %s câu đổi, %s thiếu lượt sửa đã ghi", len(out), len(diff), no_repair)
    if a.out:
        a.out.mkdir(parents=True, exist_ok=True)
        (a.out / f"answers_{a.config}.jsonl").write_text(
            "".join(x.model_dump_json() + "\n" for x in out), encoding="utf-8", newline="\n"
        )
    if a.expect_same and diff:
        logger.error("khác bản ghi: %s", diff[:20])
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
