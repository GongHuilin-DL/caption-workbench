"""v22 用户新增需求 1（50 套主题 + 自定义主题）与需求 2（WSL Ubuntu 本机安装检测）契约锁。

前端主题注册表用静态断言（TS 源码）核对数量与变量口径；
本机安装探测用注入式 runner / 白名单路径，不真的启停进程、不扫描网络。
"""
from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.container import container
from app.main import create_app
from app.services import local_installs as li

WEB = Path(__file__).resolve().parents[2] / "web"
VARS = ["--cw-bg", "--cw-surface", "--cw-text", "--cw-text-muted",
        "--cw-primary", "--cw-border", "--cw-danger", "--cw-warning"]


def _theme_body(name="我的暗色", is_dark=True, **overrides):
    vars_ = {"--cw-bg": "#101014", "--cw-surface": "#18181c",
             "--cw-text": "#e5e5ea", "--cw-text-muted": "#8e8e93",
             "--cw-primary": "#63e2b7", "--cw-border": "#2c2c32",
             "--cw-danger": "#e88080", "--cw-warning": "#f2c97d"}
    vars_.update(overrides)
    return {"name": name, "isDark": is_dark, "vars": vars_}


# ---------- 需求 1：内置主题数量与变量口径 ----------

def test_theme_registry_has_50_builtin_themes():
    src = (WEB / "src/theme/themes.ts").read_text(encoding="utf-8")
    assert "PALETTES" in src and src.count("{ id: '") >= 24      # 24 色系
    assert "darkVars" in src and "lightVars" in src
    assert "registerCustomThemes" in src and "COLOR_RE" in src
    assert "'--cw-bg'" in src and "'--cw-warning'" in src
    assert "export const THEME_VARS" in src
    assert "BUILTIN_THEME_IDS" in src
    # 24 色系 × 暗/亮 48 + 2 默认 + 2 特色 = 52
    assert "builtin_count" in (WEB / "src/views/ThemesView.vue").read_text(encoding="utf-8")


def test_theme_view_has_custom_editor_and_import_export():
    src = (WEB / "src/views/ThemesView.vue").read_text(encoding="utf-8")
    for key in ("openNew", "openEdit", "cloneTheme", "exportCustom", "onImportFile",
                "api.createTheme", "api.updateTheme", "api.deleteTheme",
                "api.importThemes", "themeStore.loadCustom"):
        assert key in src, key


def test_theme_store_syncs_settings():
    src = (WEB / "src/stores/theme.ts").read_text(encoding="utf-8")
    assert "registerCustomThemes" in src
    assert "general: { theme_id: id }" in src


# ---------- 需求 1：主题 CRUD API ----------

def test_theme_crud_roundtrip():
    with TestClient(create_app()) as c:
        assert c.get("/api/themes").json()["builtin_count"] == 52
        r = c.post("/api/themes", json=_theme_body("午夜工作室"))
        assert r.status_code == 200
        tid = r.json()["id"]
        assert tid.startswith("custom-")
        assert r.json()["isDark"] is True
        assert set(r.json()["vars"]) == set(VARS)
        assert c.get("/api/themes").json()["items"][0]["id"] == tid
        r2 = c.put(f"/api/themes/{tid}", json=_theme_body("午夜工作室 v2", False,
                                                          **{"--cw-primary": "#ff8800"}))
        assert r2.json()["name"] == "午夜工作室 v2"
        assert r2.json()["isDark"] is False
        assert r2.json()["vars"]["--cw-primary"] == "#ff8800"
        assert c.delete(f"/api/themes/{tid}").json() == {"deleted": tid}
        assert c.delete(f"/api/themes/{tid}").status_code == 404


@pytest.mark.parametrize("bad,code", [
    ({"name": ""}, 400),                                          # 空名
    ({"vars": {"--cw-bg": "red; background:url(http://x)"}}, 400),  # CSS 注入
    ({"vars": {"--evil": "#ffffff"}}, 400),                       # 未知变量
    ({"id": "builtin-1"}, 400),                                    # 非 custom- 前缀
])
def test_theme_validation_rejects_bad_input(bad, code):
    body = _theme_body()
    body.update(bad)
    with TestClient(create_app()) as c:
        assert c.post("/api/themes", json=body).status_code == code


def test_theme_import_dedupe():
    with TestClient(create_app()) as c:
        body = _theme_body("导入主题")
        body["id"] = "custom-import-1"
        r = c.post("/api/themes/import", json={"items": [body, body, {"name": "坏"}]})
        assert r.json()["created"] == ["custom-import-1"]
        assert len(r.json()["skipped"]) == 2


def test_theme_is_dark_column_persisted(tmp_path):
    container.init(tmp_path)
    container.db.execute(
        "INSERT INTO themes(id,name,css_json,builtin,is_dark,updated_at) "
        "VALUES('custom-x','x','{}',0,0,0)")
    r = container.db.query("SELECT is_dark FROM themes WHERE id='custom-x'")
    assert r[0]["is_dark"] == 0


# ---------- 需求 2：本机安装检测 ----------

