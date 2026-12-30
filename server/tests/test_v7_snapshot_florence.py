"""v7 回归：快照权重完整性（自检假阳性）、legacy/native Florence 判定与诊断。

对应用户 v6 实测：
  - joycaption 主 repo 只有 index.json、4 个权重分片全缺，check_snapshots 却报
    "✓ 关键文件齐全 / 全部关键文件齐全，可离线加载" → 假阳性
  - florence-2-large 用 microsoft 旧 trust_remote_code 权重 + transformers 5.20.2
    → LOAD REPORT 三个 tied embeddings MISSING + attention mask 尺寸冲突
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
def isolated_hub_env(monkeypatch, tmp_path):
    """隔离真机上的 HF_HOME / 自定义缓存根。

    v7 用例在生成环境全绿、真机挂 4 个，根因之一是用户环境里的
    HF_HOME=/mnt/h/whisper-models 带大量真实模型快照，被 hub_roots() 一并
    扫进候选。测试必须只看自己 tmp_path 造的缓存。
    """
    monkeypatch.delenv("HF_HOME", raising=False)
    monkeypatch.delenv("HUGGINGFACE_HUB_CACHE", raising=False)
    monkeypatch.setenv("HF_HUB_CACHE", str(tmp_path / "hub"))


def load_worker(model_dir: str):
    path = MODELS / model_dir / "worker.py"
    spec = importlib.util.spec_from_file_location(f"v7_{model_dir.replace('-', '_')}", path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def make_repo_cache(root: Path, repo: str, files: list[str], commit="abc123"):
    snap = root / ("models--" + repo.replace("/", "--")) / "snapshots" / commit
    snap.mkdir(parents=True, exist_ok=True)
    for f in files:
        (snap / f).write_text("{}")
    return snap


def write_florence_config(snap: Path):
    """模拟官方转换版 config.json 的关键字段（florence_config_matches 依据）。"""
    (snap / "config.json").write_text(json.dumps({
        "architectures": ["Florence2ForConditionalGeneration"],
        "model_type": "florence2",
        "image_token_id": 151655,
        "text_config": {"model_type": "bart"},
        "vision_config": {"model_type": "florence2"},
    }))


JOY = "fancyfeast/llama-joycaption-alpha-two-hf-llava"
JOY_CONFIGS = ["config.json", "preprocessor_config.json", "tokenizer_config.json",
               "chat_template.json", "special_tokens_map.json", "tokenizer.json"]
SHARDS = [f"model-0000{i}-of-00004.safetensors" for i in range(1, 5)]


def joy_index(snap: Path):
    (snap / "model.safetensors.index.json").write_text(json.dumps({
        "weight_map": {f"layer.{i}": f for i, f in enumerate(SHARDS)}}))


# ---------------------------------------------------------------------------
# 1. 权重分片完整性
# ---------------------------------------------------------------------------

def test_weight_issues_only_index_no_shards(tmp_path):
    joy_index(tmp_path)
    w = tc.snapshot_weight_issues(tmp_path)
    assert w["has_index"] is True
    assert w["has_weights"] is False
    assert w["complete"] is False
    assert w["missing"] == sorted(SHARDS)


def test_weight_issues_partial_shards(tmp_path):
    joy_index(tmp_path)
    (tmp_path / SHARDS[0]).write_bytes(b"x")
    (tmp_path / SHARDS[2]).write_bytes(b"x")
    w = tc.snapshot_weight_issues(tmp_path)
    assert w["complete"] is False
    assert set(w["missing"]) == {SHARDS[1], SHARDS[3]}
    assert len(w["weights"]) == 2


def test_weight_issues_all_shards(tmp_path):
    joy_index(tmp_path)
    for f in SHARDS:
        (tmp_path / f).write_bytes(b"x")
    w = tc.snapshot_weight_issues(tmp_path)
    assert w["complete"] is True and w["missing"] == []


def test_weight_issues_single_file_no_index(tmp_path):
    (tmp_path / "model.safetensors").write_bytes(b"x")
    w = tc.snapshot_weight_issues(tmp_path)
    assert w["complete"] is True and w["has_index"] is False


def test_weight_issues_empty_dir_is_incomplete(tmp_path):
    assert tc.snapshot_weight_issues(tmp_path)["complete"] is False
    assert tc.snapshot_weight_issues(tmp_path / "not-exist")["complete"] is False


def test_snapshot_health_no_longer_false_positive(tmp_path, monkeypatch):
    """v6 假阳性：配置文件齐全但权重 0 个仍报 usable=True。"""
    snap = make_repo_cache(tmp_path / "hub", JOY, JOY_CONFIGS)
    joy_index(snap)
    h = tc.snapshot_health(JOY, snap)
    assert h["has_config"] is True and h["has_weights"] is False
    assert h["usable"] is False
    assert h["weight_issues"]["missing"] == sorted(SHARDS)


# ---------------------------------------------------------------------------
# 2. Florence 格式判定与替代快照发现
# ---------------------------------------------------------------------------

def test_florence_snapshot_kind_legacy(tmp_path):
    d = make_repo_cache(tmp_path / "hub", "microsoft/Florence-2-large",
                        ["config.json", "pytorch_model.bin", "modeling_florence2.py"])
    assert tc.florence_snapshot_kind(d) == "legacy"


def test_florence_snapshot_kind_native(tmp_path):
    d = make_repo_cache(tmp_path / "hub", "florence-community/Florence-2-large",
                        ["config.json", "model.safetensors", "preprocessor_config.json"])
    assert tc.florence_snapshot_kind(d) == "native"


def test_florence_snapshot_kind_unknown(tmp_path):
    assert tc.florence_snapshot_kind(tmp_path) == "unknown"


def test_find_alt_snapshots_finds_pre_quantized_or_native(tmp_path, monkeypatch):
    root = tmp_path / "hub"
    bad = make_repo_cache(root, JOY, JOY_CONFIGS)
    joy_index(bad)
    good = make_repo_cache(root, "John6666/llama-joycaption-alpha-two-hf-llava-nf4",
                          JOY_CONFIGS + ["model.safetensors"])
    monkeypatch.setenv("HF_HUB_CACHE", str(root))
    alts = tc.find_alt_snapshots(JOY, "joycaption")
    paths = [a["path"] for a in alts]
    assert str(good) in paths
    assert str(bad) not in paths          # 自己的 repo 不算替代
    assert any(a["usable"] for a in alts)


def test_resolve_snapshot_reports_real_missing_shards_and_alt(tmp_path, monkeypatch):
    root = tmp_path / "hub"
    bad = make_repo_cache(root, JOY, JOY_CONFIGS)
    joy_index(bad)
    good = make_repo_cache(root, "John6666/llama-joycaption-alpha-two-hf-llava-nf4",
                          JOY_CONFIGS + ["model.safetensors"])
    monkeypatch.setenv("HF_HUB_CACHE", str(root))
    hub = types.ModuleType("huggingface_hub")
    hub.snapshot_download = lambda *a, **kw: (_ for _ in ()).throw(
        RuntimeError("IncompleteSnapshotError: 4 file(s) are missing"))
    monkeypatch.setitem(sys.modules, "huggingface_hub", hub)
    with pytest.raises(RuntimeError) as ei:
        tc.resolve_offline_snapshot(
            JOY, require_files=["config.json", "preprocessor_config.json"])
    msg = str(ei.value)
    assert "真缺权重分片" in msg
    assert "model-00001-of-00004.safetensors" in msg
    assert "不是缺 LICENSE/README" in msg
    assert str(good) in msg              # 自动给出可填 model_path 的替代快照


# ---------------------------------------------------------------------------
# 3. Florence worker 的 legacy/native 选择
# ---------------------------------------------------------------------------

def test_pick_florence_source_prefers_native_on_v5(tmp_path, monkeypatch):
    fl = load_worker("florence-2-large")
    root = tmp_path / "hub"
    legacy = make_repo_cache(root, "microsoft/Florence-2-large",
                             ["config.json", "pytorch_model.bin", "modeling_florence2.py"])
    native = make_repo_cache(root, "florence-community/Florence-2-large",
                             ["config.json", "model.safetensors", "preprocessor_config.json"])
    write_florence_config(native)
    monkeypatch.setenv("HF_HUB_CACHE", str(root))
    src, kind, _ = fl._pick_florence_source("microsoft/Florence-2-large", None, 5)
    assert src == native and kind == "native"
    assert src != legacy


def test_pick_florence_source_legacy_on_v5_gives_actionable_error(tmp_path, monkeypatch):
    fl = load_worker("florence-2-large")
    root = tmp_path / "hub"
    make_repo_cache(root, "microsoft/Florence-2-large",
                    ["config.json", "pytorch_model.bin", "modeling_florence2.py"])
    monkeypatch.setenv("HF_HUB_CACHE", str(root))
    with pytest.raises(Exception) as ei:
        fl._pick_florence_source("microsoft/Florence-2-large", None, 5)
    msg = str(ei.value)
    assert "florence2-native" in msg and "model_path" in msg
    assert "transformers>=5" in msg or "Attention mask" in msg


def test_pick_florence_source_legacy_ok_on_v4(tmp_path, monkeypatch):
    fl = load_worker("florence-2-large")
    root = tmp_path / "hub"
    legacy = make_repo_cache(root, "microsoft/Florence-2-large",
                             ["config.json", "pytorch_model.bin", "modeling_florence2.py"])
    monkeypatch.setenv("HF_HUB_CACHE", str(root))
    src, kind, _ = fl._pick_florence_source("microsoft/Florence-2-large", None, 4)
    assert src == legacy and kind == "legacy"


def test_pick_florence_source_model_path_override(tmp_path, monkeypatch):
    fl = load_worker("florence-2-large")
    native = tmp_path / "my-native"
    native.mkdir()
    for f in ("config.json", "model.safetensors", "preprocessor_config.json"):
        (native / f).write_text("{}")
    write_florence_config(native)
    src, kind, note = fl._pick_florence_source("microsoft/Florence-2-large", str(native), 5)
    assert src == native and kind == "native" and "model_path" in note


# ---------------------------------------------------------------------------
# 4. JoyCaption 加载前权重检查
# ---------------------------------------------------------------------------

def test_joycaption_weight_check_reports_shards_and_alt(tmp_path, monkeypatch):
    jc = load_worker("joycaption-alpha-two-nf4")
    root = tmp_path / "hub"
    bad = make_repo_cache(root, JOY, JOY_CONFIGS)
    joy_index(bad)
    good = make_repo_cache(root, "John6666/llama-joycaption-alpha-two-hf-llava-nf4",
                          JOY_CONFIGS + ["model.safetensors"])
    monkeypatch.setenv("HF_HUB_CACHE", str(root))
    with pytest.raises(Exception) as ei:
        jc._require_complete_weights(bad, JOY)
    msg = str(ei.value)
    assert "缺权重分片" in msg and "model-00001-of-00004.safetensors" in msg
    assert str(good) in msg
    # 完整目录不抛
    jc._require_complete_weights(good, JOY)


# ---------------------------------------------------------------------------
# 5. 自检脚本端到端：不再假阳性
# ---------------------------------------------------------------------------

def test_check_snapshots_flags_missing_shards(tmp_path):
    root = tmp_path / "hub"
    bad = make_repo_cache(root, JOY, JOY_CONFIGS)
    joy_index(bad)
    env = dict(os.environ)
    env["HF_HUB_CACHE"] = str(root)
    env.pop("HF_HOME", None)
    env.pop("HUGGINGFACE_HUB_CACHE", None)
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "check_snapshots.py")],
                       capture_output=True, text=True, env=env)
    assert "真缺权重分片" in r.stdout
    assert "model-00001-of-00004.safetensors" in r.stdout
    assert "全部关键配置与权重齐全" not in r.stdout
    assert r.returncode == 1


def test_check_snapshots_flags_legacy_florence(tmp_path):
    root = tmp_path / "hub"
    make_repo_cache(root, "microsoft/Florence-2-large",
                    ["config.json", "pytorch_model.bin", "modeling_florence2.py"])
    env = dict(os.environ)
    env["HF_HUB_CACHE"] = str(root)
    env.pop("HF_HOME", None)
    env.pop("HUGGINGFACE_HUB_CACHE", None)
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "check_snapshots.py")],
                       capture_output=True, text=True, env=env)
    assert "格式：legacy" in r.stdout
    assert "florence2-native" in r.stdout


# ---------------------------------------------------------------------------
# 6. 交付物契约
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# 7. v8：真机缓存干扰下的严格匹配（4 个 pytest 失败的根因）
# ---------------------------------------------------------------------------

def test_find_alt_snapshots_strict_and_match_excludes_unrelated(tmp_path, monkeypatch):
    """v7 用 any("florence","large") 会把 clip-vit-large-patch14 也算候选。"""
    root = tmp_path / "hub"
    noise = make_repo_cache(root, "openai/clip-vit-large-patch14",
                            ["config.json", "model.safetensors"])
    good = make_repo_cache(root, "florence-community/Florence-2-large",
                           ["config.json", "model.safetensors", "preprocessor_config.json"])
    write_florence_config(good)
    monkeypatch.setenv("HF_HUB_CACHE", str(root))
    alts = tc.find_alt_snapshots("microsoft/Florence-2-large", "Florence-2-large")
    paths = [a["path"] for a in alts]
    assert str(good) in paths
    assert str(noise) not in paths


def test_florence_config_matches_rejects_unrelated_config(tmp_path):
    d = tmp_path / "cfg"
    d.mkdir()
    (d / "config.json").write_text(json.dumps({
        "architectures": ["Florence2ForConditionalGeneration"],
        "model_type": "florence2", "text_config": {"model_type": "bart"}}))
    assert tc.florence_config_matches(d) is True
    (d / "config.json").write_text(json.dumps({
        "architectures": ["CLIPModel"], "model_type": "clip"}))
    assert tc.florence_config_matches(d) is False
    (d / "config.json").unlink()
    assert tc.florence_config_matches(d) is False


def test_pick_florence_ignores_unrelated_alt_even_with_hf_home(tmp_path, monkeypatch):
    """显式模拟真机：HF_HOME 指向含干扰模型的缓存，v5 仍应报 legacy 诊断。"""
    fl = load_worker("florence-2-large")
    fake_home = tmp_path / "fake-home" / "hub"
    noise = make_repo_cache(fake_home, "openai/clip-vit-large-patch14",
                            ["config.json", "model.safetensors"])
    (noise / "config.json").write_text(json.dumps({
        "architectures": ["CLIPModel"], "model_type": "clip"}))
    root = tmp_path / "hub"
    legacy = make_repo_cache(root, "microsoft/Florence-2-large",
                             ["config.json", "pytorch_model.bin", "modeling_florence2.py"])
    monkeypatch.setenv("HF_HOME", str(tmp_path / "fake-home"))
    monkeypatch.setenv("HF_HUB_CACHE", str(root))
    with pytest.raises(Exception) as ei:
        fl._pick_florence_source("microsoft/Florence-2-large", None, 5)
    assert "florence2-native" in str(ei.value)
    src, kind, _ = fl._pick_florence_source("microsoft/Florence-2-large", None, 4)
    assert src == legacy and kind == "legacy"
    assert src != noise


def test_resolve_error_only_recommends_usable_alt(tmp_path, monkeypatch):
    """推荐列表不能把缺分片的半成品或无关模型塞给 model_path。"""
    root = tmp_path / "hub"
    bad = make_repo_cache(root, JOY, JOY_CONFIGS)
    joy_index(bad)
    half = make_repo_cache(root, "John6666/llama-joycaption-alpha-two-hf-llava-partial",
                           JOY_CONFIGS + ["model-00001-of-00004.safetensors"])
    (half / "model.safetensors.index.json").write_text(json.dumps({
        "weight_map": {f"layer.{i}": f for i, f in enumerate(SHARDS)}}))
    good = make_repo_cache(root, "John6666/llama-joycaption-alpha-two-hf-llava-nf4",
                          JOY_CONFIGS + ["model.safetensors"])
    monkeypatch.setenv("HF_HUB_CACHE", str(root))
    hub = types.ModuleType("huggingface_hub")
    hub.snapshot_download = lambda *a, **kw: (_ for _ in ()).throw(
        RuntimeError("IncompleteSnapshotError"))
    monkeypatch.setitem(sys.modules, "huggingface_hub", hub)
    with pytest.raises(RuntimeError) as ei:
        tc.resolve_offline_snapshot(JOY, require_files=["config.json"])
    msg = str(ei.value)
    assert str(good) in msg
    assert str(half) not in msg


def test_download_script_offers_native_florence():
    src = (ROOT / "scripts" / "download_models.py").read_text()
    assert "florence2-native" in src
    assert "florence-community/Florence-2-large" in src


def test_florence_worker_contract():
    src = (MODELS / "florence-2-large" / "worker.py").read_text()
    assert "florence_snapshot_kind" in src and "LEGACY_HINT" in src
    assert "Florence2ForConditionalGeneration" in src
    assert "image_input_shape" in src and "cast_inputs_to_dtype" in src
