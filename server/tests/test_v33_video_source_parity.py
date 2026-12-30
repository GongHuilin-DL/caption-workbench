"""v33 契约锁：① 视频面板的来源/模型选择完全对齐 ②（四类来源）。

用户反馈：① 只能选 qwen25-vl-3b-awq / fp16 两个集成模型，
而 ② 有四类来源；要求 ① 完全像 ② 一样。

实现口径：/api/videos/model-options 复用 model_sources.list_sources，
只多加一层「能否承载视频抽帧的多图消息」判定（integrated 看 manifest 的
video_frames / video.supported，其余看显式 multi_image / vision_video），
每项带 route；前端两级下拉 + 主提交按钮按 route 自动分发，并回写 ② 保持一致。
"""
from __future__ import annotations

import json
import time

from fastapi.testclient import TestClient

from app.core.container import container
from app.main import create_app

WEB = __import__("pathlib").Path(__file__).resolve().parents[2] / "web" / "src"


def _provider(**kw):
    body = {"name": kw.pop("name", "云视觉"), "kind": kw.pop("kind", "vision"),
            "adapter": kw.pop("adapter", "openai_compat"),
            "base_url": kw.pop("base_url", "https://api.example.com/v1"),
            "model_id": kw.pop("model_id", "cloud-vl"),
            "capabilities": {"vision_image": True, "chat": True, **kw.pop("capabilities", {})}}
    return container.provider_registry.create(body)


def _services():
    now = time.time()
    for kind, ep in (("ollama", "http://127.0.0.1:11434"),
                     ("llama_cpp", "http://127.0.0.1:8080")):
        container.db.execute(
            "INSERT OR REPLACE INTO local_services(id,kind,endpoint,probe_url,version,"
            "capabilities_json,manage_mode,detected_at,last_probe_at,health,note) "
            "VALUES(?,?,?,?,?,'{}','managed',?,?,'ok','')",
            (f"local-{kind}", kind, ep, ep, "0.40.14", now, now))


def _seed(kind: str, name: str, *, vision=1, multi=1, video=0,
          verified=False, projector="", in_catalog=True):
    meta = {"vision_verified": verified, "projector_present": bool(projector),
            "projector": projector, "needs_verification": vision == 1 and not verified,
            "probe_source": "/api/show", "in_catalog": in_catalog}
    container.db.execute(
        "INSERT OR REPLACE INTO model_capabilities(id,service_kind,model_name,vision_image,"
        "vision_video,pure_text,multi_image,params_json,probe_source,probed_at,note) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
        (f"{kind}-{name}", kind, name, vision, video, 0 if vision else 1, multi,
         json.dumps(meta), "/api/show", time.time(), ""))


# ---------- 1. 后端四类来源与 ② 同口径 ----------

def test_video_model_options_has_four_source_kinds_and_routes():
    container.init()
    with TestClient(create_app()) as c:
        r = c.get("/api/videos/model-options").json()
        src = c.get("/api/model-sources").json()
    assert r["source_kinds"] == ["integrated", "ollama", "llama_cpp", "cloud"]
    assert {o["value"] for o in r["source_kind_options"]} == set(r["source_kinds"])
    assert sum(o["count"] for o in r["source_kind_options"]) == r["count"]
    assert r["count"] == len(r["sources"])
    assert all("route" in x for x in r["sources"])
    # integrated 仍只有 2 个视频 worker，且是 scheduler 路线
    integ = r["by_source"]["integrated"]
    assert {x["model_id"] for x in integ} == {
        "qwen25-vl-3b-fp16", "qwen25-vl-3b-awq"}
    assert all(x["route"] == "scheduler" for x in integ)
    # 旧字段保持兼容
    assert r["supported_count"] == 2 and r["excluded_count"] == 3
    assert "video_frames" in r["note"]
    assert "multi_image" in r["criterion"] and "video_frames" in r["criterion"]
    assert "自动路由" in r["route_note"]
    # ② 的 5 个集成模型里 3 个单图被排除，且给了可操作原因
    assert len(r["excluded_sources"]) == 3
    assert all(x["source_kind"] == "integrated" and x["reason"]
               for x in r["excluded_sources"])
    # 视频可用项是 ② 清单的子集（多了「能否承载多图帧」一层过滤）
    assert 0 < r["count"] <= src["total"]


def test_local_and_cloud_rows_carry_video_route():
    container.init()
    _provider(name="云多图", capabilities={"multi_image": True, "vision_video": True})
    _provider(name="云单图", model_id="cloud-one")
    _seed("ollama", "qwen3-vl:4b", verified=True, projector="clip")
    _seed("ollama", "qwen2.5:7b", vision=0, multi=0)
    with TestClient(create_app()) as c:
        r = c.get("/api/videos/model-options").json()
    ollama = {x["id"] for x in r["by_source"]["ollama"]}
    assert "ollama:qwen3-vl:4b" in ollama
    assert "ollama:qwen2.5:7b" not in ollama       # 纯文本硬过滤
    assert all(x["route"] == "api" for x in r["by_source"]["ollama"])
    cloud = {x["label"] for x in r["by_source"]["cloud"]}
    assert any("云多图" in x for x in cloud)
    assert not any("云单图" in x for x in cloud)
    assert any("云单图" in x["label"] and "multi_image" in x["reason"]
               for x in r["excluded_sources"])
    q = next(x for x in r["sources"] if x["id"] == "ollama:qwen3-vl:4b")
    assert q["vision_verified"] and q["projector"] == "clip"
    assert q["needs_verification"] is False


