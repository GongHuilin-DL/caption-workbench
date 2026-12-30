"""本地 Ollama / llama.cpp 部署接入（I5 / WP14）。

以 design-v2 §0.2 用户已装资产为准，不新增 WSL 内安装、不新增 conda 环境。
三件事：能力探测（/api/show、/props、manifest）→ 能力过滤（纯文本不进视觉列表）
→ 请求层参数序列化（复用 WP2 的 canonical_key 映射）。

真机数据与桩数据严格区分：所有探测/验收结果都带 probe_source 与 simulated 标记。
"""
from __future__ import annotations

import json
import time
import uuid

from app.providers.adapters.base import serialize_params
from app.services.video_frames import (
    DEFAULT_FPS,
    DEFAULT_MAX_FRAMES,
    DEFAULT_MAX_NEW_TOKENS,
    DEFAULT_MAX_PIXELS,
)

# design-v2 §0.2：Win11 侧已装，WSL 通过 HTTP 调用
KNOWN_MODELS: list[dict] = [
    {"name": "qwen2.5vl:3b", "service_kind": "ollama", "size_gb": 3.2,
     "role": "视觉反推首选", "vision_image": True, "multi_image": True,
     "vision_video": False,
     "note": "Ollama 视觉只吃图像，不提供视频输入；短视频走 3B 多图帧"},
    {"name": "qwen2.5vl:7b", "service_kind": "ollama", "size_gb": 6.0,
     "role": "高质量视觉对照器", "vision_image": True, "multi_image": True,
     "vision_video": False,
     "note": "8GB 显存需限制上下文与并发；CPU offload 会拖慢"},
    {"name": "qwen2.5:7b", "service_kind": "ollama", "size_gb": 4.7,
     "role": "文本 LLM：润色/精炼/拓展/丰富/摘要、翻译兜底、视频分段归并",
     "vision_image": False, "multi_image": False, "vision_video": False,
     "note": "纯文本，无视觉"},
    {"name": "llama3.1:8b", "service_kind": "ollama", "size_gb": 4.9,
     "role": "文本 LLM 备选 / 英文提示词加工", "vision_image": False,
     "multi_image": False, "vision_video": False, "note": "纯文本，无视觉"},
    {"name": "qwen2.5-1.5b-instruct-q4_k_m.gguf", "service_kind": "llama_cpp",
     "size_gb": None, "role": "轻量文本 LLM", "vision_image": False,
     "multi_image": False, "vision_video": False,
     "note": "纯文本 GGUF，目录无 mmproj → 不能做视觉反推"},
]

# 集成本地 3B（对照轴用，不占 Ollama/llama.cpp 列表）
INTEGRATED_3B = {"name": "qwen25-vl-3b-awq", "service_kind": "integrated",
                 "runtime": "integrated", "conda_env": "cw-awq",
                 "vision_image": True, "multi_image": True}

# WP14 请求层参数：Ollama 原生 options / llama.cpp 兼容层 / 集成本地
REQUEST_LAYERS = {
    "ollama": {"backend": "ollama", "path": "/api/chat",
               "note": "options 约 20 项；images 为裸 base64（不含 data URI 前缀）"},
    "llama_cpp": {"backend": "llama_cpp", "path": "/v1/chat/completions",
                  "note": "-c/-ngl/--mmproj 是启动参数，写进请求体无效；需 Win 侧重启"},
    "integrated": {"backend": "integrated", "path": "manifest",
                   "note": "由 conda worker 按 manifest 生效参数加载"},
}
LLAMA_STARTUP_ONLY = ("ctx_size", "n_gpu_layers", "mmproj", "parallel",
                      "cache_type_k", "cache_type_v", "flash_attn", "jinja")

CHECK_LEVELS = ("single_image", "multi_image", "short_video")


