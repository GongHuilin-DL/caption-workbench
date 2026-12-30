"""三组回归集、基准报告与隔离评估（I5 / WP16）。

默认建议（用户决策）：维持隔离实验状态。只有 §1.5 决策门槛全部满足，且
「Ollama / llama.cpp 明确不支持」+「回归集证明质量收益」两条同时成立，
才允许把候选提升进集成分支。本轮真机数据未回填，所有结论必须标 draft / simulated。
"""
from __future__ import annotations

import json
import time
import uuid

# §6.3 三组回归集（比模型跑分优先）
SET_SPECS = {
    "image": {"target": "100–200 张", "min": 100, "max": 200,
              "dimensions": ["动漫", "真人", "文字", "复杂空间关系", "高分辨率"],
              "note": "只登记规格与槽位，不伪造图片；真机导入样本后回填输出"},
    "video": {"target": "10–20 个 5–60s", "min": 10, "max": 20,
              "dimensions": ["静态镜头", "快速运动", "转场", "多主体"],
              "note": "真机样本未导入；5–60s 区间来自 §6.3"},
    "provider": {"target": "协议样本", "min": 8, "max": 8,
                 "dimensions": ["无图", "单图", "多图", "视频", "流式",
                                "错误认证", "限流", "超时"],
                 "note": "协议层样本可用注入桩执行；不触网"},
}
PROVIDER_SAMPLES = ("no_image", "single_image", "multi_image", "video", "streaming",
                    "bad_auth", "rate_limit", "timeout")

# v34 / WP26：帧选择质量 A/B 回归轴（用户确认纳入 WP15 回归集，作为 draft→measured 证据之一）
# 同一视频 × 5 策略 × 档位 → 同一 VLM → 信息覆盖 / 冗余 / 时序遗漏打分。
# 不改 WP15 三轴骨架，只扩样本维度；不注入假分数。
FRAME_AB_SPEC = {
    "strategies": ("fixed_fps", "keyframes", "scene_change",
                   "scene_content", "scene_transnet"),
    "max_frames_choices": (8, 10, 12, 14, 16, 18),
    "metrics": ("information_coverage", "redundancy", "temporal_omission"),
    "protocol": "同一视频 × 各策略 × 档位 → 同一 VLM → 三指标人工/自动打分；"
                "缺项标 missing，不补估算值",
    "status": "spec_only",
    "measured": False,
}

# §1.5 决策门槛（无法复现就不进默认模型列表）
GATES = (
    ("model_revision", "模型 revision 或本地路径"),
    ("env_lockfile", "环境锁定文件"),
    ("preprocess_params", "预处理参数"),
    ("manifest_version", "manifest 版本"),
    ("regression_100", "100 条回归输出"),
    ("gguf_llamacpp_commit", "GGUF：llama.cpp commit"),
    ("gguf_main_weight", "GGUF：主权重文件"),
    ("gguf_mmproj", "GGUF：mmproj 文件"),
    ("gguf_startup_args", "GGUF：启动参数"),
    ("offline_load", "离线加载成功"),
    ("single_image_cold_start", "单图冷启动"),
    ("20_runs_no_vram_growth", "连续 20 次无显存增长"),
    ("bad_image_no_crash", "异常图片不崩溃"),
    ("max_pixels_boundary", "最大像素边界"),
    ("batch_1_2_vram_peak", "batch=1/2 显存峰值"),
    ("output_parseable", "输出可解析"),
)

# 隔离候选：事实点取自 design-v1 §1.2 / §1.3 与 requirements 调研，不自造
ISOLATION_CANDIDATES = [
    {"name": "Skywork/SkyCaptioner-V1", "kind": "independent_service",
     "reason": "8.29B、基于 Qwen2.5-VL-7B-Instruct 微调；官方完整流程还要 "
               "Qwen2.5-32B-Instruct 做 caption fusion + vLLM 批处理，"
               "「下一个 GGUF 就等价官方流程」不成立"},
    {"name": "mradermacher/SkyCaptioner-V1-GGUF", "kind": "gguf",
     "reason": "社区静态量化 Q2_K～F16 共 12 档（IQ4_XS 4.25GB、Q4_K_M 4.68GB 等）；"
               "本次未核实随附可用 mmproj 与视频预处理链，按降级路径处理"},
    {"name": "InternVL2.5-8B", "kind": "transformers",
     "reason": "需 trust_remote_code、依赖旧于现有两个环境，污染风险高"},
    {"name": "openbmb/MiniCPM-V-2_6-int4", "kind": "transformers",
     "reason": "int4 约 7GB；示例依赖 torch 2.1.2 / transformers 4.40.0 / "
               "bitsandbytes 0.43.1 / sentencepiece 0.1.99，明显旧于现有环境；"
               "7GB 只说明能启动，不说明视频帧与上下文有余量"},
    {"name": "Qwen3-VL-4B 官方 GGUF + mmproj", "kind": "gguf",
     "reason": "官方把语言模型与 mmproj 分成两部分（4B Q4_K_M 主权重约 2.5GB + "
               "mmproj-Q8_0 约 0.45GB），组合明确、文件齐备；"
               "比 SkyCaptioner GGUF + 自行验证 mmproj 确定性高，但仍属 P1 隔离实验"},
]


