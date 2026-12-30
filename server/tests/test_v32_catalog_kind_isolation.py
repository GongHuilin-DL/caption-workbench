"""v32 契约锁：核对真机 24 模型截图后修掉的 4 个目录/绑定缺陷。

用户真机截图显示 ② 的 llama_cpp(2) 与隔离实验里 llama_cpp 两条
`declared` 视觉行，但 llama-server 启动命令模板没有 --mmproj、/props 无证据：
根因是 v31 的 _declared 跨 service_kind 借了 ollama 同名播种声明，
且 /props 是 server 级端点却被套到 /v1/models 枚举出的每个模型。

同时锁住「以后新增/删除模型」的自动检测、分类、绑定行为。
"""
from __future__ import annotations

import json

from app.core.container import container
from app.services import model_capability as mc
from app.services import model_sources, service_apply, service_catalog


class CatalogTransport:
    """模拟 ollama /api/tags + /api/show 与 llama.cpp /v1/models + /props。"""

    def __init__(self, ollama_show: dict, llama_ids: list[str],
                 props: dict | None = None):
        self.ollama_show = ollama_show
        self.llama_ids = llama_ids
        self.props = props
        self.posts = []

    def get(self, url, headers=None, timeout=3):
        if url.endswith("/api/version"):
            return {"status_code": 200, "json": {"version": "0.40.14"}, "text": ""}
        if url.endswith("/api/tags"):
            return {"status_code": 200,
                    "json": {"models": [{"name": n, "size": 3_000_000_000}
                                        for n in self.ollama_show]}, "text": ""}
        if url.endswith("/v1/models"):
            return {"status_code": 200,
                    "json": {"data": [{"id": i} for i in self.llama_ids]}, "text": ""}
        if url.endswith("/props"):
            return {"status_code": 200, "json": self.props or {}, "text": ""}
        return {"status_code": 404, "json": {}, "text": ""}

    def post(self, url, body, headers=None, timeout=10):
        self.posts.append((url, body))
        if url.endswith("/api/show"):
            return {"status_code": 200,
                    "json": self.ollama_show.get(body.get("name"), {}), "text": ""}
        return {"status_code": 200, "json": {}, "text": ""}


def _services():
    import time
    now = time.time()
    for kind, ep in (("ollama", "http://127.0.0.1:11434"),
                     ("llama_cpp", "http://127.0.0.1:8080")):
        container.db.execute(
            "INSERT OR REPLACE INTO local_services(id,kind,endpoint,probe_url,version,"
            "capabilities_json,manage_mode,detected_at,last_probe_at,health,note) "
            "VALUES(?,?,?,?,?,'{}','managed',?,?,'ok','')",
            (f"local-{kind}", kind, ep, ep, "0.40.14", now, now))


def _vision_show():
    return {"capabilities": ["vision", "completion"],
            "projector_info": {"general.architecture": "clip"}, "model_info": {}}


# ---------- 1. 跨来源声明不串味 ----------

def test_declared_asset_is_kind_scoped():
    assert mc._declared("qwen2.5vl:3b", "ollama") is not None
    assert mc._declared("qwen2.5vl:3b", "llama_cpp") is None
    assert mc._declared("qwen2.5-1.5b-instruct-q4_k_m.gguf", "llama_cpp") is not None
    assert mc._declared("qwen2.5-1.5b-instruct-q4_k_m.gguf", "ollama") is None


def test_llama_cpp_probe_failure_never_borrows_ollama_vision():
    container.init()
    r = mc.probe_model(container.db, model_name="qwen2.5vl:3b",
                       service_kind="llama_cpp", payload=None)
    assert r["pure_text"] and not r["vision_image"]
    assert r["probe_source"] == "fallback" and not r["declared"]
    row = container.db.query(
        "SELECT * FROM model_capabilities WHERE service_kind='llama_cpp' "
        "AND model_name='qwen2.5vl:3b'")[0]
    assert row["vision_image"] == 0


