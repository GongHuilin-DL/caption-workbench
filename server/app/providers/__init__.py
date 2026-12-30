"""Provider / Adapter 层（I1 · WP2–WP4）。

服务层只依赖标准库 + httpx；import-linter 的
"server-must-not-import-inference" 契约保持不变。
"""
from app.providers.capabilities import ProviderResult, ProviderSpec
from app.providers.registry import ProviderRegistry

__all__ = ["ProviderRegistry", "ProviderSpec", "ProviderResult"]
