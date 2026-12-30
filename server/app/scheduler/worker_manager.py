from __future__ import annotations

import asyncio
import json
import logging
import time
from dataclasses import dataclass, field
from pathlib import Path

from app.core.settings import SettingsService
from app.db.engine import Database
from app.models.manifest import Manifest, ModelRegistry
from app.scheduler.gpu_lock import GpuLock
from app.services.events import emit
from app.workers.client import WorkerClient
from app.workers.spawn import resolve_python_executable, worker_env

log = logging.getLogger("worker.manager")

SERVER_ROOT = Path(__file__).resolve().parents[2]
MOCK_WORKER_PATH = SERVER_ROOT / "app" / "workers" / "mock_worker.py"


@dataclass
class MockModelSpec:
    model_id: str
    behavior: str = "normal"
    model_version: str = "1.0.0"
    load_delay: float = 0.5
    infer_delay: float = 1.5
    heartbeat_interval: float = 5.0
    dead_after_s: float = 30.0
    keep_alive_s: float = 600.0


# F18 修复：故障模型必须显式传 behavior，否则 mock_worker 一律按 normal 运行
MOCK_MODELS: dict[str, MockModelSpec] = {
    "mock-fast": MockModelSpec("mock-fast"),
    "mock-batch": MockModelSpec("mock-batch", infer_delay=0.4),
    "mock-oom": MockModelSpec("mock-oom", behavior="oom", infer_delay=0.4),
    "mock-stall": MockModelSpec("mock-stall", behavior="stall", load_delay=0.3,
                                heartbeat_interval=2.0, dead_after_s=8.0),
    "mock-crash": MockModelSpec("mock-crash", behavior="crash", load_delay=0.3),
}


@dataclass
class ResolvedSpec:
    model_id: str
    kind: str                       # "mock" | "manifest"
    spawn_args: list[str] = field(default_factory=list)
    dead_after_s: float = 30.0
    keep_alive_s: float = 600.0
    load_timeout_s: float = 300.0
    infer_timeout_s: float = 120.0
    max_batch: int = 1
    manifest: Manifest | None = None


@dataclass
class ManagedWorker:
    spec: ResolvedSpec
    client: WorkerClient | None = None
    state: str = "unloaded"
    last_used: float = 0.0
    last_error: str | None = None
    # v11：worker 在 ready 里回报的批次契约。
    # static_batch=True 表示推理图的第一维是固定值（如 ONNX 导出写死 batch），
    # 余数批必须用填充样本补齐，否则会报维度错误、最后的条目"没执行"。
    batch_contract: dict = field(default_factory=dict)


