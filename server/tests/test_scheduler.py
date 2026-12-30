import asyncio
import json

from app.core.container import container


async def wait_until(pred, timeout_s: float = 25.0, interval: float = 0.1) -> bool:
    loop = asyncio.get_event_loop()
    deadline = loop.time() + timeout_s
    while loop.time() < deadline:
        if pred():
            return True
        await asyncio.sleep(interval)
    return False


def task_row(task_id: str):
    return container.db.query("SELECT * FROM tasks WHERE id=?", (task_id,))[0]


def item_rows(task_id: str):
    return container.db.query("SELECT * FROM items WHERE task_id=? ORDER BY idx", (task_id,))


async def _boot():
    container.init()
    wm = container.worker_manager
    sched = container.scheduler
    wm.seed_mock_models()
    sched.start()
    wm.start_watchdog()
    return sched


async def test_gentle_pause_resume(make_queue, make_task):
    """AC-07 温和档：当前批完成后截停；恢复后继续完成。"""
    sched = await _boot()
    q = make_queue("q")
    t1 = make_task(q, "mock-batch", count=4, batch_size=2)
    t2 = make_task(q, "mock-batch", count=2, batch_size=2)

    assert await wait_until(lambda: any(i["status"] == "succeeded" for i in item_rows(t1)))
    container.db.execute("UPDATE queues SET state='paused_gentle' WHERE id=?", (q,))
    sched.wake()
    await asyncio.sleep(1.2)
    assert task_row(t2)["status"] == "pending"
    assert all(i["status"] != "running" for i in item_rows(t2))
    assert task_row(t1)["status"] in ("paused", "completed")

    container.db.execute("UPDATE queues SET state='active' WHERE id=?", (q,))
    container.db.execute("UPDATE tasks SET status='pending' WHERE id=? AND status='paused'", (t1,))
    sched.wake()
    assert await wait_until(lambda: task_row(t1)["status"] == "completed"
                            and task_row(t2)["status"] == "completed")
    assert all(i["status"] == "succeeded" for i in item_rows(t1) + item_rows(t2))


async def test_cancel_running_releases_lock(make_queue, make_task):
    """AC-08：取消运行中任务 → 全部项 cancelled，锁释放，后续任务可执行。"""
    sched = await _boot()
    q = make_queue("q")
    t1 = make_task(q, "mock-fast", count=6, batch_size=1)
    assert await wait_until(lambda: task_row(t1)["status"] == "running")
    sched.request_interrupt(t1, "cancel")
    assert await wait_until(lambda: task_row(t1)["status"] == "cancelled", timeout_s=10)
    assert all(i["status"] == "cancelled" for i in item_rows(t1))
    t2 = make_task(q, "mock-batch", count=1, batch_size=1)
    assert await wait_until(lambda: task_row(t2)["status"] == "completed", timeout_s=15)


async def test_top_does_not_preempt_running(make_queue, make_task):
    """AC-09：置顶不抢占运行中；下一个执行位归置顶任务。"""
    await _boot()
    q = make_queue("q")
    t1 = make_task(q, "mock-fast", count=2, batch_size=1)
    assert await wait_until(lambda: task_row(t1)["status"] == "running")
    make_task(q, "mock-batch", count=1, batch_size=1)
    t3 = make_task(q, "mock-batch", count=1, batch_size=1)
    container.db.execute("UPDATE tasks SET priority=1 WHERE id=?", (t3,))
    container.scheduler.wake()
    assert await wait_until(lambda: task_row(t1)["status"] == "completed", timeout_s=15)
    assert all(i["status"] == "succeeded" for i in item_rows(t1))
    t2 = container.db.query(
        "SELECT id FROM tasks WHERE queue_id=? AND model_id='mock-batch' AND priority=0", (q,)
    )[0]["id"]
    assert await wait_until(lambda: task_row(t2)["status"] == "completed"
                            and task_row(t3)["status"] == "completed", timeout_s=15)
    assert task_row(t3)["started_at"] < task_row(t2)["started_at"]


async def test_oom_downgrade_ladder(make_queue, make_task):
    """AC-12（mock）：OOM → 减半重切 → batch=1 成功；降批事件入库。"""
    await _boot()
    q = make_queue("q")
    t1 = make_task(q, "mock-oom", count=4, batch_size=4)
    assert await wait_until(
        lambda: task_row(t1)["status"] in ("completed", "partially_failed"), timeout_s=25)
    assert task_row(t1)["status"] == "completed"
    assert all(i["status"] == "succeeded" for i in item_rows(t1))
    assert json.loads(task_row(t1)["effective_params_json"])["batch_size"] == 1
    ev = container.db.query(
        "SELECT id FROM events WHERE topic='task' AND entity_id=? AND type='oom_downgrade'",
        (t1,),
    )
    assert len(ev) >= 1
