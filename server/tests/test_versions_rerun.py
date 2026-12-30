import asyncio
import json

from app.api.tasks import TaskCreate, create_task, rerun_task
from app.core.container import container


async def wait_until(pred, timeout_s: float = 25.0, interval: float = 0.1) -> bool:
    loop = asyncio.get_event_loop()
    deadline = loop.time() + timeout_s
    while loop.time() < deadline:
        if pred():
            return True
        await asyncio.sleep(interval)
    return False


def _boot() -> None:
    container.init()
    wm = container.worker_manager
    wm.seed_mock_models()
    container.scheduler.start()
    wm.start_watchdog()


def _task_status(task_id: str) -> str:
    return container.db.query(
        "SELECT status FROM tasks WHERE id=?", (task_id,))[0]["status"]


async def test_inference_records_version_snapshot(make_queue):
    _boot()
    q = make_queue("q")
    res = await create_task(TaskCreate(
        queue_id=q, model_id="mock-fast", count=1,
        params={"seed": 42, "temperature": 0.5}))
    task_id = res["task_id"]
    assert await wait_until(lambda: _task_status(task_id) == "completed")

    item = container.db.query(
        "SELECT * FROM items WHERE task_id=? ORDER BY idx", (task_id,))[0]
    assert item["current_version_id"]
    vs = container.db.query(
        "SELECT * FROM prompt_versions WHERE item_id=?", (item["id"],))
    assert len(vs) == 1
    v = vs[0]
    assert v["is_current"] == 1
    assert v["origin"] == "inference"
    snap = json.loads(v["params_json"])
    assert set(snap.keys()) == {"user", "default", "effective"}
    assert snap["user"].get("seed") == 42
    assert "batch_size" in snap["effective"]
    assert json.loads(v["tags_json"]) is not None


async def test_rerun_preserves_effective_params(make_queue):
    """AC-15 核心：重跑任务沿用原生效参数与种子。"""
    _boot()
    q = make_queue("q")
    res = await create_task(TaskCreate(
        queue_id=q, model_id="mock-batch", count=2, batch_size=1, params={"seed": 7}))
    task_id = res["task_id"]
    assert await wait_until(lambda: _task_status(task_id) == "completed")

    r = await rerun_task(task_id)
    new_id = r["task_id"]
    orig = container.db.query("SELECT * FROM tasks WHERE id=?", (task_id,))[0]
    new = container.db.query("SELECT * FROM tasks WHERE id=?", (new_id,))[0]
    assert new["rerun_of_task_id"] == task_id
    assert json.loads(new["effective_params_json"]) == \
        json.loads(orig["effective_params_json"])
    assert new["seed"] == orig["seed"]
    assert await wait_until(lambda: _task_status(new_id) == "completed")

    new_item = container.db.query(
        "SELECT * FROM items WHERE task_id=? ORDER BY idx", (new_id,))[0]
    v = container.db.query(
        "SELECT * FROM prompt_versions WHERE item_id=? AND is_current=1",
        (new_item["id"],))[0]
    assert json.loads(v["params_json"])["effective"] == \
        json.loads(orig["effective_params_json"])
