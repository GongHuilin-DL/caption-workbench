"""v23 / I4（WP13 资产画廊、WP22 预设编辑器）契约锁。"""
from __future__ import annotations

import json

from fastapi.testclient import TestClient

from app.core.container import container
from app.core.paths import data_dir
from app.main import create_app
from app.services import asset_gallery, preset_editor


def _item(tmp_path):
    container.init(tmp_path)
    container.db.execute("INSERT INTO queues(id,name,state,created_at,updated_at) "
                         "VALUES('q','q','active',0,0)")
    container.db.execute("INSERT INTO tasks(id,queue_id,model_id,kind,status,"
                         "effective_params_json,created_at,updated_at) "
                         "VALUES('t','q','m','image','completed','{}',0,0)")
    container.db.execute("INSERT INTO items(id,task_id,idx,kind,status,created_at,updated_at) "
                         "VALUES('item-1','t',0,'image','succeeded',0,0)")
    return "item-1"


# ---- WP13 ----

def test_register_asset_recomputes_ref_count(tmp_path):
    iid = _item(tmp_path)
    f = tmp_path / "a.jpg"
    f.write_bytes(b"\xff\xd8\xff" + b"x" * 10)
    a = asset_gallery.register_asset(container.db, item_id=iid, path=str(f),
                                     role="generated")
    assert a["ref_count"] == 1 and a["media_kind"] == "image/jpeg"
    assert a["playable"] is False and a["preview_url"] == f"/api/assets/{a['id']}/preview"
    # 再关联一次同一资产 → 引用计数 2
    container.db.execute("INSERT INTO item_assets(id,item_id,asset_id,role,created_at) "
                         "VALUES('l2',?,?,'translated',0)", (iid, a["id"]))
    assert asset_gallery.recompute_ref_count(container.db, a["id"]) == 2
    g = asset_gallery.gallery(container.db, iid)
    assert g["total"] == 2 and g["by_role"] == {"generated": 1, "translated": 1}


def test_remote_asset_is_redacted_and_playable(tmp_path):
    iid = _item(tmp_path)
    a = asset_gallery.register_asset(
        container.db, item_id=iid,
        remote_url="https://cdn.example.com/clip.mp4?token=SECRET", role="generated")
    assert "SECRET" not in (a.get("path") or "")
    assert a["kind"] == "remote_url" and a["playable"] is True
    assert a["preview_url"] is None
    assert asset_gallery.preview_path(container.db, a["id"])[0] is None


def test_preview_path_respects_allowlist(tmp_path):
    iid = _item(tmp_path)
    good = data_dir() / "gen.png"
    good.parent.mkdir(parents=True, exist_ok=True)
    good.write_bytes(b"\x89PNG\r\n\x1a\n")
    a = asset_gallery.register_asset(container.db, item_id=iid, path=str(good))
    p, media = asset_gallery.preview_path(container.db, a["id"], container.settings)
    assert p == good.resolve() and media == "image/png"
    outside = tmp_path.parent / "outside.png"
    outside.write_bytes(b"\x89PNG\r\n\x1a\n")
    b = asset_gallery.register_asset(container.db, item_id=iid, path=str(outside))
    p2, reason = asset_gallery.preview_path(container.db, b["id"], container.settings)
    assert p2 is None and "白名单" in reason or "允许" in reason


def test_attach_generation_to_version(tmp_path):
    iid = _item(tmp_path)
    r = asset_gallery.attach_generation_to_version(
        container.db, item_id=iid, generation_id="g1", text="生成结果",
        asset_ids=["a1"])
    assert r["version_no"] == 1
    rows = container.db.query("SELECT * FROM prompt_versions WHERE item_id=?", (iid,))
    assert rows[0]["generation_id"] == "g1"
    assert json.loads(rows[0]["assets_json"]) == ["a1"]
    assert rows[0]["is_current"] == 1
    assert container.db.query("SELECT current_version_id FROM items WHERE id=?",
                              (iid,))[0]["current_version_id"] == rows[0]["id"]


