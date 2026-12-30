from __future__ import annotations

import json
import sqlite3
import time
import uuid
from pathlib import Path

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.core.container import container
from app.core.paths import data_dir
from app.core.security import is_path_allowed
from app.services.events import emit
from app.services.files import (
    delete_objects_if_unref,
    ensure_image_row,
    ingest_file,
    object_digest_of,
    object_path,
)

router = APIRouter(tags=["tasks"])


def _d(row) -> dict:
    return dict(row)


class QueueCreate(BaseModel):
    name: str


class PauseBody(BaseModel):
    mode: str = "gentle"


class TaskCreate(BaseModel):
    queue_id: str
    model_id: str
    count: int = 1
    batch_size: int = 1
    params: dict = {}
    image_paths: list[str] | None = None
    image_hashes: list[str] | None = None


class ReorderBody(BaseModel):
    order: list[str]


@router.post("/api/queues")
async def create_queue(body: QueueCreate) -> dict:
    qid = uuid.uuid4().hex
    now = time.time()
    try:
        container.db.execute(
            "INSERT INTO queues(id, name, state, created_at, updated_at) "
            "VALUES(?,?, 'active', ?, ?)",
            (qid, body.name, now, now),
        )
    except sqlite3.IntegrityError:
        raise HTTPException(400, f"队列名已存在：{body.name}")
    emit(container.db, "queue", qid, "queue_created", {"name": body.name})
    return _d(container.db.query("SELECT * FROM queues WHERE id=?", (qid,))[0])


@router.get("/api/queues")
async def list_queues() -> list[dict]:
    return [_d(r) for r in
            container.db.query("SELECT * FROM queues ORDER BY sort_order, created_at")]


@router.post("/api/queues/{queue_id}/pause")
async def pause_queue(queue_id: str, body: PauseBody) -> dict:
    if body.mode not in ("gentle", "immediate"):
        raise HTTPException(400, "mode must be gentle|immediate")
    state = "paused_gentle" if body.mode == "gentle" else "paused_immediate"
    container.db.execute("UPDATE queues SET state=?, updated_at=? WHERE id=?",
                         (state, time.time(), queue_id))
    emit(container.db, "queue", queue_id, "queue_paused", {"mode": body.mode})
    if body.mode == "immediate":
        running = container.db.query(
            "SELECT id FROM tasks WHERE queue_id=? AND status='running' LIMIT 1",
            (queue_id,),
        )
        if running:
            container.scheduler.request_interrupt(running[0]["id"], "pause_immediate")
    container.scheduler.wake()
    return {"queue_id": queue_id, "state": state}


@router.post("/api/queues/{queue_id}/resume")
async def resume_queue(queue_id: str) -> dict:
    container.db.execute("UPDATE queues SET state='active', updated_at=? WHERE id=?",
                         (time.time(), queue_id))
    container.db.execute(
        "UPDATE tasks SET status='pending', updated_at=? "
        "WHERE queue_id=? AND status='paused'",
        (time.time(), queue_id),
    )
    emit(container.db, "queue", queue_id, "queue_resumed", {})
    container.scheduler.wake()
    return {"queue_id": queue_id, "state": "active"}


@router.post("/api/queues/reorder")
async def reorder_queues(body: ReorderBody) -> dict:
    for i, qid in enumerate(body.order):
        container.db.execute(
            "UPDATE queues SET sort_order=?, updated_at=? WHERE id=?",
            (i, time.time(), qid),
        )
    emit(container.db, "queue", None, "queues_reordered", {"order": body.order})
    return {"order": body.order}


@router.delete("/api/queues/{queue_id}")
async def delete_queue(queue_id: str) -> dict:
    rows = container.db.query("SELECT * FROM queues WHERE id=?", (queue_id,))
    if not rows:
        raise HTTPException(404, "queue not found")
    used = container.db.query(
        "SELECT COUNT(*) AS c FROM tasks WHERE queue_id=?", (queue_id,))[0]["c"]
    if used:
        raise HTTPException(409, f"队列含 {used} 个任务；请先删除任务后再删除队列")
    container.db.execute("DELETE FROM queues WHERE id=?", (queue_id,))
    emit(container.db, "queue", queue_id, "queue_deleted", {})
    return {"queue_id": queue_id, "deleted": True}


