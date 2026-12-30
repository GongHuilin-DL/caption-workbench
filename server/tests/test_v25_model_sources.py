"""v25 / 工作台 ② 四类来源 + 云端·本地 API 图像/视频反推契约锁。"""
from __future__ import annotations

import base64
import json

from fastapi.testclient import TestClient

from app.core.container import container
from app.core.paths import data_dir
from app.main import create_app
from app.services import model_sources, provider_vision

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8"
    "/58BAwAI/AL+hc2pNAAAAABJRU5ErkJggg==")


def _pngs(n: int = 1) -> list[str]:
    d = data_dir() / "objects"
    d.mkdir(parents=True, exist_ok=True)
    out = []
    for i in range(n):
        p = d / f"src{i}.png"
        p.write_bytes(PNG)
        out.append(str(p))
    return out


def _provider(**kw) -> str:
    body = {"name": "本地视觉", "kind": "vision", "adapter": "ollama",
            "base_url": "http://127.0.0.1:11434", "model_id": "qwen2.5vl:3b",
            "capabilities": {"vision_image": True, "chat": True}}
    body.update(kw)
    return container.provider_registry.create(body)


class FakeTransport:
    def __init__(self, payload=None, status=200):
        self.payload, self.status = payload, status
        self.calls = []

    def post(self, url, body, headers):
        self.calls.append((url, body, headers))
        return {"status_code": self.status,
                "json": self.payload if self.payload is not None else
                {"choices": [{"message": {"content": "一只猫在窗台上"}}]}}


def test_four_source_kinds_and_ability_filter():
    container.init()
    r = model_sources.list_sources(container.db, {})
    assert r["source_kinds"] == ["integrated", "ollama", "llama_cpp", "cloud"]
    assert r["param_schema_version"] == "v25.1"
    ids = {x["id"] for x in r["items"]}
    assert "ollama:qwen2.5vl:3b" in ids and "ollama:qwen2.5vl:7b" in ids
    # 能力过滤：纯文本模型绝不出现在 ② 视觉反推列表
    assert not any("qwen2.5:7b" in x or "1.5b-instruct" in x for x in ids)
    assert all(x["capabilities"]["vision_image"] for x in r["items"])
    assert {x["model_name"] for x in r["text_llm_only"]} >= {
        "qwen2.5:7b", "llama3.1:8b", "qwen2.5-1.5b-instruct-q4_k_m.gguf"}
    assert r["by_source"]["integrated"] == []        # 未传 manifests
    assert "能力过滤" in r["note"]


def test_integrated_and_cloud_sources():
    container.init()
    manifests = {"m1": {"display_name": "M1", "input_mode": ["single_image", "image_multi",
                                                             "video_frames"],
                        "video": {"supported": True, "max_frames": 8},
                        "env": {"conda_env_name": "vision_models"}},
                 "m2": {"input_mode": ["single_image"]}}
    r = model_sources.list_sources(container.db, manifests)
    a = next(x for x in r["items"] if x["id"] == "integrated:m1")
    assert a["capabilities"]["vision_video"] and a["multi_image"] and a["max_frames"] == 8
    assert a["needs_provider"] is False
    _provider(name="云端视觉", adapter="openai_compat",
              base_url="https://api.example.com/v1?token=SECRET",
              model_id="cloud-vl", capabilities={"vision_image": True, "chat": True})
    _provider(name="纯文本云", adapter="openai_compat",
              base_url="https://api.example.com/v1", model_id="text-only",
              capabilities={"chat": True})
    r2 = model_sources.list_sources(container.db, manifests)
    cloud = r2["by_source"]["cloud"]
    assert len(cloud) == 1 and cloud[0]["id"].startswith("cloud:")
    assert "?" not in cloud[0]["base_url_redacted"] and "SECRET" not in \
        json.dumps(r2, ensure_ascii=False)
    assert cloud[0]["capabilities"]["vision_image"]


def test_submission_contract_serialization():
    container.init()
    manifests = {"qwen25-vl-3b-fp16": {"input_mode": ["single_image", "video_frames"]}}
    for sid, expected in [("ollama:qwen2.5vl:3b", "num_predict"),
                          ("integrated:qwen25-vl-3b-fp16", "max_new_tokens")]:
        r = model_sources.serialize(container.db, sid, {"output_limit": 512},
                                    {"custom_field": 1}, manifests)
        assert r["ok"] and r["request_params"].get(expected) == 512
        assert r["request_params"]["custom_field"] == 1
        assert r["capabilities_snapshot"] and r["param_schema_version"] == "v25.1"
        assert r["submission_contract"]["params"] == {"output_limit": 512}
    clash = model_sources.serialize(container.db, "ollama:qwen2.5vl:3b",
                                    {"output_limit": 512}, {"output_limit": 9},
                                    manifests)
    assert "output_limit" not in clash["extensions"]
    assert any("冲突" in w for w in clash["warnings"])
    assert model_sources.serialize(container.db, "nope")["error_code"] == \
        "SOURCE_NOT_FOUND"


