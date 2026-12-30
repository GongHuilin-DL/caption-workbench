"""v9 回归：真机缓存干扰下的确定选源 + 完整权重自动替代 + 自检口径修正。

对应用户 v8 包真机反馈：
  - 2 个 pytest 失败（HF_HOME 真实缓存被 huggingface_hub 导入期常量带进来）
  - 缓存里真正完整的权重：florence-community/Florence-2-large (1.5G)、
    John6666/...-nf4 (5.6G)、fancyfeast/...-beta-one (16G)
  - 不完整的：microsoft/Florence-2-large (8.2M 残片)、
    fancyfeast/...-alpha-two (8.9M，缺 4 个分片)
  - install_check.py 误报：pyyaml/pillow 导入名错、旧 5 环境方案、权重只看目录存在
"""
import importlib.util
import json
import os
import subprocess
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
MODELS = ROOT / "models"
sys.path.insert(0, str(MODELS))

import compat.transformers_compat as tc  # noqa: E402


@pytest.fixture(autouse=True)
def clean_hub_env(monkeypatch, tmp_path):
    monkeypatch.delenv("HF_HOME", raising=False)
    monkeypatch.delenv("HUGGINGFACE_HUB_CACHE", raising=False)
    # v15：真机常带这两个路由变量，会污染 install_check 子进程的环境检查
    monkeypatch.delenv("CW_CONDA_ENV_OVERRIDE", raising=False)
    monkeypatch.delenv("CW_CONDA_ENV_MAP", raising=False)
    monkeypatch.setenv("HF_HUB_CACHE", str(tmp_path / "hub"))


