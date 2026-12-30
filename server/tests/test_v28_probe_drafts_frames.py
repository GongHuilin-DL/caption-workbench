"""v28 契约锁：模型列表零可选依赖、设置持久化、草稿持久化、抽帧策略真实性。"""
from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from app.core.container import container
from app.core.paths import data_dir
from app.main import create_app
from app.services import local_installs as li
from app.services import video_frames as vf

ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / "web"


# ---------- 1. 模型列表：不再因服务端缺 httpx 变 404 ModuleNotFoundError ----------

def test_local_services_probe_has_no_optional_http_dependency():
    src = (ROOT / "server/app/services/local_services.py").read_text(encoding="utf-8")
    assert "import httpx" not in src
    assert "from urllib.request" in src
    assert "def _get" in src


def test_service_models_failure_is_structured_not_404(monkeypatch):
    container.init()
    # 服务已登记但端点不可达：真机会表现为 URLError / ConnectError
    container.db.execute(
        "INSERT OR REPLACE INTO local_services(id,kind,endpoint,probe_url,version,"
        "capabilities_json,manage_mode,detected_at,last_probe_at,health,note) "
        "VALUES('local-ollama','ollama','http://127.0.0.1:1','x','0.5','{}','manual',0,0,"
        "'installed','')")
    monkeypatch.setattr(container.local_services, "_get",
                        lambda url: (_ for _ in ()).throw(OSError("down")))
    with TestClient(create_app()) as c:
        r = c.get("/api/services/local-ollama/models")
        assert r.status_code == 200
        b = r.json()
        assert b["ok"] is False and b["models"] == []
        assert b["error_code"] == "SERVICE_MODELS_UNAVAILABLE"
        assert "受控启动" in b["hint"] and "ModuleNotFoundError" not in str(b)
    sv = (WEB / "src/views/ServicesView.vue").read_text(encoding="utf-8")
    assert "if (!r.ok)" in sv and "r.hint" in sv


# ---------- 2. 设置页 custom_paths 与持久化 ----------

def test_settings_custom_paths_persist_and_take_effect(tmp_path, monkeypatch):
    container.init()
    # v29：模拟真机 PATH 里存在另一个 ollama（如 /snap/bin/ollama），
    # 断言仍以用户显式配置的非标路径为准，且用例不再依赖真机是否装了 ollama。
    monkeypatch.setattr(li.shutil, "which", lambda name: "/snap/bin/ollama" if name == "ollama" else None)
    bindir = tmp_path / "opt-ollama"
    bindir.mkdir()
    exe = bindir / "ollama"
    exe.write_text("#!/bin/sh\n", encoding="utf-8")
    exe.chmod(0o755)
    with TestClient(create_app()) as c:
        r = c.put("/api/settings", json={"patch": {
            "services": {"local_probe": {
                "enabled": True,
                "custom_paths": {"ollama": [str(bindir)], "llama_cpp": []},
            }}}})
        assert r.status_code == 200
        assert r.json()["services"]["local_probe"]["custom_paths"]["ollama"] == [str(bindir)]
        # 重新读一次，确认落库而非内存态
        again = c.get("/api/settings").json()
        assert again["services"]["local_probe"]["custom_paths"]["ollama"] == [str(bindir)]
        # deep merge 不覆盖其它设置段
        assert "uploads" in again and "network" in again and "ui" in again
    assert li._find_binary("ollama", [str(bindir)]) == exe
    # 页面可编辑该段
    s = (WEB / "src/views/SettingsView.vue").read_text(encoding="utf-8")
    assert "custom_paths.ollama" in s and "custom_paths.llama_cpp" in s
    assert "services: {" in s and "NSwitch" in s


def test_ui_drafts_persist_without_key_material():
    container.init()
    with TestClient(create_app()) as c:
        c.put("/api/settings", json={"patch": {"ui": {"drafts": {
            "workbench": {"source_kind": "ollama", "model_id": "ollama:qwen2.5vl:3b",
                          "batch_size": 2},
            "video": {"segmented": True, "segment_seconds": 45},
        }}}})
        body = c.get("/api/settings").json()
        assert body["ui"]["drafts"]["workbench"]["batch_size"] == 2
        assert body["ui"]["drafts"]["video"]["segment_seconds"] == 45
        assert "api_key" not in json.dumps(body["ui"]["drafts"])
        # 写 workbench 不覆盖 video 草稿
        c.put("/api/settings", json={"patch": {"ui": {"drafts": {
            "workbench": {"source_kind": "integrated"}}}}})
        assert c.get("/api/settings").json()["ui"]["drafts"]["video"]["segmented"] is True


def test_provider_config_and_secret_persist():
    """用户特别提醒：Provider 页配置与 Key 必须持久化（重启自动加载）。"""
    container.init()
    with TestClient(create_app()) as c:
        r = c.post("/api/providers", json={
            "name": "持久化校验", "kind": "vision", "adapter": "openai_compat",
            "base_url": "https://api.example.com/v1", "model_id": "v-1",
            "api_key": "sk-should-not-appear", "capabilities": {"vision_image": True}})
        assert r.status_code == 200, r.text
        pid = r.json()["id"]
        listing = c.get("/api/providers").json()
        row = next(x for x in (listing["items"] if isinstance(listing, dict) else listing)
                   if x["id"] == pid)
        assert "sk-should-not-appear" not in json.dumps(row)
        assert container.provider_registry.secret(pid) == "sk-should-not-appear"
        # 模拟重启：重新构造 registry 后仍能恢复（配置与密钥都在库里）
        from app.providers.registry import ProviderRegistry
        reg = ProviderRegistry(container.db, container.vault)
        assert reg.load_all() is not None
        assert reg.secret(pid) == "sk-should-not-appear"