@router.post("/api/tasks")
async def create_task(body: TaskCreate) -> dict:
    if not container.db.query("SELECT 1 FROM queues WHERE id=?", (body.queue_id,)):
        raise HTTPException(404, "queue not found")
    if not container.db.query("SELECT 1 FROM model_configs WHERE model_id=?",
                              (body.model_id,)):
        raise HTTPException(404, f"model not found: {body.model_id}")
    try:
        spec = container.worker_manager.resolve_spec(body.model_id)
    except KeyError as e:
        raise HTTPException(404, str(e))
    batch_size = min(max(1, body.batch_size), spec.max_batch)   # max_batch 硬约束

    storage_mode = container.settings.get("paths.storage_mode") or "copy"
    allowed_extra = container.settings.get("paths.allowed_source_dirs") or []
    allowed_roots = [data_dir()] + [Path(d) for d in allowed_extra]
    sources: list[dict] = []   # {ref, digest}
    for p in body.image_paths or []:
        fp = Path(p)
        if not fp.is_file():
            raise HTTPException(400, f"图片不存在：{p}")
        if not is_path_allowed(fp, allowed_roots):   # AC-20
            raise HTTPException(403, f"路径不在白名单内：{p}（可在 设置 → 允许的源目录 添加）")
        ing = ingest_file(fp, storage_mode)
        if ing["fell_back"]:
            emit(container.db, "system", ing["hash"], "storage_fallback",
                 {"requested": storage_mode, "used": ing["mode_used"],
                  "source": ing["source"]})
        sources.append({"ref": ing["path"], "digest": ing["hash"]})
    for h in body.image_hashes or []:
        op = object_path(h)
        if not op.is_file():
            raise HTTPException(400, f"对象不存在：{h}")
        sources.append({"ref": str(op), "digest": h})

    count = len(sources) if sources else max(1, body.count)
    task_id = uuid.uuid4().hex
    now = time.time()
    reg_defaults: dict = {}
    m = container.worker_manager.registry.get(body.model_id)
    if m:
        reg_defaults = {"params": m.defaults["params"],
                        "decode": m.defaults["decode"],
                        "system_prompt": m.defaults["system_prompt"]}

    # B1：按 params/decode schema（+ params_matrix）做服务端白名单校验
    if m is not None:
        allowed = {"batch_size"}
        for name in ("params.schema.json", "decode.schema.json"):
            f = m.manifest_path.parent / name
            if f.exists():
                try:
                    allowed |= set(json.loads(f.read_text(encoding="utf-8"))
                                   .get("properties", {}).keys())
                except Exception:
                    pass
        matrix = (m.raw.get("backends", {}) or {}).get("params_matrix", {}) or {}
        allowed |= set(matrix.get(m.preferred_backend, {}).get("supported_params", []))
        if m.defaults.get("system_prompt") is not None:
            allowed |= {"system_prompt"}
        unknown = set(body.params) - allowed
        if unknown:
            raise HTTPException(
                400, f"不支持的参数：{sorted(unknown)}；可用：{sorted(allowed - {'batch_size'})}")

    # F58：把模型级配置并入生效快照，使"生效参数"忠实反映三层合并结果
    model_cfg: dict = {}
    cfg_row = container.db.query(
        "SELECT user_params_json FROM model_configs WHERE model_id=?", (body.model_id,))
    if cfg_row and cfg_row[0]["user_params_json"]:
        try:
            model_cfg = {k: v for k, v in json.loads(cfg_row[0]["user_params_json"]).items()
                         if k not in ("model_path", "hf_repo")}
        except Exception:
            pass
    flat_defaults: dict = {**(reg_defaults.get("params") or {}),
                           **(reg_defaults.get("decode") or {})}
    if reg_defaults.get("system_prompt") is not None:
        flat_defaults["system_prompt"] = reg_defaults["system_prompt"]
    # F41：batch_size 放在最后，params 不可覆盖 max_batch 硬约束
    effective = {**flat_defaults, **model_cfg, **body.params, "batch_size": batch_size}
    seed = effective.get("seed")
    container.db.execute(
        "INSERT INTO tasks(id, queue_id, model_id, kind, status, priority,"
        " user_params_json, default_params_json, effective_params_json, seed,"
        " created_at, updated_at)"
        " VALUES(?,?,?,?, 'pending', 0, ?, ?, ?, ?, ?, ?)",
        (task_id, body.queue_id, body.model_id, "image",
         json.dumps(body.params, ensure_ascii=False),
         json.dumps(reg_defaults, ensure_ascii=False),
         json.dumps(effective, ensure_ascii=False),
         seed, now, now),
    )
    for i in range(count):
        iid = uuid.uuid4().hex
        ref = sources[i]["ref"] if sources else f"mock-{i}"
        container.db.execute(
            "INSERT INTO items(id, task_id, idx, kind, status, source_ref, "
            "created_at, updated_at) VALUES(?,?,?,?, 'pending', ?, ?, ?)",
            (iid, task_id, i, "image", ref, now, now),
        )
        if sources:
            ensure_image_row(container.db, iid, sources[i]["digest"])
    emit(container.db, "task", task_id, "task_submitted",
         {"model_id": body.model_id, "count": count, "batch_size": batch_size})
    container.scheduler.wake()
    return {"task_id": task_id, "items": count, "batch_size": batch_size}