def load_worker(model_dir: str):
    path = MODELS / model_dir / "worker.py"
    spec = importlib.util.spec_from_file_location(f"v9_{model_dir.replace('-', '_')}", path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def mk_snap(root: Path, repo: str, configs: list[str],
            weights_mb: dict[str, int] | None = None, cfg: dict | None = None,
            index_shards: list[str] | None = None, commit="deadbeef"):
    d = root / ("models--" + repo.replace("/", "--")) / "snapshots" / commit
    d.mkdir(parents=True, exist_ok=True)
    for f in configs:
        (d / f).write_text("{}")
    for name, mb in (weights_mb or {}).items():
        with open(d / name, "wb") as fh:
            fh.truncate(mb * 2**20)
    if cfg is not None:
        (d / "config.json").write_text(json.dumps(cfg))
    if index_shards:
        (d / "model.safetensors.index.json").write_text(json.dumps({
            "weight_map": {f"layer.{i}": s for i, s in enumerate(index_shards)}}))
    return d


FL_CFG = {"architectures": ["Florence2ForConditionalGeneration"],
          "model_type": "florence2", "image_token_id": 151655,
          "text_config": {"model_type": "bart"},
          "vision_config": {"model_type": "florence2"}}
JC_COMMON = ["config.json", "generation_config.json", "preprocessor_config.json",
             "tokenizer.json", "tokenizer_config.json", "special_tokens_map.json"]
SHARDS = [f"model-0000{i}-of-00004.safetensors" for i in range(1, 5)]
JOY = "fancyfeast/llama-joycaption-alpha-two-hf-llava"


def userlike_cache(root: Path) -> dict[str, Path]:
    """造一份与用户 /mnt/h/whisper-models/hub 同构的缓存（稀疏文件控制体积）。"""
    out: dict[str, Path] = {}
    out["legacy"] = mk_snap(root, "microsoft/Florence-2-large",
                            JC_COMMON + ["configuration_florence2.py", "modeling_florence2.py",
                                         "processing_florence2.py", "vocab.json"],
                            {"model.safetensors": 8})
    out["native"] = mk_snap(root, "florence-community/Florence-2-large",
                            JC_COMMON + ["processor_config.json"],
                            {"model.safetensors": 100}, FL_CFG)
    out["joy"] = mk_snap(root, JOY, JC_COMMON + ["processor_config.json"],
                         index_shards=SHARDS)
    out["nf4"] = mk_snap(root, "John6666/llama-joycaption-alpha-two-hf-llava-nf4",
                         JC_COMMON, {"model.safetensors": 100},
                         {"architectures": ["LlavaForConditionalGeneration"],
                          "model_type": "llava",
                          "quantization_config": {"quant_method": "bitsandbytes",
                                                  "load_in_4bit": True,
                                                  "bnb_4bit_quant_type": "nf4"}})
    out["beta"] = mk_snap(root, "fancyfeast/llama-joycaption-beta-one-hf-llava",
                          ["config.json", "preprocessor_config.json", "tokenizer.json"],
                          {"model-00001-of-00002.safetensors": 100,
                           "model-00002-of-00002.safetensors": 100})
    for key, repo in (("wd14", "SmilingWolf/wd-vit-tagger-v3"),
                      ("awq", "Qwen/Qwen2.5-VL-3B-Instruct-AWQ"),
                      ("fp16", "Qwen/Qwen2.5-VL-3B-Instruct")):
        out[key] = mk_snap(root, repo,
                           ["config.json", "preprocessor_config.json", "tokenizer_config.json"],
                           {"model.safetensors": 100})
    return out


# ---------------------------------------------------------------------------
# 1. v8 两个 pytest 失败的根因：hub constants 导入期固化
# ---------------------------------------------------------------------------

def test_resolve_passes_explicit_cache_dir(monkeypatch, tmp_path):
    calls: list = []
    hub = types.ModuleType("huggingface_hub")

    def rec(repo, **kw):
        calls.append(kw)
        return str(tmp_path)

    hub.snapshot_download = rec
    monkeypatch.setitem(sys.modules, "huggingface_hub", hub)
    assert tc.resolve_offline_snapshot("org/repo") == tmp_path
    assert calls[0]["cache_dir"] == str(tc.hub_roots()[0])
    assert calls[0]["local_files_only"] is True


def test_resolve_cache_dir_follows_monkeypatched_env(monkeypatch, tmp_path):
    """HF_HUB_CACHE 改了，snapshot_download 必须跟着改，不能读旧常量。"""
    calls: list = []
    hub = types.ModuleType("huggingface_hub")
    hub.snapshot_download = lambda repo, **kw: (calls.append(kw) or str(tmp_path))
    monkeypatch.setitem(sys.modules, "huggingface_hub", hub)
    monkeypatch.setenv("HF_HUB_CACHE", str(tmp_path / "custom"))
    tc.resolve_offline_snapshot("org/repo")
    assert calls[0]["cache_dir"] == str((tmp_path / "custom").resolve())


def test_resolve_does_not_leak_real_hf_home(monkeypatch, tmp_path):
    """真机 HF_HOME 含真实快照时，也不能让 snapshot_download 把它带回来。"""
    home = tmp_path / "fake-home"
    mk_snap(home / "hub", "microsoft/Florence-2-large",
            ["config.json", "preprocessor_config.json"], {"model.safetensors": 100})
    monkeypatch.setenv("HF_HOME", str(home))
    monkeypatch.setenv("HF_HUB_CACHE", str(tmp_path / "hub"))
    calls: list = []
    hub = types.ModuleType("huggingface_hub")
    hub.snapshot_download = lambda repo, **kw: (calls.append(kw) or (_ for _ in ()).throw(
        RuntimeError("snapshot not in cache")))
    monkeypatch.setitem(sys.modules, "huggingface_hub", hub)
    out = tc.resolve_offline_snapshot("microsoft/Florence-2-large")
    # 关键是 snapshot_download 只用我们指定的根，不再读导入期固化的真实缓存
    assert calls[0]["cache_dir"] == str((tmp_path / "hub").resolve())
    # 它失败后由本地扫描兜底，命中 HF_HOME 下那份合法快照是预期行为
    assert str(out).startswith(str(home / "hub"))


# ---------------------------------------------------------------------------
# 2. 体积校验：8.2M 的 microsoft 残片不再算"齐全"
# ---------------------------------------------------------------------------

def test_min_weight_bytes_flags_residual(tmp_path):
    mk_snap(tmp_path, "microsoft/Florence-2-large", ["config.json"],
            {"model.safetensors": 8})
    d = next((tmp_path / "models--microsoft--Florence-2-large" / "snapshots").iterdir())
    assert tc.snapshot_weight_issues(d)["complete"] is True       # 兼容旧行为
    w = tc.snapshot_weight_issues(d, 64 * 2**20)
    assert w["complete"] is False and w["all_tiny"] is True
    assert w["tiny"] == ["model.safetensors"]
    assert tc.snapshot_health("x/y", d, 64 * 2**20)["usable"] is False


def test_min_weight_bytes_keeps_real_weights(tmp_path):
    mk_snap(tmp_path, "florence-community/Florence-2-large", ["config.json"],
            {"model.safetensors": 100})
    d = next((tmp_path / "models--florence-community--Florence-2-large" / "snapshots").iterdir())
    assert tc.snapshot_weight_issues(d, 64 * 2**20)["complete"] is True
    assert tc.snapshot_health("x/y", d, 64 * 2**20)["usable"] is True


def test_effective_sources_on_userlike_cache(monkeypatch, tmp_path):
    root = tmp_path / "hub"
    c = userlike_cache(root)
    monkeypatch.setenv("HF_HUB_CACHE", str(root))
    s = tc.effective_weight_sources(64 * 2**20)
    assert s["effective"]["florence-2-large"] == "florence2-native"
    assert s["effective"]["joycaption-alpha-two-nf4"] == "joycaption-nf4"
    assert s["florence2-native"]["path"] == str(c["native"])
    assert s["florence2-legacy"]["usable"] is False   # 8MB 残片
    assert s["joycaption"]["usable"] is False         # 缺 4 个分片
    assert s["joycaption-nf4"]["usable"] is True
    assert s["joycaption-beta-one"]["usable"] is True


# ---------------------------------------------------------------------------
# 3. worker 实际选源
# ---------------------------------------------------------------------------

def test_florence_worker_picks_native_on_real_home(monkeypatch, tmp_path):
    fl = load_worker("florence-2-large")
    home = tmp_path / "fake-home"
    c = userlike_cache(home / "hub")
    monkeypatch.setenv("HF_HOME", str(home))
    monkeypatch.setenv("HF_HUB_CACHE", str(tmp_path / "hub"))
    src, kind, _ = fl._pick_florence_source("microsoft/Florence-2-large", None, 5)
    assert kind == "native" and src == c["native"]
    assert src != c["legacy"]


def test_joycaption_worker_auto_uses_nf4(monkeypatch, tmp_path):
    jc = load_worker("joycaption-alpha-two-nf4")
    home = tmp_path / "fake-home"
    c = userlike_cache(home / "hub")
    monkeypatch.setenv("HF_HOME", str(home))
    monkeypatch.setenv("HF_HUB_CACHE", str(tmp_path / "hub"))
    src, source, auto_alt = jc._resolve_source(JOY, None)
    assert src == c["nf4"] and auto_alt is True
    assert "offline-alt" in source
    assert jc._prequantized(src) is True
    assert jc._prequantized(c["legacy"]) is False


def test_joycaption_alt_keyword_excludes_beta_one(monkeypatch, tmp_path):
    jc = load_worker("joycaption-alpha-two-nf4")
    root = tmp_path / "hub"
    c = userlike_cache(root)
    monkeypatch.setenv("HF_HUB_CACHE", str(root))
    alts = tc.find_alt_snapshots(JOY, jc.ALT_KEYWORD)
    paths = [a["path"] for a in alts]
    assert str(c["nf4"]) in paths
    assert str(c["beta"]) not in paths


def test_joycaption_model_path_override_wins(monkeypatch, tmp_path):
    jc = load_worker("joycaption-alpha-two-nf4")
    c = userlike_cache(tmp_path / "hub")
    src, source, auto_alt = jc._resolve_source(JOY, str(c["beta"]))
    assert src == c["beta"] and auto_alt is False and "offline:" in source


# ---------------------------------------------------------------------------
# 4. 自检 / 安装向导 / deps 面板
# ---------------------------------------------------------------------------

def test_check_snapshots_reports_effective_sources_and_succeeds(monkeypatch, tmp_path):
    root = tmp_path / "hub"
    c = userlike_cache(root)
    env = dict(os.environ)
    env["HF_HUB_CACHE"] = str(root)
    env.pop("HF_HOME", None)
    env.pop("HUGGINGFACE_HUB_CACHE", None)
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "check_snapshots.py")],
                       capture_output=True, text=True, env=env)
    assert r.returncode == 0
    assert "程序实际使用的权重源" in r.stdout
    assert "[florence2-native]" in r.stdout and str(c["native"]) in r.stdout
    assert "[joycaption-nf4]" in r.stdout and str(c["nf4"]) in r.stdout
    assert "真缺权重分片" in r.stdout           # 主 repo 仍如实报缺件
    assert "权重文件疑似残片" in r.stdout       # 8MB legacy 残片
    assert "自动选源已全部命中替代快照" in r.stdout


