#!/usr/bin/env bash
# P0 两环境方案：创建/修复第二个环境 cw-awq（专供 qwen25-vl-3b-awq）。
# 主环境 vision_models 保持现状，不改动、不重建。
# 用法（WSL / Linux）：bash scripts/create_env_2.sh
# 若环境已存在（例如 v4 首次创建后依赖冲突），自动进入"修复模式"补齐固定版本。
set -euo pipefail

ENV_NAME="${CW_AWQ_ENV:-cw-awq}"
PY_VER="3.10"
TORCH_VER="2.6.0"
TORCHVISION_VER="0.21.0"
TRANSFORMERS_VER="4.51.3"   # autoawq 0.2.9 最后验证组合
HUB_VER="0.34.4"            # transformers 4.51.3 要求 hub<1.0,>=0.30.0
DATASETS_VER="3.6.0"        # 5.x 需要 hub>=2 的 BucketNotFoundError，与上面冲突

if conda env list | awk '{print $1}' | grep -qx "${ENV_NAME}"; then
  echo "=== 环境 ${ENV_NAME} 已存在 → 进入修复模式（只重装/固定依赖） ==="
else
  echo "=== 1/5 创建 conda 环境 ${ENV_NAME} (python ${PY_VER}) ==="
  conda create -n "${ENV_NAME}" "python=${PY_VER}" -y

  echo "=== 2/5 torch ${TORCH_VER}+cu124（与 vision_models 一致） ==="
  conda run -n "${ENV_NAME}" python -m pip install \
    "torch==${TORCH_VER}" "torchvision==${TORCHVISION_VER}" \
    --index-url https://download.pytorch.org/whl/cu124

  echo "=== 3/5 autoawq（会拉起 datasets>=2.20 的无上界依赖，下一步修正） ==="
  conda run -n "${ENV_NAME}" python -m pip install \
    "autoawq==0.2.9" "autoawq_kernels==0.0.9"
fi

echo "=== 4/5 固定兼容组合（关键修复） ==="
# 冲突根因：
#   autoawq 0.2.9 声明 datasets>=2.20（无上界）→ pip 装 datasets 5.2.0，
#   其 arrow_dataset.py 从 huggingface_hub.errors 导入 BucketNotFoundError；
#   transformers 4.51.3 却要求 huggingface-hub<1.0,>=0.30.0 → pip 把 hub 降到
#   0.34.x（无该符号）→ `import awq` 就报 ImportError: cannot import name
#   'BucketNotFoundError' from 'huggingface_hub.errors'。
# 解法：把 datasets 固定到与 hub<1.0 兼容的 3.6.0，并显式固定 hub 版本。
conda run -n "${ENV_NAME}" python -m pip install \
  "transformers==${TRANSFORMERS_VER}" \
  "huggingface_hub==${HUB_VER}" \
  "datasets==${DATASETS_VER}" \
  "accelerate>=1.6.0" "qwen-vl-utils>=0.0.14" \
  "pillow" "pyyaml"

echo "=== 5/5 校验（含 import awq） ==="
conda run -n "${ENV_NAME}" python -c "
import torch, transformers, huggingface_hub, datasets, awq
print('torch', torch.__version__)
print('transformers', transformers.__version__)
print('huggingface_hub', huggingface_hub.__version__)
print('datasets', datasets.__version__)
print('awq ok')
"

cat <<EOF

完成。启动服务时这样路由（在启动 uvicorn 的同一个 shell 里执行）：

  export CW_CONDA_ENV_OVERRIDE=vision_models
  export CW_CONDA_ENV_MAP='{"qwen25-vl-3b-awq":"${ENV_NAME}"}'
  uvicorn app.main:app --host 127.0.0.1 --port 8321

其余 4 个模型继续用 vision_models；权重缓存两个环境共享，无需重复下载。
离线快照自检：python scripts/check_snapshots.py
EOF
