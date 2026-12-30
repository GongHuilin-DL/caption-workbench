import asyncio
import sys

import pytest
from fastapi import HTTPException

from app.api.tasks import TaskCreate, create_task
from app.core.container import container
from app.workers.client import WorkerClient, WorkerError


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


async def test_load_error_fails_fast():
    """回归 A2：载入期 error（无 request_id）必须快速失败并携带真实错误码。"""
    code = (
        "import sys,json,time\n"
        "for line in sys.stdin:\n"
        "  env=json.loads(line)\n"
        "  t=env['type']\n"
        "  if t=='hello':\n"
        "    print(json.dumps({'v':1,'type':'hello_ack','id':None,'ts':time.time(),"
        "'payload':{'protocol_version':1,'model_id':'m','model_version':'1',"
        "'adapter_version':'1','capabilities':{}}}),flush=True)\n"
        "  elif t=='load':\n"
        "    print(json.dumps({'v':1,'type':'error','id':None,'ts':time.time(),"
        "'payload':{'request_id':None,'code':'LOAD_FAILED','message':'boom'}}),flush=True)\n"
        "    break\n"
    )
    c = WorkerClient("m", sys.executable, ["-c", code],
                     load_timeout_s=5, infer_timeout_s=5)
    await c.start()
    with pytest.raises(WorkerError) as ei:
        await c.load({}, backend="x")
    assert ei.value.code == "LOAD_FAILED"
    assert "boom" in ei.value.payload.get("message", "")
    await c.aclose()


async def test_all_items_failed_marks_task_failed(make_queue, make_task):
    """回归 A1：全失败任务状态=failed（修复前误判 partially_failed）。"""
    container.init()
    wm = container.worker_manager
    wm.seed_mock_models()
    container.scheduler.start()
    wm.start_watchdog()
    q = make_queue("q")
    t = make_task(q, "mock-crash", count=2, batch_size=2)
    assert await wait_until(lambda: task_row(t)["status"] == "failed", timeout_s=25)
    items = container.db.query("SELECT status FROM items WHERE task_id=?", (t,))
    assert all(i["status"] == "failed" for i in items)


async def test_create_task_rejects_unknown_param(make_queue):
    """回归 B1：manifest 模型的未知参数被服务端拒绝。"""
    container.init()
    container.worker_manager.seed_all()
    q = make_queue("q")
    with pytest.raises(HTTPException) as ei:
        await create_task(TaskCreate(queue_id=q, model_id="wd14-vit-tagger-v3",
                                     params={"totally_unknown": 1}))
    assert ei.value.status_code == 400
