"""视频反推模型下载清单与执行器（v27）。

设计口径：
- 只登记规格与命令，不预置 Key、不自动下载几 GB 权重；--list / --dry-run 完全不触网；
- 镜像用 huggingface_hub 的 endpoint= 逐次传入（导入期常量 HF_ENDPOINT 不可靠），
  镜像注册表与 /api/services/mirrors 同源；
- 断点续传 / 并发分片交给 snapshot_download；allow_patterns 精确控制体积，
  避免把 31.83GB 的官方全量仓整个拉下来；
- 下载根目录默认 HF 缓存同级 data/hub，可用 --dest 覆盖；路径不走任意写入。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DEST = REPO_ROOT / "data" / "hub" / "video_models"

MIRRORS = {
    "official": "https://huggingface.co",
    "hf-mirror-com": "https://hf-mirror.com",
    "hf-mirror-net": "https://hf-mirror.net",
}

# 每个模型的下载规格；mmproj_required 表示必须额外确认投影文件
CATALOG: list[dict] = [
    {
        "id": "transnet_v2",
        "repo": "edgetools/transnetv2",
        "patterns": ["transnetv2.onnx", "*.onnx", "*.json", "*.md"],
        "mmproj_required": False,
        "backend": "onnxruntime(CPU/GPU EP 可选)",
        "est_gb": 0.03,
        "note": "v34 scene_transnet 策略的 ORT 权重 ~30MB；按需下载到 "
                "data/hub/video_models/transnet_v2/，重命名为 transnet_v2.onnx；"
                "运行时只查本地，绝不在线下载",
    },
    {
        "id": "minicpm-v-2-6-int4",
        "repo": "openbmb/MiniCPM-V-2_6-int4",
        "patterns": ["*.safetensors", "*.json", "*.py", "*.txt", "*.model"],
        "mmproj_required": False,
        "backend": "transformers(cw-video)",
        "est_gb": 7.0,
        "note": "官方 int4 + trust_remote_code；tag 含 video/multi-image；需新 conda 环境 cw-video",
    },
    {
        "id": "skycaptioner-v1",
        "repo": "Skywork/SkyCaptioner-V1",
        "patterns": ["*.safetensors", "*.json", "*.py", "*.txt"],
        "mmproj_required": False,
        "backend": "vllm(官方完整流程)",
        "est_gb": 31.83,
        "note": "8.29B 官方全量；8GB 卡不建议整仓下载，官方还需 Qwen2.5-32B-Instruct 做字幕融合",
    },
    {
        "id": "skycaptioner-v1-gguf",
        "repo": "mradermacher/SkyCaptioner-V1-GGUF",
        "patterns": ["*IQ4_XS*.gguf", "*Q4_K_M*.gguf", "*mmproj*.gguf", "*.json", "*.md"],
        "mmproj_required": True,
        "backend": "llama.cpp(降级路径)",
        "est_gb": 4.7,
        "note": "7.62B qwen2vl GGUF，12 档量化；mmproj 是否随附未核实，下载后用 /props 探测",
    },
    {
        "id": "qwen3-vl-4b-gguf",
        "repo": "Qwen/Qwen3-VL-4B-Instruct-GGUF",
        "patterns": ["*Q4_K_M*.gguf", "*mmproj*Q8_0*.gguf", "*.json", "*.md"],
        "mmproj_required": True,
        "backend": "llama.cpp(首选)",
        "est_gb": 3.0,
        "note": "官方 GGUF 仓；llama-server -hf <repo>:Q4_K_M + --mmproj；8GB 卡余量最舒服",
    },
]


def by_id(mid: str) -> dict | None:
    return next((x for x in CATALOG if x["id"] == mid), None)


def do_list() -> None:
    print(json.dumps({
        "catalog": CATALOG, "mirrors": MIRRORS,
        "dest_default": str(DEFAULT_DEST),
        "note": "镜像逐次传 endpoint=；不改 HF_ENDPOINT；断点续传由 huggingface_hub 承担",
    }, ensure_ascii=False, indent=2))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="视频反推模型下载器（v27）")
    ap.add_argument("--list", action="store_true", help="列出下载清单，不触网")
    ap.add_argument("--model", action="append", default=[], help="只下载指定 id，可重复")
    ap.add_argument("--mirror", default="hf-mirror-com", choices=list(MIRRORS),
                    help="HF 镜像（默认 hf-mirror-com 公益镜像）")
    ap.add_argument("--dest", default=str(DEFAULT_DEST), help="下载根目录")
    ap.add_argument("--dry-run", action="store_true", help="只打印规格，不下载")
    ap.add_argument("--allow-patterns", action="append", default=[],
                    help="覆盖该模型的 allow_patterns，可重复")
    a = ap.parse_args(argv)

    if a.list:
        do_list()
        return 0
    targets = [by_id(m) for m in a.model] if a.model else list(CATALOG)
    bad = [m for m, t in zip(a.model, targets) if t is None] if a.model else []
    if bad:
        print(f"未知模型 id：{bad}；用 --list 查看", file=sys.stderr)
        return 2

    endpoint = MIRRORS[a.mirror]
    dest = Path(a.dest).resolve()
    print(f"镜像 endpoint = {endpoint}")
    print(f"下载根目录 = {dest}")
    for t in targets:
        patterns = a.allow_patterns or t["patterns"]
        plan = {"id": t["id"], "repo": t["repo"], "endpoint": endpoint,
                "local_dir": str(dest / t["id"]), "allow_patterns": patterns,
                "backend": t["backend"], "est_gb": t["est_gb"],
                "mmproj_required": t["mmproj_required"], "note": t["note"]}
        print(json.dumps(plan, ensure_ascii=False))
        if a.dry_run:
            continue
        try:
            from huggingface_hub import snapshot_download
        except ImportError:
            print("缺少 huggingface_hub：在 cw-video 或系统 python 里 pip install huggingface_hub",
                  file=sys.stderr)
            return 3
        dest.mkdir(parents=True, exist_ok=True)
        out = snapshot_download(repo_id=t["repo"], local_dir=str(dest / t["id"]),
                                allow_patterns=patterns, endpoint=endpoint,
                                resume_download=True, max_workers=4)
        print(f"[ok] {t['id']} → {out}")
        if t["id"] == "transnet_v2":
            # 运行时期望的固定文件名；仓库里的导出名可能是 transnetv2.onnx
            target = Path(out) / "transnet_v2.onnx"
            if not target.is_file():
                onnx = sorted(Path(out).rglob("*.onnx"))
                if onnx:
                    onnx[0].replace(target)
                    print(f"[ort] 已规范化权重名 → {target.name}")
                else:
                    print("[ort] 仓库未随附 .onnx 权重；scene_transnet 将保持 "
                          "ORT_WEIGHTS_MISSING，需自行导出或换策略", file=sys.stderr)
        if t["mmproj_required"]:
            mm = list(Path(out).rglob("*mmproj*"))
            print(f"[mmproj] 找到 {len(mm)} 个投影文件" if mm else
                  f"[mmproj] 未找到！{t['id']} 的 llama.cpp 视觉能力未确认，"
                  "请用 /props 探测或自行转换 mmproj；不要把该模型当已验证视觉来源")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