def test_register_local_file_creates_asset_and_snapshot(tmp_path):
    iid = _item(tmp_path)
    f = data_dir() / "out.mp4"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_bytes(b"fake-mp4")
    r = asset_gallery.register_local_file(container.db, str(f), item_id=iid,
                                          generation_id="g2", sha256="abc")
    assert r["ok"] and r["asset"]["sha256"] == "abc"
    assert r["version"]["assets"] == [r["asset"]["id"]]
    assert asset_gallery.gallery(container.db, iid)["by_role"] == {"generated": 1}


def test_assets_api(tmp_path):
    with TestClient(create_app()) as c:
        # 无条目时 404
        assert c.get("/api/items/none/assets").status_code == 404
        assert c.get("/api/assets/none").status_code == 404
        assert c.post("/api/assets", json={"item_id": "none"}).status_code == 404
        assert c.get("/api/assets/none/preview").status_code == 404


# ---- WP22 预设编辑器 ----

def test_presets_seeded_and_scoped(tmp_path):
    _item(tmp_path)
    p = preset_editor.list_presets(container.db)
    assert p["total"] == 4
    assert all(x["builtin"] == 1 for x in p["items"])
    safe = preset_editor.list_presets(container.db, scope_family="shot_motion")
    assert [x["id"] for x in safe["items"]] >= ["preset-8gb-safe"]
    tag = preset_editor.list_presets(container.db, scope_family="tag_sd")
    assert "preset-tag-sd" in [x["id"] for x in tag["items"]]
    assert "preset-8gb-safe" not in [x["id"] for x in tag["items"]]
    b = preset_editor.get(container.db, "preset-8gb-safe")
    assert b["params_json"]["max_pixels"] == 401408
    assert b["scope_json"]["task_type"] == ["t2v", "i2v"]


def test_preset_save_edit_apply_restore(tmp_path):
    _item(tmp_path)
    container.db.execute(
        "INSERT INTO model_configs(model_id,manifest_version,enabled,user_params_json,"
        " state,updated_at) VALUES('m','1.0.0',1,'{\"seed\":7}','unloaded',0)")
    r = preset_editor.save_as(container.db, source_id="preset-balanced", name="我的预设")
    assert r["ok"] and r["preset"]["builtin"] == 0
    pid = r["preset"]["id"]
    assert r["preset"]["origin_builtin_id"] == "preset-balanced"
    assert preset_editor.save_as(container.db, source_id="preset-balanced",
                                 name="我的预设")["error_code"] == "NAME_EXISTS"
    e = preset_editor.edit(container.db, pid, {"params_json": {"max_new_tokens": 256},
                                               "description": "短一点"})
    assert e["ok"] and e["preset"]["version"] == 2
    assert e["preset"]["params_json"]["max_new_tokens"] == 256
    assert e["snapshots"]["total"] == 1
    a = preset_editor.apply(container.db, pid, model_id="m")
    assert a["ok"] and a["params"]["max_new_tokens"] == 256
    assert a["effective"]["seed"] == 7       # 用户层优先
    rest = preset_editor.restore(container.db, pid, 1)
    assert rest["ok"] and rest["preset"]["params_json"]["max_new_tokens"] == 512
    assert rest["preset"]["version"] == 3
    assert rest["snapshots"]["total"] == 2     # 还原前也写一份快照


def test_builtin_preset_is_readonly(tmp_path):
    _item(tmp_path)
    r = preset_editor.edit(container.db, "preset-balanced", {"description": "改"})
    assert r["error_code"] == "BUILTIN_READONLY"
    assert "另存" in r["error_message"]


def test_presets_api():
    with TestClient(create_app()) as c:
        assert c.get("/api/presets").json()["total"] == 4
        assert c.get("/api/presets/preset-8gb-safe").json()["versions"] == []
        assert c.put("/api/presets/preset-balanced",
                     json={"patch": {"description": "x"}}).status_code == 400
        assert c.post("/api/presets/save-as", json={"source_id": "preset-balanced",
                                                     "name": "重复名"}).status_code == 200
        assert c.post("/api/presets/save-as", json={"source_id": "preset-balanced",
                                                     "name": "重复名"}).status_code == 409
        assert c.post("/api/presets/preset-balanced/apply", json={}).status_code == 200
