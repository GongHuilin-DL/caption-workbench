"""v24 / I5（WP16 回归集、基准报告与决策门槛）契约锁。"""
from __future__ import annotations

import json

from fastapi.testclient import TestClient

from app.core.container import container
from app.main import create_app
from app.services import regression as rg


def test_set_specs_no_fake_samples():
    s = rg.SET_SPECS
    assert s["image"]["min"] == 100 and s["image"]["max"] == 200
    assert s["video"]["min"] == 10 and s["video"]["max"] == 20
    assert len(s["provider"]["dimensions"]) == 8
    assert len(rg.PROVIDER_SAMPLES) == 8
    assert "动漫" in s["image"]["dimensions"] and "快速运动" in s["video"]["dimensions"]


def test_seed_sets_are_spec_only():
    container.init()
    r = rg.cases(container.db)
    assert r["total"] == 11                  # 3 组规格 + 8 个协议样本槽位
    by_key = {x["case_key"]: x for x in r["items"]}
    for kind in ("image", "video"):
        p = by_key[f"set-{kind}"]["payload"]
        assert p["status"] == "spec_only" and p["imported_samples"] == 0
        assert "不伪造" in p["note"] or "真机" in p["note"]
    assert rg.seed_sets(container.db)["created"] == 0     # 幂等


def test_record_results_never_fakes_passes():
    container.init()
    r = rg.record_results(container.db, run_id="run-r", candidate="local_3b")
    assert r["total"] == 11 and r["passed"] == 0
    assert r["simulated"] is True and r["measured"] is False
    assert all(x["ok"] is False for x in r["items"])
    r2 = rg.record_results(container.db, run_id="run-r2", candidate="local_3b",
                           results=[{"case_key": "provider-no_image", "ok": True,
                                     "output": {"structured": True}}])
    assert r2["passed"] == 1
    assert rg.results(container.db, "run-r2")["total"] == 11


def test_decision_gates_default_to_isolation():
    g = rg.evaluate_gates()
    assert g["total"] == 16 and g["passed"] == 0
    assert g["decision"] == "maintain_isolation" and g["simulated"]
    assert "默认建议" in g["reason"]
    assert "model_revision" in g["gates"] and "gguf_mmproj" in g["gates"]
    assert "20_runs_no_vram_growth" in g["gates"]


def test_all_gates_alone_cannot_promote():
    ev = {k: True for k, _ in rg.GATES}
    g = rg.evaluate_gates(ev)
    assert g["passed"] == g["total"]
    assert g["decision"] == "maintain_isolation"        # 缺两个附加条件
    ev["ollama_llamacpp_unsupported"] = True
    assert rg.evaluate_gates(ev)["decision"] == "maintain_isolation"
    ev["regression_quality_gain"] = True
    g2 = rg.evaluate_gates(ev)
    assert g2["decision"] == "promote_to_integrated"


def test_isolation_candidates_stay_isolated():
    container.init()
    r = rg.candidates(container.db)
    assert r["total"] == 5 and r["default_status"] == "isolated"
    assert all(x["status"] == "isolated" for x in r["items"])
    assert all(x["decision"] == "maintain_isolation" for x in r["items"])
    names = {x["name"] for x in r["items"]}
    assert "Skywork/SkyCaptioner-V1" in names
    assert "openbmb/MiniCPM-V-2_6-int4" in names
    assert any("8.29B" in x["reason"] and "32B" in x["reason"] for x in r["items"])
    assert any("mmproj" in x["reason"] for x in r["items"])
    assert any("trust_remote_code" in x["reason"] for x in r["items"])
    assert rg.seed_candidates(container.db) == 0        # 幂等


def test_try_promote_rejects_without_evidence():
    container.init()
    cid = rg.candidates(container.db)["items"][0]["id"]
    r = rg.try_promote(container.db, cid)
    assert r["ok"] is False and r["status"] == "isolated"
    assert r["decision"] == "maintain_isolation"
    row = container.db.query("SELECT * FROM isolation_candidates WHERE id=?", (cid,))[0]
    assert json.loads(row["gates_json"])["decision"] == "maintain_isolation"
    full = {k: True for k, _ in rg.GATES}
    full.update({"ollama_llamacpp_unsupported": True, "regression_quality_gain": True})
    ok = rg.try_promote(container.db, cid, full)
    assert ok["ok"] and ok["status"] == "promoted"
    assert rg.try_promote(container.db, "none")["error_code"] == "NOT_FOUND"


def test_report_is_draft_and_lists_unmeasured_items():
    container.init()
    r = rg.report(container.db)
    assert r["ok"] and r["status"] == "draft" and r["unmeasured_items"] == 6
    assert r["summary"]["decision"] == "maintain_isolation"
    assert r["summary"]["measured_bench"] == 0 and r["summary"]["promoted"] == 0
    md = r["report_md"]
    for fact in ("草稿", "不含真机结论", "100 条回归输出", "7B → 3B → 集成 AWQ",
                 "维持隔离实验状态", "单并发压测", "OOM 边界", "三组回归集"):
        assert fact in md, fact
    assert "未做的真机项" in md
    assert rg.reports(container.db)["total"] == 1


def test_api_smoke():
    container.init()
    with TestClient(create_app()) as c:
        assert c.get("/api/isolation/regression/cases").json()["total"] == 11
        provider_cases = c.get("/api/isolation/regression/cases",
                               params={"set_kind": "provider"}).json()
        assert provider_cases["total"] == 9       # 1 条组规格 + 8 个协议样本
        assert sum(1 for x in provider_cases["items"]
                   if x["payload"].get("sample")) == 8
        assert c.get("/api/isolation/regression/cases",
                     params={"set_kind": "bad"}).status_code == 400
        assert c.post("/api/isolation/regression/record",
                      json={"run_id": "api-r", "candidate": "local_3b"}).json()["passed"] == 0
        assert c.get("/api/isolation/regression/results",
                     params={"run_id": "api-r"}).json()["total"] == 11
        assert c.get("/api/isolation/gates").json()["decision"] == "maintain_isolation"
        assert c.get("/api/isolation/candidates").json()["total"] == 5
        cid = c.get("/api/isolation/candidates").json()["items"][0]["id"]
        assert c.post(f"/api/isolation/candidates/{cid}/promote",
                      json={"evidence": {}}).json()["status"] == "isolated"
        assert c.post("/api/isolation/report").json()["status"] == "draft"
        assert c.get("/api/isolation/reports").json()["total"] == 1
        assert c.get("/api/isolation/overview").json()["gates"]["passed"] == 0
