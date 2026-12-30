"""FFmpeg / ffprobe 元数据探测（WP5）。

设计约束：不吞异常、不把本地绝对路径写进事件/异常；ffmpeg 缺失返回
结构化 FFMPEG_MISSING（安装状态在 /api/system/deps 已有 ffmpeg 一键自检口径）。
runner 可注入，便于无 ffmpeg 的沙盒做契约回归。
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path


def tool_status() -> dict:
    return {"ffmpeg": shutil.which("ffmpeg"),
            "ffprobe": shutil.which("ffprobe")}


def ffmpeg_available() -> bool:
    return shutil.which("ffmpeg") is not None and shutil.which("ffprobe") is not None


def _run(args: list[str], timeout: float = 30.0) -> dict:
    try:
        p = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    except FileNotFoundError:
        return {"ok": False, "error_code": "FFMPEG_MISSING", "error_message": "未找到 ffmpeg/ffprobe"}
    except subprocess.TimeoutExpired:
        return {"ok": False, "error_code": "TIMEOUT", "error_message": "探测超时"}
    except OSError as e:
        return {"ok": False, "error_code": "PROBE_FAILED", "error_message": type(e).__name__}
    if p.returncode != 0:
        tail = (p.stderr or "").strip().splitlines()
        last = tail[-1] if tail else "解码失败"
        # stderr 常含本地绝对路径；只保留不含路径分隔符的片段
        clean = " ".join(tok for tok in last.split() if "/" not in tok and "\\" not in tok)
        return {"ok": False, "error_code": "DECODE_FAILED",
                "error_message": clean[:200] or "解码失败"}
    # v28：showinfo 的时间戳打在 stderr 上，抽帧层要用它还原真实帧时间；
    # 只作内部解析，不写事件/日志（可能含本地路径）。
    return {"ok": True, "stdout": p.stdout, "stderr": p.stderr or ""}


def probe_video(path: str | Path, runner=None) -> dict:
    """返回视频元数据：duration / fps / width / height / codec / frames_est。

    不返回绝对路径；失败一律结构化，不抛到 API 层变成 500。
    """
    p = Path(path)
    if not p.is_file():
        return {"ok": False, "error_code": "VIDEO_NOT_FOUND", "error_message": "视频文件不存在"}
    if runner is None:
        if not ffmpeg_available():
            return {"ok": False, "error_code": "FFMPEG_MISSING",
                    "error_message": "ffmpeg / ffprobe 不可用（安装向导 /api/system/deps 可自检）"}
        runner = _run
    r = runner(["ffprobe", "-v", "error", "-select_streams", "v:0",
                "-show_entries",
                "stream=width,height,codec_name,avg_frame_rate,r_frame_rate,nb_frames,duration",
                "-show_entries", "format=duration", "-of", "json", str(p)])
    if not r.get("ok"):
        return r
    try:
        payload = json.loads(r.get("stdout") or "{}")
        st = (payload.get("streams") or [{}])[0]
        fmt = payload.get("format") or {}
    except (json.JSONDecodeError, IndexError, AttributeError) as e:
        return {"ok": False, "error_code": "PROBE_FAILED", "error_message": type(e).__name__}

    def _rate(text: str | None) -> float:
        try:
            a, b = (text or "0/1").split("/")
            return float(a) / float(b) if float(b) else 0.0
        except (ValueError, ZeroDivisionError):
            return 0.0

    fps = _rate(st.get("avg_frame_rate")) or _rate(st.get("r_frame_rate"))
    try:
        duration = float(st.get("duration") or fmt.get("duration") or 0)
    except (TypeError, ValueError):
        duration = 0.0
    width = int(st.get("width") or 0)
    height = int(st.get("height") or 0)
    try:
        nb = int(st.get("nb_frames") or 0)
    except (TypeError, ValueError):
        nb = 0
    return {"ok": True, "duration": duration, "fps": round(fps, 4),
            "width": width, "height": height, "codec": st.get("codec_name") or "",
            "frames_est": nb or int(duration * fps),
            "filename": p.name}
