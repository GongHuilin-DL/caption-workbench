#!/usr/bin/env bash
# 权重就绪后把候选视频模型 manifest 复制进 models/ 供 registry 扫描（v27）。
# 未启用时 registry 只看得到原来的 5 个模型，② 的 integrated 计数不变。
set -euo pipefail
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CAND="$REPO_ROOT/models/video_candidates"
DEST="$REPO_ROOT/models"

usage() { sed -n '2,8p' "$0"; exit 0; }
[[ $# -eq 1 ]] || usage
MID="$1"
case "$MID" in
  -h|--help) usage ;;
  minicpm-v-2-6-int4) ;;
  skycaptioner-v1-gguf|skycaptioner-v1)
    echo "SkyCaptioner 走 llama.cpp / GGUF 降级路径，不注册 integrated 来源：" >&2
    echo "  python scripts/download_video_models.py --model skycaptioner-v1-gguf" >&2
    echo "  然后在 /services 重新检测 → 能力探测 → 「应用于工作台」注册 Provider。" >&2
    echo "  详见 models/video_candidates/skycaptioner-v1-gguf/README.md" >&2
    exit 0 ;;
  *) echo "未知候选：$MID" >&2; exit 2 ;;
esac

SRC="$CAND/$MID"
[[ -f "$SRC/manifest.yaml" && -f "$SRC/worker.py" ]] || { echo "候选不完整：$SRC" >&2; exit 2; }
if [[ -e "$DEST/$MID" ]]; then
  echo "目标已存在：$DEST/$MID（不覆盖，请手动核对）" >&2; exit 1
fi
cp -r "$SRC" "$DEST/$MID"
echo "已启用：$DEST/$MID"
echo "提示：确认权重已由 scripts/download_video_models.py 下载、cw-video 环境已由"
echo "      scripts/create_video_env.sh 建好后，重启 uvicorn；/api/models 会出现第 6 个模型，"
echo "      ② 的 integrated 计数由 5 变 6 属预期变化。真机跑通后发回 pip list 以登记环境清单。"
