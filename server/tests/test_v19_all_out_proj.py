"""v19 回归：一次性恢复**所有**打包 out_proj，不再有 12 上限。

用户 v16 真机日志：
    4bit 权重未正确解包（运行时自愈后仍失败）：scan_mode=named-out-proj,
    repaired=[{'name': 'model.vision_tower.encoder.layers.12.self_attn.out_proj',
               'previous': 'Linear4bit',
               'previous_weight_dtype': 'torch.bfloat16', ... 'dequantized': True},
              {'name': '...layers.13...'}, ...]

两点确定性事实：
  · `previous_weight_dtype: torch.bfloat16` → NF4 检查点用了
    `bnb_4bit_quant_storage=bfloat16`，打包权重 shape (1, 331776)，
    并非 uint8；`dequantize_4bit` 配合 quant_state 已能还原真实权重；
  · v16 的 `order[:12]` 上限让 24+ 个 SigLIP `self_attn.out_proj`
    分批修复，加载期修 0~11、运行时自愈修 12~23，剩下的仍在 forward 里，
    所以"修了却还报同样的错"。

v19：out_proj 族无上限全量恢复 + 替换后复查 remaining_packed_out_proj +
worker 侧 `_restore_out_proj_fully` 循环收敛。本文件用 27 层真机形态复现。
"""
import importlib.util
import json
import sys
import types
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
MODELS = ROOT / "models"
sys.path.insert(0, str(MODELS))

import compat.transformers_compat as tc  # noqa: E402


class FakeTorch:
    uint8 = "torch.uint8"
    bfloat16 = "bfloat16"

    class nn:
        class Linear:
            def __init__(self, in_f, out_f, device=None, dtype=None, bias=True):
                self.in_features, self.out_features = in_f, out_f
                self.device, self.dtype = device, dtype
                self.weight = types.SimpleNamespace(dtype=dtype, device=device,
                                                    data=_Copy())
                self.bias = types.SimpleNamespace(data=_Copy()) if bias else None


class _Copy:
    def __init__(self): self.copied = None

    def copy_(self, x): self.copied = x


def packed(name="Linear4bit", quant_state=True, dtype="torch.bfloat16",
           numel=331776, shape=(1152, 1152)):
    """模拟 bnb Linear4bit + bfloat16 quant_storage 的打包权重。"""
    cls = type(name, (), {})
    cls.__module__ = "bitsandbytes.nn.modules"
    o = cls()
    o.in_features, o.out_features = shape[1], shape[0]
    w = types.SimpleNamespace(dtype=dtype, device="cuda:0",
                              numel=lambda: numel)
    if quant_state:
        w.quant_state = types.SimpleNamespace(shape=shape)
    o.weight, o.bias = w, None
    return o


def ns(**kw):
    return types.SimpleNamespace(**kw)


def siglip_like_model(n_layers=27):
    """transformers 5 真机层级：model.vision_tower.encoder.layers.N.self_attn.out_proj。"""
    layers = ns(**{f"layer_{i}": ns(self_attn=ns(out_proj=packed()))
                   for i in range(n_layers)})
    return ns(model=ns(vision_tower=ns(encoder=ns(layers=layers))),
              language_model=ns(layers=ns(o_proj=packed())))


def stub_bnb(monkeypatch):
    def deq(w, qs):
        full = types.SimpleNamespace(shape=(1152, 1152))
        full.to = lambda *a, **k: full
        return full

    bnb = types.ModuleType("bitsandbytes")
    bnb.functional = types.SimpleNamespace(dequantize_4bit=deq)
    monkeypatch.setitem(sys.modules, "bitsandbytes", bnb)


