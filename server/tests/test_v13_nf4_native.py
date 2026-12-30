"""v13 回归：JoyCaption 预量化 NF4 的官方推理契约。

用户 v12 实测（143s 加载 + 推理 1s 内失败）：
    [transformers] LANCZOS resample requires torchvision >= 0.27 ... Falling back to BICUBIC
    RuntimeError: mat1 and mat2 shapes cannot be multiplied (1x1152 and 1x331776)

331776 = 1152*576/2，正是打包的 NF4 qweight 尺寸：量化层权重没被正确解包。
根因是 v12 把"预量化 NF4 快照"当"FP16 在线量化"处理：
  · torch_dtype=float16，而官方 NF4 README 要求 bfloat16（bnb_4bit_quant_storage）
  · device_map="auto" + max_memory={cpu:20GiB}，部分 4bit 层被 offload 到 CPU
  · 用 AutoProcessor 的 image processor 出 pixel_values，官方明确说该 processor
    有 buggy behavior，要求绕开、手工 384×384 / [-1,1] / bfloat16
官方 NF4 README 的加载/推理契约：
    tokenizer = AutoTokenizer.from_pretrained(MODEL_NAME, use_fast=True)
    model = LlavaForConditionalGeneration.from_pretrained(MODEL_NAME, torch_dtype="bfloat16", device_map=0)
    # 手工 image 预处理 + 重复 image token + 直接 generate(input_ids=..., pixel_values=...)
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
SHARDS = ["model-00001-of-00002.safetensors", "model-00002-of-00002.safetensors"]
NF4_FILES = ["LLAMA_LICENSE", "README.md", "special_tokens_map.json",
             "tokenizer.json", "tokenizer_config.json"]


def load_worker():
    path = MODELS / "joycaption-alpha-two-nf4" / "worker.py"
    spec = importlib.util.spec_from_file_location("v13_joycaption", path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def mk_snap(root: Path, repo: str, files: list[str], cfg: dict,
            index_shards: list[str] | None = None, commit="deadbeef"):
    d = root / ("models--" + repo.replace("/", "--")) / "snapshots" / commit
    d.mkdir(parents=True, exist_ok=True)
    for f in files:
        (d / f).write_text("{}")
    (d / "config.json").write_text(json.dumps(cfg))
    for s in index_shards or []:
        with open(d / s, "wb") as fh:
            fh.truncate(100 * 2**20)
    if index_shards:
        (d / "model.safetensors.index.json").write_text(json.dumps({
            "weight_map": {f"l.{i}": s for i, s in enumerate(index_shards)}}))
    return d


QUANT_CFG = {"architectures": ["LlavaForConditionalGeneration"],
             "model_type": "llava",
             "image_token_index": 128010, "image_seq_length": 729,
             "quantization_config": {"quant_method": "bitsandbytes",
                                     "load_in_4bit": True,
                                     "bnb_4bit_quant_type": "nf4",
                                     "bnb_4bit_compute_dtype": "bfloat16",
                                     "bnb_4bit_quant_storage": "bfloat16"}}
FP16_CFG = {"architectures": ["LlavaForConditionalGeneration"], "model_type": "llava"}


SHARDS4 = [f"model-0000{i}-of-00004.safetensors" for i in range(1, 5)]


def user_cache(root: Path, jc_complete: bool = False) -> dict:
    """默认精确复现用户缓存：主 repo 只有 index.json、缺 4 个分片；NF4 完整。"""
    jc = mk_snap(root, JOY,
                 ["config.json", "preprocessor_config.json", "processor_config.json",
                  "special_tokens_map.json", "tokenizer.json", "tokenizer_config.json"],
                 FP16_CFG, index_shards=SHARDS4 if jc_complete else None)
    if not jc_complete:
        (jc / "model.safetensors.index.json").write_text(json.dumps({
            "weight_map": {f"l.{i}": s for i, s in enumerate(SHARDS4)}}))
    return {"jc": jc,
            "nf4": mk_snap(root, NF4_REPO, NF4_FILES, QUANT_CFG,
                           index_shards=SHARDS)}


# ---------------------------------------------------------------------------
# 1. 预量化判定与官方输入构造工具
# ---------------------------------------------------------------------------

def test_prequantized_detects_all_config_spellings(tmp_path):
    jc = load_worker()
    for cfg in ({"quantization_config": {"load_in_4bit": True}},
                {"quantization_config": {"_load_in_4bit": True}},
                {"quantization_config": {"quant_method": "bitsandbytes"}}):
        d = mk_snap(tmp_path / "hub", "org/repo", ["config.json"], cfg)
        assert jc._prequantized(d) is True
    d2 = mk_snap(tmp_path / "hub2", "org/repo", ["config.json"], FP16_CFG)
    assert jc._prequantized(d2) is False


def test_expand_image_tokens():
    out = tc.expand_image_tokens([1, 128010, 2], 128010, 3)
    assert out == [1, 128010, 128010, 128010, 2]
    assert tc.expand_image_tokens([1, 2], 128010, 0) == [1, 2]


def test_nf4_pixel_values_official_pipeline():
    from PIL import Image

    seen = {}

    class TV:
        def __init__(self, shape=(1, 3, 384, 384)):
            self.shape = shape
            self.norm = None

        def unsqueeze(self, n):
            return self

        def __truediv__(self, other):
            seen["div"] = other
            return self

        def to(self, dtype):
            seen["dtype"] = dtype
            return self

    class TVF:
        @staticmethod
        def pil_to_tensor(image):
            seen["size"] = image.size
            seen["mode"] = image.mode
            return TV()

        @staticmethod
        def normalize(t, mean, std):
            seen["mean"], seen["std"] = mean, std
            t.norm = True
            return t

    class Torch:
        @staticmethod
        def from_numpy(arr):
            return TV()

    out = tc.joycaption_nf4_pixel_values(
        Image.new("RGB", (200, 100), (10, 20, 30)), Torch(), TVF(), "bf16")
    assert seen["size"] == (384, 384)      # 官方：PIL LANCZOS 统一到 384
    assert seen["mode"] == "RGB"
    assert seen["div"] == 255.0 and seen["mean"] == [0.5] and seen["std"] == [0.5]
    assert seen["dtype"] == "bf16" and isinstance(out, TV)


# ---------------------------------------------------------------------------
# 2. load_model 两条契约分流
# ---------------------------------------------------------------------------

def _stub_transformers(monkeypatch, calls: dict):
    torch = types.ModuleType("torch")
    torch.float16, torch.bfloat16, torch.long = "float16", "bfloat16", "long"
    torch.__version__ = "2.6.0+cu124"
    torch.cuda = types.SimpleNamespace(
        is_available=lambda: True,
        reset_peak_memory_stats=lambda: None,
        memory_allocated=lambda: 1024 * 2**20,
        max_memory_allocated=lambda: 2048 * 2**20)
    torch.manual_seed = lambda x: None
    torch.tensor = lambda data, dtype=None: _FakeTensor(list(data), dtype)
    torch.ones_like = lambda t: _FakeTensor([1] * len(t.data), "long")
    torch.from_numpy = lambda a: _FakeTensor([], None)
    monkeypatch.setitem(sys.modules, "torch", torch)

    tr = types.ModuleType("transformers")
    tr.__version__ = "5.20.2"

    class BitsAndBytesConfig:
        def __init__(self, **kw): self.kw = kw

    class Model:
        config = types.SimpleNamespace(image_token_index=128010,
                                       image_seq_length=729)

        @classmethod
        def from_pretrained(cls, path, **kw):
            calls["model_path"] = path
            calls["model_kw"] = kw
            return cls()

        def eval(self): return self

        def generate(self, **kw):
            calls["generate"] = kw
            return _FakeOut([0] * 12)

    class Processor:
        tokenizer = None

        @classmethod
        def from_pretrained(cls, path, **kw):
            calls.setdefault("processor_paths", []).append(path)
            return cls()

        def apply_chat_template(self, conv, **kw):
            return "<|begin_of_text|>PROMPT<|image|>"

        def encode(self, text, **kw):
            return [1, 128010, 2]

        def decode(self, ids, **kw):
            return "a detailed caption"

    tr.BitsAndBytesConfig = BitsAndBytesConfig
    tr.LlavaForConditionalGeneration = Model
    tr.AutoProcessor = Processor
    tr.AutoTokenizer = Processor
    tr.AutoImageProcessor = Processor
    tr.LlavaProcessor = Processor
    monkeypatch.setitem(sys.modules, "transformers", tr)


class _FakeTensor:
    def __init__(self, data, dtype=None):
        self.data = data
        self.dtype = dtype
        self.shape = (1, len(data))
        self.calls = []

    def unsqueeze(self, n):
        return self

    def to(self, *args):
        self.calls.append(args)
        return self

    def __truediv__(self, other):
        return self


class _FakeOut:
    def __init__(self, tokens): self.tokens = tokens

    def __getitem__(self, i):
        return list(self.tokens) if isinstance(i, int) else self


def _stub_hub(monkeypatch):
    hub = types.ModuleType("huggingface_hub")
    hub.snapshot_download = lambda *a, **kw: (_ for _ in ()).throw(
        RuntimeError("IncompleteSnapshotError"))
    monkeypatch.setitem(sys.modules, "huggingface_hub", hub)


def _stub_tvf(monkeypatch, calls):
    tv = types.ModuleType("torchvision")
    trans = types.ModuleType("torchvision.transforms")
    fun = types.ModuleType("torchvision.transforms.functional")

    class TV:
        def unsqueeze(self, n): return self

        def __truediv__(self, other): return self

        def to(self, *a):
            calls.setdefault("pv_devices", []).append(a)
            return self

    fun.pil_to_tensor = lambda image: TV()
    fun.normalize = lambda t, mean, std: t
    trans.functional = fun
    tv.transforms = trans
    monkeypatch.setitem(sys.modules, "torchvision", tv)
    monkeypatch.setitem(sys.modules, "torchvision.transforms", trans)
    monkeypatch.setitem(sys.modules, "torchvision.transforms.functional", fun)


def test_load_model_nf4_uses_official_contract(monkeypatch, tmp_path):
    jc = load_worker()
    root = tmp_path / "hub"
    c = user_cache(root)
    monkeypatch.setenv("HF_HUB_CACHE", str(root))
    monkeypatch.delenv("HF_HOME", raising=False)
    calls: dict = {}
    _stub_transformers(monkeypatch, calls)
    _stub_hub(monkeypatch)

    w = jc.JoyCaptionWorker()
    w.model_id = "joycaption-alpha-two-nf4"
    w.manifest = {"hf_repo": JOY}
    out = w.load_model({})

    assert calls["model_path"] == str(c["nf4"])
    kw = calls["model_kw"]
    assert kw["device_map"] == 0, "官方：全 GPU，绝不 CPU offload 打包 4bit 权重"
    assert "max_memory" not in kw
    assert "quantization_config" not in kw, "config.json 已自带量化段"
    assert kw.get("dtype") == "bfloat16" or kw.get("torch_dtype") == "bfloat16"
    assert out["prequantized"] is True
    assert out["inference_mode"] == "nf4-native"
    assert out["native_dtype"] == "bfloat16"
    assert out["device_map"] == "0"
    assert w.inference_mode == "nf4-native" and w.dtype == "bfloat16"
    assert w.nf4_tokenizer is not None


def test_load_model_fp16_still_uses_online_quantization(monkeypatch, tmp_path):
    jc = load_worker()
    root = tmp_path / "hub"
    c = user_cache(root, jc_complete=True)
    # 主 repo 补齐 4 个分片 → 完整 FP16 权重，走在线量化
    monkeypatch.setenv("HF_HUB_CACHE", str(root))
    monkeypatch.delenv("HF_HOME", raising=False)
    calls: dict = {}
    _stub_transformers(monkeypatch, calls)
    hub = types.ModuleType("huggingface_hub")
    hub.snapshot_download = lambda *a, **kw: str(c["jc"])
    monkeypatch.setitem(sys.modules, "huggingface_hub", hub)

    w = jc.JoyCaptionWorker()
    w.manifest = {"hf_repo": JOY}
    out = w.load_model({})
    kw = calls["model_kw"]
    assert kw["device_map"] == "auto" and "quantization_config" in kw
    assert kw.get("dtype") == "float16" or kw.get("torch_dtype") == "float16"
    assert out["inference_mode"] == "fp16-online" and out["native_dtype"] == "float16"


# ---------------------------------------------------------------------------
# 3. 完整 NF4 infer_batch：官方手工输入路径
# ---------------------------------------------------------------------------

def test_nf4_infer_end_to_end(tmp_path, monkeypatch):
    from PIL import Image

    img = tmp_path / "pic.png"
    Image.new("RGB", (200, 100), (10, 20, 30)).save(img)

    jc = load_worker()
    calls: dict = {}
    _stub_transformers(monkeypatch, calls)
    _stub_tvf(monkeypatch, calls)

    tr = sys.modules["transformers"]

    class Proc(tr.AutoProcessor):
        pass

    w = jc.JoyCaptionWorker()
    w.torch = sys.modules["torch"]
    w.device = "cuda"
    w.dtype = "bfloat16"
    w.inference_mode = "nf4-native"
    w.processor = Proc()
    w.nf4_tokenizer = Proc()
    w.model = tr.LlavaForConditionalGeneration()
    w.manifest = {"defaults": {"system_prompt": "You are a helpful image captioner."}}

    res = w.infer_batch({"request_id": "r1", "inputs": [{"ref": str(img)}],
                         "params": {"user_prompt": "Write a detailed caption for this image."}})
    assert res["outputs"]["items"][0]["caption_en"] == "a detailed caption"
    g = calls["generate"]
    # 手工展开 image token：128010 连续 729 个
    ids = g["input_ids"].data
    assert ids == [1] + [128010] * 729 + [2]
    assert g["input_ids"].dtype == "long"
    assert "pixel_values" in g and "attention_mask" in g
    assert g["use_cache"] is True and g["suppress_tokens"] is None
    assert calls["pv_devices"][-1][0] == "cuda"
    # 关键回归：绝不再调用 AutoProcessor 的图像分支
    assert "processor_paths" not in calls or len(calls["processor_paths"]) == 0


def test_nf4_shape_error_gives_actionable_diagnosis(tmp_path, monkeypatch):
    """若真机仍报 mat1/mat2，错误必须带契约检查指引而不是裸 RuntimeError。"""
    from PIL import Image

    img = tmp_path / "pic.png"
    Image.new("RGB", (10, 10)).save(img)

    jc = load_worker()
    calls: dict = {}
    _stub_transformers(monkeypatch, calls)
    _stub_tvf(monkeypatch, calls)
    tr = sys.modules["transformers"]

    class BoomModel(tr.LlavaForConditionalGeneration):
        def generate(self, **kw):
            raise RuntimeError("mat1 and mat2 shapes cannot be multiplied "
                               "(1x1152 and 1x331776)")

    w = jc.JoyCaptionWorker()
    w.torch = sys.modules["torch"]
    w.device, w.dtype, w.inference_mode = "cuda", "bfloat16", "nf4-native"
    w.processor = tr.AutoProcessor()
    w.nf4_tokenizer = tr.AutoProcessor()
    w.model = BoomModel()
    try:
        w.infer_batch({"request_id": "r", "inputs": [{"ref": str(img)}], "params": {}})
    except Exception as e:
        msg = str(e)
        assert "4bit 权重未正确解包" in msg
        assert "vision_out_proj" in msg and "device_map=0" in msg and "bfloat16" in msg
        assert "1x331776" in msg
    else:
        raise AssertionError("应把形状错误转成带诊断的 WorkerFailure")
