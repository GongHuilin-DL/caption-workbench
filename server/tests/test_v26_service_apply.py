"""v26 / §4.3「应用于工作台」+ 来源匹配修正 契约锁。"""
from __future__ import annotations

import json

from fastapi.testclient import TestClient

from app.core.container import container
from app.core.paths import data_dir
from app.main import create_app
from app.services import model_sources, provider_vision, service_apply

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32


def _service(kind="ollama", endpoint="http://127.0.0.1:11434", sid=None) -> str:
    sid = sid or f"local-{kind}"
    import time
    container.db.execute(
        "INSERT OR REPLACE INTO local_services(id,kind,endpoint,probe_url,version,"
        "capabilities_json,manage_mode,detected_at,last_probe_at,health,note) "
        "VALUES(?,?,?,?,?,?,'manual',?,?,'ok','')",
        (sid, kind, endpoint, endpoint + "/api/version", "0.5.0", "{}",
         time.time(), time.time()))
    return sid


class FakeTransport:
    def __init__(self):
        self.calls = []

    def post(self, url, body, headers):
        self.calls.append((url, body, headers))
        return {"status_code": 200,
                "json": {"choices": [{"message": {"content": "描述文本"}}]}}


def test_apply_vision_model_appears_in_workbench_sources():
    container.init()
    sid = _service()
    r = service_apply.apply(container.db, service_id=sid,
                            model_name="qwen2.5vl:3b")
    assert r["ok"] and r["created"] and r["appears_in_vision_sources"]
    assert r["source_id"] == "ollama:qwen2.5vl:3b" and r["kind"] == "vision"
    assert r["adapter"] == "ollama" and r["capabilities_snapshot"]["vision_image"]
    assert "② 的模型来源" in r["note"]
    p = container.db.query("SELECT * FROM providers WHERE id=?", (r["provider_id"],))[0]
    assert p["base_url"] == "http://127.0.0.1:11434" and p["model_id"] == "qwen2.5vl:3b"
    assert p["note"] == service_apply.mark(sid, "qwen2.5vl:3b")
    assert "applied_from_service" in p["note"]
    assert json.loads(p["capabilities_json"])["vision_image"] is True
    src = model_sources.list_sources(container.db, {})
    item = next(x for x in src["items"] if x["id"] == "ollama:qwen2.5vl:3b")
    assert item["needs_provider"] is False and item["provider_id"] == r["provider_id"]


def test_apply_is_idempotent_and_does_not_overwrite():
    container.init()
    sid = _service()
    a = service_apply.apply(container.db, service_id=sid, model_name="qwen2.5vl:3b")
    container.db.execute("UPDATE providers SET name='用户改名' WHERE id=?", (a["provider_id"],))
    b = service_apply.apply(container.db, service_id=sid, model_name="qwen2.5vl:3b",
                            name="不该生效")
    assert b["ok"] and b["created"] is False and b["provider_id"] == a["provider_id"]
    assert "复用" in b["note"]
    assert container.db.query("SELECT COUNT(*) AS c FROM providers")[0]["c"] == 1
    assert container.db.query("SELECT name FROM providers WHERE id=?",
                              (a["provider_id"],))[0]["name"] == "用户改名"


def test_pure_text_model_becomes_llm_provider_not_vision_source():
    container.init()
    sid = _service()
    r = service_apply.apply(container.db, service_id=sid, model_name="qwen2.5:7b")
    assert r["ok"] and r["kind"] == "llm" and not r["appears_in_vision_sources"]
    assert "不出现在 ② 的视觉反推列表" in r["note"]
    ids = {x["id"] for x in model_sources.list_sources(container.db, {})["items"]}
    assert not any("qwen2.5:7b" in x for x in ids)
    listed = service_apply.list_applied(container.db)
    assert listed["total"] == 1 and listed["items"][0]["in_vision_sources"] is False


def test_llama_cpp_service_uses_llama_server_adapter():
    container.init()
    sid = _service("llama_cpp", "http://127.0.0.1:8080")
    # 能力缓存里登记一个多模态 GGUF（真机需补 mmproj 后探测）
    import time
    container.db.execute(
        "INSERT OR REPLACE INTO model_capabilities(id,service_kind,model_name,vision_image,"
        " vision_video,pure_text,multi_image,params_json,probe_source,probed_at,note) "
        "VALUES('cap-mm','llama_cpp','qwen2.5vl-3b-q4.gguf',1,0,0,1,'{}','/props',?,'有 mmproj')",
        (time.time(),))
    r = service_apply.apply(container.db, service_id=sid,
                            model_name="qwen2.5vl-3b-q4.gguf")
    assert r["ok"] and r["adapter"] == "llama_server"
    assert r["source_id"] == "llama_cpp:qwen2.5vl-3b-q4.gguf"
    assert r["source_kind"] == "llama_cpp"


def test_empty_model_id_provider_no_longer_falsely_matches():
    """v26 修复：空 model_id 的 Provider 不能把 7B 也标成已注册。"""
    container.init()
    _service()
    container.provider_registry.create({
        "name": "手写空模型", "kind": "vision", "adapter": "ollama",
        "base_url": "http://127.0.0.1:11434", "model_id": "",
        "capabilities": {"vision_image": True}})
    src = model_sources.list_sources(container.db, {})
    for name in ("qwen2.5vl:3b", "qwen2.5vl:7b"):
        item = next(x for x in src["items"] if x["model_id"] == name)
        assert item["needs_provider"] is True, name
        assert item["provider_id"] is None


