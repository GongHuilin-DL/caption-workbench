"""v31 契约锁：视频反推走本地 Ollama / llama.cpp / 云端 AI API 的完整链路。

排查结论（v30 不完美支持）：
- 服务端解释器缺 httpx 时，Provider.chat 返回 DEPENDENCY_MISSING，云/本地 API 全断；
- /api/services/probe 不枚举模型，model_capabilities 永远是启动播种的 5 条；
- 能力按名字猜（vl/vlm），违反「vision + Projector 才算挂载视觉」的真机口径；
- 云端 Provider 无能力编辑入口，单图后端可能被塞一摞帧；
- 帧时间戳只有聚合串，TimeLens 类模型需要逐帧编号；
- API 路线没有「分段反推 → 文本 LLM 归并」。
"""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

from fastapi.testclient import TestClient

from app.core import http_client
from app.core.container import container
from app.main import create_app
from app.providers.adapters.openai_compat import make_adapter
from app.providers.capabilities import ProviderSpec
from app.services import model_capability as mc
from app.services import model_sources, provider_vision, service_catalog
from app.services import video_frames as vf


class FakeTransport:
    """模拟 /api/tags、/api/show、/props 与 chat 端点，不触网。"""

    def __init__(self):
        self.show = {
            "qwen3-vl:4b": {"capabilities": ["vision", "completion", "tools"],
                            "projector_info": {"general.architecture": "clip"},
                            "model_info": {}},
            "timelens-vl:latest": {"capabilities": ["vision", "completion"],
                                   "details": {"families": ["clip"]},
                                   "model_info": {}},
            "smolvlm2-2.2b:latest": {"capabilities": ["completion"], "model_info": {}},
            "qwen2.5:7b": {"capabilities": ["completion", "tools"], "model_info": {}},
        }
        self.posts = []

    def get(self, url, headers=None, timeout=3):
        if url.endswith("/api/version"):
            return {"status_code": 200, "json": {"version": "0.5.7"}, "text": ""}
        if url.endswith("/api/tags"):
            return {"status_code": 200,
                    "json": {"models": [{"name": n, "size": 3_000_000_000}
                                        for n in self.show]},
                    "text": ""}
        if url.endswith("/props"):
            return {"status_code": 200, "json": {"mmproj": "mmproj-Q8_0.gguf"}, "text": ""}
        if url.endswith("/v1/models"):
            return {"status_code": 200,
                    "json": {"data": [{"id": "qwen3-vl-4b.gguf"}]}, "text": ""}
        return {"status_code": 404, "json": {}, "text": ""}

    def post(self, url, body, headers=None, timeout=10):
        self.posts.append((url, body))
        if url.endswith("/api/show"):
            return {"status_code": 200, "json": self.show.get(body.get("name"), {}), "text": ""}
        return {"status_code": 200, "json": {"choices": [{"message": {"content": "分段描述"}}]}, "text": ""}


def _local_service(kind="ollama", endpoint="http://127.0.0.1:11434"):
    import time
    sid = f"local-{kind}"
    container.db.execute(
        "INSERT OR REPLACE INTO local_services(id,kind,endpoint,probe_url,version,"
        "capabilities_json,manage_mode,detected_at,last_probe_at,health,note) "
        "VALUES(?,?,?,?,?,'{}','managed',?,?,'ok','')",
        (sid, kind, endpoint, endpoint + "/api/version", "0.5.7", time.time(), time.time()))
    return sid


# ---------- 1. 零可选依赖的出网 ----------