def capabilities_from_probe(service_kind: str, payload: dict | None) -> dict:
    """从 /api/show（Ollama）或 /props（llama-server）推断能力。

    v31 判定标准（用户真机 `ollama show` 口径）：`Capabilities` 里有 `vision`
    **且**出现 `Projector`，才算当前 Ollama 已挂载视觉通道；只有
    completion/tools/insert 的就是按纯文本 LLM 加载。名称里带 vl/vlm 一律不算证据。

    探测失败退化到公共层并标 probe_source=fallback（degraded=真），此时
    vision_image=False，由调用方决定要不要用资产声明兜底。
    """
    cap = {"vision_image": False, "vision_video": False, "multi_image": False,
           "pure_text": True, "chat": True, "streaming": True,
           "vision_declared": False, "projector_present": False,
           "vision_verified": False, "needs_verification": False,
           "projector": "", "probe_source": "fallback", "degraded": True}
    if not isinstance(payload, dict):
        return cap
    if service_kind == "ollama":
        c = payload.get("capabilities")
        if isinstance(c, dict):
            cap["vision_declared"] = bool(c.get("vision"))
            cap["vision_video"] = bool(c.get("video"))
        elif isinstance(c, list):
            cap["vision_declared"] = "vision" in c
            cap["vision_video"] = "video" in c
        # /api/show 的 projector_info / model_info 里的 projector.* 键 / clip 家族
        proj = payload.get("projector_info")
        info = payload.get("model_info") or {}
        details = payload.get("details") or {}
        families = details.get("families") if isinstance(details, dict) else None
        has_clip = isinstance(families, (list, tuple)) and any(
            "clip" in str(x).lower() for x in families)
        proj_keys = isinstance(info, dict) and any(
            str(k).lower().startswith(("projector.", "vision.")) or
            "projector" in str(k).lower() for k in info)
        cap["projector_present"] = bool(proj) or bool(proj_keys) or bool(has_clip)
        if isinstance(proj, dict):
            cap["projector"] = str(proj.get("general.architecture") or
                                   proj.get("architecture") or "clip")
        elif cap["projector_present"]:
            cap["projector"] = "clip" if has_clip else "detected"
        cap["vision_image"] = bool(cap["vision_declared"])
        cap["probe_source"] = "/api/show"
    elif service_kind == "llama_cpp":
        # /props 是 server 级探测：mmproj / modalities.image 才是挂载视觉的边界
        modalities = payload.get("modalities") or {}
        has_proj = bool(payload.get("mmproj") or
                        (payload.get("default_generation_settings") or {}).get("mmproj"))
        cap["projector_present"] = bool(has_proj)
        cap["projector"] = "mmproj" if has_proj else ""
        cap["vision_image"] = bool(has_proj or
                                   (isinstance(modalities, dict) and modalities.get("image")))
        cap["vision_declared"] = cap["vision_image"]
        cap["vision_video"] = bool(isinstance(modalities, dict) and modalities.get("video"))
        cap["probe_source"] = "/props"
    cap["vision_verified"] = bool(cap["vision_image"] and cap["projector_present"])
    cap["needs_verification"] = bool(cap["vision_image"] and not cap["vision_verified"])
    cap["degraded"] = cap["probe_source"] == "fallback"
    cap["multi_image"] = cap["vision_image"]     # 视觉模型按多图帧路径验收
    cap["pure_text"] = not cap["vision_image"] and not cap["vision_video"]
    return cap


def _declared(name: str, service_kind: str | None = None) -> dict | None:
    """v32：资产声明必须同 service_kind 才生效。

    v31 只按 name 比对，导致 llama.cpp 侧探测失败时会借 ollama 同名
    qwen2.5vl:3b / 7b 的播种声明，把没有 mmproj 证据的模型伪装成视觉可用，
    ② 因此出现假的 llama_cpp(2) 来源。
    """
    for m in KNOWN_MODELS:
        if m["name"] == name and (service_kind is None
                                  or m["service_kind"] == service_kind):
            return m
    return None


