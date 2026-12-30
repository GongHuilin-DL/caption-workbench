"""P0 安装自检。建议在服务解释器下运行：python scripts/install_check.py

v9 修复三处误报：
  - `pyyaml` / `pillow` 是**发行包名**，导入名分别是 `yaml` / `PIL`，
    旧版 `__import__("pyyaml")` 永远 ImportError，装了也报 MISS；
  - 仍按旧 5 环境方案要求 `cw-wd14`/`cw-florence2`/... 全存在，
    与 v5 起的 2 环境方案（vision_models + cw-awq）冲突；
  - 权重只看 `models--...` 目录是否存在，于是
    `fancyfeast/llama-joycaption-alpha-two-hf-llava`（8.9M，缺 4 个分片）
    和 `microsoft/Florence-2-large`（8.2M 残片）都报 OK。现改用与 worker
    同口径的快照健康检查 + 有效源解析。

v18：manifest 的 `env.conda_env_name` 已是权威源（vision_models × 4 +
cw-awq × 1），自检直接读 5 份 manifest 并检查解析后的环境，逐模型打印
「模型 → conda 环境」；若仍设 `CW_CONDA_ENV_OVERRIDE` 且与 manifest 声明
冲突，给 `[WARN]` 而不计缺失。
"""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "models"))

from compat.transformers_compat import (  # noqa: E402
    effective_weight_sources,
    hub_roots,
)

MIN_WEIGHT_BYTES = 64 * 2**20

# 显示名 -> 实际 import 名
SERVICE_DEPS = {
    "fastapi": "fastapi",
    "uvicorn": "uvicorn",
    "pyyaml": "yaml",
    "pillow": "PIL",
}

# 模型 id -> 有效源 key（与 compat.effective_weight_sources 一致）
MODEL_SOURCE_KEYS = {
    "wd14": "wd14",
    "florence2": "florence2-native",
    "qwen25vl-awq": "qwen25vl-awq",
    "qwen25vl-fp16": "qwen25vl-fp16",
    "joycaption": "joycaption-nf4",
}


MODEL_ENV_FILES = {
    "florence-2-large": ROOT / "models" / "florence-2-large" / "manifest.yaml",
    "joycaption-alpha-two-nf4": ROOT / "models" / "joycaption-alpha-two-nf4" / "manifest.yaml",
    "qwen25-vl-3b-awq": ROOT / "models" / "qwen25-vl-3b-awq" / "manifest.yaml",
    "qwen25-vl-3b-fp16": ROOT / "models" / "qwen25-vl-3b-fp16" / "manifest.yaml",
    "wd14-vit-tagger-v3": ROOT / "models" / "wd14-vit-tagger-v3" / "manifest.yaml",
}


def declared_model_envs() -> dict[str, str]:
    """v18：manifest 的 env.conda_env_name 是打包后的权威环境声明。

    只做轻量 YAML 读取（不 import app 包），缺失/解析失败时回退空 dict，
    绝不因文档缺失让自检崩掉。
    """
    try:
        import yaml
    except ImportError:
        return {}
    out: dict[str, str] = {}
    for mid, p in MODEL_ENV_FILES.items():
        try:
            d = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
            name = (d.get("env") or {}).get("conda_env_name")
            if name:
                out[mid] = str(name)
        except Exception:
            continue
    return out


def conda_base():
    exe = os.environ.get("CONDA_EXE")
    if exe:
        return Path(exe).resolve().parent.parent
    which = shutil.which("conda")
    if which:
        p = Path(which).resolve()
        # 与 spawn.py 一致：condabin 也要上溯一级（F12）
        return p.parent.parent if p.parent.name.lower() in ("scripts", "bin", "condabin") else p.parent
    return None


