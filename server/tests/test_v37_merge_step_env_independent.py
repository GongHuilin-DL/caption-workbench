"""v37 契约锁：分段归并这一步也不得依赖本机 LLM 服务在线状态。

用户报告 v36 包在真机上 `1 failed, 533 passed`：
`test_run_segmented_vision_finalize_on_merged_text` 断言
`"分段描述" in final_description["raw"]` 失败，raw 变成一段厨师做菜的长描述。

根因链（与 v36 同类但更靠前一步）：
- v36 给 `finalize_description` 加了 `finalize_llm_call` 注入，最终描述确定性了；
- 但 `video_merge.merge_segments` 仍调用 `_pick_llm` 选出的真实
  `registry.adapter(...).chat(...)`（默认目标 `127.0.0.1:11434`）；
- 用户真机 WSL 里 ollama 常驻 → 归并 LLM 真的生成了自由文本（厨师做菜描述）；
- 于是 `merged["text"]` 不再是 `_T` transport 注入的确定性「分段描述」，
  `finalize_description` 的 `raw` 自然也不含该字符串。

产品逻辑正确：真机上「归并 LLM 在线就真归并」是期望行为，不能改回拼接。
修的是回归用例的隐含环境假设——把 `_pick_llm` 也固定为 None
（concat_fallback），合并与最终描述两步都走确定性注入。

本轮**无产品代码改动**：只修测试口径 + 补契约锁。
"""
from __future__ import annotations

import tempfile
from pathlib import Path

import pytest

from app.core.container import container
from app.services import model_sources, provider_vision, video_merge
from app.services import video_frames as vf

ROOT = Path(__file__).resolve().parents[2]


def _llm_row():
    container.provider_registry.create({
        "name": "本地文本 LLM", "kind": "llm", "adapter": "ollama",
        "base_url": "http://127.0.0.1:11434", "model_id": "qwen2.5:7b",
        "capabilities": {"chat": True}})


class _OnlineResult:
    """模拟真机 ollama 在线：归并 LLM 返回自由生成的文本。"""
    ok = True
    error_code = None

    def __init__(self, text="模型自由生成的归并文本"):
        self.data = {"response": {"message": {"content": text}}}


def _spy_adapter(monkeypatch, chat_fn):
    """包一层真实 adapter：保留 spec/build_chat_request 给 run_vision 用，
    只接管 chat（归并 / 最终描述会走到它），便于计数或禁止调用。"""
    orig = container.provider_registry.adapter
    calls = {"chat": 0}

    def wrapped(pid):
        a = orig(pid)
        if a is None:
            return None
        def chat(*args, **kwargs):
            calls["chat"] += 1
            return chat_fn(*args, **kwargs)
        a.chat = chat
        return a
    monkeypatch.setattr(container.provider_registry, "adapter", wrapped)
    return calls


def test_merge_llm_online_changes_merged_text_root_cause(monkeypatch):
    """复现根因：归并 LLM 在线时 merged text 由模型决定，不由 transport 决定。"""
    container.init()
    _llm_row()
    _spy_adapter(monkeypatch, lambda *a, **k: _OnlineResult())
    r = video_merge.merge_segments(
        container.db, container.provider_registry, None,
        [{"segment_no": 0, "start_s": 0, "end_s": 30, "local_text": "分段描述"},
         {"segment_no": 1, "start_s": 30, "end_s": 60, "local_text": "分段描述"}])
    assert r["mode"] == "llm_merge" and not r["degraded"]
    assert r["text"] == "模型自由生成的归并文本"
    assert "分段描述" not in r["text"]      # 正是「raw 不含分段描述」的来源


def test_forced_concat_is_deterministic_and_offline(monkeypatch):
    """v37 修法：固定 _pick_llm=None → concat_fallback，文本完全由分段决定。"""
    container.init()
    _llm_row()
    monkeypatch.setattr(video_merge, "_pick_llm", lambda db, pid: None)
    calls = _spy_adapter(monkeypatch, lambda *a, **k: pytest.fail("不应调用真实 adapter"))
    r = video_merge.merge_segments(
        container.db, container.provider_registry, None,
        [{"segment_no": 0, "start_s": 0, "end_s": 30, "local_text": "分段描述"},
         {"segment_no": 1, "start_s": 30, "end_s": 60, "local_text": "分段描述"}])
    assert r["mode"] == "concat_fallback" and r["degraded"]
    assert calls["chat"] == 0
    assert r["text"].count("分段描述") == 2
    assert "[0 0.0s-30.0s]" in r["text"] and "[1 30.0s-60.0s]" in r["text"]