def test_http_client_works_without_httpx(monkeypatch):
    """真机两个 conda 环境实测都没有 httpx；必须靠标准库 urllib 兜底。"""
    real_import = __builtins__["__import__"] if hasattr(__builtins__, "__import__") else __import__

    def blocked(name, *a, **k):
        if name == "httpx":
            raise ImportError("simulated missing httpx")
        return real_import(name, *a, **k)

    monkeypatch.setattr("builtins.__import__", blocked)
    payload = {"choices": [{"message": {"content": "ok"}}]}
    holder = {}

    class H(BaseHTTPRequestHandler):
        def do_POST(self):
            n = int(self.headers.get("Content-Length", 0))
            holder["body"] = json.loads(self.rfile.read(n) or b"{}")
            out = json.dumps(payload).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(out)))
            self.end_headers()
            self.wfile.write(out)

        def log_message(self, *a):
            pass

    srv = HTTPServer(("127.0.0.1", 0), H)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        url = f"http://127.0.0.1:{srv.server_port}/api/chat"
        r = http_client.post_json(url, {"model": "x"}, timeout=5)
        assert r["ok"] and r["transport"] == "urllib"
        assert r["json"] == payload and holder["body"]["model"] == "x"
        spec = ProviderSpec("p", "本地", "vision", "ollama",
                            f"http://127.0.0.1:{srv.server_port}", "ollama-vl",
                            {"vision_image": True})
        a = make_adapter(spec)
        res = a.chat([{"role": "user", "content": "hi", "images": ["AAAA"]}],
                     {"output_limit": 32})
        assert res.ok and res.data["response"] == payload
        assert res.data.get("transport") == "urllib"
        assert res.error_code is None or res.error_code == ""
    finally:
        srv.shutdown()
        t.join(timeout=3)


def test_adapters_no_optional_dependency_missing_path():
    import inspect

    from app.providers.adapters import openai_compat
    src = inspect.getsource(openai_compat)
    assert "DEPENDENCY_MISSING" not in src
    assert "import httpx" not in src


def test_connectivity_uses_stdlib_fallback():
    import inspect

    from app.providers import probe
    assert "httpx 未安装" not in inspect.getsource(probe.connectivity_test)


# ---------- 2. 能力判定：vision + Projector ----------

def test_capability_probe_requires_vision_and_projector():
    good = mc.capabilities_from_probe("ollama", {
        "capabilities": ["vision", "completion", "tools"],
        "projector_info": {"general.architecture": "clip"}})
    assert good["vision_image"] and good["vision_verified"]
    assert good["projector"] == "clip" and not good["needs_verification"]
    clip_family = mc.capabilities_from_probe("ollama", {
        "capabilities": ["vision"], "details": {"families": ["clip"]}})
    assert clip_family["vision_verified"]
    declared_only = mc.capabilities_from_probe("ollama", {
        "capabilities": ["vision"], "model_info": {}})
    assert declared_only["vision_image"] and declared_only["needs_verification"]
    assert not declared_only["vision_verified"]
    text = mc.capabilities_from_probe("ollama", {"capabilities": ["completion", "tools"]})
    assert text["pure_text"] and not text["vision_image"]
    props = mc.capabilities_from_probe("llama_cpp", {"mmproj": "mmproj-Q8_0.gguf"})
    assert props["vision_image"] and props["vision_verified"]


def test_no_name_guessing_for_visual_capability():
    """smolvlm2 / InternVL3 只有 completion 时不能被当成视觉可用。"""
    container.init()
    r = mc.probe_model(container.db, model_name="richardyoung/smolvlm2-2.2b-instruct:latest",
                       service_kind="ollama",
                       payload={"capabilities": ["completion"], "model_info": {}})
    assert r["pure_text"] and not r["vision_image"]
    assert r["probe_source"] == "/api/show"
    row = container.db.query(
        "SELECT * FROM model_capabilities WHERE model_name=?",
        ("richardyoung/smolvlm2-2.2b-instruct:latest",))[0]
    assert row["vision_image"] == 0


# ---------- 3. 真机模型目录刷新与 ② 联动 ----------

