"""v18 回归：manifest 环境声明固化为打包口径 + 环境软件包文档随包交付。

用户 v17 后要求：
  - 5 份 manifest 的 conda_env_name 直接写为 vision_models ×4 + cw-awq ×1，
    以后打包都这样；
  - 两个环境的 pip list 整理成文档随包交付；
  - 预留后续图像/视频反推文本模型的登记规范。
"""
import importlib.util
import os
import subprocess
import sys
from pathlib import Path

import yaml
from fastapi.testclient import TestClient

from app.main import create_app
from app.workers import spawn

ROOT = Path(__file__).resolve().parents[2]
MODELS = ROOT / "models"
DOCS = ROOT / "docs"

EXPECTED = {
    "florence-2-large": "vision_models",
    "joycaption-alpha-two-nf4": "vision_models",
    "qwen25-vl-3b-awq": "cw-awq",
    "qwen25-vl-3b-fp16": "vision_models",
    "wd14-vit-tagger-v3": "vision_models",
}


def load_install_check():
    p = ROOT / "scripts" / "install_check.py"
    spec = importlib.util.spec_from_file_location("v18_install_check", p)
    m = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = m
    spec.loader.exec_module(m)
    return m


# ---------------------------------------------------------------------------
# 1. manifest 权威源
# ---------------------------------------------------------------------------

def test_five_manifests_declare_packaged_envs():
    for mid, env in EXPECTED.items():
        d = yaml.safe_load((MODELS / mid / "manifest.yaml").read_text())
        assert d["env"]["conda_env_name"] == env, mid
        assert d["env"]["python_version"] == "3.10", mid
    # 旧 5 环境名不能残留
    all_text = "\n".join((MODELS / m / "manifest.yaml").read_text()
                         for m in EXPECTED)
    for old in ("cw-florence2", "cw-joycaption-nf4", "cw-qwen25vl-awq",
                "cw-qwen25vl-fp16", "cw-wd14"):
        assert old not in all_text


def test_resolve_conda_env_without_any_override(monkeypatch):
    """v18 直接启动：无需 CW_CONDA_ENV_*，解析结果就是 manifest 声明。"""
    monkeypatch.delenv("CW_CONDA_ENV_OVERRIDE", raising=False)
    monkeypatch.delenv("CW_CONDA_ENV_MAP", raising=False)
    assert spawn.conda_env_map() == {}
    for mid, env in EXPECTED.items():
        assert spawn.resolve_conda_env_name(mid, env) == env


def test_explicit_override_still_available_for_temp_debug(monkeypatch):
    monkeypatch.setenv("CW_CONDA_ENV_MAP", '{"qwen25-vl-3b-awq":"cw-awq"}')
    monkeypatch.setenv("CW_CONDA_ENV_OVERRIDE", "vision_models")
    assert spawn.resolve_conda_env_name("qwen25-vl-3b-awq", "cw-awq") == "cw-awq"
    assert spawn.resolve_conda_env_name("wd14-vit-tagger-v3", "vision_models") == "vision_models"


