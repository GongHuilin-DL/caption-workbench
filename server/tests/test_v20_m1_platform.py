"""v20 / I1（M1 第一批）契约回归锁。

覆盖 WP1（迁移/settings/KeyVault）、WP2（Adapter 与规范化键）、
WP3（Provider CRUD/导出脱敏/六层测试）、WP4（翻译兜底）、
WP18（本地服务接管边界）、WP21（下载中心进度与镜像校验）。
真网络一律用注入式 transport / line_source / downloader，不发外部请求。
"""
from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from app.core.container import container
from app.core.keyvault import KeyVault, KeyVaultError
from app.main import create_app
from app.providers.adapters.base import serialize_params
from app.providers.adapters.openai_compat import (
    LlamaServerAdapter,
    OllamaAdapter,
    OpenAICompatAdapter,
)
from app.providers.capabilities import ProviderSpec
from app.providers.probe import capability_from_probe, connectivity_test
from app.services import mirrors as mirror_svc
from app.services.downloads import SseTqdm, parse_pull_line
from app.services.local_services import LocalServiceManager


class FakeTransport:
    """注入式 transport，不触网。"""
    def __init__(self, status_code=200, payload=None, fail=False):
        self.status_code = status_code
        self.payload = payload or {"data": [{"id": "qwen2.5vl:3b"}]}
        self.fail = fail
        self.minimal_ok = True

    def get(self, url, headers, timeout):
        if self.fail:
            raise OSError("unreachable")
        return {"status_code": self.status_code, "json": self.payload, "text": ""}

    def minimal_call(self):
        return self.minimal_ok, "stub minimal call"


# ---------- WP1 ----------

def test_wp1_container_seeds_platform(tmp_path):
    container.init(tmp_path)
    assert 3 in container.applied_migrations
    assert container.settings.get("ui.language") == "zh"
    assert container.settings.get("generation.storage_policy") == "always_local"
    rows = mirror_svc.list_mirrors(container.db)
    assert any(r["id"] == "hf-mirror-com" and r["verified"] == "official" for r in rows)
    assert container.provider_load["loaded"] >= 0
    assert isinstance(container.provider_load["degraded"], list)


def test_wp1_keyvault_roundtrip_and_tamper(tmp_path):
    v = KeyVault(tmp_path, passphrase="unit-test-passphrase")
    enc, nonce, tag = v.encrypt("sk-super-secret-123")
    assert "sk-super-secret" not in enc
    assert v.decrypt(enc, nonce, tag) == "sk-super-secret-123"
    with pytest.raises(KeyVaultError):
        v.decrypt(enc[:-2] + "AA", nonce, tag)
    v2 = KeyVault(tmp_path, passphrase="another-passphrase")
    with pytest.raises(KeyVaultError):
        v2.decrypt(enc, nonce, tag)


def test_wp1_keyvault_keyfile_created_with_0600(tmp_path):
    v = KeyVault(tmp_path)
    v.encrypt("x")
    kf = tmp_path / "keyvault.key"
    assert kf.exists()
    assert oct(kf.stat().st_mode & 0o777) == "0o600"


def test_wp1_secret_saved_and_loaded_via_registry(tmp_path):
    container.init(tmp_path)
    reg = container.provider_registry
    pid = reg.create({"name": "云 LLM", "kind": "llm", "api_key": "sk-abc-999"})
    assert reg.secret(pid) == "sk-abc-999"
    listed = reg.list()
    d = [x for x in listed if x["id"] == pid][0]
    assert d["api_key"] == "****" and d["has_secret"] is True
    # 重启式自动加载
    reg.load_all()
    assert reg.secret(pid) == "sk-abc-999"


# ---------- WP2 ----------

@pytest.mark.parametrize("backend,expected", [
    ("integrated", "max_new_tokens"),
    ("ollama", "num_predict"),
    ("ollama_compat", "max_tokens"),
    ("llama_cpp", "max_tokens"),
    ("cloud", "max_completion_tokens"),
    ("cloud_legacy", "max_tokens"),
])
def test_wp2_output_limit_alias_per_backend(backend, expected):
    out, warnings = serialize_params({"output_limit": 300}, backend)
    assert out == {expected: 300}
    assert warnings == []