def test_catalog_refresh_updates_sources_and_explain():
    container.init()
    _local_service()
    tr = FakeTransport()
    out = service_catalog.refresh(container.db, container.settings, transport=tr)
    assert out["probed"] == 4
    assert any(p[0].endswith("/api/show") for p in tr.posts)  # POST 而非 GET
    names = {x["model_name"] for x in out["catalog"]["items"]}
    assert "qwen3-vl:4b" in names and "smolvlm2-2.2b:latest" in names
    verified = set(out["catalog"]["vision_verified"])
    assert "qwen3-vl:4b" in verified and "timelens-vl:latest" in verified
    assert "smolvlm2-2.2b:latest" not in verified
    assert "vendor + Projector" not in json.dumps(out, ensure_ascii=False)
    snap = service_catalog.summary(container.db)
    assert "Projector" in snap["criterion"] and snap["total"] >= 4
    src = model_sources.list_sources(container.db, {})
    ids = {x["id"] for x in src["items"]}
    assert "ollama:qwen3-vl:4b" in ids
    assert "ollama:smolvlm2-2.2b:latest" not in ids       # 纯文本硬过滤
    assert "ollama:qwen2.5:7b" not in ids
    ex = model_sources.explain(container.db, {})
    assert ex["counts"] == {k: len(v) for k, v in src["by_source"].items()}
    assert ex["counts"]["ollama"] == len(src["by_source"]["ollama"])
    q = next(x for x in src["items"] if x["id"] == "ollama:qwen3-vl:4b")
    assert q["capabilities"]["vision_verified"] and q["capabilities"]["projector"] == "clip"


def test_catalog_api_smoke():
    container.init()
    with TestClient(create_app()) as c:
        assert c.get("/api/services/catalog").status_code == 200
        assert "criterion" in c.get("/api/services/catalog").json()
        r = c.post("/api/services/catalog/refresh")
        assert r.status_code == 200 and "catalog" in r.json()


# ---------- 4. 逐帧时间戳与分段 API 归并 ----------

def test_frame_markers_are_per_frame():
    marks = provider_vision.frame_markers([0.0, 0.5, 1.25], 3)
    assert "[帧1 t=0.00s]" in marks and "[帧2 t=0.50s]" in marks
    assert "[帧3 t=1.25s]" in marks and "第 i 张图" in marks
    imgs = [{"bare": "AA", "data_uri": "data:image/jpeg;base64,AA"}]
    native = {"source_kind": "ollama", "adapter": "ollama"}
    m, mode = provider_vision.build_messages(native, imgs, timestamps=[2.5])
    assert mode == "ollama_native" and "[帧1 t=2.50s]" in m[0]["content"]
    compat = {"source_kind": "cloud", "adapter": "openai_compat"}
    m2, _ = provider_vision.build_messages(compat, imgs, timestamps=[2.5],
                                            interleave_timestamps=True)
    assert any(p.get("type") == "text" and "[帧1 t=2.50s]" in p.get("text", "")
               for p in m2[0]["content"])


