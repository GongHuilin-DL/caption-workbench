"""服务模型目录刷新（v31）：让「重新检测」真正接管已安装的 Ollama / llama.cpp 模型。

v30 及以前的 /api/services/probe 只探端点与 PATH 安装态，model_capabilities
永远是启动播种的 5 条 KNOWN_MODELS，所以 ② 的 ollama(2) / llama_cpp(2) 与真机
装了几十个模型无关。本模块补齐这条链路：

  /api/tags 或 /v1/models 枚举 → /api/show（POST）或 /props（GET）逐模型探测
  → capabilities_from_probe 按「vision + Projector」判定 → 写 model_capabilities
  → ② 的来源清单/explain 计数与下拉名随真机变化。

只读本机回环端点，不启停进程、不改环境变量、不新增 conda 环境；
transport 可注入，沙盒契约测试不触网。
"""
from __future__ import annotations

import json
from urllib.parse import urlparse

from app.core import http_client
from app.services import model_capability as mc
from app.services.local_services import LocalServiceManager


def catalog_row(db, kind: str, name: str) -> dict:
    rows = db.query("SELECT * FROM model_capabilities WHERE service_kind=? AND model_name=?",
                    (kind, name))
    if not rows:
        return {}
    r = dict(rows[0])
    try:
        meta = json.loads(r.get("params_json") or "{}")
    except Exception:
        meta = {}
    return {"model_name": name, "service_kind": kind,
            "vision_image": bool(r["vision_image"]),
            "vision_verified": bool(meta.get("vision_verified")),
            "projector": meta.get("projector", ""),
            "needs_verification": bool(meta.get("needs_verification")),
            "probe_source": r["probe_source"], "note": r["note"],
            "in_catalog": meta.get("in_catalog", True),
            "listed_only": bool(meta.get("listed_only"))}


def summary(db) -> dict:
    """纯 DB 汇总，供 /api/services 与 /api/services/catalog 静态展示（不触网）。"""
    rows = [dict(r) for r in db.query("SELECT * FROM model_capabilities ORDER BY service_kind,model_name")]
    out = []
    vision, unverified, text, stale = [], [], [], []
    for r in rows:
        d = catalog_row(db, r["service_kind"], r["model_name"])
        out.append(d)
        if not d["in_catalog"]:
            stale.append(f"{d['service_kind']}:{d['model_name']}")
            continue
        if d["vision_image"] and d["vision_verified"]:
            vision.append(d["model_name"])
        elif d["needs_verification"]:
            unverified.append(d["model_name"])
        else:
            text.append(d["model_name"])
    return {"items": out, "total": len(out), "vision_verified": vision,
            "needs_verification": unverified, "text_only": text, "stale": stale,
            "criterion": "Ollama 需 capabilities 含 vision 且 /api/show 检出 Projector；"
                         "llama.cpp 需 /props 的 mmproj / modalities.image，且 /props 是 server 级、"
                         "只证实当前加载的那一个模型，其余 /v1/models 条目标待复核。"
                         "只有 completion/tools/insert 的一律按纯文本 LLM 加载，不按名称猜，也不跨来源借声明。",
            "note": "刷新走 /api/tags + /api/show 或 /v1/models + /props；"
                    "端点不可达时保留已有缓存并给结构化原因；本次未枚举到的行标 stale 且不进 ②"}


def _props_current_model(props: dict | None, names: list[str]) -> str:
    """/props 是 server 级端点：只反映当前 llama-server 实际加载的那一个 GGUF。"""
    if isinstance(props, dict):
        dgs = props.get("default_generation_settings") or {}
        for v in (props.get("model"), props.get("model_path"),
                  dgs.get("model") if isinstance(dgs, dict) else None,
                  props.get("model_alias")):
            if isinstance(v, str) and v:
                for n in names:
                    if n == v or v.endswith(n) or n.endswith(v):
                        return n
    return names[0] if names else ""