def test_wp2_conflicts_and_custom_extension():
    out, warnings = serialize_params(
        {"max_tokens": 100, "max_completion_tokens": 200}, "cloud_legacy")
    assert out == {"max_tokens": 100}
    assert any("互斥" in w for w in warnings)
    out, warnings = serialize_params({"my_backend_flag": 1}, "cloud")
    assert out == {"my_backend_flag": 1}
    assert any("透传" in w for w in warnings)


def test_wp2_ollama_native_images_strip_data_uri():
    spec = ProviderSpec("p", "ollama", "llm", "ollama", "http://127.0.0.1:11434",
                        "qwen2.5vl:3b")
    body, warnings = OllamaAdapter(spec).build_chat_request(
        [{"role": "user", "content": "x", "images": ["data:image/png;base64,AAAA"]}],
        {"output_limit": 128})
    assert body["options"] == {"num_predict": 128}
    assert body["messages"][0]["images"] == ["AAAA"]
    assert any("裸 base64" in w for w in warnings)


def test_wp2_llama_startup_params_are_readonly():
    spec = ProviderSpec("p", "llama-server", "llm", "llama_server",
                        "http://127.0.0.1:8080", "qwen2.5-1.5b")
    body, warnings = LlamaServerAdapter(spec).build_chat_request(
        [{"role": "user", "content": "hi"}],
        {"output_limit": 64, "n_gpu_layers": 99, "mmproj": "x.gguf"})
    assert "n_gpu_layers" not in body and "mmproj" not in body
    assert body["max_tokens"] == 64
    assert any("启动参数" in w for w in warnings)


def test_wp2_ollama_compat_unsupported_field_dropped():
    spec = ProviderSpec("p", "ollama", "llm", "openai_compat",
                        "http://127.0.0.1:11434", "qwen2.5:7b")
    body, warnings = OpenAICompatAdapter(spec).build_chat_request(
        [{"role": "user", "content": "hi"}], {"n": 4, "temperature": 0.2})
    assert "n" not in body
    assert body["temperature"] == 0.2
    assert any("不支持 n" in w for w in warnings)


def test_wp2_capability_probe_vision():
    cap = capability_from_probe("http://x", "ollama", None,
                                {"data": [{"id": "qwen2.5vl:7b"}]})
    assert cap["vision_image"] is True and cap["vision_video"] is False
    assert cap["chat"] is True


def test_wp3_connectivity_six_layers_stub():
    spec = ProviderSpec("p", "cloud", "llm", "openai_compat",
                        "https://api.example.com/v1", "gpt-x")
    r = connectivity_test(spec, "sk-x", transport=FakeTransport())
    assert r["ok"] is True
    assert [layer["layer"] for layer in r["layers"]] == [
        "network", "tls", "auth", "models", "capabilities", "minimal_call"]
    assert r["capabilities"]["vision_image"] is True


def test_wp3_connectivity_auth_failure_is_structured():
    spec = ProviderSpec("p", "cloud", "llm", "openai_compat",
                        "https://api.example.com/v1", "gpt-x")
    r = connectivity_test(spec, "bad", transport=FakeTransport(status_code=401))
    assert r["ok"] is False
    assert r["layers"][2] == {"layer": "auth", "ok": False,
                              "detail": "鉴权失败 401", "latency_ms": 0.0}


# ---------- WP3 ----------

def test_wp3_provider_crud_export_import(tmp_path):
    monkeypatchless = None  # 显式声明未使用 monkeypatch，保持与历史用例风格一致
    _ = monkeypatchless
    container.init(tmp_path)
    reg = container.provider_registry
    pid = reg.create({"name": "DeepSeek", "kind": "llm",
                      "base_url": "https://api.deepseek.com",
                      "api_key": "sk-keep-me"})
    assert reg.update(pid, {"model_id": "deepseek-chat"}) is True
    assert reg.get(pid).model_id == "deepseek-chat"
    exported = json.dumps(reg.export_config(), ensure_ascii=False)
    assert "sk-keep-me" not in exported and "enc_value" not in exported
    assert "****" in exported
    # 导入不覆盖已有 id
    r = reg.import_config({"providers": [{"id": pid, "name": "覆盖尝试",
                                          "kind": "llm", "api_key": "****"}]})
    assert r["skipped"] == [pid] and r["created"] == []
    assert reg.get(pid).name == "DeepSeek"
    assert reg.delete(pid) is True
    assert reg.get(pid) is None


