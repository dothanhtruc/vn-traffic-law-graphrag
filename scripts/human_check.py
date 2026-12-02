"""Chấm tay ~100 câu trả lời của G (kiểm judge và đáp án tham chiếu). Không GPU, không LLM.

    uv run python -m scripts.human_check export [--run-id m14-test] [--config G] [--n 100]
    uv run python -m scripts.human_check score  [--run-id m14-test]

``export`` → ``results/<run>/human_check/``: ``phieu_1.html``, ``phieu_2.html`` (mở bằng trình
duyệt, không cần mạng, mỗi phiếu một thứ tự câu), ``sample.json``. Phiếu không chứa điểm judge.
Không ghi đè mẫu đã có (``--force`` bị từ chối khi đã có file nhãn).
``score`` đọc ``nhan_*.json`` (file người chấm xuất từ phiếu) → ``summary.json`` + ``summary.md``.
Script không tạo, sửa hay suy ra nhãn nào.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import date
from pathlib import Path
from typing import Any

import yaml

from trafficlaw.eval.human_check import (
    HumanFile,
    LabelError,
    check_files,
    draw_sample,
    grader_order,
    summarize,
    without,
)
from trafficlaw.eval.judge import answer_hash, render_for_judge
from trafficlaw.graph.embedded import EmbeddedStore
from trafficlaw.pipeline.answer import AnswerResult
from trafficlaw.report.fmt import vn_ci_dec, vn_ci_pct, vn_dec, vn_int, vn_pct
from trafficlaw.report.tables import md_table
from trafficlaw.utils.jsonl import read_jsonl
from trafficlaw.utils.seed import set_seed

REPO_ROOT = Path(__file__).resolve().parents[1]
FORM = REPO_ROOT / "src" / "trafficlaw" / "eval" / "human_form.html"
SEED, KEY, N_BOOT, N_FORMS = 42, "human_check_v1", 1000, 2
LEVELS = {"diem": "Điểm", "khoan": "Khoản", "dieu": "Điều"}


def unit_text(store: EmbeddedStore, uid: str, as_of: date) -> dict[str, str] | None:
    """Câu dẫn tổ tiên (Điều, Khoản) + cây con hiệu lực tại ``as_of``."""
    if store.get_node(uid) is None or store.version_at(uid, as_of) is None:
        return None
    up = store.get_nodes(store.ancestors(uid))
    ids = [i for i, a in up.items() if a.label in ("Dieu", "Khoan")]
    ids.sort(key=len)
    ids += list(store.subtree(uid, as_of=as_of))
    lines = []
    for i in dict.fromkeys(ids):
        v = store.version_at(i, as_of)
        if v is not None and (text := str(v.props.get("text") or "")):
            lines.append(text)
    doc = store.get_node(uid.split("/")[0])
    so_hieu = str(doc.props.get("so_hieu")) if doc else uid.split("/")[0]
    return {"unit": uid, "label": f"{so_hieu} — {_path(uid)}", "text": "\n".join(lines)}


def _path(uid: str) -> str:
    out = []
    for p in uid.split("/")[1:]:
        if p.startswith("PL"):
            out.append(f"Phụ lục {p[2:]}")
        elif p[0] == "D" and p[1:2].isdigit():
            out.append(f"Điều {p[1:]}")
        elif p[0] == "K" and p[1:2].isdigit():
            out.append(f"khoản {p[1:]}")
        else:
            out.append(f"điểm {p}")
    return " ".join(out)


def build_items(
    root: Path, run: Path, config: str, n: int, store: EmbeddedStore
) -> list[dict[str, Any]]:
    test = {r["qid"]: r for r in read_jsonl(root / "data/qa/test.jsonl")}
    sub = json.loads((root / "data/qa/subsets.json").read_text(encoding="utf-8"))
    sha = hashlib.sha256((root / "data/qa/test.jsonl").read_bytes()).hexdigest()
    if sub["test_sha256"] != sha:
        raise SystemExit("subsets.json lệch test.jsonl")
    ans = {
        r["qid"]: AnswerResult.model_validate(r)
        for r in read_jsonl(run / f"answers_{config}.jsonl")
        if r["status"] == "ok"
    }
    pool = {
        q: test[q]["question_type"]
        for q in sub["subsets"]["judge_200"]["qids"]
        if test[q]["question_type"] != "ngoai_pham_vi" and q in ans
    }
    items = []
    for q in draw_sample(pool, n, seed=SEED, key=KEY):
        it, res = test[q], ans[q]
        as_of = date.fromisoformat(it["as_of"])
        gold = list(it["gold_units"])
        cited = [c.unit_id for c in res.citations if c.unit_id]
        texts: list[dict[str, Any]] = []
        for uid in dict.fromkeys([*gold, *cited]):
            x = unit_text(store, uid, as_of)
            if x and x["unit"] not in {t["unit"] for t in texts}:
                texts.append({**x, "open": uid in gold})
        if not gold and it.get("pair_id"):  # câu "trước mốc": điều khoản của câu cùng cặp
            for other in test.values():
                if other["qid"] == q or other.get("pair_id") != it["pair_id"]:
                    continue
                d = date.fromisoformat(other["as_of"])
                for uid in other["gold_units"]:
                    if x := unit_text(store, uid, d):
                        note = f"CHƯA có hiệu lực ngày {as_of:%d/%m/%Y}; nội dung tại {d:%d/%m/%Y}"
                        if store.version_at(uid, as_of) is not None:
                            note = f"nội dung tại {d:%d/%m/%Y} (không phải ngày áp dụng)"
                        texts.append({**x, "label": f"{x['label']} — {note}", "open": True})
        items.append(
            {
                "qid": q,
                "as_of": as_of.strftime("%d/%m/%Y"),
                "question": it["question"],
                "reference": it["answer"],
                "answer": render_for_judge(res),
                "answer_hash": answer_hash(res),
                "texts": texts,
            }
        )
    return items


def render_form(items: list[dict[str, Any]], sample_sha: str, no: int) -> str:
    order = grader_order([x["qid"] for x in items], f"phieu_{no}", seed=SEED)
    by = {x["qid"]: x for x in items}
    data = {"sample_sha256": sample_sha, "phieu": str(no), "items": [by[q] for q in order]}
    payload = json.dumps(data, ensure_ascii=False).replace("<", "\\u003c")
    return FORM.read_text(encoding="utf-8").replace("__DATA__", payload)


def cmd_export(root: Path, args: argparse.Namespace) -> int:
    run = root / "results" / args.run_id
    out = run / "human_check"
    if (out / "sample.json").exists():
        if not args.force:
            print(f"{out / 'sample.json'} đã có — không ghi đè (dùng --force)")
            return 1
        if list(out.glob("nhan_*.json")):
            print("đã có file nhãn của người chấm — từ chối tạo mẫu mới")
            return 1
    pc = yaml.safe_load((root / "configs/paths.yaml").read_text(encoding="utf-8"))
    store = EmbeddedStore.from_dir(root / pc["graph_dir"])
    items = build_items(root, run, args.config, args.n, store)
    raw = json.dumps(items, ensure_ascii=False, sort_keys=True)
    sha = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    out.mkdir(parents=True, exist_ok=True)
    sample = {
        "sample_sha256": sha,
        "run_id": args.run_id,
        "config": args.config,
        "seed": SEED,
        "key": KEY,
        "items": [{"qid": x["qid"], "answer_hash": x["answer_hash"]} for x in items],
    }
    (out / "sample.json").write_text(
        json.dumps(sample, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n"
    )
    for k in range(1, N_FORMS + 1):
        (out / f"phieu_{k}.html").write_text(
            render_form(items, sha, k), encoding="utf-8", newline="\n"
        )
    print(f"{len(items)} câu → {out} (phieu_1.html, phieu_2.html)")
    return 0


def cmd_score(root: Path, args: argparse.Namespace) -> int:
    out = root / "results" / args.run_id / "human_check"
    sample = json.loads((out / "sample.json").read_text(encoding="utf-8"))
    paths = sorted(out.glob("nhan_*.json"))
    if not paths:
        print(f"chưa có file nhãn nào (nhan_*.json) trong {out} — chưa có kết quả chấm tay")
        return 2
    hashes = {x["qid"]: x["answer_hash"] for x in sample["items"]}
    try:
        files = [HumanFile.model_validate_json(p.read_text(encoding="utf-8")) for p in paths]
        warn = check_files(files, sample["sample_sha256"], hashes)
    except (ValueError, LabelError) as e:
        print(f"LỖI nhãn: {e}")
        return 1
    run = out.parent
    judge = {
        r["qid"]: (int(r["diem"]), str(r["judge_source"]))
        for r in read_jsonl(run / f"judge_{sample['config']}.jsonl")
        if r["status"] == "ok" and hashes.get(r["qid"]) == r["answer_hash"]
    }
    kind = {
        r["qid"]: str(r["source"]).rsplit("+", 1)[-1]
        for r in read_jsonl(root / "data/qa/test.jsonl")
    }
    s = summarize(files, judge, kind, n_boot=N_BOOT, seed=SEED)
    s["exposed"] = None
    if (ep := out / "exposed.json").exists():  # {qid: lý do có thể đã bị lộ}
        exposed = json.loads(ep.read_text(encoding="utf-8"))
        if lost := sorted(set(exposed) - set(hashes)):
            print(f"LỖI exposed.json: câu ngoài mẫu {lost}")
            return 1
        rest = without(files, set(exposed))
        s["exposed"] = {
            "qids": exposed,
            "n": len(exposed),
            "per_grader": summarize(rest, judge, kind, n_boot=N_BOOT, seed=SEED)["per_grader"],
        }
    s.update(
        status="ok",
        run_id=args.run_id,
        config=sample["config"],
        sample_sha256=sample["sample_sha256"],
        n_sample=len(hashes),
        warnings=warn,
        files={p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in paths},
    )
    (out / "summary.json").write_text(
        json.dumps(s, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n"
    )
    (out / "summary.md").write_text(render_md(s), encoding="utf-8", newline="\n")
    for w in warn:
        print("CẢNH BÁO", w)
    print(f"→ {out / 'summary.md'}")
    return 0


def _r(d: dict[str, Any] | None) -> str:
    return f"{vn_pct(d['mean'])} ({vn_ci_pct(d['ci'])}) [{vn_int(d['n'])}]" if d else "—"


def _k(name: str, d: dict[str, Any] | None) -> list[str]:
    if not d:
        return [name, "0", "—", "—", "—", "—"]
    return [
        name,
        vn_int(d["n"]),
        vn_pct(d["agree"]),
        f"{vn_dec(d['kappa'], 2)} ({vn_ci_dec(d['kappa_ci'])})",
        vn_pct(d["agree_binary"]),
        f"{vn_dec(d['kappa_binary'], 2)} ({vn_ci_dec(d['kappa_binary_ci'])})",
    ]


def render_md(s: dict[str, Any]) -> str:
    head = ["So", "n", "Khớp 0/1/2 (%)", "κ (CI)", "Khớp đúng/sai (%)", "κ đúng/sai (CI)"]
    md = [
        f"# Chấm tay — run `{s['run_id']}`, cấu hình {s['config']}",
        "",
        f"{s['n_graders']} người chấm, mẫu {s['n_sample']} câu (phân tầng trong judge_200, bỏ câu"
        " ngoài phạm vi). CI bootstrap theo câu. Nhãn bất đồng không được gộp.",
        "",
    ]
    if s["n_graders"] < 2:
        md += ["> Mới có **một** người chấm: chưa đo được độ đồng thuận giữa người với người.", ""]
    md += [f"> {w}" for w in s["warnings"]] + [""]
    md.append(
        md_table(
            ["Người chấm", "Đúng theo văn bản", "Không chấm được theo văn bản",
             "Đúng theo đáp án", "Judge, cùng câu", "Đáp án đúng/sai/không chắc"],
            [[g, _r(p["dung_theo_nguon"]), vn_int(p["khong_cham_duoc_theo_nguon"]),
              _r(p["dung_theo_dap_an"]), _r(p["judge_dung_cung_cau"]),
              "/".join(vn_int(p["dap_an"].get(k, 0)) for k in ("dung", "sai", "khong_chac"))]
             for g, p in s["per_grader"].items()],
        )
    )  # fmt: skip
    rows = []
    for g, p in s["per_grader"].items():
        rows += [
            _k(f"{g} – judge", p["voi_judge"]),
            _k(f"{g} – judge (chỉ LLM)", p["voi_judge_llm"]),
        ]
        if s["exposed"]:
            x = s["exposed"]["per_grader"][g]
            rows.append(_k(f"{g} – judge, bỏ câu có thể đã bị lộ", x["voi_judge"]))
    for n, p in s["pairs"].items():
        rows += [
            _k(f"{n}, theo đáp án", p["theo_dap_an"]),
            _k(f"{n}, theo văn bản", p["theo_nguon"]),
        ]
    return "\n".join([*md, "", md_table(head, rows), ""])


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sp = ap.add_subparsers(dest="cmd", required=True)
    for name in ("export", "score"):
        p = sp.add_parser(name)
        p.add_argument("--run-id", default="m14-test")
        p.add_argument("--root", type=Path, default=REPO_ROOT, help="gốc chứa data/ và results/")
        if name == "export":
            p.add_argument("--config", default="G")
            p.add_argument("--n", type=int, default=100)
            p.add_argument("--force", action="store_true")
    args = ap.parse_args(argv)
    set_seed(SEED)
    return cmd_export(args.root, args) if args.cmd == "export" else cmd_score(args.root, args)


if __name__ == "__main__":
    sys.exit(main())
