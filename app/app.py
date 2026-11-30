"""Demo Gradio (M15). Chỉ là lớp giao diện — logic ở ``src/trafficlaw/demo``.

    uv run --no-sync python app/app.py            # máy thuê: vLLM shared + embedder + reranker
    uv run --no-sync python app/app.py --bench    # chạy mọi câu mẫu, đo VRAM/độ trễ, ghi cache
    uv run --no-sync python app/app.py --replay   # local: phát lại câu mẫu, không GPU, không LLM
    uv run --no-sync python app/app.py --fake     # local: dữ liệu và model GIẢ, chỉ xem giao diện

Chỉ nghe ``127.0.0.1`` (xem qua ``scripts/gpu/tunnel.sh --demo``), ``share=False``, tắt analytics,
font hệ thống (không tải tài nguyên ngoài).
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import statistics
import sys
import time
from pathlib import Path
from typing import Any

os.environ["GRADIO_ANALYTICS_ENABLED"] = "False"
os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:  # `python app/app.py` không có gốc repo trong sys.path
    sys.path.insert(0, str(REPO_ROOT))

import gradio as gr  # noqa: E402

from trafficlaw.demo.config import DemoConfig, load_demo_config, vn_date  # noqa: E402
from trafficlaw.demo.env import DemoSetupError, build_service, warm_up  # noqa: E402
from trafficlaw.demo.render import (  # noqa: E402
    CSS,
    esc,
    render_answer,
    render_baseline,
    render_error,
    render_graph,
    render_sources,
)
from trafficlaw.demo.service import DemoService  # noqa: E402
from trafficlaw.utils.git import git_commit  # noqa: E402
from trafficlaw.utils.jsonl import append_jsonl  # noqa: E402
from trafficlaw.utils.logging import setup_logging  # noqa: E402
from trafficlaw.utils.seed import set_seed  # noqa: E402

logger = logging.getLogger("demo")
HOST = "127.0.0.1"
EMPTY = '<div class="tl-card">Chưa có câu hỏi nào.</div>'

try:  # HF Space ZeroGPU (tuỳ chọn, CLAUDE.md mục 12); máy thuê/local không có package này
    import spaces  # type: ignore[import-not-found]

    gpu_task = spaces.GPU
except ImportError:

    def gpu_task(fn: Any) -> Any:
        return fn


def accuracy_note(cfg: DemoConfig, root: Path) -> str:
    """Số đo lấy từ ``results/`` (không gõ tay); thiếu file → không nêu số."""
    p = root / cfg.eval_summary
    base = "Câu trả lời do mô hình sinh ra và CÓ THỂ SAI kể cả khi trích dẫn hợp lệ."
    try:
        m = json.loads(p.read_text(encoding="utf-8"))["configs"][cfg.config]["metrics"]
        j = m["judge_dung"]
        pct = f"{100 * j['mean']:.1f}".replace(".", ",")
        same = cfg.budget_profile == "default"
        tail = "" if same else "; bản demo dùng ngữ cảnh ngắn hơn lúc đo, chưa được đo riêng"
        return f"{base} Trên tập test, LLM judge chấm đúng hoàn toàn {pct}% (n = {j['n']}{tail})."
    except (OSError, KeyError, TypeError, ValueError):
        return base


def header_html(cfg: DemoConfig, mode: str, root: Path) -> str:
    banner = {
        "fake": "DỮ LIỆU VÀ MÔ HÌNH GIẢ — chỉ để xem giao diện, nội dung không có giá trị.",
        "replay": "CHẾ ĐỘ PHÁT LẠI — chỉ có câu hỏi mẫu đã ghi; không có mô hình nào đang chạy.",
    }.get(mode)
    b = f'<div class="tl-banner">{esc(banner)}</div>' if banner else ""
    save = (
        "Bản này không lưu gì."
        if mode == "fake"
        else "Câu hỏi chỉ được lưu khi bạn bấm nút đánh giá."
    )
    return (
        f"{b}<h2>Hỏi đáp Luật Giao thông đường bộ Việt Nam — Graph RAG</h2>"
        f'<div class="tl-warn">⚠️ Thông tin tham khảo, không thay thế tư vấn pháp lý. '
        f"{esc(accuracy_note(cfg, root))}</div>"
        f"<div>Dữ liệu cập nhật đến <b>{esc(vn_date(cfg.data_cutoff))}</b>. Mỗi câu hỏi độc lập, hệ"
        " thống không nhớ các câu trước. <b>Không nhập thông tin cá nhân.</b>"
        f" {esc(save)}</div>"
    )


def build_app(svc: DemoService, mode: str, root: Path = REPO_ROOT) -> gr.Blocks:
    cfg = svc.cfg

    @gpu_task
    def run(question: str, as_of: str, compare: bool) -> Any:
        return svc.ask(question, as_of, compare=compare)

    def on_ask(question: str, as_of: str, compare: bool, history: list[str]) -> list[Any]:
        a = run(question, as_of, compare)
        old = history[: cfg.history]
        past = "".join(old) or EMPTY
        if a.view is None:
            card = render_error(a.error or "", question[: cfg.max_question_chars])
            no = gr.update(interactive=False)
            return [
                card, render_sources(None), render_graph(None), render_baseline(None), past,
                [card, *old][: cfg.history], None, "", no, no,
            ]  # fmt: skip
        card = render_answer(a.view)
        yes = gr.update(interactive=mode != "fake")
        return [
            card, render_sources(a.view), render_graph(a.view), render_baseline(a.baseline), past,
            [card, *old][: cfg.history], a.view, "", yes, yes,
        ]  # fmt: skip

    def rate(kind: str) -> Any:
        def fn(view: Any, comment: str) -> list[Any]:
            off = gr.update(interactive=False)
            if view is None:
                return ["Chưa có câu trả lời để đánh giá.", off, off, ""]
            svc.feedback(view, kind, comment or "")  # type: ignore[arg-type]
            return ["Đã ghi đánh giá cho câu này. Cảm ơn bạn.", off, off, ""]

        return fn

    with gr.Blocks(title="Hỏi đáp Luật Giao thông — Graph RAG", analytics_enabled=False) as app:
        gr.HTML(header_html(cfg, mode, root))
        history = gr.State([])
        view_state = gr.State(None)
        with gr.Row():
            with gr.Column(scale=3):
                question = gr.Textbox(
                    label="Câu hỏi",
                    lines=2,
                    max_length=cfg.max_question_chars,
                    elem_id="cau-hoi",
                )
            with gr.Column(scale=1, min_width=220):
                as_of = gr.Textbox(
                    label="Áp dụng tại ngày",
                    placeholder="dd/mm/yyyy — để trống được",
                    info="Trống: theo ngày nêu trong câu hỏi, không có thì hôm nay.",
                    max_length=10,
                    elem_id="ngay",
                )
                compare = gr.Checkbox(
                    label="So sánh với LLM không RAG (B0)", value=False, elem_id="so-sanh"
                )
        ask = gr.Button("Hỏi", variant="primary", elem_id="hoi")
        gr.Examples(
            examples=[[s.question, vn_date(s.as_of) if s.as_of else ""] for s in cfg.samples],
            example_labels=[
                f"{s.group}: {s.question}" + (f" [{vn_date(s.as_of)}]" if s.as_of else "")
                for s in cfg.samples
            ],
            inputs=[question, as_of],
            label="Câu hỏi mẫu",
            cache_examples=False,
            api_visibility="private",
        )
        with gr.Tabs():
            with gr.Tab("Trả lời"):
                answer_html = gr.HTML(EMPTY, elem_id="tra-loi")
                with gr.Row():
                    good = gr.Button("👍 Đúng", interactive=False, elem_id="dung")
                    bad = gr.Button("👎 Sai / thiếu", interactive=False, elem_id="sai")
                comment = gr.Textbox(
                    label="Góp ý (tuỳ chọn, gửi cùng đánh giá)", max_length=cfg.max_comment_chars
                )
                rated = gr.Markdown("")
            with gr.Tab("Nguồn và phiên bản"):
                sources_html = gr.HTML(render_sources(None), elem_id="nguon")
            with gr.Tab("Đồ thị con"):
                graph_html = gr.HTML(render_graph(None), elem_id="do-thi")
            with gr.Tab("So sánh không RAG (B0)"):
                base_html = gr.HTML(render_baseline(None), elem_id="b0")
            with gr.Tab("Câu đã hỏi trong phiên"):
                past_html = gr.HTML(EMPTY, elem_id="lich-su")

        outs = [
            answer_html, sources_html, graph_html, base_html, past_html, history, view_state, rated,
            good, bad,
        ]  # fmt: skip
        ev: dict[str, Any] = {
            "fn": on_ask,
            "inputs": [question, as_of, compare, history],
            "outputs": outs,
            "concurrency_limit": 1,
            "concurrency_id": "ask",
            "api_visibility": "private",
        }
        ask.click(**ev)
        question.submit(**ev)
        for btn, kind in ((good, "dung"), (bad, "sai")):
            btn.click(
                rate(kind),
                inputs=[view_state, comment],
                outputs=[rated, good, bad, comment],
                api_visibility="private",
            )
    app.queue(default_concurrency_limit=1, max_size=20, api_open=False)
    return app


def launch_kwargs(cfg: DemoConfig, root: Path = REPO_ROOT) -> dict[str, Any]:
    font = ["system-ui", "Segoe UI", "Arial", "sans-serif"]
    return {
        "server_name": HOST,
        "server_port": cfg.port,
        "share": False,
        "show_error": False,
        "footer_links": [],
        "theme": gr.themes.Default(font=font, font_mono=["Consolas", "monospace"]),
        "css": CSS,
        "ssr_mode": False,
        "blocked_paths": [str(root)],
        "strict_cors": True,
    }


# --------------------------------------------------------------------------- bench


def _pct(xs: list[float], q: float) -> float:
    s = sorted(xs)
    return round(s[min(len(s) - 1, int(q * len(s)))], 2)


def bench(svc: DemoService, root: Path, startup_s: float) -> int:
    """Mọi câu mẫu: G + B0 (ghi cache phát lại), rồi G lần hai bỏ cache, rồi G lấy từ cache."""
    from scripts.answer import VramSampler

    cfg = svc.cfg
    rows: list[dict[str, Any]] = []
    with VramSampler() as vs:
        for phase, kw in (
            ("lan_1", {"use_cache": False}),
            ("lan_2", {"use_cache": False}),
            ("cache", {"use_cache": True}),
        ):
            for s in cfg.samples:
                day = vn_date(s.as_of) if s.as_of else ""
                t0 = time.perf_counter()
                a = svc.ask(s.question, day, **kw)
                dt = round(time.perf_counter() - t0, 2)
                row: dict[str, Any] = {"phase": phase, "sample": s.id, "wall_s": dt}
                if a.view is None or a.result is None:
                    row["error"] = a.error
                else:
                    row |= {
                        "state": a.view.state,
                        "as_of": a.view.as_of.isoformat(),
                        "warnings": [w.code for w in a.view.warnings],
                        "cached": a.view.cached,
                        "llm_ms": a.result.latency_ms,
                        "prompt_tokens": a.result.usage.prompt_tokens,
                        "n_llm_calls": a.result.n_llm_calls,
                        "answer": a.result.answer,
                    }
                if phase == "lan_1" and a.result is not None:
                    t0 = time.perf_counter()
                    b = svc.ask(s.question, day, compare=True)
                    row["b0_wall_s"] = round(time.perf_counter() - t0, 2)
                    row["b0_state"] = b.baseline.state if b.baseline else None
                rows.append(row)
                print(phase, s.id, row.get("state") or row.get("error"), f"{dt} s", flush=True)
    rec: dict[str, Any] = {
        "kind": "bench",
        "git_commit": git_commit(root),
        "finished_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "startup_s": round(startup_s, 1),
        "nvidia_smi_peak_mib": vs.peak_mib,
        "nvidia_smi_total_mib": vs.total_mib,
        "serve": svc.ctx.serve,
        "rows": rows,
    }
    for phase in ("lan_1", "lan_2", "cache"):
        xs = [r["wall_s"] for r in rows if r["phase"] == phase and "error" not in r]
        if xs:
            rec[phase] = {
                "n": len(xs),
                "first_s": xs[0],
                "p50_s": round(statistics.median(xs), 2),
                "p95_s": _pct(xs, 0.95),
                "max_s": max(xs),
            }
    append_jsonl(root / cfg.runs, rec)
    print(json.dumps({k: v for k, v in rec.items() if k != "rows"}, ensure_ascii=False))
    bad = [r for r in rows if r.get("error") or r.get("state") in (None, "error")]
    return 1 if bad else 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--replay", action="store_true")
    g.add_argument("--fake", action="store_true")
    g.add_argument("--bench", action="store_true")
    ap.add_argument("--port", type=int)
    args = ap.parse_args(argv)
    for s in (sys.stdout, sys.stderr):  # console Windows cp1252
        if hasattr(s, "reconfigure"):
            s.reconfigure(encoding="utf-8")
    setup_logging()
    set_seed(42)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    cfg = load_demo_config(REPO_ROOT / "configs" / "demo.yaml")
    if args.port:
        cfg.port = args.port
    mode = "replay" if args.replay else "fake" if args.fake else "live"
    t0 = time.perf_counter()
    try:
        svc = build_service(REPO_ROOT, cfg, mode)  # type: ignore[arg-type]
    except DemoSetupError as e:
        print(f"không khởi động được: {e}", file=sys.stderr)
        return 1
    if mode == "live":
        warm_up(svc)
    startup = time.perf_counter() - t0
    if args.bench:
        return bench(svc, REPO_ROOT, startup)
    print(f"sẵn sàng sau {startup:.1f} s — http://{HOST}:{cfg.port}", flush=True)
    if mode == "live":
        append_jsonl(
            REPO_ROOT / cfg.runs,
            {
                "kind": "serve",
                "startup_s": round(startup, 1),
                "git_commit": git_commit(REPO_ROOT),
                "started_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            },
        )
    build_app(svc, mode).launch(**launch_kwargs(cfg))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