def test_run_vision_uses_selected_source_model(monkeypatch):
    """请求体 model 以 ② 所选为准，不被 Provider 配置里的别名悄悄改写。"""
    container.init()
    sid = _service()
    r = service_apply.apply(container.db, service_id=sid, model_name="qwen2.5vl:3b")
    container.db.execute("UPDATE providers SET model_id='另一个别名' WHERE id=?",
                         (r["provider_id"],))
    # 让来源清单仍匹配该 Provider（模拟配置漂移的中间态），但 ② 选中的模型名不同
    real = model_sources.resolve
    def patched(db, source_id, manifests=None):
        x = real(db, source_id, manifests)
        if x:
            x = {**x, "model_id": "qwen2.5vl:3b-选中值",
                 "needs_provider": False, "provider_id": r["provider_id"]}
        return x
    monkeypatch.setattr(model_sources, "resolve", patched)
    p = data_dir() / "objects" / "apply.png"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(PNG)
    t = FakeTransport()
    out = provider_vision.run_vision(container.db, container.provider_registry,
                                     source_id="ollama:qwen2.5vl:3b",
                                     image_paths=[str(p)], transport=t)
    assert out["ok"] and out["text"] == "描述文本"
    assert t.calls[0][1]["model"] == "qwen2.5vl:3b-选中值"


def test_structured_errors_and_unapply_protection():
    container.init()
    sid = _service()
    assert service_apply.apply(container.db, service_id="nope",
                               model_name="qwen2.5vl:3b")["error_code"] == "SERVICE_NOT_FOUND"
    assert service_apply.apply(container.db, service_id=sid,
                               model_name="未探测模型")["error_code"] == "MODEL_NOT_PROBED"
    _service("ollama", "", sid="local-ollama-empty")
    assert service_apply.apply(container.db, service_id="local-ollama-empty",
                               model_name="qwen2.5vl:3b")["error_code"] == \
        "SERVICE_ENDPOINT_EMPTY"
    manual = container.provider_registry.create({
        "name": "手工", "kind": "vision", "adapter": "ollama",
        "base_url": "http://127.0.0.1:11434", "model_id": "qwen2.5vl:3b"})
    assert service_apply.unapply(container.db, service_id=sid,
                                 provider_id=manual)["error_code"] == "NOT_APPLIED_PROVIDER"
    assert service_apply.unapply(container.db, service_id=sid,
                                 provider_id="none")["error_code"] == "PROVIDER_NOT_FOUND"
    assert container.db.query("SELECT COUNT(*) AS c FROM providers")[0]["c"] == 1


def test_unapply_restores_needs_provider():
    container.init()
    sid = _service()
    r = service_apply.apply(container.db, service_id=sid, model_name="qwen2.5vl:3b")
    assert service_apply.list_applied(container.db)["total"] == 1
    u = service_apply.unapply(container.db, service_id=sid,
                              provider_id=r["provider_id"])
    assert u["ok"] and u["removed"] and u["model_name"] == "qwen2.5vl:3b"
    assert "重新标为" in u["note"]
    assert service_apply.list_applied(container.db)["total"] == 0
    src = model_sources.list_sources(container.db, {})
    assert next(x for x in src["items"] if x["id"] == "ollama:qwen2.5vl:3b")[
        "needs_provider"] is True


def test_api_smoke_and_no_plaintext_key():
    container.init()
    sid = _service()
    with TestClient(create_app()) as c:
        ls = c.get("/api/services").json()
        assert "applied" in ls and ls["applied"]["total"] == 0
        r = c.post(f"/api/services/{sid}/apply",
                   json={"model_name": "qwen2.5vl:3b", "api_key": "SUPER-SECRET-KEY"})
        d = r.json()
        assert r.status_code == 200 and d["created"] and d["appears_in_vision_sources"]
        assert c.get("/api/services/applied").json()["total"] == 1
        assert c.get(f"/api/services/applied?service_id={sid}").json()["total"] == 1
        assert c.post(f"/api/services/{sid}/apply",
                      json={"model_name": "qwen2.5vl:3b"}).json()["created"] is False
        assert c.post("/api/services/nope/apply",
                      json={"model_name": "qwen2.5vl:3b"}).status_code == 404
        assert c.post(f"/api/services/{sid}/apply",
                      json={"model_name": "未探测"}).status_code == 404
        providers = c.get("/api/providers").json()
        assert len(providers) == 1 and providers[0]["api_key"] == "****"
        exported = json.dumps(c.get("/api/providers/export").json(), ensure_ascii=False)
        assert "SUPER-SECRET-KEY" not in exported
        s = c.get("/api/model-sources").json()
        assert next(x for x in s["items"] if x["id"] == "ollama:qwen2.5vl:3b")[
            "needs_provider"] is False
        assert c.delete(f"/api/services/{sid}/apply/{d['provider_id']}").json()["removed"]
        assert c.get("/api/services/applied").json()["total"] == 0
