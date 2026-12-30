"""v15 回归：按模块树扫描恢复视觉塔 out_proj（不再硬编码官方路径）。

用户 v14 实测：
    'vision head 结构与官方 SigLIP 不同（无需/无法恢复）'
    RuntimeError: mat1 and mat2 shapes cannot be multiplied (1x1152 and 1x331776)

即 v14 的 `vision_tower.vision_model.head.attention` 硬编码路径在
transformers 5.20.2 下不存在，恢复代码压根没执行。v15 改为遍历
named_modules()，无论中间层级叫 vision_model / 没有这层 / 换成别的名字，
只要视觉塔下存在被打包的 out_proj 就能找到并恢复；并优先用 bnb 解包
真实权重，避免官方脚本随机初始化造成的画质损失。
"""
import importlib.util
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MODELS = ROOT / "models"
sys.path.insert(0, str(MODELS))

import compat.transformers_compat as tc  # noqa: E402


class FakeTorch:
    uint8 = "torch.uint8"

    class nn:
        class Linear:
            def __init__(self, in_f, out_f, device=None, dtype=None, bias=True):
                self.in_features, self.out_features = in_f, out_f
                self.device, self.dtype = device, dtype
                self.weight = types.SimpleNamespace(dtype=dtype, device=device,
                                                    data=_Copy())
                self.bias = types.SimpleNamespace(data=_Copy()) if bias else None

            def __repr__(self):
                return f"nn.Linear({self.in_features},{self.out_features})"


class _Copy:
    def __init__(self): self.copied = None

    def copy_(self, x): self.copied = x


def packed(name="Linear4bit", shape=(1152, 1152)):
    cls = type(name, (), {})
    cls.__module__ = "bitsandbytes.nn.modules"
    o = cls()
    o.in_features, o.out_features = shape[1], shape[0]
    o.weight = types.SimpleNamespace(
        dtype=FakeTorch.uint8, device="cuda:0",
        quant_state=types.SimpleNamespace(shape=shape),
        numel=lambda: 663552)   # uint8 打包：out*in/2 = 1152²/2
    o.bias = None
    return o


class Module:
    """支持 named_modules() 的最小 nn.Module 替身。"""

    def __init__(self, **children):
        self._modules = dict(children)

    def named_modules(self):
        yield "", self
        for k, v in self._modules.items():
            if isinstance(v, Module):
                for n, sub in v.named_modules():
                    yield (k if not n else f"{k}.{n}"), sub
            else:
                yield k, v


def fake_model_v5():
    """transformers 5 风格：没有 vision_model 中间层。"""
    attn = Module(out_proj=packed())
    head = Module(attention=attn)
    tower = Module(head=head)
    return Module(vision_tower=tower, language_model=Module(layers=Module()))


def fake_model_v4():
    """官方 4.x 风格：vision_tower.vision_model.head.attention.out_proj。"""
    attn = Module(out_proj=packed("NonDynamicallyQuantizableLinear"))
    attn._modules["out_proj"].__class__.__module__ = "torch.nn.modules.linear"
    head = Module(attention=attn)
    return Module(vision_tower=Module(vision_model=Module(head=head)))


# ---------------------------------------------------------------------------
# 1. 结构无关：v5 / v4 两种层级都要能找到
# ---------------------------------------------------------------------------

def test_v5_layout_without_vision_model_layer():
    m = fake_model_v5()
    r = tc.restore_vision_head_out_proj(m, FakeTorch(), "bfloat16", "cuda")
    assert r["attempted"] and r["restored"]
    assert r["repaired"][0]["name"] == "vision_tower.head.attention.out_proj"
    assert r["layer"] == "Linear(1152, 1152)"
    proj = m._modules["vision_tower"]._modules["head"]._modules["attention"]._modules["out_proj"]
    assert isinstance(proj, FakeTorch.nn.Linear)
    assert proj.weight.dtype == "bfloat16"


def test_v4_layout_still_supported():
    m = fake_model_v4()
    r = tc.restore_vision_head_out_proj(m, FakeTorch(), "bfloat16", "cuda")
    assert r["restored"]
    assert r["repaired"][0]["name"].endswith("vision_model.head.attention.out_proj")
    assert r["previous"] == "NonDynamicallyQuantizableLinear"


def test_no_candidate_reports_vision_module_names():
    m = Module(vision_tower=Module(head=Module(pooler=Module())))
    r = tc.restore_vision_head_out_proj(m, FakeTorch(), "bfloat16", "cuda")
    assert r["attempted"] and not r["restored"]
    assert "未发现 out_proj" in r["reason"]
    assert any("vision_tower.head" in n for n in r["vision_head_hints"])