def _inject(monkeypatch):
    v = Path(tempfile.gettempdir()) / "cw-v37-seg.mp4"
    v.write_bytes(b"fake")
    monkeypatch.setattr("app.services.ffmpeg_probe.probe_video",
                        lambda *a, **k: {"ok": True, "duration": 60.0, "fps": 25,
                                         "width": 1280, "height": 720, "codec": "h264"})
    monkeypatch.setattr("app.services.provider_vision._roots",
                        lambda settings=None: [v.parent])
    fr = [vf.Frame(index=1, path=str(v), ts=0.0, strategy="fixed_fps")]
    monkeypatch.setattr("app.services.provider_vision.video_frames.extract_frames",
                        lambda *a, **k: vf.ExtractResult(True, fr, "fixed_fps", {},
                                                          warnings=[]))
    monkeypatch.setattr("app.services.provider_vision.load_images",
                        lambda paths, settings=None: ([
                            {"bare": "AA", "data_uri": "data:image/png;base64,AA",
                             "mime": "image/png", "name": "f.jpg", "size": 1}], None))
    return v


class _T:
    def post(self, url, body, headers):
        return {"status_code": 200, "json": {"choices": [{"message": {
            "content": "分段描述"}}]}}


def _cloud_source():
    container.provider_registry.create({
        "name": "云视觉", "kind": "vision", "adapter": "openai_compat",
        "base_url": "https://api.example.com/v1", "model_id": "cloud-vl",
        "capabilities": {"vision_image": True, "multi_image": True, "chat": True}})
    return next(x["id"] for x in model_sources.list_sources(container.db, {})["items"]
                if x["source_kind"] == "cloud")


def test_full_route_both_llm_steps_deterministic(monkeypatch):
    """整条分段路线：归并拼接 + 最终描述注入，全程不调用真实 adapter.chat。"""
    container.init()
    _llm_row()
    sid = _cloud_source()
    v = _inject(monkeypatch)
    monkeypatch.setattr(video_merge, "_pick_llm", lambda db, pid: None)
    calls = _spy_adapter(monkeypatch, lambda *a, **k: pytest.fail("不应调用真实 adapter"))
    r = provider_vision.run_segmented_vision(
        container.db, container.provider_registry, source_id=sid,
        video_path=str(v), segment_seconds=30.0, transport=_T(), finalize=True,
        finalize_llm_call=lambda m, p: "确定性最终描述",
        settings={"paths.allowed_source_dirs": [str(v.parent)]})
    assert r["ok"] and r["merge_mode"] == "concat_fallback"
    assert "分段描述" in r["text"]
    f = r["final_description"]
    assert f["text"] == "确定性最终描述" and not f["degraded"]
    assert "分段描述" in f["raw"]
    assert calls["chat"] == 0


def test_finalize_injection_wins_even_when_merge_llm_online(monkeypatch):
    """归并 LLM 在线 + finalize 注入：最终描述仍以注入为准。"""
    container.init()
    _llm_row()
    sid = _cloud_source()
    v = _inject(monkeypatch)
    calls = _spy_adapter(monkeypatch, lambda *a, **k: _OnlineResult("厨师在厨房忙碌"))
    r = provider_vision.run_segmented_vision(
        container.db, container.provider_registry, source_id=sid,
        video_path=str(v), segment_seconds=30.0, transport=_T(), finalize=True,
        finalize_llm_call=lambda m, p: "注入的最终描述",
        settings={"paths.allowed_source_dirs": [str(v.parent)]})
    assert r["ok"] and r["merge_mode"] == "llm_merge"
    assert r["final_description"]["text"] == "注入的最终描述"
    assert "厨师在厨房忙碌" in r["final_description"]["raw"]
    assert calls["chat"] == 1          # 只有归并调用；最终描述走注入


def test_regression_case_locks_both_steps_offline():
    """原失败用例必须同时固定「归并」与「最终描述」两处环境依赖。"""
    s = (ROOT / "server/tests/test_v35_finalize_and_frame_fixes.py").read_text(
        encoding="utf-8")
    assert 'monkeypatch.setattr(vm, "_pick_llm", lambda db, pid: None)' in s
    assert "finalize_llm_call=lambda m, p:" in s
    assert 'assert r["merge_mode"] == "concat_fallback"' in s
    assert 'assert "分段描述" in r2["final_description"]["raw"]' in s