def load_worker():
    spec = importlib.util.spec_from_file_location(
        "v19_worker", MODELS / "joycaption-alpha-two-nf4" / "worker.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


# ---------------------------------------------------------------------------
# 1. 无 12 上限：全量恢复
# ---------------------------------------------------------------------------

def test_repairs_all_27_siglip_out_proj(monkeypatch):
    stub_bnb(monkeypatch)
    m = siglip_like_model(27)
    r = tc.restore_vision_head_out_proj(m, FakeTorch(), "bfloat16", "cuda")
    assert r["attempted"] and r["restored"]
    assert r["scan_mode"] == "named-out-proj"
    assert r["out_proj_target_count"] == 27
    assert r["repaired_count"] == 27, "v16 的 12 上限不得回来"
    assert r["remaining_packed_out_proj"] == []
    assert all(x["dequantized"] for x in r["repaired"])
    assert all(x["previous_weight_dtype"] == "torch.bfloat16" for x in r["repaired"])
    layers = m.model.vision_tower.encoder.layers
    for i in range(27):
        proj = getattr(layers, f"layer_{i}").self_attn.out_proj
        assert isinstance(proj, FakeTorch.nn.Linear), i
    # LLM 的 4bit 权重绝不解包
    assert not isinstance(m.language_model.layers.o_proj, FakeTorch.nn.Linear)
    assert m.language_model.layers.o_proj.weight.dtype == "torch.bfloat16"


def test_no_cap_even_beyond_32_layers(monkeypatch):
    stub_bnb(monkeypatch)
    m = siglip_like_model(40)
    r = tc.restore_vision_head_out_proj(m, FakeTorch(), "bfloat16", "cuda")
    assert r["repaired_count"] == 40
    assert r["remaining_packed_out_proj"] == []


def test_all_packed_marks_only_out_proj_as_restored(monkeypatch):
    stub_bnb(monkeypatch)
    m = siglip_like_model(27)
    r = tc.restore_vision_head_out_proj(m, FakeTorch(), "bfloat16", "cuda")
    ap = {x["name"]: x for x in r["all_packed"]}
    assert "language_model.layers.o_proj" in ap
    assert ap["language_model.layers.o_proj"]["restored"] is False
    restored = [n for n, x in ap.items() if x["restored"]]
    assert len(restored) == 27
    assert all(n.endswith(".self_attn.out_proj") for n in restored)


# ---------------------------------------------------------------------------
# 2. 解包链与 MHA 识别
# ---------------------------------------------------------------------------

def test_dequantize_method_fallback_when_quant_state_lost(monkeypatch):
    """transformers 5.4~5.5 边车键改名导致 quant_state 丢失时用 w.dequantize()。"""
    monkeypatch.setitem(sys.modules, "bitsandbytes",
                        types.ModuleType("bitsandbytes"))
    m = ns(model=ns(vision_tower=ns(head=ns(attention=ns(out_proj=packed(
        quant_state=False))))))
    proj = m.model.vision_tower.head.attention.out_proj
    full = types.SimpleNamespace(shape=(1152, 1152))
    full.to = lambda *a, **k: full
    proj.weight.dequantize = lambda: full
    r = tc.restore_vision_head_out_proj(m, FakeTorch(), "bfloat16", "cuda")
    assert r["restored"] and r["dequantized"] is True
    assert r["repaired"][0]["had_quant_state"] is False


def test_duck_typed_mha_out_proj_detected(monkeypatch):
    """self_attn 不是 nn.MultiheadAttention 子类时也要靠 embed_dim+out_proj 找到。"""
    stub_bnb(monkeypatch)
    p = packed()

    class MHAish:
        embed_dim = 1152

        def __init__(self):
            self.out_proj = p
            self._modules = {"out_proj": p}

    m = ns(model=ns(vision_tower=ns(head=ns(attention=MHAish()))))
    r = tc.restore_vision_head_out_proj(m, FakeTorch(), "bfloat16", "cuda")
    assert r["restored"] and r["scan_mode"] == "mha-out-proj"
    assert "model.vision_tower.head.attention" in r["mha_modules"]
    assert r["repaired"][0]["name"] == "model.vision_tower.head.attention.out_proj"
    assert isinstance(m.model.vision_tower.head.attention.out_proj,
                      FakeTorch.nn.Linear)


def test_shape_inferred_for_bf16_quant_storage_without_quant_state(monkeypatch):
    """bfloat16 quant_storage: numel = out*in/4 = 331776 → 1152。"""
    monkeypatch.setitem(sys.modules, "bitsandbytes",
                        types.ModuleType("bitsandbytes"))
    p = packed(quant_state=False)
    p.in_features = p.out_features = None
    m = ns(model=ns(vision_tower=ns(head=ns(attention=ns(out_proj=p)))))
    r = tc.restore_vision_head_out_proj(m, FakeTorch(), "bfloat16", "cuda")
    assert r["restored"] and r["layer"] == "Linear(1152, 1152)"


# ---------------------------------------------------------------------------
# 3. worker 侧：加载期全量恢复 + 推理期自愈
# ---------------------------------------------------------------------------

def test_worker_helper_converges_without_12_cap(monkeypatch):
    stub_bnb(monkeypatch)
    jc = load_worker()
    m = siglip_like_model(27)
    r = jc._restore_out_proj_fully(m, FakeTorch(), "bfloat16", "cuda")
    assert r["repaired_count"] == 27
    assert r["remaining_packed_out_proj"] == []
    layers = m.model.vision_tower.encoder.layers
    assert all(isinstance(getattr(layers, f"layer_{i}").self_attn.out_proj,
                          FakeTorch.nn.Linear) for i in range(27))


def _stub_torch(monkeypatch):
    t = types.ModuleType("torch")
    t.float16, t.bfloat16, t.long, t.uint8 = "float16", "bfloat16", "long", "torch.uint8"
    t.cuda = types.SimpleNamespace(is_available=lambda: True,
                                   max_memory_allocated=lambda: 1024 * 2**20)
    t.manual_seed = lambda x: None
    t.ones_like = lambda x: x
    t.tensor = lambda data, dtype=None: _T(data)
    t.from_numpy = lambda a: _T([])
    t.nn = types.SimpleNamespace(Linear=FakeTorch.nn.Linear)
    monkeypatch.setitem(sys.modules, "torch", t)
    return t


class _T:
    def __init__(self, data): self.data, self.shape = data, (1, len(data))

    def unsqueeze(self, n): return self

    def to(self, *a): return self

    def __truediv__(self, x): return self


def _stub_tvf(monkeypatch):
    tv = types.ModuleType("torchvision")
    trans = types.ModuleType("torchvision.transforms")
    fun = types.ModuleType("torchvision.transforms.functional")

    class TV:
        def unsqueeze(self, n): return self

        def __truediv__(self, x): return self

        def to(self, *a): return self

    fun.pil_to_tensor = lambda img: TV()
    fun.normalize = lambda t, m, s: t
    trans.functional = fun
    tv.transforms = trans
    for k, v in (("torchvision", tv), ("torchvision.transforms", trans),
                 ("torchvision.transforms.functional", fun)):
        monkeypatch.setitem(sys.modules, k, v)


class FlakyUntilAllRestored:
    """只要还有打包 out_proj，generate 就报真机同样的形状错。"""

    def __init__(self, n=27, torch=None):
        self.calls = 0
        self.torch = torch
        self.config = types.SimpleNamespace(image_token_index=128010,
                                            image_seq_length=729)
        self.model = ns(vision_tower=ns(encoder=ns(layers=ns(**{
            f"layer_{i}": ns(self_attn=ns(out_proj=packed()))
            for i in range(n)}))))
        self._modules = {"model": self.model}

    def generate(self, **kw):
        self.calls += 1
        leftovers = [n for n, mod in tc._named_modules_compat(self)
                     if n.endswith("out_proj")
                     and "4bit" in type(mod).__name__.lower()]
        if leftovers:
            raise RuntimeError("mat1 and mat2 shapes cannot be multiplied "
                               "(1x1152 and 1x331776)")
        return [list(range(12))]


def test_infer_batch_self_heals_all_27_layers(tmp_path, monkeypatch):
    img = tmp_path / "p.png"
    Image.new("RGB", (20, 10)).save(img)
    t = _stub_torch(monkeypatch)
    _stub_tvf(monkeypatch)
    stub_bnb(monkeypatch)
    jc = load_worker()

    class Tok:
        tokenizer = None

        def apply_chat_template(self, conv, **kw): return "PROMPT"

        def encode(self, text, **kw): return [1, 128010, 2]

        def decode(self, ids, **kw): return "a detailed caption"

    model = FlakyUntilAllRestored(27, t)
    w = jc.JoyCaptionWorker()
    w.torch, w.device, w.dtype = t, "cuda", "bfloat16"
    w.inference_mode = "nf4-native"
    w.processor = w.nf4_tokenizer = Tok()
    w.model = model
    w.vision_out_proj = {"restored": True, "scan_mode": "named-out-proj",
                         "repaired_count": 12}   # 模拟 v16 加载期只修 12
    w.manifest = {}

    res = w.infer_batch({"request_id": "r", "inputs": [{"ref": str(img)}],
                         "params": {}})
    assert res["outputs"]["items"][0]["caption_en"] == "a detailed caption"
    assert w.vision_out_proj["remaining_packed_out_proj"] == []
    assert w.vision_out_proj["repaired_count"] == 27
    assert model.calls == 2, "全量恢复后第一次重试即应成功"


def test_worker_load_model_reports_complete_repair(monkeypatch, tmp_path):
    """完整 load_model：27 个打包 out_proj 全部恢复，load_info 带汇总字段。"""
    jc = load_worker()
    root = tmp_path / "hub"
    repo = "John6666/llama-joycaption-alpha-two-hf-llava-nf4"
    d = root / ("models--" + repo.replace("/", "--")) / "snapshots" / "abc123"
    d.mkdir(parents=True)
    files = ["config.json", "special_tokens_map.json", "tokenizer.json",
             "tokenizer_config.json", "preprocessor_config.json"]
    for f in files:
        (d / f).write_text("{}")
    (d / "config.json").write_text(json.dumps({
        "architectures": ["LlavaForConditionalGeneration"],
        "model_type": "llava",
        "quantization_config": {"quant_method": "bitsandbytes",
                                "load_in_4bit": True,
                                "bnb_4bit_quant_storage": "bfloat16"}}))
    for s in ("model-00001-of-00002.safetensors", "model-00002-of-00002.safetensors"):
        with open(d / s, "wb") as fh:
            fh.truncate(100 * 2**20)
    (d / "model.safetensors.index.json").write_text(
        json.dumps({"weight_map": {f"l.{i}": s for i, s in enumerate(
            ("model-00001-of-00002.safetensors", "model-00002-of-00002.safetensors"))}}))
    monkeypatch.setenv("HF_HUB_CACHE", str(root))
    monkeypatch.delenv("HF_HOME", raising=False)

    t = _stub_torch(monkeypatch)
    t.cuda.is_available = lambda: True
    t.cuda.reset_peak_memory_stats = lambda: None
    t.cuda.memory_allocated = lambda: 1024 * 2**20
    t.__version__ = "2.6.0+cu124"
    stub_bnb(monkeypatch)

    tr = types.ModuleType("transformers")
    tr.__version__ = "5.20.2"

    class BitsAndBytesConfig:
        def __init__(self, **kw): self.kw = kw

    class Model(FlakyUntilAllRestored):
        def __init__(self):
            super().__init__(27, t)

        @classmethod
        def from_pretrained(cls, path, **kw): return cls()

        def eval(self): return self

    class Processor:
        tokenizer = None

        @classmethod
        def from_pretrained(cls, path, **kw): return cls()

        def apply_chat_template(self, conv, **kw): return "PROMPT"

        def encode(self, text, **kw): return [1, 128010, 2]

        def decode(self, ids, **kw): return "x"

    tr.BitsAndBytesConfig = BitsAndBytesConfig
    tr.LlavaForConditionalGeneration = Model
    tr.AutoProcessor = tr.AutoTokenizer = tr.AutoImageProcessor = tr.LlavaProcessor = Processor
    monkeypatch.setitem(sys.modules, "transformers", tr)
    hub = types.ModuleType("huggingface_hub")
    hub.snapshot_download = lambda *a, **kw: (_ for _ in ()).throw(
        RuntimeError("IncompleteSnapshotError"))
    monkeypatch.setitem(sys.modules, "huggingface_hub", hub)

    w = jc.JoyCaptionWorker()
    w.model_id = "joycaption-alpha-two-nf4"
    w.manifest = {"hf_repo": "fancyfeast/llama-joycaption-alpha-two-hf-llava"}
    out = w.load_model({})
    assert out["inference_mode"] == "nf4-native"
    assert out["vision_out_proj_repaired_count"] == 27
    assert out["vision_out_proj_remaining"] == []
    assert out["vision_out_proj_restored"] is True


def test_worker_source_contract():
    src = (MODELS / "joycaption-alpha-two-nf4" / "worker.py").read_text()
    compat = (MODELS / "compat" / "transformers_compat.py").read_text()
    assert "_restore_out_proj_fully" in src and "remaining_packed_out_proj" in src
    assert src.count("restore_vision_head_out_proj(") >= 2
    body = compat[compat.index("    mods = dict(_named_modules_compat(model))"):]
    assert "[:12]" not in body and "[:4000]" not in body
    assert "[:8000]" in body
    assert "dequantize" in compat and "remaining_packed_out_proj" in compat