# ---------- 2. /props server 级证据只证实当前加载模型 ----------

def test_props_only_verifies_current_loaded_model():
    container.init()
    _services()
    tr = CatalogTransport(
        {"qwen3-vl:4b": _vision_show()},
        ["qwen2.5vl-3b-q4.gguf", "qwen2.5-1.5b-instruct-q4_k_m.gguf"],
        props={"mmproj": "mmproj-Q8_0.gguf", "model": "qwen2.5vl-3b-q4.gguf"})
    out = service_catalog.refresh(container.db, container.settings, transport=tr)
    rows = {x["model_name"]: x for x in out["catalog"]["items"]
            if x["service_kind"] == "llama_cpp"}
    assert rows["qwen2.5vl-3b-q4.gguf"]["vision_verified"] is True
    assert rows["qwen2.5vl-3b-q4.gguf"]["probe_source"] == "/props"
    other = rows["qwen2.5-1.5b-instruct-q4_k_m.gguf"]
    assert other["vision_image"] is False and other["listed_only"] is True
    assert other["probe_source"] == "/v1/models" and other["needs_verification"]
    src = model_sources.list_sources(container.db, {})
    llama_ids = [x["model_id"] for x in src["by_source"]["llama_cpp"]]
    assert llama_ids == ["qwen2.5vl-3b-q4.gguf"]   # 不再有假的 llama_cpp(2)


def test_no_props_evidence_means_no_llama_vision():
    container.init()
    _services()
    tr = CatalogTransport({"qwen3-vl:4b": _vision_show()},
                          ["qwen2.5vl:3b", "qwen2.5vl:7b"], props={})
    out = service_catalog.refresh(container.db, container.settings, transport=tr)
    llama = [x for x in out["catalog"]["items"] if x["service_kind"] == "llama_cpp"]
    assert all(x["vision_image"] is False for x in llama)
    active = [x for x in llama if x["in_catalog"]]
    assert active and all(x["probe_source"] in ("/props", "/v1/models") for x in active)
    assert model_sources.list_sources(container.db, {})["by_source"]["llama_cpp"] == []


# ---------- 3. 真机 24 模型口径复盘 ----------

def test_real_machine_profile_counts_are_consistent():
    """复现截图：21 个 ollama（12 已挂载 / 2 待复核 / 7 纯文本）+ 1 个 llama.cpp。"""
    container.init()
    _services()
    mounted = ["lfm3-omni:latest", "qwen3.5:9b", "qwen3.5:4b", "minicpm-v4.6:latest",
               "timelens-vl:latest", "llava:7b",
               "hf.co/ggml-org/Qwen2-VL-7B-Instruct-GGUF:Q4_K_M",
               "aha2025/llama-joycaption-beta-one-hf-llava:Q4_K_M",
               "minicpm-v:8b-2.6-q4_K_M", "qwen3-vl:8b", "qwen3-vl:4b",
               "minicpm-v:8b"]
    pending = ["qwen2.5vl:7b", "qwen2.5vl:3b"]
    text = ["hf.co/mradermacher/TimeLens-7B-i1-GGUF:Q4_K_M",
            "richardyoung/smolvlm2-2.2b-instruct:latest",
            "hf.co/Mungert/SkyCaptioner-V1-GGUF:Q4_K_M",
            "blaifa/InternVL3:8b-Q4_K_M", "qwen2.5:7b", "llama3.1:8b",
            "richardyoung/smolvlm2-2.2b-instruct:q4_k_m"]
    show = {**{n: _vision_show() for n in mounted},
            **{n: {"capabilities": ["vision"], "model_info": {}} for n in pending},
            **{n: {"capabilities": ["completion", "tools"], "model_info": {}}
               for n in text}}
    tr = CatalogTransport(show, ["qwen2.5-1.5b-instruct-q4_k_m.gguf"], props={})
    out = service_catalog.refresh(container.db, container.settings, transport=tr)
    cat = out["catalog"]
    assert cat["total"] == 22              # 21 ollama + 1 llama.cpp（播种行被本次枚举覆盖）
    assert len(cat["vision_verified"]) == 12
    assert set(cat["needs_verification"]) >= set(pending)
    src = model_sources.list_sources(container.db, {})
    assert len(src["by_source"]["ollama"]) == 14   # 12 已挂载 + 2 待复核
    assert src["by_source"]["llama_cpp"] == []
    ex = model_sources.explain(container.db, {})
    assert ex["counts"]["ollama"] == 14
    f = mc.filtered_lists(container.db)
    assert len(f["vision"]) == 14
    assert {x["model_name"] for x in f["excluded_from_vision"]} == set(text) | {
        "qwen2.5-1.5b-instruct-q4_k_m.gguf"}