def main() -> None:
    misses = 0

    def check(name: str, ok: bool, detail: str = "") -> None:
        nonlocal misses
        if not ok:
            misses += 1
        print(f"[{'OK ' if ok else 'MISS'}] {name}" + (f" — {detail}" if detail else ""))

    base = conda_base()
    check("conda", base is not None, str(base) if base else "未找到 CONDA_EXE/conda")

    gpu_info = None
    nvidia = shutil.which("nvidia-smi")
    if nvidia:
        try:
            out = subprocess.run(
                ["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader"],
                capture_output=True, text=True, timeout=10)
            gpu_info = out.stdout.strip() or None
        except Exception as e:
            gpu_info = f"调用失败：{e}"
    check("NVIDIA 驱动", bool(nvidia and gpu_info), gpu_info or "未检出")
    check("ffmpeg", shutil.which("ffmpeg") is not None,
          shutil.which("ffmpeg") or "P1 视频抽帧必需")
    print(f"[INFO] worker HF 模式：{'离线（CW_OFFLINE=1）' if os.environ.get('CW_OFFLINE', '1') != '0' else '联网（CW_OFFLINE=0）'}")

    exe = Path("python.exe") if os.name == "nt" else Path("bin/python")
    # 与 spawn.py 一致：CW_CONDA_ENV_MAP 优先，CW_CONDA_ENV_OVERRIDE 次之
    raw_map = os.environ.get("CW_CONDA_ENV_MAP", "").strip()
    env_map: dict[str, str] = {}
    try:
        d = json.loads(raw_map)
        if isinstance(d, dict):
            env_map = {str(k): str(v) for k, v in d.items() if v}
    except Exception:
        for part in raw_map.split(","):
            if "=" in part:
                k, v = part.split("=", 1)
                if k.strip() and v.strip():
                    env_map[k.strip()] = v.strip()
    override = os.environ.get("CW_CONDA_ENV_OVERRIDE")
    declared = declared_model_envs()
    # v18：manifest 已直接写明 vision_models / cw-awq，默认无需任何环境变量；
    # 自检按「解析后」环境名逐个检查，与 spawn.resolve_conda_env_name 同优先级。
    effective: dict[str, str] = {}
    for mid, name in declared.items():
        effective[mid] = env_map.get(mid) or override or name
    for mid, name in env_map.items():
        effective[mid] = name
    current_env = os.environ.get("CONDA_DEFAULT_ENV") or Path(sys.prefix).name
    envs_to_check = list(dict.fromkeys(
        list(effective.values()) + list(env_map.values())
        + ([override] if override else []) + [current_env]))
    for env in envs_to_check:
        p = (base / "envs" / env / exe) if base else None
        check(f"conda env {env}", bool(p and p.exists()), str(p) if p else "-")
    if effective:
        print("[INFO] 模型 → conda 环境（manifest 为权威源）：")
        for mid, name in effective.items():
            print(f"       {mid} → {name}")
    if env_map:
        print(f"[INFO] 模型环境映射覆盖：{env_map}")
    if override:
        print(f"[INFO] 单环境覆盖：{override}（mock 模型仍走服务解释器）")
        # 常见误用：沿用 v4~v17 的旧启动命令，会把 cw-awq 拉回 vision_models
        conflict = [mid for mid, name in declared.items()
                    if name != override and mid not in env_map]
        if conflict:
            print(f"[WARN] CW_CONDA_ENV_OVERRIDE={override} 会覆盖以上模型的 manifest "
                  f"声明：{conflict}；v18 起请直接启动 uvicorn、不要再设此变量"
                  "（或用 CW_CONDA_ENV_MAP 单独指定）")

    print("[INFO] hub 缓存根目录：" + ", ".join(str(r) for r in hub_roots()))
    sources = effective_weight_sources(MIN_WEIGHT_BYTES)
    for key, src_key in MODEL_SOURCE_KEYS.items():
        r = sources[src_key]
        detail = r["repo"] + (f" → {r['path']}" if r["usable"] and r["path"] else "")
        if src_key == "florence2-native" and not r["usable"]:
            detail += "（缺官方转换版权重；HF_ENDPOINT=https://hf-mirror.com python scripts/download_models.py --only florence2-native）"
        if src_key == "joycaption-nf4" and not sources["joycaption"]["usable"]:
            detail += "（主 repo 缺分片，已自动改用此 NF4 快照）"
        check(f"权重 {key}", bool(r["usable"]), detail)
    # 额外回报主 repo 的真实状态，避免"自动替代"掩盖缓存缺件
    if not sources["joycaption"]["usable"]:
        print("[INFO] 权重 joycaption 主 repo 缺权重分片；worker 自动替代逻辑已启用")
    if sources["florence2-native"]["usable"]:
        print("[INFO] florence2 使用官方转换版 native 权重（microsoft 旧权重在 transformers>=5 下不兼容）")
    if sources["joycaption-beta-one"]["usable"]:
        print("[INFO] 另有完整 beta-one 权重；如需使用请把 hf_repo 显式覆盖为 "
              "fancyfeast/llama-joycaption-beta-one-hf-llava")
    jc = sources["effective"]["joycaption-alpha-two-nf4"]
    if jc != "none" and not sources[jc].get("processor_ready"):
        print(f"[INFO] {jc} 权重目录自带 tokenizer 但无 preprocessor_config.json；"
              f"worker 自动从 {sources[jc].get('processor_source')} 加载 processor 配置")

    for display, mod in SERVICE_DEPS.items():
        try:
            __import__(mod)
            check(f"服务依赖 {display}", True)
        except ImportError:
            check(f"服务依赖 {display}", False, "当前解释器未安装（pip install -e './server[dev]'）")

    # v34：帧检测可选依赖（不计入 misses，缺了只影响 scene_content / scene_transnet 策略）
    print("\n[INFO] 帧检测可选依赖（scene_content / scene_transnet 专用）")
    for display, mod in (("scenedetect", "scenedetect"), ("opencv-python", "cv2"),
                         ("onnxruntime", "onnxruntime")):
        try:
            __import__(mod)
            print(f"[OK ] 帧检测 {display}")
        except ImportError:
            print(f"[INFO] 帧检测 {display} 未装；对应策略会返回 DETECTOR_UNAVAILABLE "
                  "并提示换策略，不影响其它功能")
    ort_weight = Path(__file__).resolve().parents[1] / "data" / "hub" / "video_models" \
        / "transnet_v2" / "transnet_v2.onnx"
    print(f"[{'OK ' if ort_weight.is_file() else 'INFO'}] ORT 权重 transnet_v2.onnx"
          + ("" if ort_weight.is_file() else
             " 未下载；运行 python scripts/download_video_models.py --model transnet_v2"))

    print(f"\n结果：{'全部就绪' if misses == 0 else f'{misses} 项缺失'}")
    sys.exit(0 if misses == 0 else 1)


if __name__ == "__main__":
    main()
