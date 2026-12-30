"""v24 / I5（WP14 本地部署接入）契约锁。"""
from __future__ import annotations

from fastapi.testclient import TestClient

from app.core.container import container
from app.main import create_app
from app.services import model_capability as mc


def test_known_assets_seeded_and_are_declared():
    container.init()
    rows = [dict(r) for r in container.db.query("SELECT * FROM model_capabilities")]
    assert len(rows) == len(mc.KNOWN_MODELS) == 5
    assert all(r["probe_source"] == "declared" for r in rows)
    names = {r["model_name"] for r in rows}
    assert "qwen2.5vl:3b" in names and "qwen2.5-1.5b-instruct-q4_k_m.gguf" in names
    assert mc.seed_capabilities(container.db) == 0        # 幂等


def test_pure_text_models_never_enter_vision_list():
    container.init()
    f = mc.filtered_lists(container.db)
    vision = {x["model_name"] for x in f["vision"]}
    text = {x["model_name"] for x in f["text"]}
    excluded = {x["model_name"] for x in f["excluded_from_vision"]}
    assert vision == {"qwen2.5vl:3b", "qwen2.5vl:7b"}
    assert text == {"qwen2.5:7b", "llama3.1:8b",
                    "qwen2.5-1.5b-instruct-q4_k_m.gguf"}
    assert excluded == text
    assert f["video"] == []          # Ollama 视觉不提供原生视频输入
    assert f["integrated_3b"]["runtime"] == "integrated"
    assert all("纯文本" in x["reason"] for x in f["excluded_from_vision"])
    assert all(x["multi_image"] for x in f["vision"])


def test_probe_from_api_show_and_props():
    show = mc.capabilities_from_probe("ollama", {"capabilities": ["vision", "completion"],
                                                 "model_info": {}})
    assert show["vision_image"] and not show["vision_video"] and not show["degraded"]
    assert show["probe_source"] == "/api/show" and show["multi_image"]
    props = mc.capabilities_from_probe("llama_cpp", {"default_generation_settings": {}})
    assert props["pure_text"] and props["probe_source"] == "/props"
    assert not props["vision_image"]
    proj = mc.capabilities_from_probe("llama_cpp", {"mmproj": "mmproj-Q8_0.gguf"})
    assert proj["vision_image"] and not proj["pure_text"]
    fallback = mc.capabilities_from_probe("ollama", None)
    assert fallback["degraded"] and fallback["probe_source"] == "fallback"


def test_probe_model_writes_cache_without_network():
    container.init()
    r = mc.probe_model(container.db, model_name="qwen2.5vl:3b",
                       service_kind="ollama",
                       payload={"capabilities": ["vision"]})
    assert r["ok"] and r["probe_source"] == "/api/show" and r["vision_image"]
    assert r["simulated"] is True
    again = container.db.query("SELECT COUNT(*) AS c FROM model_capabilities "
                               "WHERE service_kind='ollama' AND model_name='qwen2.5vl:3b'")
    assert again[0]["c"] == 1                       # ON CONFLICT 不重复
    degraded = mc.probe_model(container.db, model_name="qwen2.5:7b",
                              service_kind="ollama", payload=None)
    assert degraded["probe_source"] == "declared" and degraded["pure_text"]


def test_request_layer_serialization():
    r1 = mc.serialize_request("qwen2.5vl:3b", "ollama", {"output_limit": 512})
    assert r1["request"] == {"num_predict": 512} and r1["path"] == "/api/chat"
    r2 = mc.serialize_request("gguf", "llama_cpp", {"output_limit": 256})
    assert r2["request"] == {"max_tokens": 256}
    r3 = mc.serialize_request("qwen25-vl-3b-awq", "integrated", {"output_limit": 512})
    assert r3["request"] == {"max_new_tokens": 512}
    startup = mc.serialize_request("gguf", "llama_cpp",
                                   {"ctx_size": 8192, "n_gpu_layers": 99,
                                    "output_limit": 128})
    assert "ctx_size" not in startup["request"] and "n_gpu_layers" not in startup["request"]
    assert any("启动参数" in w for w in startup["warnings"])
    assert mc.serialize_request("x", "magic", {})["error_code"] == "UNKNOWN_RUNTIME"


def test_acceptance_ladder_is_strict_and_explicit_about_video_path():
    container.init()
    good = {"single_image": (True, "单图通过", 1200.0),
            "multi_image": (True, "多图通过", 2400.0),
            "short_video": (True, "8 帧多图帧通过", 5200.0)}
    r = mc.acceptance_ladder(container.db, model_name="qwen2.5vl:3b",
                             service_kind="ollama", outcomes=good)
    assert r["ok"] and r["all_passed"] and r["simulated"]
    assert r["levels"] == ["single_image", "multi_image", "short_video"]
    assert r["video_path"] == "ffmpeg_frames → multi_image → text_llm_merge"
    assert any("FFmpeg 抽帧" in n and "多图消息" in n and "文本 LLM 归并" in n
               for n in r["notes"])
    assert any("Ollama 视觉只吃图像" in n for n in r["notes"])
    assert all(x["simulated"] for x in r["results"])


def test_ladder_stops_at_failed_level_and_text_model_cannot_do_video():
    container.init()
    r = mc.acceptance_ladder(container.db, model_name="qwen2.5vl:7b",
                             service_kind="ollama",
                             outcomes={"single_image": (True, "ok", 1.0),
                                       "multi_image": (False, "显存不足", 2.0)})
    assert not r["all_passed"]
    assert r["results"][2]["detail"] == "前置级别未通过，本级别未执行"
    t = mc.acceptance_ladder(container.db, model_name="qwen2.5:7b",
                             service_kind="ollama")
    assert not t["all_passed"]
    assert "不能进入短视频验收" in t["results"][2]["detail"]
    none = mc.acceptance_ladder(container.db, model_name="qwen2.5vl:3b",
                                service_kind="ollama")
    assert not none["all_passed"] and "未执行" in none["results"][0]["detail"]


def test_checks_and_api_smoke():
    container.init()
    mc.acceptance_ladder(container.db, model_name="qwen2.5vl:3b",
                         service_kind="ollama")
    assert mc.checks(container.db, "qwen2.5vl:3b")["total"] == 3
    with TestClient(create_app()) as c:
        assert c.get("/api/isolation/capabilities").json()["total"] == 5
        f = c.get("/api/isolation/filters").json()
        assert "qwen2.5:7b" not in [x["model_name"] for x in f["vision"]]
        assert c.post("/api/isolation/probe", json={"model_name": "qwen2.5vl:3b",
                                                    "payload": {"capabilities": ["vision"]}}
                      ).json()["vision_image"] is True
        assert c.post("/api/isolation/serialize", json={
            "model_name": "x", "service_kind": "ollama",
            "params": {"output_limit": 512}}).json()["request"] == {"num_predict": 512}
        assert c.post("/api/isolation/acceptance", json={
            "model_name": "qwen2.5vl:3b"}).json()["simulated"] is True
        assert c.get("/api/isolation/checks").json()["total"] >= 3
