"""已装模型对照评估与降级策略（I5 / WP15）。

运行环境仍选 Ollama / llama.cpp；第三条轴是集成本地 3B（conda 的 cw-awq），
仅作为对照，不把 conda worker 混入 Ollama/llama.cpp 的服务列表。

三轴：显存 / 延迟 / 质量；单并发压测；8GB OOM 边界沿用 video_frames 的估算版
（真机边界留待用户压测，绝不把估算标成实测）；给 keep_alive / num_gpu 建议值。
"""
from __future__ import annotations

import json
import time
import uuid

from app.services.video_frames import (
    DEFAULT_MAX_FRAMES,
    DEFAULT_MAX_NEW_TOKENS,
    DEFAULT_MAX_PIXELS,
    SAFE_VRAM_RATIO,
    VRAM_BUDGET_MB,
    vram_ladder,
)

AXES = ("vram", "latency", "quality")
CANDIDATES = {
    "local_3b": {"model_name": "qwen2.5vl:3b", "runtime": "ollama",
                 "size_gb": 3.2, "note": "视觉反推首选；单图/多图"},
    "local_7b": {"model_name": "qwen2.5vl:7b", "runtime": "ollama",
                 "size_gb": 6.0, "note": "高质量对照器；8GB 下需限制上下文与并发"},
    "integrated_3b": {"model_name": "qwen25-vl-3b-awq", "runtime": "integrated_conda",
                      "size_gb": None, "note": "集成本地 3B（cw-awq），不在 Ollama/llama.cpp 服务列表"},
}
DEGRADATION_CHAIN = ("local_7b", "local_3b", "integrated_3b")
VRAM_SENSITIVE = ("max_pixels", "num_beams", "max_new_tokens", "parallel",
                  "cache_model", "keep_alive")

# §7.2 建议默认值 + §1.3 的显存约束；建议值不是实测结论
RECOMMENDATIONS = {
    "keep_alive": "0（用完即卸，省显存的预设）；需要连续批处理时可临时设 5m，"
                  "但不得与 torch worker 同时常驻",
    "num_gpu": "Ollama 用 num_gpu=99 全部卸载到 GPU；8GB 下 7B 建议降到部分层或改 3B，"
               "llama.cpp 对应 -ngl（启动层，需 Win 侧重启）",
    "single_concurrency": True,
    "gpu_mutex": "torch worker 与 Ollama 视觉模型 / ComfyUI 默认不同时常驻，沿用 v19 GPU 锁",
    "max_frames": DEFAULT_MAX_FRAMES, "fps": 1.0,
    "max_pixels": DEFAULT_MAX_PIXELS, "max_new_tokens": DEFAULT_MAX_NEW_TOKENS,
    "offload": "CPU offload 只解决能否启动，不保证交互延迟；与高帧数/高分辨率/多并发互斥",
}


def oom_boundary() -> dict:
    """8GB 边界：复用 WP5 估算阶梯，明确标注 estimate / 未实测。"""
    ladder = vram_ladder()
    return {"estimated": True, "measured": False,
            "budget_mb": VRAM_BUDGET_MB, "usable_budget_mb": VRAM_BUDGET_MB * SAFE_VRAM_RATIO,
            "ladder": ladder, "vram_sensitive_params": list(VRAM_SENSITIVE),
            "note": "1/4/8/16 帧阶梯为估算版；真机单并发压测与 OOM 边界需用户执行后回填"}


def _record(db, run_id: str, candidate: str, axis: str, *,
            vram_peak_mb: float | None, latency_ms: float | None,
            quality_score: float | None, ok: bool, error_code: str | None,
            params: dict, concurrency: int, simulated: bool) -> dict:
    rid, now = uuid.uuid4().hex, time.time()
    c = CANDIDATES[candidate]
    db.execute(
        "INSERT INTO benchmark_runs(id,run_id,candidate,runtime,axis,params_json,"
        " vram_peak_mb,latency_ms,quality_score,ok,error_code,concurrency,simulated,"
        " measured_at,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (rid, run_id, candidate, c["runtime"], axis,
         json.dumps(params, ensure_ascii=False), vram_peak_mb, latency_ms,
         quality_score, int(ok), error_code, concurrency, int(simulated),
         None if simulated else now, now))
    return {"id": rid, "candidate": candidate, "axis": axis, "ok": ok}