def probe_model(db, *, model_name: str, service_kind: str,
                endpoint: str = "", payload: dict | None = None,
                transport=None, simulated: bool | None = None,
                listed_only: bool = False) -> dict:
    """探测单个模型能力并写缓存；transport 可注入（契约测试不触网）。

    v31：simulated 可显式覆盖（service_catalog 走真机 /api/show、/props 时传 False）。
    v32：listed_only 用于 llama.cpp —— /v1/models 能列出模型，但 /props 是
    server 级端点，只能证实「当前 llama-server 实际加载的那一个」。未被加载的
    模型不套用这份证据，标为待复核且不算视觉可用。
    """
    if listed_only:
        cap = capabilities_from_probe(service_kind, None)
        cap.update({"probe_source": "/v1/models", "degraded": True,
                    "vision_image": False, "vision_video": False,
                    "pure_text": True, "multi_image": False,
                    "vision_verified": False, "needs_verification": True,
                    "listed_only": True})
        declared = None
        note = ("仅由 /v1/models 列出，当前 llama-server 未加载该模型；"
                "/props 无法逐个证实 mmproj，标待复核，不进 ② 视觉来源")
        if simulated is None:
            simulated = True
        mid, now = uuid.uuid4().hex, time.time()
        db.execute(
            "INSERT INTO model_capabilities(id,service_kind,model_name,vision_image,"
            "vision_video,pure_text,multi_image,params_json,probe_source,probed_at,note) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?) "
            "ON CONFLICT(service_kind,model_name) DO UPDATE SET "
            "vision_image=excluded.vision_image, vision_video=excluded.vision_video, "
            "pure_text=excluded.pure_text, multi_image=excluded.multi_image, "
            "params_json=excluded.params_json, probe_source=excluded.probe_source, "
            "probed_at=excluded.probed_at, note=excluded.note",
            (mid, service_kind, model_name, 0, 0, 1, 0,
             json.dumps({"vision_verified": False, "projector_present": False,
                         "projector": "", "needs_verification": True,
                         "probe_source": "/v1/models", "listed_only": True},
                        ensure_ascii=False),
             "/v1/models", now, note))
        return {"ok": True, "model_name": model_name, "service_kind": service_kind,
                "simulated": simulated, "declared": False, "listed_only": True, **cap,
                "id": db.query("SELECT id FROM model_capabilities WHERE service_kind=? "
                               "AND model_name=?", (service_kind, model_name))[0]["id"]}
    p = payload
    simulated = None
    if p is None and transport is not None:
        url = endpoint.rstrip("/") + ("/api/show" if service_kind == "ollama" else "/props")
        try:
            # Ollama /api/show 需要 POST {"name":...}；llama.cpp /props 用 GET。
            post = getattr(transport, "post", None)
            r = (post(url, {"name": model_name}, {}) if service_kind == "ollama"
                 and callable(post) else transport.get(url, {}, 3))
            p = r.get("json") if r.get("status_code", 500) < 400 else None
            simulated = False               # 真机探测结果不标桩数据
        except Exception:
            p = None
    cap = capabilities_from_probe(service_kind, p)
    declared = _declared(model_name, service_kind)
    if declared is not None and cap["degraded"]:
        # 退化到已登记的资产声明，明确标注为 declared 而非真机探测
        cap.update({"vision_image": declared["vision_image"],
                    "vision_video": declared["vision_video"],
                    "multi_image": declared["multi_image"],
                    "pure_text": not declared["vision_image"],
                    "probe_source": "declared", "degraded": True})
    # v31：不再按名称猜视觉。没有 /api/show、/props 证据就按纯文本处理，
    # 名称含 smolvlm2 / InternVL3 的纯文本加载不会被误判成视觉可用。
    if simulated is None:
        simulated = True
    meta = {"size_gb": declared["size_gb"]} if declared else {}
    meta.update({"vision_verified": cap["vision_verified"],
                 "projector_present": cap["projector_present"],
                 "projector": cap["projector"],
                 "needs_verification": cap["needs_verification"],
                 "probe_source": cap["probe_source"]})
    if cap["degraded"] and declared is None:
        note = "未探测到 /api/show 或 /props，按纯文本处理；请在 /services 重新检测"
    elif cap["needs_verification"]:
        note = ("声明 vision 但未检出 Projector：视觉通道需真机实测；"
                "Ollama 只有 completion/tools 时是按纯文本 LLM 加载")
    elif cap["vision_verified"]:
        note = f"视觉通道已挂载（Projector: {cap['projector']}）；可用于多图帧反推"
    elif declared:
        note = declared["note"]
    else:
        note = "纯文本模型：只用于文本加工/翻译/分段归并"
    mid, now = uuid.uuid4().hex, time.time()
    db.execute(
        "INSERT INTO model_capabilities(id,service_kind,model_name,vision_image,vision_video,"
        " pure_text,multi_image,params_json,probe_source,probed_at,note) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,?) "
        "ON CONFLICT(service_kind,model_name) DO UPDATE SET "
        "vision_image=excluded.vision_image, vision_video=excluded.vision_video, "
        "pure_text=excluded.pure_text, multi_image=excluded.multi_image, "
        "params_json=excluded.params_json, "
        "probe_source=excluded.probe_source, probed_at=excluded.probed_at, "
        "note=excluded.note",
        (mid, service_kind, model_name, int(cap["vision_image"]),
         int(cap["vision_video"]), int(cap["pure_text"]), int(cap["multi_image"]),
         json.dumps(meta, ensure_ascii=False), cap["probe_source"], now, note))
    return {"ok": True, "model_name": model_name, "service_kind": service_kind,
            "simulated": simulated, **cap,
            "declared": declared is not None,
            "id": db.query("SELECT id FROM model_capabilities WHERE service_kind=? "
                           "AND model_name=?", (service_kind, model_name))[0]["id"]}


