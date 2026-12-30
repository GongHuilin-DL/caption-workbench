"""v23 / I4（WP11、WP12、WP22）生成状态机契约锁。

异步 adapter 一律注入桩，不触网、不真的提交云任务。
"""
from __future__ import annotations

import json
import time

from fastapi.testclient import TestClient

from app.core.container import container
from app.main import create_app
from app.providers.adapters.async_task import (
    ASYNC_HEADER,
    POLL_INTERVAL_S,
    RESULT_TTL_S,
    expires_at,
    make_async_adapter,
    redact_url,
)
from app.providers.capabilities import ProviderResult, ProviderSpec
from app.services import generation_service as gs


def _make_item(tmp_path, *, with_version=True):
    container.init(tmp_path)
    qid, tid, iid = "q", "t", "item-1"
    container.db.execute("INSERT INTO queues(id,name,state,created_at,updated_at) "
                         "VALUES(?, 'q','active',0,0)", (qid,))
    container.db.execute("INSERT INTO tasks(id,queue_id,model_id,kind,status,"
                         "effective_params_json,created_at,updated_at) "
                         "VALUES(?,?,?, 'image','completed','{}',0,0)",
                         (tid, qid, "qwen25-vl-3b-awq"))
    container.db.execute("INSERT INTO items(id,task_id,idx,kind,status,created_at,updated_at) "
                         "VALUES(?,?,0,'image','succeeded',0,0)", (iid, tid))
    if with_version:
        container.db.execute(
            "INSERT INTO prompt_versions(id,item_id,version_no,origin,text_zh,raw,"
            " params_json,is_current,created_at) VALUES(?,?,1,'inference',?,?,?,1,0)",
            ("v1", iid, "一只橘猫趴在窗台上", "一只橘猫趴在窗台上",
             json.dumps({"subject": "一只橘猫"})))
        container.db.execute("UPDATE items SET current_version_id='v1' WHERE id=?", (iid,))
    return iid


class FakeAsync:
    def __init__(self, task_id="task-abc", statuses=None, urls=None):
        self.name = "async_task"
        self.task_id = task_id
        self.statuses = list(statuses or ["PENDING", "SUCCEEDED"])
        self.urls = urls or ["https://cdn.example.com/a.png?token=SECRET"]
        self.submits = 0
        self.polls = 0
        self.last_headers = None

    def submit(self, prompt, params, api_key=None):
        self.submits += 1
        self.last_headers = ASYNC_HEADER
        return ProviderResult(True, {"task_id": self.task_id,
                                     "submitted_at": time.time(),
                                     "expires_at": expires_at(),
                                     "async_header": ASYNC_HEADER,
                                     "endpoint_hint": "https://dashscope.example/api"})

    def poll(self, task_id, api_key=None):
        self.polls += 1
        st = self.statuses.pop(0) if self.statuses else "SUCCEEDED"
        return ProviderResult(True, {"task_status": st,
                                     "urls": self.urls if st == "SUCCEEDED" else [],
                                     "raw_urls_redacted": [redact_url(u) for u in self.urls],
                                     "expires_at": expires_at()})


# ---- WP11 来源选择器 / 状态机 ----

def test_source_selector_and_resolve(tmp_path):
    iid = _make_item(tmp_path)
    s = gs.source_selector(container.db, iid)
    assert s["layers"] == ["raw", "normalized", "rendered", "user_edits"]
    assert s["default_version_id"] == "v1"
    assert s["versions"][0]["layers"] == ["raw", "normalized", "rendered"]
    for layer in s["layers"]:
        r = gs.resolve_source(container.db, iid, layer)
        assert r["ok"] and r["text"]
    assert gs.resolve_source(container.db, iid, "magic")["error_code"] == "INVALID_LAYER"


def test_status_machine_rejects_illegal_transition(tmp_path):
    _make_item(tmp_path)
    gid = gs.new_generation(container.db, kind="copy", item_id="item-1")
    assert gs._set_status(container.db, gid, "running")
    assert gs._set_status(container.db, gid, "succeeded")
    assert not gs._set_status(container.db, gid, "running")   # 终态回退被拒
    assert gs._gen(container.db, gid)["status"] == "succeeded"


def test_copy_generation_links_back_to_item(tmp_path):
    iid = _make_item(tmp_path)
    r = gs.copy_generation(container.db, item_id=iid, layer="rendered")
    assert r["ok"] and r["text"] == "一只橘猫趴在窗台上"
    g = gs._gen(container.db, r["generation_id"])
    assert g["status"] == "succeeded" and g["item_id"] == iid
    assert g["output_text"] == r["text"]
    assert r["version"]["version_no"] == 2
    rows = container.db.query("SELECT * FROM prompt_versions WHERE generation_id=?",
                              (r["generation_id"],))
    assert len(rows) == 1 and rows[0]["origin"] == "generation"
    assert container.db.query("SELECT current_version_id FROM items WHERE id=?",
                              (iid,))[0]["current_version_id"] == rows[0]["id"]


