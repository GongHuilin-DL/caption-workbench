import time

from app.services.events import emit


def recover_after_restart(db) -> dict:
    """§5.2 / AC-10：running 任务/项 → failed(INTERRUPTED)；pending 保留；模型状态复位。"""
    now = time.time()
    trows = db.query("SELECT id FROM tasks WHERE status='running'")
    icount = db.query("SELECT COUNT(*) AS c FROM items WHERE status='running'")[0]["c"]
    for t in trows:
        db.execute(
            "UPDATE tasks SET status='failed', error_code='INTERRUPTED', "
            "error_detail='进程重启中断恢复', finished_at=?, updated_at=? WHERE id=?",
            (now, now, t["id"]),
        )
        emit(db, "task", t["id"], "task_interrupted", {})
    db.execute(
        "UPDATE items SET status='failed', error_code='INTERRUPTED', "
        "error_detail='进程重启中断恢复', updated_at=? WHERE status='running'",
        (now,),
    )
    db.execute(
        "UPDATE model_configs SET state='unloaded', updated_at=? WHERE state != 'unloaded'",
        (now,),
    )
    counts = {"interrupted_tasks": len(trows), "interrupted_items": icount}
    emit(db, "system", None, "recovery_done", counts)
    return counts
