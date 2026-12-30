"""把「本机安装态」同步成 /services 上卡片的本地服务行（v27）。

问题根因：上卡片读 `local_services` 表，而该表只由
LocalServiceManager.detect() 按 HTTP 候选端点写入；服务装了但没按端点跑起来时，
下卡片能显示 installed、上卡片却始终 `n-empty`。

修法：重新检测时先看当前运行环境 PATH 里的安装态，只要检测到二进制，
就 upsert 一条 local_services 记录（health=running/installed），
HTTP 端点探测成功再把 health 升到 ok。
"""
from __future__ import annotations

import json
import time

from app.services import runtime_context


def sync_from_installs(db, installs: dict) -> dict:
    ctx = runtime_context.runtime()
    synced: list[dict] = []
    for i in (installs or {}).get("items") or []:
        kind = i.get("kind")
        binary = i.get("binary_path")
        if kind not in ("ollama", "llama_cpp") or not binary:
            continue
        sid = f"local-{kind}"
        endpoint = (i.get("endpoint") or "").rstrip("/")
        running = bool(i.get("running"))
        health = "ok" if running else "installed"
        note = (f"当前运行环境 {i.get('runtime') or ctx['label']}；"
                f"二进制 {binary}；"
                + ("端口在监听，可直接调用" if running else "已安装未运行，可在下方受控启动"))
        probe_url = endpoint + ("/api/version" if kind == "ollama" else "/health")
        now = time.time()
        db.execute(
            "INSERT INTO local_services(id,kind,endpoint,probe_url,version,"
            "capabilities_json,manage_mode,detected_at,last_probe_at,health,note) "
            "VALUES(?,?,?,?,?,?,'manual',?,?,?,?) "
            "ON CONFLICT(id) DO UPDATE SET endpoint=excluded.endpoint, "
            "probe_url=excluded.probe_url, version=excluded.version, "
            "last_probe_at=excluded.last_probe_at, "
            "health=CASE WHEN local_services.health='ok' AND excluded.health='installed' "
            "           THEN 'ok' ELSE excluded.health END, note=excluded.note",
            (sid, kind, endpoint, probe_url, i.get("version") or "",
             json.dumps({"probes": ["/api/version", "/api/tags", "/api/ps"]
                         if kind == "ollama" else ["/health", "/props", "/v1/models"]},
                        ensure_ascii=False),
             now, now, health, note))
        synced.append({"id": sid, "kind": kind, "endpoint": endpoint,
                       "health": health, "binary_path": binary})
    return {"synced": synced, "count": len(synced), "runtime": ctx}
