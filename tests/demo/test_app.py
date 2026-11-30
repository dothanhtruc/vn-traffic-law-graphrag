"""M15 — ``app/app.py`` import + dựng Blocks được (bỏ qua khi không cài nhóm ``demo``)."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

pytest.importorskip("gradio")

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def app_mod():
    spec = importlib.util.spec_from_file_location("demo_app", ROOT / "app/app.py")
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.parametrize("mode", ["live", "replay", "fake"])
def test_build_blocks(app_mod, make, mode, tmp_path) -> None:
    import gradio as gr

    app = app_mod.build_app(make(), mode, tmp_path)
    assert isinstance(app, gr.Blocks) and app.analytics_enabled is False
    conf = app.get_config_file()
    # không mở endpoint API nào cho bên ngoài
    assert all(d.get("api_visibility") != "public" for d in conf["dependencies"])


def test_asks_share_one_worker(app_mod, make, tmp_path) -> None:
    app = app_mod.build_app(make(), "live", tmp_path)
    fns = [f for f in app.fns.values() if f.concurrency_id == "ask"]
    assert len(fns) == 2 and {f.concurrency_limit for f in fns} == {1}


def test_launch_is_local_only(app_mod, dcfg) -> None:
    kw = app_mod.launch_kwargs(dcfg)
    assert kw["server_name"] == "127.0.0.1" and kw["share"] is False
    assert kw["show_error"] is False and str(ROOT) in kw["blocked_paths"]
    css = json.dumps(kw["theme"]._font_css if hasattr(kw["theme"], "_font_css") else [])
    assert "googleapis" not in css


def test_header_states_limits_and_reads_numbers_from_results(app_mod, dcfg, tmp_path) -> None:
    h = app_mod.header_html(dcfg, "live", tmp_path)
    assert "03/11/2026" in h and "không thay thế tư vấn pháp lý" in h
    assert "thông tin cá nhân" in h and "%" not in h  # thiếu file kết quả → không nêu số
    p = tmp_path / dcfg.eval_summary
    p.parent.mkdir(parents=True)
    m = {"metrics": {"judge_dung": {"mean": 0.123, "n": 77}}}
    p.write_text(json.dumps({"configs": {"G": m}}), "utf-8")
    h = app_mod.header_html(dcfg, "live", tmp_path)
    assert "12,3%" in h and "n = 77" in h
    assert "GIẢ" in app_mod.header_html(dcfg, "fake", tmp_path)
    assert "PHÁT LẠI" in app_mod.header_html(dcfg, "replay", tmp_path)
