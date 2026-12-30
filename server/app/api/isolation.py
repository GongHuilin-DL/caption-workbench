"""隔离实验 API（I5 / WP14–WP16）。

所有结果都带 simulated / measured 标记；真机数据未回填前不作为实测结论。
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.core.container import container
from app.services import benchmark as bm
from app.services import model_capability as mc
from app.services import regression as rg

router = APIRouter(tags=["isolation"])


class ProbeBody(BaseModel):
    model_name: str
    service_kind: str = "ollama"
    endpoint: str = ""
    payload: dict | None = None


class SerializeBody(BaseModel):
    model_name: str
    service_kind: str = "ollama"
    params: dict = {}


class AcceptanceBody(BaseModel):
    model_name: str
    service_kind: str = "ollama"
    outcomes: dict = {}


class BenchBody(BaseModel):
    candidate: str
    axis: str = "vram"
    concurrency: int = 1
    params: dict = {}
    outcomes: dict = {}
    run_id: str | None = None


class DegradeBody(BaseModel):
    failed_candidate: str
    error_code: str | None = None
    reason: str = ""


class RecordBody(BaseModel):
    run_id: str
    candidate: str
    results: list[dict] = []


class PromoteBody(BaseModel):
    evidence: dict = {}


@router.get("/api/isolation/overview")
def overview() -> dict:
    return {"wp": ["WP14", "WP15", "WP16"],
            "capabilities": mc.filtered_lists(container.db),
            "candidates": dict(bm.CANDIDATES),
            "chain": list(bm.DEGRADATION_CHAIN),
            "axes": list(bm.AXES),
            "sets": rg.SET_SPECS,
            "gates": rg.evaluate_gates(),
            "recommendations": bm.RECOMMENDATIONS,
            "status": "draft",
            "note": "真机环境准备中；本页所有数据均为契约/桩/估算，非实测"}


# ---- WP14 ----
@router.get("/api/isolation/capabilities")
def capabilities() -> dict:
    rows = [dict(r) for r in container.db.query("SELECT * FROM model_capabilities "
                                                "ORDER BY service_kind, model_name")]
    return {"items": rows, "total": len(rows), "known_models": mc.KNOWN_MODELS}


@router.post("/api/isolation/probe")
def probe(body: ProbeBody) -> dict:
    if body.service_kind not in mc.REQUEST_LAYERS:
        raise HTTPException(400, f"service_kind 必须是 {list(mc.REQUEST_LAYERS)}")
    return mc.probe_model(container.db, model_name=body.model_name,
                          service_kind=body.service_kind, endpoint=body.endpoint,
                          payload=body.payload)


@router.get("/api/isolation/filters")
def filters() -> dict:
    return mc.filtered_lists(container.db)


@router.post("/api/isolation/serialize")
def serialize(body: SerializeBody) -> dict:
    r = mc.serialize_request(body.model_name, body.service_kind, body.params)
    if not r["ok"]:
        raise HTTPException(400, r["error_message"])
    return r


@router.post("/api/isolation/acceptance")
def acceptance(body: AcceptanceBody) -> dict:
    r = mc.acceptance_ladder(container.db, model_name=body.model_name,
                             service_kind=body.service_kind, outcomes=body.outcomes)
    if not r["ok"]:
        raise HTTPException(404, r["error_message"])
    return r


@router.get("/api/isolation/checks")
def checks(model_name: str | None = None) -> dict:
    return mc.checks(container.db, model_name)


# ---- WP15 ----
@router.get("/api/isolation/benchmark/oom")
def oom() -> dict:
    return bm.oom_boundary()


@router.post("/api/isolation/benchmark/run")
def bench_run(body: BenchBody) -> dict:
    r = bm.run_benchmark(container.db, candidate=body.candidate, axis=body.axis,
                         concurrency=body.concurrency, params=body.params,
                         outcomes=body.outcomes, run_id=body.run_id)
    if not r["ok"]:
        raise HTTPException(400, r["error_message"])
    return r


@router.get("/api/isolation/benchmark/compare")
def compare(run_id: str) -> dict:
    return bm.compare(container.db, run_id)


@router.post("/api/isolation/benchmark/degrade")
def degrade(body: DegradeBody) -> dict:
    r = bm.degrade(container.db, failed_candidate=body.failed_candidate,
                   error_code=body.error_code, reason=body.reason)
    if not r["ok"]:
        raise HTTPException(400, r["error_code"])
    return r


@router.get("/api/isolation/benchmark/events")
def events() -> dict:
    return bm.events(container.db)


# ---- WP16 ----
@router.get("/api/isolation/regression/cases")
def cases(set_kind: str | None = None) -> dict:
    if set_kind and set_kind not in rg.SET_SPECS:
        raise HTTPException(400, f"set_kind 必须是 {list(rg.SET_SPECS)}")
    return rg.cases(container.db, set_kind)


@router.post("/api/isolation/regression/record")
def record(body: RecordBody) -> dict:
    return rg.record_results(container.db, run_id=body.run_id,
                             candidate=body.candidate, results=body.results)


@router.get("/api/isolation/regression/results")
def results(run_id: str | None = None) -> dict:
    return rg.results(container.db, run_id)


@router.get("/api/isolation/gates")
def gates() -> dict:
    return rg.evaluate_gates()


@router.get("/api/isolation/candidates")
def candidates() -> dict:
    return rg.candidates(container.db)


@router.post("/api/isolation/candidates/{candidate_id}/promote")
def promote(candidate_id: str, body: PromoteBody) -> dict:
    r = rg.try_promote(container.db, candidate_id, body.evidence)
    if not r["ok"] and r.get("error_code") == "NOT_FOUND":
        raise HTTPException(404, "candidate not found")
    return r


@router.post("/api/isolation/report")
def make_report() -> dict:
    return rg.report(container.db)


@router.get("/api/isolation/reports")
def reports() -> dict:
    return rg.reports(container.db)
