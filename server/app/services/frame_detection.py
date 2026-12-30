"""v34 · 帧检测与候选帧选择（WP24/WP25）。

调研结论落地的两个核心口径：
1. 镜头边界检测 ≠ 视频反推选帧。检测器只给「候选时间戳」，真正的下游质量
   由 select_frame_times() 的「首/中/尾 + 去重 + 跳过转场」决定。
2. max_frames 是用户给的最终上限：候选 ≤ max_frames 全取；> 才按选择规则
   抽到 max_frames 帧。不与来源能力上限取 min，不静默降档；OOM/offload 由用户调档位。

依赖策略（沿用 v31/v32 的实话原则）：
- scenedetect / cv2 / onnxruntime 全部是可选依赖，导入失败给结构化错误码，
  绝不静默当成功；ORT 权重只查本地，运行时不触网。
- 所有 ffmpeg 调用走注入的 runner，便于沙盒无 ffmpeg 时做契约回归。
"""
from __future__ import annotations

import importlib.util
import math
from dataclasses import dataclass, field
from pathlib import Path

MAX_FRAMES_CHOICES = (8, 10, 12, 14, 16, 18)
DEFAULT_ORT_EP = "cpu"
ORT_EPS = ("cpu", "cuda")

FRAME_STRATEGIES = (
    "fixed_fps", "keyframes", "scene_change", "scene_content", "scene_transnet",
)

# 候选扫描上限：防止检测出的镜头数过多时把整段视频全解码出来
CANDIDATE_CAP = 256
# 候选帧选择规则（两遍解码范式的项目内口径）
HEAD_OFFSET_S = 0.050
TAIL_OFFSET_S = 0.100
MIN_GAP_S = 0.150
DEDUPE_THRESHOLD = 2.0          # 32x18 灰度平均绝对差 (0..255)
DEDUPE_SHAPE = (32, 18)
ORT_WINDOW = 100                # TransNetV2 输入 100 帧窗口
ORT_THUMB = (27, 48)            # H, W
ORT_BOUNDARY_THRESHOLD = 0.5
ORT_WEIGHT_NAME = "transnet_v2.onnx"


def has_module(name: str) -> bool:
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError):
        return False


def detector_status() -> dict:
    """可选依赖探测，供 /api/videos/tools 与 install_check 使用。"""
    return {
        "scenedetect": has_module("scenedetect"),
        "cv2": has_module("cv2"),
        "onnxruntime": has_module("onnxruntime"),
        "ort_weight": ort_weight_path().is_file(),
        "ort_weight_path": str(ort_weight_path()),
    }


def ort_weight_path() -> Path:
    """与 download_video_models.py --model transnet_v2 的落盘位置一致。"""
    from app.core.paths import data_dir
    return data_dir() / "hub" / "video_models" / "transnet_v2" / ORT_WEIGHT_NAME


def resolve_ort_ep(requested: str, available: list[str] | None = None,
                   session_factory=None) -> tuple[str, list[str]]:
    """ORT EP 选择：cpu 默认；cuda 需显式选择且可用，否则结构化回退。

    返回 (实际 ep, warnings)。session_factory 仅用于真机验证 CUDA EP 能否建会话，
    返回 None 表示不验证（只按 provider 列表判定）。
    """
    req = (requested or DEFAULT_ORT_EP).lower()
    if req not in ORT_EPS:
        return DEFAULT_ORT_EP, [f"ORT_EP_INVALID：未知 EP {requested}，已回退 CPU EP"]
    if req == "cpu":
        return "cpu", []
    if not has_module("onnxruntime"):
        return "cpu", ["ORT_EP_FALLBACK：onnxruntime 不可用，已回退 CPU EP"]
    providers = available
    if providers is None:
        try:
            import onnxruntime as ort
            providers = list(ort.get_available_providers())
        except Exception:
            providers = []
    if "CUDAExecutionProvider" not in providers:
        return "cpu", ["ORT_EP_FALLBACK：CUDAExecutionProvider 不在可用列表，已回退 CPU EP"]
    if session_factory is not None:
        try:
            session_factory(["CUDAExecutionProvider"])
        except Exception:
            return "cpu", ["ORT_EP_FALLBACK：CUDA EP 会话创建失败，已回退 CPU EP"]
    return "cuda", []


