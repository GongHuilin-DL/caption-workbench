"""视频反推 P0 API（WP5–WP7）。

路径白名单与 v17 条目原图端点完全一致：data/ + objects/ + paths.allowed_source_dirs。
视频任务沿用队列/调度器，只在 items.video_extract_json 上附带帧清单。
"""
from __future__ import annotations

import json
import time
import uuid
from pathlib import Path
from typing import Any

from fastapi import APIRouter, File, HTTPException, UploadFile
from pydantic import BaseModel

from app.core.container import container
from app.core.paths import data_dir
from app.core.security import is_path_allowed
from app.services import ffmpeg_probe, model_sources, video_merge
from app.services import frame_detection as fd
from app.services import video_frames as vf
from app.services.events import emit
from app.services.files import UploadTooLarge, objects_dir, store_upload

router = APIRouter(tags=["videos"])

VIDEO_EXT = {".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v"}


def _allowed_roots() -> list[Path]:
    extra = container.settings.get("paths.allowed_source_dirs") or []
    return [data_dir(), objects_dir()] + [Path(d) for d in extra]


def _check_video_path(p: str) -> Path:
    f = Path(p)
    if not f.is_file():
        raise HTTPException(400, "视频文件不存在")
    if not is_path_allowed(f, _allowed_roots()):
        raise HTTPException(403, "路径不在白名单内（可在 设置 → 允许的源目录 添加）")
    return f


class ProbeBody(BaseModel):
    video_path: str


class ExtractBody(BaseModel):
    video_path: str
    strategy: str = "fixed_fps"
    fps: float = vf.DEFAULT_FPS
    max_frames: int = vf.DEFAULT_MAX_FRAMES
    max_pixels: int = vf.DEFAULT_MAX_PIXELS
    item_id: str | None = None
    ort_ep: str = vf.DEFAULT_ORT_EP
    selection: bool = True


class MergeBody(BaseModel):
    item_id: str
    segments: list[dict[str, Any]]
    provider_id: str | None = None
    target_lang: str = "zh-CN"


class VideoTaskBody(BaseModel):
    queue_id: str
    model_id: str
    video_path: str
    extract: dict[str, Any] | None = None
    params: dict[str, Any] = {}
    # v27：分段局部描述 → 文本 LLM 归并（默认关闭，v21 单段链路不变）
    segmented: bool = False
    segment_seconds: float = 30.0
    merge_provider_id: str | None = None
    # v35：视频多帧推理文本 → 文本 LLM → 最终视频描述（任务完成后自动执行）
    finalize: bool = False
    finalize_provider_id: str | None = None
    finalize_instruction: str = ""


class FinalizeBody(BaseModel):
    text: str
    item_id: str | None = None
    provider_id: str | None = None
    instruction: str = ""
    source_kind: str = "video_frames"


@router.post("/api/videos/finalize-description")
def finalize_description(body: FinalizeBody) -> dict:
    """v35：把已有视频反推文本再交文本 LLM 生成最终描述（可手动触发/重试）。"""
    from app.services import video_finalize
    return video_finalize.finalize_description(
        container.db, container.provider_registry, text=body.text,
        item_id=body.item_id, provider_id=body.provider_id,
        instruction=body.instruction, source_kind=body.source_kind)


@router.post("/api/uploads/video")
async def upload_video(files: list[UploadFile] = File(...)) -> list[dict]:
    """沿用图片上传的限额与 hash 去重；只放开视频扩展名，不做缩略图强依赖。"""
    mf = container.settings.get("uploads.max_files")
    mb = container.settings.get("uploads.max_file_mb")
    max_files = int(mf) if mf is not None else 200
    max_bytes = int(float(mb if mb is not None else 50) * 2**20)
    if len(files) > max_files:
        raise HTTPException(413, f"单次最多上传 {max_files} 个文件")
    out = []
    for f in files:
        ext = Path(f.filename or "").suffix.lower()
        if ext not in VIDEO_EXT:
            raise HTTPException(400, f"不支持的视频类型：{f.filename}（允许 {sorted(VIDEO_EXT)}）")
        try:
            r = store_upload(f.file, f.filename, max_bytes=max_bytes)
        except UploadTooLarge as e:
            raise HTTPException(413, str(e))
        emit(container.db, "system", r["hash"], "video_object_stored",
             {"filename": r["filename"], "size": r["size"]})
        out.append(r)
    return out


