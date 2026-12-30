import hashlib

from fastapi.testclient import TestClient

from app.main import create_app

PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"0" * 64


def test_upload_and_dedup(tmp_path, monkeypatch):
    monkeypatch.setenv("CW_DATA_DIR", str(tmp_path))
    with TestClient(create_app()) as client:
        r1 = client.post("/api/uploads",
                         files=[("files", ("a.png", PNG_BYTES, "image/png"))])
        assert r1.status_code == 200
        item = r1.json()[0]
        assert item["existed"] is False
        assert item["hash"] == hashlib.sha256(PNG_BYTES).hexdigest()

        r2 = client.post("/api/uploads",
                         files=[("files", ("b.png", PNG_BYTES, "image/png"))])
        assert r2.json()[0]["existed"] is True


def test_create_task_with_hashes(tmp_path, monkeypatch):
    monkeypatch.setenv("CW_DATA_DIR", str(tmp_path))
    with TestClient(create_app()) as client:
        up = client.post("/api/uploads",
                         files=[("files", ("a.png", PNG_BYTES, "image/png"))]).json()[0]
        q = client.post("/api/queues", json={"name": "q"}).json()
        r = client.post("/api/tasks", json={
            "queue_id": q["id"], "model_id": "mock-fast",
            "image_hashes": [up["hash"]]})
        assert r.status_code == 200
        task = client.get(f"/api/tasks/{r.json()['task_id']}").json()
        from app.core.paths import data_dir
        expected = str(data_dir() / "objects" / up["hash"][:2] / up["hash"])
        assert task["items"][0]["source_ref"] == expected


def test_reject_unsupported_type(tmp_path, monkeypatch):
    monkeypatch.setenv("CW_DATA_DIR", str(tmp_path))
    with TestClient(create_app()) as client:
        r = client.post("/api/uploads",
                        files=[("files", ("a.txt", b"hello", "text/plain"))])
        assert r.status_code == 400
