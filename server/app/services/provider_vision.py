"""工作台图像 / 视频反推走云端·本地模型服务 API（design-v2 §5.1 / §5.4）。

不动 v19 任务调度器与 5 份 manifest：只有 ② 选了 integrated 才走原任务链路；
ollama / llama_cpp / cloud 来源在这里统一为「多模态 Chat Completions」调用，
结果按决策 4 写回 generations + prompt_versions 版本快照。

协议差异（param-fields.md 口径）：
- Ollama 原生 /api/chat：messages[].images 吃裸 base64，带 data: 前缀会失败；
- OpenAI 兼容层 / llama-server：content parts 吃 image_url data URI；
- 视频反推：FFmpeg 抽帧 → 多图消息（按帧顺序附时间戳文本）→ 文本 LLM 归并可选。

安全：图片路径走与资产预览同一套白名单；事件/记录不含 Key、base64、URL query；
错误一律结构化返回，不抛 500。
"""
from __future__ import annotations

import base64
import json
import time
import uuid
from pathlib import Path

from app.core.paths import data_dir
from app.core.security import is_path_allowed
from app.services import asset_gallery, generation_service, model_sources, video_frames
from app.services.events import emit
from app.services.files import objects_dir

DEFAULT_INSTRUCTION = ("请详细描述这些图片的内容、主体、风格、构图与光线；"
                       "多图按时间顺序描述动作变化，中文输出，可直接用于提示词。")
VIDEO_INSTRUCTION = ("以下是一段视频按时间顺序抽取的关键帧，请描述镜头内容、"
                     "主体动作与运镜变化，按时间戳组织，中文输出。")
MODES = ("single_image", "multi_image", "video_frames")


def _roots(settings=None) -> list[Path]:
    extra = (settings.get(asset_gallery.ALLOWED_ROOTS_EXTRA) or []) if settings else []
    return [data_dir(), objects_dir()] + [Path(d) for d in extra]


def load_images(paths: list[str], settings=None) -> tuple[list[dict], str | None]:
    """读图并转 base64；路径白名单与 /api/assets/preview 同源。"""
    images, roots = [], _roots(settings)
    for raw in paths or []:
        p = Path(raw or "").resolve()
        if not is_path_allowed(p, roots):
            return [], "PATH_NOT_ALLOWED"
        if not p.is_file():
            return [], "IMAGE_NOT_FOUND"
        try:
            b = p.read_bytes()
        except OSError:
            return [], "IMAGE_READ_FAILED"
        mime = asset_gallery.media_of(str(p))
        if not mime.startswith("image/"):
            return [], "NOT_AN_IMAGE"
        b64 = base64.b64encode(b).decode("ascii")
        images.append({"bare": b64, "data_uri": f"data:{mime};base64,{b64}",
                       "mime": mime, "name": p.name, "size": len(b)})
    if not images:
        return [], "NO_IMAGES"
    return images, None


def frame_markers(timestamps: list[float] | None, n: int) -> str:
    """v31：每帧显式编号 + 时间戳，TimeLens 类时序定位模型必需。

    Ollama 原生 /api/chat 只收 images 列表，帧与文字靠编号对应；这里把
    「第 i 张图 = 第 i 帧 t=…s」写进提示，避免退化成普通看图描述。
    """
    if not timestamps:
        return ""
    parts = []
    for i in range(n):
        t = timestamps[i] if i < len(timestamps) else (timestamps[-1] if timestamps else 0.0)
        parts.append(f"[帧{i + 1} t={t:.2f}s]")
    return ("帧序（第 i 张图对应第 i 帧）：" + " ".join(parts)
            + "；请按时间戳组织描述，涉及事件时给出起止时间。")


