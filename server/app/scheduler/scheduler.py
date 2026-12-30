from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid

from app.scheduler.gpu_lock import GpuLock
from app.services.events import emit
from app.services.gpu_sampler import GpuSampler
from app.services.results import record_inference_results
from app.workers import protocol as P
from app.workers.client import WorkerError

log = logging.getLogger("scheduler")


class Scheduler:
    """全局串行调度器（P0 版）。

    终态判定：全成功 completed；全失败 failed；混合 partially_failed；取消显式 cancelled。
    """

    def __init__(self, db, settings, worker_manager) -> None:
        self.db = db
        self.settings = settings
        self.wm = worker_manager
        self.gpu_lock = GpuLock()
        worker_manager.gpu_lock = self.gpu_lock
        self.current: dict | None = None
        self._interrupt: dict[str, str] = {}
        self._wake = asyncio.Event()
        self._task: asyncio.Task | None = None

    def start(self) -> None:
        self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

    def stop_sync(self) -> None:
        if self._task is not None:
            self._task.cancel()
            self._task = None

    def wake(self) -> None:
        self._wake.set()

    def request_interrupt(self, task_id: str, mode: str) -> None:
        self._interrupt[task_id] = mode
        cur = self.current
        if cur is not None and cur["task_id"] == task_id and cur.get("client"):

            async def _safe_cancel() -> None:
                try:
                    await cur["client"].cancel(cur["request_id"])
                except Exception:
                    log.debug("cancel 下发失败（worker 可能已退出）", exc_info=True)

            asyncio.create_task(_safe_cancel())
        self.wake()

    async def _loop(self) -> None:
        while True:
            row = self._pick_next()
            if row is None:
                try:
                    await asyncio.wait_for(self._wake.wait(), timeout=2.0)
                except asyncio.TimeoutError:
                    pass
                self._wake.clear()
                continue
            self._wake.clear()
            try:
                await self._run_task(row)
            except Exception:
                log.exception("task %s 调度异常", row["id"])
                self._fail_task(row["id"], P.ERR_INTERNAL, "scheduler exception")

    def _pick_next(self):
        rows = self.db.query(
            "SELECT t.* FROM tasks t JOIN queues q ON q.id = t.queue_id "
            "WHERE t.status = 'pending' AND q.state = 'active' "
            "ORDER BY t.priority DESC, t.created_at ASC LIMIT 1"
        )
        return rows[0] if rows else None

    async def _run_task(self, t) -> None:
        task_id = t["id"]
        now = time.time()
        try:
            spec = self.wm.resolve_spec(t["model_id"])
            backend = spec.manifest.preferred_backend if spec.kind == "manifest" else "mock"
        except Exception:
            backend = None
        self.db.execute(
            "UPDATE tasks SET status='running', backend=COALESCE(backend,?), "
            "started_at=COALESCE(started_at,?), updated_at=? WHERE id=?",
            (backend, now, now, task_id),
        )
        emit(self.db, "task", task_id, "task_started", {"model_id": t["model_id"]})

        while True:
            qrow = self.db.query("SELECT state FROM queues WHERE id=?", (t["queue_id"],))
            if not qrow or qrow[0]["state"] != "active":
                self.db.execute(
                    "UPDATE tasks SET status='paused', updated_at=? WHERE id=?",
                    (time.time(), task_id),
                )
                emit(self.db, "task", task_id, "task_paused",
                     {"queue_state": qrow[0]["state"] if qrow else "?"})
                return

            items = self.db.query(
                "SELECT * FROM items WHERE task_id=? AND status='pending' ORDER BY idx",
                (task_id,),
            )
            if not items:
                break

            params = json.loads(t["effective_params_json"] or "{}")
            batch_size = max(1, int(params.get("batch_size", 1)))
            batch = items[:batch_size]
            outcome = await self._run_batch(t, batch, batch_size, params)

            if outcome == "paused":
                self.db.execute(
                    "UPDATE tasks SET status='paused', updated_at=? WHERE id=?",
                    (time.time(), task_id),
                )
                emit(self.db, "task", task_id, "task_paused", {"reason": "interrupt"})
                return
            if outcome == "cancelled":
                self.db.execute(
                    "UPDATE items SET status='cancelled', updated_at=? "
                    "WHERE task_id=? AND status IN ('pending','running')",
                    (time.time(), task_id),
                )
                self._finish_task(task_id, forced="cancelled")   # F74：取消显式终态
                return
            if outcome == "oom_retry":
                t = self._reload_task(task_id)
                if t is None:
                    return
                continue

        self._finish_task(task_id)

    def _reload_task(self, task_id: str):
        rows = self.db.query("SELECT * FROM tasks WHERE id=?", (task_id,))
        return rows[0] if rows else None

    async def _run_batch(self, t, batch, batch_size: int, params: dict) -> str:
        task_id = t["id"]
        model_id = t["model_id"]

        mode = self._interrupt.pop(task_id, None)
        if mode is not None:
            return self._handle_interrupt(mode, batch)

        try:
            await asyncio.wait_for(self.gpu_lock.acquire(f"task:{task_id}"), timeout=120)
        except asyncio.TimeoutError:
            self._mark_batch(batch, "failed", "GPU_LOCK_TIMEOUT", "等待 GPU 释放超时")
            return "failed"

        rid = uuid.uuid4().hex
        mw = None
        try:
            try:
                mw = await self.wm.ensure_loaded(model_id)
            except Exception as e:
                self._mark_batch(batch, "failed", P.ERR_LOAD_FAILED, str(e))
                return "failed"

            # F21：加载期间到达的中断同样在当前批生效，不推迟到下一批
            mode = self._interrupt.pop(task_id, None)
            if mode is not None:
                return self._handle_interrupt(mode, batch)

            self.wm.set_state(mw, "inferring")
            now = time.time()
            for it in batch:
                self.db.execute(
                    "UPDATE items SET status='running', started_at=?, updated_at=? WHERE id=?",
                    (now, now, it["id"]),
                )
            # v11：全链路区分「配置批次」与「实际批次」。最后一轮不足
            # batch_size 时实际批次就是余数，事件/降批/日志都必须按它来，
            # 否则事件面板会显示 batch_size=8 而 count=2，看起来像静态推理。
            effective = len(batch)
            emit(self.db, "item", batch[0]["id"], "items_running",
                 {"count": effective, "batch_size": effective,
                  "configured_batch_size": batch_size})

            # v21 / WP6：视频条目把抽帧清单附到 inputs，worker 用多图消息推理；
            # 图片条目（无 video_extract_json）逐字节保持 v19 形态。
            inputs = []
            for it in batch:
                d = {"ref": it["source_ref"] or f"mock-{it['idx']}"}
                vej = dict(it).get("video_extract_json")
                if vej:
                    try:
                        frames = (json.loads(vej) or {}).get("frames") or []
                    except (json.JSONDecodeError, TypeError, AttributeError):
                        frames = []
                    if frames:
                        d["frames"] = frames
                        emit(self.db, "item", it["id"], "video_frames_attached",
                             {"count": len(frames)})
                inputs.append(d)
            # 静态 batch 图（ONNX 第一维固定）无法跑余数批：用最后一个样本
            # 复制补齐，结果只取前 effective 个，填充位不落库、不影响条目状态。
            contract = getattr(mw, "batch_contract", None) or {}
            pad = 0
            if contract.get("static_batch") and effective < batch_size:
                fixed = int(contract.get("static_batch_size") or batch_size)
                target = max(effective, min(fixed, batch_size))
                pad = target - effective
                inputs += [dict(inputs[-1]) for _ in range(pad)]
                emit(self.db, "item", batch[0]["id"], "batch_padded",
                     {"effective": effective, "padded": pad, "target": target})

            request = {
                "request_id": rid,
                "inputs": inputs,
                "params": {k: v for k, v in params.items() if k != "batch_size"},
                "batch": effective + pad,
            }
            self.current = {"task_id": task_id, "request_id": rid,
                            "client": mw.client, "items": batch}
            sampler = GpuSampler()
            sampler.start()
            started = time.time()
            try:
                result = await mw.client.infer(request)
            except WorkerError as we:
                return await self._on_infer_error(t, batch, batch_size, we)
            except Exception as e:   # A8：进程死亡导致的 IO 异常
                return await self._on_infer_error(
                    t, batch, batch_size,
                    WorkerError(P.ERR_WORKER_DEAD, {"message": str(e)}))
            finally:
                self.current = None
                sampler.stop()

            dur = int((time.time() - started) * 1000)
            now = time.time()
            vram = result.get("vram_peak_mb") or sampler.peak_mb()
            for it in batch:
                self.db.execute(
                    "UPDATE items SET status='succeeded', finished_at=?, duration_ms=?, "
                    "vram_peak_mb=COALESCE(?, vram_peak_mb), updated_at=? WHERE id=?",
                    (now, dur, vram, now, it["id"]),
                )
            # 填充位的结果必须丢弃，否则 zip(items, outputs) 会多出无效输出、
            # 或让 event preview 取到重复样本的内容。
            if pad:
                items_out_full = (result.get("outputs") or {}).get("items") or []
                result = {**result,
                          "outputs": {**(result.get("outputs") or {}),
                                      "items": items_out_full[:effective]}}
            try:
                record_inference_results(self.db, t, batch, result, mw.spec)
            except Exception:
                log.exception("结果入库失败（不影响任务状态）")
            if vram:
                self.db.execute(
                    "UPDATE tasks SET vram_peak_mb=MAX(COALESCE(vram_peak_mb,0),?) WHERE id=?",
                    (float(vram), task_id),
                )
            items_out = (result.get("outputs") or {}).get("items") or []
            preview = ""
            if items_out:
                first = items_out[0]
                preview = str(first.get("text_raw") or first.get("caption_en")
                              or first.get("text_zh") or "")[:160]
            emit(self.db, "item", batch[0]["id"], "items_succeeded",
                 {"count": effective, "preview": preview})
            mw.last_used = time.time()
            return "ok"
        finally:
            # 无论成功/失败/中断，"inferring" 都必须收敛：否则 DB 里长期停在
            # inferring，模型管理页一直显示「推理中」，而历史归档早已 failed。
            # worker 已被判死（client=None / state=error）时不覆盖其终态。
            if mw is not None and mw.client is not None and mw.state == "inferring":
                if mw.client.is_alive:
                    self.wm.set_state(mw, "loaded")
                    mw.last_used = time.time()
                else:
                    self.wm.set_state(mw, "error", "worker exited during infer")
            if self.gpu_lock.owner == f"task:{task_id}":
                self.gpu_lock.release()

    async def _on_infer_error(self, t, batch, batch_size: int, we: WorkerError) -> str:
        task_id = t["id"]
        log.error("infer failed: task=%s model=%s code=%s message=%s",
                  task_id, t["model_id"], we.code,
                  str(we.payload.get("message") or "")[:500])
        if we.code == P.ERR_CANCELLED:
            mode = self._interrupt.pop(task_id, "cancel")
            return self._handle_interrupt(mode, batch)
        # v11：降批阶梯以**实际批**为准。余数批只有 2 个样本时按配置值 8
        # 去减半会得到 4，既不反映真实显存压力，也会多走几轮重试。
        effective = len(batch)
        if we.code == P.ERR_OOM and effective > 1:
            new_size = max(1, effective // 2)
            emit(self.db, "task", task_id, "oom_downgrade",
                 {"from": effective, "to": new_size})
            self.db.execute(
                "UPDATE tasks SET effective_params_json=?, updated_at=? WHERE id=?",
                (json.dumps({**json.loads(t["effective_params_json"] or "{}"),
                             "batch_size": new_size}),
                 time.time(), task_id),
            )
            self._mark_batch(batch, "pending")
            return "oom_retry"
        # to_thread 里的阻塞推理无法取消：TIMEOUT / WORKER_DEAD / INTERNAL 后
        # 该 worker 可能仍在跑 sess.run，继续复用会把后续批一起拖住（表现为"卡住"）。
        if we.code in (P.ERR_TIMEOUT, P.ERR_WORKER_DEAD, P.ERR_INTERNAL):
            try:
                await self.wm.mark_dead(t["model_id"],
                                        f"infer {we.code}: {we.payload.get('message', '')}"[:300])
            except Exception:
                log.exception("mark_dead after infer error failed")
        self._mark_batch(batch, "failed", we.code, we.payload.get("message"))
        return "failed"

    def _handle_interrupt(self, mode: str, batch) -> str:
        now = time.time()
        if mode == "pause_immediate":
            for it in batch:
                self.db.execute(
                    "UPDATE items SET status='cancelled', error_code='PAUSED_BY_USER', "
                    "error_detail='immediate pause checkpoint', updated_at=? "
                    "WHERE id=? AND status IN ('pending','running')",
                    (now, it["id"]),
                )
            emit(self.db, "item", batch[0]["id"], "items_interrupted", {"mode": mode})
            return "paused"
        for it in batch:
            self.db.execute(
                "UPDATE items SET status='cancelled', updated_at=? "
                "WHERE id=? AND status IN ('pending','running')",
                (now, it["id"]),
            )
        return "cancelled"

    def _mark_batch(self, batch, status: str, code: str | None = None,
                    detail: str | None = None) -> None:
        now = time.time()
        for it in batch:
            self.db.execute(
                "UPDATE items SET status=?, "
                "error_code=COALESCE(?, error_code), "
                "error_detail=COALESCE(?, error_detail), "
                "finished_at=CASE WHEN ? IN ('failed','cancelled') THEN ? ELSE finished_at END, "
                "updated_at=? WHERE id=?",
                (status, code, detail, status, now, now, it["id"]),
            )
        emit(self.db, "item", batch[0]["id"], f"items_{status}",
             {"count": len(batch), "code": code})

    def _finish_task(self, task_id: str, forced: str | None = None) -> None:
        """A1：按条目成败计数控终态；forced 用于取消等显式状态。"""
        now = time.time()
        row = self.db.query("SELECT started_at FROM tasks WHERE id=?", (task_id,))
        started = row[0]["started_at"] if row and row[0]["started_at"] else now
        counts = self.db.query(
            "SELECT SUM(CASE WHEN status='succeeded' THEN 1 ELSE 0 END) AS ok, "
            "SUM(CASE WHEN status='failed' THEN 1 ELSE 0 END) AS fl "
            "FROM items WHERE task_id=?", (task_id,))[0]
        if forced:
            status = forced
        elif counts["fl"] and counts["ok"]:
            status = "partially_failed"
        elif counts["fl"]:
            status = "failed"
        else:
            status = "completed"
        self.db.execute(
            "UPDATE tasks SET status=?, finished_at=?, duration_ms=?, updated_at=? WHERE id=?",
            (status, now, int((now - started) * 1000), now, task_id),
        )
        emit(self.db, "task", task_id, f"task_{status}", {})
        self._auto_merge_video(task_id, status)

    def _auto_merge_video(self, task_id: str, status: str) -> None:
        """v27 分段自动归并 + v35 最终描述 LLM（纯附加动作）。

        任何异常都只发一条事件/日志，不改变任务终态、不重跑推理。
        v35 之前：只有「分段 + 选了 merge_provider_id」才有 LLM 参与，
        单段多帧结果直接当最终文本，缺少「多帧文本 → LLM → 最终描述」链路。
        """
        try:
            t = self.db.query("SELECT * FROM tasks WHERE id=?", (task_id,))
            if not t or dict(t[0]).get("kind") != "video":
                return
            meta = json.loads(dict(t[0]).get("video_extract_json") or "{}")
            from app.core.container import container
            from app.services import video_finalize, video_merge
            primary = meta.get("primary_item_id")
            source_text = ""
            if meta.get("segmented") and meta.get("merge_provider_id"):
                r = video_merge.segments_from_task(self.db, task_id)
                if r["ok"] and r["segments"]:
                    m = video_merge.merge_segments(
                        self.db, container.provider_registry,
                        r["primary_item_id"], r["segments"],
                        meta["merge_provider_id"], "zh-CN")
                    primary = r["primary_item_id"]
                    source_text = str(m.get("text") or "")
                    emit(self.db, "video", task_id, "video_segments_auto_merged",
                         {"mode": m.get("mode"), "degraded": m.get("degraded"),
                          "segment_count": len(r["segments"]), "task_status": status})
            if meta.get("finalize"):
                # 分段任务优先用刚归并出的文本；单段任务取条目当前版本快照
                text = source_text or video_finalize.current_version_text(self.db, primary)
                fin = video_finalize.finalize_description(
                    self.db, container.provider_registry, text=text,
                    item_id=primary,
                    provider_id=meta.get("finalize_provider_id"),
                    instruction=meta.get("finalize_instruction") or "",
                    source_kind="task_frames")
                emit(self.db, "video", task_id, "video_finalized_from_task",
                     {"mode": fin.get("mode"), "degraded": fin.get("degraded"),
                      "generation_id": fin.get("generation_id"),
                      "task_status": status})
        except Exception:
            log.exception("分段自动归并/最终描述失败（不影响任务终态）")

    def _fail_task(self, task_id: str, code: str, detail: str) -> None:
        now = time.time()
        self.db.execute(
            "UPDATE items SET status='failed', error_code=?, error_detail=?, updated_at=? "
            "WHERE task_id=? AND status IN ('pending','running')",
            (code, detail, now, task_id),
        )
        self.db.execute(
            "UPDATE tasks SET status='failed', error_code=?, error_detail=?, "
            "finished_at=?, updated_at=? WHERE id=?",
            (code, detail, now, now, task_id),
        )
        emit(self.db, "task", task_id, "task_failed", {"code": code, "detail": detail})
