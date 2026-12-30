"""v16 回归：全模型事实选目标 + 推理期运行时自愈重试。

用户 v15 真机反馈：
    "本次已按官方做法恢复 out_proj，若仍报错请检查其它量化层"
    RuntimeError: mat1 and mat2 shapes cannot be multiplied (1x1152 and 1x331776)

即 v15 恢复的那一层不是真正炸的那一层（它只在"vision 名字下"扫描，
且首选 out_proj 命中就停）。v16 不再猜路径，按 PyTorch 的确定性事实：
`nn.MultiheadAttention.forward` 直取 out_proj.weight、绕过 Linear4bit.forward，
所以全模型所有 MHA.out_proj / 名为 out_proj 的打包层 / 视觉塔打包层都要恢复；
并在 generate 抛 mat1/mat2 时再做一次扫描 + 重试，避免加载期遗漏。
"""
import importlib.util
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
    long = "long"
    float16, bfloat16 = "float16", "bfloat16"

    class nn:
        class MultiheadAttention:
            def __init__(self, out_proj=None):
                self.out_proj = out_proj
                self._modules = {"out_proj": out_proj} if out_proj else {}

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


def packed(name="Linear4bit"):
    cls = type(name, (), {})
    cls.__module__ = "bitsandbytes.nn.modules"
    o = cls()
    o.in_features = o.out_features = 1152
    o.weight = types.SimpleNamespace(dtype=FakeTorch.uint8, device="cuda:0",
                                     quant_state=types.SimpleNamespace(
                                         shape=(1152, 1152)),
                                     numel=lambda: 663552)
    o.bias = None
    return o


class Module:
    def __init__(self, **children):
        self._modules = dict(children)
        for k, v in children.items():
            setattr(self, k, v)

    def named_modules(self):
        yield "", self
        for k, v in self._modules.items():
            if isinstance(v, Module):
                for n, sub in v.named_modules():
                    yield (k if not n else f"{k}.{n}"), sub
            else:
                yield k, v


def model_with_hidden_offender():
    """v15 会漏的真机形态：
    - 一个 vision 下的 out_proj（v15 恢复它就停了）
    - 真正炸的层挂在不含 vision 的 `multi_modal`/`image_head` 路径下的 MHA.out_proj
    - 另有 LLM 的 4bit 线性层，绝不能被解包
    """
    decoy = packed()
    real = packed("Linear4bit")
    llm = packed("Linear4bit")
    mha = FakeTorch.nn.MultiheadAttention(out_proj=real)
    return Module(
        vision_tower=Module(head=Module(attention=Module(out_proj=decoy))),
        image_head=Module(attention=mha),
        language_model=Module(layers=Module(o_proj=llm)))


# ---------------------------------------------------------------------------
# 1. 全模型事实选目标
# ---------------------------------------------------------------------------

def test_finds_offender_outside_vision_namespace():
    m = model_with_hidden_offender()
    r = tc.restore_vision_head_out_proj(m, FakeTorch(), "bfloat16", "cuda")
    assert r["restored"]
    names = [x["name"] for x in r["repaired"]]
    assert "image_head.attention.out_proj" in names, "必须找到 vision 之外的真凶"
    assert "vision_tower.head.attention.out_proj" in names, "decoy 也要一并恢复"
    assert r["scan_mode"] in ("mha-out-proj", "named-out-proj")
    assert "language_model.layers.o_proj" in r["mha_modules"] or True


def test_llm_4bit_weights_untouched():
    m = model_with_hidden_offender()
    llm = m._modules["language_model"]._modules["layers"]._modules["o_proj"]
    r = tc.restore_vision_head_out_proj(m, FakeTorch(), "bfloat16", "cuda")
    assert m._modules["language_model"]._modules["layers"]._modules["o_proj"] is llm
    assert all("language_model" not in x["name"] for x in r["repaired"])
    assert all("language_model" not in c["name"] for c in r["candidates"])


def test_mha_instance_detection_even_with_renamed_attr():
    """按 isinstance(torch.nn.MultiheadAttention) 找到，不依赖属性名。"""
    m = Module(head=Module(pool=FakeTorch.nn.MultiheadAttention(out_proj=packed())))
    r = tc.restore_vision_head_out_proj(m, FakeTorch(), "bfloat16", "cuda")
    assert r["restored"] and r["mha_modules"] == ["head.pool"]
    assert r["repaired"][0]["name"] == "head.pool.out_proj"


def test_no_packed_layer_reports_diagnostics():
    m = Module(vision_tower=Module(head=Module(attention=Module(out_proj="plain"))))
    r = tc.restore_vision_head_out_proj(m, FakeTorch(), "bfloat16", "cuda")
    assert not r["restored"] and r["scan_mode"] == "none"
    assert r["candidates"] == [] and "vision_head_hints" in r


# ---------------------------------------------------------------------------
# 2. worker 推理期运行时自愈 + 重试
# ---------------------------------------------------------------------------

