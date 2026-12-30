"""LocalServiceManager（WP18）：检测 / 接管 Win11 侧 Ollama 与 llama.cpp。

硬边界：WSL 内无法管理 Windows 进程 —— 不启停 exe、不读 stdout、不代改
Win 侧环境变量；llama.cpp 启动参数只读展示 + 命令模板，标注「需 Win 侧重启生效」。
"""
from __future__ import annotations

import json
import time
import uuid

OLLAMA_PROBES = ("/api/version", "/api/tags", "/api/ps")
LLAMA_PROBES = ("/health", "/props", "/v1/models")


def candidates(settings, kind: str) -> list[str]:
    cfg = settings.get("services.candidate_endpoints") or {}
    return list(cfg.get(kind, []) or [])


class LocalServiceManager:
    def __init__(self, db, settings, transport=None) -> None:
        self.db = db
        self.settings = settings
        self.transport = transport

    def _get(self, url: str):
        if self.transport is not None:
            return self.transport.get(url, {}, 3)
        # v28：服务端解释器不一定装了 httpx（真机报过 ModuleNotFoundError，
        # 被吞成 "服务不存在/404"）。本机回环探测用标准库即可，零可选依赖。
        from urllib.request import urlopen
        with urlopen(url, timeout=3) as r:
            raw = r.read()
            status = r.status
        try:
            import json
            payload = json.loads(raw)
        except Exception:
            payload = None
        return {"status_code": status, "json": payload}

    def detect(self) -> dict:
        """按可配置候选地址探测，不扫描内网。失败标 degraded，不抛异常。"""
        out = {"detected": [], "degraded": []}
        for kind, probes in (("ollama", OLLAMA_PROBES), ("llama_cpp", LLAMA_PROBES)):
            found = False
            for base in candidates(self.settings, kind):
                base = base.rstrip("/")
                probe_url = base + probes[0]
                try:
                    r = self._get(probe_url)
                    if r["status_code"] >= 400:
                        continue
                    payload = r.get("json") or {}
                    version = ""
                    if isinstance(payload, dict):
                        version = str(payload.get("version") or payload.get("build_info") or "")
                    sid = f"local-{kind}"
                    now = time.time()
                    self.db.execute(
                        "INSERT INTO local_services(id,kind,endpoint,probe_url,version,"
                        "capabilities_json,manage_mode,detected_at,last_probe_at,health,note) "
                        "VALUES(?,?,?,?,?,?,'manual',?,?,'ok',?) "
                        "ON CONFLICT(id) DO UPDATE SET endpoint=excluded.endpoint, "
                        "probe_url=excluded.probe_url, version=excluded.version, "
                        "last_probe_at=excluded.last_probe_at, health='ok'",
                        (sid, kind, base, probe_url, version,
                         json.dumps({"probes": list(probes)}, ensure_ascii=False),
                         now, now, "WSL 内通过 HTTP 探测，无法管理 Windows 进程"),
                    )
                    out["detected"].append({"id": sid, "kind": kind, "endpoint": base,
                                           "version": version})
                    found = True
                    break
                except Exception as e:
                    out["degraded"].append({"kind": kind, "endpoint": base,
                                            "reason": type(e).__name__})
            if not found:
                out["degraded"].append({"kind": kind, "reason": "未探测到服务（标 degraded）"})
        return out

    def list(self) -> list[dict]:
        rows = self.db.query("SELECT * FROM local_services ORDER BY kind")
        return [dict(r) for r in rows]

    def set_mode(self, service_id: str, mode: str) -> dict:
        if mode not in ("manual", "managed"):
            return {"ok": False, "reason": "mode 必须是 manual 或 managed"}
        cur = self.db.execute("UPDATE local_services SET manage_mode=? WHERE id=?",
                              (mode, service_id))
        return {"ok": cur.rowcount > 0, "id": service_id, "manage_mode": mode}

    def models(self, service_id: str) -> dict:
        row = self.db.query("SELECT * FROM local_services WHERE id=?", (service_id,))
        if not row:
            return {"ok": False, "reason": "服务不存在"}
        s = dict(row[0])
        if s["kind"] == "ollama":
            url = s["endpoint"].rstrip("/") + "/api/tags"
        else:
            url = s["endpoint"].rstrip("/") + "/v1/models"
        try:
            r = self._get(url)
            payload = r.get("json") or {}
        except Exception as e:
            return {"ok": False, "reason": type(e).__name__}
        models = payload.get("models") or payload.get("data") or []
        out = []
        for m in models:
            name = m.get("name") or m.get("id") or ""
            out.append({"name": name, "size": m.get("size"), "digest": m.get("digest"),
                        "capabilities": _cached_capabilities(self.db, s["kind"], name)})
        return {"ok": True, "service": service_id, "kind": s["kind"],
                "manage_mode": s["manage_mode"], "models": out,
                "read_only_startup": s["kind"] == "llama_cpp"}

    def manage(self, service_id: str, action: str, body: dict) -> dict:
        """managed 模式才允许通过 HTTP 管理模型；不做任何进程级操作。"""
        rows = self.db.query("SELECT * FROM local_services WHERE id=?", (service_id,))
        if not rows:
            return {"ok": False, "reason": "服务不存在"}
        s = dict(rows[0])
        if s["manage_mode"] != "managed":
            return {"ok": False, "reason": "manual 模式只读；请先在 /services 切换为系统接管"}
        if s["kind"] != "ollama":
            return {"ok": False, "reason": "llama.cpp 启动层只读，请在 Win 侧维护并重启服务"}
        endpoint_map = {"pull": "/api/pull", "create": "/api/create",
                        "copy": "/api/copy", "delete": "/api/delete"}
        if action not in endpoint_map:
            return {"ok": False, "reason": "不支持的操作"}
        try:
            import json
            from urllib.request import Request, urlopen
            url = s["endpoint"].rstrip("/") + endpoint_map[action]
            method = "DELETE" if action == "delete" else "POST"
            data = json.dumps({**body, "stream": False} if action != "delete" else body,
                              ensure_ascii=False).encode("utf-8")
            req = Request(url, data=data, method=method,
                          headers={"Content-Type": "application/json"})
            with urlopen(req, timeout=60) as r:
                status = r.status
            return {"ok": status < 400, "status_code": status,
                    "action": action, "id": uuid.uuid4().hex}
        except Exception as e:
            from urllib.error import HTTPError
            status = e.code if isinstance(e, HTTPError) else None
            return {"ok": False, "reason": type(e).__name__,
                    "status_code": status, "action": action,
                    "hint": "本机服务未响应；请确认服务已启动且端点可访问"}


