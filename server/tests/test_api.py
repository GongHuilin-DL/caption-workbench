from fastapi.testclient import TestClient

from app.main import create_app


def test_health(tmp_path, monkeypatch):
    monkeypatch.setenv("CW_DATA_DIR", str(tmp_path))
    with TestClient(create_app()) as client:
        r = client.get("/health")
        assert r.status_code == 200
        body = r.json()
        assert body["ok"] is True
        assert body["db_ready"] is True
        assert body["settings_schema_version"] == 1
        assert body["migrations_applied"] == [1, 2, 3, 4, 5, 6, 7, 8]


def test_settings_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setenv("CW_DATA_DIR", str(tmp_path))
    with TestClient(create_app()) as client:
        r = client.put("/api/settings", json={"patch": {"network": {"proxy": {"mode": "on"}}}})
        assert r.status_code == 200
        assert r.json()["network"]["proxy"]["mode"] == "on"
        assert client.get("/api/settings").json()["network"]["proxy"]["bypass_local"] is True