def _video_model_reason(m) -> str:
    raw = m.raw or {}
    mode = raw.get("input_mode") or []
    if isinstance(mode, str):
        mode = [mode]
    video = raw.get("video") or {}
    if not video.get("supported") and "video_frames" not in mode:
        return "manifest 未声明 video_frames 输入模式：该 worker 不接受多图消息，无法承载抽帧反推"
    return "manifest.video.supported=false"


@router.get("/api/videos/model-options")
def video_model_options() -> dict:
    """① 视频面板来源/模型下拉的真相来源：四类来源、哪些可用、哪些被排除、为什么。

    v33：与 ② 的 /api/model-sources 完全同口径（同一份 list_sources + 能力过滤），
    只多加一层「能否承载视频抽帧的多图消息」判定：
      integrated → manifest 的 video_frames / video.supported；
      ollama / llama_cpp / cloud → 显式 multi_image 或 vision_video（v31 口径）。
    route 决定提交走本地调度器还是云端/本地 API。
    """
    reg = container.worker_manager.registry
    manifests = reg.scan()
    supported, excluded = [], []
    for mid, m in sorted(manifests.items()):
        raw = m.raw or {}
        mode = raw.get("input_mode") or []
        if isinstance(mode, str):
            mode = [mode]
        video = raw.get("video") or {}
        ok = bool(video.get("supported") or "video_frames" in mode)
        row = {"model_id": mid, "display_name": m.display_name,
               "category": m.category, "conda_env_name": m.conda_env_name,
               "input_mode": list(mode), "video": dict(video),
               "enabled": bool(raw.get("enabled", True))}
        if ok:
            supported.append(row)
        else:
            excluded.append({**row, "reason": _video_model_reason(m)})

    data = model_sources.list_sources(container.db, manifests)
    kinds = list(model_sources.SOURCE_KINDS)
    by_source: dict = {k: [] for k in kinds}
    excluded_sources: list[dict] = []
    for x in data["items"]:
        kind = x["source_kind"]
        carry = bool(x.get("multi_image") or x.get("video_supported"))
        item = {**x, "route": "scheduler" if kind == "integrated" else "api",
                "needs_verification": bool(x["capabilities"].get("needs_verification")),
                "vision_verified": bool(x["capabilities"].get("vision_verified")),
                "projector": x["capabilities"].get("projector", "")}
        if carry:
            by_source[kind].append(item)
        else:
            excluded_sources.append({
                "id": x["id"], "source_kind": kind, "label": x["label"],
                "reason": ("manifest 未声明 video_frames / video.supported：单图 worker "
                           "不接受多图消息" if kind == "integrated" else
                           "云端 Provider 只声明单图视觉，未勾 multi_image / vision_video；"
                           "到 /providers → 能力补勾后才能承载视频抽帧"),
            })
    sources = [it for k in kinds for it in by_source[k]]
    return {
        "supported": supported, "excluded": excluded,
        "supported_count": len(supported), "excluded_count": len(excluded),
        "sources": sources, "by_source": by_source,
        "source_kinds": kinds,
        "source_kind_options": [
            {"label": f"{k}（{len(by_source[k])}）", "value": k,
             "count": len(by_source[k]),
             "route": "scheduler" if k == "integrated" else "api"}
            for k in kinds],
        "excluded_sources": excluded_sources,
        "count": len(sources),
        "route_note": "与 ② 同源：integrated 走原任务调度器（队列 + manifest worker），"
                      "ollama / llama_cpp / cloud 走 FFmpeg 抽帧 → 多图消息（逐帧时间戳）"
                      "→ 视觉模型 API，不走队列调度器。提交按钮按所选来源自动路由。",
        "criterion": "视频抽帧必须组成多图消息：integrated 看 manifest 的 video_frames / "
                     "video.supported；其余三类看显式 multi_image / vision_video。"
                     "纯文本模型、单图云端 Provider、stale 行一律不静默放行。",
        "note": "视频反推 P0 用 FFmpeg 抽帧组成多图消息，只有 manifest 声明 "
                "video_frames / video.supported 的 worker 能承载；① 的模型下拉现在与 ② "
                "完全同源（四类来源），visual 能力以 /api/show 的 vision+Projector 或 "
                "/props 的 mmproj 为准。",
        "manifest_errors": reg.errors,
    }


