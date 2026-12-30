"""v27 契约锁：当前运行环境检测、来源解释、分段归并、视频模型扩容资产。"""
from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

from fastapi.testclient import TestClient

from app.core.container import container
from app.core.paths import data_dir
from app.main import create_app
from app.services import local_installs as li
from app.services import model_sources, provider_vision, runtime_context, service_sync, video_merge
from app.services import video_frames as vf

ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / "web"


# ---------- 需求：重新检测只探当前运行环境 PATH ----------

def test_runtime_context_reports_current_os():
    r = runtime_context.runtime()
    assert r["os"] in ("linux", "windows", "darwin")
    assert r["host_context"] == "current_runtime"
    assert "PATH" in r["path_hint"] and r["boundary"]
    assert isinstance(r["path_dirs"], list)


def test_service_sync_makes_installs_visible_in_upper_card():
    container.init()
    installs = {"items": [
        {"kind": "ollama", "binary_path": "/usr/local/bin/ollama", "version": "0.5.0",
         "running": False, "endpoint": "http://127.0.0.1:11434"},
        {"kind": "llama_cpp", "binary_path": "/usr/local/bin/llama-server",
         "version": "b5000", "running": False, "endpoint": "http://127.0.0.1:8080"},
    ]}
    r = service_sync.sync_from_installs(container.db, installs)
    assert r["count"] == 2
    rows = {x["kind"]: x for x in container.local_services.list()}
    assert set(rows) == {"ollama", "llama_cpp"}
    assert all(x["health"] == "installed" for x in rows.values())
    assert rows["ollama"]["endpoint"] == "http://127.0.0.1:11434"
    # 已 ok 的行不被「installed」降级
    container.db.execute("UPDATE local_services SET health='ok' WHERE id='local-ollama'")
    service_sync.sync_from_installs(container.db, installs)
    assert next(x for x in container.local_services.list()
                if x["kind"] == "ollama")["health"] == "ok"


def test_probe_detects_installed_runtime_even_without_http_endpoint(monkeypatch):
    """v26 用户报的「装了却显示未检测到本地服务」回归。"""
    binary = Path(data_dir()) / "bin" / "ollama"
    binary.parent.mkdir(parents=True, exist_ok=True)
    binary.write_text("#!/bin/sh\n", encoding="utf-8")
    binary.chmod(0o755)
    monkeypatch.setattr(li, "_find_binary", lambda kind, extra=None: binary)
    monkeypatch.setattr(li, "_version", lambda *a, **kw: "0.5.0")
    monkeypatch.setattr(li, "_port_open", lambda *a, **kw: False)
    with TestClient(create_app()) as c:
        monkeypatch.setattr(container.local_services, "detect",
                            lambda: {"detected": [], "degraded": [
                                {"kind": "ollama", "reason": "未探测到服务（标 degraded）"}]})
        body = c.get("/api/services").json()
        assert body["runtime"]["os"] == runtime_context.runtime()["os"]
        assert len(body["services"]) == 2            # 上卡片不再 n-empty
        assert body["sync"]["count"] == 2
        assert len(body["installs"]["items"]) == 2
        assert body["detected"]["degraded"]
        p = c.post("/api/services/probe").json()
        assert len(p["services"]) == 2 and p["sync"]["count"] == 2
        assert p["runtime"]["boundary"]
        assert all("PATH" not in x["note"] or "当前运行环境" in x["note"]
                   for x in p["installs"]["items"])


# ---------- ② 来源计数解释与多图能力真实性 ----------

def test_explain_matches_by_source_counts():
    container.init()
    src = model_sources.list_sources(container.db, {})
    ex = model_sources.explain(container.db, {})
    assert ex["total"] == src["total"]
    assert ex["counts"] == {k: len(v) for k, v in src["by_source"].items()}
    assert set(ex["derivation"]) == set(model_sources.SOURCE_KINDS)
    assert {x["id"] for x in ex["items"]} == {x["id"] for x in src["items"]}
    assert "不触网" in ex["note"]


def test_cloud_single_image_provider_is_not_multi_image():
    container.init()
    p = container.provider_registry.create({
        "name": "单图云", "kind": "vision", "adapter": "openai_compat",
        "base_url": "https://api.example.com/v1", "model_id": "vision-1",
        "capabilities": {"vision_image": True}})
    src = model_sources.resolve(container.db, f"cloud:{p}")
    assert src["multi_image"] is False and src["max_frames"] == 1
    assert src["capabilities"]["input_mode"] == ["single_image"]
    # 多图/视频抽帧必须被明确拒绝，不能静默送一摞图
    img = Path(data_dir()) / "objects" / "explain.png"
    img.parent.mkdir(parents=True, exist_ok=True)
    img.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\0" * 24)
    out = provider_vision.run_vision(container.db, container.provider_registry,
                                     source_id=f"cloud:{p}",
                                     image_paths=[str(img), str(img)], transport=None)
    assert out["error_code"] == "MULTI_IMAGE_UNSUPPORTED"


