"""v10 回归：预量化 NF4 仓库的 processor 配置分离与重复量化警告。

对应用户 v9 包真机反馈（除 joycaption 外 4 个模型全部正常）：
  - NF4 快照 ad32eb70... 有权重分片 + tokenizer 三件套，但**没有
    preprocessor_config.json / processor_config.json**，模型权重加载成功
    （743/743）后 AutoProcessor 报
    "Can't load image processor for '...-nf4/snapshots/...'"
  - 主 repo de9952a6... 只有 8.9M、缺 4 个权重分片，但 processor 配置齐全
  - 另有 UserWarning：预量化 config.json 已带 quantization_config，
    v9 仍显式传一份被 transformers 忽略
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

JOY = "fancyfeast/llama-joycaption-alpha-two-hf-llava"
NF4_REPO = "John6666/llama-joycaption-alpha-two-hf-llava-nf4"


@pytest.fixture(autouse=True)
def clean_hub_env(monkeypatch, tmp_path):
    monkeypatch.delenv("HF_HOME", raising=False)
    monkeypatch.delenv("HUGGINGFACE_HUB_CACHE", raising=False)
    monkeypatch.setenv("HF_HUB_CACHE", str(tmp_path / "hub"))


def load_worker():
    path = MODELS / "joycaption-alpha-two-nf4" / "worker.py"
    spec = importlib.util.spec_from_file_location("v10_joycaption", path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def mk_snap(root: Path, repo: str, files: list[str],
            weights: dict[str, int] | None = None, cfg: dict | None = None,
            index_shards: list[str] | None = None, commit="deadbeef"):
    d = root / ("models--" + repo.replace("/", "--")) / "snapshots" / commit
    d.mkdir(parents=True, exist_ok=True)
    for f in files:
        (d / f).write_text("{}")
    for name, mb in (weights or {}).items():
        with open(d / name, "wb") as fh:
            fh.truncate(mb * 2**20)
    if cfg is not None:
        (d / "config.json").write_text(json.dumps(cfg))
    if index_shards:
        (d / "model.safetensors.index.json").write_text(json.dumps({
            "weight_map": {f"l.{i}": s for i, s in enumerate(index_shards)}}))
    return d


SHARDS4 = [f"model-0000{i}-of-00004.safetensors" for i in range(1, 5)]
SHARDS2 = [f"model-0000{i}-of-00002.safetensors" for i in range(1, 3)]
JC_FILES = ["config.json", "generation_config.json", "preprocessor_config.json",
            "processor_config.json", "special_tokens_map.json", "tokenizer.json",
            "tokenizer_config.json"]
NF4_FILES = [".gitattributes", "LLAMA_LICENSE", "LLAMA_USE_POLICY.md", "README.md",
             "special_tokens_map.json", "tokenizer.json", "tokenizer_config.json"]
QUANT_CFG = {"architectures": ["LlavaForConditionalGeneration"], "model_type": "llava",
             "quantization_config": {"quant_method": "bitsandbytes",
                                     "load_in_4bit": True,
                                     "bnb_4bit_quant_type": "nf4"}}


def user_cache(root: Path) -> dict[str, Path]:
    """精确复现用户缓存：主 repo 缺 4 分片但有 processor；NF4 有权重无 processor。"""
    return {
        "jc": mk_snap(root, JOY, JC_FILES, index_shards=SHARDS4,
                      cfg={"architectures": ["LlavaForConditionalGeneration"],
                           "model_type": "llava"}),
        "nf4": mk_snap(root, NF4_REPO, NF4_FILES,
                       weights={s: 100 for s in SHARDS2}, cfg=QUANT_CFG,
                       index_shards=SHARDS2),
    }


# ---------------------------------------------------------------------------
# 1. compat：processor 来源解析
# ---------------------------------------------------------------------------

def test_nf4_snapshot_has_no_processor_config(monkeypatch, tmp_path):
    root = tmp_path / "hub"
    c = user_cache(root)
    monkeypatch.setenv("HF_HUB_CACHE", str(root))
    assert tc.has_processor_files(c["nf4"]) is False
    assert tc.has_processor_files(c["jc"]) is True
    assert tc.snapshot_weight_issues(c["nf4"])["complete"] is True
    assert tc.snapshot_weight_issues(c["jc"])["complete"] is False


def test_resolve_processor_source_prefers_primary_repo(monkeypatch, tmp_path):
    root = tmp_path / "hub"
    c = user_cache(root)
    monkeypatch.setenv("HF_HUB_CACHE", str(root))
    assert tc.resolve_processor_source(JOY, c["nf4"]) == c["jc"]
    assert tc.resolve_processor_source(JOY, c["jc"]) == c["jc"]


def test_best_snapshot_reports_processor_source(monkeypatch, tmp_path):
    root = tmp_path / "hub"
    c = user_cache(root)
    monkeypatch.setenv("HF_HUB_CACHE", str(root))
    r = tc.best_snapshot(NF4_REPO, 64 * 2**20)
    assert r["usable"] is True
    assert r["processor_ready"] is False
    assert r["processor_source"] == str(c["jc"])


def test_effective_sources_keep_nf4_usable(monkeypatch, tmp_path):
    root = tmp_path / "hub"
    c = user_cache(root)
    monkeypatch.setenv("HF_HUB_CACHE", str(root))
    s = tc.effective_weight_sources(64 * 2**20)
    assert s["effective"]["joycaption-alpha-two-nf4"] == "joycaption-nf4"
    assert s["joycaption-nf4"]["processor_source"] == str(c["jc"])


# ---------------------------------------------------------------------------
# 2. worker：processor 目录与权重目录分离
# ---------------------------------------------------------------------------

def test_resolve_processor_src_uses_primary_repo(monkeypatch, tmp_path):
    jc = load_worker()
    root = tmp_path / "hub"
    c = user_cache(root)
    monkeypatch.setenv("HF_HUB_CACHE", str(root))
    assert jc._resolve_processor_src(JOY, c["nf4"]) == c["jc"]


def test_resolve_processor_src_missing_gives_actionable_error(monkeypatch, tmp_path):
    jc = load_worker()
    root = tmp_path / "hub"
    c = user_cache(root)
    # 去掉主 repo 的 processor 配置，且没有任何其它 repo 能补
    (c["jc"] / "preprocessor_config.json").unlink()
    monkeypatch.setenv("HF_HUB_CACHE", str(root))
    with pytest.raises(Exception) as ei:
        jc._resolve_processor_src(JOY, c["nf4"])
    msg = str(ei.value)
    assert "processor 配置" in msg
    assert "preprocessor_config.json" in msg
    assert "check_snapshots.py" in msg
    assert "model.safetensors.index.json" in msg   # 列出权重目录现有文件


def test_prequantized_detects_nf4_config(monkeypatch, tmp_path):
    jc = load_worker()
    root = tmp_path / "hub"
    c = user_cache(root)
    assert jc._prequantized(c["nf4"]) is True
    assert jc._prequantized(c["jc"]) is False


# ---------------------------------------------------------------------------
# 3. 完整 load_model：stub transformers 验证调用契约
# ---------------------------------------------------------------------------

def _stub_torch_transformers(monkeypatch, calls: dict):
    torch = types.ModuleType("torch")
    torch.float16 = "float16"
    torch.bfloat16 = "bfloat16"   # v13：预量化 NF4 的原生 dtype
    torch.__version__ = "2.6.0+cu124"
    cuda = types.SimpleNamespace(
        is_available=lambda: True,
        reset_peak_memory_stats=lambda: None,
        memory_allocated=lambda: 1024 * 2**20,
        max_memory_allocated=lambda: 2048 * 2**20,
    )
    torch.cuda = cuda
    torch.manual_seed = lambda x: None
    monkeypatch.setitem(sys.modules, "torch", torch)

    tr = types.ModuleType("transformers")
    tr.__version__ = "5.20.2"

    class BitsAndBytesConfig:
        def __init__(self, **kw):
            self.kw = kw

    class Model:
        @classmethod
        def from_pretrained(cls, path, **kw):
            calls["model_path"] = path
            calls["model_kw"] = kw
            return cls()

        def eval(self):
            return self

    class Processor:
        @classmethod
        def from_pretrained(cls, path, **kw):
            calls["processor_path"] = path
            calls["processor_kw"] = kw
            return cls()

    class LlavaProcessorStub:
        def __init__(self, **kw):
            self.kw = kw

    tr.BitsAndBytesConfig = BitsAndBytesConfig
    tr.LlavaForConditionalGeneration = Model
    tr.AutoProcessor = Processor
    tr.AutoTokenizer = Processor
    tr.AutoImageProcessor = Processor
    tr.LlavaProcessor = LlavaProcessorStub
    monkeypatch.setitem(sys.modules, "transformers", tr)


def _stub_hub_download(monkeypatch, boom: Exception):
    hub = types.ModuleType("huggingface_hub")
    hub.snapshot_download = lambda *a, **kw: (_ for _ in ()).throw(boom)
    monkeypatch.setitem(sys.modules, "huggingface_hub", hub)


def test_load_model_uses_separate_processor_and_no_quantization_config(monkeypatch, tmp_path):
    """端到端：权重从 NF4、processor 从主 repo，且不重复传 quantization_config。"""
    jc = load_worker()
    root = tmp_path / "hub"
    c = user_cache(root)
    monkeypatch.setenv("HF_HUB_CACHE", str(root))
    calls: dict = {}
    _stub_torch_transformers(monkeypatch, calls)
    _stub_hub_download(monkeypatch, RuntimeError("IncompleteSnapshotError"))

    w = jc.JoyCaptionWorker()
    w.model_id = "joycaption-alpha-two-nf4"
    w.manifest = {"hf_repo": JOY}
    out = w.load_model({})

    assert calls["model_path"] == str(c["nf4"])
    assert calls["processor_path"] == str(c["jc"])
    assert calls["processor_kw"].get("local_files_only") is True
    # 预量化 config.json 已带量化段 → 不再显式传，消除 UserWarning
    assert "quantization_config" not in calls["model_kw"]
    assert out["prequantized"] is True
    assert out["auto_alt"] is True
    assert out["processor_path"] == str(c["jc"])
    assert out["processor_from_weights"] is False
    assert out["processor_ready"] is False
    assert "offline-alt" in out["load_source"]


def test_load_model_online_quantization_path_still_passes_bnb(monkeypatch, tmp_path):
    """FP16 主 repo 若权重完整，仍应显式传 quantization_config 做在线量化。"""
    jc = load_worker()
    root = tmp_path / "hub"
    c = user_cache(root)
    # 把主 repo 的 4 个分片补齐，使其成为完整 FP16 权重
    for s in SHARDS4:
        with open(c["jc"] / s, "wb") as fh:
            fh.truncate(100 * 2**20)
    monkeypatch.setenv("HF_HUB_CACHE", str(root))
    calls: dict = {}
    _stub_torch_transformers(monkeypatch, calls)
    _stub_hub_download(monkeypatch, RuntimeError("IncompleteSnapshotError"))

    w = jc.JoyCaptionWorker()
    w.manifest = {"hf_repo": JOY}
    out = w.load_model({})
    assert calls["model_path"] == str(c["jc"])
    assert calls["processor_path"] == str(c["jc"])
    assert "quantization_config" in calls["model_kw"]
    assert out["prequantized"] is False
    assert out["processor_from_weights"] is True


def test_load_processor_falls_back_to_manual_composition(monkeypatch, tmp_path):
    """AutoProcessor 失败时手工组合 LlavaProcessor，不再直接 503。"""
    jc = load_worker()
    p = tmp_path / "proc"
    p.mkdir()
    calls: dict = {}
    _stub_torch_transformers(monkeypatch, calls)

    tr = sys.modules["transformers"]

    class BoomProcessor:
        @classmethod
        def from_pretrained(cls, path, **kw):
            raise OSError("Can't load image processor")

    tr.AutoProcessor = BoomProcessor
    proc = jc._load_processor(p)
    assert isinstance(proc, tr.LlavaProcessor)
    assert "tokenizer" in proc.kw and "image_processor" in proc.kw
    assert calls["processor_path"] == str(p)
