"""Provider 能力声明与统一返回契约（WP2）。

Capability 由能力探测（/v1/models、/api/show、/props）与显式声明共同决定；
表单三态 supported=official|community|unsupported 来自参数调研规范 §6.4。
"""
from __future__ import annotations

from dataclasses import dataclass, field

CAPABILITIES = (
    "chat", "streaming", "json_mode", "tools", "vision_image", "vision_video",
    "image_gen", "video_gen", "translate", "embeddings",
)

# 同一语义在不同后端的不同键名（参数调研报告 §0）
CANONICAL_ALIASES: dict[str, dict[str, str]] = {
    "output_limit": {
        "cloud": "max_completion_tokens",       # OpenAI 已弃用 max_tokens
        "cloud_legacy": "max_tokens",           # 国内厂商与本地后端仍以它为主
        "ollama": "num_predict",                # 原生 /api/chat options
        "ollama_compat": "max_tokens",          # 兼容层正数时 max_completion_tokens 优先
        "llama_cpp": "n_predict",               # 兼容层也接受 max_tokens
        "integrated": "max_new_tokens",
    },
    "context_size": {"ollama": "num_ctx", "llama_cpp": "ctx_size"},  # 启动层 -c 不可热改
    "repetition_penalty": {"integrated": "repetition_penalty", "ollama": "repeat_penalty",
                           "llama_cpp": "repeat_penalty"},
}

# 前端存规范化键，按来源序列化；这些别名只用于请求体
BACKEND_KEYS: dict[str, dict[str, str]] = {
    "integrated": {"output_limit": "max_new_tokens"},
    "ollama": {"output_limit": "num_predict"},
    "ollama_compat": {"output_limit": "max_tokens"},
    "llama_cpp": {"output_limit": "max_tokens"},
    "cloud": {"output_limit": "max_completion_tokens"},
    "cloud_legacy": {"output_limit": "max_tokens"},
}

# 互斥 / 依赖（参数规范 §7.2）
CONFLICTS = {
    "max_tokens": ["max_completion_tokens"],
    "max_completion_tokens": ["max_tokens"],
    "mirostat": ["top_k", "top_p"],
}
PAIR_ADVICE = {("temperature", "top_p"): "官方建议只调一个；do_sample=False 时两者都不生效"}


@dataclass
class ProviderSpec:
    id: str
    name: str
    kind: str                       # llm|translate|vision|image_gen|video_gen
    adapter: str                    # openai_compat|translate|ollama|llama_server|async_task|comfyui
    base_url: str = ""
    model_id: str = ""
    capabilities: dict = field(default_factory=dict)
    proxy_override: dict | None = None
    secret_ref: str | None = None
    enabled: bool = True
    preset_id: str | None = None
    note: str = ""

    def to_dict(self) -> dict:
        return {
            "id": self.id, "name": self.name, "kind": self.kind,
            "adapter": self.adapter, "base_url": self.base_url,
            "model_id": self.model_id, "capabilities": dict(self.capabilities),
            "proxy_override": self.proxy_override, "secret_ref": self.secret_ref,
            "enabled": self.enabled, "preset_id": self.preset_id, "note": self.note,
        }


@dataclass
class ProviderResult:
    ok: bool
    data: dict = field(default_factory=dict)
    error_code: str | None = None
    error_message: str | None = None
    latency_ms: float = 0.0

    def to_dict(self) -> dict:
        return {"ok": self.ok, "data": self.data, "error_code": self.error_code,
                "error_message": self.error_message, "latency_ms": self.latency_ms}