def test_detect_installs_uses_whitelisted_paths(tmp_path, monkeypatch):
    container.init(tmp_path)
    fake = tmp_path / "ollama"
    fake.write_text("#!/bin/sh\necho 'ollama version 0.5.7'\n")
    fake.chmod(0o755)
    monkeypatch.setattr(li, "_port_open", lambda port, host="127.0.0.1", timeout=0.25: False)
    monkeypatch.setattr(li.shutil, "which", lambda name: None)
    r = li.detect_installs(container.settings, container.db,
                           runner=lambda args: "ollama version 0.5.7\n",
                           extra_paths={"ollama": [str(fake)]})
    assert r["enabled"] is True and len(r["items"]) == 2
    o = [x for x in r["items"] if x["kind"] == "ollama"][0]
    assert o["host_context"] == "wsl_local" and o["binary_path"] == str(fake)
    assert "0.5.7" in o["version"] and o["running"] is False
    assert o["health"] == "installed" and o["start_command"].endswith("serve")
    assert "Windows" in r["boundary"] or "Win11" in r["boundary"]
    # 落表可查
    rows = li.list_installs(container.db)
    assert any(x["id"] == "install-wsl-ollama" for x in rows)


def test_detect_installs_can_be_disabled(tmp_path):
    container.init(tmp_path)
    container.settings.update({"services": {"local_probe": {"enabled": False}}})
    r = li.detect_installs(container.settings, container.db)
    assert r["enabled"] is False and r["items"] == []


def test_detect_installs_running_state(tmp_path, monkeypatch):
    container.init(tmp_path)
    monkeypatch.setattr(li, "_port_open", lambda port, host="127.0.0.1", timeout=0.25:
                        port == 11434)
    monkeypatch.setattr(li, "_find_binary", lambda kind, extra=None: Path("/usr/bin/ollama"))
    monkeypatch.setattr(li, "_version", lambda *a, **k: "ollama 0.5.7")
    r = li.detect_installs(container.settings, container.db)
    o = [x for x in r["items"] if x["kind"] == "ollama"][0]
    assert o["health"] == "running" and o["running"] is True
    assert o["endpoint"] == "http://127.0.0.1:11434"


def test_model_path_whitelist(tmp_path):
    container.init(tmp_path)
    good = tmp_path / "m.gguf"
    good.write_bytes(b"x")
    assert li.validate_model_path(str(good), container.settings)[0] is True
    bad = tmp_path / "m.exe"
    bad.write_bytes(b"x")
    assert li.validate_model_path(str(bad), container.settings)[0] is False
    assert li.validate_model_path("/tmp/not-exist.gguf", container.settings)[0] is False


def test_managed_start_requires_managed_mode(tmp_path, monkeypatch):
    container.init(tmp_path)
    fake = tmp_path / "ollama"
    fake.write_text("#!/bin/sh\n")
    monkeypatch.setattr(li, "_port_open", lambda *a, **k: False)
    monkeypatch.setattr(li, "_find_binary", lambda kind, extra=None: fake)
    li.detect_installs(container.settings, container.db)
    r = li.start_install(container.db, container.settings, "install-wsl-ollama")
    assert r["ok"] is False and "系统接管" in r["reason"]
    # 切 managed 后允许受控启动（注入 runner，不真起进程）
    container.db.execute(
        "INSERT INTO local_services(id,kind,endpoint,manage_mode,health) "
        "VALUES('local-ollama','ollama','http://127.0.0.1:11434','managed','ok')")
    r = li.start_install(container.db, container.settings, "install-wsl-ollama",
                         runner=lambda args: 4242)
    assert r["ok"] is True and r["pid"] == 4242
    assert r["command"].endswith(" serve")
    assert li._pid_file("install-wsl-ollama").read_text() == "4242"
    rows = container.db.query("SELECT running FROM service_installs WHERE id=?",
                              ("install-wsl-ollama",))
    assert rows[0]["running"] == 1
    killed = []
    r2 = li.stop_install(container.db, "install-wsl-ollama", killer=killed.append)
    assert r2["ok"] is True and killed == [4242]
    assert not li._pid_file("install-wsl-ollama").exists()


def test_start_install_rejects_windows_context_and_running(tmp_path):
    container.init(tmp_path)
    container.db.execute(
        "INSERT INTO service_installs(id,kind,host_context,running,health,detected_at) "
        "VALUES('install-win','ollama','windows_http',1,'running',0)")
    r = li.start_install(container.db, container.settings, "install-win")
    assert r["ok"] is False and "Win11" in r["reason"]


# ---------- 需求 2：API 冒烟 ----------

def test_services_probe_also_detects_wsl_installs(tmp_path):
    with TestClient(create_app()) as c:
        r = c.post("/api/services/probe")
        assert r.status_code == 200
        body = r.json()
        assert "services" in body and "installs" in body
        assert body["installs"]["enabled"] is True
        assert len(body["installs"]["items"]) == 2
        assert all(x["host_context"] == "wsl_local" for x in body["installs"]["items"])
        assert c.get("/api/services").json()["installs"]["items"]
        assert c.get("/api/services/installs").json()["items"]


def test_services_view_has_install_card():
    src = (WEB / "src/views/ServicesView.vue").read_text(encoding="utf-8")
    # v27：口径改为「当前运行环境」（Win 探 Win、Linux 探 Linux），标题不再写死 WSL
    assert "本机安装检测" in src and "runtimeLabel" in src
    for key in ("probeInstalls", "api.probeInstalls", "api.startInstall", "api.stopInstall"):
        assert key in src, key
