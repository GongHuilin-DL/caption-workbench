"""v14 回归：恢复 SigLIP vision head 的 attention.out_proj（官方 4bit 必需步骤）。

用户 v13 实测：契约已对齐（诊断显示 nf4-native 生效、bfloat16、device_map=0），
但仍报

    mat1 and mat2 shapes cannot be multiplied (1x1152 and 1x331776)

331776 = 1152 × 1152 / 4 —— 正是 vision head attention.out_proj
(1152→1152) 被 bnb 打包成 uint8 后的字节数。官方所有 4bit JoyCaption 实现
在 from_pretrained 之后都有一步把该层恢复成普通 nn.Linear：
"Restore the model's vision's out_proj back to using nn.Linear from
 Linear4bit; it is not dynamically quantizable."
v13 只对齐了 dtype/device_map/processor 契约，漏了这一步。
"""
import importlib.util
import json
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MODELS = ROOT / "models"
sys.path.insert(0, str(MODELS))

import compat.transformers_compat as tc  # noqa: E402

JOY = "fancyfeast/llama-joycaption-alpha-two-hf-llava"
NF4_REPO = "John6666/llama-joycaption-alpha-two-hf-llava-nf4"


def load_worker():
    path = MODELS / "joycaption-alpha-two-nf4" / "worker.py"
    spec = importlib.util.spec_from_file_location("v14_joycaption", path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


class FakeTorch:
    uint8 = "torch.uint8"

    class nn:
        class Linear:
            def __init__(self, in_f, out_f, device=None, dtype=None):
                self.in_features, self.out_features = in_f, out_f
                self.device, self.dtype = device, dtype
                self.weight = types.SimpleNamespace(dtype=dtype, device=device)

            def __repr__(self):
                return f"nn.Linear({self.in_features},{self.out_features})"


class PackedLinear4bit:
    """bnb.nn.Linear4bit：权重是 uint8 打包数组。"""

    def __init__(self, in_f=1152, out_f=1152):
        self.in_features, self.out_features = in_f, out_f
        self.weight = types.SimpleNamespace(dtype=FakeTorch.uint8,
                                            numel=lambda: 331776,
                                            device="cuda:0")


PackedLinear4bit.__module__ = "bitsandbytes.nn.modules"


class PlainLinear:
    def __init__(self, in_f=1152, out_f=1152):
        self.in_features, self.out_features = in_f, out_f
        self.weight = types.SimpleNamespace(dtype="torch.bfloat16", device="cuda:0")

    def __repr__(self):
        return "nn.Linear(1152,1152)"


PlainLinear.__module__ = "torch.nn.modules.linear"


def fake_model(proj):
    attn = types.SimpleNamespace(out_proj=proj, embed_dim=1152)
    head = types.SimpleNamespace(attention=attn)
    vision_model = types.SimpleNamespace(head=head)
    vision_tower = types.SimpleNamespace(vision_model=vision_model)
    return types.SimpleNamespace(vision_tower=vision_tower)


# ---------------------------------------------------------------------------
# 1. 恢复函数本身
# ---------------------------------------------------------------------------

def test_restores_packed_uint8_out_proj():
    m = fake_model(PackedLinear4bit())
    r = tc.restore_vision_head_out_proj(m, FakeTorch(), "bfloat16", "cuda")
    assert r["attempted"] and r["restored"]
    assert r["previous"] == "PackedLinear4bit"
    assert r["layer"] == "Linear(1152, 1152)"
    assert r["dtype"] == "bfloat16" and r["device"] == "cuda"
    new = m.vision_tower.vision_model.head.attention.out_proj
    assert isinstance(new, FakeTorch.nn.Linear)
    assert (new.in_features, new.out_features) == (1152, 1152)
    assert new.weight.dtype == "bfloat16"          # 不再是 uint8 打包权重


def test_noop_when_out_proj_already_plain():
    m = fake_model(PlainLinear())
    original = m.vision_tower.vision_model.head.attention.out_proj
    r = tc.restore_vision_head_out_proj(m, FakeTorch(), "bfloat16", "cuda")
    assert r["attempted"] and not r["restored"]
    assert "已是普通 Linear" in r["reason"]
    assert m.vision_tower.vision_model.head.attention.out_proj is original


def test_detects_4bit_by_class_name_even_without_uint8():
    class Weird4bit:
        def __init__(self):
            self.in_features = self.out_features = 1152
            self.weight = types.SimpleNamespace(dtype="torch.float16", device="cuda:0")

    Weird4bit.__name__ = "Linear4bit"
    m = fake_model(Weird4bit())
    r = tc.restore_vision_head_out_proj(m, FakeTorch(), "bfloat16", "cuda")
    assert r["restored"], "类名含 4bit 也应恢复"


def test_missing_vision_head_is_safe():
    r = tc.restore_vision_head_out_proj(
        types.SimpleNamespace(), FakeTorch(), "bfloat16", "cuda")
    assert not r["restored"]          # v16 起 attempted 恒为 True（全模型扫描）


# ---------------------------------------------------------------------------
# 2. worker 集成：load_model 执行恢复并回报字段
# ---------------------------------------------------------------------------

def mk_snap(root: Path, repo: str, files: list[str], cfg: dict,
            shards: list[str] | None = None, commit="deadbeef"):
    d = root / ("models--" + repo.replace("/", "--")) / "snapshots" / commit
    d.mkdir(parents=True, exist_ok=True)
    for f in files:
        (d / f).write_text("{}")
    (d / "config.json").write_text(json.dumps(cfg))
    for s in shards or []:
        with open(d / s, "wb") as fh:
            fh.truncate(100 * 2**20)
    if shards:
        (d / "model.safetensors.index.json").write_text(json.dumps({
            "weight_map": {f"l.{i}": s for i, s in enumerate(shards)}}))
    return d


def _stub_transformers(monkeypatch, calls):
    torch = types.ModuleType("torch")
    torch.float16, torch.bfloat16, torch.long = "float16", "bfloat16", "long"
    torch.uint8 = "torch.uint8"
    torch.__version__ = "2.6.0+cu124"
    torch.cuda = types.SimpleNamespace(
        is_available=lambda: True, reset_peak_memory_stats=lambda: None,
        memory_allocated=lambda: 1024 * 2**20,
        max_memory_allocated=lambda: 2048 * 2**20)
    torch.manual_seed = lambda x: None
    torch.tensor = lambda data, dtype=None: types.SimpleNamespace(data=data)
    torch.ones_like = lambda t: t
    torch.from_numpy = lambda a: a

    class nn_linear:
        def __init__(self, in_f, out_f, device=None, dtype=None):
            self.in_features, self.out_features = in_f, out_f
            self.device, self.dtype = device, dtype
            self.weight = types.SimpleNamespace(dtype=dtype, device=device)

    torch.nn = types.SimpleNamespace(Linear=nn_linear)
    monkeypatch.setitem(sys.modules, "torch", torch)

    tr = types.ModuleType("transformers")
    tr.__version__ = "5.20.2"

    class BitsAndBytesConfig:
        def __init__(self, **kw): self.kw = kw

    class Model:
        config = types.SimpleNamespace(image_token_index=128010,
                                       image_seq_length=729)

        def __init__(self):
            attn = types.SimpleNamespace(out_proj=PackedLinear4bit(), embed_dim=1152)
            self.vision_tower = types.SimpleNamespace(
                vision_model=types.SimpleNamespace(
                    head=types.SimpleNamespace(attention=attn)))

        @classmethod
        def from_pretrained(cls, path, **kw):
            calls["model_path"] = path
            calls["model_kw"] = kw
            return cls()

        def eval(self): return self

        def generate(self, **kw):
            calls["generate"] = kw
            return [list(range(12))]

    class Processor:
        tokenizer = None

        @classmethod
        def from_pretrained(cls, path, **kw): return cls()

        def apply_chat_template(self, conv, **kw): return "PROMPT"

        def encode(self, text, **kw): return [1, 128010, 2]

        def decode(self, ids, **kw): return "a detailed caption"

    tr.BitsAndBytesConfig = BitsAndBytesConfig
    tr.LlavaForConditionalGeneration = Model
    tr.AutoProcessor = tr.AutoTokenizer = tr.AutoImageProcessor = tr.LlavaProcessor = Processor
    monkeypatch.setitem(sys.modules, "transformers", tr)
    return torch, tr


def test_load_model_restores_and_reports_out_proj(monkeypatch, tmp_path):
    jc = load_worker()
    root = tmp_path / "hub"
    # 复现用户缓存：主 repo 只有 index.json 缺 4 分片，NF4 完整
    jc_snap = mk_snap(root, JOY,
                      ["config.json", "preprocessor_config.json", "processor_config.json",
                       "special_tokens_map.json", "tokenizer.json", "tokenizer_config.json"],
                      {"architectures": ["LlavaForConditionalGeneration"],
                       "model_type": "llava"})
    (jc_snap / "model.safetensors.index.json").write_text(json.dumps({"weight_map": {}}))
    shards = ["model-00001-of-00002.safetensors", "model-00002-of-00002.safetensors"]
    nf4 = mk_snap(root, NF4_REPO,
                  ["LLAMA_LICENSE", "README.md", "special_tokens_map.json",
                   "tokenizer.json", "tokenizer_config.json"],
                  {"architectures": ["LlavaForConditionalGeneration"],
                   "model_type": "llava",
                   "quantization_config": {"quant_method": "bitsandbytes",
                                           "load_in_4bit": True,
                                           "bnb_4bit_quant_storage": "bfloat16"}},
                  shards=shards)
    monkeypatch.setenv("HF_HUB_CACHE", str(root))
    monkeypatch.delenv("HF_HOME", raising=False)
    calls: dict = {}
    _, tr = _stub_transformers(monkeypatch, calls)
    hub = types.ModuleType("huggingface_hub")
    hub.snapshot_download = lambda *a, **kw: (_ for _ in ()).throw(
        RuntimeError("IncompleteSnapshotError"))
    monkeypatch.setitem(sys.modules, "huggingface_hub", hub)

    w = jc.JoyCaptionWorker()
    w.model_id = "joycaption-alpha-two-nf4"
    w.manifest = {"hf_repo": JOY}
    out = w.load_model({})

    assert calls["model_path"] == str(nf4)
    assert out["prequantized"] and out["inference_mode"] == "nf4-native"
    assert out["vision_out_proj_restored"] is True
    assert out["vision_out_proj_detail"]["restored"] is True
    proj = w.model.vision_tower.vision_model.head.attention.out_proj
    assert isinstance(proj, sys.modules["torch"].nn.Linear)
    assert proj.weight.dtype == "bfloat16", "uint8 打包权重已被替换"


def test_worker_source_contract():
    src = (MODELS / "joycaption-alpha-two-nf4" / "worker.py").read_text()
    assert "restore_vision_head_out_proj" in src
    assert "vision_out_proj_restored" in src
    # 必须在 eval 之后、推理之前执行；且两条 4bit 路径都覆盖
    assert src.index("self.model.eval()") < src.index("restore_vision_head_out_proj(")