def build_messages(source: dict, images: list[dict], *,
                   instruction: str = "", timestamps: list[float] | None = None,
                   interleave_timestamps: bool = False) -> tuple[list[dict], str]:
    """按来源协议构造多模态消息；返回 (messages, image_mode)。"""
    text = instruction or (VIDEO_INSTRUCTION if timestamps else DEFAULT_INSTRUCTION)
    if timestamps:
        # v30 的聚合时间戳保留（兼容既有断言与后端），并补逐帧编号
        ts = " / ".join(f"t={t:.2f}s" for t in timestamps[:len(images)])
        text = f"{text}\n帧时间戳（按上传顺序）：{ts}\n{frame_markers(timestamps, len(images))}"
    if source["source_kind"] == "ollama" and source.get("adapter") == "ollama":
        # Ollama 原生：裸 base64，绝不拼 data: 前缀
        return ([{"role": "user", "content": text,
                  "images": [i["bare"] for i in images]}], "ollama_native")
    parts: list[dict] = [{"type": "text", "text": text}]
    if timestamps and interleave_timestamps:
        # 逐帧文本标记（部分 OpenAI 兼容后端对多 text part 敏感，默认关闭）
        for i, im in enumerate(images):
            t = timestamps[i] if i < len(timestamps) else (timestamps[-1] if timestamps else 0.0)
            parts.append({"type": "text", "text": f"[帧{i + 1} t={t:.2f}s]"})
            parts.append({"type": "image_url", "image_url": {"url": im["data_uri"]}})
    else:
        parts += [{"type": "image_url", "image_url": {"url": i["data_uri"]}}
                  for i in images]
    return ([{"role": "user", "content": parts}], "openai_compat_image_url")


def _chat_path(adapter: str, base_url: str) -> str:
    if adapter == "ollama":
        return "/api/chat"
    suffix = "/v1/chat/completions"
    if base_url.rstrip("/").endswith("/v1"):
        suffix = "/chat/completions"
    return suffix


def _first_text(payload) -> str:
    if not isinstance(payload, dict):
        return ""
    choices = payload.get("choices")
    if isinstance(choices, list) and choices:
        c = choices[0]
        if isinstance(c, dict):
            m = c.get("message") or {}
            if isinstance(m, dict) and isinstance(m.get("content"), str):
                return m["content"]
            if isinstance(c.get("text"), str):
                return c["text"]
    m = payload.get("message")
    if isinstance(m, dict) and isinstance(m.get("content"), str):
        return m["content"]
    for k in ("response", "content", "text"):
        v = payload.get(k)
        if isinstance(v, str):
            return v
    return ""


def _vision_run(db, **kw) -> str:
    rid = uuid.uuid4().hex
    kw.setdefault("created_at", time.time())
    cols = ["id"] + list(kw)
    db.execute(f"INSERT INTO vision_runs({','.join(cols)}) "
               f"VALUES({','.join('?' for _ in cols)})",
               [rid] + list(kw.values()))
    return rid


def _item_exists(db, item_id: str | None) -> bool:
    return bool(item_id and db.query("SELECT 1 FROM items WHERE id=?", (item_id,)))


