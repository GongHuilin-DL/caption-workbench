"""Adapter 基类与规范化参数序列化（WP2）。

核心：③ 存 canonical_key，提交时按后端序列化成实际键名，
而不是每个后端一套表单。
"""
from __future__ import annotations

from app.providers.capabilities import BACKEND_KEYS, CONFLICTS, ProviderResult, ProviderSpec


def serialize_params(params: dict, backend: str) -> tuple[dict, list[str]]:
    """规范化键 → 后端键名；返回 (请求片段, warning 列表)。

    - 未知 canonical_key 原样透传（高级自定义扩展字段走这里）；
    - 后端不支持的字段不静默丢弃，而是返回 warning；
    - 互斥字段同时出现时返回 warning 并丢弃后者。
    """
    aliases = BACKEND_KEYS.get(backend, {})
    out: dict = {}
    warnings: list[str] = []
    for key, value in params.items():
        target = aliases.get(key, key)
        if key not in aliases and key not in ("temperature", "top_p", "top_k", "seed",
                                              "stop", "stream", "response_format",
                                              "reasoning_effort", "min_p", "num_beams",
                                              "do_sample", "repeat_penalty", "n", "format",
                                              "keep_alive", "think", "grammar",
                                              "cache_prompt", "frequency_penalty",
                                              "presence_penalty"):
            warnings.append(f"字段 {key} 未在当前后端的规范化映射中，按原键透传")
        # 只与「已进入请求体」的键判互斥：同一语义的两个别名同时出现时，
        # 保留先出现的一个并给出 warning，而不是两两互判导致全部丢弃。
        if any(conflict in out for conflict in CONFLICTS.get(target, [])):
            warnings.append(f"{target} 与已设置的互斥字段冲突，已忽略 {target}")
            continue
        out[target] = value
    return out, warnings


class ProviderAdapter:
    name = "base"

    def __init__(self, spec: ProviderSpec) -> None:
        self.spec = spec

    def capabilities(self) -> dict:
        return dict(self.spec.capabilities)

    def build_chat_request(self, messages: list[dict], params: dict) -> tuple[dict, list[str]]:
        raise NotImplementedError

    def chat(self, messages: list[dict], params: dict, api_key: str | None = None) -> ProviderResult:
        raise NotImplementedError

    def translate(self, text: str, target_lang: str,
                  api_key: str | None = None) -> ProviderResult:
        raise NotImplementedError