def seed_capabilities(db) -> int:
    now, n = time.time(), 0
    for m in KNOWN_MODELS:
        cur = db.execute(
            "INSERT OR IGNORE INTO model_capabilities(id,service_kind,model_name,"
            " vision_image,vision_video,pure_text,multi_image,params_json,probe_source,"
            " probed_at,note) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (uuid.uuid4().hex, m["service_kind"], m["name"], int(m["vision_image"]),
             int(m["vision_video"]), int(not m["vision_image"]), int(m["multi_image"]),
             json.dumps({"size_gb": m["size_gb"]}, ensure_ascii=False),
             "declared", now, m["note"]))
        n += cur.rowcount
    return n


def filtered_lists(db) -> dict:
    """能力过滤器：视觉列表只含 vision_image；文本列表只含纯文本模型。

    纯文本模型（qwen2.5:7b / llama3.1:8b / 1.5B GGUF）绝不出现在视觉列表，
    也不能在 ② 的视觉反推模型列表里被选中。
    """
    rows = [dict(r) for r in db.query("SELECT * FROM model_capabilities ORDER BY model_name")]
    vision, text, video = [], [], []
    excluded = []
    needs = []
    for r in rows:
        try:
            meta = json.loads(r.get("params_json") or "{}")
        except Exception:
            meta = {}
        if meta.get("in_catalog") is False:
            continue                      # v32：stale 行不出现在能力过滤列表
        d = {"model_name": r["model_name"], "service_kind": r["service_kind"],
             "probe_source": r["probe_source"], "note": r["note"],
             "multi_image": bool(r["multi_image"]),
             "vision_verified": bool(meta.get("vision_verified")),
             "projector": meta.get("projector", ""),
             "needs_verification": bool(meta.get("needs_verification")),
             "listed_only": bool(meta.get("listed_only"))}
        if d["needs_verification"]:
            needs.append(d)
        if r["vision_image"]:
            vision.append(d)
            if r["vision_video"]:
                video.append(d)
        else:
            text.append(d)
            excluded.append({"model_name": r["model_name"],
                             "reason": "纯文本加载（无 vision 能力或探测失败）；"
                                       "只可进文本加工/翻译/归并链路"})
    return {"vision": vision, "text": text, "video": video,
            "excluded_from_vision": excluded,
            "needs_verification": needs,
            "integrated_3b": dict(INTEGRATED_3B), "total": len(rows)}


def serialize_request(model_name: str, service_kind: str,
                      params: dict | None = None) -> dict:
    """请求层参数序列化：canonical_key → 后端实际键名 + 结构化 warning。"""
    layer = REQUEST_LAYERS.get(service_kind)
    if layer is None:
        return {"ok": False, "error_code": "UNKNOWN_RUNTIME",
                "error_message": f"未知运行环境：{service_kind}"}
    p = dict(params or {})
    startup_warnings = []
    if service_kind == "llama_cpp":
        for k in LLAMA_STARTUP_ONLY:
            if k in p:
                startup_warnings.append(
                    f"{k} 是 llama.cpp 启动参数，写进请求体无效；需 Win 侧重启服务生效，已移除")
                p.pop(k)
    out, warnings = serialize_params(p, layer["backend"])
    return {"ok": True, "model_name": model_name, "service_kind": service_kind,
            "path": layer["path"], "backend": layer["backend"],
            "request": out, "warnings": warnings + startup_warnings,
            "note": layer["note"]}