def seed_sets(db) -> dict:
    """登记三组规格与协议样本槽位；图片/视频集不生成假样本。"""
    now, created = time.time(), 0
    for kind, spec in SET_SPECS.items():
        cid = f"set-{kind}"
        cur = db.execute(
            "INSERT OR IGNORE INTO regression_cases(id,set_kind,case_key,title,"
            " payload_json,expected_json,created_at) VALUES(?,?,?,?,?,?,?)",
            (cid, kind, cid, f"{kind} 回归集规格",
             json.dumps({"status": "spec_only", "target": spec["target"],
                         "dimensions": spec["dimensions"],
                         "imported_samples": 0, "note": spec["note"]},
                        ensure_ascii=False),
             json.dumps({"min": spec["min"], "max": spec["max"]}, ensure_ascii=False),
             now))
        created += cur.rowcount
    for s in PROVIDER_SAMPLES:
        cid = f"provider-{s}"
        cur = db.execute(
            "INSERT OR IGNORE INTO regression_cases(id,set_kind,case_key,title,"
            " payload_json,expected_json,created_at) VALUES(?,?,?,?,?,?,?)",
            (cid, "provider", cid, f"Provider 协议样本：{s}",
             json.dumps({"sample": s, "status": "contract_slot"}, ensure_ascii=False),
             json.dumps({"structured_result": True, "no_key_in_error": True},
                        ensure_ascii=False), now))
        created += cur.rowcount
    seed_candidates(db)
    return {"created": created, "sets": list(SET_SPECS),
            "provider_samples": list(PROVIDER_SAMPLES),
            "note": "图片/视频集只登记规格，真机样本未导入"}


def seed_candidates(db) -> int:
    now, n = time.time(), 0
    for c in ISOLATION_CANDIDATES:
        cid = "iso-" + uuid.uuid5(uuid.NAMESPACE_URL, c["name"]).hex[:12]
        cur = db.execute(
            "INSERT OR IGNORE INTO isolation_candidates(id,name,kind,status,gates_json,"
            " decision,reason,created_at,updated_at) VALUES(?,?,?, 'isolated','{}',"
            " 'maintain_isolation',?,?,?)",
            (cid, c["name"], c["kind"], c["reason"], now, now))
        n += cur.rowcount
    return n


def cases(db, set_kind: str | None = None) -> dict:
    where, args = "WHERE 1=1", []
    if set_kind:
        where += " AND set_kind=?"
        args.append(set_kind)
    rows = [dict(r) for r in db.query(f"SELECT * FROM regression_cases {where} "
                                      "ORDER BY case_key", tuple(args))]
    for r in rows:
        r["payload"] = json.loads(r.pop("payload_json") or "{}")
        r["expected"] = json.loads(r.pop("expected_json") or "{}")
    return {"items": rows, "total": len(rows), "specs": SET_SPECS}


def record_results(db, *, run_id: str, candidate: str,
                   results: list[dict] | None = None) -> dict:
    """回归结果写入（注入桩可跑）；未提供的用例记「未执行」，不伪装通过。"""
    rows = db.query("SELECT id, case_key FROM regression_cases")
    by_key = {r["case_key"]: r["id"] for r in rows}
    given = {str(r.get("case_key")): r for r in (results or [])}
    now, out = time.time(), []
    for key, cid in by_key.items():
        r = given.get(key) or {}
        ok = bool(r.get("ok", False))
        rid = uuid.uuid4().hex
        db.execute("INSERT INTO regression_results(id,run_id,case_id,candidate,ok,"
                   " output_json,error_code,simulated,created_at) VALUES(?,?,?,?,?,?,?,1,?)",
                   (rid, run_id, cid, candidate, int(ok),
                    json.dumps(r.get("output") or {}, ensure_ascii=False),
                    r.get("error_code") if not ok else None, now))
        out.append({"case_key": key, "ok": ok,
                    "error_code": r.get("error_code") if not ok else None})
    return {"ok": True, "run_id": run_id, "candidate": candidate,
            "total": len(out), "passed": sum(1 for x in out if x["ok"]),
            "simulated": True, "measured": False, "items": out}


