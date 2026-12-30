"""FFmpeg 抽帧 + 帧资产登记 + 显存阶梯估算（WP5）。

三种策略：固定 FPS / 关键帧 / 场景变化；帧时间戳文本落盘；
帧落盘为内部资产（assets + item_assets，003_platform 已建表）。
8GB 安全阀：max_frames=8、fps=1.0、max_pixels=401408、max_new_tokens=512。
"""
from __future__ import annotations

import json
import math
import re
import time
import uuid
from dataclasses import asdict, dataclass
from pathlib import Path

from app.core.paths import data_dir
from app.core.security import is_path_allowed
from app.services import ffmpeg_probe
from app.services import frame_detection as fd

# v34：策略扩到 5 项（旧 3 项保留，保证旧任务重跑口径可还原）
FRAME_STRATEGIES = fd.FRAME_STRATEGIES
MAX_FRAMES_CHOICES = fd.MAX_FRAMES_CHOICES
DEFAULT_ORT_EP = fd.DEFAULT_ORT_EP
ORT_EPS = fd.ORT_EPS
SCENE_THRESHOLD = 0.4              # ffmpeg scene 滤镜的场景变化分数阈值
DEFAULT_MAX_FRAMES = 8
DEFAULT_FPS = 1.0
DEFAULT_MAX_PIXELS = 401408          # = 512*28*28 → 每帧约 512 视觉 token，8 帧约 4096
DEFAULT_MAX_NEW_TOKENS = 512
PATCH = 28                            # Qwen-VL 图像 token ≈ (W/28)×(H/28)
VRAM_BUDGET_MB = 8192
SAFE_VRAM_RATIO = 0.80               # 8GB 卡留 20% 给系统/其它进程


@dataclass
class Frame:
    index: int
    path: str
    ts: float
    strategy: str

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class ExtractResult:
    ok: bool
    frames: list[Frame]
    strategy: str
    params: dict
    timestamps_path: str | None = None
    error_code: str | None = None
    error_message: str | None = None
    warnings: list[str] | None = None

    def to_dict(self) -> dict:
        return {"ok": self.ok, "frames": [f.to_dict() for f in self.frames],
                "strategy": self.strategy, "params": self.params,
                "timestamps_path": self.timestamps_path,
                "error_code": self.error_code, "error_message": self.error_message,
                "warnings": self.warnings or []}


