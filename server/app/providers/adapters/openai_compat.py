"""OpenAI Chat Completions 兼容 Adapter（云端 + 多数本地服务公共层）。"""
from __future__ import annotations

import json
import time

from app.core import http_client
from app.providers.adapters.base import ProviderAdapter, serialize_params
from app.providers.capabilities import ProviderResult, ProviderSpec

# 官方兼容层字段；本地后端多为忽略或不支持，探测失败时按三态标注
COMPAT_FIELDS = ("temperature", "top_p", "max_tokens", "max_completion_tokens",
                 "seed", "stop", "stream", "response_format", "reasoning_effort",
                 "tools", "frequency_penalty", "presence_penalty", "n", "logprobs")
OLLAMA_COMPAT_UNSUPPORTED = ("n", "logit_bias", "user", "service_tier")


def _post_chat(spec, url: str, body: dict, warnings: list, api_key=None,
               timeout: float = 120.0) -> ProviderResult:
    """v31：统一走 http_client（httpx 可选、urllib 兜底 + 代理覆盖）。"""
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    started = time.monotonic()
    r = http_client.post_json(url, body, headers=headers, timeout=timeout,
                              proxy_override=spec.proxy_override)
    warnings = [*warnings, *([f"代理模式 {r['error_code']}：socks5 需要 httpx+socksio，"
                              "已拒绝出网"] if r.get("error_code") == "PROXY_UNSUPPORTED" else [])]
    if not r["ok"]:
        err = r.get("error_code") or "NETWORK_ERROR"
        return ProviderResult(False, {"warnings": warnings,
                                      "status_code": r.get("status_code"),
                                      "transport": r.get("transport")},
                              err, f"上游返回 {r.get('status_code')}" if err == "HTTP_ERROR"
                              else err, (time.monotonic() - started) * 1000)
    return ProviderResult(True, {"response": r.get("json"), "warnings": warnings,
                                 "request": {"model": body.get("model")},
                                 "transport": r.get("transport")},
                          latency_ms=(time.monotonic() - started) * 1000)


def compat_backend(spec) -> str:
    """Ollama 兼容层用 max_tokens；其余 OpenAI 兼容服务用 max_completion_tokens。"""
    if spec.adapter == "ollama" or ":11434" in spec.base_url:
        return "ollama_compat"
    if "localhost" in spec.base_url or "127.0.0.1" in spec.base_url:
        return "cloud_legacy"
    return "cloud"


class OpenAICompatAdapter(ProviderAdapter):
    name = "openai_compat"

    def build_chat_request(self, messages, params):
        backend = compat_backend(self.spec)
        serialized, warnings = serialize_params(params, backend)
        body = {"model": self.spec.model_id, "messages": messages}
        for k, v in serialized.items():
            if k not in COMPAT_FIELDS:
                warnings.append(f"{k} 不在 OpenAI 兼容层字段清单，按原键透传")
            if backend == "ollama_compat" and k in OLLAMA_COMPAT_UNSUPPORTED:
                warnings.append(f"Ollama 兼容层不支持 {k}，已丢弃")
                continue
            body[k] = v
        return body, warnings

    def chat(self, messages, params, api_key=None):
        body, warnings = self.build_chat_request(messages, params)
        r = _post_chat(self.spec, self.spec.base_url.rstrip("/") + "/v1/chat/completions",
                       body, warnings, api_key, 60.0)
        if r.ok:
            r.data["response"] = r.data.get("response")
        return r

    def translate(self, text, target_lang, api_key=None):
        """LLM 翻译兜底：不走云翻译协议，直接让 LLM 执行翻译指令。"""
        messages = [
            {"role": "system", "content": f"Translate the following text into {target_lang}. "
                                          "Output only the translation, no notes."},
            {"role": "user", "content": text},
        ]
        return self.chat(messages, {"output_limit": 1024, "temperature": 0}, api_key)


