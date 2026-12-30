import json
import time
import uuid

import pytest

from app.core.container import container


@pytest.fixture(autouse=True)
async def fresh_container(tmp_path, monkeypatch):
    """每个用例独立数据目录；teardown 在事件循环关闭前回收 worker 子进程。"""
    monkeypatch.setenv("CW_DATA_DIR", str(tmp_path))
    container.reset()
    yield
    if container.worker_manager is not None:
        await container.worker_manager.shutdown_async()
    container.reset()


@pytest.fixture()
def make_queue():
    def _make(name: str) -> str:
        qid = uuid.uuid4().hex
        now = time.time()
        container.db.execute(
            "INSERT INTO queues(id, name, state, created_at, updated_at) "
            "VALUES(?,?,'active',?,?)",
            (qid, name, now, now),
        )
        return qid
    return _make


@pytest.fixture()
def make_task():
    def _make(queue_id: str, model_id: str, count: int = 1,
              batch_size: int = 1, priority: int = 0) -> str:
        task_id = uuid.uuid4().hex
        now = time.time()
        container.db.execute(
            "INSERT INTO tasks(id, queue_id, model_id, kind, status, priority, "
            "effective_params_json, created_at, updated_at) "
            "VALUES(?,?,?,?, 'pending', ?, ?, ?, ?)",
            (task_id, queue_id, model_id, "image", priority,
             json.dumps({"batch_size": batch_size}), now, now),
        )
        for i in range(count):
            container.db.execute(
                "INSERT INTO items(id, task_id, idx, kind, status, source_ref, "
                "created_at, updated_at) VALUES(?,?,?,?, 'pending', ?, ?, ?)",
                (uuid.uuid4().hex, task_id, i, "image", f"mock-{i}", now, now),
            )
        return task_id
    return _make