def _write_check(db, model_name: str, level: str, ok: bool,
                 detail: str, latency_ms: float | None, simulated: bool) -> dict:
    cid, now = uuid.uuid4().hex, time.time()
    db.execute("INSERT INTO capability_checks(id,model_name,level,ok,detail,latency_ms,"
               " simulated,created_at) VALUES(?,?,?,?,?,?,?,?)",
               (cid, model_name, level, int(ok), detail, latency_ms,
                int(simulated), now))
    return {"id": cid, "level": level, "ok": ok, "detail": detail,
            "simulated": simulated}


def acceptance_ladder(db, *, model_name: str, service_kind: str,
                      outcomes: dict | None = None, transport=None) -> dict:
    """单图 → 多图 → 短视频三级验收（严格递进，前一级不过不进下一级）。

    outcomes 可注入 {level: (ok, detail, latency_ms)}；缺省为「未执行」而非通过。
    短视频经 3B 多图帧路径：FFmpeg 抽帧 → 多图消息 → 文本 LLM 归并；
    Ollama 视觉不提供视频输入，这点必须显式说明，不伪装成原生视频能力。
    """
    rows = db.query("SELECT * FROM model_capabilities WHERE service_kind=? AND model_name=?",
                    (service_kind, model_name))
    if not rows:
        return {"ok": False, "error_code": "MODEL_NOT_PROBED",
                "error_message": "请先做能力探测"}
    cap = dict(rows[0])
    outcomes = outcomes or {}
    simulated = True
    results, passed = [], []
    notes = []
    for level in CHECK_LEVELS:
        if level == "short_video" and not cap["vision_image"]:
            # 能力边界优先于递进守卫：纯文本模型要明确说明为何不能验收
            results.append(_write_check(db, model_name, level, False,
                                        "该模型无视觉能力，不能进入短视频验收",
                                        None, simulated))
            passed.append(False)
            continue
        if passed and not all(passed):
            results.append(_write_check(db, model_name, level, False,
                                        "前置级别未通过，本级别未执行", None, simulated))
            continue
        if level == "short_video":
            notes.append("Ollama 视觉只吃图像；短视频走 3B 多图帧："
                         f"FFmpeg 抽帧（{DEFAULT_MAX_FRAMES} 帧 / {DEFAULT_FPS} FPS / "
                         f"max_pixels={DEFAULT_MAX_PIXELS} / max_new_tokens="
                         f"{DEFAULT_MAX_NEW_TOKENS}）→ 多图消息 → 文本 LLM 归并")
        if level == "multi_image" and not cap["multi_image"]:
            results.append(_write_check(db, model_name, level, False,
                                        "能力探测未确认多图输入，跳过", None, simulated))
            passed.append(False)
            continue
        if level in outcomes:
            ok, detail, latency = outcomes[level]
        else:
            ok, detail, latency = False, "未执行（无注入结果 / 真机尚未验收）", None
        r = _write_check(db, model_name, level, bool(ok), str(detail), latency, simulated)
        results.append(r)
        passed.append(bool(ok))
    return {"ok": True, "model_name": model_name, "service_kind": service_kind,
            "levels": list(CHECK_LEVELS), "results": results,
            "all_passed": bool(passed) and all(passed),
            "simulated": simulated, "notes": notes,
            "video_path": "ffmpeg_frames → multi_image → text_llm_merge"}


def checks(db, model_name: str | None = None) -> dict:
    where, args = "WHERE 1=1", []
    if model_name:
        where += " AND model_name=?"
        args.append(model_name)
    rows = db.query(f"SELECT * FROM capability_checks {where} ORDER BY created_at DESC LIMIT 200",
                    tuple(args))
    return {"items": [dict(r) for r in rows], "total": len(rows)}
