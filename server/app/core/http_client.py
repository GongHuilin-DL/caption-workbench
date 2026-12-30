"""服务端出网 HTTP 客户端（v31）：httpx 可用时优先，否则标准库 urllib 兜底。

背景：v28 修掉 LocalServiceManager 的运行期 httpx 依赖后，Provider 的
chat / translate / 连通性测试仍在函数体里 `import httpx`；服务端解释器
（vision_models / cw-awq 的实测包清单里并无 httpx）缺它时，云端 AI API、
llama-server 与 Ollama 原生调用会直接返回 DEPENDENCY_MISSING。
本模块把出网能力收敛到一处，保证零可选依赖也能跑通。

代理：读取 settings.network.proxy（mode/url/bypass_local）与 Provider 的
proxy_override；本机回环默认绕过代理；socks5 在纯 urllib 下不支持时返回
结构化 PROXY_UNSUPPORTED，不伪装成网络错误。
"""
from __future__ import annotations

import json
import time
from urllib.parse import urlparse

LOCAL_HOSTS = ("127.0.0.1", "localhost", "::1", "0.0.0.0")


def is_local(url: str) -> bool:
    try:
        return (urlparse(url).hostname or "").lower() in LOCAL_HOSTS
    except Exception:
        return False


def _settings():
    try:
        from app.core.container import container
        return container.settings
    except Exception:
        return None


def proxy_config(url: str, override: dict | None = None) -> dict | None:
    """返回 {'mode','url','bypass_local'} 或 None（直连）。"""
    s = _settings()
    cfg = dict((s.get("network.proxy") or {}) if s else {})
    if override:
        cfg = {**cfg, **{k: v for k, v in override.items() if v not in (None, "")}}
    mode = cfg.get("mode") or "off"
    purl = cfg.get("url") or ""
    if mode == "off" or not purl:
        return None
    if cfg.get("bypass_local", True) and is_local(url):
        return None
    return {"mode": mode, "url": purl}


def _urllib_request(method: str, url: str, *, payload=None, headers=None,
                    timeout: float, proxy: dict | None):
    from urllib.error import HTTPError
    from urllib.request import ProxyHandler, Request, build_opener

    handlers = []
    if proxy:
        if proxy["mode"] == "socks5":
            return {"ok": False, "status_code": None, "json": None, "text": "",
                    "error_code": "PROXY_UNSUPPORTED", "latency_ms": 0,
                    "transport": "urllib"}
        handlers.append(ProxyHandler({"http": proxy["url"], "https": proxy["url"]}))
    else:
        # 本机回环绝不走环境代理（WSL 常见 HTTP_PROXY 会让 127.0.0.1 失败）；
        # 出网代理只由 settings.network.proxy / proxy_override 显式控制。
        handlers.append(ProxyHandler({}))
    opener = build_opener(*handlers)
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
    h = {"Content-Type": "application/json", **(headers or {})}
    req = Request(url, data=data, method=method, headers=h)
    started = time.monotonic()
    try:
        with opener.open(req, timeout=timeout) as r:
            raw, status = r.read(), r.status
    except HTTPError as e:
        raw, status = (e.read() or b""), e.code
    except Exception as e:
        return {"ok": False, "status_code": None, "json": None, "text": "",
                "error_code": "NETWORK_ERROR",
                "latency_ms": (time.monotonic() - started) * 1000,
                "transport": "urllib", "detail": type(e).__name__}
    latency = (time.monotonic() - started) * 1000
    text = raw.decode("utf-8", "replace")
    try:
        parsed = json.loads(text) if text else None
    except Exception:
        parsed = None
    return {"ok": status < 400, "status_code": status, "json": parsed,
            "text": text, "error_code": None if status < 400 else "HTTP_ERROR",
            "latency_ms": latency, "transport": "urllib"}


def request_json(method: str, url: str, *, payload=None, headers=None,
                 timeout: float = 60.0, proxy_override: dict | None = None) -> dict:
    """统一出网；返回值只含状态码与解析后的 JSON，不含凭据信息。"""
    proxy = proxy_config(url, proxy_override)
    try:
        import httpx  # noqa: F401  — 可选，缺失时走 urllib
    except ImportError:
        return _urllib_request(method, url, payload=payload, headers=headers,
                               timeout=timeout, proxy=proxy)
    except Exception:
        return _urllib_request(method, url, payload=payload, headers=headers,
                               timeout=timeout, proxy=proxy)
    started = time.monotonic()
    kwargs: dict = {"headers": headers or {}, "timeout": timeout}
    if payload is not None:
        kwargs["json"] = payload
    if proxy:
        if proxy["mode"] == "socks5":
            try:
                import socksio  # noqa: F401
            except ImportError:
                return _urllib_request("GET", url, headers=headers,
                                       timeout=timeout, proxy={"mode": "socks5", "url": ""})
        kwargs["proxy"] = proxy["url"]
    try:
        r = httpx.request(method, url, **kwargs)
        latency = (time.monotonic() - started) * 1000
        try:
            parsed = r.json()
        except Exception:
            parsed = None
        return {"ok": r.status_code < 400, "status_code": r.status_code,
                "json": parsed, "text": r.text,
                "error_code": None if r.status_code < 400 else "HTTP_ERROR",
                "latency_ms": latency, "transport": "httpx"}
    except Exception:
        # httpx 装了但不可用（代理/版本问题）时退回标准库再试一次
        return _urllib_request(method, url, payload=payload, headers=headers,
                               timeout=timeout, proxy=proxy)


def get_json(url: str, *, headers=None, timeout: float = 10.0,
             proxy_override: dict | None = None) -> dict:
    return request_json("GET", url, headers=headers, timeout=timeout,
                        proxy_override=proxy_override)


def post_json(url: str, payload: dict, *, headers=None, timeout: float = 60.0,
              proxy_override: dict | None = None) -> dict:
    return request_json("POST", url, payload=payload, headers=headers,
                        timeout=timeout, proxy_override=proxy_override)


class HttpTransport:
    """给 LocalServiceManager / service_catalog 用的可注入 transport 适配层。"""

    def get(self, url, headers=None, timeout=3):
        r = get_json(url, headers=headers, timeout=timeout)
        return {"status_code": r.get("status_code") or 500, "json": r.get("json"),
                "text": r.get("text", "")}

    def post(self, url, body, headers=None, timeout=10):
        r = post_json(url, body, headers=headers, timeout=timeout)
        return {"status_code": r.get("status_code") or 500, "json": r.get("json"),
                "text": r.get("text", "")}