@router.get("/api/videos/tools")
def tools() -> dict:
    return {"ffmpeg": ffmpeg_probe.tool_status(),
            "strategies": list(vf.FRAME_STRATEGIES),
            "strategy_info": {
                "fixed_fps": {"vf": f"fps={vf.DEFAULT_FPS}",
                              "principle": "按时间轴等间隔重采样，帧间隔固定 1/fps，不做画面内容判断"},
                "keyframes": {"vf": "select='eq(pict_type,I)'",
                              "principle": "读码流帧类型标记选 I 帧（GOP 关键帧），不解码做像素比对；"
                                          "GOP 越长帧越少，无 I 帧时会明确报错"},
                "scene_change": {"vf": f"select='gt(scene,{vf.SCENE_THRESHOLD})'",
                                 "principle": "ffmpeg scene 滤镜逐帧算相邻帧像素差异的场景变化分数(0..1)，"
                                             f"取分数 > {vf.SCENE_THRESHOLD} 的帧；静帧多的视频可能一帧都选不出"},
                "scene_content": {"vf": "PySceneDetect AdaptiveDetector + ThresholdDetector",
                                  "principle": "HSV 三通道平均差 + 前后窗口滚动比值（抗快速摇镜）找硬切，"
                                              "平均亮度越阈值补淡入淡出；零 GPU 算力成本，需 scenedetect + opencv"},
                "scene_transnet": {"vf": "TransNetV2 ONNX (100×27×48 窗口)",
                                   "principle": "扩张卷积看 100 帧时序上下文，逐帧输出镜头边界概率，"
                                               "连续超阈帧判渐变转场；ORT CPU/GPU EP 可选，GPU 不可用时回退 CPU"},
            },
            "detectors": fd.detector_status(),
            "ort_eps": list(vf.ORT_EPS),
            "max_frames_choices": list(vf.MAX_FRAMES_CHOICES),
            "selection_rule": "候选帧数 ≤ max_frames 全部保留；超过则按首/中/尾 + 去重 + 跳过渐变转场"
                              "选到 max_frames 帧。max_frames 是用户最终上限，不与来源能力上限取 min；"
                              "OOM/offload 由用户调档位",
            "timestamp_source": "非固定 FPS 策略从 showinfo 的 pts_time 还原真实帧时间；"
                                "新检测策略用 detector_pts，解析失败时退化为均匀估算并给 warning",
            "defaults": {"max_frames": vf.DEFAULT_MAX_FRAMES, "fps": vf.DEFAULT_FPS,
                         "max_pixels": vf.DEFAULT_MAX_PIXELS,
                         "max_new_tokens": vf.DEFAULT_MAX_NEW_TOKENS,
                         "ort_ep": vf.DEFAULT_ORT_EP}}


@router.post("/api/videos/probe")
def probe(body: ProbeBody) -> dict:
    f = _check_video_path(body.video_path)
    r = ffmpeg_probe.probe_video(f)
    if not r.get("ok"):
        return r
    r["segments"] = vf.plan_segments(r["duration"])
    return r


@router.get("/api/videos/vram-ladder")
def get_vram_ladder(width: int = 1280, height: int = 720,
                    max_pixels: int = vf.DEFAULT_MAX_PIXELS) -> dict:
    return vf.vram_ladder(width, height, max_pixels)


@router.post("/api/videos/extract")
def extract(body: ExtractBody) -> dict:
    f = _check_video_path(body.video_path)
    r = vf.extract_frames(
        str(f), item_id=body.item_id, strategy=body.strategy, fps=body.fps,
        max_frames=body.max_frames, max_pixels=body.max_pixels,
        ort_ep=body.ort_ep, selection=body.selection,
        probe=ffmpeg_probe.probe_video(f), db=container.db)
    out = r.to_dict()
    if not r.ok:
        return out
    emit(container.db, "video", body.item_id or "extract", "frames_extracted",
         {"strategy": r.strategy, "count": len(r.frames),
          "max_pixels": r.params["max_pixels"]})
    if body.item_id:
        container.db.execute(
            "UPDATE items SET video_extract_json=?, updated_at=? WHERE id=?",
            (vf.extract_payload(r), time.time(), body.item_id))
    return out


@router.post("/api/videos/merge")
def merge(body: MergeBody) -> dict:
    if not container.db.query("SELECT 1 FROM items WHERE id=?", (body.item_id,)):
        raise HTTPException(404, "item not found")
    return video_merge.merge_segments(container.db, container.provider_registry,
                                      body.item_id, body.segments,
                                      body.provider_id, body.target_lang)