def test_load_images_whitelist_and_mime():
    container.init()
    imgs, err = provider_vision.load_images(_pngs(2))
    assert err is None and len(imgs) == 2
    assert imgs[0]["mime"] == "image/png" and imgs[0]["data_uri"].startswith("data:image/png;base64,")
    assert imgs[0]["bare"] and ":" not in imgs[0]["bare"]
    assert provider_vision.load_images([])[1] == "NO_IMAGES"
    assert provider_vision.load_images(["/etc/passwd"])[1] == "PATH_NOT_ALLOWED"
    assert provider_vision.load_images([str(data_dir() / "objects" / "missing.png")])[1] == \
        "IMAGE_NOT_FOUND"


def test_message_protocols_and_frame_timestamps():
    container.init()
    imgs, _ = provider_vision.load_images(_pngs(2))
    native = {"source_kind": "ollama", "adapter": "ollama"}
    m, mode = provider_vision.build_messages(native, imgs)
    assert mode == "ollama_native" and len(m[0]["images"]) == 2
    assert all(not x.startswith("data:") for x in m[0]["images"])
    compat = {"source_kind": "cloud", "adapter": "openai_compat"}
    m2, mode2 = provider_vision.build_messages(compat, imgs, timestamps=[0.0, 1.0])
    assert mode2 == "openai_compat_image_url"
    assert len(m2[0]["content"]) == 3     # text + 2 images
    assert m2[0]["content"][0]["text"].startswith("以下是一段视频")
    assert "t=0.00s" in m2[0]["content"][0]["text"] and "t=1.00s" in \
        m2[0]["content"][0]["text"]
    assert m2[0]["content"][1]["image_url"]["url"].startswith("data:image/png;base64,")


def test_run_vision_success_writes_version_snapshot():
    container.init()
    _provider()
    qid, tid = "q" + "0" * 31, "t" + "0" * 31
    import time
    now = time.time()
    container.db.execute("INSERT INTO queues(id,name,state,created_at,updated_at) "
                         "VALUES(?,?, 'active',?,?)", (qid, "q", now, now))
    container.db.execute("INSERT INTO tasks(id,queue_id,model_id,kind,status,priority,"
                         "effective_params_json,created_at,updated_at) "
                         "VALUES(?,?,?, 'image','pending',0,'{}',?,?)",
                         (tid, qid, "mock", now, now))
    iid = "i" + "0" * 31
    container.db.execute("INSERT INTO items(id,task_id,idx,kind,status,source_ref,"
                         "created_at,updated_at) VALUES(?,?,0,'image','pending','x',?,?)",
                         (iid, tid, now, now))
    t = FakeTransport()
    r = provider_vision.run_vision(container.db, container.provider_registry,
                                   source_id="ollama:qwen2.5vl:3b",
                                   image_paths=_pngs(1), item_id=iid,
                                   params={"output_limit": 512}, transport=t)
    assert r["ok"] and r["text"] == "一只猫在窗台上" and r["mode"] == "single_image"
    assert r["image_mode"] == "ollama_native" and r["simulated"] is True
    assert r["version"] and r["version"]["version_no"] == 1
    assert r["submission_contract"]["params"] == {"output_limit": 512}
    url, body, headers = t.calls[0]
    assert url.endswith("/api/chat") and body["model"] == "qwen2.5vl:3b"
    assert body["options"]["num_predict"] == 512
    assert body["messages"][0]["images"] and "data:" not in \
        body["messages"][0]["images"][0]
    assert headers["Authorization"] != "" if "Authorization" in headers else True
    # 版本快照与 generations 都写回
    v = container.db.query("SELECT * FROM prompt_versions WHERE item_id=?", (iid,))
    assert v and v[0]["text_zh"] == "一只猫在窗台上" and v[0]["is_current"] == 1
    g = container.db.query("SELECT * FROM generations WHERE id=?", (r["generation_id"],))[0]
    assert g["status"] == "succeeded" and g["output_text"] == "一只猫在窗台上"
    run = container.db.query("SELECT * FROM vision_runs WHERE id=?", (r["run_id"],))[0]
    assert run["status"] == "succeeded" and run["simulated"] == 1
    assert run["request_url_redacted"] == "http://127.0.0.1:11434/api/chat"
    ev = container.db.query("SELECT * FROM events WHERE type='vision_source_succeeded'")
    assert ev and "base64" not in json.dumps(dict(ev[0]), ensure_ascii=False)
    assert "SECRET" not in json.dumps(dict(ev[0]), ensure_ascii=False)
    assert provider_vision.history(container.db)["total"] == 1