def test_translate_and_llm_degrade_but_still_link(tmp_path):
    iid = _make_item(tmp_path)
    t = gs.translate_generation(container.db, container.provider_registry,
                                item_id=iid, target_lang="en")
    # 无云翻译 Key 且无 LLM → failed（结构化，不抛异常）
    assert t["generation_id"] and "error_code" in t
    llm = gs.llm_generation(container.db, container.provider_registry,
                          item_id=iid, instruction_key="polish")
    assert llm["ok"] is True and llm["degraded"] is True
    assert llm["text"] == "一只橘猫趴在窗台上"
    assert llm["version"]                     # 降级结果仍关联回条目


def test_new_generation_policy_validation(tmp_path):
    _make_item(tmp_path)
    gid = gs.new_generation(container.db, kind="async_gen", storage_policy="bad")
    assert gs._gen(container.db, gid)["storage_policy"] == "always_local"
    assert gs.STORAGE_POLICIES == ("always_local", "url_only",
                                   "url_then_local", "auto")


# ---- WP12 异步 adapter 契约 ----

def test_async_adapter_header_and_url_redaction():
    spec = ProviderSpec(id="p", name="万相", kind="video_gen", adapter="async_task",
                        base_url="https://dashscope.example.com/api/v1",
                        model_id="wan2.2-t2v")
    a = make_async_adapter(spec)
    assert a is not None and a.name == "async_task"
    url, body, headers = a.build_submit_request("一只猫", {"size": "1280*720"})
    assert headers["X-DashScope-Async"] == "enable"
    assert body["model"] == "wan2.2-t2v" and body["input"]["prompt"] == "一只猫"
    assert "SECRET" not in redact_url("https://cdn.x/a.png?token=SECRET&sig=1")
    assert redact_url("https://user:pass@host:port/p") == "https://host:port/p"
    assert RESULT_TTL_S == 86400 and POLL_INTERVAL_S == 15
    assert a.chat([], {}).error_code == "UNSUPPORTED"


def test_comfyui_adapter_registered():
    spec = ProviderSpec(id="c", name="Comfy", kind="image_gen", adapter="comfyui",
                        base_url="http://127.0.0.1:8188")
    a = make_async_adapter(spec)
    assert a is not None and a.name == "comfyui"
    assert callable(a.submit) and callable(a.poll)
    assert make_async_adapter(ProviderSpec(id="x", name="x", kind="llm",
                                           adapter="openai_compat")) is None


def test_submit_async_no_duplicate(tmp_path):
    iid = _make_item(tmp_path)
    reg = container.provider_registry
    pid = reg.create({"name": "万相", "kind": "video_gen", "adapter": "async_task",
                      "base_url": "https://dashscope.example.com/api/v1",
                      "model_id": "wan2.2-t2v"})
    fake = FakeAsync()
    r1 = gs.submit_async(container.db, reg, item_id=iid, provider_id=pid,
                         prompt="一只猫走向窗台", adapter=fake)
    r2 = gs.submit_async(container.db, reg, item_id=iid, provider_id=pid,
                         prompt="一只猫走向窗台", adapter=fake)
    assert r1["ok"] and r2["reused"] is True
    assert fake.submits == 1
    assert r1["generation_id"] == r2["generation_id"]
    assert r1["async_header"] == ASYNC_HEADER
    g = gs._gen(container.db, r1["generation_id"])
    assert g["remote_task_id"] == "task-abc" and g["poll_interval_s"] == 15
    assert g["expires_at"] - g["created_at"] <= RESULT_TTL_S + 1