def test_video_model_options_explains_excluded_models():
    container.init()
    with TestClient(create_app()) as c:
        r = c.get("/api/videos/model-options").json()
        assert r["supported_count"] == 2 and r["excluded_count"] == 3
        assert {x["model_id"] for x in r["supported"]} == {
            "qwen25-vl-3b-fp16", "qwen25-vl-3b-awq"}
        assert all(x["reason"] for x in r["excluded"])
        assert "video_frames" in r["note"]


# ---------- 分段局部描述 → 文本 LLM 归并 ----------

def test_build_ffmpeg_args_supports_segment_window():
    a = vf.build_ffmpeg_args("v.mp4", Path(data_dir()) / "frames" / "x",
                             strategy="fixed_fps", fps=1.0, max_frames=8,
                             max_pixels=401408, start_s=30.0, end_s=60.0)
    assert "-ss" in a and "30.000" in a and "-t" in a and "30.000" in a


def _fake_extract(monkeypatch):
    import app.api.videos as videos_api
    monkeypatch.setattr(videos_api.ffmpeg_probe, "probe_video",
                        lambda f: {"ok": True, "duration": 60.0, "fps": 25,
                                   "width": 1280, "height": 720, "codec": "h264"})
    def fake_extract(video, **kw):
        return vf.ExtractResult(True, [vf.Frame(1, str(video), kw.get("start_s") or 0,
                                                kw.get("strategy", "fixed_fps"))],
                                kw.get("strategy", "fixed_fps"), {})
    monkeypatch.setattr(videos_api.vf, "extract_frames", fake_extract)


def test_segmented_video_task_creates_one_item_per_segment(monkeypatch):
    _fake_extract(monkeypatch)
    with TestClient(create_app()) as c:
        q = c.post("/api/queues", json={"name": "seg-q"}).json()
        qid = q["id"] if isinstance(q, dict) and "id" in q else q["queue"]["id"]
        v = data_dir() / "objects" / "clip.mp4"
        v.parent.mkdir(parents=True, exist_ok=True)
        v.write_bytes(b"fake")
        r = c.post("/api/videos/tasks", json={
            "queue_id": qid, "model_id": "qwen25-vl-3b-fp16",
            "video_path": str(v), "segmented": True, "segment_seconds": 30,
            "extract": {"strategy": "fixed_fps"}})
        d = r.json()
        assert r.status_code == 200 and d["extract_ok"] and d["segmented"]
        assert d["segment_count"] == 2
        rows = container.db.query("SELECT * FROM items WHERE task_id=? ORDER BY idx",
                                  (d["task_id"],))
        assert len(rows) == 2
        meta = json.loads(container.db.query(
            "SELECT video_extract_json FROM tasks WHERE id=?", (d["task_id"],))[0][0])
        assert meta["segmented"] and meta["segment_count"] == 2


def test_segments_from_task_uses_real_version_text():
    container.init()
    now = time.time()
    tid, iid = "t-seg", "i-seg"
    container.db.execute("INSERT INTO queues(id,name,state,created_at,updated_at) "
                         "VALUES('q','seg','active',?,?)", (now, now))
    container.db.execute(
        "INSERT INTO tasks(id,queue_id,model_id,kind,status,priority,"
        "effective_params_json,video_extract_json,created_at,updated_at) "
        "VALUES(?,?,?, 'video','completed',0,'{}',?,?,?)",
        (tid, "q", "m", json.dumps({"segmented": True, "segment_count": 1,
                                    "primary_item_id": iid}), now, now))
    container.db.execute(
        "INSERT INTO items(id,task_id,idx,kind,status,source_ref,video_extract_json,"
        "created_at,updated_at) VALUES(?,?,0,'video','succeeded','v',?,?,?)",
        (iid, tid, json.dumps({"segment_no": 0, "start_s": 0, "end_s": 30,
                               "frames": [{"path": "f.jpg"}]}), now, now))
    container.db.execute(
        "INSERT INTO prompt_versions(id,item_id,version_no,origin,text_zh,is_current,created_at) "
        "VALUES('pv',?,1,'inference','一段局部描述',1,?)", (iid, now))
    r = video_merge.segments_from_task(container.db, tid)
    assert r["ok"] and r["segmented"] and r["segment_count"] == 1
    assert r["segments"][0]["local_text"] == "一段局部描述"
    assert r["primary_item_id"] == iid
    assert video_merge.segments_from_task(container.db, "nope")["error_code"] == "TASK_NOT_FOUND"