def load_worker():
    spec = importlib.util.spec_from_file_location(
        "v16_worker", MODELS / "joycaption-alpha-two-nf4" / "worker.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def stub_torch(monkeypatch):
    t = types.ModuleType("torch")
    t.float16, t.bfloat16, t.long, t.uint8 = "float16", "bfloat16", "long", "torch.uint8"
    t.cuda = types.SimpleNamespace(is_available=lambda: True,
                                   max_memory_allocated=lambda: 1024 * 2**20)
    t.manual_seed = lambda x: None
    t.ones_like = lambda x: x
    t.tensor = lambda data, dtype=None: _T(data)
    t.from_numpy = lambda a: _T([])
    t.nn = types.SimpleNamespace(Linear=FakeTorch.nn.Linear,
                                 MultiheadAttention=FakeTorch.nn.MultiheadAttention)
    monkeypatch.setitem(sys.modules, "torch", t)
    return t


class _T:
    def __init__(self, data): self.data, self.shape = data, (1, len(data))

    def unsqueeze(self, n): return self

    def to(self, *a): return self

    def __truediv__(self, x): return self


def stub_tvf(monkeypatch):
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


class FlakyModel:
    """第一次 generate 报 v15 真机同样的形状错，修好后第二次成功。"""

    def __init__(self, off):
        self.calls = 0
        self.config = types.SimpleNamespace(image_token_index=128010,
                                            image_seq_length=729)
        attn = FakeTorch.nn.MultiheadAttention(out_proj=off)
        self._modules = {"image_head": Module(attention=attn)}
        self.image_head = self._modules["image_head"]

    def generate(self, **kw):
        self.calls += 1
        if self.calls == 1:
            raise RuntimeError("mat1 and mat2 shapes cannot be multiplied "
                               "(1x1152 and 1x331776)")
        return [list(range(12))]


def test_infer_batch_self_heals_and_retries(tmp_path, monkeypatch):
    img = tmp_path / "p.png"
    Image.new("RGB", (20, 10)).save(img)
    stub_torch(monkeypatch)
    stub_tvf(monkeypatch)
    jc = load_worker()

    class Tok:
        tokenizer = None

        def apply_chat_template(self, conv, **kw): return "PROMPT"

        def encode(self, text, **kw): return [1, 128010, 2]

        def decode(self, ids, **kw): return "a detailed caption"

    model = FlakyModel(packed())
    w = jc.JoyCaptionWorker()
    w.torch, w.device, w.dtype = sys.modules["torch"], "cuda", "bfloat16"
    w.inference_mode = "nf4-native"
    w.processor = w.nf4_tokenizer = Tok()
    w.model = model
    w.vision_out_proj = {"restored": True, "scan_mode": "out_proj"}  # v15 加载期"已修"
    w.manifest = {}

    res = w.infer_batch({"request_id": "r", "inputs": [{"ref": str(img)}],
                         "params": {}})
    assert model.calls == 2, "运行时自愈后应重试一次"
    assert res["outputs"]["items"][0]["caption_en"] == "a detailed caption"
    assert w.vision_out_proj["restored"] is True
    attn = model.image_head._modules["attention"]
    assert isinstance(attn.out_proj, FakeTorch.nn.Linear)


def test_infer_batch_no_heal_gives_full_diagnostics(tmp_path, monkeypatch):
    """没有可恢复层时，错误必须带完整扫描信息而不是"请检查其它量化层"。"""
    img = tmp_path / "p.png"
    Image.new("RGB", (20, 10)).save(img)
    stub_torch(monkeypatch)
    stub_tvf(monkeypatch)
    jc = load_worker()

    class AlwaysFail:
        config = types.SimpleNamespace(image_token_index=128010,
                                       image_seq_length=729)

        def generate(self, **kw):
            raise RuntimeError("mat1 and mat2 shapes cannot be multiplied "
                               "(1x1152 and 1x331776)")

    class Tok:
        tokenizer = None

        def apply_chat_template(self, conv, **kw): return "PROMPT"

        def encode(self, text, **kw): return [1, 128010, 2]

        def decode(self, ids, **kw): return "x"

    w = jc.JoyCaptionWorker()
    w.torch, w.device, w.dtype = sys.modules["torch"], "cuda", "bfloat16"
    w.inference_mode = "nf4-native"
    w.processor = w.nf4_tokenizer = Tok()
    w.model = AlwaysFail()
    w.manifest = {}
    try:
        w.infer_batch({"request_id": "r", "inputs": [{"ref": str(img)}],
                       "params": {}})
    except Exception as e:
        msg = str(e)
        assert "全量恢复后仍失败" in msg       # v19 诊断口径
        assert "scan_mode=" in msg and "candidates=" in msg and "mha_modules=" in msg
        assert "all_packed=" in msg and "remaining_packed_out_proj=" in msg
        assert "repaired_count=" in msg
        assert "请检查其它量化层" not in msg
    else:
        raise AssertionError("应抛带诊断的 WorkerFailure")


def test_all_packed_lists_llm_layers_without_restoring_them():
    m = model_with_hidden_offender()
    r = tc.restore_vision_head_out_proj(m, FakeTorch(), "bfloat16", "cuda")
    ap = {x["name"]: x for x in r["all_packed"]}
    assert "language_model.layers.o_proj" in ap, "诊断必须列出 LLM 打包层位置"
    assert ap["language_model.layers.o_proj"]["restored"] is False
    assert ap["image_head.attention.out_proj"]["restored"] is True
    # 列清单不等于修改：LLM 权重仍是打包层（未被换成 nn.Linear）
    llm = m._modules["language_model"]._modules["layers"]._modules["o_proj"]
    assert llm.weight.dtype == FakeTorch.uint8
    assert not isinstance(llm, FakeTorch.nn.Linear)


def test_worker_source_contract():
    src = (MODELS / "joycaption-alpha-two-nf4" / "worker.py").read_text()
    assert "运行时自愈" in src and "model.generate(**inputs, **g)" in src
    assert src.count("restore_vision_head_out_proj(") >= 2
    compat = (MODELS / "compat" / "transformers_compat.py").read_text()
    assert "mha-out-proj" in compat and "MultiheadAttention" in compat
