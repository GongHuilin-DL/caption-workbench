"""从 data/db/app.db 生成性能基线汇总 → docs/baseline-report.generated.md"""
import json
import os
import sqlite3
import statistics
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_env = os.environ.get("CW_DATA_DIR")
DB = (Path(_env) if _env else ROOT / "data") / "db" / "app.db"
OUT = ROOT / "docs" / "baseline-report.generated.md"


def main() -> None:
    if not DB.exists():
        print("未找到数据库，请先运行服务并完成推理任务。")
        return
    conn = sqlite3.connect(str(DB))
    conn.row_factory = sqlite3.Row
    lines = ["# P0 性能基线（自动生成）",
             f"生成时间：{time.strftime('%Y-%m-%d %H:%M:%S')}", "",
             "> 口径提示：tasks.duration_ms 为任务墙钟耗时（含加载与调度等待），"
             "回填 §5.1 热态目标时请结合 model_load_info 事件剔除加载时间。", "",
             "| 模型 | 任务数 | 耗时中位(s) | 耗时均值(s) | 耗时最大(s) | 显存峰值(MB) |",
             "|---|---|---|---|---|---|"]
    rows = conn.execute(
        "SELECT model_id, duration_ms, vram_peak_mb FROM tasks "
        "WHERE finished_at IS NOT NULL AND duration_ms IS NOT NULL")
    groups: dict[str, list] = {}
    for r in rows:
        groups.setdefault(r["model_id"], []).append(r)
    for mid, rs in sorted(groups.items()):
        ds = [r["duration_ms"] / 1000 for r in rs]
        vrams = [r["vram_peak_mb"] for r in rs if r["vram_peak_mb"]]
        lines.append(
            f"| {mid} | {len(ds)} | {statistics.median(ds):.2f} | "
            f"{statistics.mean(ds):.2f} | {max(ds):.2f} | "
            f"{max(vrams) if vrams else '-'} |")
    lines += ["", "## 模型加载耗时（model_load_info 事件）", "",
              "| 模型 | 次数 | load_seconds 中位(s) |", "|---|---|---|"]
    loads: dict[str, list] = {}
    for r in conn.execute("SELECT entity_id, data_json FROM events WHERE type='model_load_info'"):
        try:
            s = (json.loads(r["data_json"] or "{}") or {}).get("load_seconds")
            if s:
                loads.setdefault(r["entity_id"], []).append(float(s))
        except Exception:
            pass
    for mid, ls in sorted(loads.items()):
        lines.append(f"| {mid} | {len(ls)} | {statistics.median(ls):.2f} |")
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text("\n".join(lines), encoding="utf-8")
    print(f"已生成 {OUT}")


if __name__ == "__main__":
    main()