def test_fallback_scans_all_packed_vision_layers():
    """新版本把 out_proj 改名时，仍应恢复视觉塔下的打包层。"""
    m = Module(vision_tower=Module(head=Module(projection=packed())),
               language_model=Module(layers=Module(proj=packed())))
    r = tc.restore_vision_head_out_proj(m, FakeTorch(), "bfloat16", "cuda")
    assert r["restored"] and r["scan_mode"] == "all-packed-vision"
    assert r["repaired"][0]["name"] == "vision_tower.head.projection"
    proj = m._modules["vision_tower"]._modules["head"]._modules["projection"]
    assert isinstance(proj, FakeTorch.nn.Linear)
    # LLM 的打包层不受影响
    assert "language_model" not in r["repaired"][0]["name"]


def test_does_not_touch_llm_4bit_weights():
    """LLM 层的 4bit 权重绝不能被解包（显存红线 8GB）。"""
    llm_packed = packed()
    m = Module(vision_tower=Module(head=Module(attention=Module(out_proj=packed()))),
               language_model=Module(layers=Module(proj=llm_packed)))
    r = tc.restore_vision_head_out_proj(m, FakeTorch(), "bfloat16", "cuda")
    assert r["restored"] and len(r["repaired"]) == 1
    assert "vision_tower" in r["repaired"][0]["name"]
    assert m._modules["language_model"]._modules["layers"]._modules["proj"] is llm_packed


# ---------------------------------------------------------------------------
# 2. 解包真实权重优先，失败才回退
# ---------------------------------------------------------------------------

def test_dequantize_4bit_restores_real_weights(monkeypatch):
    calls = {}

    def deq(w, qs):
        calls["qs_shape"] = qs.shape
        full = types.SimpleNamespace(shape=(1152, 1152))
        full.to = lambda *a, **k: full        # 真实 tensor 的链式 .to()
        return full

    bnb = types.ModuleType("bitsandbytes")
    bnb.functional = types.SimpleNamespace(dequantize_4bit=deq)
    monkeypatch.setitem(sys.modules, "bitsandbytes", bnb)

    m = fake_model_v5()
    r = tc.restore_vision_head_out_proj(m, FakeTorch(), "bfloat16", "cuda")
    assert r["dequantized"] is True
    assert calls["qs_shape"] == (1152, 1152)
    proj = m._modules["vision_tower"]._modules["head"]._modules["attention"]._modules["out_proj"]
    assert isinstance(proj, FakeTorch.nn.Linear)
    assert proj.weight.data.copied.shape == (1152, 1152)


def test_dequantize_failure_falls_back_to_plain_linear(monkeypatch):
    bnb = types.ModuleType("bitsandbytes")

    def boom(w, qs):
        raise RuntimeError("CUDA bnb kernel missing")

    bnb.functional = types.SimpleNamespace(dequantize_4bit=boom)
    monkeypatch.setitem(sys.modules, "bitsandbytes", bnb)
    m = fake_model_v5()
    r = tc.restore_vision_head_out_proj(m, FakeTorch(), "bfloat16", "cuda")
    assert r["restored"] and r["dequantized"] is False
    proj = m._modules["vision_tower"]._modules["head"]._modules["attention"]._modules["out_proj"]
    assert isinstance(proj, FakeTorch.nn.Linear)


def test_shape_inferred_from_numel_when_no_quant_state():
    m = fake_model_v5()
    attn = m._modules["vision_tower"]._modules["head"]._modules["attention"]
    attn._modules["out_proj"].weight.quant_state = None
    attn._modules["out_proj"].in_features = None
    attn._modules["out_proj"].out_features = None
    r = tc.restore_vision_head_out_proj(m, FakeTorch(), "bfloat16", "cuda")
    assert r["restored"] and r["layer"] == "Linear(1152, 1152)"


# ---------------------------------------------------------------------------
# 3. worker 集成与诊断契约
# ---------------------------------------------------------------------------

def test_worker_error_diagnosis_mentions_restore_state():
    src = (MODELS / "joycaption-alpha-two-nf4" / "worker.py").read_text()
    assert "vision_out_proj" in src
    assert "vision_out_proj_restored=true" in src
    compat = (MODELS / "compat" / "transformers_compat.py").read_text()
    assert "_named_modules_compat" in compat
    assert "vision_head_hints" in compat


def test_load_worker_imports_restore():
    spec = importlib.util.spec_from_file_location(
        "v15_worker", MODELS / "joycaption-alpha-two-nf4" / "worker.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    assert callable(mod.restore_vision_head_out_proj)