def run_benchmark(db, *, candidate: str, axis: str = "vram",
                  concurrency: int = 1, params: dict | None = None,
                  outcomes: dict | None = None, run_id: str | None = None) -> dict:
    """单并发压测记录（结果可注入；未注入即「未执行」，不伪装通过）。

    concurrency>1 直接拒绝：8GB 下 7B 与集成 3B 都按单并发对照。
    """
    if candidate not in CANDIDATES:
        return {"ok": False, "error_code": "UNKNOWN_CANDIDATE",
                "error_message": f"候选必须是 {list(CANDIDATES)}"}
    if axis not in AXES:
        return {"ok": False, "error_code": "UNKNOWN_AXIS",
                "error_message": f"三轴为 {AXES}"}
    if concurrency != 1:
        return {"ok": False, "error_code": "SINGLE_CONCURRENCY_REQUIRED",
                "error_message": "WP15 对照只做单并发压测；8GB 边界不允许多并发对照"}
    run_id = run_id or "bench-" + uuid.uuid4().hex[:10]
    p = dict(params or {})
    o = outcomes or {}
    ok = bool(o.get("ok", False))
    rec = _record(db, run_id, candidate, axis,
                  vram_peak_mb=o.get("vram_peak_mb"), latency_ms=o.get("latency_ms"),
                  quality_score=o.get("quality_score"), ok=ok,
                  error_code=o.get("error_code") if not ok else None,
                  params=p, concurrency=1, simulated=True)
    return {"ok": True, "run_id": run_id, "candidate": candidate,
            "axis": axis, "record": rec, "result": o, "simulated": True,
            "measured": False, "concurrency": 1,
            "recommendations": RECOMMENDATIONS}


def compare(db, run_id: str) -> dict:
    """三轴对照汇总：只汇总已有记录，缺失轴明确标 missing，不补估算值。"""
    rows = [dict(r) for r in db.query("SELECT * FROM benchmark_runs WHERE run_id=? "
                                      "ORDER BY candidate, axis", (run_id,))]
    matrix: dict = {c: {a: {"recorded": False} for a in AXES} for c in CANDIDATES}
    for r in rows:
        matrix[r["candidate"]][r["axis"]] = {
            "recorded": True, "ok": bool(r["ok"]), "vram_peak_mb": r["vram_peak_mb"],
            "latency_ms": r["latency_ms"], "quality_score": r["quality_score"],
            "simulated": bool(r["simulated"]), "error_code": r["error_code"]}
    measured = any(r["simulated"] == 0 for r in rows)
    return {"run_id": run_id, "candidates": dict(CANDIDATES), "axes": list(AXES),
            "matrix": matrix, "total_records": len(rows),
            "measured": measured,
            "note": "注入桩数据或估算值一律标 simulated；真机压测结果需回填后才可标 measured"}


def degrade(db, *, failed_candidate: str, error_code: str | None = None,
            reason: str = "") -> dict:
    """失败降级 7B → 3B → 集成 AWQ；链尾不再降级，给结构化终态。"""
    if failed_candidate not in DEGRADATION_CHAIN:
        return {"ok": False, "error_code": "UNKNOWN_CANDIDATE"}
    i = DEGRADATION_CHAIN.index(failed_candidate)
    if i + 1 >= len(DEGRADATION_CHAIN):
        return {"ok": True, "terminal": True, "from_model": failed_candidate,
                "to_model": None, "chain": list(DEGRADATION_CHAIN),
                "note": "已到降级链末端（集成 AWQ），不再向下；需人工介入"}
    to_model = DEGRADATION_CHAIN[i + 1]
    eid, now = uuid.uuid4().hex, time.time()
    db.execute("INSERT INTO degradation_events(id,from_model,to_model,reason,error_code,"
               " simulated,created_at) VALUES(?,?,?,?,?,1,?)",
               (eid, failed_candidate, to_model,
                reason or "上游候选失败，按 7B → 3B → 集成 AWQ 降级",
                error_code, now))
    return {"ok": True, "terminal": False, "id": eid,
            "from_model": failed_candidate, "to_model": to_model,
            "runtime": CANDIDATES[to_model]["runtime"],
            "chain": list(DEGRADATION_CHAIN), "error_code": error_code,
            "simulated": True, "recommendations": RECOMMENDATIONS}


def events(db) -> dict:
    rows = [dict(r) for r in db.query("SELECT * FROM degradation_events "
                                      "ORDER BY created_at DESC LIMIT 100")]
    return {"items": rows, "total": len(rows), "chain": list(DEGRADATION_CHAIN)}