def scale_to_max_pixels(width: int, height: int, max_pixels: int) -> tuple[int, int]:
    """按总像素（宽×高）等比缩放，且对齐到 28 的倍数（实话原则：不是宽或高）。"""
    if width <= 0 or height <= 0:
        return 0, 0
    ratio = min(1.0, math.sqrt(max_pixels / float(width * height)))
    w = max(PATCH, int(width * ratio) // PATCH * PATCH)
    h = max(PATCH, int(height * ratio) // PATCH * PATCH)
    return w, h


def estimate_visual_tokens(width: int, height: int, max_pixels: int,
                           n_frames: int) -> int:
    w, h = scale_to_max_pixels(width, height, max_pixels)
    return int((w / PATCH) * (h / PATCH)) * max(1, n_frames)


def vram_ladder(width: int = 1280, height: int = 720,
                max_pixels: int = DEFAULT_MAX_PIXELS,
                frame_counts=(1, 4, 8, 12, 16, 18),
                base_model_mb: float = 3800.0,
                mb_per_1k_visual_tokens: float = 210.0) -> dict:
    """1/4/8/16 帧阶梯压测的**估算版**（沙盒无 GPU，用契约给出 OOM 边界）。

    真机 OOM 边界需用户用 WP15 的压测确认；这里给出可解释的估算与风险等级。
    """
    rows = []
    for n in frame_counts:
        tokens = estimate_visual_tokens(width, height, max_pixels, n)
        est = base_model_mb + tokens / 1000.0 * mb_per_1k_visual_tokens
        ratio = est / (VRAM_BUDGET_MB * SAFE_VRAM_RATIO)
        risk = "low" if ratio < 0.8 else ("medium" if ratio < 1.0 else "high")
        rows.append({"frames": n, "visual_tokens": tokens,
                     "est_vram_mb": round(est), "budget_ratio": round(ratio, 3),
                     "risk": risk, "within_8gb": est <= VRAM_BUDGET_MB * SAFE_VRAM_RATIO,
                     "over_max_frames": n > DEFAULT_MAX_FRAMES})
    first_high = next((r["frames"] for r in rows if r["risk"] == "high"), None)
    return {"base_model_mb": base_model_mb, "max_pixels": max_pixels,
            "budget_mb": VRAM_BUDGET_MB * SAFE_VRAM_RATIO,
            "items": rows, "oom_boundary_frames_est": first_high,
            "note": "估算值；真机 OOM 边界以 WP15 压测为准"}
ladder = vram_ladder  # 兼容别名


def offload_conflicts(params: dict, n_frames: int,
                      max_pixels: int = DEFAULT_MAX_PIXELS) -> list[str]:
    """offload 与高帧数 / 高分辨率互斥（决策 1 验收项）。"""
    warnings: list[str] = []
    offload = bool(params.get("offload") or params.get("cpu_offload")
                   or params.get("offload_supported"))
    # v34：按用户裁决，警告只提示、不阻断；OOM/offload 由用户自行调 max_frames 档位
    if offload and n_frames > DEFAULT_MAX_FRAMES:
        warnings.append(f"CPU offload 与 {n_frames} 帧（>{DEFAULT_MAX_FRAMES}）互斥（仅提示不阻断）："
                        "只解决能否启动，不保证交互延迟；如出现卡顿/换页请调低抽帧档位")
    if offload and max_pixels > DEFAULT_MAX_PIXELS:
        warnings.append(f"CPU offload 与 max_pixels={max_pixels}（>{DEFAULT_MAX_PIXELS}）互斥（仅提示不阻断），显存压力偏高")
    if n_frames > DEFAULT_MAX_FRAMES:
        warnings.append(f"帧数 {n_frames} 超过 8 帧安全阀（仅提示不阻断）；若推理 OOM 或触发 offload，"
                        "请在 ① 的抽帧档位里调低（8/10/12/14/16/18 可选）")
    return warnings


def plan_segments(duration: float, segment_seconds: float = 30.0,
                  max_segments: int = 8) -> list[dict]:
    """长视频分段（WP7 两段式归并的切分依据）。"""
    if duration <= 0 or segment_seconds <= 0:
        return []
    n = min(max_segments, max(1, math.ceil(duration / segment_seconds)))
    step = duration / n
    return [{"segment_no": i, "start_s": round(i * step, 3),
             "end_s": round(min(duration, (i + 1) * step), 3)} for i in range(n)]


def build_ffmpeg_args(video: str, out_dir: Path, *, strategy: str,
                      fps: float, max_frames: int, max_pixels: int,
                      width: int = 0, height: int = 0,
                      start_s: float | None = None,
                      end_s: float | None = None) -> list[str]:
    out_dir.mkdir(parents=True, exist_ok=True)
    pattern = str(out_dir / "frame_%03d.jpg")
    if strategy == "keyframes":
        # 码流层 I 帧（GOP 关键帧），不解码做像素比对
        vf = "select='eq(pict_type,I)'"
    elif strategy == "scene_change":
        # ffmpeg 的 scene 滤镜逐帧算场景变化分数（0..1），gt 取超阈值的帧
        vf = f"select='gt(scene,{SCENE_THRESHOLD})'"
    else:
        vf = f"fps={fps}"
    if width and height:
        w, h = scale_to_max_pixels(width, height, max_pixels)
        vf = f"{vf},scale={w}:{h}"
    # showinfo 把每帧真实 pts_time 打到 stderr，供抽帧层解析（原实现是均匀估算）
    vf = f"{vf},showinfo"
    seek = ["-ss", f"{float(start_s):.3f}"] if start_s else []
    dur = (["-t", f"{max(0.1, float(end_s) - float(start_s or 0)):.3f}"]
           if end_s and start_s is not None else [])
    args = ["ffmpeg", "-y", "-v", "error", *seek, "-i", video, *dur,
            "-vf", vf, "-vsync", "vfr",
            "-frames:v", str(max_frames), "-q:v", "3", pattern]
    return args


def parse_showinfo_pts(stderr: str) -> list[float]:
    """从 ffmpeg showinfo 的 stderr 提取每个输出帧的真实 pts_time（秒）。

    showinfo 形如：… n:0 pts:1234 pts_time:0.041708 pos:… 。
    解析不到时返回空列表，由调用方退回均匀估算并显式 warning，不伪装精确。
    """
    return [float(m) for m in re.findall(r"pts_time:\s*([0-9]+(?:\.[0-9]+)?)",
                                         stderr or "")]


def _timestamps_from_frames(out_dir: Path, strategy: str, fps: float,
                            frames: list[Frame]) -> str:
    """帧时间戳文本落盘：index<TAB>ts<TAB>filename。"""
    path = out_dir / "frames.txt"
    lines = [f"# strategy={strategy} fps={fps} count={len(frames)}"]
    for f in frames:
        lines.append(f"{f.index}\t{f.ts:.3f}\t{Path(f.path).name}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return str(path)


def register_frame_assets(db, item_id: str, frames: list[Frame]) -> int:
    """帧登记为内部资产（role=frame），引用计数由 assets 表承担。"""
    now = time.time()
    n = 0
    for f in frames:
        aid = uuid.uuid4().hex
        db.execute("INSERT INTO assets(id,kind,path,media_type,created_at) "
                   "VALUES(?, 'local', ?, 'image/jpeg', ?)",
                   (aid, f.path, now))
        db.execute("INSERT INTO item_assets(id,item_id,asset_id,role,created_at) "
                   "VALUES(?,?,?, 'frame', ?)",
                   (uuid.uuid4().hex, item_id, aid, now))
        n += 1
    return n


def extract_frames(video: str, *, item_id: str | None = None,
                   strategy: str = "fixed_fps", fps: float = DEFAULT_FPS,
                   max_frames: int = DEFAULT_MAX_FRAMES,
                   max_pixels: int = DEFAULT_MAX_PIXELS,
                   width: int = 0, height: int = 0,
                   out_root: Path | None = None,
                   probe: dict | None = None,
                   runner=None, db=None,
                   segment_no: int | None = None,
                   start_s: float | None = None,
                   end_s: float | None = None,
                   ort_ep: str = DEFAULT_ORT_EP,
                   selection: bool = False,
                   detector=None, ort_session_factory=None,
                   fingerprint=None) -> ExtractResult:
    """抽帧主入口。runner 可注入（沙盒无 ffmpeg 时用契约回归）。

    v27：可选 segment_no/start_s/end_s 用于「分段局部描述 → 文本 LLM 归并」。
    v34：selection=False 走 v21~v33 原路径（旧任务重跑口径，逐字节兼容）；
         selection=True 走「检测器给候选 → 首/中/尾+去重+跳过转场 → 按时间二次解码」，
         max_frames 是用户最终上限，不与能力上限取 min。
    """
    params = {"strategy": strategy, "fps": fps, "max_frames": max_frames,
              "max_pixels": max_pixels, "width": width, "height": height,
              "segment_no": segment_no, "start_s": start_s, "end_s": end_s,
              "selection": bool(selection), "ort_ep": ort_ep}
    if strategy not in FRAME_STRATEGIES:
        return ExtractResult(False, [], strategy, params,
                             error_code="INVALID_STRATEGY",
                             error_message=f"策略必须是 {FRAME_STRATEGIES}")
    if max_frames < 1:
        return ExtractResult(False, [], strategy, params,
                             error_code="INVALID_INPUT", error_message="max_frames 必须 >= 1")
    p = Path(video)
    if not p.is_file():
        return ExtractResult(False, [], strategy, params,
                             error_code="VIDEO_NOT_FOUND", error_message="视频文件不存在")
    root = Path(out_root) if out_root else data_dir() / "frames"
    base_dir = root / (item_id or uuid.uuid4().hex[:12])
    out_dir = base_dir / f"seg{segment_no:02d}" if segment_no is not None else base_dir
    if not is_path_allowed(out_dir, [data_dir(), root.resolve()]):
        return ExtractResult(False, [], strategy, params,
                             error_code="PATH_NOT_ALLOWED", error_message="帧目录不在白名单内")
    if probe is None:
        probe = ffmpeg_probe.probe_video(p)
    if not probe.get("ok"):
        return ExtractResult(False, [], strategy, params,
                             error_code=probe.get("error_code"),
                             error_message=probe.get("error_message"))
    if not width or not height:
        width, height = int(probe.get("width") or 0), int(probe.get("height") or 0)

    warnings = offload_conflicts({}, max_frames, max_pixels)
    if selection:
        return _extract_selected(str(p), out_dir, strategy=strategy, fps=fps,
                                 max_frames=max_frames, max_pixels=max_pixels,
                                 width=width, height=height, params=params,
                                 probe=probe, warnings=warnings, runner=runner,
                                 db=db, item_id=item_id, ort_ep=ort_ep,
                                 detector=detector,
                                 ort_session_factory=ort_session_factory,
                                 fingerprint=fingerprint,
                                 start_s=start_s, end_s=end_s)
    args = build_ffmpeg_args(str(p), out_dir, strategy=strategy, fps=fps,
                             max_frames=max_frames, max_pixels=max_pixels,
                             width=width, height=height,
                             start_s=start_s, end_s=end_s)
    if runner is None:
        if not ffmpeg_probe.ffmpeg_available():
            return ExtractResult(False, [], strategy, params,
                                 error_code="FFMPEG_MISSING",
                                 error_message="ffmpeg 不可用")
        runner = ffmpeg_probe._run
    r = runner(args)
    if not r.get("ok"):
        return ExtractResult(False, [], strategy, params,
                             error_code=r.get("error_code"),
                             error_message=r.get("error_message"))

    produced = sorted(out_dir.glob("frame_*.jpg"))
    if not produced:
        return ExtractResult(False, [], strategy, params,
                             error_code="NO_FRAMES_EXTRACTED",
                             error_message=(f"{strategy} 策略未选出任何帧："
                                           + ("视频可能没有 I 帧或码流信息异常，可改用固定 FPS"
                                              if strategy == "keyframes" else
                                              f"场景变化分数均未超过 {SCENE_THRESHOLD}，"
                                              "可改用固定 FPS 或关键帧")))
    # ffmpeg 的 -vf 合并后 scale 会重复 -vf；真实运行由 build_ffmpeg_args 保证一次
    step = 1.0 / fps if fps > 0 else 1.0
    offset = float(start_s or 0)
    pts = parse_showinfo_pts(str(r.get("stderr") or ""))
    if strategy != "fixed_fps" and len(pts) >= len(produced):
        # 关键帧 / 场景变化：帧间隔不规则，必须用 showinfo 的真实 pts_time
        times = pts[:len(produced)]
        ts_source = "showinfo_pts"
        # -ss 输入侧 seek 通常把时间戳复位到 0；个别版本/格式会保留绝对 pts。
        # 首帧已接近段起点时不再叠加 offset，避免时间翻倍。
        if start_s and times and times[0] >= float(start_s) - 0.5:
            offset = 0.0
    else:
        times = [i * step for i in range(len(produced))]
        ts_source = "uniform_estimate"
        if strategy != "fixed_fps":
            warnings.append("未取到 showinfo 的 pts_time，帧时间戳退化为按 fps 均匀估算"
                            "（关键帧/场景变化下不精确）；请确认 ffmpeg 版本支持 showinfo")
    frames = [Frame(index=i + 1, path=str(f), ts=round(offset + t, 3),
                    strategy=strategy)
              for i, (f, t) in enumerate(zip(produced, times))]
    params["ts_source"] = ts_source
    ts_path = _timestamps_from_frames(out_dir, strategy, fps, frames)
    if db is not None and item_id:
        n = register_frame_assets(db, item_id, frames)
        warnings.append(f"已登记 {n} 个帧资产（role=frame）")
    return ExtractResult(True, frames, strategy, params,
                         timestamps_path=ts_path, warnings=warnings)


def _extract_selected(video: str, out_dir: Path, *, strategy: str, fps: float,
                      max_frames: int, max_pixels: int, width: int, height: int,
                      params: dict, probe: dict, warnings: list[str], runner,
                      db, item_id: str | None, ort_ep: str, detector,
                      ort_session_factory, fingerprint,
                      start_s: float | None, end_s: float | None) -> ExtractResult:
    """v34 选择路径：候选检测 → 首/中/尾+去重+跳过转场 → 按时间二次解码。

    v35：真机（未注入 runner）必须先解析 ffmpeg runner 再做候选扫描；
    v34 把解析放在最后，导致 keyframes / scene_change 在真机直接 FFMPEG_MISSING。
    """
    if runner is None:
        if not ffmpeg_probe.ffmpeg_available():
            # 让 detect_candidates 自己给结构化错误（注入式 runner 的契约模式仍可用）
            pass
        else:
            runner = ffmpeg_probe._run
    c = fd.detect_candidates(strategy=strategy, video=video, probe=probe, fps=fps,
                             scene_threshold=SCENE_THRESHOLD, ort_ep=ort_ep,
                             runner=runner, detector=detector,
                             ort_session_factory=ort_session_factory,
                             start_s=start_s, end_s=end_s)
    if not c.ok:
        return ExtractResult(False, [], strategy, params,
                             error_code=c.error_code, error_message=c.error_message,
                             warnings=warnings + c.warnings)
    # v35：生产路径接入真实灰度指纹；注入式 runner（沙盒契约模式）不额外解码，
    # 但会把「去重未生效」如实标进 warnings，绝不静默当成已去重。
    kept_preview = [t for t in c.times
                    if not any(a <= t <= b for a, b in c.transitions)]
    if (fingerprint is None and len(kept_preview) > max_frames
            and runner is ffmpeg_probe._run):
        fingerprint = fd.make_gray_fingerprint(video, c.times, runner,
                                                out_dir / "_gray")
    times, info = fd.select_frame_times(c.times, max_frames, c.transitions, fingerprint)
    if not times:
        return ExtractResult(False, [], strategy, params,
                             error_code="NO_FRAMES_EXTRACTED",
                             error_message="候选帧经跳过转场/去重后为空，可改用固定 FPS",
                             warnings=warnings + c.warnings)
    params.update({"detector": c.detector, "ort_ep": c.ort_ep,
                   "candidate_count": info["candidate_count"],
                   "selection_rule": info["selection_rule"],
                   "skipped_transitions": info["skipped_transitions"],
                   "dedupe_removed": info["dedupe_removed"],
                   "ts_source": "detector_pts"})
    warnings = warnings + c.warnings
    if info["selection_rule"] != "all_candidates":
        warnings.append(f"CANDIDATES_TRUNCATED：候选 {info['candidate_count']} 帧，"
                        f"按首/中/尾+去重选到 {len(times)} 帧")
        if not info["dedupe_applied"]:
            warnings.append("DEDUPE_NOT_APPLIED：无可用 32×18 灰度指纹，本次只做"
                            "首/中/尾覆盖与跳过转场，未做相似度去重")
    if max_frames > DEFAULT_MAX_FRAMES:
        warnings.append(f"MAX_FRAMES_OVER_8：档位 {max_frames} 帧；若 OOM/offload 请调低档位")

    if runner is None:
        if not ffmpeg_probe.ffmpeg_available():
            return ExtractResult(False, [], strategy, params,
                                 error_code="FFMPEG_MISSING",
                                 error_message="ffmpeg 不可用")
        runner = ffmpeg_probe._run
    args = fd.build_ffmpeg_args_for_times(video, out_dir, times,
                                          max_pixels=max_pixels,
                                          width=width, height=height,
                                          scale_fn=scale_to_max_pixels)
    r = runner(args)
    if not r.get("ok"):
        return ExtractResult(False, [], strategy, params,
                             error_code=r.get("error_code"),
                             error_message=r.get("error_message"), warnings=warnings)
    produced = sorted(out_dir.glob("frame_*.jpg"))
    if not produced:
        return ExtractResult(False, [], strategy, params,
                             error_code="NO_FRAMES_EXTRACTED",
                             error_message="按目标时间二次解码未产出帧；请确认视频时长与候选时间戳",
                             warnings=warnings)
    pts = parse_showinfo_pts(str(r.get("stderr") or ""))
    if len(pts) >= len(produced):
        frame_times = pts[:len(produced)]
        params["ts_source"] = "showinfo_pts"
    else:
        frame_times = times[:len(produced)]
        warnings.append("未取到 showinfo 的 pts_time，帧时间戳回退为检测器候选时间"
                        "（detector_pts）；不伪装精确")
    frames = [Frame(index=i + 1, path=str(f), ts=round(t, 3), strategy=strategy)
              for i, (f, t) in enumerate(zip(produced, frame_times))]
    ts_path = _timestamps_from_frames(out_dir, strategy, fps, frames)
    if db is not None and item_id:
        n = register_frame_assets(db, item_id, frames)
        warnings.append(f"已登记 {n} 个帧资产（role=frame）")
    return ExtractResult(True, frames, strategy, params,
                         timestamps_path=ts_path, warnings=warnings)


def extract_payload(result: ExtractResult) -> str:
    """写进 items.video_extract_json 的可复现快照。"""
    return json.dumps(result.to_dict(), ensure_ascii=False)
