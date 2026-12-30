"""v11 回归：非整除批次 / 静态 batch 图填充 / 工作台队列选择。

用户反馈（v9 实测，v10 同源）：
  1. batch_size>1 且 n % batch_size != 0 时，最后余数批"没执行"，怀疑推理按
     静态 batch_size 进行；建议改动态批，或样本填充凑齐。
  2. 队列页创建多个队列后，工作台提交仍固定用第一个队列，无法选择。
"""
import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MODELS = ROOT / "models"
sys.path.insert(0, str(MODELS))

from app.core.container import container  # noqa: E402


async def wait_until(pred, timeout_s: float = 25.0, interval: float = 0.1) -> bool:
    import asyncio

    loop = asyncio.get_event_loop()
    deadline = loop.time() + timeout_s
    while loop.time() < deadline:
        if pred():
            return True
        await asyncio.sleep(interval)
    return False


def task_row(t):
    return container.db.query("SELECT * FROM tasks WHERE id=?", (t,))[0]


def item_rows(t):
    return container.db.query("SELECT * FROM items WHERE task_id=? ORDER BY idx", (t,))


def events(topic: str, typ: str):
    return container.db.query(
        "SELECT data_json FROM events WHERE topic=? AND type=? ORDER BY id",
        (topic, typ))


async def boot():
    container.init()
    wm = container.worker_manager
    wm.seed_mock_models()
    container.scheduler.start()
    wm.start_watchdog()
    return wm


# ---------------------------------------------------------------------------
# 1. 调度主链路本来就是动态批：非整除必须全部执行
# ---------------------------------------------------------------------------

async def test_remainder_batch_runs_all_items(make_queue, make_task):
    await boot()
    q = make_queue("q")
    t = make_task(q, "mock-batch", count=5, batch_size=2)
    assert await wait_until(lambda: task_row(t)["status"] == "completed")
    assert [r["status"] for r in item_rows(t)] == ["succeeded"] * 5
    pvs = container.db.query(
        "SELECT item_id FROM prompt_versions WHERE item_id IN "
        "(SELECT id FROM items WHERE task_id=?)", (t,))
    assert len(pvs) == 5, "每个条目都要有结果，余数批不能漏"
    running = [json.loads(r["data_json"]) for r in events("item", "items_running")]
    assert [r["batch_size"] for r in running] == [2, 2, 1]
    assert [r["count"] for r in running] == [2, 2, 1]
    assert all(r["configured_batch_size"] == 2 for r in running)
    done = [json.loads(r["data_json"]) for r in events("item", "items_succeeded")]
    assert [r["count"] for r in done] == [2, 2, 1]


async def test_remainder_batch_various_sizes(make_queue, make_task):
    """多组 (n, batch_size) 覆盖，确认没有"按静态 batch 截断"的路径。"""
    await boot()
    q = make_queue("q")
    cases = [(7, 3), (9, 4), (3, 8), (1, 4)]
    ids = [make_task(q, "mock-batch", count=n, batch_size=b) for n, b in cases]
    assert await wait_until(
        lambda: all(task_row(t)["status"] == "completed" for t in ids), timeout_s=30)
    for t, (n, _) in zip(ids, cases):
        assert len(item_rows(t)) == n
        assert all(r["status"] == "succeeded" for r in item_rows(t))
        assert len(container.db.query(
            "SELECT id FROM prompt_versions WHERE item_id IN "
            "(SELECT id FROM items WHERE task_id=?)", (t,))) == n


# ---------------------------------------------------------------------------
# 2. 静态 batch 图：余数批用填充样本补齐，填充位结果丢弃
# ---------------------------------------------------------------------------