def test_wp3_provider_api_smoke(tmp_path):
    with TestClient(create_app()) as client:
        assert client.get("/api/providers/presets").json()["count"] >= 20
        r = client.post("/api/providers", json={
            "name": "本地 Ollama", "kind": "llm", "adapter": "ollama",
            "base_url": "http://127.0.0.1:11434", "model_id": "qwen2.5:7b",
            "api_key": "unused"})
        assert r.status_code == 200
        pid = r.json()["id"]
        d = client.get(f"/api/providers/{pid}").json()
        assert d["api_key"] == "****"
        assert client.get("/api/providers/export").status_code == 200
        assert client.put(f"/api/providers/{pid}", json={"patch": {"enabled": False}}).status_code == 200
        assert client.delete(f"/api/providers/{pid}").status_code == 200


def test_wp3_presets_cover_local_backends():
    from app.providers.presets import presets_payload
    p = presets_payload()
    assert any(x["id"] == "ollama-local" and x["adapter"] == "ollama" for x in p["llm"])
    assert any(x["id"] == "llama-server-local" and x["adapter"] == "llama_server"
               for x in p["llm"])
    assert any(x["id"] == "deepl" for x in p["translate"])
    assert all("libretranslate" not in x["id"].lower() for x in p["translate"])


# ---------- WP4 ----------

def test_wp4_translate_llm_fallback_when_no_cloud_key(tmp_path):
    container.init(tmp_path)
    reg = container.provider_registry
    from app.services.translation import translate_text
    # 无任何 Provider → 结构化 NO_PROVIDER，不抛异常
    r = translate_text(container.db, reg, "hello", "zh-CN")
    assert r["ok"] is False and r["error_code"] == "NO_PROVIDER"
    assert r["degraded"] is True
    # 结果写 generations（决策 4）
    rows = container.db.query("SELECT * FROM generations WHERE id=?", (r["generation_id"],))
    assert rows and rows[0]["status"] == "failed"


# ---------- WP18 ----------

def test_wp18_detect_manual_managed_boundary(tmp_path):
    container.init(tmp_path)
    transport = FakeTransport(payload={"version": "0.40.12"})
    mgr = LocalServiceManager(container.db, container.settings, transport=transport)
    out = mgr.detect()
    assert any(d["kind"] == "ollama" for d in out["detected"])
    rows = mgr.list()
    assert rows and rows[0]["manage_mode"] == "manual"
    # manual 模式禁止模型管理操作
    r = mgr.manage(rows[0]["id"], "pull", {"model": "qwen2.5:7b"})
    assert r["ok"] is False and "manual" in r["reason"]
    assert mgr.set_mode(rows[0]["id"], "managed")["manage_mode"] == "managed"
    assert mgr.manage(rows[0]["id"], "unsupported", {})["ok"] is False


def test_wp18_models_capability_filter(tmp_path):
    container.init(tmp_path)
    transport = FakeTransport(payload={"models": [
        {"name": "qwen2.5vl:3b", "size": 3200000000},
        {"name": "qwen2.5:7b", "size": 4700000000}]})
    mgr = LocalServiceManager(container.db, container.settings, transport=transport)
    mgr.detect()
    sid = mgr.list()[0]["id"]
    r = mgr.models(sid)
    vl = [m for m in r["models"] if m["name"] == "qwen2.5vl:3b"][0]
    txt = [m for m in r["models"] if m["name"] == "qwen2.5:7b"][0]
    assert vl["capabilities"]["vision_image"] is True
    assert txt["capabilities"]["pure_text"] is True


def test_wp18_services_api_smoke():
    with TestClient(create_app()) as client:
        r = client.get("/api/services")
        assert r.status_code == 200
        assert "boundary" in r.json()
        assert client.get("/api/services/mirrors").json()["recommended"] == "hf-mirror-com"


# ---------- WP21 ----------

@pytest.mark.parametrize("url,ok", [
    ("https://hf-mirror.com", True),
    ("http://hf-mirror.com", False),
    ("https://127.0.0.1:8080", False),
    ("https://192.168.1.10", False),
    ("https://user:pass@example.com", False),
    ("https://foo.internal", False),
])
def test_wp21_custom_mirror_validation(url, ok):
    assert mirror_svc.validate_custom_mirror(url)[0] is ok


