"""v3 回归：推理失败后模型状态收敛、不可恢复 worker 清理、离线环境构造、错误日志。"""
import logging
import time

from app.core.container import container
from app.scheduler.worker_manager import ManagedWorker
from app.workers import protocol as P
from app.workers.client import WorkerClient, WorkerError
from app.workers.spawn import worker_env


class FakeClient:
    """不启动子进程的最小 client，用于精确驱动 _run_batch 的失败路径。"""

    def __init__(self, error: WorkerError):
        self.error = error
        self.is_alive = True
        self.aclosed = False

    async def infer(self, request):
        raise self.error

    async def cancel(self, request_id):
        pass

    async def aclose(self):
        self.aclosed = True
        self.is_alive = False


def _prepare(model_id: str, error: WorkerError):
    container.init()
    wm = container.worker_manager
    wm.seed_mock_models()
    spec = wm.resolve_spec(model_id)
    mw = ManagedWorker(spec=spec)
    mw.client = FakeClient(error)
    mw.state = "loaded"
    wm.workers[model_id] = mw
    # 一行任务 + 一行条目，_run_batch 只需要字典形态
    now = time.time()
    t = {"id": "task-v3", "model_id": model_id, "queue_id": "q-v3",
         "effective_params_json": "{}"}
    container.db.execute(
        "INSERT INTO queues(id, name, state, created_at, updated_at) "
        "VALUES(?,?, 'active', ?, ?)", (t["queue_id"], "q", now, now))
    container.db.execute(
        "INSERT INTO tasks(id, queue_id, model_id, kind, status, priority, "
        "effective_params_json, created_at, updated_at) "
        "VALUES(?,?,?,?, 'running', 0, ?, ?, ?)",
        (t["id"], t["queue_id"], model_id, "image", "{}", now, now))
    container.db.execute(
        "INSERT INTO items(id, task_id, idx, kind, status, source_ref, created_at, updated_at) "
        "VALUES(?,?,?,?, 'pending', ?, ?, ?)",
        ("item-v3", t["id"], 0, "image", "mock-0", now, now))
    batch = [container.db.query("SELECT * FROM items WHERE id='item-v3'")[0]]
    return wm, mw, t, batch


async def test_infer_error_recovers_state_to_loaded():
    """可恢复错误：worker 仍存活 → 状态回到 loaded，不再长期停在 inferring。"""
    err = WorkerError(P.ERR_INVALID_INPUT, {"message": "bad image"})
    wm, mw, t, batch = _prepare("mock-fast", err)
    out = await container.scheduler._run_batch(t, batch, 1, {})
    assert out == "failed"
    assert mw.state == "loaded"
    row = container.db.query(
        "SELECT state FROM model_configs WHERE model_id='mock-fast'")[0]
    assert row["state"] == "loaded"
    assert container.db.query("SELECT status FROM items WHERE id='item-v3'")[0]["status"] == "failed"


async def test_unrecoverable_infer_error_kills_worker_and_marks_error():
    """INTERNAL/TIMEOUT/WORKER_DEAD：阻塞推理不可取消 → 释放 worker 并标 error。"""
    err = WorkerError(P.ERR_INTERNAL,
                      {"message": "RuntimeError: sess.run failed", "detail": "traceback..."})
    wm, mw, t, batch = _prepare("mock-batch", err)
    fake = mw.client
    out = await container.scheduler._run_batch(t, batch, 1, {})
    assert out == "failed"
    assert fake.aclosed
    assert mw.client is None
    assert mw.state == "error"
    row = container.db.query(
        "SELECT state, last_error FROM model_configs WHERE model_id='mock-batch'")[0]
    assert row["state"] == "error"
    assert "infer INTERNAL" in (row["last_error"] or "")


def test_worker_env_offline_default(monkeypatch):
    monkeypatch.delenv("CW_OFFLINE", raising=False)
    env = worker_env()
    assert env["HF_HUB_OFFLINE"] == "1"
    assert env["TRANSFORMERS_OFFLINE"] == "1"
    assert env["HF_HUB_DISABLE_XET"] == "1"


def test_worker_env_offline_can_be_disabled(monkeypatch):
    monkeypatch.setenv("CW_OFFLINE", "0")
    env = worker_env()
    assert "HF_HUB_OFFLINE" not in env
    assert "TRANSFORMERS_OFFLINE" not in env


def test_worker_env_adds_conda_cuda_libs(tmp_path, monkeypatch):
    """conda env 内 nvidia pip 包的 lib 目录应进入 LD_LIBRARY_PATH。"""
    monkeypatch.delenv("CW_OFFLINE", raising=False)
    monkeypatch.setenv("LD_LIBRARY_PATH", "/usr/local/cuda/lib64")
    prefix = tmp_path / "envs" / "vision_models"
    cublas = prefix / "lib" / "python3.10" / "site-packages" / "nvidia" / "cublas" / "lib"
    cudnn = prefix / "lib" / "python3.10" / "site-packages" / "nvidia" / "cudnn" / "lib"
    cublas.mkdir(parents=True)
    cudnn.mkdir(parents=True)
    python = prefix / "bin" / "python"
    python.parent.mkdir(parents=True)
    python.touch()
    env = worker_env(str(python))
    assert str(prefix / "lib") in env["LD_LIBRARY_PATH"]
    assert str(cublas) in env["LD_LIBRARY_PATH"]
    assert str(cudnn) in env["LD_LIBRARY_PATH"]
    assert env["LD_LIBRARY_PATH"].endswith("/usr/local/cuda/lib64")


def test_worker_error_detail_reaches_server_log(caplog):
    """协议 error 的 message/detail 必须出现在服务端日志，而不是只留 0.3s failed。"""
    c = WorkerClient("m", "python", [], load_timeout_s=1, infer_timeout_s=1)
    caplog.set_level(logging.DEBUG, logger="worker.client")
    env = {"type": P.MSG_ERROR,
           "payload": {"request_id": "r1", "code": P.ERR_INTERNAL,
                       "message": "RuntimeError: sess.run failed",
                       "detail": "Traceback (most recent call last):\n  File x.py"}}
    import asyncio

    asyncio.run(c._dispatch(env))
    assert "sess.run failed" in caplog.text
    assert "Traceback" in caplog.text
