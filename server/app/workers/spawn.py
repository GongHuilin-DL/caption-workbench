from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path


def conda_env_map() -> dict[str, str]:
    """按模型指定 conda 环境（`CW_CONDA_ENV_MAP`）。

    支持两种写法：
      JSON:     {"qwen25-vl-3b-awq": "cw-awq"}
      简写:     qwen25-vl-3b-awq=cw-awq,florence-2-large=vision_models
    优先级高于 `CW_CONDA_ENV_OVERRIDE`，用于"共用环境 + 少数冲突模型单独环境"。
    """
    raw = os.environ.get("CW_CONDA_ENV_MAP", "").strip()
    if not raw:
        return {}
    try:
        d = json.loads(raw)
        if isinstance(d, dict):
            return {str(k): str(v) for k, v in d.items() if v}
    except Exception:
        pass
    out: dict[str, str] = {}
    for part in raw.split(","):
        if "=" in part:
            k, v = part.split("=", 1)
            if k.strip() and v.strip():
                out[k.strip()] = v.strip()
    return out


def resolve_conda_env_name(model_id: str | None,
                           declared: str | None) -> str | None:
    """决定某模型最终使用哪个 conda 环境（不改 manifest 文件）。"""
    if model_id and model_id in conda_env_map():
        return conda_env_map()[model_id]
    override = os.environ.get("CW_CONDA_ENV_OVERRIDE")
    if override:
        return override
    return declared


def resolve_python_executable(explicit: str | None = None,
                              conda_env_name: str | None = None,
                              model_id: str | None = None) -> str:
    """解析 worker python 可执行文件绝对路径（不依赖 activate、不经 shell）。

    `CW_CONDA_ENV_OVERRIDE` 可把所有 manifest 声明的 env 临时收敛到同一个
    conda 环境；`CW_CONDA_ENV_MAP` 可对个别模型单独指定（优先）。
    mock 模型仍走服务解释器，不受覆盖影响。
    """
    if explicit:
        return explicit
    if not conda_env_name or conda_env_name in ("server", "current", ""):
        return sys.executable
    conda_env_name = resolve_conda_env_name(model_id, conda_env_name)
    base = _conda_base()
    rel = Path("python.exe") if os.name == "nt" else Path("bin") / "python"
    cand = base / "envs" / conda_env_name / rel
    if not cand.exists():
        raise FileNotFoundError(
            f"conda env python 不存在：{cand}（请先创建环境，或在 Manifest 指定 python_executable）"
        )
    return str(cand)


def worker_env(python_executable: str | None = None) -> dict[str, str]:
    """构造 worker 子进程环境变量。

    权重已在本地缓存时，HF/transformers 仍会尝试 HEAD/GET 联网校验
    （日志里 `[Errno 104] Connection reset by peer` + 5 次退避重试，
    一次加载能卡 2 分钟以上，还会请求 xet-read-token）。默认强制离线：
    命中缓存就直接用，缺文件立刻报"不在缓存"而不是无限重试。

    另把 conda env 里 pip 安装的 nvidia CUDA 库目录补进 LD_LIBRARY_PATH：
    onnxruntime-gpu 加载 libonnxruntime_providers_cuda.so 时按系统 ld.so 路径
    找 libcublasLt.so.12 / libcudnn.so.9，不会自动去 conda env 的
    site-packages/nvidia/*/lib 里找 → 表现为 "Failed to create
    CUDAExecutionProvider" 后静默回退 CPU。

    设 `CW_OFFLINE=0` 可恢复联网（首次下载权重时用）。
    """
    env = os.environ.copy()
    if os.environ.get("CW_OFFLINE", "1") != "0":
        env["HF_HUB_OFFLINE"] = "1"
        env["TRANSFORMERS_OFFLINE"] = "1"
        env["HF_HUB_DISABLE_XET"] = "1"   # 避免 xet-read-token 这类联网请求
        env["HF_HUB_DISABLE_TELEMETRY"] = "1"
    if python_executable and os.name != "nt":
        prefix = Path(python_executable).resolve().parent.parent
        libs = [str(prefix / "lib")]
        for p in sorted((prefix / "lib").glob("python*/site-packages/nvidia/*/lib")):
            libs.append(str(p))
        # 常见 cuDNN 9 / cublas 也可能直接落在 prefix/lib
        old = env.get("LD_LIBRARY_PATH", "")
        env["LD_LIBRARY_PATH"] = ":".join(libs + ([old] if old else []))
    return env


def _conda_base() -> Path:
    exe = os.environ.get("CONDA_EXE")
    if exe:
        p = Path(exe).resolve()
        return p.parent.parent
    which = shutil.which("conda")
    if which:
        p = Path(which).resolve()
        # F12：Miniconda 常把 <base>/condabin 加入 PATH
        if p.parent.name.lower() in ("scripts", "bin", "condabin"):
            return p.parent.parent
        return p.parent
    raise FileNotFoundError(
        "未找到 conda：请安装 Miniconda，或在 Manifest 中显式指定 python_executable"
    )
