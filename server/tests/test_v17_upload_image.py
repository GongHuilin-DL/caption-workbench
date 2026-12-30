"""v17 回归：批量上传不再被单次上限挡住 + 条目详情展示原图/缺失提示。

用户 v15 反馈（v16 同样存在）：
  1. 一次选 23 张图提交 → POST /api/uploads 413；减到 13 张正常。
     根因是 C 级遗留清掉的 uploads.max_files 默认 20，且前端把全部文件
     塞进一个 FormData。修复：默认放宽到 200 + 前端按 max_files 自动分片
     （每批 ≤20），既保留 413 语义也不限制一次选图总数。
  2. 任务/历史页点进条目详情看不到推理的图片。修复：新增只读
     /api/items/{id}/image(-status) 端点（白名单与创建任务一致），
     ItemDetailView 展示原图，文件不存在时给出明确提示。
"""
import io
import time
import uuid
from pathlib import Path

from fastapi.testclient import TestClient
from PIL import Image

from app.core.container import container
from app.core.settings import DEFAULTS
from app.main import create_app

ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / "web"


def png_bytes(color=(200, 30, 40)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (32, 24), color).save(buf, "PNG")
    return buf.getvalue()


# ---------------------------------------------------------------------------
# 1. 批量上传
# ---------------------------------------------------------------------------

def test_upload_23_files_in_one_request_succeeds(tmp_path, monkeypatch):
    """23 张一次性 POST 不再 413（原默认 20 会挡）。"""
    monkeypatch.setenv("CW_DATA_DIR", str(tmp_path))
    with TestClient(create_app()) as c:
        files = [("files", (f"p{i}.png", png_bytes((i, 30, 40)), "image/png"))
                 for i in range(23)]
        r = c.post("/api/uploads", files=files)
        assert r.status_code == 200, r.text
        assert len(r.json()) == 23
        assert all(x["hash"] for x in r.json())


def test_upload_limit_still_enforced_when_configured(tmp_path, monkeypatch):
    """413 语义保留：显式把 max_files 配小，单批超量仍拒绝且文案可读。"""
    monkeypatch.setenv("CW_DATA_DIR", str(tmp_path))
    with TestClient(create_app()) as c:
        container.settings.update({"uploads": {"max_files": 5}})
        r = c.post("/api/uploads", files=[
            ("files", (f"p{i}.png", png_bytes((i, 1, 1)), "image/png"))
            for i in range(6)])
        assert r.status_code == 413
        assert "最多上传 5" in r.json()["detail"]


def test_upload_limit_zero_is_not_silently_defaulted(tmp_path, monkeypatch):
    """v17 显式 None 判定：配 0 按 0 处理，不被 `or` 悄悄回默认 200。"""
    monkeypatch.setenv("CW_DATA_DIR", str(tmp_path))
    with TestClient(create_app()) as c:
        container.settings.update({"uploads": {"max_files": 0}})
        r = c.post("/api/uploads", files=[("files", ("a.png", png_bytes(), "image/png"))])
        assert r.status_code == 413
        assert "最多上传 0" in r.json()["detail"]


def test_default_upload_limit_is_200():
    assert DEFAULTS["uploads"]["max_files"] == 200
    assert DEFAULTS["uploads"]["max_file_mb"] == 50


def test_frontend_upload_chunks_by_limit():
    src = (WEB / "src" / "api" / "client.ts").read_text()
    assert "uploadFiles: async" in src
    assert "uploads?.max_files" in src and "Math.min" in src
    assert "for (let i = 0; i < files.length; i += limit)" in src
    assert "out.push(...(await http.postForm" in src
    assert "itemImageUrl" in src and "getItemImageStatus" in src


def test_settings_page_exposes_upload_limits():
    src = (WEB / "src" / "views" / "SettingsView.vue").read_text()
    assert "NInputNumber" in src
    assert "store.settings.uploads.max_files" in src
    assert "store.settings.uploads.max_file_mb" in src
    assert "uploads: {" in src
    store = (WEB / "src" / "stores" / "app.ts").read_text()
    assert "this.settings.uploads" in store


# ---------------------------------------------------------------------------
# 2. 条目原图
# ---------------------------------------------------------------------------

def _task_with_image(c, png: bytes) -> str:
    up = c.post("/api/uploads", files=[
        ("files", ("a.png", png, "image/png"))]).json()[0]
    q = c.post("/api/queues", json={"name": "q"}).json()
    r = c.post("/api/tasks", json={"queue_id": q["id"], "model_id": "mock-fast",
                                   "image_hashes": [up["hash"]]})
    assert r.status_code == 200
    return c.get(f"/api/tasks/{r.json()['task_id']}").json()["items"][0]["id"]


def test_item_image_status_and_bytes(tmp_path, monkeypatch):
    monkeypatch.setenv("CW_DATA_DIR", str(tmp_path))
    png = png_bytes()
    with TestClient(create_app()) as c:
        iid = _task_with_image(c, png)
        s = c.get(f"/api/items/{iid}/image-status").json()
        assert s["available"] is True
        assert s["filename"].endswith(".png") or s["filename"]
        assert s["size_bytes"] == len(png)
        assert s["media_type"] == "image/png"
        assert s["url"] == f"/api/items/{iid}/image"
        assert s["thumb_url"].endswith("?thumb=1")
        r = c.get(f"/api/items/{iid}/image")
        assert r.status_code == 200
        assert r.content == png
        assert r.headers["content-type"].startswith("image/png")
        assert "max-age" in r.headers.get("cache-control", "")


