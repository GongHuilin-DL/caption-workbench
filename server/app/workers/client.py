from __future__ import annotations

import asyncio
import logging
import time
from typing import Any, Callable

from app.workers import protocol as P

log = logging.getLogger("worker.client")


class WorkerError(Exception):
    def __init__(self, code: str, payload: dict) -> None:
        super().__init__(f"{code}: {payload.get('message', '')}")
        self.code = code
        self.payload = payload


class WorkerClient:
    """Worker 子进程客户端：JSONL over stdio，协议 v1。

    worker 进程退出（stdout EOF）时，所有挂起等待立即以 WORKER_DEAD 失败（AC-11）。
    """

    def __init__(self, model_id: str, python_executable: str, script_args: list[str],
                 *, load_timeout_s: float, infer_timeout_s: float,
                 model_version: str | None = None,
                 on_event: Callable[[str, dict], None] | None = None,
                 env: dict[str, str] | None = None) -> None:
        self.model_id = model_id
        self.model_version = model_version
        self.python_executable = python_executable
        self.script_args = script_args
        self.load_timeout_s = load_timeout_s
        self.infer_timeout_s = infer_timeout_s
        self.on_event = on_event
        self.env = env
        self.proc: asyncio.subprocess.Process | None = None
        self.info: dict[str, Any] = {}
        self.last_heartbeat = time.time()
        self._waiters: dict[str, asyncio.Future] = {}
        self._send_lock = asyncio.Lock()
        self._read_task: asyncio.Task | None = None
        self._stderr_task: asyncio.Task | None = None

    # ---------- 生命周期 ----------
    async def start(self, handshake_timeout_s: float = 30.0) -> None:
        self.proc = await asyncio.create_subprocess_exec(
            self.python_executable, *self.script_args,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=self.env,
        )
        self.last_heartbeat = time.time()
        self._read_task = asyncio.create_task(self._read_loop())
        self._stderr_task = asyncio.create_task(self._drain_stderr())
        hello = {"protocol_version": P.PROTOCOL_VERSION,
                 "model_id": self.model_id,
                 "adapter_version": "1.0.0"}
        if self.model_version:
            hello["model_version"] = self.model_version
        await self._send(P.MSG_HELLO, hello)
        ack = await self._wait_for_key("hello_ack", handshake_timeout_s, "handshake")
        if ack["type"] == P.MSG_ERROR:
            raise WorkerError(P.ERR_LOAD_FAILED, ack["payload"])
        if ack["payload"].get("protocol_version") not in (None, P.PROTOCOL_VERSION):
            raise WorkerError(P.ERR_LOAD_FAILED, {"message": "protocol version mismatch"})
        if ack["payload"].get("model_id") != self.model_id:
            raise WorkerError(P.ERR_LOAD_FAILED, {"message": "hello_ack model_id mismatch"})
        self.info = ack["payload"]

    @property
    def is_alive(self) -> bool:
        return self.proc is not None and self.proc.returncode is None

    @property
    def returncode(self) -> int | None:
        return self.proc.returncode if self.proc else None

    def kill_hard(self) -> None:
        """同步强杀（仅在无事件循环可用时兜底）。有循环时请用 aclose()。"""
        if self.proc is not None and self.proc.returncode is None:
            self.proc.kill()
        for t in (self._read_task, self._stderr_task):
            if t:
                t.cancel()

    async def aclose(self) -> None:
        """在事件循环关闭前回收子进程 transport。

        只 kill 而不 await proc.wait()，BaseSubprocessTransport.__del__ 会在
        loop 关闭后才触发 close() → call_soon() → RuntimeError: Event loop is
        closed（pytest 表现为 PytestUnraisableExceptionWarning）。
        """
        tasks = [t for t in (self._read_task, self._stderr_task) if t is not None]
        if self.proc is not None:
            if self.proc.returncode is None:
                try:
                    self.proc.kill()
                except ProcessLookupError:
                    pass
            try:
                await asyncio.wait_for(self.proc.wait(), timeout=5.0)
            except Exception:
                pass
            try:
                transport = self.proc._transport
                if transport is not None:
                    transport.close()
            except Exception:
                pass
        for t in tasks:
            t.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        self._read_task = None
        self._stderr_task = None

    async def unload(self, timeout_s: float = 10.0) -> None:
        try:
            await self._send(P.MSG_UNLOAD)
            await self._wait_for_key("bye", timeout_s, "unload")
        except Exception:
            pass
        finally:
            await self.aclose()

    # ---------- 操作 ----------
    async def load(self, params_snapshot: dict, backend: str) -> dict:
        await self._send(P.MSG_LOAD, {"params_snapshot": params_snapshot, "backend": backend})
        env = await self._wait_for_key("ready", self.load_timeout_s, "load")
        return env["payload"]

    async def infer(self, request: dict) -> dict:
        rid = str(request.get("request_id"))
        await self._send(P.MSG_INFER, request)
        env = await self._wait_for_key(f"req:{rid}", self.infer_timeout_s, "infer")
        if env["type"] == P.MSG_ERROR:
            raise WorkerError(env["payload"].get("code", P.ERR_INTERNAL), env["payload"])
        return env["payload"]

    async def cancel(self, request_id: str) -> None:
        await self._send(P.MSG_CANCEL, {"request_id": request_id})

    # ---------- 内部 ----------
    async def _send(self, msg_type: str, payload: dict | None = None,
                    msg_id: str | None = None) -> None:
        line = P.encode_message(msg_type, payload, msg_id) + "\n"
        async with self._send_lock:
            assert self.proc is not None and self.proc.stdin is not None
            self.proc.stdin.write(line.encode("utf-8"))
            await self.proc.stdin.drain()

    def _create_waiter(self, key: str) -> asyncio.Future:
        fut = asyncio.get_running_loop().create_future()
        self._waiters[key] = fut
        return fut

    def _resolve(self, key: str, env: dict) -> None:
        fut = self._waiters.pop(key, None)
        if fut is not None and not fut.done():
            fut.set_result(env)

    def _fail_all_pending(self, code: str, message: str) -> None:
        for key, fut in list(self._waiters.items()):
            if not fut.done():
                rid = key[len("req:"):] if key.startswith("req:") else None
                fut.set_result({"type": P.MSG_ERROR,
                                "payload": {"request_id": rid, "code": code,
                                            "message": message}})
        self._waiters.clear()

    async def _wait_for_key(self, key: str, timeout_s: float, what: str) -> dict:
        fut = self._create_waiter(key)
        try:
            env = await asyncio.wait_for(fut, timeout=timeout_s)
        except asyncio.TimeoutError:
            self._waiters.pop(key, None)
            raise WorkerError(P.ERR_TIMEOUT, {"message": f"{what} timeout after {timeout_s}s"})
        if env["type"] == P.MSG_ERROR and key != "hello_ack":
            raise WorkerError(env["payload"].get("code", P.ERR_INTERNAL), env["payload"])
        return env

    async def _read_loop(self) -> None:
        assert self.proc is not None and self.proc.stdout is not None
        try:
            while True:
                line = await self.proc.stdout.readline()
                if not line:
                    break
                text = line.decode("utf-8", "replace").strip()
                if not text:
                    continue
                try:
                    env = P.decode_message(text)
                except Exception:
                    # autoawq 等库把 WARN/INFO 文本写到 stdout，污染 JSONL 协议流。
                    # 这些不是协议错误，降为 debug 并明确标注，避免被误判为故障。
                    log.debug("[%s] stdout-noise (ignored): %.200r", self.model_id, text)
                    continue
                await self._dispatch(env)
        finally:
            self._fail_all_pending(P.ERR_WORKER_DEAD,
                                   f"worker stdout closed (returncode={self.returncode})")

    async def _dispatch(self, env: dict) -> None:
        t = env["type"]
        p = env["payload"]
        if t == P.MSG_HEARTBEAT:
            self.last_heartbeat = time.time()
        elif t in (P.MSG_PROGRESS, P.MSG_LOG):
            if self.on_event:
                try:
                    self.on_event(t, p)
                except Exception:
                    log.exception("on_event callback error")
        elif t == P.MSG_HELLO_ACK:
            self._resolve("hello_ack", env)
        elif t == P.MSG_READY:
            self._resolve("ready", env)
        elif t == P.MSG_BYE:
            self._resolve("bye", env)
        elif t in (P.MSG_RESULT, P.MSG_ERROR):
            rid = str(p.get("request_id") or "")
            if t == P.MSG_ERROR:
                # worker 在 to_thread 里抛的 traceback 只走协议 detail，不进 stderr；
                # 不落日志的话服务端只能看到 503/0.3s failed，看不到真实原因。
                detail = str(p.get("detail") or "")
                log.error("[%s] worker error code=%s rid=%s message=%s",
                          self.model_id, p.get("code"), rid or "-",
                          str(p.get("message") or "")[:500])
                if detail:
                    log.debug("[%s] worker error detail:\n%s", self.model_id, detail[:8000])
            if rid:
                self._resolve(f"req:{rid}", env)
            elif t == P.MSG_ERROR:
                # A2：无 request_id 的错误 = 载入期错误，让 ready/hello_ack 等待立即失败
                for key in ("ready", "hello_ack"):
                    fut = self._waiters.pop(key, None)
                    if fut is not None and not fut.done():
                        fut.set_result(env)
        else:
            log.debug("[%s] unhandled type %s", self.model_id, t)

    async def _drain_stderr(self) -> None:
        assert self.proc is not None and self.proc.stderr is not None
        while True:
            line = await self.proc.stderr.readline()
            if not line:
                break
            log.info("[%s][stderr] %s", self.model_id, line.decode("utf-8", "replace").rstrip())