@router.get("/api/tasks")
async def list_tasks(status: str | None = None, queue_id: str | None = None,
                     model_id: str | None = None, model_like: str | None = None,
                     limit: int = 20, offset: int = 0,
                     sort_by: str = "created_at", sort_order: str = "desc") -> dict:
    allowed = {"created_at", "started_at", "finished_at", "duration_ms",
               "priority", "model_id", "status"}
    sort_by = sort_by if sort_by in allowed else "created_at"
    order = "ASC" if sort_order.lower() == "asc" else "DESC"
    where = "WHERE 1=1"
    args: list = []
    if status:
        parts = [s for s in status.split(",") if s]
        if len(parts) == 1:
            where += " AND status=?"
            args.append(parts[0])
        elif parts:
            where += " AND status IN (" + ",".join("?" for _ in parts) + ")"
            args.extend(parts)
    if queue_id:
        where += " AND queue_id=?"
        args.append(queue_id)
    if model_id:
        where += " AND model_id=?"
        args.append(model_id)
    if model_like:
        where += " AND model_id LIKE ?"
        args.append(f"%{model_like}%")
    total = container.db.query(
        f"SELECT COUNT(*) AS c FROM tasks {where}", tuple(args))[0]["c"]
    rows = container.db.query(
        f"SELECT * FROM tasks {where} ORDER BY {sort_by} {order} LIMIT ? OFFSET ?",
        tuple(args + [max(1, min(100, limit)), max(0, offset)]),
    )
    return {"items": [_d(r) for r in rows], "total": total,
            "offset": offset, "limit": limit}


@router.get("/api/tasks/{task_id}")
async def get_task(task_id: str) -> dict:
    rows = container.db.query("SELECT * FROM tasks WHERE id=?", (task_id,))
    if not rows:
        raise HTTPException(404, "task not found")
    task = _d(rows[0])
    task["items"] = [_d(r) for r in container.db.query(
        "SELECT * FROM items WHERE task_id=? ORDER BY idx", (task_id,))]
    return task


