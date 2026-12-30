"""异步生成 Adapter（I4 / WP12）：万相/即梦 AsyncTaskAdapter + ComfyUIAdapter。

硬约束：
- 万相系提交带 `X-DashScope-Async: enable`；
- 轮询不重复提交（同 remote_task_id 复用），间隔 15s；
- task_id / 结果链接 24h 有效，写进 generations；
- URL 脱敏：事件/异常/快照里不出现带凭据的完整 URL，只留 host+path 摘要。
"""
from __future__ import annotations

import time
from urllib.parse import urlparse

from app.providers.adapters.base import ProviderAdapter
from app.providers.capabilities import ProviderResult

RESULT_TTL_S = 24 * 3600
POLL_INTERVAL_S = 15
ASYNC_HEADER = {"X-DashScope-Async": "enable"}


def redact_url(url: str | None) -> str:
    """URL 脱敏：只保留 scheme://host/path，去掉 query / userinfo / fragment。"""
    if not url:
        return ""
    try:
        p = urlparse(url)
        host = p.netloc.split("@")[-1]
        return f"{p.scheme}://{host}{p.path}" if p.scheme else f"{host}{p.path}"
    except Exception:
        return ""


def expires_at(now: float | None = None, ttl: float = RESULT_TTL_S) -> float:
    return (now if now is not None else time.time()) + ttl


class AsyncTaskAdapter(ProviderAdapter):
    """万相 / 即梦类「提交→轮询→结果 URL」协议。

    chat() 不承载生成（避免把异步任务误当同步推理），只通过 submit/poll 暴露。
    transport 可注入，沙盒契约回归不触网。
    """
    name = "async_task"

    def __init__(self, spec, transport=None) -> None:
        super().__init__(spec)
        self.transport = transport

    def _post(self, url: str, body: dict, headers: dict):
        if self.transport is not None:
            return self.transport.post(url, body, headers)
        import httpx
        r = httpx.post(url, json=body, headers=headers, timeout=60)
        return {"status_code": r.status_code, "json": r.json()
                if r.headers.get("content-type", "").startswith("application/json") else None}

    def _get(self, url: str, headers: dict):
        if self.transport is not None:
            return self.transport.get(url, headers, 60)
        import httpx
        r = httpx.get(url, headers=headers, timeout=60)
        return {"status_code": r.status_code, "json": r.json()
                if r.headers.get("content-type", "").startswith("application/json") else None}

    def build_submit_request(self, prompt: str, params: dict) -> tuple[str, dict, dict]:
        base = self.spec.base_url.rstrip("/")
        url = base if base.endswith(("/services/aigc", "/api/v3")) else base + "/services/aigc"
        body = {"model": self.spec.model_id,
                "input": {"prompt": prompt},
                "parameters": dict(params or {})}
        headers = {"Content-Type": "application/json", **ASYNC_HEADER}
        return url, body, headers

    def submit(self, prompt: str, params: dict | None = None,
               api_key: str | None = None) -> ProviderResult:
        url, body, headers = self.build_submit_request(prompt, params or {})
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        try:
            r = self._post(url, body, headers)
        except Exception as e:
            return ProviderResult(False, {}, "NETWORK_ERROR", type(e).__name__)
        if r.get("status_code", 500) >= 400:
            return ProviderResult(False, {"status_code": r["status_code"]},
                                  "HTTP_ERROR", f"上游返回 {r['status_code']}")
        payload = r.get("json") or {}
        task_id = ""
        if isinstance(payload, dict):
            task_id = str((payload.get("output") or {}).get("task_id")
                          or payload.get("task_id") or "")
        if not task_id:
            return ProviderResult(False, {}, "NO_TASK_ID", "提交响应里没有 task_id")
        return ProviderResult(True, {"task_id": task_id,
                                     "submitted_at": time.time(),
                                     "expires_at": expires_at(),
                                     "async_header": ASYNC_HEADER,
                                     "endpoint_hint": redact_url(url)})

    def poll(self, task_id: str, api_key: str | None = None) -> ProviderResult:
        base = self.spec.base_url.rstrip("/")
        url = f"{base}/tasks/{task_id}"
        headers = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        try:
            r = self._get(url, headers)
        except Exception as e:
            return ProviderResult(False, {}, "NETWORK_ERROR", type(e).__name__)
        if r.get("status_code", 500) >= 400:
            return ProviderResult(False, {}, "HTTP_ERROR", f"上游返回 {r['status_code']}")
        payload = r.get("json") or {}
        out = (payload.get("output") or {}) if isinstance(payload, dict) else {}
        status = str(out.get("task_status") or out.get("status") or "UNKNOWN")
        results = out.get("results") or out.get("output") or []
        urls = []
        if isinstance(results, list):
            for item in results:
                if isinstance(item, dict) and item.get("url"):
                    urls.append(str(item["url"]))
        return ProviderResult(True, {"task_status": status, "urls": urls,
                                     "raw_urls_redacted": [redact_url(u) for u in urls],
                                     "expires_at": expires_at()})

    def chat(self, messages, params, api_key=None):
        return ProviderResult(False, {}, "UNSUPPORTED",
                              "异步生成 Provider 请用 submit/poll，不走同步 chat")

    def translate(self, text, target_lang, api_key=None):
        return ProviderResult(False, {}, "UNSUPPORTED",
                              "异步生成 Provider 不提供翻译")