async def test_static_batch_contract_pads_remainder(make_queue, make_task, monkeypatch):
    wm = await boot()
    original = wm.ensure_loaded

    async def with_contract(model_id):
        mw = await original(model_id)
        mw.batch_contract = {"static_batch": True, "static_batch_size": 2}
        return mw

    monkeypatch.setattr(wm, "ensure_loaded", with_contract)
    q = make_queue("q")
    t = make_task(q, "mock-batch", count=5, batch_size=2)
    assert await wait_until(lambda: task_row(t)["status"] == "completed")

    assert all(r["status"] == "succeeded" for r in item_rows(t))
    padded = [json.loads(r["data_json"]) for r in events("item", "batch_padded")]
    assert len(padded) == 1
    assert padded[0] == {"effective": 1, "padded": 1, "target": 2}
    # 填充位的结果绝不能落到条目上：每个条目恰好 1 个版本
    rows = container.db.query(
        "SELECT item_id, COUNT(*) AS c FROM prompt_versions WHERE item_id IN "
        "(SELECT id FROM items WHERE task_id=?) GROUP BY item_id", (t,))
    assert len(rows) == 5 and all(r["c"] == 1 for r in rows)
    # 事件计数仍按真实条目
    assert [json.loads(r["data_json"])["count"]
            for r in events("item", "items_succeeded")] == [2, 2, 1]


async def test_dynamic_batch_contract_never_pads(make_queue, make_task, monkeypatch):
    wm = await boot()
    original = wm.ensure_loaded

    async def dynamic_contract(model_id):
        mw = await original(model_id)
        mw.batch_contract = {"static_batch": False, "static_batch_size": None}
        return mw

    monkeypatch.setattr(wm, "ensure_loaded", dynamic_contract)
    q = make_queue("q")
    t = make_task(q, "mock-batch", count=5, batch_size=2)
    assert await wait_until(lambda: task_row(t)["status"] == "completed")
    assert not events("item", "batch_padded")
    assert all(r["status"] == "succeeded" for r in item_rows(t))


async def test_oom_downgrade_uses_effective_batch(make_queue, make_task):
    """余数批发生 OOM 时按实际批减半，不按配置值。"""
    await boot()
    q = make_queue("q")
    t = make_task(q, "mock-oom", count=3, batch_size=4)
    assert await wait_until(lambda: task_row(t)["status"] == "completed", timeout_s=30)
    assert all(r["status"] == "succeeded" for r in item_rows(t))
    downs = [json.loads(r["data_json"]) for r in events("task", "oom_downgrade")]
    assert downs and downs[0]["from"] == 3 and downs[0]["to"] == 1
    assert json.loads(task_row(t)["effective_params_json"])["batch_size"] == 1


def test_wd14_static_batch_of_shape():
    path = MODELS / "wd14-vit-tagger-v3" / "worker.py"
    spec = importlib.util.spec_from_file_location("v11_wd14", path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    assert mod.static_batch_of_shape(["batch", 448, 448, 3]) is None
    assert mod.static_batch_of_shape([8, 448, 448, 3]) == 8
    assert mod.static_batch_of_shape([1, 3, 448, 448]) == 1
    assert mod.static_batch_of_shape([]) is None


def test_wd14_worker_pads_to_static_size():
    """worker 侧兜底：即使调度器没填，静态图也不会收到非固定尺寸 blobs。"""
    path = MODELS / "wd14-vit-tagger-v3" / "worker.py"
    spec = importlib.util.spec_from_file_location("v11_wd14b", path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    src = path.read_text()
    assert "static_batch_of_shape" in src
    assert "inputs += [dict(inputs[-1])]" in src


# ---------------------------------------------------------------------------
# 3. 工作台队列选择（前端源码契约）
# ---------------------------------------------------------------------------

def test_workbench_has_queue_selector():
    src = (ROOT / "web" / "src" / "views" / "WorkbenchView.vue").read_text()
    assert "selectedQueue" in src and "queueOptions" in src
    assert "refreshQueues" in src and "createQueue" in src
    # 不能再用"固定取第一个队列"
    assert "if (qs.length) return qs[0].id" not in src
    assert "queue_id: qid" in src
    # 选中的队列必须参与提交资格判定
    assert "!!selectedQueue.value" in src
    assert "④ 选择队列" in src


def test_workbench_api_still_uses_explicit_queue_id():
    src = (ROOT / "web" / "src" / "api" / "client.ts").read_text()
    assert "createTask: (body" in src
    assert "queue_id: string" in src
    assert "listQueues: ()" in src