def test_api_models_reports_manifest_envs(tmp_path, monkeypatch):
    monkeypatch.setenv("CW_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("CW_CONDA_ENV_OVERRIDE", raising=False)
    monkeypatch.delenv("CW_CONDA_ENV_MAP", raising=False)
    with TestClient(create_app()) as c:
        rows = {r["model_id"]: r["manifest"]["conda_env_name"]
                for r in c.get("/api/models").json()["models"] if r["manifest"]}
        for mid, env in EXPECTED.items():
            assert rows[mid] == env, mid


def test_install_check_reads_manifest_envs():
    ic = load_install_check()
    assert ic.declared_model_envs() == EXPECTED


def test_install_check_prints_mapping_and_warns_on_stale_override(tmp_path):
    """无覆盖时打印模型→环境映射；沿用旧 override 命令时给 WARN。"""
    ic = load_install_check()
    assert ic is not None
    base = tmp_path / "miniforge3"
    (base / "bin").mkdir(parents=True)
    for env in ("vision_models", "cw-awq"):
        d = base / "envs" / env / "bin"
        d.mkdir(parents=True)
        p = d / "python"
        p.write_text("#!/bin/sh\n")
        p.chmod(0o755)
    conda = base / "bin" / "conda"
    conda.write_text("#!/bin/sh\n")
    conda.chmod(0o755)
    smi = base / "bin" / "nvidia-smi"
    smi.write_text("#!/bin/sh\necho 'NVIDIA GeForce RTX 4070 Laptop GPU, 8188 MiB'\n")
    smi.chmod(0o755)
    env = dict(os.environ)
    env.update({"CONDA_EXE": str(conda), "CONDA_DEFAULT_ENV": "vision_models",
                "PATH": f"{base / 'bin'}:{env.get('PATH', '')}",
                "HF_HUB_CACHE": str(tmp_path / "hub")})
    for k in ("CW_CONDA_ENV_OVERRIDE", "CW_CONDA_ENV_MAP", "HF_HOME",
              "HUGGINGFACE_HUB_CACHE"):
        env.pop(k, None)
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "install_check.py")],
                       capture_output=True, text=True, env=env)
    assert "模型 → conda 环境（manifest 为权威源）" in r.stdout
    assert "qwen25-vl-3b-awq → cw-awq" in r.stdout
    assert "[OK ] conda env cw-awq" in r.stdout
    assert "[WARN]" not in r.stdout

    env["CW_CONDA_ENV_OVERRIDE"] = "vision_models"
    r2 = subprocess.run([sys.executable, str(ROOT / "scripts" / "install_check.py")],
                        capture_output=True, text=True, env=env)
    assert "[WARN]" in r2.stdout
    assert "不要再设此变量" in r2.stdout


# ---------------------------------------------------------------------------
# 2. 环境软件包文档
# ---------------------------------------------------------------------------

PACKAGES = ROOT / "docs" / "conda-env-packages.md"


def test_env_packages_doc_exists_with_both_full_lists():
    s = PACKAGES.read_text()
    assert "### 2.1 `vision_models`" in s and "### 2.2 `cw-awq`" in s
    # 忠实收录用户提供的关键版本
    for line in ("transformers             5.20.2",
                 "onnxruntime-gpu          1.23.2",
                 "bitsandbytes             0.49.2",
                 "huggingface_hub          2.6.0",
                 "uvicorn                  0.54.0",
                 "transformers             4.51.3",
                 "autoawq                  0.2.9",
                 "huggingface_hub          0.36.2",
                 "datasets                 5.0.1"):
        assert line in s, line
    assert s.count("Package                  Version") >= 2


def test_env_packages_doc_has_per_model_sections():
    s = PACKAGES.read_text()
    for mid, env in EXPECTED.items():
        assert f"`{mid}`（`{env}`）" in s, mid
    assert "onnxruntime-gpu 1.23.2" in s and "bitsandbytes 0.49.2" in s
    assert "qwen-vl-utils 0.0.14" in s


def test_env_packages_doc_has_future_model_template():
    s = PACKAGES.read_text()
    assert "新模型登记规范" in s
    assert "video_caption" in s and "视频反推文本" in s
    assert "抽帧链路" in s and "文档更新流程" in s
    assert "打包口径（v18 起固定）" in s
    assert "本文件必须随每次打包一起交付" in s


def test_env_matrix_links_packages_doc_and_manifest_source():
    s = (DOCS / "env-matrix.md").read_text()
    assert "docs/conda-env-packages.md" in s
    assert "manifest 即权威源" in s
    assert "不再需要" in s
    assert "CW_CONDA_ENV_OVERRIDE=vision_models" in s


def test_readme_mentions_packaging_policy():
    s = (ROOT / "README.md").read_text()
    assert "conda-env-packages.md" in s
    assert "v18" in s
