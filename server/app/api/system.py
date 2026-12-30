from pathlib import Path
from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel

from app.core.container import container

router = APIRouter(tags=["system"])

APP_VERSION = "0.1.0"


@router.get("/health")
def health() -> dict:
    return {
        "ok": True,
        "version": APP_VERSION,
        "db_ready": container.db is not None,
        "migrations_applied": container.applied_migrations,
        "settings_schema_version": container.settings.get("schema_version") if container.settings else None,
    }


@router.get("/api/settings")
def get_settings() -> dict:
    return container.settings.all()


class SettingsPatch(BaseModel):
    patch: dict[str, Any]


@router.put("/api/settings")
def put_settings(body: SettingsPatch) -> dict:
    return container.settings.update(body.patch)


@router.get("/api/system/deps")
async def system_deps() -> dict:
    """安装向导数据源：conda / GPU / ffmpeg / 模型环境 / 权重缓存。"""
    import os
    import shutil
    import subprocess

    conda_ok = bool(os.environ.get("CONDA_EXE") or shutil.which("conda"))
    nvidia = shutil.which("nvidia-smi") is not None
    gpu: str | None = None
    if nvidia:
        try:
            out = subprocess.run(
                ["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader"],
                capture_output=True, text=True, timeout=5)
            gpu = out.stdout.strip() or None
        except Exception:
            gpu = None
    ffmpeg = shutil.which("ffmpeg") is not None

    from app.models.manifest import ModelRegistry
    from app.workers.spawn import _conda_base, conda_env_map, resolve_conda_env_name

    envs: dict[str, bool] = {}
    weights: dict[str, bool] = {}
    try:
        registry = ModelRegistry().scan()
    except Exception:
        registry = {}
    # 环境存在性探测依赖 conda；缺 conda 时仍要回报模型→环境的映射，
    # 不能被一个 except 吞掉整块自检数据。
    try:
        base = _conda_base()
        exe = Path("python.exe") if os.name == "nt" else Path("bin") / "python"
        for mid, m in registry.items():
            name = resolve_conda_env_name(mid, m.conda_env_name)
            if name:
                envs[name] = (base / "envs" / name / exe).exists()
    except Exception:
        pass
    # v9：权重状态从"目录是否存在"升级为"快照是否可用"，并回报程序实际会用
    # 的源（florence2 优先 native 转换版、joycaption 缺分片时自动用 NF4 替代）。
    # compat 只在模型侧由 worker 导入，这里用 sys.path 动态加载，主服务包不引入
    # 任何推理依赖（import-linter 契约保持）。
    weights_detail: dict = {}
    try:
        import sys as _sys

        models_dir = Path(__file__).resolve().parents[3] / "models"
        if str(models_dir) not in _sys.path:
            _sys.path.insert(0, str(models_dir))
        from compat.transformers_compat import effective_weight_sources

        sources = effective_weight_sources(64 * 2**20)
        weights_detail = {"sources": sources,
                          "effective": sources["effective"]}
        for mid in registry:
            key = sources["effective"].get(mid)
            weights[mid] = bool(key and key != "none"
                               and sources.get(key, {}).get("usable"))
    except Exception:
        # 兼容层不可用（例如裁剪过的部署）时退回目录存在性判定
        try:
            for mid, m in registry.items():
                weights[mid] = any(
                    (root / f"models--{m.hf_repo.replace('/', '--')}").exists()
                    for root in (Path.home() / ".cache" / "huggingface" / "hub",))
        except Exception:
            pass
    return {"conda": conda_ok, "nvidia_smi": nvidia, "gpu": gpu,
            "ffmpeg": ffmpeg, "envs": envs, "weights": weights,
            "weights_detail": weights_detail,
            "offline": os.environ.get("CW_OFFLINE", "1") != "0",
            "env_map": conda_env_map(),
            "model_envs": {mid: resolve_conda_env_name(mid, m.conda_env_name)
                           for mid, m in registry.items()}}