# ---------- 4. 以后新增 / 删除模型 ----------

def test_new_ollama_model_auto_detected_and_bound():
    container.init()
    _services()
    show = {"qwen3-vl:4b": _vision_show()}
    tr = CatalogTransport(show, ["qwen2.5-1.5b-instruct-q4_k_m.gguf"], props={})
    service_catalog.refresh(container.db, container.settings, transport=tr)
    before = model_sources.list_sources(container.db, {})["by_source"]["ollama"]
    assert [x["model_id"] for x in before] == ["qwen3-vl:4b"]
    # 用户以后 ollama pull 一个新视觉模型与一个纯文本模型
    tr.ollama_show = {"qwen3-vl:4b": _vision_show(),
                      "new-vl:latest": _vision_show(),
                      "new-text:latest": {"capabilities": ["completion"]}}
    service_catalog.refresh(container.db, container.settings, transport=tr)
    after = model_sources.list_sources(container.db, {})["by_source"]["ollama"]
    names = [x["model_id"] for x in after]
    assert "new-vl:latest" in names and "new-text:latest" not in names
    new = next(x for x in after if x["model_id"] == "new-vl:latest")
    assert new["capabilities"]["vision_verified"] and new["capabilities"]["projector"] == "clip"
    assert new["needs_provider"] is True     # 自动出现，注册 Provider 后即可用于 API 反推
    # 注册后自动绑定成可调用来源
    r = service_apply.apply(container.db, service_id="local-ollama",
                            model_name="new-vl:latest")
    assert r["ok"] and r["appears_in_vision_sources"]
    bound = model_sources.resolve(container.db, "ollama:new-vl:latest")
    assert bound["needs_provider"] is False and bound["provider_id"] == r["provider_id"]
    p = container.db.query("SELECT * FROM providers WHERE id=?", (r["provider_id"],))[0]
    caps = json.loads(p["capabilities_json"])
    assert caps["vision_verified"] and caps["projector"] == "clip"  # 证据状态跟着走


def test_deleted_model_becomes_stale_and_leaves_sources():
    container.init()
    _services()
    tr = CatalogTransport({"qwen3-vl:4b": _vision_show(), "old-vl:latest": _vision_show()},
                          [], props={})
    service_catalog.refresh(container.db, container.settings, transport=tr)
    assert len(model_sources.list_sources(container.db, {})["by_source"]["ollama"]) == 2
    tr.ollama_show = {"qwen3-vl:4b": _vision_show()}
    out = service_catalog.refresh(container.db, container.settings, transport=tr)
    assert "ollama:old-vl:latest" in out["stale"]
    assert "ollama:old-vl:latest" in out["catalog"]["stale"]
    assert [x["model_id"] for x in
            model_sources.list_sources(container.db, {})["by_source"]["ollama"]] == ["qwen3-vl:4b"]
    # 历史行保留（不删 generations / vision_runs 的引用），只是不进 ②
    assert container.db.query("SELECT 1 FROM model_capabilities WHERE service_kind='ollama' "
                              "AND model_name='old-vl:latest'")