class MergeFromTaskBody(BaseModel):
    task_id: str
    provider_id: str | None = None
    target_lang: str = "zh-CN"


@router.get("/api/videos/task-segments/{task_id}")
def task_segments(task_id: str) -> dict:
    """分段局部描述清单（归并前的可读检查）。"""
    r = video_merge.segments_from_task(container.db, task_id)
    if not r["ok"]:
        raise HTTPException(404 if r["error_code"] == "TASK_NOT_FOUND" else 400,
                            r["error_message"])
    return r


@router.post("/api/videos/merge-from-task")
def merge_from_task(body: MergeFromTaskBody) -> dict:
    """分段局部描述 → 文本 LLM 归并：自动取任务实际推理结果，无需手填 segments。"""
    r = video_merge.segments_from_task(container.db, body.task_id)
    if not r["ok"]:
        raise HTTPException(404 if r["error_code"] == "TASK_NOT_FOUND" else 400,
                            r["error_message"])
    if not r["segments"]:
        raise HTTPException(400, "任务没有分段条目")
    merged = video_merge.merge_segments(
        container.db, container.provider_registry,
        r["primary_item_id"], r["segments"],
        body.provider_id or r["merge_provider_id"], body.target_lang)
    emit(container.db, "video", body.task_id, "video_segments_merged",
         {"segment_count": len(r["segments"]), "mode": merged.get("mode"),
          "degraded": merged.get("degraded"), "generation_id": merged.get("generation_id")})
    return {**merged, "task_id": body.task_id,
            "segments": [{"segment_no": s["segment_no"], "start_s": s["start_s"],
                          "end_s": s["end_s"], "local_text": s["local_text"],
                          "item_id": s["item_id"]} for s in r["segments"]],
            "missing_text": r["missing_text"]}


@router.get("/api/videos/segments/{item_id}")
def segments(item_id: str) -> dict:
    rows = container.db.query(
        "SELECT * FROM video_segments WHERE item_id=? ORDER BY segment_no", (item_id,))
    return {"items": [dict(r) for r in rows]}