def results(db, run_id: str | None = None) -> dict:
    where, args = "WHERE 1=1", []
    if run_id:
        where += " AND run_id=?"
        args.append(run_id)
    rows = [dict(r) for r in db.query(f"SELECT * FROM regression_results {where} "
                                      "ORDER BY created_at DESC LIMIT 500", tuple(args))]
    return {"items": rows, "total": len(rows)}


def evaluate_gates(evidence: dict | None = None) -> dict:
    """§1.5 决策门槛逐条判定；缺省即全不满足 → 维持隔离。"""
    e = evidence or {}
    g = {k: {"label": label, "ok": bool(e.get(k)), "evidence": e.get(k)}
         for k, label in GATES}
    passed = sum(1 for x in g.values() if x["ok"])
    ollama_unsupported = bool(e.get("ollama_llamacpp_unsupported"))
    quality_gain = bool(e.get("regression_quality_gain"))
    all_gates = passed == len(GATES)
    promote = all_gates and ollama_unsupported and quality_gain
    return {"gates": g, "passed": passed, "total": len(GATES),
            "ollama_llamacpp_unsupported": ollama_unsupported,
            "regression_quality_gain": quality_gain,
            "extra_conditions": {
                "ollama_llamacpp_unsupported": "仅在 Ollama/llama.cpp 明确不支持时才考虑进集成",
                "regression_quality_gain": "回归集必须证明质量收益"},
            "decision": "promote_to_integrated" if promote else "maintain_isolation",
            "reason": "门槛全部满足且两个附加条件成立" if promote else
                      "默认建议：维持隔离实验状态（真机证据未回填，不自造质量收益）",
            "simulated": True}


def candidates(db) -> dict:
    rows = [dict(r) for r in db.query("SELECT * FROM isolation_candidates ORDER BY name")]
    for r in rows:
        r["gates"] = json.loads(r.pop("gates_json") or "{}")
    return {"items": rows, "total": len(rows),
            "default_status": "isolated",
            "note": "未满足 §1.5 门槛前一律保持 isolated"}


def try_promote(db, candidate_id: str, evidence: dict | None = None) -> dict:
    """提升默认：门槛 + 两个附加条件全部成立才允许，否则写回拒绝原因。"""
    rows = db.query("SELECT * FROM isolation_candidates WHERE id=?", (candidate_id,))
    if not rows:
        return {"ok": False, "error_code": "NOT_FOUND"}
    e = evaluate_gates(evidence)
    now = time.time()
    db.execute("UPDATE isolation_candidates SET gates_json=?, decision=?, reason=?, "
               "status=?, updated_at=? WHERE id=?",
               (json.dumps(e, ensure_ascii=False), e["decision"], e["reason"],
                "promoted" if e["decision"] == "promote_to_integrated" else "isolated",
                now, candidate_id))
    status = "promoted" if e["decision"] == "promote_to_integrated" else "isolated"
    return {"ok": status == "promoted", "candidate_id": candidate_id,
            "decision": e["decision"], "gates": e, "status": status,
            "simulated": True}