def test_wp21_mirror_registry_facts():
    com = [m for m in mirror_svc.BUILTIN_MIRRORS if m["id"] == "hf-mirror-com"][0]
    assert com.get("recommended") is True and com["verified"] == "official"
    unverified = [m for m in mirror_svc.BUILTIN_MIRRORS if m["verified"] == "unverified"]
    assert any(m["id"] == "hf-modelscope" for m in unverified)
    assert any(m["id"] == "ollama-siliconflow" for m in unverified)


def test_wp21_parse_pull_line():
    assert parse_pull_line('{"status":"pulling manifest"}')["status"] == "pulling manifest"
    d = parse_pull_line('{"status":"pulling abc","digest":"sha256:abc",'
                        '"total":9608350245,"completed":1048576}')
    assert d["total"] == 9608350245 and d["completed"] == 1048576
    assert parse_pull_line("not-json") is None
    assert parse_pull_line("") is None


def test_wp21_download_state_and_progress(tmp_path):
    container.init(tmp_path)
    mgr = container.download_manager
    created = mgr.create({"source_kind": "ollama_library", "model_tag": "qwen2.5vl:3b",
                          "mirror_id": "ollama-official"})
    assert created["ok"] is True
    did = created["id"]
    lines = [
        '{"status":"pulling manifest"}',
        '{"status":"pulling sha256:aaa","digest":"sha256:aaa","total":100,"completed":25}',
        '{"status":"pulling sha256:aaa","digest":"sha256:aaa","total":100,"completed":100}',
        '{"status":"verifying sha256 digest"}',
        '{"status":"success"}',
    ]
    r = mgr.run_ollama_pull(did, line_source=lambda t: iter(lines))
    assert r["ok"] is True and mgr.get(did)["status"] == "succeeded"
    events = container.db.query(
        "SELECT type FROM events WHERE topic='download' AND entity_id=? ORDER BY id", (did,))
    assert any(e["type"] == "progress" for e in events)
    assert any(e["type"] == "succeeded" for e in events)
    # 结束后不能再推进度
    before = mgr.get(did)
    assert mgr.progress(did, completed=999) == before


def test_wp21_cancel_resume_and_events(tmp_path):
    container.init(tmp_path)
    mgr = container.download_manager
    did = mgr.create({"source_kind": "huggingface", "repo_id": "Qwen/Qwen2.5-VL-3B-Instruct",
                      "mirror_id": "hf-mirror-com"})["id"]
    assert mgr.get(did)["endpoint"] == "https://hf-mirror.com"
    assert mgr.cancel(did)["resumable"] is True
    assert mgr.resume(did)["status"] == "pending"
    assert mgr.cancel(did)["ok"] is True
    assert mgr.resume(did)["from_bytes"] == 0
    with TestClient(create_app()) as client:
        r = client.get(f"/api/services/downloads/{did}/events")
        assert r.status_code == 200 and len(r.json()["items"]) >= 2


def test_wp21_hf_download_uses_endpoint_and_tqdm(tmp_path):
    container.init(tmp_path)
    mgr = container.download_manager
    did = mgr.create({"source_kind": "huggingface", "repo_id": "org/repo",
                      "mirror_id": "hf-mirror-net",
                      "allow_patterns": ["*.json", "*.safetensors"]})["id"]
    seen = {}

    def downloader(cb, endpoint, patterns):
        seen["endpoint"] = endpoint
        seen["patterns"] = patterns
        t = SseTqdm(desc="Downloading bytes", total=100, callback=cb)
        t.update(50)
        t.close()

    r = mgr.run_hf_download(did, downloader=downloader)
    assert r["ok"] is True
    assert seen["endpoint"] == "https://hf-mirror.net"
    assert seen["patterns"] == ["*.json", "*.safetensors"]
    t = mgr.get(did)
    assert t["completed_bytes"] == 50 and t["total_bytes"] == 100
    assert t["status"] == "succeeded"


def test_wp21_download_api_smoke():
    with TestClient(create_app()) as client:
        r = client.post("/api/services/downloads", json={
            "source_kind": "huggingface", "repo_id": "org/repo",
            "mirror_id": "hf-mirror-com"})
        assert r.status_code == 200 and r.json()["ok"] is True
        did = r.json()["id"]
        assert client.get("/api/services/downloads").json()["items"]
        assert client.delete(f"/api/services/downloads/{did}").status_code == 200
        assert client.post(f"/api/services/downloads/{did}/resume").status_code == 200
        assert client.post("/api/services/mirrors/custom",
                           json={"name": "x", "url": "https://192.168.1.1"}).status_code == 400
