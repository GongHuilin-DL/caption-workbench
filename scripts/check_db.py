import os
import sqlite3
from pathlib import Path

root = Path(__file__).resolve().parents[1]
env = os.environ.get("CW_DATA_DIR")
db = (Path(env) if env else root / "data") / "db" / "app.db"
conn = sqlite3.connect(db)
tables = sorted(r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'"))
print(tables)
assert "tasks" in tables and "events" in tables, "migration 未生效"
print("OK: tables created.")
