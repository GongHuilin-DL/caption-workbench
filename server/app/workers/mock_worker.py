"""Mock Worker —— 协议 v1 worker 侧参考实现，可注入 4 种故障。

--behavior: normal | oom(batch>1 返回 OOM) | stall(停心跳/挂死) | crash(ready 后退出)
输出结构统一为 outputs.items[]（与 output.schema.json / results.py 一致，F57 修复）。
"""
from __future__ import annotations

import argparse
import asyncio
import os
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from app.workers import protocol as P  # noqa: E402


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


class MockWorker:
    def __init__(self, model_id: str, version: str, behavior: str,
                 load_delay: float, infer_delay: float, hb_interval: float) -> None:
        self.model_id = model_id
        self.version = version
        self.behavior = behavior
        self.load_delay = load_delay
        self.infer_delay = infer_delay
        self.hb_interval = hb_interval
        self.loaded = False
        self.cancelled: set[str] = set()

    async def send(self, msg_type: str, payload: dict | None = None,
                   msg_id: str | None = None) -> None:
        sys.stdout.write(P.encode_message(msg_type, payload, msg_id) + "\n")
        sys.stdout.flush()

    async def _sleep_cancellable(self, seconds: float, rid: str | None = None) -> None:
        end = time.time() + seconds
        while time.time() < end:
            if rid and rid in self.cancelled:
                return
            await asyncio.sleep(min(0.05, max(0.01, end - time.time())))

    async def heartbeat_loop(self) -> None:
        while True:
            if not (self.behavior == "stall" and self.loaded):
                await self.send(P.MSG_HEARTBEAT, {"uptime_s": time.time(), "vram_mb": 0})
            await asyncio.sleep(self.hb_interval)

    async def handle(self, env: dict) -> None:
        t = env["type"]
        p = env.get("payload") or {}

        if t == P.MSG_HELLO:
            await self.send(P.MSG_HELLO_ACK, {
                "protocol_version": P.PROTOCOL_VERSION,
                "model_id": self.model_id,
                "model_version": self.version,
                "adapter_version": "1.0.0",
                "capabilities": {"backends": ["mock"], "max_batch": 16,
                                 "tasks": ["single_image"]},
                "schemas_hash": None,
            })

        elif t == P.MSG_LOAD:
            await self._sleep_cancellable(self.load_delay)
            self.loaded = True
            await self.send(P.MSG_READY, {"actual_vram_mb": 100,
                                          "load_seconds": self.load_delay})
            if self.behavior == "crash":
                await self.send(P.MSG_LOG, {"level": "error", "message": "mock crash!"})
                os._exit(137)

        elif t == P.MSG_INFER:
            rid = str(p.get("request_id") or env.get("id") or "")
            batch = int(p.get("batch") or 1)
            n = len(p.get("inputs") or []) or batch
            if self.behavior == "stall":
                await asyncio.sleep(3600)
                return
            if self.behavior == "oom" and batch > 1:
                await self.send(P.MSG_ERROR, {
                    "request_id": rid, "code": P.ERR_OOM,
                    "message": f"mock OOM at batch={batch}",
                    "detail": "CUDA out of memory (mock)",
                })
                return
            for percent in (0, 50, 100):
                if rid in self.cancelled:
                    break
                await self.send(P.MSG_PROGRESS,
                                {"request_id": rid, "stage": "infer", "percent": percent})
                await self._sleep_cancellable(self.infer_delay / 3, rid)
            if rid in self.cancelled:
                await self.send(P.MSG_ERROR, {"request_id": rid,
                                              "code": P.ERR_CANCELLED,
                                              "message": "cancelled by user"})
                return
            items = []
            for i in range(n):
                items.append({
                    "text_raw": f"mock caption ×{n} #{i}",
                    "caption_en": f"mock caption ×{n} #{i}",
                    "tags": [{"name": "mock", "confidence": 1.0, "category": "general"},
                             {"name": f"batch:{batch}", "confidence": 0.9,
                              "category": "general"}],
                })
            await self.send(P.MSG_RESULT, {
                "request_id": rid,
                "outputs": {"items": items},
                "vram_peak_mb": 120 + batch,
                "timings": {"infer": self.infer_delay},
            })

        elif t == P.MSG_CANCEL:
            rid = p.get("request_id")
            if rid:
                self.cancelled.add(str(rid))

        elif t == P.MSG_PING:
            await self.send(P.MSG_HEARTBEAT, {"uptime_s": time.time(), "vram_mb": 0})

        elif t == P.MSG_UNLOAD:
            await self.send(P.MSG_BYE, {"exit_reason": "unload"})
            os._exit(0)

        else:
            await self.send(P.MSG_LOG, {"level": "warning", "message": f"unknown type {t}"})

    async def run(self) -> None:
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


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model-id", default="mock")
    ap.add_argument("--model-version", default="1.0.0")
    ap.add_argument("--behavior", choices=["normal", "oom", "stall", "crash"],
                    default="normal")
    ap.add_argument("--load-delay", type=float, default=0.5)
    ap.add_argument("--infer-delay", type=float, default=1.5)
    ap.add_argument("--hb-interval", type=float, default=5.0)
    args = ap.parse_args()
    w = MockWorker(args.model_id, args.model_version, args.behavior,
                   args.load_delay, args.infer_delay, args.hb_interval)
    asyncio.run(w.run())


if __name__ == "__main__":
    main()