@router.post("/api/videos/tasks")
def create_video_task(body: VideoTaskBody) -> dict:
    if not container.db.query("SELECT 1 FROM queues WHERE id=?", (body.queue_id,)):
        raise HTTPException(404, "queue not found")
    m = container.worker_manager.registry.get(body.model_id)
    if m is None:
        raise HTTPException(404, f"model not found: {body.model_id}")
    video = (m.raw.get("video") or {})
    modes = m.raw.get("input_mode") or []
    if not video.get("supported") or "video_frames" not in modes:
        raise HTTPException(400, f"{body.model_id} 不支持 video_frames；"
                            "视频反推 P0 请用 Qwen2.5-VL-3B（fp16 / awq）")
    f = _check_video_path(body.video_path)

    ext = body.extract or {}
    strategy = ext.get("strategy", "fixed_fps")
    # v34：max_frames 是用户最终上限；候选 ≤ 它全取，> 才按首/中/尾+去重选到它。
    # 不再与 manifest.video.max_frames / 来源能力上限取 min，也不静默降档。
    max_frames = max(1, int(ext.get("max_frames") or vf.DEFAULT_MAX_FRAMES))
    ort_ep = str(ext.get("ort_ep") or vf.DEFAULT_ORT_EP)
    selection = bool(ext.get("selection", True))
    fps = float(ext.get("fps") or video.get("fps") or vf.DEFAULT_FPS)
    max_pixels = int(ext.get("max_pixels") or video.get("max_pixels") or vf.DEFAULT_MAX_PIXELS)
    pr = ffmpeg_probe.probe_video(f)
    if not pr.get("ok"):
        raise HTTPException(400, f"视频探测失败：{pr.get('error_code')} "
                            f"{pr.get('error_message') or ''}")

    task_id, iid, now = uuid.uuid4().hex, uuid.uuid4().hex, time.time()
    meta = {"strategy": strategy, "fps": fps, "max_frames": max_frames,
            "max_pixels": max_pixels, "video": f.name,
            "duration": pr.get("duration"), "width": pr.get("width"),
            "height": pr.get("height"),
            # v35：最终描述 LLM 配置（单段/分段任务共用，完成后由调度器执行）
            "finalize": bool(body.finalize),
            "finalize_provider_id": body.finalize_provider_id,
            "finalize_instruction": body.finalize_instruction,
            "primary_item_id": iid}
    segmented = bool(body.segmented)
    segments = vf.plan_segments(float(pr.get("duration") or 0),
                                max(1.0, float(body.segment_seconds))) if segmented else []
    if segmented:
        meta.update({"segmented": True, "segment_count": len(segments),
                     "segment_seconds": body.segment_seconds,
                     "merge_provider_id": body.merge_provider_id,
                     "primary_item_id": iid})
    container.db.execute(
        "INSERT INTO tasks(id,queue_id,model_id,kind,status,priority,"
        " effective_params_json,video_extract_json,created_at,updated_at) "
        "VALUES(?,?,?, 'video', 'pending', 0, ?, ?, ?, ?)",
        (task_id, body.queue_id, body.model_id,
         json.dumps({**body.params, "max_frames": max_frames, "max_pixels": max_pixels,
                     "max_new_tokens": int(video.get("max_new_tokens") or 512)},
                    ensure_ascii=False),
         json.dumps(meta, ensure_ascii=False), now, now))
    # 抽帧先落盘；失败时任务仍创建但标出阻塞原因，不静默排队等死
    if segmented and segments:
        results = []
        for seg in segments:
            r = vf.extract_frames(
                str(f), item_id=iid, strategy=strategy, fps=fps,
                max_frames=max_frames, max_pixels=max_pixels, probe=pr,
                ort_ep=ort_ep, selection=selection,
                db=container.db, segment_no=int(seg["segment_no"]),
                start_s=float(seg["start_s"]), end_s=float(seg["end_s"]))
            payload = json.loads(vf.extract_payload(r))
            payload.update({"segment_no": seg["segment_no"],
                            "start_s": seg["start_s"], "end_s": seg["end_s"]})
            item_id = iid if seg["segment_no"] == 0 else uuid.uuid4().hex
            container.db.execute(
                "INSERT INTO items(id,task_id,idx,kind,status,source_ref,video_extract_json,"
                " created_at,updated_at) VALUES(?,?,?,'video','pending',?,?,?,?)",
                (item_id, task_id, int(seg["segment_no"]), str(f),
                 json.dumps(payload, ensure_ascii=False), now, now))
            results.append((seg, r))
        bad = next((r for _, r in results if not r.ok), None)
        frames = sum(len(r.frames) for _, r in results)
        emit(container.db, "task", task_id, "video_task_submitted",
             {"model_id": body.model_id, "strategy": strategy, "frames": frames,
              "segmented": True, "segment_count": len(segments),
              "extract_ok": bad is None})
        if bad is not None:
            return {"task_id": task_id, "item_id": iid, "extract_ok": False,
                    "segmented": True, "segment_count": len(segments),
                    "error_code": bad.error_code, "error_message": bad.error_message,
                    "hint": "任务已创建但某段抽帧失败；修复 ffmpeg/路径后可在该条目重试"}
        container.scheduler.wake()
        return {"task_id": task_id, "item_id": iid, "extract_ok": True,
                "segmented": True, "segment_count": len(segments),
                "frames": frames, "strategy": strategy,
                "merge_provider_id": body.merge_provider_id,
                "hint": "每段生成一条局部描述；任务完成后可用文本 LLM 归并（/api/videos/merge-from-task 或面板按钮）"}
    r = vf.extract_frames(
        str(f), item_id=iid, strategy=strategy, fps=fps, max_frames=max_frames,
        max_pixels=max_pixels, probe=pr, ort_ep=ort_ep, selection=selection,
        db=container.db)
    container.db.execute(
        "INSERT INTO items(id,task_id,idx,kind,status,source_ref,video_extract_json,"
        " created_at,updated_at) VALUES(?,?,0,'video','pending',?,?,?,?)",
        (iid, task_id, str(f), vf.extract_payload(r), now, now))
    emit(container.db, "task", task_id, "video_task_submitted",
         {"model_id": body.model_id, "strategy": strategy,
          "frames": len(r.frames), "extract_ok": r.ok, "segmented": False})
    if not r.ok:
        return {"task_id": task_id, "item_id": iid, "extract_ok": False,
                "error_code": r.error_code, "error_message": r.error_message,
                "hint": "任务已创建但抽帧失败；修复 ffmpeg/路径后可在该条目重试"}
    container.scheduler.wake()
    return {"task_id": task_id, "item_id": iid, "extract_ok": True,
            "frames": len(r.frames), "strategy": strategy, "segmented": False}