def run_vision(db, registry, *, source_id: str, image_paths: list[str] | None = None,
               video_path: str | None = None, extract: dict | None = None,
               item_id: str | None = None, instruction: str = "",
               params: dict | None = None, extensions: dict | None = None,
               manifests: dict | None = None, settings=None,
               transport=None, extract_runner=None,
               finalize: bool = False,
               finalize_provider_id: str | None = None,
               finalize_instruction: str = "",
               finalize_llm_call=None) -> dict:
    """执行 ② 非 integrated 来源的图像 / 视频反推。

    transport 注入：{post(url, body, headers) -> {status_code, json}}，用于契约测试不触网；
    真机不注入，走 ProviderAdapter.chat（URL / Key / 超时由 adapter 负责）。
    v36：finalize_llm_call 把「最终描述 LLM」也做成可注入（仅内部/契约用，
    不经 API body），避免回归用例依赖本机 ollama 是否在线。
    """
    src = model_sources.resolve(db, source_id, manifests)
    if src is None:
        return {"ok": False, "error_code": "SOURCE_NOT_FOUND",
                "error_message": f"未知来源：{source_id}"}
    if src["source_kind"] == "integrated":
        return {"ok": False, "error_code": "USE_TASK_SUBMIT",
                "error_message": "集成本地模型请走工作台原任务提交链路（不动 5 模型）"}
    if not (src["capabilities"] or {}).get("vision_image"):
        return {"ok": False, "error_code": "NO_VISION_CAPABILITY",
                "error_message": "该来源未确认视觉能力；纯文本模型不能做视觉反推"}
    if src.get("needs_provider"):
        return {"ok": False, "error_code": "PROVIDER_NOT_REGISTERED",
                "error_message": "该本地模型尚未注册为 Provider；请到 /services「应用于工作台」"
                                 "或 /providers 新建后再提交"}

    # 视频反推：FFmpeg 抽帧 → 多图消息（8 帧 / 1FPS / max_pixels 安全阀沿用 WP5）
    timestamps = None
    paths = list(image_paths or [])
    extract_warnings: list[str] = []
    interleave = False
    if video_path:
        # v31：视频路径与 /api/videos/*、资产预览用同一套白名单，不能只校验帧目录
        vp = Path(video_path or "").resolve()
        if not is_path_allowed(vp, _roots(settings)):
            return {"ok": False, "error_code": "PATH_NOT_ALLOWED",
                    "error_message": "视频路径不在白名单内（设置 → 允许的源目录）"}
        # 存在性交给 video_frames.extract_frames 统一判定（VIDEO_NOT_FOUND），
        # 这样注入 runner 的契约模式与真机走同一套错误码，不重复检查。
        opts = dict(extract or {})
        # v34：max_frames 是用户最终上限（8/10/12/14/16/18），不与能力上限取 min、
        # 不静默降档；候选 ≤ 它全取，> 才按首/中/尾+去重+跳过转场选到它。
        max_frames = max(1, int(opts.get("max_frames", 8)))
        ort_ep = str(opts.get("ort_ep") or video_frames.DEFAULT_ORT_EP)
        selection = bool(opts.get("selection", True))
        interleave = opts.get("timestamp_style") == "per_frame_parts"
        r = video_frames.extract_frames(video_path, item_id=item_id,
                                        strategy=opts.get("strategy", "fixed_fps"),
                                        fps=float(opts.get("fps", 1.0)),
                                        max_frames=max_frames,
                                        max_pixels=int(opts.get("max_pixels", 401408)),
                                        ort_ep=ort_ep, selection=selection,
                                        segment_no=opts.get("segment_no"),
                                        start_s=opts.get("start_s"),
                                        end_s=opts.get("end_s"),
                                        runner=extract_runner, db=db)
        if not r.ok:
            return {"ok": False, "error_code": r.error_code or "EXTRACT_FAILED",
                    "error_message": r.error_message or "抽帧失败"}
        paths = [f.path for f in r.frames]
        timestamps = [f.ts for f in r.frames]
        extract_warnings = list(r.warnings or [])
    images, err = load_images(paths, settings)
    if err:
        return {"ok": False, "error_code": err,
                "error_message": "图片读取失败或路径不在白名单内"}
    mode = "video_frames" if timestamps else (
        "multi_image" if len(images) > 1 else "single_image")
    if len(images) > 1 and not (src["capabilities"] or {}).get("multi_image", False):
        return {"ok": False, "error_code": "MULTI_IMAGE_UNSUPPORTED",
                "error_message": "该来源能力探测未确认多图输入；视频抽帧需要 multi_image=true，"
                                 "请在 /providers 的 capabilities 里声明或改用已确认多图的来源"}

    contract = model_sources.serialize(db, source_id, params, extensions, manifests)
    body_params = dict(contract.get("submission_contract", {}).get("params") or {})
    body_params.update(contract.get("extensions") or {})
    messages, image_mode = build_messages(src, images, instruction=instruction,
                                          timestamps=timestamps,
                                          interleave_timestamps=interleave)
    spec = registry.get(src["provider_id"])
    if spec is None:
        return {"ok": False, "error_code": "PROVIDER_NOT_FOUND"}
    adapter = registry.adapter(src["provider_id"])
    # ② 所选模型即本次调用模型：Provider 配置里的 model_id 可能与来源清单不一致
    # （例如用户手写时留空或填了别名），这里以 ② 的选中值为准，避免请求体 model 为空。
    if not src["model_id"] and not spec.model_id:
        return {"ok": False, "error_code": "PROVIDER_MODEL_ID_EMPTY",
                "error_message": "该 Provider 未配置 model_id；请在 /providers 补全或重新应用"}
    if src["model_id"] and adapter.spec.model_id != src["model_id"]:
        adapter.spec.model_id = src["model_id"]
    api_key = registry.secret(src["provider_id"])
    url = (spec.base_url or "").rstrip("/") + _chat_path(src["adapter"], spec.base_url or "")
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = "Bearer ***"      # 明文 Key 绝不进记录

    started = time.monotonic()
    payload, error_code, error_message = None, None, None
    warnings = [*contract["warnings"], *extract_warnings]
    if transport is not None:
        body, w = adapter.build_chat_request(messages, body_params)
        warnings += w
        try:
            r = transport.post(url, body, headers)
            if r.get("status_code", 500) >= 400:
                error_code, error_message = "HTTP_ERROR", f"上游返回 {r.get('status_code')}"
            else:
                payload = r.get("json")
        except Exception as e:
            error_code, error_message = "NETWORK_ERROR", type(e).__name__
    else:
        res = adapter.chat(messages, body_params, api_key)
        warnings += (res.data or {}).get("warnings", [])
        if res.ok:
            payload = (res.data or {}).get("response")
        else:
            error_code, error_message = res.error_code, res.error_message
    latency = (time.monotonic() - started) * 1000
    text = _first_text(payload) if payload else ""
    if not error_code and not text:
        error_code, error_message = "EMPTY_OUTPUT", "上游返回中未找到可解析的文本内容"

    gid = generation_service.new_generation(db, kind="vision_source", item_id=item_id,
                                            provider_id=src["provider_id"])
    generation_service._set_status(db, gid, "running")
    status = "failed" if error_code else "succeeded"
    generation_service._set_status(
        db, gid, status, output_text=text,
        provider_id=src["provider_id"],
        result_payload_json=json.dumps({"mode": mode, "image_mode": image_mode,
                                        "source_id": source_id,
                                        "error_code": error_code}, ensure_ascii=False))
    version = None
    if status == "succeeded" and _item_exists(db, item_id):
        version = asset_gallery.attach_generation_to_version(
            db, item_id=item_id, generation_id=gid, text=text)
    rid = _vision_run(
        db, generation_id=gid, source_id=source_id,
        source_kind=src["source_kind"], provider_id=src["provider_id"],
        model_id=src["model_id"] or spec.model_id, mode=mode, item_id=item_id,
        image_count=len(images),
        capabilities_snapshot_json=json.dumps(contract["capabilities_snapshot"],
                                              ensure_ascii=False),
        param_schema_version=contract["param_schema_version"],
        params_json=json.dumps(dict(params or {}), ensure_ascii=False),
        extensions_json=json.dumps(contract.get("extensions") or {}, ensure_ascii=False),
        request_url_redacted=model_sources._redact(url), text=text,
        status=status, error_code=error_code,
        warnings_json=json.dumps(warnings, ensure_ascii=False),
        latency_ms=round(latency, 2), simulated=1 if transport is not None else 0)
    # 事件里只有来源、模式、帧数与结构化错误；无 Key / base64 / URL query
    emit(db, "vision_source", rid, "vision_source_" + status,
         {"source_id": source_id, "source_kind": src["source_kind"],
          "mode": mode, "image_mode": image_mode, "image_count": len(images),
          "error_code": error_code, "simulated": transport is not None})
    # v35：多帧推理文本 → 文本 LLM → 最终视频描述（纯附加动作，失败不改变上游结果）
    final_description = None
    if finalize and status == "succeeded" and mode == "video_frames":
        from app.services import video_finalize
        final_description = video_finalize.finalize_description(
            db, registry, text=text,
            item_id=item_id if _item_exists(db, item_id) else None,
            provider_id=finalize_provider_id,
            instruction=finalize_instruction,
            llm_call=finalize_llm_call,
            source_kind="video_frames")
    return {"ok": status == "succeeded", "run_id": rid, "generation_id": gid,
            "source": {"id": source_id, "source_kind": src["source_kind"],
                       "model_id": src["model_id"], "adapter": src["adapter"]},
            "mode": mode, "image_mode": image_mode, "image_count": len(images),
            "text": text, "version": version, "warnings": warnings,
            "capabilities_snapshot": contract["capabilities_snapshot"],
            "param_schema_version": contract["param_schema_version"],
            "submission_contract": contract["submission_contract"],
            "latency_ms": round(latency, 2),
            "simulated": transport is not None,
            "final_description": final_description,
            "error_code": error_code, "error_message": error_message}


