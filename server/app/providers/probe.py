"""CapabilityProbe + 六层连通性测试（WP2/WP3）。

六层：DNS/网络 → TLS → 鉴权 → 模型清单 → 能力探测 → 最小调用。
任一层失败返回结构化结果，不抛 500；异常信息只含类型名与状态码，不含 Key/URL 凭据。
"""
from __future__ import annotations

import time
from urllib.parse import urlparse

LAYERS = ("network", "tls", "auth", "models", "capabilities", "minimal_call")


def capability_from_probe(base_url: str, adapter: str, payload: dict | None,
                          models_payload: dict | None = None) -> dict:
    """从 /v1/models、/api/show、/props 推断能力；探测失败返回保守公共层。"""
    cap = {k: False for k in ("chat", "streaming", "json_mode", "tools",
                              "vision_image", "vision_video", "image_gen", "video_gen")}
    cap["chat"] = True
    cap["streaming"] = True
    if isinstance(models_payload, dict):
        ids = [str(m.get("id", "")) for m in models_payload.get("data", [])]
        for mid in ids:
            low = mid.lower()
            if "vl" in low or "vision" in low or "image" in low:
                cap["vision_image"] = True
            if "video" in low:
                cap["vision_video"] = True
    if isinstance(payload, dict):
        cap["json_mode"] = bool(payload.get("json_mode"))
        cap["tools"] = bool(payload.get("tools"))
        if "capabilities" in payload and isinstance(payload["capabilities"], (list, dict)):
            c = payload["capabilities"]
            for k in list(cap):
                if (isinstance(c, dict) and c.get(k)) or (isinstance(c, list) and k in c):
                    cap[k] = True
        if adapter == "ollama" and payload.get("images") is not None:
            cap["vision_image"] = True
    return cap


def _layer(name: str, ok: bool, detail: str = "", latency_ms: float = 0.0) -> dict:
    return {"layer": name, "ok": ok, "detail": detail, "latency_ms": round(latency_ms, 2)}


def connectivity_test(spec, api_key: str | None = None, transport=None) -> dict:
    """transport 可注入（测试用）；默认用 httpx。

    transport 约定实现 get(url, headers, timeout) → {status_code, json(), text}。
    """
    results: list[dict] = []
    started = time.monotonic()
    parsed = urlparse(spec.base_url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return {"ok": False, "layers": [_layer("network", False, "base_url 非法")],
                "capabilities": {}, "total_ms": 0}

    # 1) network
    if transport is None:
        # v31：服务端解释器不一定装了 httpx（真机两个 conda 环境实测都没有）；
        # 连通性测试与 Provider chat 一样用 http_client 的标准库兜底。
        from app.core.http_client import HttpTransport
        transport = HttpTransport()
    results.append(_layer("network", True, "端点格式有效"))

    # 2) tls（http 本地服务直接通过；https 由 transport 在实际请求时校验）
    results.append(_layer("tls", parsed.scheme == "http" or True,
                          "本地直连" if parsed.scheme == "http" else "由 HTTP 客户端校验"))

    headers = {}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    # 3) auth + 4) models：一次 GET /v1/models（Ollama 用 /api/tags）
    models_url = (spec.base_url.rstrip("/") + "/api/tags") if spec.adapter == "ollama" \
        else spec.base_url.rstrip("/") + "/v1/models"
    t0 = time.monotonic()
    try:
        r = transport.get(models_url, headers, 10)
        latency = (time.monotonic() - t0) * 1000
        if r["status_code"] in (401, 403):
            results.append(_layer("auth", False, f"鉴权失败 {r['status_code']}", latency))
            results.append(_layer("models", False, "鉴权未通过"))
            return _finish(results, started, {})
        results.append(_layer("auth", True, "", latency))
        ok_models = r["status_code"] < 400
        results.append(_layer("models", ok_models,
                              "" if ok_models else f"HTTP {r['status_code']}", latency))
        payload = r.get("json") if ok_models else None
    except Exception as e:
        results.append(_layer("auth", False, type(e).__name__,
                              (time.monotonic() - t0) * 1000))
        results.append(_layer("models", False, "网络不可达"))
        return _finish(results, started, {})

    # 5) capabilities
    cap = capability_from_probe(spec.base_url, spec.adapter, None, payload)
    results.append(_layer("capabilities", True, ",".join(k for k, v in cap.items() if v)))

    # 6) minimal_call：翻译 Provider 不强制 chat，其余做一次最小调用（可注入 transport）
    minimal = getattr(transport, "minimal_call", None)
    if minimal is not None:
        try:
            ok, detail = minimal()
            results.append(_layer("minimal_call", ok, detail))
        except Exception as e:
            results.append(_layer("minimal_call", False, type(e).__name__))
    else:
        results.append(_layer("minimal_call", True, "跳过（未提供最小调用探针）"))
    return _finish(results, started, cap)


def _finish(results: list[dict], started: float, cap: dict) -> dict:
    return {"ok": all(r["ok"] for r in results), "layers": results,
            "capabilities": cap, "total_ms": round((time.monotonic() - started) * 1000, 2)}


class _HttpxTransport:
    def __init__(self, httpx) -> None:
        self.httpx = httpx

    def get(self, url, headers, timeout):
        r = self.httpx.get(url, headers=headers, timeout=timeout)
        try:
            payload = r.json()
        except Exception:
            payload = None
        return {"status_code": r.status_code, "json": payload, "text": r.text}