def test_merge_from_task_api_concat_fallback_when_no_llm(monkeypatch):
    """无文本 LLM 时降级拼接，不伪装成模型归并，且回传分段来源。"""
    _fake_extract(monkeypatch)
    with TestClient(create_app()) as c:
        q = c.post("/api/queues", json={"name": "m-q"}).json()
        qid = q["id"] if isinstance(q, dict) and "id" in q else q["queue"]["id"]
        v = data_dir() / "objects" / "clip2.mp4"
        v.parent.mkdir(parents=True, exist_ok=True)
        v.write_bytes(b"fake")
        d = c.post("/api/videos/tasks", json={
            "queue_id": qid, "model_id": "qwen25-vl-3b-fp16",
            "video_path": str(v), "segmented": True, "segment_seconds": 30}).json()
        tid = d["task_id"]
        now = time.time()
        for it in container.db.query("SELECT * FROM items WHERE task_id=?", (tid,)):
            container.db.execute(
                "INSERT INTO prompt_versions(id,item_id,version_no,origin,text_zh,is_current,created_at) "
                "VALUES(?,?,1,'inference',?,1,?)",
                ("pv-" + it["id"], it["id"], f"第{it['idx']}段描述", now))
        r = c.post("/api/videos/merge-from-task", json={"task_id": tid}).json()
        assert r["ok"] and r["mode"] == "concat_fallback" and r["degraded"]
        assert r["error_code"] == "NO_LLM_PROVIDER"
        assert len(r["segments"]) == 2 and "第0段描述" in r["text"]
        assert c.get(f"/api/videos/task-segments/{tid}").json()["segment_count"] == 2


def test_scheduler_has_auto_merge_hook():
    src = (ROOT / "server/app/scheduler/scheduler.py").read_text(encoding="utf-8")
    assert "_auto_merge_video" in src and "video_segments_auto_merged" in src
    assert "self._auto_merge_video(task_id, status)" in src


# ---------- 视频模型扩容资产 ----------

def test_video_deployment_assets_and_candidates_isolated():
    doc = ROOT / "docs/video-model-deployment.md"
    assert doc.exists() and "Ollama" in doc.read_text(encoding="utf-8")
    assert "llama.cpp" in doc.read_text(encoding="utf-8")
    for f in ("scripts/create_video_env.sh", "scripts/enable_video_model.sh"):
        assert (ROOT / f).exists()
        assert subprocess.run(["bash", "-n", str(ROOT / f)]).returncode == 0
    script = ROOT / "scripts/download_video_models.py"
    assert subprocess.run([sys.executable, "-m", "py_compile", str(script)]).returncode == 0
    listing = subprocess.run([sys.executable, str(script), "--list"],
                             capture_output=True, text=True)
    assert listing.returncode == 0
    ids = {x["id"] for x in json.loads(listing.stdout)["catalog"]}
    assert {"minicpm-v-2-6-int4", "skycaptioner-v1-gguf", "qwen3-vl-4b-gguf"} <= ids
    dry = subprocess.run([sys.executable, str(script), "--model", "minicpm-v-2-6-int4",
                          "--dry-run"], capture_output=True, text=True)
    assert dry.returncode == 0 and "https://hf-mirror.com" in dry.stdout
    # 候选不在 registry 扫描路径：5 份在用 manifest 不受影响
    from app.models.manifest import ModelRegistry
    reg = ModelRegistry()
    assert set(reg.scan()) == {"florence-2-large", "joycaption-alpha-two-nf4",
                               "qwen25-vl-3b-awq", "qwen25-vl-3b-fp16",
                               "wd14-vit-tagger-v3"}
    assert (ROOT / "models/video_candidates/minicpm-v-2-6-int4/worker.py").exists()


# ---------- 前端契约 ----------

def test_services_view_current_runtime_and_workbench_explain():
    sv = (WEB / "src/views/ServicesView.vue").read_text(encoding="utf-8")
    for key in ("runtimeLabel", "runtimePathHint", "applyServiceSnapshot",
                "当前运行环境", "n-empty"):
        assert key in sv, key
    wb = (WEB / "src/views/WorkbenchView.vue").read_text(encoding="utf-8")
    assert "showSourceExplain" in wb and "sourceExplain?.derivation" in wb
    vp = (WEB / "src/components/VideoTaskPanel.vue").read_text(encoding="utf-8")
    for key in ("NCheckbox", "getVideoModelOptions", "mergeFromTask", "getTaskSegments",
                "segmented", "mergeProviderId", "showModelWhy"):
        assert key in vp, key