def test_install_check_uses_import_names_and_effective_sources(monkeypatch, tmp_path):
    """造一份假 conda/nvidia-smi，让自检在模拟真机上真正跑到"全部就绪"。"""
    root = tmp_path / "hub"
    c = userlike_cache(root)
    base = tmp_path / "miniforge3"
    (base / "bin").mkdir(parents=True)
    (base / "envs" / "vision_models" / "bin").mkdir(parents=True)
    (base / "envs" / "cw-awq" / "bin").mkdir(parents=True)   # v18：manifest 权威源
    conda = base / "bin" / "conda"
    conda.write_text("#!/bin/sh\n")
    conda.chmod(0o755)
    py = base / "envs" / "vision_models" / "bin" / "python"
    py.write_text("#!/bin/sh\n")
    py.chmod(0o755)
    py2 = base / "envs" / "cw-awq" / "bin" / "python"
    py2.write_text("#!/bin/sh\n")
    py2.chmod(0o755)
    smi = base / "bin" / "nvidia-smi"
    smi.write_text("#!/bin/sh\necho 'NVIDIA GeForce RTX 4070 Laptop GPU, 8188 MiB'\n")
    smi.chmod(0o755)
    env = dict(os.environ)
    env.update({
        "HF_HUB_CACHE": str(root),
        "CONDA_EXE": str(conda),
        "CONDA_DEFAULT_ENV": "vision_models",
        "PATH": f"{base / 'bin'}:{env.get('PATH', '')}",
    })
    env.pop("HF_HOME", None)
    env.pop("HUGGINGFACE_HUB_CACHE", None)
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "install_check.py")],
                       capture_output=True, text=True, env=env)
    assert r.returncode == 0, r.stdout
    assert "全部就绪" in r.stdout
    assert "[OK ] 服务依赖 pyyaml" in r.stdout
    assert "[OK ] 服务依赖 pillow" in r.stdout
    assert "cw-florence2" not in r.stdout           # 不再要求旧 5 环境
    assert "qwen25-vl-3b-awq → cw-awq" in r.stdout  # v18：manifest 权威源
    assert "florence-community/Florence-2-large" in r.stdout
    assert str(c["nf4"]) in r.stdout


def test_system_deps_reports_effective_sources(monkeypatch, tmp_path):
    import asyncio

    from app.api.system import system_deps

    root = tmp_path / "hub"
    userlike_cache(root)
    monkeypatch.setenv("HF_HUB_CACHE", str(root))
    d = asyncio.run(system_deps())
    eff = d["weights_detail"]["effective"]
    assert eff["florence-2-large"] == "florence2-native"
    assert eff["joycaption-alpha-two-nf4"] == "joycaption-nf4"
    assert d["weights_detail"]["sources"]["florence2-legacy"]["usable"] is False


def test_download_script_offers_real_complete_repos():
    src = (ROOT / "scripts" / "download_models.py").read_text()
    assert "joycaption-nf4" in src and "joycaption-beta-one" in src
    assert "florence2-native" in src
