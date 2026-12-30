"""离线权重快照自检（不加载模型、不触发推理）。

    python scripts/check_snapshots.py              # 只看报告
    python scripts/check_snapshots.py --complete joycaption   # 联网补齐（配 HF_ENDPOINT 镜像）

用于排查 `IncompleteSnapshotError` / "We couldn't connect to huggingface.co"：
列出每个 repo 的**所有**快照目录里有什么、缺哪些关键文件与权重分片。

v7 修复：v6 只看 config/preprocessor/tokenizer 三个配置文件，于是
"只有 model.safetensors.index.json、4 个权重分片一个都没下"的快照也报
"✓ 关键文件齐全 / 全部关键文件齐全，可离线加载"——假阳性。现在把
index.json 的 weight_map 与权重文件实存情况纳入判定。

v9 修复：真机上 `microsoft/Florence-2-large` 整个目录只有 8.2M，快照里
`model.safetensors` 是 8MB 残片，文件存在 ≠ 权重完整，v7/v8 仍报"齐全"。
现在按 64 MiB 下限做体积校验，并额外打印"程序实际会用哪个快照"，
区分"缓存里有"与"当前环境能用"。
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "models"))

from compat.transformers_compat import (  # noqa: E402
    ESSENTIAL_PATTERNS,
    effective_weight_sources,
    find_snapshot_dirs,
    florence_snapshot_kind,
    hub_roots,
    resolve_processor_source,
    snapshot_health,
)

MIN_WEIGHT_BYTES = 64 * 2**20  # 64 MiB：本工程 5 个真模型权重都远大于此

REPOS = {
    "wd14": "SmilingWolf/wd-vit-tagger-v3",
    "florence2": "microsoft/Florence-2-large",
    "florence2-native": "florence-community/Florence-2-large",
    "qwen25vl-awq": "Qwen/Qwen2.5-VL-3B-Instruct-AWQ",
    "qwen25vl-fp16": "Qwen/Qwen2.5-VL-3B-Instruct",
    "joycaption": "fancyfeast/llama-joycaption-alpha-two-hf-llava",
    "joycaption-nf4": "John6666/llama-joycaption-alpha-two-hf-llava-nf4",
    "joycaption-beta-one": "fancyfeast/llama-joycaption-beta-one-hf-llava",
}

# 各 worker 加载时真正会去读的文件（缺一个就该在加载前知道）
REQUIRED = {
    "wd14": ["config.json", "selected_tags.csv"],
    "florence2": ["config.json", "preprocessor_config.json"],
    "florence2-native": ["config.json", "preprocessor_config.json"],
    "qwen25vl-awq": ["config.json", "preprocessor_config.json", "tokenizer_config.json"],
    "qwen25vl-fp16": ["config.json", "preprocessor_config.json", "tokenizer_config.json"],
    "joycaption": ["config.json", "preprocessor_config.json", "tokenizer_config.json"],
    # v10：预量化 NF4 仓库通常不带 preprocessor_config.json，由主 repo 提供
    "joycaption-nf4": ["config.json", "tokenizer_config.json"],
    "joycaption-beta-one": ["config.json", "preprocessor_config.json", "tokenizer_config.json"],
}

# 可选 repo：缺了不算整体失败，但要提示
OPTIONAL = {"florence2-native", "joycaption-nf4", "joycaption-beta-one"}


def describe(key: str, repo: str, path: Path) -> tuple[bool, list[str]]:
    """打印单个快照目录的详情，返回 (是否可用, 问题清单)。"""
    h = snapshot_health(repo, path, MIN_WEIGHT_BYTES)
    w: dict = h["weight_issues"]
    missing_cfg = [f for f in REQUIRED[key] if f not in h["files"]]
    missing_shards = w["missing"]
    problems: list[str] = []
    print(f"  快照：{path}")
    print(f"  文件 {h['file_count']} 个；权重 {len(w['weights'])} 个；"
          f"config={h['has_config']} weights={bool(w['weights'])} "
          f"index={w['has_index']} 分片完整={w['complete']}")
    if w["sizes"]:
        print("  权重体积：" + ", ".join(
            f"{n}={s / 2**20:.1f}MiB" for n, s in w["sizes"].items()))
    print(f"  现有文件：{', '.join(h['files'][:40]) or '(空)'}"
          + (" ..." if len(h["files"]) > 40 else ""))
    if missing_cfg:
        problems.append("缺关键配置文件：" + ", ".join(missing_cfg))
    if "preprocessor_config.json" not in h["files"]:
        # v10：processor 配置允许来自别的 repo（预量化仓库的常见形态）
        alt = resolve_processor_source(repo, path)
        if alt and alt != path:
            print(f"  ℹ processor 配置另取：{alt}")
        elif alt is None:
            problems.append("缺 processor 配置（preprocessor_config.json），"
                            "且主 repo / 同模型其它 repo 也未提供")
    if w["has_index"] and missing_shards:
        problems.append("【真缺权重分片】" + ", ".join(missing_shards[:8])
                        + (" ..." if len(missing_shards) > 8 else ""))
    elif not w["weights"]:
        problems.append("【真缺权重】目录里没有任何权重文件")
    elif w["all_tiny"]:
        problems.append("【权重文件疑似残片】全部权重均小于 "
                        f"{MIN_WEIGHT_BYTES // 2**20}MiB："
                        + ", ".join(w["tiny"][:8]))
    kind = None
    if key.startswith("florence2"):
        kind = florence_snapshot_kind(path)
        print(f"  格式：{kind}"
              + ("（legacy 远端代码权重，与 transformers>=5 原生加载不兼容；"
                 "请改用 florence2-native 权重）"
                 if kind == "legacy" else ""))
        if kind == "legacy":
            problems.append("格式不兼容当前 transformers>=5（文件齐全也不能直接用）")
    for msg in problems:
        print(f"  ✗ {msg}")
    if not problems:
        print("  ✓ 配置与权重齐全")
    return not problems, problems


def print_effective(src: dict) -> None:
    """打印程序实际会选用哪个快照，避免"缓存里有"与"当前能用"混淆。"""
    print("程序实际使用的权重源（自动选源，无需手填 model_path）：")
    for mid, key in src["effective"].items():
        if key == "none":
            print(f"  ✗ {mid}: 无可用快照")
            continue
        r = src[key]
        print(f"  {'✓' if r['usable'] else '✗'} {mid} ← [{key}] {r['repo']}"
              f" → {r['path'] or '(无快照)'}")
        p = r.get("processor_source")
        if p and r["usable"] and p != r["path"]:
            print(f"      processor ← {p}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--complete", choices=list(REPOS),
                    help="联网补齐全量快照（需配 HF_ENDPOINT 镜像）")
    args = ap.parse_args()

    print("hub 缓存根目录：")
    for r in hub_roots():
        print(f"  {r} {'(存在)' if r.is_dir() else '(不存在)'}")
    print("离线模式：", "关闭（CW_OFFLINE=0）" if os.environ.get("CW_OFFLINE", "1") == "0" else "开启")
    print("必需文件模式：", ", ".join(ESSENTIAL_PATTERNS))
    print(f"权重体积下限：{MIN_WEIGHT_BYTES // 2**20} MiB（低于则视为残片）")
    print()

    if args.complete:
        from huggingface_hub import snapshot_download

        repo = REPOS[args.complete]
        print(f"联网补齐 {repo} ...")
        print("  ->", snapshot_download(repo, local_files_only=False))
        return 0

    bad: list[str] = []
    for key, repo in REPOS.items():
        dirs = find_snapshot_dirs(repo)
        print(f"[{key}] {repo}")
        if not dirs:
            print("  ✗ 未找到任何 snapshots 目录")
            if key not in OPTIONAL:
                bad.append(key)
            print()
            continue
        usable_any = False
        for d in dirs:
            ok, _ = describe(key, repo, d)
            usable_any |= ok
        if not usable_any and key not in OPTIONAL:
            bad.append(key)
        print()

    eff = effective_weight_sources(MIN_WEIGHT_BYTES)
    all_ok = all(eff[k]["usable"] for k in eff["effective"].values() if k != "none")
    print_effective(eff)
    print()
    if bad and all_ok:
        print(f"提示：{len(bad)} 个主 repo 自身不完整（{', '.join(bad)}），"
              "但自动选源已全部命中替代快照，不影响加载与推理。")
        print("主 repo 全部可用（自动选源已覆盖缺项）。")
        return 0
    if bad:
        print(f"{len(bad)} 个主 repo 不完整：{', '.join(bad)}。补齐方式：")
        print("  HF_ENDPOINT=https://hf-mirror.com python scripts/download_models.py --only <key>")
        print("  或把完整目录填到 设置 → 模型配置 → model_path 跳过 hub 解析")
        print("  提示：若「程序实际使用的权重源」里对应模型已是 ✓，"
              "说明 worker 会自动改用替代快照，无需补齐主 repo。")
        if "florence2" in bad:
            print("  transformers>=5 请改用官方转换版权重："
                  " HF_ENDPOINT=https://hf-mirror.com python scripts/download_models.py --only florence2-native")
        return 1
    print("主 repo 全部可用（可选 repo 缺失不影响自动选源）。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
