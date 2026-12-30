"""下载 P0 模型权重到共享 HF 缓存。
用法（任一模型环境均可）：conda run -n cw-wd14 python scripts/download_models.py [--only wd14]
可选镜像：先设置环境变量 HF_ENDPOINT=https://hf-mirror.com
注意：joycaption 为 FP16 权重约 16GB（NF4 在加载时在线量化）。
v7：Florence-2 在 transformers>=5 下必须用官方转换版权重，
    用 --only florence2-native（florence-community/Florence-2-large）；
    --only florence2 下载的 legacy 版仅供 transformers 4.4x 环境使用；
    其缓存目录可能只有 8MB 残片，不能据此判断权重完整。
v9：新增 --only joycaption-nf4（预量化 NF4，worker 会自动替代使用）与
    --only joycaption-beta-one（另一版本，需显式 hf_repo/model_path 覆盖）。
"""
import argparse


def main() -> None:
    targets = {
        "wd14": ("SmilingWolf/wd-vit-tagger-v3", ["*.onnx", "*.csv"]),
        "florence2": ("microsoft/Florence-2-large", None),  # legacy：仅 transformers 4.4x
        "florence2-native": ("florence-community/Florence-2-large", None),
        "qwen25vl-awq": ("Qwen/Qwen2.5-VL-3B-Instruct-AWQ", None),
        "qwen25vl-fp16": ("Qwen/Qwen2.5-VL-3B-Instruct", None),
        "joycaption": ("fancyfeast/llama-joycaption-alpha-two-hf-llava", None),
        # v9：缓存里常见且完整可用的两份权重，也纳入脚本便于核对/补下载
        "joycaption-nf4": ("John6666/llama-joycaption-alpha-two-hf-llava-nf4", None),
        "joycaption-beta-one": ("fancyfeast/llama-joycaption-beta-one-hf-llava", None),
    }
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", choices=list(targets.keys()))
    args = ap.parse_args()
    from huggingface_hub import snapshot_download
    for key, (repo, patterns) in targets.items():
        if args.only and key != args.only:
            continue
        print(f"下载 {repo} ...")
        path = snapshot_download(repo, allow_patterns=patterns)
        print(f"  -> {path}")


if __name__ == "__main__":
    main()
