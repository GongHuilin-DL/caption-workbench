"""模型侧 transformers 兼容工具回归（用 stub，不依赖真实 torch/transformers）。"""
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
COMPAT = ROOT / "models" / "compat"
if str(COMPAT) not in sys.path:
    sys.path.insert(0, str(COMPAT))

import transformers_compat as tc  # noqa: E402


def fake_transformers(monkeypatch, version: str, ptm_cls):
    mod = types.ModuleType("transformers")
    mod.__version__ = version
    mu = types.ModuleType("transformers.modeling_utils")
    mu.PreTrainedModel = ptm_cls
    mod.modeling_utils = mu
    monkeypatch.setitem(sys.modules, "transformers", mod)
    monkeypatch.setitem(sys.modules, "transformers.modeling_utils", mu)
    return mod


def test_dtype_kwargs_old_version(monkeypatch):
    fake_transformers(monkeypatch, "4.46.3", type("PTM", (), {}))
    assert tc.transformers_version() == (4, 46)
    assert tc.dtype_kwargs("fp16") == {"torch_dtype": "fp16"}


def test_dtype_kwargs_new_version(monkeypatch):
    fake_transformers(monkeypatch, "4.56.1", type("PTM", (), {}))
    assert tc.transformers_version() == (4, 56)
    assert tc.dtype_kwargs("fp16") == {"dtype": "fp16"}


def test_legacy_attn_patch_falls_back_to_eager(monkeypatch):
    class PTM:
        def get_correct_attn_implementation(self, requested_attention,
                                            is_init_check: bool = False) -> str:
            raise AttributeError(
                "'Florence2ForConditionalGeneration' object has no attribute '_supports_sdpa'")

    fake_transformers(monkeypatch, "4.55.0", PTM)
    mode = tc.patch_legacy_attn_flags()
    assert "eager-fallback" in mode
    ptm = sys.modules["transformers.modeling_utils"].PreTrainedModel

    # 默认（未显式请求 kernel）→ 收敛为 eager，Florence-2 可继续加载
    assert ptm().get_correct_attn_implementation(None) == "eager"
    # 显式要求 sdpa/flash → 保留原有失败语义，不静默降级
    with pytest.raises(AttributeError):
        ptm().get_correct_attn_implementation("sdpa")
    # 缺失类属性被补齐，且补丁幂等
    assert ptm._supports_sdpa is False
    assert tc.patch_legacy_attn_flags() == ""
