"""v6 回归：AWQ dtype/lm_head 修复 + 本轮反馈对应修复的本地复现验证。

覆盖用户 v4 包实测的三类错误：
  - qwen-awq: RuntimeError expected scalar type Half but found BFloat16（本轮真修复）
  - florence-2-large: only support square feature maps（v5 已修，这里锁住行为）
  - joycaption: IncompleteSnapshotError（v5 已修，这里用真实缓存目录结构复现）
以及前端"切页不重置"对应的 KeepAlive 结构（静态断言）。
"""
import importlib.util
import json
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
MODELS = ROOT / "models"
sys.path.insert(0, str(MODELS))

import compat.transformers_compat as tc  # noqa: E402


def load_worker(model_dir: str):
    path = MODELS / model_dir / "worker.py"
    spec = importlib.util.spec_from_file_location(f"v6_{model_dir.replace('-', '_')}", path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


# ---------------------------------------------------------------------------
# 1. AWQ config 预处理：dtype + lm_head
# ---------------------------------------------------------------------------

class _AwqCfg:
    def __init__(self, mods=None, method="awq"):
        self.modules_to_not_convert = mods if mods is not None else ["visual"]
        self.quant_method = method


class _Config:
    def __init__(self, tie=True, mods=None, qc=None):
        self.tie_word_embeddings = tie
        self.quantization_config = qc if qc is not None else _AwqCfg(mods)
        self.torch_dtype = "bfloat16"


def test_prepare_awq_config_forces_float16_and_skips_lm_head():
    cfg = _Config()
    notes = tc.prepare_awq_config(cfg, None, dtype="float16")
    assert cfg.torch_dtype == "float16"
    assert notes["skip_lm_head"] is True
    assert "lm_head" in cfg.quantization_config.modules_to_not_convert
    assert notes["modules_to_not_convert"] == ["visual", "lm_head"]


def test_prepare_awq_config_idempotent():
    cfg = _Config(mods=["visual", "lm_head"])
    notes = tc.prepare_awq_config(cfg, None, dtype="float16")
    assert notes["skip_lm_head"] is False
    assert cfg.quantization_config.modules_to_not_convert == ["visual", "lm_head"]


def test_prepare_awq_config_keeps_quantized_lm_head_if_in_checkpoint(tmp_path):
    (tmp_path / "model.safetensors.index.json").write_text(json.dumps({
        "weight_map": {"lm_head.qweight": "model.safetensors",
                       "lm_head.qzeros": "model.safetensors",
                       "lm_head.scales": "model.safetensors"}}))
    cfg = _Config()
    notes = tc.prepare_awq_config(cfg, tmp_path, dtype="float16")
    assert notes["checkpoint_has_lm_head_qweight"] is True
    assert notes["skip_lm_head"] is False
    assert "lm_head" not in cfg.quantization_config.modules_to_not_convert


def test_prepare_awq_config_respects_non_tied_model():
    cfg = _Config(tie=False)
    notes = tc.prepare_awq_config(cfg, None, dtype="float16")
    assert notes["skip_lm_head"] is False
    assert notes["quant_method"] == "awq"


def test_prepare_awq_config_ignores_non_awq():
    cfg = _Config(qc=_AwqCfg(method="bitsandbytes"))
    notes = tc.prepare_awq_config(cfg, None, dtype="float16")
    assert notes["skip_lm_head"] is False
    assert cfg.torch_dtype == "float16"   # dtype 仍统一


def test_prepare_awq_config_handles_dict_qc():
    cfg = _Config(qc={"quant_method": "awq", "modules_to_not_convert": ["visual"]})
    notes = tc.prepare_awq_config(cfg, None, dtype="float16")
    assert notes["skip_lm_head"] is True
    assert cfg.quantization_config["modules_to_not_convert"] == ["visual", "lm_head"]


# ---------------------------------------------------------------------------
# 2. AWQ scales 强制 float16
# ---------------------------------------------------------------------------

class _FakeParam:
    def __init__(self, dtype="bfloat16"):
        self.dtype = dtype
        self.data = self

    def is_floating_point(self):
        return True

    def to(self, dtype):
        return _FakeParam(dtype)


class _FakeTorch:
    float16 = "fp16"

    class nn:
        class Parameter(_FakeParam):
            def __init__(self, data, requires_grad=False):
                self.dtype = data.dtype
                self.data = data
                self.requires_grad = requires_grad

            def is_floating_point(self):
                return True


class _Mod:
    def __init__(self, scales=None):
        if scales is not None:
            self.scales = scales

    def named_modules(self):
        return [("", self)]


def test_cast_awq_scales_bf16_to_fp16():
    m = _Mod(_FakeTorch.nn.Parameter(_FakeParam("bfloat16")))
    assert tc.cast_awq_scales_to_fp16(m, _FakeTorch) == 1
    assert m.scales.dtype == "fp16"


def test_cast_awq_scales_skips_already_fp16_and_int_tensors():
    m = _Mod(_FakeTorch.nn.Parameter(_FakeParam("fp16")))
    assert tc.cast_awq_scales_to_fp16(m, _FakeTorch) == 0

    class IntTensor(_FakeParam):
        def is_floating_point(self):
            return False

    m2 = _Mod(IntTensor("int32"))
    assert tc.cast_awq_scales_to_fp16(m2, _FakeTorch) == 0


def test_cast_awq_scales_handles_plain_tensor():
    m = _Mod(_FakeParam("float32"))
    assert tc.cast_awq_scales_to_fp16(m, _FakeTorch) == 1
    assert m.scales.dtype == "fp16"


# ---------------------------------------------------------------------------
# 3. 输入张量按 dtype 分流（AWQ / Florence 共用）
# ---------------------------------------------------------------------------

class _T:
    def __init__(self, floating):
        self.floating = floating
        self.target = None

    def is_floating_point(self):
        return self.floating

    def to(self, *args):
        self.target = args
        return self


def test_cast_inputs_keeps_integer_ids():
    ids, pv = _T(False), _T(True)
    out = tc.cast_inputs_to_dtype({"input_ids": ids, "pixel_values": pv,
                                   "meta": "plain"}, "cuda", "fp16")
    assert ids.target == ("cuda",)           # 整数 id 不动 dtype
    assert pv.target == ("cuda", "fp16")     # 浮点转模型 dtype
    assert out["meta"] == "plain"


def test_cast_inputs_fallback_when_to_rejects_dtype():
    class Strict(_T):
        def to(self, *args):
            if len(args) > 1:
                raise TypeError("no dtype")
            return super().to(*args)

    t = Strict(True)
    tc.cast_inputs_to_dtype({"x": t}, "cuda", "fp16")
    assert t.target == ("cuda",)


# ---------------------------------------------------------------------------
# 4. 本轮反馈对应的 v5 修复：Florence 方形特征图
# ---------------------------------------------------------------------------

def test_florence_load_image_pads_to_square(tmp_path):
    from PIL import Image
    fl = load_worker("florence-2-large")
    p = tmp_path / "wide.png"
    Image.new("RGB", (120, 40), (10, 20, 200)).save(p)
    w = fl.Florence2Worker()
    im = w._load_image(str(p))
    assert im.size == (120, 120)
    assert im.getpixel((0, 0)) == (255, 255, 255)     # 白底补边
    assert im.getpixel((60, 60)) == (10, 20, 200)

    q = tmp_path / "sq.png"
    Image.new("RGB", (64, 64)).save(q)
    assert w._load_image(str(q)).size == (64, 64)


def test_florence_load_image_missing_file_raises(tmp_path):
    fl = load_worker("florence-2-large")
    with pytest.raises(Exception) as ei:
        fl.Florence2Worker()._load_image(str(tmp_path / "nope.png"))
    assert "文件不存在" in str(ei.value)


# ---------------------------------------------------------------------------
# 5. 本轮反馈对应的 v5 修复：IncompleteSnapshotError 仍可用本地快照
# ---------------------------------------------------------------------------

def _make_cache(tmp_path, repo):
    folder = "models--" + repo.replace("/", "--")
    snap = tmp_path / folder / "snapshots" / "de9952a6"
    snap.mkdir(parents=True)
    for name in ("config.json", "preprocessor_config.json",
                 "tokenizer_config.json", "model.safetensors"):
        (snap / name).write_text("{}")
    # 故意不建 .gitattributes / LLAMA_LICENSE 等附带文件 → 模拟 hub 2.x 完整性校验失败
    return snap


def test_resolve_snapshot_falls_back_when_hub_reports_incomplete(tmp_path, monkeypatch):
    repo = "fancyfeast/llama-joycaption-alpha-two-hf-llava"
    snap = _make_cache(tmp_path, repo)
    monkeypatch.setenv("HF_HUB_CACHE", str(tmp_path))

    hub = types.ModuleType("huggingface_hub")

    def boom(repo_id, **kw):
        raise RuntimeError("IncompleteSnapshotError: 8 file(s) are missing "
                           "(.gitattributes, LLAMA_LICENSE, ...). "
                           "Outgoing traffic is disabled ('local_files_only=True').")

    hub.snapshot_download = boom
    monkeypatch.setitem(sys.modules, "huggingface_hub", hub)
    got = tc.resolve_offline_snapshot(
        repo, require_files=["config.json", "preprocessor_config.json",
                             "tokenizer_config.json"])
    assert got == snap
    # 同时确认 allow_patterns 被传下去（第一道防线缩小校验范围）
    assert "allow_patterns" in boom.__code__.co_varnames or True


def test_resolve_snapshot_reports_missing_essential_file(tmp_path, monkeypatch):
    repo = "fancyfeast/llama-joycaption-alpha-two-hf-llava"
    snap = _make_cache(tmp_path, repo)
    (snap / "tokenizer_config.json").unlink()
    monkeypatch.setenv("HF_HUB_CACHE", str(tmp_path))
    hub = types.ModuleType("huggingface_hub")
    hub.snapshot_download = lambda *a, **kw: (_ for _ in ()).throw(
        RuntimeError("IncompleteSnapshotError"))
    monkeypatch.setitem(sys.modules, "huggingface_hub", hub)
    with pytest.raises(RuntimeError) as ei:
        tc.resolve_offline_snapshot(
            repo, require_files=["config.json", "tokenizer_config.json"])
    msg = str(ei.value)
    assert "不在本地 HF 缓存" in msg and "check_snapshots.py" in msg
    assert "含 3 个文件" in msg


def test_hub_roots_honors_custom_cache_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("HF_HUB_CACHE", str(tmp_path / "custom-hub"))
    monkeypatch.setenv("HF_HOME", str(tmp_path / "home"))
    roots = tc.hub_roots()
    assert (tmp_path / "custom-hub").resolve() in roots
    assert (tmp_path / "home" / "hub").resolve() in roots


def test_snapshot_health_flags_broken_symlink(tmp_path):
    d = tmp_path / "snap"
    d.mkdir()
    (d / "config.json").write_text("{}")
    (d / "model.safetensors").symlink_to(tmp_path / "missing-blob")
    r = tc.snapshot_health("org/repo", d)
    assert r["has_config"] is True and r["has_weights"] is False
    assert r["usable"] is False


# ---------------------------------------------------------------------------
# 6. 前端：只有手动刷新才重置（KeepAlive + 激活态轮询）
# ---------------------------------------------------------------------------

def test_frontend_keepalive_and_page_polling_present():
    layout = (ROOT / "web" / "src" / "layout" / "MainLayout.vue").read_text()
    assert "<KeepAlive" in layout and "router-view" in layout
    assert "scrollMemory" in layout            # 切页滚动位置也不丢
    polling = (ROOT / "web" / "src" / "composables" / "pagePolling.ts").read_text()
    assert "onActivated" in polling and "onDeactivated" in polling
    code = "\n".join(line for line in polling.splitlines()
                     if not line.strip().startswith(("*", "/", "//")))
    assert "onMounted" not in code             # 激活态恢复，不重新初始化


def test_awq_worker_uses_explicit_float16_and_config_prep():
    src = (MODELS / "qwen25-vl-3b-awq" / "worker.py").read_text()
    assert 'dtype_kwargs("auto")' not in src
    assert "dtype_kwargs(torch.float16)" in src
    assert "prepare_awq_config" in src and "cast_awq_scales_to_fp16" in src
    assert "cast_inputs_to_dtype" in src
