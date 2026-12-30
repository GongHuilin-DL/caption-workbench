"""Qwen2.5-VL 多图消息构造（WP6）。

worker 子进程已把 <repo>/server 加入 sys.path，可直接 import 本模块；
本模块只依赖标准库，不引入 torch/transformers，import-linter 契约保持。

消息形态（交错时间戳文本，让模型知道帧顺序）：
  system
  user: [ {"type":"text","text":"[帧1 00:00.000]"},
          {"type":"image","image":path1},
          {"type":"text","text":"[帧2 00:01.000]"},
          {"type":"image","image":path2}, ...,
          {"type":"text","text":user_prompt} ]
单图（frames 为空）时退化为原有形态，v19 图片链路逐字节不变。
"""
from __future__ import annotations

from pathlib import Path

MAX_FRAMES = 8


def frames_of(inp: dict) -> list[dict]:
    """从 scheduler 的 request.inputs 元素里取帧清单，兼容多种字段名。"""
    for key in ("frames", "video_frames", "frame_paths"):
        v = inp.get(key)
        if isinstance(v, list) and v:
            out = []
            for f in v:
                if isinstance(f, str):
                    out.append({"path": f, "ts": 0.0, "index": len(out) + 1})
                elif isinstance(f, dict):
                    out.append({"path": f.get("path") or f.get("ref") or "",
                                "ts": float(f.get("ts") or 0.0),
                                "index": int(f.get("index") or len(out) + 1)})
            return out
    return []


def _fmt_ts(ts: float) -> str:
    m, s = divmod(max(0.0, float(ts)), 60)
    return f"{int(m):02d}:{s:06.3f}"


def build_frame_messages(system: str, user_prompt: str, inp: dict,
                         *, max_frames: int = MAX_FRAMES,
                         with_timestamps: bool = True) -> tuple[list[dict], list[str]]:
    """返回 (messages, warnings)。单图时与原实现完全一致。"""
    frames = frames_of(inp)[:max_frames]
    warnings: list[str] = []
    if not frames:
        path = str(Path(inp.get("ref") or ""))
        if not path:
            warnings.append("输入既无 ref 也无 frames")
        content = [{"type": "image", "image": path},
                   {"type": "text", "text": user_prompt}]
        return ([{"role": "system", "content": system},
                 {"role": "user", "content": content}], warnings)

    if len(frames_of(inp)) > max_frames:
        warnings.append(f"帧数超过 {max_frames}，已截断")
    content: list[dict] = []
    for f in frames:
        p = str(Path(f["path"]))
        if not Path(p).is_file():
            warnings.append(f"帧文件不存在，已跳过：{Path(p).name}")
            continue
        if with_timestamps:
            content.append({"type": "text",
                            "text": f"[帧{f['index']} {_fmt_ts(f['ts'])}]"})
        content.append({"type": "image", "image": p})
    content.append({"type": "text", "text": user_prompt})
    return ([{"role": "system", "content": system},
             {"role": "user", "content": content}], warnings)
