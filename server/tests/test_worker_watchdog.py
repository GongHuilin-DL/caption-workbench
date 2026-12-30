import asyncio

from app.core.container import container


async def wait_until(pred, timeout_s: float = 35.0, interval: float = 0.1) -> bool:
    loop = asyncio.get_event_loop()
    deadline = loop.time() + timeout_s
    while loop.time() < deadline:
        if pred():
            return True
        await asyncio.sleep(interval)
    return False


def task_row(task_id: str):
    return container.db.query("SELECT * FROM tasks WHERE id=?", (task_id,))[0]


async def test_stalled_worker_marked_dead(make_queue, make_task):
    """AC-11：心跳静默超限 → 判死 → 当前项 WORKER_DEAD → 锁释放、调度继续。"""
    container.init()
    wm = container.worker_manager
    sched = container.scheduler
    wm.seed_mock_models()
    sched.start()
    wm.start_watchdog()
    q = make_queue("q")
    t1 = make_task(q, "mock-stall", count=1, batch_size=1)
    assert await wait_until(lambda: task_row(t1)["status"] == "failed", timeout_s=30)
    it = container.db.query(
        "SELECT * FROM items WHERE task_id=? ORDER BY idx", (t1,))[0]
    assert it["status"] == "failed"
    assert it["error_code"] == "WORKER_DEAD"
    mc = container.db.query(
        "SELECT state, last_error FROM model_configs WHERE model_id='mock-stall'")[0]
    assert mc["state"] == "error"
    t2 = make_task(q, "mock-batch", count=1, batch_size=1)
    assert await wait_until(lambda: task_row(t2)["status"] == "completed", timeout_s=20)