def test_segmented_api_route_merges_without_item(monkeypatch):
    """长视频 API 路线：分段抽帧 → 分段反推 → 文本 LLM 归并（无条目不伪造快照）。"""
    container.init()
    # 注册一个云视觉 Provider（声明多图）
    container.provider_registry.create({
        "name": "云端视觉", "kind": "vision", "adapter": "openai_compat",
        "base_url": "https://api.example.com/v1", "model_id": "cloud-vl",
        "capabilities": {"vision_image": True, "multi_image": True, "chat": True}})
    sid = next(x["id"] for x in
               model_sources.list_sources(container.db, {})["items"]
               if x["source_kind"] == "cloud")
    monkeypatch.setattr("app.services.ffmpeg_probe.probe_video",
                        lambda *a, **k: {"ok": True, "duration": 60.0, "fps": 25,
                                         "width": 1280, "height": 720, "codec": "h264"})
    import tempfile
    from pathlib import Path
    v = Path(tempfile.gettempdir()) / "cw-v31-seg.mp4"
    v.write_bytes(b"fake")
    # 让白名单包含临时目录
    monkeypatch.setattr("app.services.provider_vision._roots",
                        lambda settings=None: [v.parent])
    fr = [vf.Frame(index=1, path=str(v), ts=0.0, strategy="fixed_fps")]
    monkeypatch.setattr("app.services.provider_vision.video_frames.extract_frames",
                        lambda *a, **k: vf.ExtractResult(
                            True, fr, "fixed_fps", {"strategy": "fixed_fps"}, warnings=[]))
    # 图片加载走真实白名单；直接注入 load_images 返回最小图像
    monkeypatch.setattr("app.services.provider_vision.load_images",
                        lambda paths, settings=None: ([
                            {"bare": "AA", "data_uri": "data:image/png;base64,AA",
                             "mime": "image/png", "name": "f.jpg", "size": 1}], None))
    tr = FakeTransport()
    r = provider_vision.run_segmented_vision(
        container.db, container.provider_registry, source_id=sid,
        video_path=str(v), segment_seconds=30.0, transport=tr,
        settings={"paths.allowed_source_dirs": [str(v.parent)]})
    assert r["ok"] and r["mode"] == "api_segmented_frames"
    assert len(r["segments"]) == 2 and "分段描述" in r["text"]
    assert "[0 0.0s-30.0s]" in r["text"]     # 降级拼接保留分段标记
    assert r["degraded"] is True         # 无文本 LLM → 拼接降级，明确标注
    assert r["version_id"] is None       # 无条目不写版本快照
    assert r["simulated"] is True


def test_run_vision_video_path_whitelist_and_frame_cap():
    container.init()
    container.provider_registry.create({
        "name": "云单图", "kind": "vision", "adapter": "openai_compat",
        "base_url": "https://api.example.com/v1", "model_id": "cloud-one",
        "capabilities": {"vision_image": True}})
    sid = next(x["id"] for x in
               model_sources.list_sources(container.db, {})["items"]
               if x["source_kind"] == "cloud")
    r = provider_vision.run_vision(container.db, container.provider_registry,
                                   source_id=sid, video_path="/etc/shadow")
    assert r["error_code"] == "PATH_NOT_ALLOWED"


def test_frontend_contract_for_v31():
    import re
    from pathlib import Path
    root = Path(__file__).resolve().parents[2]
    web = root / "web" / "src"
    client = (web / "api/client.ts").read_text(encoding="utf-8")
    for key in ("getServiceCatalog", "refreshServiceCatalog", "runSegmentedVisionSource"):
        assert key in client, key
    sv = (web / "views/ServicesView.vue").read_text(encoding="utf-8")
    assert "模型能力目录" in sv and "refreshCatalogOnly" in sv
    pv = (web / "views/ProvidersView.vue").read_text(encoding="utf-8")
    assert "editCaps" in pv and "capabilities.multi_image" in pv
    vp = (web / "components/VideoTaskPanel.vue").read_text(encoding="utf-8")
    assert "分段 API 反推 + 归并" in vp and "runSegmentedVisionSource" in vp
    # 所有前端调用路径都有后端路由
    used = set(re.findall(r"['\"](/api/[A-Za-z0-9_/{}$.:-]*)['\"]", client))
    routes = set()
    for f in (root / "server/app/api").glob("*.py"):
        for m in re.finditer(r"@router\.(?:get|post|put|delete|patch)\(\s*[\"']([^\"']+)",
                             f.read_text(encoding="utf-8")):
            routes.add(m.group(1).split("{")[0].rstrip("/"))
    def norm(p: str) -> str:
        return re.sub(r"\$\{[^}]*\}", "{x}", p.split("?")[0]).rstrip("/")
    missing = [u for u in sorted(used)
               if not any(norm(u) == r or norm(u).startswith(r + "/") or r.startswith(norm(u) + "/")
                          for r in routes)]
    assert not missing, missing