def test_poll_interval_guard_and_24h_expiry(tmp_path):
    iid = _make_item(tmp_path)
    reg = container.provider_registry
    pid = reg.create({"name": "万相", "kind": "video_gen", "adapter": "async_task",
                      "base_url": "https://dashscope.example.com/api/v1"})
    fake = FakeAsync(statuses=["PENDING", "SUCCEEDED"])
    r = gs.submit_async(container.db, reg, item_id=iid, provider_id=pid,
                        prompt="p", adapter=fake)
    gid = r["generation_id"]
    now = time.time()
    p1 = gs.poll_generation(container.db, reg, gid, adapter=fake, now=now)
    assert p1["ok"] and p1["running"] is True and fake.polls == 1
    p2 = gs.poll_generation(container.db, reg, gid, adapter=fake, now=now + 5)
    assert p2["skipped"] and p2["seconds_to_next"] == 10
    assert fake.polls == 1                       # 未到 15s 不重复轮询
    p3 = gs.poll_generation(container.db, reg, gid, adapter=fake, now=now + 16)
    assert p3["ok"] and p3["status"] == "SUCCEEDED"
    assert fake.polls == 2
    g = gs._gen(container.db, gid)
    assert g["poll_count"] == 2 and g["status"] == "succeeded"
    assert "SECRET" not in (g["remote_url"] or "")
    assert "SECRET" not in json.dumps(gs.list_generations(container.db, item_id=iid))
    # 已成功的任务不再轮询；结果链接 24h 由 storage_view 判过期
    p4 = gs.poll_generation(container.db, reg, gid, adapter=fake, now=now + RESULT_TTL_S + 10)
    assert p4["skipped"] and p4["status"] == "succeeded"
    sv = gs.storage_view(container.db, gid, now=now + RESULT_TTL_S + 10)
    assert sv["expired"] is True and sv["versions"] and sv["relations_kept"]
    # 未终态 running 任务的 task_id 24h 过期
    gid2 = gs.new_generation(container.db, kind="async_gen", item_id=iid,
                             provider_id=pid)
    gs._set_status(container.db, gid2, "running", remote_task_id="task-old",
                   expires_at=now + 10)
    p5 = gs.poll_generation(container.db, reg, gid2, adapter=fake,
                            now=now + RESULT_TTL_S + 10)
    assert p5["skipped"] and p5["status"] == "expired"
    assert gs._gen(container.db, gid2)["error_code"] == "TASK_EXPIRED"


def test_poll_rejects_missing_remote_task(tmp_path):
    _make_item(tmp_path)
    gid = gs.new_generation(container.db, kind="async_gen", item_id="item-1")
    gs._set_status(container.db, gid, "running")
    r = gs.poll_generation(container.db, None, gid)
    assert r["error_code"] == "NO_REMOTE_TASK"


# ---- WP22 存储策略 / 倒计时 / 转存 ----

def test_storage_view_countdown_expiry_keeps_relations(tmp_path):
    iid = _make_item(tmp_path)
    gid = gs.new_generation(container.db, kind="async_gen", item_id=iid,
                            storage_policy="url_only")
    gs._set_status(container.db, gid, "running", remote_task_id="task-x",
                   expires_at=time.time() + 100)
    gs._set_status(container.db, gid, "succeeded", storage_state="url_only",
                   remote_url="https://cdn.example.com/a.png")
    v = gs.storage_view(container.db, gid)
    assert v["storage_policy"] == "url_only" and 0 < v["seconds_left"] <= 100
    assert v["expired"] is False and v["can_transfer"] is True
    assert v["relations_kept"] is True and v["versions"]  # 条目版本仍在
    future = time.time() + 200
    v2 = gs.storage_view(container.db, gid, now=future)
    assert v2["expired"] is True and v2["storage_state"] == "expired"
    assert v2["versions"] and v2["relations_kept"] is True
    assert gs._gen(container.db, gid)["error_code"] == "URL_EXPIRED"


def test_transfer_now_with_local_file(tmp_path):
    iid = _make_item(tmp_path)
    f = tmp_path / "out.png"
    f.write_bytes(b"\x89PNG\r\n\x1a\n" + b"x" * 20)
    gid = gs.new_generation(container.db, kind="async_gen", item_id=iid,
                            storage_policy="url_then_local")
    gs._set_status(container.db, gid, "running", remote_task_id="task-y",
                   expires_at=time.time() + 1000)
    gs._set_status(container.db, gid, "succeeded", storage_state="url_only",
                   remote_url="https://cdn.example.com/a.png")
    r = gs.transfer_now(container.db, gid, local_path=str(f))
    assert r["ok"] and r["storage_state"] == "local"
    assert r["asset"]["ref_count"] == 1 and r["asset"]["media_kind"] == "image/png"
    assert r["version"]["assets"] == [r["asset"]["id"]]
    assert gs._gen(container.db, gid)["asset_id"] == r["asset"]["id"]


def test_cancel_generation(tmp_path):
    _make_item(tmp_path)
    gid = gs.new_generation(container.db, kind="copy", item_id="item-1")
    gs._set_status(container.db, gid, "running")
    r = gs.cancel_generation(container.db, gid)
    assert r["ok"] and gs._gen(container.db, gid)["status"] == "cancelled"


# ---- API 冒烟 ----

def test_generation_and_help_and_presets_routes():
    with TestClient(create_app()) as c:
        assert c.get("/api/generations/policies").json()["poll_interval_s"] == 15
        assert c.get("/api/generations").json()["policies"] == list(gs.STORAGE_POLICIES)
        assert c.get("/api/help?lang=en").json()["count"] >= 55
        assert c.get("/api/presets").json()["total"] >= 4
        assert c.get("/api/video-templates").json()["total"] == 15
