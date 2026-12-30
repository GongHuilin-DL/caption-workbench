import sqlite3
import time
from pathlib import Path

# 文件名与 migrations/ 目录错开，避免同名模块/包歧义（F1 修复）
_MIGRATIONS_DIR = Path(__file__).parent / "migrations"


def migrate(conn: sqlite3.Connection) -> list[int]:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS schema_migrations "
        "(version INTEGER PRIMARY KEY, applied_at REAL NOT NULL)"
    )
    conn.commit()
    applied = {r["version"] for r in conn.execute("SELECT version FROM schema_migrations")}
    done: list[int] = []
    for sql_file in sorted(_MIGRATIONS_DIR.glob("*.sql")):
        version = int(sql_file.name.split("_", 1)[0])
        if version in applied:
            continue
        conn.executescript(sql_file.read_text(encoding="utf-8"))
        conn.execute(
            "INSERT OR IGNORE INTO schema_migrations(version, applied_at) VALUES(?, ?)",
            (version, time.time()),
        )
        conn.commit()
        done.append(version)
    return done
