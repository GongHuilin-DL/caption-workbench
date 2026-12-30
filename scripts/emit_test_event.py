import json
import os
import sqlite3
import time
from pathlib import Path

root = Path(__file__).resolve().parents[1]
env = os.environ.get("CW_DATA_DIR")
db = (Path(env) if env else root / "data") / "db" / "app.db"
conn = sqlite3.connect(str(db))
for topic, etype, data in [
    ("system", "hello", {"msg": "D3 SSE 验证事件 1"}),
    ("system", "ping", {"msg": "D3 SSE 验证事件 2"}),
    ("system", "note", {"msg": "事件 3：由脚本直接写入 events 表"}),
]:
    conn.execute(
        "INSERT INTO events(topic, entity_id, type, data_json, created_at) VALUES(?,?,?,?,?)",
        (topic, None, etype, json.dumps(data, ensure_ascii=False), time.time()),
    )
conn.commit()
print("3 test events inserted.")
