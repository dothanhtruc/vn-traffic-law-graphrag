"""Phiếu để NGƯỜI viết câu hỏi đánh giá (M19). Không GPU, không LLM.

    python -m scripts.human_questions export            # data/qa/human/phieu_{dev,khoa}.html
    python -m scripts.human_questions html              # dựng lại HTML từ phiếu đã có
    python -m scripts.human_questions check FILE.json   # kiểm file, không in nội dung câu
    python -m scripts.human_questions import FILE.json [--drop F]  # → human/dev.jsonl
    python -m scripts.human_questions merge             # dev cũ + dev.jsonl → data/qa/dev_m19.jsonl

``export`` không ghi đè phiếu đã có. ``check`` in số câu, mã lỗi theo qid và sha256 — dùng được cho
phần ``khoa`` mà không lộ câu hỏi. Phần ``khoa`` chỉ nhập với ``--unlock`` ở lượt đo cuối, sau khi
cấu hình đã chốt. Script không tạo hay sửa câu hỏi nào.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import Counter
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from scripts.qa_tool import QAEnv, plan_cfg
from trafficlaw.eval.qa_human import (
    N_OOS,
    NEED,
    PARTS,
    HFile,
    HumanFileError,
    check,
    form_item,
    oos_item,
    plan,
    summarize,
    to_items,
)
from trafficlaw.eval.qa_validate import GraphView
from trafficlaw.retrieval.catalog import ChunkCatalog
from trafficlaw.train.data import filter_items, gold_units_of, load_items
from trafficlaw.utils.jsonl import read_jsonl

REPO_ROOT = Path(__file__).resolve().parents[1]
FORM = REPO_ROOT / "src" / "trafficlaw" / "eval" / "question_form.html"
DEV = "data/qa/dev_multi.jsonl"


def trained_units(root: Path) -> set[str]:
    """Điều khoản là positive khi fine-tune M14 (train trừ câu liên quan gold test/dev)."""
    cat = ChunkCatalog.load(root / "data/index/chunks.jsonl")
    golds = {
        "test": gold_units_of(root / "data/qa/test.jsonl"),
        "dev": gold_units_of(root / DEV),
    }
    kept, _ = filter_items(load_items(root / "data/qa/train.jsonl"), cat, golds)
    return {cat.get(i.chunk_id).unit_id for i in kept if i.chunk_id}


def form_path(root: Path, part: str) -> Path:
    return root / "data/qa/human" / f"phieu_{part}.json"


def write_html(root: Path, part: str) -> None:
    body = json.loads(form_path(root, part).read_text(encoding="utf-8"))
    payload = json.dumps(body, ensure_ascii=False).replace("<", "\\u003c")
    html = FORM.read_text(encoding="utf-8").replace("__DATA__", payload)
    form_path(root, part).with_suffix(".html").write_bytes(html.encode())


def cmd_export(root: Path) -> int:
    d = root / "data/qa/human"
    if any(form_path(root, p).exists() for p in PARTS):
        print(f"{d} đã có phiếu — không ghi đè", file=sys.stderr)
        return 2
    env = QAEnv(root)
    gv = GraphView(env.store)
    cfg = plan_cfg(env)
    picked, stats = plan(
        env.store,
        trained=trained_units(root),
        test_gold=gold_units_of(root / "data/qa/test.jsonl"),
        dev_gold=gold_units_of(root / DEV),
        cfg=cfg,
    )
    d.mkdir(parents=True, exist_ok=True)
    for part in PARTS:
        # xen kẽ loại câu: thứ tự theo vị trí trong loại rồi theo loại (tránh mệt vì một loại dài)
        k: Counter[str] = Counter()
        rows = []
        for s in picked[part]:
            k[s.qtype] += 1
            rows.append((k[s.qtype], s.qtype, s))
        rows.sort(key=lambda r: r[:2])
        items = [form_item(s, f"{part}-{t}-{i:02d}", gv) for i, t, s in rows]
        items += [
            oos_item(f"{part}-ngoai_pham_vi-{i:02d}", cfg.as_of) for i in range(1, N_OOS[part] + 1)
        ]
        need = sum(NEED[part].values()) + NEED[part].get("theo_thoi_diem", 0) + N_OOS[part]
        body: dict[str, Any] = {"part": part, "need": need, "items": items}
        raw = json.dumps(body, ensure_ascii=False, sort_keys=True)
        body["form_sha256"] = hashlib.sha256(raw.encode()).hexdigest()
        form_path(root, part).write_bytes(
            (json.dumps(body, ensure_ascii=False, indent=1) + "\n").encode()
        )
        write_html(root, part)
        types = dict(Counter(x["type"] for x in items))
        print(f"{part}: {len(items)} gợi ý (cần ~{need} câu) {types}")
    print("thống kê:", json.dumps(stats, ensure_ascii=False))
    return 0


def _load(root: Path, path: Path) -> tuple[HFile, dict[str, Any], Any, list[dict]]:
    f = HFile.model_validate_json(path.read_text(encoding="utf-8"))
    form = json.loads(form_path(root, f.part).read_text(encoding="utf-8"))
    env = QAEnv(root)
    rows = to_items(f, form, GraphView(env.store).tier_of)
    other = []
    for p in ("data/qa/test.jsonl", "data/qa/train.jsonl", "data/qa/val.jsonl", DEV):
        other += [r["question"] for r in read_jsonl(root / p)]
    for p in PARTS:
        q = root / "data/qa/human" / f"{p}.jsonl"
        if p != f.part and q.exists():
            other += [r["question"] for r in read_jsonl(q)]
    res = check(rows, form, env.store, other, env.validate_cfg)
    return f, form, res, rows


def cmd_check(root: Path, path: Path) -> int:
    try:
        f, _, res, _ = _load(root, path)
    except (HumanFileError, ValueError) as e:
        print(f"file không hợp lệ: {type(e).__name__}", file=sys.stderr)
        if isinstance(e, HumanFileError):
            print(str(e), file=sys.stderr)
        return 2
    s = summarize(res)
    print(f"phần {f.part}: {s.n_items} câu {s.types}")
    print("câu có AI hỗ trợ (không tính):", sum(q.ai for q in f.questions))
    print("lỗi:", s.errors or "không")
    print("cảnh báo:", s.warnings or "không")
    print("sha256:", hashlib.sha256(path.read_bytes()).hexdigest())
    return 1 if s.errors else 0


def drop_rows(rows: list[dict], drop: dict[str, str]) -> list[dict]:
    """Bỏ câu theo danh sách người dùng duyệt (mã gợi ý → lý do); cặp hai ngày bỏ cả hai."""

    def sid(r: dict) -> str:
        return str(r["pair_id"] or r["qid"])[2:]

    unknown = set(drop) - {sid(r) for r in rows}
    if unknown:
        raise HumanFileError(f"mã cần bỏ không có trong file: {sorted(unknown)}")
    return [r for r in rows if sid(r) not in drop]


def cmd_merge(root: Path) -> int:
    """Nối dev cũ + câu người viết (không đổi nội dung câu nào)."""
    out = root / "data/qa/dev_m19.jsonl"
    rows = [*read_jsonl(root / DEV), *read_jsonl(root / "data/qa/human/dev.jsonl")]
    if len({r["qid"] for r in rows}) != len(rows):
        print("trùng qid", file=sys.stderr)
        return 1
    out.write_bytes("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows).encode())
    print(f"{len(rows)} câu → {out}")
    return 0


def cmd_import(root: Path, path: Path, unlock: bool, drop_file: Path | None) -> int:
    f, _, res, rows = _load(root, path)
    if f.part == "khoa" and not unlock:
        print("phần khoá chỉ nhập ở lượt đo cuối (--unlock)", file=sys.stderr)
        return 2
    s = summarize(res)
    total = len(rows)
    if drop_file is not None:
        rows = drop_rows(rows, json.loads(drop_file.read_text(encoding="utf-8")))
    bad = {q for q, _ in s.errors}
    # câu lỗi bị bỏ (cặp theo thời điểm bỏ cả hai); không sửa câu nào
    bad |= {r["qid"] for r in rows if r["pair_id"] and {r["qid"], r["pair_id"]} & bad}
    pairs = {r["pair_id"] for r in rows if r["qid"] in bad and r["pair_id"]}
    good = [r for r in rows if r["qid"] not in bad and r["pair_id"] not in pairs]
    out = root / "data/qa/human" / f"{f.part}.jsonl"
    if out.exists():
        print(f"{out} đã có — không ghi đè", file=sys.stderr)
        return 2
    out.write_bytes("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in good).encode())
    print(f"nhập {len(good)}/{total} dòng → {out}; validator chặn: {s.errors or 'không'}")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["export", "html", "check", "import", "merge"])
    ap.add_argument("file", nargs="?", type=Path)
    ap.add_argument("--root", type=Path, default=REPO_ROOT)
    ap.add_argument("--unlock", action="store_true")
    ap.add_argument("--drop", type=Path, default=None)
    a = ap.parse_args(argv)
    if a.cmd == "export":
        return cmd_export(a.root)
    if a.cmd == "html":
        for part in PARTS:
            write_html(a.root, part)
        return 0
    if a.cmd == "merge":
        return cmd_merge(a.root)
    if a.file is None:
        ap.error("cần đường dẫn file")
    return (
        cmd_check(a.root, a.file)
        if a.cmd == "check"
        else cmd_import(a.root, a.file, a.unlock, a.drop)
    )


if __name__ == "__main__":
    sys.exit(main())