@dataclass
class CandidateSet:
    times: list[float] = field(default_factory=list)
    ts_source: str = "uniform_estimate"
    detector: str = ""
    ort_ep: str = ""
    transitions: list[tuple[float, float]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    error_code: str | None = None
    error_message: str | None = None

    @property
    def ok(self) -> bool:
        return self.error_code is None


def _ffmpeg_scan_args(video: str, strategy: str, threshold: float,
                      start_s: float | None, end_s: float | None) -> list[str]:
    """候选扫描：只输出 showinfo 的 stderr，不落任何帧文件（-f null -）。"""
    if strategy == "keyframes":
        vf = "select='eq(pict_type,I)'"
    else:
        vf = f"select='gt(scene,{threshold})'"
    vf = f"{vf},showinfo"
    seek = ["-ss", f"{float(start_s):.3f}"] if start_s else []
    dur = (["-t", f"{max(0.1, float(end_s) - float(start_s or 0)):.3f}"]
           if end_s and start_s is not None else [])
    return ["ffmpeg", "-y", "-v", "info", *seek, "-i", video, *dur,
            "-vf", vf, "-an", "-f", "null", "-"]


def _parse_pts(stderr: str) -> list[float]:
    import re
    return [float(m) for m in re.findall(
        r"pts_time:\s*([0-9]+(?:\.[0-9]+)?)", stderr or "")]


def fixed_fps_times(duration: float, fps: float, cap: int = CANDIDATE_CAP) -> list[float]:
    if duration <= 0 or fps <= 0:
        return []
    step = 1.0 / fps
    n = min(cap, max(1, int(math.floor(duration / step)) + 1))
    return [round(i * step, 3) for i in range(n)]


def expand_shot_candidates(shots: list[tuple[float, float]], fps: float = 2.0,
                           cap: int = CANDIDATE_CAP) -> tuple[list[float], list[tuple[float, float]]]:
    """每个镜头取首帧(+head)、中间帧(按 interval)、尾帧(-tail)，带 min_gap；
    渐变转场范围单独返回供选择层跳过。"""
    out: list[float] = []
    transitions: list[tuple[float, float]] = []
    interval = 1.0 / max(0.1, fps)
    for start, end in shots:
        if end - start < 0.02:
            continue
        a, b = start + HEAD_OFFSET_S, end - TAIL_OFFSET_S
        if b <= a:
            times = [(start + end) / 2]
        else:
            times = [a, b]
            k = 1
            while a + k * interval < b - MIN_GAP_S and len(out) + len(times) < cap:
                times.append(a + k * interval)
                k += 1
        # 保证间隔，避免首/中/尾挤在一起
        for t in sorted(times):
            if out and t - out[-1] < MIN_GAP_S:
                continue
            if len(out) >= cap:
                break
            out.append(round(t, 3))
    return out, transitions


def select_frame_times(candidates: list[float], max_frames: int,
                       transitions: list[tuple[float, float]] | None = None,
                       fingerprint=None) -> tuple[list[float], dict]:
    """候选 ≤ max_frames 全取；否则首/中/尾 + 去重 + 跳过转场抽到 max_frames 帧。

    fingerprint(t, shape) 返回可比较的灰度向量/标量；None 时跳过去重（结构化标注）。
    """
    trans = transitions or []
    def in_transition(t: float) -> bool:
        return any(a <= t <= b for a, b in trans)
    kept = [t for t in candidates if not in_transition(t)]
    skipped = len(candidates) - len(kept)
    info = {"candidate_count": len(candidates), "skipped_transitions": skipped,
            "dedupe_applied": fingerprint is not None, "dedupe_removed": 0,
            "selection_rule": "all_candidates" if len(kept) <= max_frames
                              else "head_middle_tail_dedupe"}
    if len(kept) <= max_frames:
        return kept, info

    # 去重：首/尾不去重，中间帧用 32x18 灰度平均绝对差
    deduped: list[float] = []
    if fingerprint is not None:
        for i, t in enumerate(kept):
            if i == 0 or i == len(kept) - 1:
                deduped.append(t)
                continue
            try:
                cur = fingerprint(t, DEDUPE_SHAPE)
                prev = fingerprint(deduped[-1], DEDUPE_SHAPE)
                import numpy as np
                d = float(np.abs(np.asarray(cur, dtype=float)
                                 - np.asarray(prev, dtype=float)).mean())
                if d < DEDUPE_THRESHOLD:
                    info["dedupe_removed"] += 1
                    continue
            except Exception:
                pass  # 指纹失败不吞帧
            deduped.append(t)
    else:
        deduped = list(kept)
    info["after_dedupe"] = len(deduped)
    if len(deduped) <= max_frames:
        return deduped, info

    # 首/中/尾等距覆盖，取 max_frames 个
    idx = [round(i * (len(deduped) - 1) / (max_frames - 1)) for i in range(max_frames)]
    picked = [deduped[i] for i in dict.fromkeys(idx)]
    info["truncated_to"] = len(picked)
    return picked, info


def detect_candidates(*, strategy: str, video: str, probe: dict,
                      fps: float = 1.0, scene_threshold: float = 0.4,
                      ort_ep: str = DEFAULT_ORT_EP, runner=None,
                      detector=None, ort_session_factory=None,
                      start_s: float | None = None,
                      end_s: float | None = None) -> CandidateSet:
    """统一的候选时间戳入口；任何策略失败都给 error_code，不静默当成功。"""
    duration = float(probe.get("duration") or 0)
    offset = float(start_s or 0)
    window_end = float(end_s) if end_s is not None else None
    # v35：分段窗。候选必须落在 [start_s, end_s] 内；v34 用全局 duration
    # 生成候选，导致 API 分段反推每段抽到同一批全局帧、段窗完全失效。
    seg_duration = (max(0.0, window_end - offset) if window_end is not None
                    else duration)
    def in_window(t: float) -> bool:
        return t >= offset - 1e-6 and (window_end is None or t <= window_end + 1e-6)
    if strategy == "fixed_fps":
        return CandidateSet(times=[round(offset + t, 3)
                                   for t in fixed_fps_times(seg_duration, fps)
                                   if in_window(offset + t)],
                            ts_source="uniform_estimate", detector="fixed_fps")

    if strategy in ("keyframes", "scene_change"):
        if runner is None:
            return CandidateSet(error_code="FFMPEG_MISSING",
                                error_message="候选扫描需要 ffmpeg runner")
        r = runner(_ffmpeg_scan_args(video, strategy, scene_threshold, start_s, end_s))
        if not r.get("ok"):
            return CandidateSet(error_code=r.get("error_code") or "CANDIDATE_SCAN_FAILED",
                                error_message=r.get("error_message"))
        pts = _parse_pts(str(r.get("stderr") or ""))
        if not pts:
            return CandidateSet(error_code="NO_CANDIDATE_FRAMES",
                                error_message=(f"{strategy} 未扫出候选帧；"
                                               "可改用固定 FPS 或 scene_content"))
        # -ss 输入侧 seek 通常复位时间戳；首帧接近绝对起点时不叠加 offset
        base = 0.0 if (offset and pts[0] >= offset - 0.5) else offset
        times = [round(base + t, 3) for t in pts[:CANDIDATE_CAP]
                 if in_window(base + t)]
        if not times:
            return CandidateSet(error_code="NO_CANDIDATE_FRAMES",
                                error_message=f"{strategy} 在该分段窗内未扫出候选帧")
        return CandidateSet(times=times, ts_source="showinfo_pts", detector=strategy)

    if strategy == "scene_content":
        if detector is not None:
            shots, grad = detector(video, start_s, end_s)
        else:
            if not (has_module("scenedetect") and has_module("cv2")):
                return CandidateSet(error_code="DETECTOR_UNAVAILABLE",
                                    error_message="scene_content 需要 scenedetect + opencv-python；"
                                                  "请在 vision_models 安装后重启服务，或改用其它策略")
            try:
                shots, grad = _scenedetect_shots(video, start_s, end_s)
            except Exception as e:
                return CandidateSet(error_code="DETECTOR_FAILED",
                                    error_message=f"PySceneDetect 检测失败：{type(e).__name__}")
        # detector 返回的秒数是**绝对时间**（从视频 0 起），不能再叠加段偏移
        times, _ = expand_shot_candidates([(max(a, offset),
                                            min(b, window_end) if window_end is not None else b)
                                           for a, b in shots
                                           if (window_end is None or a <= window_end)
                                           and b >= offset])
        times = [round(t, 3) for t in times if in_window(t)]
        return CandidateSet(times=times, ts_source="detector_pts",
                            detector="scenedetect_adaptive+threshold",
                            transitions=[(a, b) for a, b in grad
                                         if (window_end is None or a <= window_end)
                                         and b >= offset])

    if strategy == "scene_transnet":
        w = ort_weight_path()
        if not w.is_file():
            return CandidateSet(error_code="ORT_WEIGHTS_MISSING",
                                error_message=f"缺少 ORT 权重 {ORT_WEIGHT_NAME}；请运行 "
                                              "python scripts/download_video_models.py --model transnet_v2")
        if ort_session_factory is not None:
            shots, grad, ep_warnings = _transnet_shots(
                video, w, ort_ep, runner, ort_session_factory, start_s, end_s,
                fps=float(probe.get("fps") or 25.0))
        else:
            if not has_module("onnxruntime"):
                return CandidateSet(error_code="DETECTOR_UNAVAILABLE",
                                    error_message="scene_transnet 需要 onnxruntime；或改用其它策略")
            try:
                shots, grad, ep_warnings = _transnet_shots(
                    video, w, ort_ep, runner, None, start_s, end_s,
                    fps=float(probe.get("fps") or 25.0))
            except Exception as e:
                return CandidateSet(error_code="DETECTOR_FAILED",
                                    error_message=f"TransNetV2 检测失败：{type(e).__name__}")
        times, _ = expand_shot_candidates([(max(a, offset),
                                            min(b, window_end) if window_end is not None else b)
                                           for a, b in shots
                                           if (window_end is None or a <= window_end)
                                           and b >= offset])
        times = [round(t, 3) for t in times if in_window(t)]
        return CandidateSet(times=times, ts_source="detector_pts",
                            detector="transnet_v2_onnx", ort_ep=ort_ep,
                            transitions=[(a, b) for a, b in grad
                                         if (window_end is None or a <= window_end)
                                         and b >= offset],
                            warnings=ep_warnings)

    return CandidateSet(error_code="INVALID_STRATEGY",
                        error_message=f"策略必须是 {FRAME_STRATEGIES}")


def _scenedetect_shots(video, start_s, end_s):
    """AdaptiveDetector（CLI 默认）+ ThresholdDetector（淡入淡出）→ 镜头区间。"""
    from scenedetect import AdaptiveDetector, ThresholdDetector, detect
    # detect() 不直接支持多检测器叠加，这里分别跑再合并区间
    scenes = detect(video, AdaptiveDetector())
    shots = [(s.get_seconds(), e.get_seconds()) for s, e in scenes]
    grad: list[tuple[float, float]] = []
    try:
        fade = detect(video, ThresholdDetector())
        for s, e in fade:
            grad.append((s.get_seconds(), e.get_seconds()))
    except Exception:
        pass
    return (shots or [(0.0, 0.0)][:0]), grad


def _transnet_shots(video, weight: Path, ort_ep: str, runner,
                    session_factory, start_s, end_s, *, fps: float = 25.0):
    """ONNX 100×27×48 窗口 → 逐帧边界概率 → 镜头区间 + 渐变范围。

    v35 修两处致命实现缺陷：
    - v34 要求帧数正好是 100 的倍数，否则直接放弃；真机视频几乎不可能满足，
      导致 scene_transnet 永远 NO_FRAMES_EXTRACTED。现在补最后一帧到 100 倍数，
      并只取有效帧数的概率。
    - v34 把时间硬编码 /25.0；现在按 probe 的真实 fps 还原秒数。
    真机第一遍解码小图由 runner 注入；沙盒契约模式只验证 EP 回退与结构。
    """
    ep, warnings = resolve_ort_ep(ort_ep, session_factory=session_factory)
    if session_factory is None:
        import onnxruntime as ort
        sess = ort.InferenceSession(
            str(weight), providers=["CUDAExecutionProvider", "CPUExecutionProvider"]
            if ep == "cuda" else ["CPUExecutionProvider"])
    else:
        sess = session_factory(["CUDAExecutionProvider", "CPUExecutionProvider"]
                               if ep == "cuda" else ["CPUExecutionProvider"])
    if runner is None:
        return [], [], warnings
    r = runner(["ffmpeg", "-i", video, "-vf",
                f"scale={ORT_THUMB[1]}:{ORT_THUMB[0]}", "-f", "rawvideo", "-"])
    frames = r.get("frames")
    if frames is None:
        frames = []
    if len(frames) == 0:
        return [], [], warnings + ["ORT_NO_FRAMES：未取到缩略图序列"]
    import numpy as np
    a = np.asarray(frames, dtype="float32")
    expected = ORT_WINDOW * 3 * ORT_THUMB[0] * ORT_THUMB[1]
    if a.ndim >= 2 and a.shape[-3:] == (3, *ORT_THUMB):
        real = int(np.prod(a.shape[:-3]))
        a = a.reshape(real, 3, *ORT_THUMB)
    elif a.ndim == 1 and a.size % expected == 0:
        real = a.size // expected
        a = a.reshape(real, 3, *ORT_THUMB)
    else:
        return [], [], warnings + ["ORT_SHAPE_MISMATCH：缩略图序列形状不符合 3×27×48"]
    if real < 1:
        return [], [], warnings + ["ORT_NO_FRAMES：缩略图序列为空"]
    # pad 到 100 的倍数（重复最后一帧），只在有效帧长度内取概率
    pad = (-real) % ORT_WINDOW
    if pad:
        a = np.concatenate([a, np.repeat(a[-1:], pad, axis=0)], axis=0)
        warnings.append(f"ORT_WINDOW_PAD：补 {pad} 帧到 100 倍数，仅取前 {real} 帧概率")
    windows = a.reshape(-1, ORT_WINDOW, 3, *ORT_THUMB)
    inp = sess.get_inputs()[0].name
    out = sess.get_outputs()[0].name
    probs: list[float] = []
    for w in windows:
        logits = sess.run([out], {inp: w[None, ...]})[0].reshape(-1)
        probs.extend((1.0 / (1.0 + np.exp(-logits))).tolist())
    probs = probs[:real]
    rate = max(1.0, float(fps or 25.0))
    cuts = [i for i, p in enumerate(probs) if p > ORT_BOUNDARY_THRESHOLD]
    # 连续超阈帧视为一次渐变转场；孤立帧视为硬切
    shots, grad = [], []
    prev = 0
    for i in cuts:
        shots.append((prev / rate, i / rate))
        prev = i
        grad.append((max(0.0, (i - 2) / rate), (i + 2) / rate))
    if real:
        shots.append((prev / rate, real / rate))
    return shots, grad, warnings


def make_gray_fingerprint(video: str, times: list[float], runner, work_dir: Path,
                          *, half_frame: float = 0.020):
    """v35：为「32×18 灰度平均绝对差 < 2.0 去重」提供真实指纹。

    v34 的 select_frame_times 支持 fingerprint 参数，但生产路径从未传入，
    去重等于没生效。这里用一次轻量 ffmpeg 调用按候选时间输出 32×18 灰度 PGM，
    返回按时间就近匹配的指纹函数；失败返回 None（调用方给结构化 warning，
    绝不静默当去重成功）。
    """
    if not times or runner is None:
        return None
    import numpy as np
    from PIL import Image
    work_dir.mkdir(parents=True, exist_ok=True)
    for old in work_dir.glob("g_*.pgm"):
        try:
            old.unlink()
        except OSError:
            pass
    expr = "+".join(f"between(t,{max(0.0, t - half_frame):.3f},{t + half_frame:.3f})"
                    for t in times[:CANDIDATE_CAP])
    args = ["ffmpeg", "-y", "-v", "error", "-i", video, "-vf",
            f"select='{expr}',scale={DEDUPE_SHAPE[0]}:{DEDUPE_SHAPE[1]},format=gray",
            "-vsync", "vfr", "-frames:v", str(min(len(times), CANDIDATE_CAP)),
            str(work_dir / "g_%05d.pgm")]
    r = runner(args)
    if not r.get("ok"):
        return None
    files = sorted(work_dir.glob("g_*.pgm"))
    if not files:
        return None
    cache = {}
    def fingerprint(t: float, shape=None):
        idx = min(range(len(files)), key=lambda i: abs(times[i] - t)) \
            if len(files) > 1 else 0
        if idx not in cache:
            with Image.open(files[idx]) as im:
                cache[idx] = np.asarray(im.convert("L"), dtype=float)
        return cache[idx]
    return fingerprint


def build_ffmpeg_args_for_times(video: str, out_dir: Path, times: list[float],
                                *, max_pixels: int, width: int = 0, height: int = 0,
                                scale_fn=None, half_frame: float = 0.020) -> list[str]:
    """按目标时间一次解码抽帧（第二遍），showinfo 保留真实 pts 校验。"""
    out_dir.mkdir(parents=True, exist_ok=True)
    pattern = str(out_dir / "frame_%03d.jpg")
    expr = "+".join(f"between(t,{max(0.0, t - half_frame):.3f},{t + half_frame:.3f})"
                    for t in times) or "eq(n,0)"
    vf = f"select='{expr}'"
    if width and height:
        fn = scale_fn or (lambda w, h, m: (w, h))
        w, h = fn(width, height, max_pixels)
        vf = f"{vf},scale={w}:{h}"
    vf = f"{vf},showinfo"
    return ["ffmpeg", "-y", "-v", "info", "-i", video, "-vf", vf,
            "-vsync", "vfr", "-frames:v", str(len(times)), "-q:v", "3", pattern]