def report(db) -> dict:
    """基准报告（Markdown 落库）：只汇总已有记录 + 明确列出未做的真机项。"""
    caps = db.query("SELECT COUNT(*) AS c FROM model_capabilities")[0]["c"]
    checks = db.query("SELECT COUNT(*) AS c FROM capability_checks")[0]["c"]
    bench = db.query("SELECT COUNT(*) AS c FROM benchmark_runs")[0]["c"]
    measured_bench = db.query("SELECT COUNT(*) AS c FROM benchmark_runs WHERE simulated=0")[0]["c"]
    reg = db.query("SELECT COUNT(*) AS c FROM regression_results")[0]["c"]
    iso = db.query("SELECT COUNT(*) AS c FROM isolation_candidates")[0]["c"]
    promoted = db.query("SELECT COUNT(*) AS c FROM isolation_candidates "
                        "WHERE status='promoted'")[0]["c"]
    e = evaluate_gates()
    md = [
        "# v24 · I5 隔离实验基准报告（草稿）",
        "",
        "> **状态：draft**。本轮用户真机环境仍在准备，未做单并发压测、",
        "> 8GB OOM 边界实测、100 条回归输出或质量评分；报告中不含真机结论。",
        "",
        "## 1. WP14 能力探测与三级验收",
        "",
        f"- 已登记能力缓存：{caps} 条（含 known models 的 declared 声明）",
        f"- 三级验收记录：{checks} 条，均为 simulated（单图 → 多图 → 短视频）",
        "- 纯文本模型 qwen2.5:7b / llama3.1:8b / 1.5B GGUF 被过滤出视觉列表；",
        "  1.5B GGUF 目录无 mmproj，明确不能做视觉反推。",
        "- 短视频走 3B 多图帧（FFmpeg 抽帧 → 多图消息 → 文本 LLM 归并），",
        "  Ollama 视觉不提供原生视频输入。",
        "",
        "## 2. WP15 三轴对照与降级",
        "",
        "- 三轴：显存 / 延迟 / 质量；候选 local_3b / local_7b / integrated_3b。",
        f"- 压测记录 {bench} 条，其中实测 {measured_bench} 条（本轮 0 条实测）。",
        "- 8GB OOM 边界沿用 1/4/8/16 帧估算阶梯，真机边界待用户压测回填。",
        "- 降级链 7B → 3B → 集成 AWQ，链尾不再降级。",
        "- 建议：keep_alive=0 用完即卸；单并发；GPU 互斥沿用 v19 锁。",
        "",
        "## 3. WP16 回归集与隔离评估",
        "",
        "- 三组回归集规格：图片 100–200 张、视频 10–20 个 5–60s、Provider 协议样本 8 个。",
        "- v34 新增帧选择质量 A/B 轴：同一视频 × 5 策略（fixed_fps / keyframes / "
        "scene_change / scene_content / scene_transnet）× 档位（8/10/12/14/16/18）"
        " → 同一 VLM → 信息覆盖 / 冗余 / 时序遗漏打分；规格已登记，**实测 0 条**，"
        "作为报告由 draft 升 measured 的证据之一。",
        f"- 回归结果记录 {reg} 条（注入桩 / 未执行槽位，非真机输出）。",
        f"- 隔离候选 {iso} 个，已提升默认 {promoted} 个。",
        f"- §1.5 门槛 {e['passed']}/{e['total']} 满足，决策：**{e['decision']}**。",
        "",
        "## 4. 未做的真机项（不得包装成已完成）",
        "",
        "1. 单并发压测、连续 20 次无显存增长、batch=1/2 显存峰值；",
        "2. 1/4/8/16 帧阶梯的真实 OOM 边界；",
        "3. 100–200 张图片与 10–20 个视频样本导入及 100 条回归输出；",
        "4. 质量评分与「回归集证明质量收益」证据；",
        "5. SkyCaptioner / InternVL / MiniCPM 的隔离评估实测；",
        "6. 帧选择质量 A/B 的三指标打分与策略/档位对比输出。",
        "",
        "## 5. 决策口径",
        "",
        "只有 §1.5 全部门槛满足，且 Ollama/llama.cpp 明确不支持、回归集证明质量收益时，",
        "才把候选提升进集成分支；否则维持隔离实验状态，不新增 conda 环境。",
        "",
    ]
    text = "\n".join(md)
    rid, now = uuid.uuid4().hex, time.time()
    db.execute("INSERT INTO benchmark_reports(id,title,summary_json,report_md,status,"
               " created_at) VALUES(?,?,?,?, 'draft',?)",
               (rid, "v24 I5 隔离实验基准报告（草稿）",
                json.dumps({"capabilities": caps, "checks": checks,
                            "benchmark_runs": bench, "measured_bench": measured_bench,
                            "regression_results": reg, "isolation_candidates": iso,
                            "promoted": promoted, "gates_passed": e["passed"],
                            "gates_total": e["total"], "decision": e["decision"],
                            "frame_ab": {"spec": FRAME_AB_SPEC, "measured": False,
                                         "recorded": 0}},
                           ensure_ascii=False), text, now))
    return {"ok": True, "id": rid, "status": "draft", "report_md": text,
            "summary": {"capabilities": caps, "checks": checks,
                        "benchmark_runs": bench, "measured_bench": measured_bench,
                        "regression_results": reg, "isolation_candidates": iso,
                        "promoted": promoted, "decision": e["decision"],
                        "frame_ab": {"spec": FRAME_AB_SPEC, "measured": False,
                                     "recorded": 0}},
            "unmeasured_items": 6,
            "note": "草稿；不含真机结论，真机压测与回归输出回填后才可标 measured/accepted"}


def reports(db) -> dict:
    rows = [dict(r) for r in db.query("SELECT * FROM benchmark_reports "
                                      "ORDER BY created_at DESC LIMIT 20")]
    for r in rows:
        r["summary"] = json.loads(r.pop("summary_json") or "{}")
    return {"items": rows, "total": len(rows)}
