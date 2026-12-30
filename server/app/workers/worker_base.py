"""Worker SDK（最小版）：真实模型 worker 的协议 v1 基类。

阻塞的模型代码通过 asyncio.to_thread 执行，心跳在主线程持续上报——
长推理期间看门狗不会误杀（AC-11 只针对真正卡死）。
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import os
import sys
import threading
import time
import traceback
from pathlib import Path

SERVER_ROOT = Path(__file__).resolve().parents[2]
if str(SERVER_ROOT) not in sys.path:
    sys.path.insert(0, str(SERVER_ROOT))

from app.workers import protocol as P  # noqa: E402
from app.workers.frame_messages import build_frame_messages, frames_of  # noqa: E402


class WorkerFailure(Exception):
    """worker 侧业务错误 → 转为 error 信封（OOM/INVALID_INPUT/...）。"""

    def __init__(self, code: str, message: str, detail: str | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.detail = detail


async def _stdin_lines():
    loop = asyncio.get_running_loop()
    q: asyncio.Queue = asyncio.Queue()

    def reader() -> None:
        for raw in sys.stdin:
            line = raw.strip()
            if line:
                loop.call_soon_threadsafe(q.put_nowait, line)
        loop.call_soon_threadsafe(q.put_nowait, None)

    threading.Thread(target=reader, daemon=True).start()
    while True:
        line = await q.get()
        if line is None:
            return
        yield line


class BaseWorker:
    name = "base-worker"
    hb_interval = 5.0

    def __init__(self) -> None:
        self.model_id = "unknown"
        self.model_version = "0.0.0"
        self.manifest: dict | None = None
        self.schemas_hash: str | None = None
        self.loaded = False
        self.cancelled: set[str] = set()
        self.load_params: dict = {}   # 模型级用户配置（load 时下发），作为默认层参与合并
        self._loop: asyncio.AbstractEventLoop | None = None
        self.t0 = time.time()

    # ---- 子类实现 ----
    def load_model(self, params_snapshot: dict) -> dict:
        raise NotImplementedError

    def infer_batch(self, request: dict) -> dict:
        """返回 {"outputs": {"items": [...]}, "vram_peak_mb": float|None, "timings": {...}}。"""
        raise NotImplementedError

    def capabilities(self) -> dict:
        return {"backends": ["custom"], "max_batch": 1, "tasks": ["single_image"]}

    # ---- 工具 ----
    def effective_params(self, request: dict) -> dict:
        """合并顺序：manifest 默认 ← 模型配置 ← 任务参数。"""
        d: dict = {}
        if self.manifest:
            defs = self.manifest.get("defaults", {}) or {}
            d.update(defs.get("params") or {})
            d.update(defs.get("decode") or {})
        d.update({k: v for k, v in (getattr(self, "load_params", {}) or {}).items()
                  if k not in ("hf_repo", "model_path")})
        d.update(request.get("params") or {})
        return d

    def is_cancelled(self, rid: str) -> bool:
        return rid in self.cancelled

    # ---- v21 / WP6：多图帧消息 ----
    def max_frames(self, request: dict | None = None) -> int:
        video = ((self.manifest or {}).get("video") or {})
        return int(video.get("max_frames") or 8)

    def frames_of(self, inp: dict) -> list[dict]:
        return frames_of(inp)

    def messages_for(self, system: str, user_prompt: str, inp: dict,
                     *, with_timestamps: bool = True) -> tuple[list[dict], list[str]]:
        """单图退化为原形态；多图帧构造交错时间戳文本。"""
        return build_frame_messages(system, user_prompt, inp,
                                    max_frames=self.max_frames(),
                                    with_timestamps=with_timestamps)

    def report_progress(self, rid: str, percent: int, stage: str = "infer") -> None:
        if self._loop is None:
            return

        def _push() -> None:
            asyncio.ensure_future(self.send(P.MSG_PROGRESS,
                                            {"request_id": rid, "stage": stage,
                                             "percent": percent}))

        self._loop.call_soon_threadsafe(_push)

    # ---- 协议骨架 ----
    async def send(self, msg_type: str, payload: dict | None = None,
                   msg_id: str | None = None) -> None:
        sys.stdout.write(P.encode_message(msg_type, payload, msg_id) + "\n")
        sys.stdout.flush()

    async def heartbeat_loop(self) -> None:
        while True:
            await self.send(P.MSG_HEARTBEAT,
                            {"uptime_s": time.time() - self.t0, "vram_mb": 0})
            await asyncio.sleep(self.hb_interval)

    def _safe_load(self, params: dict):
        try:
            return ("ok", self.load_model(params))
        except WorkerFailure as e:
            return ("err", (e.code, e.message, e.detail))
        except Exception as e:
            return ("err", (P.ERR_LOAD_FAILED, f"{type(e).__name__}: {e}",
                            traceback.format_exc()))

    def _safe_infer(self, payload: dict):
        try:
            return ("ok", self.infer_batch(payload))
        except WorkerFailure as e:
            return ("err", (e.code, e.message, e.detail))
        except Exception as e:
            return ("err", (P.ERR_INTERNAL, f"{type(e).__name__}: {e}",
                            traceback.format_exc()))

    async def handle(self, env: dict) -> None:
        t = env["type"]
        p = env.get("payload") or {}

        if t == P.MSG_HELLO:
            await self.send(P.MSG_HELLO_ACK, {
                "protocol_version": P.PROTOCOL_VERSION,
                "model_id": self.model_id,
                "model_version": self.model_version,
                "adapter_version": "1.0.0",
                "capabilities": self.capabilities(),
                "schemas_hash": self.schemas_hash,
            })

        elif t == P.MSG_LOAD:
            self.load_params = p.get("params_snapshot") or {}
            status, data = await asyncio.to_thread(self._safe_load,
                                                   p.get("params_snapshot") or {})
            if status == "ok":
                self.loaded = True
                await self.send(P.MSG_READY, data)
            else:
                code, msg, detail = data
                await self.send(P.MSG_ERROR, {"request_id": None, "code": code,
                                              "message": msg, "detail": detail})

        elif t == P.MSG_INFER:
            rid = str(p.get("request_id") or env.get("id") or "")
            status, data = await asyncio.to_thread(self._safe_infer, p)
            if rid in self.cancelled:
                await self.send(P.MSG_ERROR, {"request_id": rid,
                                              "code": P.ERR_CANCELLED,
                                              "message": "cancelled"})
            elif status == "err":
                code, msg, detail = data
                await self.send(P.MSG_ERROR, {"request_id": rid, "code": code,
                                              "message": msg, "detail": detail})
            else:
                payload = {"request_id": rid}
                payload.update(data if isinstance(data, dict) else {"outputs": {"items": []}})
                await self.send(P.MSG_RESULT, payload)

        elif t == P.MSG_CANCEL:
            rid = p.get("request_id")
            if rid:
                self.cancelled.add(str(rid))

        elif t == P.MSG_PING:
            await self.send(P.MSG_HEARTBEAT, {"uptime_s": time.time() - self.t0, "vram_mb": 0})

        elif t == P.MSG_UNLOAD:
            await self.send(P.MSG_BYE, {"exit_reason": "unload"})
            os._exit(0)

        else:
            await self.send(P.MSG_LOG, {"level": "warning", "message": f"unknown type {t}"})

    async def run(self) -> None:
        self._loop = asyncio.get_running_loop()
        hb = asyncio.create_task(self.heartbeat_loop())
        async for line in _stdin_lines():
            try:
                env = P.decode_message(line)
            except Exception as e:
                await self.send(P.MSG_LOG, {"level": "error", "message": f"bad frame: {e}"})
                continue
            await self.handle(env)
        hb.cancel()
        os._exit(0)


def _schemas_hash(manifest_path: Path) -> str | None:
    h = hashlib.sha256()
    found = False
    for name in ("params.schema.json", "decode.schema.json", "output.schema.json"):
        f = manifest_path.parent / name
        if f.exists():
            found = True
            h.update(name.encode())
            h.update(f.read_bytes())
    return h.hexdigest()[:16] if found else None


def main_for(worker_cls, description: str = "model worker") -> None:
    ap = argparse.ArgumentParser(description=description)
    ap.add_argument("--manifest", default=None)
    ap.add_argument("--model-id", default=None)
    ap.add_argument("--model-version", default=None)
    ap.add_argument("--hb-interval", type=float, default=None)
    args, _ = ap.parse_known_args()

    w = worker_cls()
    if args.hb_interval:
        w.hb_interval = args.hb_interval
    if args.model_id:
        w.model_id = args.model_id
    if args.model_version:
        w.model_version = args.model_version
    if args.manifest:
        import yaml
        mp = Path(args.manifest)
        w.manifest = yaml.safe_load(mp.read_text(encoding="utf-8"))
        w.schemas_hash = _schemas_hash(mp)
        if not args.model_id:
            w.model_id = w.manifest.get("id", w.model_id)
    asyncio.run(w.run())