def run_segmented_vision(db, registry, *, source_id: str, video_path: str,
                         extract: dict | None = None, item_id: str | None = None,
                         instruction: str = "", params: dict | None = None,
                         extensions: dict | None = None, manifests: dict | None = None,
                         settings=None, transport=None, extract_runner=None,
                         segment_seconds: float = 30.0, merge_provider_id: str | None = None,
                         max_segments: int = 8,
                         finalize: bool = False,
                         finalize_provider_id: str | None = None,
                         finalize_instruction: str = "",
                         finalize_llm_call=None) -> dict:
    """v31：长视频走 API 路线的「分段抽帧 → 分段反推 → 文本 LLM 归并」。

    与集成 worker 的 segmented 任务链路互不干扰：每段调一次 run_vision
    （各自写 generations / vision_runs），再用 video_merge.merge_segments 归并。
    没有条目时只回归并文本，不伪造版本快照；无可用文本 LLM 时降级拼接并标 degraded。
    v36：finalize_llm_call 透传到最终描述步骤，契约测试不依赖本地 LLM 服务在线状态。
    """
    from app.services import ffmpeg_probe, video_merge

    vp = Path(video_path or "").resolve()
    if not is_path_allowed(vp, _roots(settings)):
        return {"ok": False, "error_code": "PATH_NOT_ALLOWED",
                "error_message": "视频路径不在白名单内"}
    if not vp.is_file():
        return {"ok": False, "error_code": "VIDEO_NOT_FOUND",
                "error_message": "视频文件不存在"}
    src = model_sources.resolve(db, source_id, manifests)
    if src is None:
        return {"ok": False, "error_code": "SOURCE_NOT_FOUND",
                "error_message": f"未知来源：{source_id}"}
    if src["source_kind"] == "integrated":
        return {"ok": False, "error_code": "USE_TASK_SUBMIT",
                "error_message": "集成本地模型请走视频任务的分段提交链路"}
    if not (src["capabilities"] or {}).get("multi_image", False):
        return {"ok": False, "error_code": "MULTI_IMAGE_UNSUPPORTED",
                "error_message": "分段抽帧需要多图能力；请在 /providers 声明 capabilities.multi_image"}
    if src.get("needs_provider"):
        return {"ok": False, "error_code": "PROVIDER_NOT_REGISTERED",
                "error_message": "该本地模型尚未注册为 Provider；请到 /services 应用于工作台"}
    pr = ffmpeg_probe.probe_video(vp)
    if not pr.get("ok"):
        return {"ok": False, "error_code": pr.get("error_code") or "PROBE_FAILED",
                "error_message": pr.get("error_message") or "视频探测失败"}
    segments = video_frames.plan_segments(float(pr.get("duration") or 0),
                                          max(1.0, float(segment_seconds)),
                                          max_segments)
    if not segments:
        return {"ok": False, "error_code": "NO_SEGMENTS",
                "error_message": "视频时长/分段参数无法切分，可直接用单次 API 反推"}
    results, warnings = [], []
    for seg in segments:
        ex = {**(extract or {}), "segment_no": int(seg["segment_no"]),
              "start_s": float(seg["start_s"]), "end_s": float(seg["end_s"])}
        r = run_vision(db, registry, source_id=source_id, video_path=video_path,
                       extract=ex, item_id=None, instruction=instruction,
                       params=params, extensions=extensions, manifests=manifests,
                       settings=settings, transport=transport,
                       extract_runner=extract_runner)
        results.append({"segment_no": int(seg["segment_no"]),
                        "start_s": float(seg["start_s"]), "end_s": float(seg["end_s"]),
                        "frame_count": r.get("image_count") or 0,
                        "local_text": r.get("text") or "",
                        "run_id": r.get("run_id"), "ok": bool(r.get("ok")),
                        "error_code": r.get("error_code")})
        warnings.extend(r.get("warnings") or [])
    ok = [r for r in results if r["ok"] and r["local_text"]]
    if not ok:
        return {"ok": False, "error_code": "ALL_SEGMENTS_FAILED",
                "error_message": "全部分段反推失败；检查服务是否启动、能力是否匹配与 ffmpeg",
                "segments": results, "warnings": warnings}
    if len(ok) < len(results):
        warnings.append(f"{len(results) - len(ok)} 个分段失败，归并只用成功分段的描述")
    merged = video_merge.merge_segments(
        db, registry, item_id or None,
        [{k: r[k] for k in ("segment_no", "start_s", "end_s", "frame_count", "local_text")}
         for r in ok],
        merge_provider_id)
    emit(db, "video", item_id or "api-segmented", "api_video_segments_merged",
         {"source_kind": src["source_kind"], "segment_count": len(ok),
          "degraded": merged.get("degraded"), "mode": merged.get("mode")})
    # v35：分段归并结果再交文本 LLM 生成最终视频描述（可选；默认不叠加二次 LLM）
    final_description = None
    if finalize:
        from app.services import video_finalize
        final_description = video_finalize.finalize_description(
            db, registry, text=merged.get("text") or "",
            item_id=item_id if item_id and db.query(
                "SELECT 1 FROM items WHERE id=?", (item_id,)) else None,
            provider_id=finalize_provider_id,
            instruction=finalize_instruction,
            llm_call=finalize_llm_call,
            source_kind="api_segmented_merge")
    return {"ok": True, "source_id": source_id, "mode": "api_segmented_frames",
            "text": merged.get("text") or "", "merge_mode": merged.get("mode"),
            "degraded": bool(merged.get("degraded")),
            "generation_id": merged.get("generation_id"),
            "version_id": merged.get("version_id"),
            "merge_provider_id": merged.get("provider_id"),
            "segments": results, "warnings": warnings,
            "final_description": final_description,
            "simulated": transport is not None,
            "note": ("无条目时不写版本快照；归并降级为拼接" if not item_id else
                     "归并结果已尝试写入条目版本快照")}


def history(db, limit: int = 50) -> dict:
    rows = [dict(r) for r in db.query("SELECT * FROM vision_runs "
                                      "ORDER BY created_at DESC LIMIT ?", (min(limit, 200),))]
    for r in rows:
        for k in ("capabilities_snapshot_json", "params_json", "extensions_json",
                  "warnings_json"):
            r[k.replace("_json", "")] = json.loads(r.pop(k) or "{}")
    return {"items": rows, "total": len(rows)}
