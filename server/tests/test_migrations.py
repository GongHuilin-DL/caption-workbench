import sqlite3

from app.db.runner import migrate

EXPECTED = {
    "queues", "tasks", "items", "images", "prompt_versions", "translations",
    "llm_runs", "model_configs", "app_settings", "themes", "provider_configs",
    "events", "schema_migrations",
    # v20 / I1：003_platform 平台表
    "providers", "provider_secrets", "local_services", "param_fields",
    "param_presets", "mirrors", "download_tasks", "templates",
    "template_versions", "instructions", "generations", "assets",
    "item_assets", "help_registry", "video_segments", "service_installs",
    "param_preset_versions",
    # v24 / I5：007_isolation_lab 隔离实验表
    "model_capabilities", "capability_checks", "benchmark_runs",
    "degradation_events", "regression_cases", "regression_results",
    "isolation_candidates", "benchmark_reports",
    # v25：008_model_sources 工作台四类来源反推记录
    "vision_runs",
}


def test_migrations_create_all_tables(tmp_path):
    conn = sqlite3.connect(tmp_path / "t.db")
    conn.row_factory = sqlite3.Row
    assert migrate(conn) == [1, 2, 3, 4, 5, 6, 7, 8]
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(themes)")}
    assert "is_dark" in cols
    names = {r["name"] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert EXPECTED <= names


def test_migrations_idempotent(tmp_path):
    conn = sqlite3.connect(tmp_path / "t.db")
    conn.row_factory = sqlite3.Row
    migrate(conn)
    assert migrate(conn) == []