def test_workbench_and_video_draft_contract():
    wb = (WEB / "src/views/WorkbenchView.vue").read_text(encoding="utf-8")
    vp = (WEB / "src/components/VideoTaskPanel.vue").read_text(encoding="utf-8")
    assert "restoreDraft" in wb and "saveDraft" in wb and "ui.drafts" in wb
    assert "restoreDraft" in vp and "saveDraft" in vp
    st = (WEB / "src/stores/app.ts").read_text(encoding="utf-8")
    assert "local_probe" in st and "candidate_endpoints" in st


# ---------- 3. 关键帧 / 场景变化的真实检测与时间戳 ----------

def test_strategy_vf_and_principles_are_real():
    for strategy, frag in (("fixed_fps", "fps=1.0"),
                           ("keyframes", "eq(pict_type,I)"),
                           ("scene_change", f"gt(scene,{vf.SCENE_THRESHOLD})")):
        args = vf.build_ffmpeg_args("v.mp4", Path(data_dir()) / "frames" / "strategy",
                                    strategy=strategy, fps=1.0, max_frames=8,
                                    max_pixels=401408)
        flat = " ".join(args)
        assert frag in flat, strategy
        assert "showinfo" in flat, strategy       # 真实时间戳来源
        assert flat.count("-vf") == 1
    with TestClient(create_app()) as c:
        t = c.get("/api/videos/tools").json()
        assert set(t["strategy_info"]) == set(vf.FRAME_STRATEGIES)
        assert "GOP" in t["strategy_info"]["keyframes"]["principle"]
        assert "像素差异" in t["strategy_info"]["scene_change"]["principle"]
        assert "pts_time" in t["timestamp_source"]


def test_parse_showinfo_pts():
    stderr = ("[Parsed_showinfo_0 @ 0x55] n:0 pts:1000 pts_time:0.041708 pos:123 fmt:yuv420p\n"
              "[Parsed_showinfo_0 @ 0x55] n:1 pts:90000 pts_time:3.750000 pos:456 fmt:yuv420p\n")
    assert vf.parse_showinfo_pts(stderr) == [0.041708, 3.75]
    assert vf.parse_showinfo_pts("") == []


def _runner_with_stderr(stderr: str, out_dir: Path, n: int):
    def runner(args):
        pattern = next((a for a in args if "frame_%03d.jpg" in a), None)
        d = Path(pattern).parent
        for i in range(1, n + 1):
            (d / f"frame_{i:03d}.jpg").write_bytes(b"\xff\xd8\xff\xd9")
        return {"ok": True, "stdout": "", "stderr": stderr}
    return runner


def test_keyframes_use_real_pts_not_uniform_estimate(tmp_path):
    video = tmp_path / "v.mp4"
    video.write_bytes(b"fake")
    stderr = ("n:0 pts_time:0.000\n" "n:1 pts_time:4.200\n"
              "n:2 pts_time:11.750\n")
    r = vf.extract_frames(str(video), strategy="keyframes", fps=1.0, max_frames=8,
                          max_pixels=401408, probe={"ok": True, "width": 1280,
                                                    "height": 720, "duration": 20},
                          out_root=tmp_path / "frames",
                          runner=_runner_with_stderr(stderr, tmp_path, 3))
    assert r.ok and [f.ts for f in r.frames] == [0.0, 4.2, 11.75]
    assert r.params["ts_source"] == "showinfo_pts"
    assert not any("均匀估算" in w for w in (r.warnings or []))


def test_scene_change_no_frames_is_structured_error(tmp_path):
    video = tmp_path / "v.mp4"
    video.write_bytes(b"fake")
    r = vf.extract_frames(str(video), strategy="scene_change", fps=1.0,
                          max_frames=8, max_pixels=401408,
                          probe={"ok": True, "width": 1280, "height": 720, "duration": 5},
                          out_root=tmp_path / "frames",
                          runner=_runner_with_stderr("", tmp_path, 0))
    assert not r.ok and r.error_code == "NO_FRAMES_EXTRACTED"
    assert "固定 FPS" in (r.error_message or "")


def test_segment_offset_not_double_applied(tmp_path):
    video = tmp_path / "v.mp4"
    video.write_bytes(b"fake")
    # 某些 ffmpeg 版本 -ss 后保留绝对 pts
    stderr = "n:0 pts_time:30.000\nn:1 pts_time:34.200\n"
    r = vf.extract_frames(str(video), strategy="keyframes", fps=1.0,
                          max_frames=8, max_pixels=401408,
                          probe={"ok": True, "width": 1280, "height": 720, "duration": 60},
                          out_root=tmp_path / "frames",
                          start_s=30.0, end_s=60.0,
                          runner=_runner_with_stderr(stderr, tmp_path, 2))
    assert r.ok and [f.ts for f in r.frames] == [30.0, 34.2]
