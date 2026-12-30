"""v24 / I5（WP15 三轴对照与降级）契约锁。"""
from __future__ import annotations

from fastapi.testclient import TestClient

from app.core.container import container
from app.main import create_app
from app.services import benchmark as bm


def test_candidates_chain_and_recommendations():
    assert list(bm.CANDIDATES) == ["local_3b", "local_7b", "integrated_3b"]
    assert bm.DEGRADATION_CHAIN == ("local_7b", "local_3b", "integrated_3b")
    assert bm.AXES == ("vram", "latency", "quality")
    assert bm.CANDIDATES["integrated_3b"]["runtime"] == "integrated_conda"
    assert bm.CANDIDATES["local_7b"]["runtime"] == "ollama"
    rec = bm.RECOMMENDATIONS
    assert rec["single_concurrency"] is True and rec["max_frames"] == 8
    assert rec["max_pixels"] == 401408 and rec["max_new_tokens"] == 512
    assert "keep_alive=0" in rec["keep_alive"] or "0（用完即卸" in rec["keep_alive"]
    assert "num_gpu" in rec["num_gpu"] and "-ngl" in rec["num_gpu"]
    assert "CPU offload" in rec["offload"]
    assert set(bm.VRAM_SENSITIVE) >= {"max_pixels", "num_beams", "max_new_tokens",
                                      "keep_alive"}


def test_oom_boundary_is_estimate_not_measured():
    b = bm.oom_boundary()
    assert b["estimated"] is True and b["measured"] is False
    assert b["budget_mb"] == 8192 and b["usable_budget_mb"] == 8192 * 0.8
    items = b["ladder"]["items"]
    assert [x["frames"] for x in items] == [1, 4, 8, 12, 16, 18]
    assert any(x["over_max_frames"] for x in items)
    assert "估算" in b["note"] and "真机" in b["note"]


def test_single_concurrency_is_enforced():
    container.init()
    assert bm.run_benchmark(container.db, candidate="local_3b",
                            concurrency=2)["error_code"] == "SINGLE_CONCURRENCY_REQUIRED"
    assert bm.run_benchmark(container.db, candidate="unknown")["error_code"] == \
        "UNKNOWN_CANDIDATE"
    assert bm.run_benchmark(container.db, candidate="local_3b",
                            axis="magic")["error_code"] == "UNKNOWN_AXIS"
    r = bm.run_benchmark(container.db, candidate="local_3b", axis="vram",
                         params={"max_pixels": 401408},
                         outcomes={"ok": True, "vram_peak_mb": 5200.0})
    assert r["ok"] and r["simulated"] and r["measured"] is False
    assert r["concurrency"] == 1 and r["recommendations"]["single_concurrency"]
    rows = container.db.query("SELECT * FROM benchmark_runs WHERE run_id=?",
                              (r["run_id"],))
    assert rows[0]["simulated"] == 1 and rows[0]["vram_peak_mb"] == 5200.0


def test_compare_matrix_marks_missing_axes():
    container.init()
    r1 = bm.run_benchmark(container.db, candidate="local_3b", axis="vram",
                          run_id="run-x", outcomes={"ok": True, "vram_peak_mb": 5000})
    r2 = bm.run_benchmark(container.db, candidate="local_7b", axis="latency",
                          run_id="run-x", outcomes={"ok": True, "latency_ms": 9000})
    assert r1["run_id"] == r2["run_id"] == "run-x"
    c = bm.compare(container.db, "run-x")
    assert c["total_records"] == 2 and c["measured"] is False
    assert c["matrix"]["local_3b"]["vram"]["recorded"] is True
    assert c["matrix"]["local_3b"]["quality"]["recorded"] is False
    assert c["matrix"]["integrated_3b"]["latency"]["recorded"] is False
    assert "simulated" in c["note"]


def test_degradation_chain_7b_3b_integrated_awq():
    container.init()
    a = bm.degrade(container.db, failed_candidate="local_7b", error_code="OOM")
    assert a["to_model"] == "local_3b" and a["runtime"] == "ollama"
    b = bm.degrade(container.db, failed_candidate="local_3b", error_code="OOM")
    assert b["to_model"] == "integrated_3b" and b["runtime"] == "integrated_conda"
    c = bm.degrade(container.db, failed_candidate="integrated_3b")
    assert c["terminal"] is True and c["to_model"] is None
    assert "末端" in c["note"]
    assert bm.degrade(container.db, failed_candidate="x")["error_code"] == \
        "UNKNOWN_CANDIDATE"
    e = bm.events(container.db)
    assert e["total"] == 2 and e["chain"] == list(bm.DEGRADATION_CHAIN)


def test_api_smoke():
    container.init()
    with TestClient(create_app()) as c:
        ov = c.get("/api/isolation/overview").json()
        assert ov["wp"] == ["WP14", "WP15", "WP16"] and ov["status"] == "draft"
        assert c.get("/api/isolation/benchmark/oom").json()["measured"] is False
        r = c.post("/api/isolation/benchmark/run", json={
            "candidate": "local_3b", "axis": "quality",
            "outcomes": {"ok": True, "quality_score": 0.8}}).json()
        assert r["simulated"] is True
        assert c.get("/api/isolation/benchmark/compare",
                     params={"run_id": r["run_id"]}).json()["total_records"] == 1
        d = c.post("/api/isolation/benchmark/degrade",
                   json={"failed_candidate": "local_7b"}).json()
        assert d["to_model"] == "local_3b"
        assert c.get("/api/isolation/benchmark/events").json()["total"] == 1
        assert c.post("/api/isolation/benchmark/run", json={
            "candidate": "local_3b", "concurrency": 2}).status_code == 400