def refresh(db, settings, transport=None) -> dict:
    """枚举并逐模型探测；返回结构化汇总，任何单点失败都不中断其它服务。"""
    tr = transport or http_client.HttpTransport()
    mgr = LocalServiceManager(db, settings, transport=tr)
    services = [dict(r) for r in db.query("SELECT * FROM local_services WHERE health='ok'")]
    results, errors = [], []
    probed = 0
    seen: dict[str, set[str]] = {}
    for s in services:
        kind, endpoint = s["kind"], (s["endpoint"] or "").rstrip("/")
        if kind not in ("ollama", "llama_cpp") or not endpoint:
            continue
        try:
            listed = mgr.models(s["id"])
        except Exception as e:
            errors.append({"service_id": s["id"], "reason": type(e).__name__})
            continue
        if not listed.get("ok"):
            errors.append({"service_id": s["id"], "reason": listed.get("reason") or "LIST_FAILED"})
            continue
        names = [m["name"] for m in listed.get("models", []) if m.get("name")]
        seen[kind] = seen.get(kind, set()) | set(names)
        items = []
        # v32：llama.cpp 的 /props 只取一次（server 级），并确定它证实的那个模型
        props_payload, current = None, ""
        if kind == "llama_cpp":
            try:
                pr = tr.get(endpoint + "/props", {}, 5)
                props_payload = pr.get("json") if pr.get("status_code", 500) < 400 else None
            except Exception as e:
                errors.append({"service_id": s["id"], "reason": type(e).__name__})
            current = _props_current_model(props_payload, names)
        for name in names:
            try:
                listed_only = False
                if kind == "ollama":
                    # /api/show 必须是 POST {"name":...}；GET 会 405
                    r = tr.post(endpoint + "/api/show", {"name": name}, {})
                    payload = r.get("json") if r.get("status_code", 500) < 400 else None
                elif name == current:
                    payload = props_payload       # 仅当前加载模型吃 mmproj 证据
                else:
                    payload, listed_only = None, True
                out = mc.probe_model(db, model_name=name, service_kind=kind,
                                     endpoint=endpoint, payload=payload,
                                     simulated=transport is not None,
                                     listed_only=listed_only)
                probed += 1
                items.append({"model_name": name,
                              "vision_image": out["vision_image"],
                              "vision_verified": out["vision_verified"],
                              "needs_verification": out["needs_verification"],
                              "probe_source": out["probe_source"],
                              "listed_only": listed_only})
            except Exception as e:
                errors.append({"service_id": s["id"], "model_name": name,
                               "reason": type(e).__name__})
        try:
            u = urlparse(endpoint)
            red = f"{u.scheme}://{u.hostname or ''}" + (f":{u.port}" if u.port else "")
        except Exception:
            red = ""
        results.append({"service_id": s["id"], "kind": kind,
                        "endpoint_redacted": red,
                        "model_count": len(names), "probed": len(items),
                        "items": items})
    # v32：本次未枚举到的模型软标记 stale（不删行，保住历史 generations / vision_runs）。
    # ② 与隔离实验的能力过滤会跳过 stale，避免「模型已删除却还挂在下拉里」。
    marked = []
    for kind, names in seen.items():
        for r in db.query("SELECT * FROM model_capabilities WHERE service_kind=?", (kind,)):
            if r["model_name"] in names:
                continue
            try:
                meta = json.loads(r.get("params_json") or "{}")
            except Exception:
                meta = {}
            meta["in_catalog"] = False
            note = (r["note"] or "") + "（本次检测未枚举到，可能已删除或端点未响应）"
            db.execute("UPDATE model_capabilities SET params_json=?, note=? "
                       "WHERE service_kind=? AND model_name=?",
                       (json.dumps(meta, ensure_ascii=False), note, kind, r["model_name"]))
            marked.append(f"{kind}:{r['model_name']}")
    # 本次枚举到的行清掉 stale 标记
    for kind, names in seen.items():
        for name in names:
            rows = db.query("SELECT params_json FROM model_capabilities "
                            "WHERE service_kind=? AND model_name=?", (kind, name))
            if not rows:
                continue
            try:
                meta = json.loads(rows[0]["params_json"] or "{}")
            except Exception:
                meta = {}
            if meta.get("in_catalog") is False:
                meta["in_catalog"] = True
                db.execute("UPDATE model_capabilities SET params_json=? "
                           "WHERE service_kind=? AND model_name=?",
                           (json.dumps(meta, ensure_ascii=False), kind, name))
    snap = summary(db)
    return {"ok": not errors, "services": results, "probed": probed,
            "errors": errors, "catalog": snap, "stale": marked,
            "transport": "injected" if transport is not None else "http",
            "note": "能力缓存已刷新；回工作台 ② 点「刷新来源」即可看到新模型"}