def test_video_options_are_subset_of_model_sources():
    """① 的每一项必须能在 ② 的清单里找到（完全同源，不另造一套）。"""
    container.init()
    _provider(capabilities={"multi_image": True})
    _seed("ollama", "qwen3-vl:4b", verified=True, projector="clip")
    with TestClient(create_app()) as c:
        v = c.get("/api/videos/model-options").json()
        s = c.get("/api/model-sources").json()
        ex = c.get("/api/model-sources/explain").json()
    ids = {x["id"] for x in s["items"]}
    assert {x["id"] for x in v["sources"]} <= ids
    for x in v["sources"]:
        y = next(z for z in s["items"] if z["id"] == x["id"])
        assert x["source_kind"] == y["source_kind"]
        assert x["model_id"] == y["model_id"]
        assert x["capabilities"] == y["capabilities"]
    # 计数口径：视频可用数 ≤ ② 的各类计数，等于 by_source 长度
    counts = {o["value"]: o["count"] for o in v["source_kind_options"]}
    assert counts == {k: len(vv) for k, vv in v["by_source"].items()}
    assert all(counts[k] <= ex["counts"][k] for k in counts)


def test_stale_rows_not_in_video_options():
    """v32 的 stale 口径在视频面板同样生效。"""
    container.init()
    _seed("ollama", "gone-vl:latest", verified=True, projector="clip",
          in_catalog=False)
    _seed("ollama", "live-vl:latest", verified=True, projector="clip")
    with TestClient(create_app()) as c:
        r = c.get("/api/videos/model-options").json()
    ids = {x["id"] for x in r["by_source"]["ollama"]}
    assert "ollama:live-vl:latest" in ids
    assert "ollama:gone-vl:latest" not in ids


def test_real_machine_14_ollama_vision_all_video_capable():
    """真机画像：② ollama(14) 的 12 已挂载 + 2 待复核都能承载多图帧。"""
    container.init()
    _services()
    mounted = ["lfm3-omni:latest", "qwen3.5:9b", "qwen3.5:4b", "minicpm-v4.6:latest",
               "timelens-vl:latest", "llava:7b",
               "hf.co/ggml-org/Qwen2-VL-7B-Instruct-GGUF:Q4_K_M",
               "aha2025/llama-joycaption-beta-one-hf-llava:Q4_K_M",
               "minicpm-v:8b-2.6-q4_K_M", "qwen3-vl:8b", "qwen3-vl:4b", "minicpm-v:8b"]
    pending = ["qwen2.5vl:7b", "qwen2.5vl:3b"]
    for n in mounted:
        _seed("ollama", n, verified=True, projector="clip")
    for n in pending:
        _seed("ollama", n, verified=True, projector="")  # 待复核由 /api/show 真实探测写入
        container.db.execute(
            "UPDATE model_capabilities SET params_json=? WHERE service_kind='ollama' "
            "AND model_name=?",
            (json.dumps({"vision_verified": False, "needs_verification": True,
                         "projector": "", "probe_source": "/api/show",
                         "in_catalog": True}), n))
    with TestClient(create_app()) as c:
        v = c.get("/api/videos/model-options").json()
    assert len(v["by_source"]["ollama"]) == 14
    assert sum(1 for x in v["by_source"]["ollama"] if x["needs_verification"]) == 2
    assert all(x["route"] == "api" for x in v["by_source"]["ollama"])
    assert len(v["by_source"]["integrated"]) == 2
    assert v["count"] == 16


# ---------- 2. 前端两级下拉、联动与自动路由 ----------

def test_video_panel_uses_source_kind_and_model_dropdowns():
    s = (WEB / "components/VideoTaskPanel.vue").read_text(encoding="utf-8")
    assert 'v-model:value="videoSourceKind"' in s
    assert 'v-model:value="videoSourceId"' in s
    assert ':options="sourceKindOptions"' in s
    assert ':options="videoModelOptions"' in s
    assert '@update:value="(v: string) => pickSource(v)"' in s
    assert "defineEmits" in s and "'pickSource'" in s
    assert "const effectiveSourceId = computed" in s
    assert "const videoRoute = computed" in s
    assert "api.explainModelSources()" in s
    # 主按钮按 route 分发；不再依赖 ② 的独立 API 按钮
    assert "if (videoRoute.value !== 'scheduler')" in s
    assert "api.createVideoTask" in s and "api.runVisionSource" in s
    assert "api.runSegmentedVisionSource" in s
    assert "使用 ② 来源反推（API）" not in s
    # 来源选择与草稿一起持久化
    assert "video_source_id: videoSourceId.value" in s
    assert "syncFromProps" in s
    assert "integrated:" in s


def test_workbench_wires_video_pick_back_to_step2():
    s = (WEB / "views/WorkbenchView.vue").read_text(encoding="utf-8")
    assert ':source-id="selectedModel"' in s
    assert '@pick-source="onVideoPickSource"' in s
    assert "async function onVideoPickSource(id: string)" in s
    assert "suppressSourceWatch = true" in s
    assert "if (restoring || suppressSourceWatch) return" in s
    assert "id.replace(/^integrated:/, '')" in s   # ② integrated 用裸 model_id


def test_v33_api_paths_all_resolve():
    import re
    from pathlib import Path
    root = Path(__file__).resolve().parents[2]
    client = (WEB / "api/client.ts").read_text(encoding="utf-8")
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