class ComfyUIAdapter(ProviderAdapter):
    """ComfyUI：POST /prompt 提交工作流，GET /history/{prompt_id} 轮询。"""
    name = "comfyui"

    def __init__(self, spec, transport=None) -> None:
        super().__init__(spec)
        self.transport = transport

    def _post(self, url, body):
        if self.transport is not None:
            return self.transport.post(url, body, {"Content-Type": "application/json"})
        import httpx
        r = httpx.post(url, json=body, timeout=60)
        return {"status_code": r.status_code, "json": r.json()}

    def _get(self, url):
        if self.transport is not None:
            return self.transport.get(url, {}, 60)
        import httpx
        r = httpx.get(url, timeout=60)
        return {"status_code": r.status_code, "json": r.json()}

    def submit(self, workflow: dict, client_id: str = "caption-workbench",
               api_key: str | None = None) -> ProviderResult:
        url = self.spec.base_url.rstrip("/") + "/prompt"
        try:
            r = self._post(url, {"prompt": workflow, "client_id": client_id})
        except Exception as e:
            return ProviderResult(False, {}, "NETWORK_ERROR", type(e).__name__)
        if r.get("status_code", 500) >= 400:
            return ProviderResult(False, {}, "HTTP_ERROR", f"上游返回 {r['status_code']}")
        payload = r.get("json") or {}
        pid = str(payload.get("prompt_id") or "") if isinstance(payload, dict) else ""
        if not pid:
            return ProviderResult(False, {}, "NO_TASK_ID", "提交响应里没有 prompt_id")
        return ProviderResult(True, {"task_id": pid, "submitted_at": time.time(),
                                     "expires_at": expires_at(),
                                     "endpoint_hint": redact_url(url)})

    def poll(self, task_id: str, api_key: str | None = None) -> ProviderResult:
        url = self.spec.base_url.rstrip("/") + f"/history/{task_id}"
        try:
            r = self._get(url)
        except Exception as e:
            return ProviderResult(False, {}, "NETWORK_ERROR", type(e).__name__)
        if r.get("status_code", 500) >= 400:
            return ProviderResult(False, {}, "HTTP_ERROR", f"上游返回 {r['status_code']}")
        payload = r.get("json") or {}
        entry = payload.get(task_id) if isinstance(payload, dict) else None
        status = "SUCCEEDED" if isinstance(entry, dict) and entry.get("outputs") else "RUNNING"
        urls = []
        if isinstance(entry, dict):
            for out in (entry.get("outputs") or {}).values():
                for key in ("images", "gifs", "videos"):
                    for item in (out.get(key) or []):
                        if isinstance(item, dict) and item.get("filename"):
                            urls.append(self.spec.base_url.rstrip("/") +
                                        "/view?filename=" + str(item["filename"]))
        return ProviderResult(True, {"task_status": status, "urls": urls,
                                     "raw_urls_redacted": [redact_url(u) for u in urls],
                                     "expires_at": expires_at()})

    def chat(self, messages, params, api_key=None):
        return ProviderResult(False, {}, "UNSUPPORTED", "ComfyUI 请用 submit/poll")

    def translate(self, text, target_lang, api_key=None):
        return ProviderResult(False, {}, "UNSUPPORTED", "ComfyUI 不提供翻译")


ASYNC_ADAPTERS = {"async_task": AsyncTaskAdapter, "comfyui": ComfyUIAdapter}


def make_async_adapter(spec):
    cls = ASYNC_ADAPTERS.get(spec.adapter)
    return cls(spec) if cls else None
