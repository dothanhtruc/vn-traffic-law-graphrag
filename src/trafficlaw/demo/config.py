"""Cấu hình demo (``configs/demo.yaml``)."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field


class Sample(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    group: str
    question: str
    as_of: date | None = None


class GraphViewConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    max_nodes: int = Field(24, ge=1)


class DemoConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    config: str = "G"
    compare_config: str = "B0"
    budget_profile: Literal["default", "shared"] = "shared"
    data_cutoff: date
    utc_offset_h: int = 7
    min_question_chars: int = 5
    max_question_chars: int = 500
    max_comment_chars: int = 500
    history: int = 5
    port: int = 7860
    llm_timeout_s: float = 120
    llm_max_retries: int = 1
    cache: str = "data/demo/answer_cache.jsonl"
    feedback: str = "data/demo/feedback.jsonl"
    runs: str = "data/demo/runs.jsonl"
    eval_summary: str = "results/m14-test/summary.json"
    stale_reasons: list[str]
    """Mã trong ``amendment_todo.csv`` nghĩa là text của unit không còn cập nhật."""
    stale_doc_reasons: list[str] = Field(default_factory=list)
    """Như trên nhưng dòng không nêu unit ⇒ cảnh báo cho cả văn bản."""
    graph: GraphViewConfig = Field(default_factory=GraphViewConfig)
    samples: list[Sample]

    def today(self, now: datetime | None = None) -> date:
        """Ngày theo giờ Việt Nam (máy thuê có thể chạy UTC)."""
        tz = timezone(timedelta(hours=self.utc_offset_h))
        return (now or datetime.now(tz)).astimezone(tz).date()


def load_demo_config(path: str | Path) -> DemoConfig:
    return DemoConfig.model_validate(yaml.safe_load(Path(path).read_text(encoding="utf-8")))


def vn_date(d: date | None) -> str:
    return d.strftime("%d/%m/%Y") if d else "nay"