class WorkerManager:
    def __init__(self, db: Database, settings: SettingsService,
                 registry: ModelRegistry | None = None) -> None:
        self.db = db
        self.settings = settings
        self.registry = registry or ModelRegistry()
        self.workers: dict[str, ManagedWorker] = {}
        self.gpu_lock: GpuLock | None = None
        self.on_worker_dead = None
        self._watchdog_task: asyncio.Task | None = None
        self._locks: dict[str, asyncio.Lock] = {}   # A6：每模型加载锁

    # ---------- 注册 ----------
    def seed_mock_models(self) -> None:
        now = time.time()
        for spec in MOCK_MODELS.values():
            self.db.execute(
                "INSERT OR IGNORE INTO model_configs"
                "(model_id, manifest_version, enabled, default_params_json, backend,"
                " keep_alive_s, state, updated_at) VALUES(?,?,?,?,?,?, 'unloaded', ?)",
                (spec.model_id, "mock-1.0.0", 1, "{}", "mock",
                 spec.keep_alive_s, now),
            )
        emit(self.db, "model", None, "mock_models_seeded", {"models": list(MOCK_MODELS)})

    def seed_all(self) -> None:
        self.seed_mock_models()
        self.registry.ensure_seeded(self.db)

    def resolve_spec(self, model_id: str) -> ResolvedSpec:
        mock = MOCK_MODELS.get(model_id)
        if mock is not None:
            return ResolvedSpec(
                model_id=model_id, kind="mock",
                spawn_args=["-u", str(MOCK_WORKER_PATH),
                            "--model-id", model_id,
                            "--model-version", mock.model_version,
                            "--behavior", mock.behavior,
                            "--load-delay", str(mock.load_delay),
                            "--infer-delay", str(mock.infer_delay),
                            "--hb-interval", str(mock.heartbeat_interval)],
                dead_after_s=mock.dead_after_s,
                keep_alive_s=mock.keep_alive_s,
                load_timeout_s=float(self.settings.get("scheduler.load_timeout_s")),
                infer_timeout_s=float(self.settings.get("scheduler.infer_timeout_s")),
                max_batch=16,
            )
        m = self.registry.get(model_id)
        if m is None:
            raise KeyError(f"未知模型：{model_id}")
        return ResolvedSpec(
            model_id=model_id, kind="manifest",
            spawn_args=["-u", str(m.worker_path),
                        "--manifest", str(m.manifest_path),
                        "--model-id", model_id,
                        "--model-version", m.version],
            dead_after_s=float(self.settings.get("scheduler.worker_dead_after_s")),
            keep_alive_s=m.keep_alive_s,
            load_timeout_s=m.load_timeout_s,
            infer_timeout_s=m.infer_timeout_s,
            max_batch=m.max_batch,
            manifest=m,
        )

    # ---------- 加载/卸载 ----------
    async def ensure_loaded(self, model_id: str) -> ManagedWorker:
        lock = self._locks.setdefault(model_id, asyncio.Lock())
        async with lock:
            mw = self.workers.setdefault(model_id,
                                         ManagedWorker(spec=self.resolve_spec(model_id)))
            if mw.client is not None and mw.client.is_alive and mw.state in ("loaded", "inferring"):
                mw.last_used = time.time()
                return mw
            if mw.client is not None:
                await mw.client.unload()
                mw.client = None
            await self._start(mw)
            return mw

    async def _start(self, mw: ManagedWorker) -> None:
        spec = mw.spec
        self._set_state(mw, "loading")
        env = None
        if spec.kind == "manifest":
            python_exe = resolve_python_executable(
                None, spec.manifest.conda_env_name, model_id=spec.model_id)
            backend = spec.manifest.preferred_backend
            model_version = spec.manifest.version
            env = worker_env(python_exe)
        else:
            python_exe = resolve_python_executable(None, None)
            backend = "mock"
            model_version = None
        client = WorkerClient(
            spec.model_id, python_exe, spec.spawn_args,
            load_timeout_s=spec.load_timeout_s,
            infer_timeout_s=spec.infer_timeout_s,
            model_version=model_version,
            env=env,
        )
        try:
            await client.start()
            ready = await client.load(self._load_params(spec), backend=backend)
            emit(self.db, "model", spec.model_id, "model_load_info", ready or {})
            # v11：静态 batch 图的兼容信息随 ready 一起到达（hello_ack 早于
            # 模型加载，拿不到图输入 shape，所以走 ready 而非 capabilities）。
            mw.batch_contract = {
                "static_batch": bool((ready or {}).get("static_batch")),
                "static_batch_size": (ready or {}).get("static_batch_size"),
            }
        except Exception as e:
            await client.aclose()
            self._set_state(mw, "error", f"启动/加载失败：{e}")
            raise
        mw.client = client
        mw.state = "loaded"
        mw.last_used = time.time()
        mw.last_error = None
        self._set_state(mw, "loaded")

    def _load_params(self, spec: ResolvedSpec) -> dict:
        if spec.kind != "manifest":
            return {}
        params: dict = {"hf_repo": spec.manifest.hf_repo}
        row = self.db.query(
            "SELECT user_params_json FROM model_configs WHERE model_id=?",
            (spec.model_id,),
        )
        if row and row[0]["user_params_json"]:
            try:
                params.update(json.loads(row[0]["user_params_json"]))
            except Exception:
                pass
        return params

    async def unload(self, model_id: str, reason: str = "manual") -> None:
        mw = self.workers.get(model_id)
        if mw is None or mw.client is None:
            return
        self._set_state(mw, "unloading")
        await mw.client.unload()
        mw.client = None
        mw.state = "unloaded"
        self._set_state(mw, "unloaded")
        emit(self.db, "model", model_id, "model_unloaded", {"reason": reason})

    async def mark_dead(self, model_id: str, reason: str) -> None:
        mw = self.workers.get(model_id)
        if mw is None:
            return
        if mw.client is not None:
            await mw.client.aclose()
        mw.client = None
        mw.state = "error"
        mw.last_error = reason
        self._set_state(mw, "error", reason)
        if self.on_worker_dead:
            try:
                self.on_worker_dead(model_id, reason)
            except Exception:
                log.exception("on_worker_dead callback error")

    def _set_state(self, mw: ManagedWorker, state: str, error: str | None = None) -> None:
        mw.state = state
        if error is not None:
            mw.last_error = error
        self.db.execute(
            "UPDATE model_configs SET state=?, last_error=?, updated_at=? WHERE model_id=?",
            (state, mw.last_error, time.time(), mw.spec.model_id),
        )
        emit(self.db, "model", mw.spec.model_id, f"model_{state}", {"error": error})

    def set_state(self, mw: ManagedWorker, state: str) -> None:
        """供调度器落库（A5）。"""
        self._set_state(mw, state)

    def start_watchdog(self) -> None:
        self._watchdog_task = asyncio.create_task(self._watchdog_loop())

    async def _watchdog_loop(self) -> None:
        while True:
            await asyncio.sleep(3)
            now = time.time()
            for model_id, mw in list(self.workers.items()):
                c = mw.client
                if c is None:
                    continue
                if not c.is_alive:
                    await self.mark_dead(model_id,
                                         f"worker exited (returncode={c.returncode})")
                    continue
                silence = now - c.last_heartbeat
                if silence > mw.spec.dead_after_s:
                    await self.mark_dead(
                        model_id,
                        f"心跳静默 {silence:.0f}s > {mw.spec.dead_after_s}s（AC-11 判死）")
                    continue
                if (mw.state == "loaded" and mw.spec.keep_alive_s
                        and now - mw.last_used > mw.spec.keep_alive_s):
                    await self.unload(model_id, reason="idle_timeout")

    async def shutdown_async(self) -> None:
        """在事件循环关闭前回收看门狗与全部 worker transport。"""
        if self._watchdog_task is not None:
            self._watchdog_task.cancel()
            try:
                await self._watchdog_task
            except (asyncio.CancelledError, Exception):
                pass
            self._watchdog_task = None
        for mw in list(self.workers.values()):
            if mw.client is not None:
                await mw.client.aclose()
                mw.client = None
        self.workers.clear()

    def stop_sync(self) -> None:
        """无事件循环时的兜底（正常关停走 shutdown_async）。"""
        if self._watchdog_task is not None:
            self._watchdog_task.cancel()
            self._watchdog_task = None
        for mw in self.workers.values():
            if mw.client is not None:
                mw.client.kill_hard()
        self.workers.clear()