@router.post("/api/tasks/{task_id}/cancel")
async def cancel_task(task_id: str) -> dict:
    rows = container.db.query("SELECT * FROM tasks WHERE id=?", (task_id,))
    if not rows:
        raise HTTPException(404, "task not found")
    t = rows[0]
    now = time.time()
    if t["status"] in ("completed", "failed", "cancelled"):
        return {"task_id": task_id, "status": t["status"]}
    if t["status"] == "running":
        container.scheduler.request_interrupt(task_id, "cancel")
        return {"task_id": task_id, "status": "cancelling"}
    container.db.execute(
        "UPDATE items SET status='cancelled', updated_at=? "
        "WHERE task_id=? AND status IN ('pending','running')",
        (now, task_id),
    )
    container.db.execute(
        "UPDATE tasks SET status='cancelled', finished_at=?, updated_at=? WHERE id=?",
        (now, now, task_id),
    )
    emit(container.db, "task", task_id, "task_cancelled", {})
    container.scheduler.wake()
    return {"task_id": task_id, "status": "cancelled"}


@router.post("/api/tasks/{task_id}/top")
async def top_task(task_id: str) -> dict:
    rows = container.db.query("SELECT * FROM tasks WHERE id=?", (task_id,))
    if not rows:
        raise HTTPException(404, "task not found")
    t = rows[0]
    if t["status"] != "pending":
        raise HTTPException(409, f"仅 pending 任务可置顶（当前 {t['status']}）；不抢占运行中任务")
    maxp = container.db.query(
        "SELECT COALESCE(MAX(priority),0) AS m FROM tasks WHERE queue_id=?",
        (t["queue_id"],),
    )[0]["m"]
    container.db.execute("UPDATE tasks SET priority=?, updated_at=? WHERE id=?",
                         (maxp + 1, time.time(), task_id))
    emit(container.db, "task", task_id, "task_top", {"priority": maxp + 1})
    container.scheduler.wake()
    return {"task_id": task_id, "priority": maxp + 1}


@router.post("/api/tasks/{task_id}/rerun")
async def rerun_task(task_id: str) -> dict:
    """按快照复现：沿用原任务生效参数与种子重建新任务（AC-15）。"""
    rows = container.db.query("SELECT * FROM tasks WHERE id=?", (task_id,))
    if not rows:
        raise HTTPException(404, "task not found")
    orig = rows[0]
    if orig["status"] == "running":
        raise HTTPException(409, "运行中任务不可复现，请先等待完成或取消")
    items = container.db.query(
        "SELECT * FROM items WHERE task_id=? ORDER BY idx", (task_id,))
    if not items:
        raise HTTPException(400, "原任务无条目")
    missing = [i["source_ref"] for i in items
               if i["source_ref"] and not i["source_ref"].startswith("mock-")
               and not Path(i["source_ref"]).is_file()]
    if missing:
        raise HTTPException(400, f"源文件缺失，无法复现：{missing[:3]}")

    try:
        effective = json.loads(orig["effective_params_json"] or "{}")
    except Exception:
        effective = {}
    user = orig["user_params_json"] or json.dumps(
        {k: v for k, v in effective.items() if k != "batch_size"}, ensure_ascii=False)
    m = container.worker_manager.registry.get(orig["model_id"])
    defaults = (json.dumps({"params": m.defaults["params"],
                            "decode": m.defaults["decode"],
                            "system_prompt": m.defaults["system_prompt"]},
                           ensure_ascii=False)
                if m else (orig["default_params_json"] or "{}"))

    new_id = uuid.uuid4().hex
    now = time.time()
    container.db.execute(
        "INSERT INTO tasks(id, queue_id, model_id, kind, status, priority,"
        " user_params_json, default_params_json, effective_params_json, seed,"
        " rerun_of_task_id, created_at, updated_at)"
        " VALUES(?,?,?,?, 'pending', ?, ?, ?, ?, ?, ?, ?, ?)",
        (new_id, orig["queue_id"], orig["model_id"], orig["kind"], orig["priority"],
         user, defaults, json.dumps(effective, ensure_ascii=False),
         orig["seed"], task_id, now, now),
    )
    for it in items:
        iid = uuid.uuid4().hex
        container.db.execute(
            "INSERT INTO items(id, task_id, idx, kind, status, source_ref, "
            "created_at, updated_at) VALUES(?,?,?,?, 'pending', ?, ?, ?)",
            (iid, new_id, it["idx"], it["kind"], it["source_ref"], now, now),
        )
        digest = object_digest_of(it["source_ref"])
        if digest:
            ensure_image_row(container.db, iid, digest)   # A4：重建引用
    emit(container.db, "task", new_id, "task_rerun", {"rerun_of": task_id})
    container.scheduler.wake()
    return {"task_id": new_id, "rerun_of": task_id, "items": len(items)}


