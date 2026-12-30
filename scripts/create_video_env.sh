#!/usr/bin/env bash
# 一键创建视频反推模型专用 conda 环境（v27）。
#
# 背景：MiniCPM-V-2_6-int4 官方测过的依赖组是
#   python 3.10 / torch 2.1.2 / torchvision 0.16.2 / transformers 4.40.0 /
#   Pillow 10.1.0 / sentencepiece 0.1.99 / accelerate 0.30.1 / bitsandbytes 0.43.1
# 与现有 vision_models(5.20.2) / cw-awq(4.51.3) 都冲突，故单独建环境。
# 硬边界：绝不修改、激活、pip install 到已有两个环境。
#
# 用法：
#   bash scripts/create_video_env.sh --dry-run
#   bash scripts/create_video_env.sh
#   bash scripts/create_video_env.sh --env cw-video-test --mirror tuna
#   bash scripts/create_video_env.sh --torch-index https://download.pytorch.org/whl/cu124
#   bash scripts/create_video_env.sh --skycaptioner   # 追加 vLLM 组（8GB 卡仅备用）
set -euo pipefail

ENV_NAME="cw-video"
PY_VER="3.10"
DRY_RUN=0
WITH_SKY=0
TORCH_INDEX="https://download.pytorch.org/whl/cu121"
PIP_INDEX="https://pypi.tuna.tsinghua.edu.cn/simple"
CONDA_BASE="${CONDA_BASE:-}"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --env) ENV_NAME="$2"; shift 2 ;;
    --py) PY_VER="$2"; shift 2 ;;
    --mirror) case "$2" in
        tuna) PIP_INDEX="https://pypi.tuna.tsinghua.edu.cn/simple" ;;
        aliyun) PIP_INDEX="https://mirrors.aliyun.com/pypi/simple" ;;
        pypi) PIP_INDEX="https://pypi.org/simple" ;;
        *) echo "未知 pip 镜像：$2（tuna/aliyun/pypi）" >&2; exit 2 ;;
      esac; shift 2 ;;
    --torch-index) TORCH_INDEX="$2"; shift 2 ;;
    --skycaptioner) WITH_SKY=1; shift ;;
    --dry-run) DRY_RUN=1; shift ;;
    -h|--help) sed -n '2,20p' "$0"; exit 0 ;;
    *) echo "未知参数：$1" >&2; exit 2 ;;
  esac
done

if [[ "$ENV_NAME" == "vision_models" || "$ENV_NAME" == "cw-awq" || "$ENV_NAME" == "base" ]]; then
  echo "拒绝在已有/基础环境上操作：$ENV_NAME" >&2
  exit 2
fi

run() {
  echo "+ $*"
  [[ "$DRY_RUN" -eq 1 ]] || "$@"
}

# conda 入口：优先 CONDA_EXE，其次 conda on PATH，最后常见安装路径
CONDA_EXE="${CONDA_EXE:-}"
if [[ -z "$CONDA_EXE" ]]; then
  if command -v conda >/dev/null 2>&1; then
    CONDA_EXE="$(command -v conda)"
  elif [[ -x "$HOME/miniforge3/bin/conda" ]]; then
    CONDA_EXE="$HOME/miniforge3/bin/conda"
  elif [[ -x "$HOME/anaconda3/bin/conda" ]]; then
    CONDA_EXE="$HOME/anaconda3/bin/conda"
  else
    echo "未找到 conda；请先安装 miniforge/anaconda 或设置 CONDA_EXE" >&2
    exit 2
  fi
fi

echo "== 目标环境：$ENV_NAME (python $PY_VER) =="
echo "== pip 镜像：$PIP_INDEX =="
echo "== torch 索引：$TORCH_INDEX =="
echo "== 现有环境不受影响：vision_models / cw-awq =="

if "$CONDA_EXE" env list 2>/dev/null | awk '{print $1}' | grep -qx "$ENV_NAME"; then
  echo "环境 $ENV_NAME 已存在：只补装依赖，不重建"
else
  run "$CONDA_EXE" create -y -n "$ENV_NAME" "python=$PY_VER"
fi

PY="$("$CONDA_EXE" run -n "$ENV_NAME" python -c 'import sys; print(sys.executable)' 2>/dev/null || true)"
if [[ -z "$PY" && "$DRY_RUN" -eq 0 ]]; then
  echo "无法定位环境 python，退出" >&2; exit 2
fi
PIP_CMD=("$CONDA_EXE" run -n "$ENV_NAME" python -m pip)

run "${PIP_CMD[@]}" install --no-input -i "$PIP_INDEX" --upgrade pip
# torch 与 torchvision 必须同一 CUDA 索引，避免装成 CPU 版
run "${PIP_CMD[@]}" install --no-input --index-url "$TORCH_INDEX" \
  "torch==2.1.2" "torchvision==0.16.2"
# 官方 MiniCPM int4 依赖组
run "${PIP_CMD[@]}" install --no-input -i "$PIP_INDEX" \
  "transformers==4.40.0" "Pillow==10.1.0" "sentencepiece==0.1.99" \
  "accelerate==0.30.1" "bitsandbytes==0.43.1"
# 项目侧共用工具（worker 与下载脚本需要）
run "${PIP_CMD[@]}" install --no-input -i "$PIP_INDEX" \
  "PyYAML>=6.0" "huggingface_hub>=0.36,<1.0" "safetensors>=0.4"

if [[ "$WITH_SKY" -eq 1 ]]; then
  echo "== 追加 SkyCaptioner 官方 vLLM 组（8GB 卡仅备用，官方完整流程还需 Qwen2.5-32B 融合模型）=="
  run "${PIP_CMD[@]}" install --no-input -i "$PIP_INDEX" \
    "vllm>=0.8" "qwen-vl-utils>=0.0.14"
fi

echo
echo "== 完成（或 dry-run 结束）=="
echo "激活： conda activate $ENV_NAME"
echo "核对： conda run -n $ENV_NAME python -c 'import torch,transformers,bitsandbytes;print(torch.__version__, transformers.__version__)'"
echo "下一步： python scripts/download_video_models.py --list"
echo "         bash scripts/enable_video_model.sh minicpm-v-2-6-int4"
echo "真机跑通后请把 conda run -n $ENV_NAME pip list 发回，按 docs/conda-env-packages.md §6 登记。"
