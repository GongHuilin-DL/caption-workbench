"""v4 回归：WD14 输入布局、Florence processor 顺序、离线快照、按模型 env 路由。"""
import importlib.util
import json
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
MODELS = ROOT / "models"


def load_worker(model_dir: str, name: str = "worker"):
    path = MODELS / model_dir / "worker.py"
    spec = importlib.util.spec_from_file_location(f"cw_{model_dir.replace('-', '_')}", path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def wd14():
    return load_worker("wd14-vit-tagger-v3")


@pytest.fixture(scope="module")
def compat():
    sys.path.insert(0, str(MODELS))
    import compat.transformers_compat as c
    return c


# ---------- WD14：官方 NHWC / BGR / 0-255 ----------

def test_infer_input_layout_nhwc(wd14):
    assert wd14.infer_input_layout(["batch", 448, 448, 3]) == ("nhwc", 448)


def test_infer_input_layout_nchw(wd14):
    assert wd14.infer_input_layout(["batch", 3, 448, 448]) == ("nchw", 448)


def test_infer_input_layout_dynamic(wd14):
    assert wd14.infer_input_layout(["N", None, None, 3]) == ("nhwc", 448)
    assert wd14.infer_input_layout(["N", 3, None, None]) == ("nchw", 448)


def test_wd14_preprocess_nhwc_bgr_0_255(wd14):
    from PIL import Image
    w = wd14.WD14Worker()
    w.size, w.layout = 64, "nhwc"
    im = Image.new("RGB", (100, 50), (10, 20, 200))   # 非正方形，验证白底补方形
    arr = w._preprocess(im)
    assert arr.shape == (64, 64, 3)
    assert arr.dtype.name == "float32"
    # 中心像素应保留原色且通道反序（RGB 10,20,200 → BGR 200,20,10）
    assert tuple(arr[32, 32]) == (200.0, 20.0, 10.0)
    assert arr.max() > 1.0                                             # 未 /255
    assert arr[0, 0].max() == 255.0                                    # 白底补方形


def test_wd14_preprocess_nchw(wd14):
    from PIL import Image
    w = wd14.WD14Worker()
    w.size, w.layout = 64, "nchw"
    arr = w._preprocess(Image.new("RGB", (64, 64), (10, 20, 200)))
    assert arr.shape == (3, 64, 64)


# ---------- Florence processor：原生优先 ----------

def _stub_transformers(monkeypatch, processor_holder):
    mod = types.ModuleType("transformers")

    class AutoProcessor:
        @staticmethod
        def from_pretrained(src, **kwargs):
            processor_holder.append((src, dict(kwargs)))
            if kwargs.get("trust_remote_code"):
                raise AttributeError("RobertaTokenizer has no attribute additional_special_tokens")
            return f"processor:{src}"

    mod.AutoProcessor = AutoProcessor
    monkeypatch.setitem(sys.modules, "transformers", mod)
    return mod


def test_florence_processor_prefers_native(compat, monkeypatch, tmp_path):
    calls: list = []
    _stub_transformers(monkeypatch, calls)
    local = tmp_path / "snapshot"
    proc, mode = compat.load_florence_processor("microsoft/Florence-2-large", local)
    assert proc == f"processor:{local}"
    assert mode.startswith("native:")
    assert calls[0] == (str(local), {})           # 第一次不带 trust_remote_code
    assert all("trust_remote_code" not in kw for _, kw in calls)


def test_florence_processor_remote_fallback_reports_attempts(compat, monkeypatch):
    calls: list = []
    mod = _stub_transformers(monkeypatch, calls)
    def always_fail(src, **kw):
        calls.append((src, dict(kw)))
        raise RuntimeError("boom " + str(kw))
    mod.AutoProcessor.from_pretrained = staticmethod(always_fail)
    with pytest.raises(RuntimeError) as ei:
        compat.load_florence_processor("microsoft/Florence-2-large", None)
    assert "尝试顺序" in str(ei.value) and "boom" in str(ei.value)
    assert len(calls) >= 2                       # 原生 + 远端代码都试过


def test_patch_florence_processor_tokenizer(compat, monkeypatch):
    mod = types.ModuleType("transformers.models.roberta.tokenization_roberta")

    class RobertaTokenizer:
        pass

    mod.RobertaTokenizer = RobertaTokenizer
    monkeypatch.setitem(sys.modules, mod.__name__, mod)
    out = compat.patch_florence_processor_tokenizer()
    assert "RobertaTokenizer" in out
    assert RobertaTokenizer.additional_special_tokens == []


# ---------- 离线快照：缺文件给明确指引 ----------

def test_resolve_offline_snapshot_ok(compat, monkeypatch, tmp_path):
    hub = types.ModuleType("huggingface_hub")
    hub.snapshot_download = lambda repo, **kw: str(tmp_path)
    monkeypatch.setitem(sys.modules, "huggingface_hub", hub)
    assert compat.resolve_offline_snapshot("org/repo") == tmp_path


def test_resolve_offline_snapshot_missing_gives_guidance(compat, monkeypatch):
    hub = types.ModuleType("huggingface_hub")

    def boom(repo, **kw):
        raise OSError("adapter_config.json not found in cache")

    hub.snapshot_download = boom
    monkeypatch.setitem(sys.modules, "huggingface_hub", hub)
    with pytest.raises(RuntimeError) as ei:
        compat.resolve_offline_snapshot("fancyfeast/llama-joycaption-alpha-two-hf-llava")
    msg = str(ei.value)
    assert "不在本地 HF 缓存" in msg and "CW_OFFLINE=0" in msg and "adapter_config.json" in msg


# ---------- 按模型 conda env 路由 ----------

from app.workers import spawn  # noqa: E402


def test_conda_env_map_json(monkeypatch):
    monkeypatch.setenv("CW_CONDA_ENV_MAP", json.dumps({"qwen25-vl-3b-awq": "cw-awq"}))
    assert spawn.conda_env_map() == {"qwen25-vl-3b-awq": "cw-awq"}


def test_conda_env_map_shorthand(monkeypatch):
    monkeypatch.setenv("CW_CONDA_ENV_MAP", "a=env1,b=env2")
    assert spawn.conda_env_map() == {"a": "env1", "b": "env2"}


def test_conda_env_map_empty(monkeypatch):
    monkeypatch.delenv("CW_CONDA_ENV_MAP", raising=False)
    assert spawn.conda_env_map() == {}


def test_resolve_conda_env_name_priority(monkeypatch):
    monkeypatch.setenv("CW_CONDA_ENV_OVERRIDE", "vision_models")
    monkeypatch.setenv("CW_CONDA_ENV_MAP", '{"qwen25-vl-3b-awq":"cw-awq"}')
    assert spawn.resolve_conda_env_name("qwen25-vl-3b-awq", "cw-qwen25vl-awq") == "cw-awq"
    assert spawn.resolve_conda_env_name("florence-2-large", "cw-florence2") == "vision_models"
    monkeypatch.delenv("CW_CONDA_ENV_MAP")
    assert spawn.resolve_conda_env_name("qwen25-vl-3b-awq", "cw-qwen25vl-awq") == "vision_models"


def test_resolve_python_executable_uses_map(monkeypatch, tmp_path):
    for env in ("vision_models", "cw-awq"):
        py = tmp_path / "envs" / env / "bin" / "python"
        py.parent.mkdir(parents=True)
        py.touch()
    monkeypatch.setenv("CW_CONDA_ENV_OVERRIDE", "vision_models")
    monkeypatch.setenv("CW_CONDA_ENV_MAP", '{"qwen25-vl-3b-awq":"cw-awq"}')
    monkeypatch.setattr(spawn, "_conda_base", lambda: tmp_path)
    p = spawn.resolve_python_executable(None, "cw-qwen25vl-awq",
                                        model_id="qwen25-vl-3b-awq")
    assert p == str(tmp_path / "envs" / "cw-awq" / "bin" / "python")
    p2 = spawn.resolve_python_executable(None, "cw-florence2", model_id="florence-2-large")
    assert p2 == str(tmp_path / "envs" / "vision_models" / "bin" / "python")