def _cached_capabilities(db, kind: str, name: str) -> dict:
    """v31：/services 模型列表以 /api/show、/props 的能力缓存为准，不按名称猜。

    未探测过的模型只给「需复核」提示（保留旧名称推断作 hint，但标 unverified）。
    """
    rows = db.query("SELECT * FROM model_capabilities WHERE service_kind=? AND model_name=?",
                    (kind, name))
    if rows:
        r = dict(rows[0])
        try:
            meta = json.loads(r.get("params_json") or "{}")
        except Exception:
            meta = {}
        return {"chat": True,
                "vision_image": bool(r["vision_image"]),
                "pure_text": bool(r["pure_text"]),
                "multi_image": bool(r["multi_image"]),
                "vision_video": bool(r["vision_video"]),
                "vision_verified": bool(meta.get("vision_verified")),
                "needs_verification": bool(meta.get("needs_verification")),
                "projector": meta.get("projector", ""),
                "probe_source": r["probe_source"], "unverified": False}
    return {**_guess_capabilities(name), "vision_verified": False,
            "needs_verification": True, "probe_source": "name_hint",
            "unverified": True, "projector": ""}


def _guess_capabilities(name: str) -> dict:
    low = (name or "").lower()
    visual = any(k in low for k in ("vl", "vision", "llava", "minicpm-v"))
    return {"chat": True, "vision_image": visual, "vision_video": False,
            "pure_text": not visual}
