import time
import uuid

from app.core.container import container
from app.services.recovery import recover_after_restart


def test_recovery_interrupts_running_keeps_pending():
    container.init()
    db = container.db
    now = time.time()
    # F82 修复：tasks.queue_id 有外键，先建队列行
    db.execute("INSERT INTO queues(id, name, state, created_at, updated_at) "
               "VALUES('q1','q1','active',?,?)", (now, now))
    t1 = uuid.uuid4().hex
    db.execute(
        "INSERT INTO tasks(id, queue_id, model_id, kind, status, "
        "effective_params_json, created_at, updated_at) "
        "VALUES(?,?,?,?, 'running', '{}', ?, ?)", (t1, "q1", "mock-fast", "image", now, now))
    i1a, i1b = uuid.uuid4().hex, uuid.uuid4().hex
    db.execute("INSERT INTO items(id, task_id, idx, kind, status, created_at, updated_at) "
               "VALUES(?,?,0,'image','running',?,?)", (i1a, t1, now, now))
    db.execute("INSERT INTO items(id, task_id, idx, kind, status, created_at, updated_at) "
               "VALUES(?,?,1,'image','pending',?,?)", (i1b, t1, now, now))
    t2 = uuid.uuid4().hex
    db.execute(
        "INSERT INTO tasks(id, queue_id, model_id, kind, status, "
        "effective_params_json, created_at, updated_at) "
        "VALUES(?,?,?,?, 'pending', '{}', ?, ?)", (t2, "q1", "mock-fast", "image", now, now))
    db.execute("INSERT INTO model_configs(model_id, manifest_version, state, updated_at) "
               "VALUES('x', 'v', 'loaded', ?)", (now,))

    res = recover_after_restart(db)
    assert res["interrupted_tasks"] == 1

    t1row = db.query("SELECT * FROM tasks WHERE id=?", (t1,))[0]
    assert t1row["status"] == "failed" and t1row["error_code"] == "INTERRUPTED"
    ia = db.query("SELECT status, error_code FROM items WHERE id=?", (i1a,))[0]
    assert ia["status"] == "failed" and ia["error_code"] == "INTERRUPTED"
    assert db.query("SELECT status FROM items WHERE id=?", (i1b,))[0]["status"] == "pending"
    assert db.query("SELECT status FROM tasks WHERE id=?", (t2,))[0]["status"] == "pending"
    assert db.query("SELECT state FROM model_configs WHERE model_id='x'")[0]["state"] == "unloaded"
