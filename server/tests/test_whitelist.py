from fastapi.testclient import TestClient

from app.main import create_app


def test_whitelist_rejects_outside(tmp_path, monkeypatch):
    # F73 修复：CW_DATA_DIR 指向子目录，outside 才是真正的白名单外路径
    monkeypatch.setenv("CW_DATA_DIR", str(tmp_path / "cwdata"))
    (tmp_path / "cwdata").mkdir()
    outside = tmp_path / "outside.png"
    outside.write_bytes(b"x")
    with TestClient(create_app()) as client:
        q = client.post("/api/queues", json={"name": "q"}).json()
        r = client.post("/api/tasks", json={
            "queue_id": q["id"], "model_id": "mock-fast",
            "image_paths": [str(outside)]})
        assert r.status_code == 403
        assert "白名单" in r.json()["detail"]


def test_whitelist_allows_data_dir_and_extra(tmp_path, monkeypatch):
    monkeypatch.setenv("CW_DATA_DIR", str(tmp_path / "cwdata"))
    data_root = tmp_path / "cwdata"
    (data_root / "in").mkdir(parents=True)
    inside = data_root / "in" / "ok.png"
    inside.write_bytes(b"x")
    extra_root = tmp_path / "datasets"
    extra_root.mkdir()
    extra = extra_root / "ok2.png"
    extra.write_bytes(b"y")
    with TestClient(create_app()) as client:
        client.put("/api/settings", json={"patch": {
            "paths": {"allowed_source_dirs": [str(extra_root)]}}})
        q = client.post("/api/queues", json={"name": "q"}).json()
        r1 = client.post("/api/tasks", json={
            "queue_id": q["id"], "model_id": "mock-fast", "image_paths": [str(inside)]})
        assert r1.status_code == 200
        r2 = client.post("/api/tasks", json={
            "queue_id": q["id"], "model_id": "mock-fast", "image_paths": [str(extra)]})
        assert r2.status_code == 200