def test_item_image_thumb_request_serves_image(tmp_path, monkeypatch):
    """thumb=1 有缩略图用缩略图，没有则回退原图，两者都必须 200。"""
    monkeypatch.setenv("CW_DATA_DIR", str(tmp_path))
    png = png_bytes()
    with TestClient(create_app()) as c:
        iid = _task_with_image(c, png)
        r = c.get(f"/api/items/{iid}/image?thumb=1")
        assert r.status_code == 200 and r.content
        assert r.headers["content-type"].startswith("image/")
        r2 = c.get(f"/api/items/{iid}/image?thumb=0")
        assert r2.content == png


def test_item_image_missing_file_gives_prompt(tmp_path, monkeypatch):
    """引用计数删文件/断链后，状态与端点都给明确提示而不是空白图。"""
    monkeypatch.setenv("CW_DATA_DIR", str(tmp_path))
    with TestClient(create_app()) as c:
        iid = _task_with_image(c, png_bytes())
        item = c.get(f"/api/items/{iid}").json()["item"]
        Path(item["source_ref"]).unlink()
        s = c.get(f"/api/items/{iid}/image-status").json()
        assert s["available"] is False
        assert "源文件已不存在" in s["reason"]
        r = c.get(f"/api/items/{iid}/image")
        assert r.status_code == 404
        assert "源文件已不存在" in r.json()["detail"]


def test_item_image_outside_whitelist_is_not_served(tmp_path, monkeypatch):
    """只读端点不得变成任意本地文件读取器。"""
    monkeypatch.setenv("CW_DATA_DIR", str(tmp_path))
    with TestClient(create_app()) as c:
        q = c.post("/api/queues", json={"name": "q"}).json()
        now = time.time()
        tid, iid = uuid.uuid4().hex, uuid.uuid4().hex
        container.db.execute(
            "INSERT INTO tasks(id, queue_id, model_id, kind, status, "
            "effective_params_json, created_at, updated_at) "
            "VALUES(?,?,?,?, 'pending', '{}', ?, ?)",
            (tid, q["id"], "mock-fast", "image", now, now))
        container.db.execute(
            "INSERT INTO items(id, task_id, idx, kind, status, source_ref, "
            "created_at, updated_at) VALUES(?,?,0,'image','pending','/etc/hosts',?,?)",
            (iid, tid, now, now))
        s = c.get(f"/api/items/{iid}/image-status").json()
        assert s["available"] is False
        assert "不在允许的目录内" in s["reason"]
        r = c.get(f"/api/items/{iid}/image")
        assert r.status_code == 404


def test_item_image_no_source_ref(tmp_path, monkeypatch):
    monkeypatch.setenv("CW_DATA_DIR", str(tmp_path))
    with TestClient(create_app()) as c:
        q = c.post("/api/queues", json={"name": "q"}).json()
        now = time.time()
        tid, iid = uuid.uuid4().hex, uuid.uuid4().hex
        container.db.execute(
            "INSERT INTO tasks(id, queue_id, model_id, kind, status, "
            "effective_params_json, created_at, updated_at) "
            "VALUES(?,?,?,?, 'pending', '{}', ?, ?)",
            (tid, q["id"], "mock-fast", "image", now, now))
        container.db.execute(
            "INSERT INTO items(id, task_id, idx, kind, status, created_at, updated_at) "
            "VALUES(?,?,0,'image','pending',?,?)", (iid, tid, now, now))
        s = c.get(f"/api/items/{iid}/image-status").json()
        assert s["available"] is False and "没有源图引用" in s["reason"]


def test_symlink_storage_mode_shows_original_image(tmp_path, monkeypatch):
    """符号链接模式下 resolve 后的原文件仍在白名单内 → 可展示；删掉原文件给提示。"""
    root, ext = tmp_path / "data", tmp_path / "external"
    ext.mkdir()
    src = ext / "origin.png"
    src.write_bytes(png_bytes())
    monkeypatch.setenv("CW_DATA_DIR", str(root))
    with TestClient(create_app()) as c:
        container.settings.update({"paths": {"storage_mode": "symlink",
                                             "allowed_source_dirs": [str(ext)]}})
        q = c.post("/api/queues", json={"name": "q"}).json()
        r = c.post("/api/tasks", json={"queue_id": q["id"], "model_id": "mock-fast",
                                       "image_paths": [str(src)]})
        assert r.status_code == 200, r.text
        iid = c.get(f"/api/tasks/{r.json()['task_id']}").json()["items"][0]["id"]
        s = c.get(f"/api/items/{iid}/image-status").json()
        assert s["available"] is True
        assert c.get(f"/api/items/{iid}/image").status_code == 200
        src.unlink()
        s2 = c.get(f"/api/items/{iid}/image-status").json()
        assert s2["available"] is False and "源文件已不存在" in s2["reason"]


def test_item_detail_view_contract():
    src = (WEB / "src" / "views" / "ItemDetailView.vue").read_text()
    assert "推理原图" in src
    assert "api.itemImageUrl(itemId)" in src
    assert "getItemImageStatus" in src
    assert "image?.available" in src and "image?.reason" in src
    assert "imageFailed" in src and "NAlert" in src  # 缺失提示来自后端 status
