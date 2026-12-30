"""v36 契约锁：最终描述链路的回归用例不得依赖本机 LLM 服务在线状态。

用户报告：v35 包在真机上 `pytest` 出现 1 failed
（test_run_segmented_vision_finalize_on_merged_text 断言 degraded=True 失败）。

根因不是产品逻辑错误，而是**测试的环境耦合**：
- 用例用 `_T` transport 注入隔离了「视觉反推」的出网；
- 但 `finalize_description` 走真实 `registry.adapter(...).chat(...)`，
  会连本机 `http://127.0.0.1:11434`。
- 沙盒无 ollama → 调用失败 → 降级 → 断言通过；
- 用户真机 WSL 里 ollama 常驻 → 调用成功返回文本 → degraded=False → 假红。

真机上「有可用文本 LLM 就成功生成最终描述」恰恰是**期望行为**，
所以修的是测试口径 + 补可注入点，不是把成功改回降级。

v36：给 run_vision / run_segmented_vision 增 finalize_llm_call 透传（仅内部/契约，
不经 API body），两个用例都改成确定性注入；降级分支改为强制 _pick_llm=None。
"""
from __future__ import annotations

from pathlib import Path

from app.core.container import container
from app.services import provider_vision, video_finalize, video_merge
from app.services import video_frames as vf

ROOT = Path(__file__).resolve().parents[2]


def _frame(monkeypatch):
    """复用 v35 用例的抽帧/白名单注入，返回临时视频路径。"""
    import tempfile
    v = Path(tempfile.gettempdir()) / "cw-v36-seg.mp4"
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


def _cloud_source():
    from app.services import model_sources
    container.provider_registry.create({
        "name": "云视觉", "kind": "vision", "adapter": "openai_compat",
        "base_url": "https://api.example.com/v1", "model_id": "cloud-vl",
        "capabilities": {"vision_image": True, "multi_image": True, "chat": True}})
    return next(x["id"] for x in model_sources.list_sources(container.db, {})["items"]
                if x["source_kind"] == "cloud")


class _T:
    def post(self, url, body, headers):
        return {"status_code": 200, "json": {"choices": [{"message": {
            "content": "分段描述"}}]}}


def test_injected_finalize_never_touches_real_adapter(monkeypatch):
    """注入 llm_call 时，即使存在真实 ollama Provider 也不调用 adapter.chat。"""
    container.init()
    container.provider_registry.create({
        "name": "本地文本 LLM", "kind": "llm", "adapter": "ollama",
        "base_url": "http://127.0.0.1:11434", "model_id": "qwen2.5:7b",
        "capabilities": {"chat": True}})
    called = {"chat": 0}
    orig = container.provider_registry.adapter
    def spy(pid):
        a = orig(pid)
        if a is not None:
            real = a.chat
            def wrapped(*a_, **k_):
                called["chat"] += 1
                return real(*a_, **k_)
            a.chat = wrapped
        return a
    monkeypatch.setattr(container.provider_registry, "adapter", spy)
    r = video_finalize.finalize_description(
        container.db, container.provider_registry, text="多帧描述",
        llm_call=lambda m, p: "注入得到的最终描述")
    assert r["ok"] and not r["degraded"]
    assert r["text"] == "注入得到的最终描述"
    assert called["chat"] == 0       # 真机 ollama 在不在都无关


def test_no_llm_provider_structured_degrade_is_env_independent():
    """强制无可用 Provider：无论本机服务是否在线，都走结构化降级。"""
    container.init()
    orig = video_merge._pick_llm
    video_merge._pick_llm = lambda db, pid: None
    try:
        r = video_finalize.finalize_description(
            container.db, container.provider_registry, text="原始多帧描述")
    finally:
        video_merge._pick_llm = orig
    assert r["degraded"] and r["mode"] == "passthrough_fallback"
    assert r["error_code"] == "NO_LLM_PROVIDER" and r["text"] == "原始多帧描述"


def test_segmented_route_forwards_finalize_llm_call(monkeypatch):
    """分段 API 路线：finalize_llm_call 透传生效且不触真实 adapter。"""
    container.init()
    sid = _cloud_source()
    v = _frame(monkeypatch)
    seen = {}
    def llm_call(messages, params):
        seen["messages"] = messages
        return "确定性最终描述"
    r = provider_vision.run_segmented_vision(
        container.db, container.provider_registry, source_id=sid,
        video_path=str(v), segment_seconds=30.0, transport=_T(), finalize=True,
        finalize_llm_call=llm_call,
        settings={"paths.allowed_source_dirs": [str(v.parent)]})
    assert r["ok"] and r["final_description"]["text"] == "确定性最终描述"
    assert not r["final_description"]["degraded"]
    assert "分段描述" in seen["messages"][1]["content"]


def test_real_ollama_online_success_is_valid_not_a_bug():
    """模拟用户真机（ollama 在线）：LLM 返回文本 → 成功而非降级，属期望行为。

    v35 的失败正来自把「沙盒里 ollama 不在线」当成全局事实；此锁把真机行为
    也纳入契约，防止后续又有人把成功分支改回降级来"修测试"。
    """
    container.init()
    container.provider_registry.create({
        "name": "本地文本 LLM", "kind": "llm", "adapter": "ollama",
        "base_url": "http://127.0.0.1:11434", "model_id": "qwen2.5:7b",
        "capabilities": {"chat": True}})
    class _Fake:
        ok = True
        data = {"response": {"message": {"content": "真机归并出的最终描述"}}}
        error_code = None
    orig = container.provider_registry.adapter
    container.provider_registry.adapter = lambda pid: type(
        "A", (), {"chat": staticmethod(lambda *a, **k: _Fake())})()
    try:
        r = video_finalize.finalize_description(
            container.db, container.provider_registry, text="多帧描述")
    finally:
        container.provider_registry.adapter = orig
    assert r["ok"] and not r["degraded"]
    assert r["text"] == "真机归并出的最终描述"
    assert r["error_code"] is None


def test_api_body_does_not_expose_callable_injection():
    """finalize_llm_call 只在服务内部/契约注入，不进 HTTP 请求体。"""
    api = (ROOT / "server/app/api/model_sources.py").read_text(encoding="utf-8")
    assert "finalize_llm_call" not in api
    src = (ROOT / "server/app/services/provider_vision.py").read_text(encoding="utf-8")
    assert src.count("llm_call=finalize_llm_call") == 2
    assert "finalize_llm_call=None" in src


def test_v35_regression_case_no_longer_assumes_offline_ollama():
    """原失败用例已改为确定性注入，不再硬断言 degraded=True。"""
    s = (ROOT / "server/tests/test_v35_finalize_and_frame_fixes.py").read_text(
        encoding="utf-8")
    assert "finalize_llm_call=lambda m, p:" in s
    # v37：归并步骤也改成 monkeypatch 固定（不再靠手动赋值/网络状态）
    assert 'monkeypatch.setattr(vm, "_pick_llm", lambda db, pid: None)' in s
    assert 'assert r2["final_description"]["degraded"]' not in s