@router.post("/api/tasks/{task_id}/retry-failed")
async def retry_failed_items(task_id: str) -> dict:
    """重试失败项（§4.3）：failed/cancelled 项 → pending，任务回 pending 重新入队。"""
    rows = container.db.query("SELECT * FROM tasks WHERE id=?", (task_id,))
    if not rows:
        raise HTTPException(404, "task not found")
    if rows[0]["status"] == "running":
        raise HTTPException(409, "运行中任务不可重试")
    cur = container.db.execute(
        "UPDATE items SET status='pending', error_code=NULL, error_detail=NULL, updated_at=? "
        "WHERE task_id=? AND status IN ('failed','cancelled')",
        (time.time(), task_id),
    )
    container.db.execute(
        "UPDATE tasks SET status='pending', error_code=NULL, error_detail=NULL, "
        "updated_at=? WHERE id=?", (time.time(), task_id),
    )
    emit(container.db, "task", task_id, "task_retry_failed", {"requeued": cur.rowcount})
    container.scheduler.wake()
    return {"task_id": task_id, "requeued": cur.rowcount}


def _cascade_delete_task(task_id: str) -> list[str]:
    hashes = [r["object_hash"] for r in container.db.query(
        "SELECT DISTINCT i.object_hash AS object_hash FROM images i "
        "JOIN items it ON it.id = i.item_id WHERE it.task_id=?", (task_id,))]
    container.db.execute(
        "DELETE FROM prompt_versions WHERE item_id IN "
        "(SELECT id FROM items WHERE task_id=?)", (task_id,))
    container.db.execute(
        "DELETE FROM images WHERE item_id IN (SELECT id FROM items WHERE task_id=?)",
        (task_id,))
    container.db.execute("DELETE FROM items WHERE task_id=?", (task_id,))
    container.db.execute("DELETE FROM tasks WHERE id=?", (task_id,))
    return hashes


@router.delete("/api/tasks/{task_id}")
async def delete_task(task_id: str, delete_files: bool = False) -> dict:
    """删除任务（级联条目/版本/images 行）。默认保留文件；勾选删文件时
    仅对引用计数为 0 的对象物理删除（AC-18）。"""
    rows = container.db.query("SELECT * FROM tasks WHERE id=?", (task_id,))
    if not rows:
        raise HTTPException(404, "task not found")
    if rows[0]["status"] == "running":
        raise HTTPException(409, "运行中任务不可删除，请先取消")
    hashes = _cascade_delete_task(task_id)
    emit(container.db, "task", task_id, "task_deleted", {"delete_files": delete_files})
    result: dict = {"task_id": task_id, "files_deleted": [], "files_retained": []}
    if delete_files and hashes:
        deleted, retained = delete_objects_if_unref(container.db, hashes)
        result["files_deleted"], result["files_retained"] = deleted, retained
    return result


@router.delete("/api/queues/{queue_id}/pending")
async def clear_queue_pending(queue_id: str) -> dict:
    """清空队列内 pending 任务（记录级删除，不动文件）。"""
    pend = container.db.query(
        "SELECT id FROM tasks WHERE queue_id=? AND status='pending'", (queue_id,))
    count = 0
    for r in pend:
        _cascade_delete_task(r["id"])
        count += 1
    emit(container.db, "queue", queue_id, "queue_cleared", {"count": count})
    container.scheduler.wake()
    return {"cleared": count}