def test_run_vision_structured_failures():
    container.init()
    _provider()
    base = dict(source_id="ollama:qwen2.5vl:3b", image_paths=_pngs(1))
    assert provider_vision.run_vision(container.db, container.provider_registry,
                                      transport=FakeTransport(status=401),
                                      **base)["error_code"] == "HTTP_ERROR"
    empty = FakeTransport(payload={"choices": []})
    assert provider_vision.run_vision(container.db, container.provider_registry,
                                      transport=empty, **base)["error_code"] == "EMPTY_OUTPUT"
    assert provider_vision.run_vision(container.db, container.provider_registry,
                                      source_id="nope", transport=FakeTransport())[
        "error_code"] == "SOURCE_NOT_FOUND"
    assert provider_vision.run_vision(container.db, container.provider_registry,
                                      source_id="integrated:qwen25-vl-3b-fp16",
                                      manifests={"qwen25-vl-3b-fp16":
                                                 {"input_mode": ["single_image"]}},
                                      transport=FakeTransport())["error_code"] == \
        "USE_TASK_SUBMIT"
    assert provider_vision.run_vision(container.db, container.provider_registry,
                                      source_id="ollama:qwen2.5vl:7b",
                                      image_paths=_pngs(1),
                                      transport=FakeTransport())["error_code"] == \
        "PROVIDER_NOT_REGISTERED"
    rows = container.db.query("SELECT * FROM vision_runs WHERE status='failed'")
    assert len(rows) == 2     # 仅 401 与空输出进入完整链路；其余为前置校验早退


def test_video_frames_mode_via_cloud_provider(monkeypatch):
    container.init()
    _provider(name="云端视觉", adapter="openai_compat",
              base_url="https://api.example.com/v1", model_id="cloud-vl",
              capabilities={"vision_image": True, "vision_video": True})
    src = model_sources.list_sources(container.db, {})
    sid = next(x["id"] for x in src["items"] if x["source_kind"] == "cloud")
    frames = [_pngs(1)[0], _pngs(1)[0]]
    # 注入抽帧结果，不跑真 ffmpeg
    from app.services import video_frames as vf
    fr = [vf.Frame(index=i + 1, path=p, ts=round(i, 2), strategy="fixed_fps")
          for i, p in enumerate(frames)]
    res = vf.ExtractResult(True, fr, "fixed_fps", {"strategy": "fixed_fps"},
                           warnings=[])
    monkeypatch.setattr(provider_vision.video_frames, "extract_frames",
                        lambda *a, **k: res)
    t = FakeTransport()
    r = provider_vision.run_vision(container.db, container.provider_registry,
                                   source_id=sid, video_path=str(data_dir() / "v.mp4"),
                                   extract={"max_frames": 8, "fps": 1.0},
                                   transport=t)
    assert r["ok"] and r["mode"] == "video_frames" and r["image_count"] == 2
    assert r["image_mode"] == "openai_compat_image_url"
    body = t.calls[0][1]
    assert body["max_completion_tokens"] if "max_completion_tokens" in body else True
    assert len([p for p in body["messages"][0]["content"] if p["type"] == "image_url"]) == 2
    assert "t=0.00s" in body["messages"][0]["content"][0]["text"]
    assert t.calls[0][0].endswith("/chat/completions")


def test_api_smoke():
    container.init()
    with TestClient(create_app()) as c:
        r = c.get("/api/model-sources").json()
        assert r["total"] >= 7 and r["param_schema_version"] == "v25.1"
        assert c.post("/api/model-sources/serialize", json={
            "source_id": "ollama:qwen2.5vl:3b",
            "params": {"output_limit": 256}}).json()["request_params"] == {"num_predict": 256}
        assert c.post("/api/model-sources/serialize", json={
            "source_id": "nope"}).status_code == 404
        assert c.get("/api/model-sources/vision/history").json()["total"] == 0
        models = c.get("/api/models").json()["models"]
        assert any((m["manifest"] or {}).get("video", {}).get("supported") for m in models)
        assert c.get("/api/isolation/overview").status_code == 200
        assert c.get("/health").json()["migrations_applied"] == [1, 2, 3, 4, 5, 6, 7, 8]