class OllamaAdapter(ProviderAdapter):
    """原生 /api/chat：options 约 20 项、images 为裸 base64（不含 data URI 前缀）。"""
    name = "ollama"

    def build_chat_request(self, messages, params):
        options, warnings = serialize_params(params, "ollama")
        body = {"model": self.spec.model_id, "messages": messages, "stream": False}
        if options:
            body["options"] = options
        for m in messages:
            if "images" in m:
                for i, img in enumerate(m["images"]):
                    if isinstance(img, str) and img.startswith("data:"):
                        warnings.append("Ollama 原生 images 只吃裸 base64，"
                                        "带 data: 前缀会失败，已自动剥离")
                        m["images"][i] = img.split(",", 1)[-1]
        return body, warnings

    def chat(self, messages, params, api_key=None):
        body, warnings = self.build_chat_request(messages, params)
        return _post_chat(self.spec, self.spec.base_url.rstrip("/") + "/api/chat",
                          body, warnings, api_key, 120.0)

    def translate(self, text, target_lang, api_key=None):
        return self.chat([{"role": "user", "content":
                           f"Translate into {target_lang}, output only the translation: {text}"}],
                         {"output_limit": 1024}, api_key)


class LlamaServerAdapter(ProviderAdapter):
    """llama-server：启动层（-c/-ngl/--mmproj）不可热改，只序列化请求层采样参数。"""
    name = "llama_server"

    STARTUP_ONLY = ("ctx_size", "n_gpu_layers", "mmproj", "parallel", "cache_type_k",
                    "cache_type_v", "flash_attn", "jinja", "host", "port")

    def build_chat_request(self, messages, params):
        out, warnings = serialize_params(params, "llama_cpp")
        for k in self.STARTUP_ONLY:
            if k in params:
                warnings.append(f"{k} 是 llama.cpp 启动参数，写进请求体无效；"
                                "需在 Win 侧重启服务生效，已从请求中移除")
                out.pop(k, None)
        body = {"model": self.spec.model_id, "messages": messages}
        body.update(out)
        return body, warnings

    def chat(self, messages, params, api_key=None):
        body, warnings = self.build_chat_request(messages, params)
        return _post_chat(self.spec, self.spec.base_url.rstrip("/") + "/v1/chat/completions",
                          body, warnings, api_key, 120.0)

    def translate(self, text, target_lang, api_key=None):
        return self.chat([{"role": "user", "content":
                           f"Translate into {target_lang}, output only the translation: {text}"}],
                         {"output_limit": 1024}, api_key)


class TranslateAdapter(ProviderAdapter):
    """独立云翻译 Adapter 的公共基类：各厂商子类实现 build_translate_request。

    本项目不安装本地 LibreTranslate；无云翻译 Key 时用 LLM 翻译兜底。
    """
    name = "translate"

    vendor = "generic"

    def build_translate_request(self, text: str, target_lang: str) -> dict:
        return {"text": text, "target_lang": target_lang}

    def translate(self, text, target_lang, api_key=None):
        headers = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        r = http_client.post_json(
            self.spec.base_url,
            self.build_translate_request(text, target_lang),
            headers=headers, timeout=60.0, proxy_override=self.spec.proxy_override)
        if not r["ok"]:
            return ProviderResult(False, {}, r.get("error_code") or "NETWORK_ERROR",
                                  f"上游返回 {r.get('status_code')}")
        return ProviderResult(True, {"text": _first_text(r.get("json"), text),
                                     "vendor": self.vendor,
                                     "transport": r.get("transport")})

    def chat(self, messages, params, api_key=None):
        return ProviderResult(False, {}, "UNSUPPORTED", "翻译 Provider 不提供 chat")


def _first_text(payload: dict, fallback: str) -> str:
    """兼容常见云翻译返回结构；取不到时沿用原文并标 degraded 由调用方处理。"""
    if isinstance(payload, dict):
        for key in ("translated_text", "translation", "text", "result"):
            v = payload.get(key)
            if isinstance(v, str):
                return v
        try:
            return json.dumps(payload, ensure_ascii=False)
        except Exception:
            return fallback
    return fallback


ADAPTERS = {
    "openai_compat": OpenAICompatAdapter,
    "ollama": OllamaAdapter,
    "llama_server": LlamaServerAdapter,
    "translate": TranslateAdapter,
}


def make_adapter(spec: ProviderSpec) -> ProviderAdapter:
    cls = ADAPTERS.get(spec.adapter, OpenAICompatAdapter)
    return cls(spec)
