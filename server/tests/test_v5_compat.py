"""v5 回归：不完整快照绕过、Florence 方形输入、AWQ 环境固定、前端状态保持契约。"""
import importlib.util
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
MODELS = ROOT / "models"
WEB_SRC = ROOT / "web" / "src"


def load_worker(model_dir: str):
    path = MODELS / model_dir / "worker.py"
    name = f"cw_v5_{model_dir.replace('-', '_')}"
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def compat():
    sys.path.insert(0, str(MODELS))
    import compat.transformers_compat as c
    return c


# ---------- 离线快照：IncompleteSnapshotError 也能用已有权重 ----------

def _stub_hub(monkeypatch, boom: Exception | None = None, ret: str | None = None):
    mod = types.ModuleType("huggingface_hub")

    def snapshot_download(repo, **kwargs):
        if boom:
            raise boom
        return ret or ""

    mod.snapshot_download = snapshot_download
    monkeypatch.setitem(sys.modules, "huggingface_hub", mod)
    return mod


def test_resolve_offline_snapshot_passes_essential_patterns(compat, monkeypatch, tmp_path):
    calls: list = []
    mod = _stub_hub(monkeypatch, ret=str(tmp_path))

    def rec(repo, **kwargs):
        calls.append(kwargs)
        return str(tmp_path)

    mod.snapshot_download = rec
    assert compat.resolve_offline_snapshot("org/repo") == tmp_path
    assert calls[0]["local_files_only"] is True
    assert "*.safetensors" in calls[0]["allow_patterns"]
    assert "*.md" not in calls[0]["allow_patterns"]   # LICENSE/README 不参与校验


def test_resolve_offline_snapshot_falls_back_to_snapshot_dir(compat, monkeypatch, tmp_path):
    boom = type("IncompleteSnapshotError", (Exception,), {})(
        "8 file(s) are missing (.gitattributes, LLAMA_LICENSE, ...)")
    _stub_hub(monkeypatch, boom=boom)
    # 构造一个 hub 缓存：缺 LICENSE，但 config + 权重齐全
    snap = tmp_path / "hub" / "models--fancyfeast--llama-joycaption-alpha-two-hf-llava" \
        / "snapshots" / "de9952a"
    snap.mkdir(parents=True)
    (snap / "config.json").write_text("{}")
    (snap / "model-00001-of-00002.safetensors").write_bytes(b"x")
    (snap / "preprocessor_config.json").write_text("{}")
    (snap / "tokenizer_config.json").write_text("{}")
    monkeypatch.setenv("HF_HUB_CACHE", str(tmp_path / "hub"))
    out = compat.resolve_offline_snapshot(
        "fancyfeast/llama-joycaption-alpha-two-hf-llava",
        require_files=["config.json", "preprocessor_config.json"])
    assert out == snap


def test_resolve_offline_snapshot_require_files_blocks_incomplete(compat, monkeypatch, tmp_path):
    _stub_hub(monkeypatch, ret=str(tmp_path))   # 快照存在但缺 tokenizer.json
    with pytest.raises(RuntimeError) as ei:
        compat.resolve_offline_snapshot("org/repo", require_files=["tokenizer.json"])
    assert "不在本地 HF 缓存" in str(ei.value)
    assert "tokenizer.json" in str(ei.value)
    assert "check_snapshots.py" in str(ei.value)


def test_hub_roots_respects_hf_home(compat, monkeypatch, tmp_path):
    monkeypatch.setenv("HF_HOME", str(tmp_path))
    monkeypatch.delenv("HF_HUB_CACHE", raising=False)
    roots = compat.hub_roots()
    assert (tmp_path / "hub").resolve() in roots


def test_snapshot_health(compat, tmp_path):
    (tmp_path / "config.json").write_text("{}")
    (tmp_path / "model.onnx").write_bytes(b"x")
    (tmp_path / "README.md").write_text("hi")
    r = compat.snapshot_health("org/repo", tmp_path)
    assert r["usable"] is True and r["has_weights"] is True
    assert r["file_count"] == 3 and "README.md" in r["files"]


# ---------- Florence：方形输入 ----------

def test_florence_image_padded_to_square(tmp_path):
    from PIL import Image

    fl = load_worker("florence-2-large")
    w = fl.Florence2Worker()
    img = tmp_path / "wide.png"
    Image.new("RGB", (200, 100), (10, 20, 30)).save(img)
    out = w._load_image(str(img))
    assert out.size == (200, 200)
    assert out.getpixel((0, 0)) == (255, 255, 255)   # 白底
    assert out.getpixel((100, 50)) == (10, 20, 30)   # 原图居中


def test_florence_square_image_unchanged(tmp_path):
    from PIL import Image

    fl = load_worker("florence-2-large")
    img = tmp_path / "sq.png"
    Image.new("RGB", (64, 64), (1, 2, 3)).save(img)
    assert fl.Florence2Worker()._load_image(str(img)).size == (64, 64)


# ---------- 环境/前端源码契约 ----------

def test_awq_env_pins_compatible_combination():
    req = (MODELS / "qwen25-vl-3b-awq" / "env.lock" / "requirements.txt").read_text()
    assert "transformers==4.51.3" in req
    assert "huggingface_hub==0.34.4" in req
    assert "datasets==3.6.0" in req
    script = (ROOT / "scripts" / "create_env_2.sh").read_text()
    assert "DATASETS_VER=\"3.6.0\"" in script
    assert "修复模式" in script
    assert "import torch, transformers, huggingface_hub, datasets, awq" in script


def test_frontend_keepalive_contract():
    layout = (WEB_SRC / "layout" / "MainLayout.vue").read_text()
    assert "<KeepAlive" in layout and "v-slot" in layout
    assert ":key=\"viewRoute.fullPath\"" in layout
    assert "scrollMemory" in layout
    comp = (WEB_SRC / "composables" / "pagePolling.ts").read_text()
    assert "onActivated(start)" in comp and "onDeactivated(stop)" in comp
    for name in ("HistoryView", "ModelsView", "QueuesView", "TaskDetailView", "TasksView"):
        src = (WEB_SRC / "views" / f"{name}.vue").read_text()
        assert "usePagePolling(" in src, name
        assert "setInterval" not in src, name
        assert "onBeforeUnmount" not in src, name
