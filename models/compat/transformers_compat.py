"""模型侧 transformers 版本兼容工具（不属于 server/app，不破坏架构契约）。

放在 models/compat 下由各 worker.py 自行加入 sys.path 后导入，避免主服务
包内出现 torch/transformers 相关 import。
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

# 加载模型真正需要的文件；刻意不含 *.md / LICENSE / .gitattributes 等附带文件。
# huggingface_hub 2.x 的 snapshot_download(local_files_only=True) 会对
# 缓存树里的**所有**文件做完整性校验，缺一个许可证文件就抛 IncompleteSnapshotError，
# 哪怕权重和配置齐全。传 allow_patterns 可把校验范围限定在必需文件上。
ESSENTIAL_PATTERNS = [
    "*.json", "*.safetensors", "*.bin", "*.onnx", "*.csv",
    "*.txt", "*.model", "*.py", "*.jinja", "*.yaml", "*.yml",
]
WEIGHT_SUFFIXES = (".safetensors", ".bin", ".onnx", ".pth", ".msgpack", ".npz")


def transformers_version() -> tuple[int, int]:
    """返回 (major, minor)；未安装或非标准版本号返回 (0, 0)。"""
    try:
        import transformers

        m = re.match(r"(\d+)\.(\d+)", getattr(transformers, "__version__", "0"))
        return (int(m.group(1)), int(m.group(2))) if m else (0, 0)
    except Exception:
        return (0, 0)


def dtype_kwargs(dtype) -> dict:
    """transformers>=4.56 起 `torch_dtype` 改名为 `dtype`（v5 移除旧名）。

    按实际安装版本选关键字：既消除 `torch_dtype is deprecated` 警告，
    也避免在只认旧名的 4.4x 环境里传 `dtype` 直接失败。
    """
    major, minor = transformers_version()
    if (major, minor) >= (4, 56):
        return {"dtype": dtype}
    return {"torch_dtype": dtype}


def patch_legacy_attn_flags() -> str:
    """兼容 transformers>=4.54 与 Florence-2 远端代码（trust_remote_code=True）。

    新版在 `PreTrainedModel.__init__` 内就做注意力实现自动选择并检查
    `_supports_sdpa`；Florence-2 的 modeling_florence2.py 要么没定义该属性，
    要么写成代理 `self.language_model` 的 @property，而此时子模块尚未赋值，
    于是加载阶段直接抛
    `AttributeError: 'Florence2ForConditionalGeneration' object has no
    attribute '_supports_sdpa'`。

    两道防御：补齐缺失的类属性；把这类 AttributeError 收敛为 eager 注意力
    （用户显式请求 sdpa/flash 时仍照原样抛）。补丁只作用于本 worker 进程，
    不改 HF 缓存里的远端代码，也不触碰主服务进程。
    """
    try:
        from transformers import modeling_utils
    except Exception:
        return ""
    ptm = getattr(modeling_utils, "PreTrainedModel", None)
    if ptm is None:
        return ""
    for attr in ("_supports_sdpa", "_supports_flash_attn_2", "_supports_flex_attn"):
        if not hasattr(ptm, attr):
            try:
                setattr(ptm, attr, False)
            except Exception:
                pass
    patched = []
    for name in ("get_correct_attn_implementation", "_check_and_adjust_attn_implementation"):
        orig = getattr(ptm, name, None)
        if orig is None or getattr(orig, "_cw_legacy_patch", False):
            continue

        def make_wrapper(fn):
            def wrapper(self, *args, **kwargs):
                try:
                    return fn(self, *args, **kwargs)
                except AttributeError as e:
                    msg = str(e)
                    keys = ("_supports_sdpa", "_supports_flash_attn_2", "_supports_flex_attn")
                    if any(k in msg for k in keys):
                        requested = args[0] if args else kwargs.get("requested_attention")
                        if requested is None:
                            requested = kwargs.get("attn_implementation")
                        if requested in ("sdpa", "flex_attention",
                                         "flash_attention_2", "flash_attention_3"):
                            raise
                        return "eager"
                    raise
            wrapper._cw_legacy_patch = True
            return wrapper

        try:
            setattr(ptm, name, make_wrapper(orig))
            patched.append(name)
        except Exception:
            pass
    return "eager-fallback:" + ",".join(patched) if patched else ""


def patch_florence_processor_tokenizer() -> str:
    """兼容 transformers v5 与 microsoft/Florence-2-large 的远端 processor 代码。

    v5 把 Florence-2 收编为原生集成，但 repo 里旧的 `processing_florence2.py`
    仍可能被 `trust_remote_code=True` 拉起，它直接读
    `tokenizer.additional_special_tokens`；v5 的 RobertaTokenizer/BartTokenizer
    不再提供该属性 → `AttributeError: RobertaTokenizer has no attribute
    additional_special_tokens`，加载在 processor 阶段失败。

    给相关 tokenizer 类补一个空列表类属性作为兜底（远端代码随后会调用
    `add_special_tokens` 补齐所需 token），不影响原生 processor 路径。
    """
    import importlib

    patched: list[str] = []
    for mod_name, cls_name in (
        ("transformers.models.roberta.tokenization_roberta", "RobertaTokenizer"),
        ("transformers.models.roberta.tokenization_roberta_fast", "RobertaTokenizerFast"),
        ("transformers.models.bart.tokenization_bart", "BartTokenizer"),
        ("transformers.models.bart.tokenization_bart_fast", "BartTokenizerFast"),
    ):
        try:
            cls = getattr(importlib.import_module(mod_name), cls_name, None)
            if cls is None or hasattr(cls, "additional_special_tokens"):
                continue
            setattr(cls, "additional_special_tokens", [])
            patched.append(cls_name)
        except Exception:
            pass
    return "processor-tokenizer:" + ",".join(patched) if patched else ""


def load_florence_processor(repo: str, local_dir: str | Path | None = None):
    """优先用 transformers 原生 processor（不带 trust_remote_code）。

    返回 (processor, mode)；mode 进 `model_load_info` 事件，方便确认本机走哪条路径。
    v5 原生 `Florence2Processor` 与旧远端代码混用是加载失败的主因，所以顺序是
    「本地 snapshot → repo 原生 → 本地 snapshot 远端代码 → repo 远端代码」。
    """
    from transformers import AutoProcessor

    sources = list(dict.fromkeys(
        str(s) for s in (local_dir, repo) if s is not None and str(s)))
    attempts: list[str] = []
    for src in sources:
        for kwargs in ({}, {"trust_remote_code": True}):
            try:
                proc = AutoProcessor.from_pretrained(src, **kwargs)
                mode = ("native" if not kwargs else "remote") + ":" + src
                return proc, mode
            except Exception as e:
                attempts.append(f"{src} kwargs={kwargs}: {type(e).__name__}: {e}")
    raise RuntimeError("Florence-2 processor 加载失败，尝试顺序：\n" + "\n".join(attempts))


def hub_roots() -> list[Path]:
    """可能的 HF hub 缓存根目录（按优先级）。"""
    roots: list[Path] = []
    for key, suffix in (("HF_HUB_CACHE", None), ("HF_HOME", "hub"),
                        ("HUGGINGFACE_HUB_CACHE", None)):
        val = os.environ.get(key)
        if val:
            p = Path(val).expanduser()
            roots.append(p / suffix if suffix else p)
    roots.append(Path.home() / ".cache" / "huggingface" / "hub")
    return list(dict.fromkeys(r.resolve() for r in roots))


def find_snapshot_dirs(repo: str) -> list[Path]:
    """直接列出 hub 缓存里的 snapshot 目录，绕开 hub 的严格完整性校验。"""
    folder = "models--" + repo.replace("/", "--")
    out: list[Path] = []
    for root in hub_roots():
        base = root / folder / "snapshots"
        if not base.is_dir():
            continue
        for d in base.iterdir():
            if d.is_dir():
                out.append(d)
    return sorted(out, key=lambda p: p.stat().st_mtime, reverse=True)


def snapshot_weight_issues(path: Path, min_weight_bytes: int = 0) -> dict:
    """检查权重分片是否齐全（v7：check_snapshots 假阳性的根因就在这里）。

    有 `*.index.json` 时以 weight_map 引用的分片为准——只有 index 没有分片，
    或只下了其中几片，都是**真缺权重**，不能因为配置文件齐全就报"可离线加载"。

    v9：`min_weight_bytes > 0` 时额外做体积校验。真机上
    `microsoft/Florence-2-large` 整个缓存目录只有 8.2M，快照里那个
    `model.safetensors` 其实是个 8MB 的残片/占位文件——"文件存在"不等于
    "权重完整"。传给自检与安装向导即可把这类目录标为不可用。默认 0
    保持旧行为（worker 选源与单测不受影响）。
    """
    d = Path(path)
    expected: list[str] = []
    has_index = False
    for idx in sorted(d.glob("*.index.json")):
        try:
            data = json.loads(idx.read_text(encoding="utf-8"))
            wm = data.get("weight_map") or {}
            if wm:
                has_index = True
                expected = sorted(set(str(x) for x in wm.values()))
        except Exception:
            continue
    try:
        weights = sorted(p.name for p in d.iterdir()
                         if p.is_file() and p.name.endswith(WEIGHT_SUFFIXES))
    except OSError:
        weights = []
    tiny: list[str] = []
    sizes: dict[str, int] = {}
    for name in weights:
        try:
            size = (d / name).stat().st_size
            sizes[name] = size
            if min_weight_bytes and size < min_weight_bytes:
                tiny.append(name)
        except OSError:
            pass
    # 所有权重文件都过小 → 视为不完整；只要有一个达标就认为有真权重
    all_tiny = bool(weights) and len(tiny) == len(weights)
    missing = [f for f in expected if not (d / f).is_file()]
    base = {"has_index": has_index, "expected": expected, "missing": missing,
            "weights": weights, "has_weights": bool(weights),
            "tiny": tiny, "all_tiny": all_tiny, "sizes": sizes,
            "min_weight_bytes": min_weight_bytes}
    complete = bool(weights) and not missing and not all_tiny
    return {**base, "complete": complete}


def florence_snapshot_kind(path: Path) -> str:
    """判定 Florence-2 快照格式：legacy（远端代码 + pytorch_model.bin）/ native。

    transformers>=5 的原生 `Florence2ForConditionalGeneration` 只能配 native
    权重（florence-community 转换版）；legacy 权重必须走 trust_remote_code，
    在 v5 下会出现 tied embeddings MISSING 与 attention mask 尺寸冲突。
    """
    d = Path(path)
    files = {p.name for p in d.iterdir() if p.is_file()}
    if "modeling_florence2.py" in files or "pytorch_model.bin" in files:
        return "legacy"
    if any(f.endswith(".safetensors") for f in files):
        return "native"
    return "unknown"


def florence_config_matches(path: Path) -> bool:
    """确认 config.json 真是 Florence-2 的配置，防止误把同缓存里的其它模型当权重。

    v8：仅靠文件名后缀与关键词匹配还不够稳；native/unknown 分支加载前再核一次
    architectures / model_type，杜绝"缓存里有个带 safetensors 的无关模型就拿来加载"。
    """
    try:
        cfg = json.loads((Path(path) / "config.json").read_text(encoding="utf-8"))
    except Exception:
        return False
    if not isinstance(cfg, dict):
        return False
    arch = " ".join(str(x) for x in (cfg.get("architectures") or []))
    tc = cfg.get("text_config") or {}
    blob = " ".join((arch, str(cfg.get("model_type") or ""),
                     str(tc.get("model_type") or "") if isinstance(tc, dict) else ""))
    if "florence" in blob.lower():
        return True
    # 显式排除缓存里常见的其它模型，避免 config 里没写 model_type 时误判
    mt = str(cfg.get("model_type") or "").lower()
    if mt and any(x in mt for x in ("clip", "llama", "qwen", "bart", "bert",
                                    "whisper", "siglip", "vit", "resnet", "timm")):
        return False
    # 结构兜底：Florence2Config 一定有 text_config，且带 image_token_id /
    # vision_config 之一，兼容官方转换版可能不写 architectures 的情况
    if isinstance(cfg.get("text_config"), dict) and (
            "image_token_id" in cfg or cfg.get("vision_config")):
        return True
    return False


# AutoProcessor 真正要读的文件。预量化 repo 常只带权重 + tokenizer 三件套，
# 把 preprocessor_config.json / processor_config.json 留在原始 repo（v10 实测）。
PROCESSOR_REQUIRED = ("preprocessor_config.json", "tokenizer_config.json")


def has_processor_files(path: Path, required: tuple[str, ...] = PROCESSOR_REQUIRED) -> bool:
    """目录是否自带完整的 processor 配置（不依赖其它 repo 补齐）。"""
    d = Path(path)
    return d.is_dir() and all((d / f).is_file() for f in required)


def resolve_processor_source(repo: str, model_src: Path | str,
                             required: tuple[str, ...] = PROCESSOR_REQUIRED) -> Path | None:
    """为权重快照找 processor 配置目录，返回 None 表示找不到。

    v10：用户缓存里 `John6666/...-alpha-two-hf-llava-nf4`（5.6G 预量化权重）
    只有权重分片 + tokenizer.json / tokenizer_config.json / special_tokens_map.json，
    **没有 preprocessor_config.json**；而主 repo
    `fancyfeast/...-alpha-two-hf-llava`（8.9M）恰好带全套 processor 配置。
    模型权重从 NF4 目录加载、processor 从主 repo 目录加载，是这类预量化 repo
    的标准用法，也避免了让 AutoProcessor 去联网或报
    "Can't load image processor for ..."。

    查找顺序：权重目录自身 → 主 repo 的所有快照 → 同模型其它 repo 快照
    （严格 AND 关键词，不会串到 beta-one 等别的版本）。
    """
    src = Path(model_src)
    candidates: list[Path] = [src]
    for d in find_snapshot_dirs(repo):
        if d not in candidates:
            candidates.append(d)
    for a in find_alt_snapshots(repo):
        p = Path(a["path"])
        if p not in candidates:
            candidates.append(p)
    for c in candidates:
        if has_processor_files(c, required):
            return c
    return None


def best_snapshot(repo: str, min_weight_bytes: int = 0,
                  require_files: list[str] | None = None) -> dict:
    """给定 repo 的最佳本地快照（供自检/安装向导显示"实际会用哪个"）。

    v9：把"目录存在"升级为"快照可用"，与 worker 选源口径一致。
    """
    dirs = find_snapshot_dirs(repo)
    reports = [snapshot_health(repo, d, min_weight_bytes) for d in dirs]
    for r in reports:
        if r["usable"] and all(f in r["files"] for f in (require_files or [])):
            p = Path(r["path"])
            return {"repo": repo, "usable": True, "path": r["path"],
                    "file_count": r["file_count"],
                    "weight_issues": r["weight_issues"],
                    "processor_ready": has_processor_files(p),
                    "processor_source": str(resolve_processor_source(repo, p)
                                            or p),
                    "dirs": len(reports)}
    return {"repo": repo, "usable": False, "path": reports[0]["path"] if reports else None,
            "weight_issues": reports[0]["weight_issues"] if reports else None,
            "processor_ready": False, "processor_source": None,
            "dirs": len(reports)}


def effective_weight_sources(min_weight_bytes: int = 0) -> dict:
    """项目实际会用的权重源（含自动替代规则），供自检与 /api/system/deps 展示。

    - florence2：优先官方转换版 `florence-community/Florence-2-large`（native），
      其次才是 microsoft 的 legacy 权重（transformers>=5 下不可用）。
    - joycaption：优先 alpha-two 主 repo，缺失时自动用预量化 NF4 版；
      beta-one 只在显式 hf_repo 覆盖时使用。
    """
    fl_primary = "florence-community/Florence-2-large"
    fl_legacy = "microsoft/Florence-2-large"
    jc_primary = "fancyfeast/llama-joycaption-alpha-two-hf-llava"
    jc_nf4 = "John6666/llama-joycaption-alpha-two-hf-llava-nf4"
    jc_beta = "fancyfeast/llama-joycaption-beta-one-hf-llava"
    out: dict = {}
    for key, repo in (("wd14", "SmilingWolf/wd-vit-tagger-v3"),
                      ("florence2-native", fl_primary),
                      ("florence2-legacy", fl_legacy),
                      ("qwen25vl-awq", "Qwen/Qwen2.5-VL-3B-Instruct-AWQ"),
                      ("qwen25vl-fp16", "Qwen/Qwen2.5-VL-3B-Instruct"),
                      ("joycaption", jc_primary),
                      ("joycaption-nf4", jc_nf4),
                      ("joycaption-beta-one", jc_beta)):
        out[key] = best_snapshot(repo, min_weight_bytes)
    out["effective"] = {
        "florence-2-large": ("florence2-native" if out["florence2-native"]["usable"]
                             else "florence2-legacy"),
        "joycaption-alpha-two-nf4": ("joycaption" if out["joycaption"]["usable"]
                                     else "joycaption-nf4"
                                     if out["joycaption-nf4"]["usable"] else "none"),
        "wd14-vit-tagger-v3": "wd14",
        "qwen25-vl-3b-awq": "qwen25vl-awq",
        "qwen25-vl-3b-fp16": "qwen25vl-fp16",
    }
    return out


def find_alt_snapshots(repo: str, keyword: str | None = None) -> list[dict]:
    """在 hub 缓存里找同模型的**其它 repo 快照**（可当 model_path 用）。

    例如 JoyCaption 主 repo 缺权重分片时，缓存里往往有
    `models--John6666--llama-joycaption-alpha-two-hf-llava-nf4`（预量化 NF4）
    或 Florence 的 florence-community 转换版。返回按可用性排序的候选。
    """
    kw = (keyword or repo.split("/")[-1]).lower()
    # v8：必须**同时**命中所有辨识度高的词，且忽略纯数字与过短词。
    # v7 用 any("florence", "large") 会把 openai--clip-vit-large-patch14 也当成
    # Florence-2 的替代快照，真机缓存越丰富越容易误加载无关权重。
    parts = [x for x in kw.replace("-", "_").split("_") if len(x) > 3 and not x.isdigit()]
    hints = parts[:3] if parts else [kw]
    own = "models--" + repo.replace("/", "--")
    out: list[dict] = []
    for root in hub_roots():
        if not root.is_dir():
            continue
        for folder in sorted(root.glob("models--*")):
            if folder.name == own:
                continue
            name = folder.name.lower()
            if not all(h in name for h in hints):
                continue
            base = folder / "snapshots"
            if not base.is_dir():
                continue
            for d in base.iterdir():
                if not d.is_dir():
                    continue
                h = snapshot_health(repo, d)
                w = snapshot_weight_issues(d)
                out.append({"path": str(d), "repo_folder": folder.name,
                            "config": h["has_config"],
                            "file_count": h["file_count"],
                            "weights": w["weights"],
                            "usable": h["has_config"] and w["complete"]})
    return sorted(out, key=lambda r: (r["usable"], len(r["weights"]), r["file_count"]),
                  reverse=True)


def snapshot_health(repo: str, path: Path, min_weight_bytes: int = 0) -> dict:
    """快照可用性报告：配置、权重、附带文件是否齐全。"""
    try:
        files = sorted(p.name for p in path.iterdir() if p.is_file())
    except OSError:
        files = []
    weights = [f for f in files if f.endswith(WEIGHT_SUFFIXES)]
    w = snapshot_weight_issues(Path(path), min_weight_bytes)
    return {"path": str(path), "files": files, "file_count": len(files),
            "has_config": "config.json" in files,
            "weights": weights, "has_weights": bool(weights),
            "weight_issues": w,
            "usable": "config.json" in files and w["complete"]}


def resolve_offline_snapshot(repo: str, local_files_only: bool = True,
                             allow_patterns: list[str] | None = None,
                             require_files: list[str] | None = None) -> Path:
    """把 HF repo 解析为**可直接 from_pretrained 的本地目录**。

    三道防线，杜绝联网校验与"缓存里明明有权重却报连不上 HF"：
      1. `snapshot_download(..., allow_patterns=必需文件)` —— 让 hub 2.x 的
         IncompleteSnapshotError 只检查权重/配置，不因缺 LICENSE/README 失败；
      2. 直接扫描 `<hub>/models--.../snapshots/*/`，挑一个含 config.json + 权重
         的目录返回（纯本地目录传给 from_pretrained 不会触发任何 hub 校验）；
      3. 都失败才抛带诊断信息的错误，给出 CW_OFFLINE=0 / model_path 两条出路。

    `CW_OFFLINE=0` 时允许 snapshot_download 联网补全（配 HF_ENDPOINT 镜像）。

    v9：显式传 `cache_dir` 取自 `hub_roots()[0]`。huggingface_hub 在**模块导入时**
    就把 HF_HUB_CACHE / HF_HOME 固化进 constants，之后改环境变量（或测试
    monkeypatch）不再生效；不传 cache_dir 就会出现"我们扫 tmp 缓存、
    snapshot_download 却返回 /mnt/h/... 真实缓存"的口径分裂，真机上表现为
    两个 pytest 用例挂、worker 也可能拿到非预期快照。
    """
    try:
        from huggingface_hub import snapshot_download
    except Exception:
        # 没装 hub 库也照样能走"直接扫描 snapshots/"这条纯本地路径
        snapshot_download = None

    patterns = allow_patterns if allow_patterns is not None else ESSENTIAL_PATTERNS
    online_ok = os.environ.get("CW_OFFLINE", "1") == "0"
    attempts: list[str] = []
    if snapshot_download is not None:
        try:
            roots = hub_roots()
            kw: dict = {"local_files_only": local_files_only, "cache_dir": str(roots[0])}
            if local_files_only:
                kw["allow_patterns"] = patterns
            elif not online_ok:
                # CW_OFFLINE 默认开启时，即使是调用方要求联网也保持离线
                kw["local_files_only"] = True
                kw["allow_patterns"] = patterns
            path = Path(snapshot_download(repo, **kw))
            if not require_files or all((path / f).exists() for f in require_files):
                return path
            attempts.append("snapshot_download: 快照缺 " + ", ".join(
                f for f in require_files if not (path / f).exists()))
        except Exception as e:
            attempts.append(f"snapshot_download: {type(e).__name__}: {e}")

    dirs = find_snapshot_dirs(repo)
    reports = [snapshot_health(repo, d) for d in dirs]
    for r in reports:
        if (r["usable"] and r["weight_issues"]["complete"]
                and all(f in r["files"] for f in (require_files or []))):
            return Path(r["path"])
    detail = ""
    missing_shards: list[str] = []
    if reports:
        best = reports[0]
        missing_shards = best["weight_issues"]["missing"]
        detail = (f"；已找到 {len(reports)} 个快照目录，最近一个 {best['path']} "
                  f"含 {best['file_count']} 个文件，"
                  f"has_config={best['has_config']} "
                  f"has_weights={best['has_weights']}")
        if missing_shards:
            detail += ("；【真缺权重分片】" + ", ".join(missing_shards[:8])
                       + (" ..." if len(missing_shards) > 8 else ""))
        elif not best["has_weights"]:
            detail += "；【真缺权重】目录里没有任何权重文件"
    alts = find_alt_snapshots(repo)
    alt_hint = ""
    if alts:
        usable = [a for a in alts if a["usable"]][:2]
        if usable:
            alt_hint = ("；④ 缓存里发现可直接用作 model_path 的替代快照："
                        + " | ".join(a["path"] for a in usable))
    reason = ("缓存缺权重分片（不是缺 LICENSE/README 之类附带文件），"
              "必须补齐下载或换用替代快照") if missing_shards else "缓存缺关键文件"
    raise RuntimeError(
        f"权重 {repo} 不在本地 HF 缓存：{reason}。"
        + " | ".join(attempts) + detail
        + "；补齐办法：① 在启动服务的 shell 设 CW_OFFLINE=0（必要时配 "
          "HF_ENDPOINT=https://hf-mirror.com）并跑 scripts/download_models.py "
          "--only <key>；② 或把已有完整快照目录填到 设置 → 模型配置 → model_path；"
          "③ 运行 python scripts/check_snapshots.py 查看缺了哪些文件"
          + alt_hint)


def apply_chat_template_text(processor, conversation, **kwargs) -> str:
    """统一拿到**纯文本** prompt，兼容 tokenizer / processor 的 apply_chat_template 差异。

    transformers v5 的 ProcessorMixin.apply_chat_template 在某些组合下默认
    `tokenize=True`（返回 BatchEncoding/tensor），把它再传给
    `processor(text=prompt, ...)` 会直接报类型错误。这里显式要求 tokenize=False，
    并对非 str 返回值做解码兜底。
    """
    kw = {"tokenize": False, "add_generation_prompt": True}
    kw.update(kwargs)
    try:
        out = processor.apply_chat_template(conversation, **kw)
    except TypeError:
        # 极少数 processor 不接受 tokenize 关键字
        out = processor.apply_chat_template(
            conversation, add_generation_prompt=kw.get("add_generation_prompt", True))
    if isinstance(out, str):
        return out
    if isinstance(out, (list, tuple)) and out and isinstance(out[0], str):
        return out[0]
    dec = getattr(processor, "batch_decode", None) or getattr(
        getattr(processor, "tokenizer", None), "batch_decode", None)
    ids = getattr(out, "input_ids", out)
    if dec is not None:
        return dec(ids, skip_special_tokens=False)[0]
    raise RuntimeError("apply_chat_template 返回了非文本结果且无法解码")


def expand_image_tokens(tokens: list[int], image_token_index: int,
                        image_seq_length: int) -> list[int]:
    """把模板里单个 image token 展开成 image_seq_length 个（官方 NF4 README）。

    transformers 的 LlavaProcessor 会自动做这件事；官方 NF4 预量化仓库要求
    绕开 processor（"the image module's processor has some buggy behavior"），
    于是必须手工展开，否则 vision 特征与文本序列长度对不上。
    """
    if not image_seq_length or image_token_index is None:
        return list(tokens)
    out: list[int] = []
    for t in tokens:
        if int(t) == int(image_token_index):
            out.extend([int(image_token_index)] * int(image_seq_length))
        else:
            out.append(int(t))
    return out


def joycaption_nf4_pixel_values(image, torch, TVF, dtype, image_size: int = 384):
    """官方 NF4 README 的图像预处理：绕开 AutoProcessor 的 image processor。

    `LANCZOS resample requires torchvision >= 0.27 ... Falling back to BICUBIC`
    就来自 processor 内部走 torchvision CUDA 后端的 resize；官方做法直接用
    PIL LANCZOS resize 到 384×384，再 /255 + normalize([0.5],[0.5]) 转
    bfloat16，既避开后端差异，也保证与预量化 vision tower 的数值口径一致。
    TVF 为 None 时用 numpy/torch 手算同样的归一化。
    """
    from PIL import Image

    if image.size != (image_size, image_size):
        image = image.resize((image_size, image_size), Image.LANCZOS)
    image = image.convert("RGB")
    if TVF is not None:
        pv = TVF.pil_to_tensor(image).unsqueeze(0) / 255.0
        pv = TVF.normalize(pv, [0.5], [0.5])
        return pv.to(dtype)
    import numpy as np
    arr = np.asarray(image, dtype=np.float32).transpose(2, 0, 1)[None] / 255.0
    arr = (arr - 0.5) / 0.5
    return torch.from_numpy(arr).to(dtype)


def _named_modules_compat(model):
    """named_modules() 的兼容版：真模型用原生 API，stub/测试替身走属性递归。"""
    fn = getattr(model, "named_modules", None)
    if callable(fn):
        try:
            return list(fn())
        except Exception:
            pass
    out: list[tuple[str, object]] = []
    seen: set[int] = set()

    def walk(obj, prefix: str, depth: int) -> None:
        if depth > 8 or id(obj) in seen:
            return
        seen.add(id(obj))
        d = getattr(obj, "__dict__", None)
        if not isinstance(d, dict):
            return
        for k, v in list(d.items()):
            if k.startswith("_"):
                continue
            name = f"{prefix}.{k}" if prefix else k
            out.append((name, v))
            walk(v, name, depth + 1)

    walk(model, "", 0)
    return out


def restore_vision_head_out_proj(model, torch, dtype, device=None) -> dict:
    """恢复**所有**被 bnb 打包、会被直接取 `.weight` 送进 F.linear 的
    attention 投影层（v19）。

    官方 4bit JoyCaption 实现（NF4 仓库 README、joycaption_vqatest1_4bit.py、
    joy-caption-pre-alpha-mod、ComfyUI LayerStyle）在 from_pretrained 后都做：

        attention = llava_model.vision_tower.vision_model.head.attention
        attention.out_proj = torch.nn.Linear(attention.embed_dim,
            attention.embed_dim, device=device, dtype=MODEL_NATIVE_DTYPE)

    注释："it is not dynamically quantizable"。`nn.MultiheadAttention.forward`
    通过 `F.multi_head_attention_forward` **直接取 `self.out_proj.weight`**，
    绕过 `Linear4bit.forward`，于是打包权重被当普通 weight 送进 F.linear，
    报 `(1x1152) @ (1x331776)`。与 device_map / dtype / processor 契约无关。

    v19 真机结论（用户 v16 日志 `运行时自愈后仍失败：scan_mode=named-out-proj,
    repaired=[...layers.12.self_attn.out_proj, ...layers.13...]`）：
      · `previous_weight_dtype: torch.bfloat16` → 该 NF4 检查点用了
        `bnb_4bit_quant_storage=torch.bfloat16`，每元素装 4 个 4bit 值，
        打包权重 shape 为 (1, 1152*1152/4=331776)，**不是 uint8**；
      · SigLIP/CLIP 视觉塔有 24+ 个 `encoder.layers.N.self_attn.out_proj`，
        v16 的 `order[:12]` 上限导致加载期只修前 12 个、运行时自愈再修
        12 个，剩下的仍在 forward 里，所以"修了却还报同样的错"；
      · transformers 5 的 `self_attn` 未必是 `nn.MultiheadAttention`
        （可能是自定义 SiglipAttention），所以只靠 isinstance 会漏。

    v19 做法（对齐用户"方案一"）：
      1. 用 isinstance + duck typing 找 MHA-like 模块，显式补 out_proj 进模块表；
      2. **无 12 上限**：把所有打包的 `out_proj` / `MHA.out_proj` 全部恢复
         （通常 ≤ 32 个 1152×1152 投影，bf16 约 70MB，显存可接受），
         绝不触碰 LLM 的其它 4bit 线性层（8GB 红线）；
      3. 解包链：`bnb.functional.dequantize_4bit(w, quant_state)` →
         `Params4bit.dequantize()` → 官方回退（随机初始化普通 nn.Linear）；
         优先还原真实权重，避免画质损失；
      4. 替换后同步 `_modules`，并**复查** `remaining_packed_out_proj`；
      5. `all_packed` 只列不改，便于下一轮精确定位。
    """
    mods = dict(_named_modules_compat(model))
    vision_names = [n for n in mods if "vision" in n.lower()]
    out: dict = {"attempted": True, "restored": False, "repaired": [],
                 "scanned": len(mods), "vision_modules": len(vision_names),
                 "candidates": [], "mha_modules": [], "all_packed": []}

    def packed_of(m):
        w = getattr(m, "weight", None)
        if w is None:
            return None, False
        p = (getattr(w, "dtype", None) == torch.uint8
             or "4bit" in type(m).__name__.lower()
             or "bitsandbytes" in type(m).__module__
             or hasattr(w, "quant_state") or hasattr(w, "_quant_state"))
        return w, bool(p)

    # ---- 1. MHA-like 识别：isinstance + duck typing，显式补 out_proj ----
    mha_cls = getattr(getattr(torch, "nn", None), "MultiheadAttention", None)
    mha_out_names: list[str] = []
    extra: dict = {}
    for name, mod in list(mods.items())[:8000]:
        try:
            is_mha = mha_cls is not None and isinstance(mod, mha_cls)
        except TypeError:
            is_mha = False
        if not is_mha:
            tn = type(mod).__name__.lower()
            is_mha = ("multiheadattention" in tn
                      or (getattr(mod, "out_proj", None) is not None
                          and getattr(mod, "embed_dim", None) is not None))
        if is_mha:
            out["mha_modules"].append(name)
            proj = getattr(mod, "out_proj", None)
            if proj is not None:
                oname = f"{name}.out_proj" if name else "out_proj"
                mha_out_names.append(oname)
                # named_modules() 不一定下探到 MHA 的普通属性；显式补进模块表，
                # 同时保证 parent（MHA 本身）可被 rpartition 找到。
                extra[oname] = proj
    if extra:
        mods.update(extra)
        out["scanned"] = len(mods)

    # ---- 2. 收集打包层（含只列不改的全模型清单） ----
    candidates: list = []
    mha_out: list[str] = []
    named_out: list[str] = []
    vision_packed: list[str] = []
    head_packed: list[str] = []
    for name, mod in list(mods.items())[:8000]:
        w, packed = packed_of(mod)
        if w is None:
            continue
        leaf = name.split(".")[-1]
        # 候选只记录"可安全恢复"的集合，避免把 LLM 的 4bit 权重误列入
        safe = (leaf == "out_proj" or "vision" in name.lower()
                or any(k in name.lower() for k in ("attention", "head")))
        if not safe:
            continue
        candidates.append((name, mod, w, packed))
        out["candidates"].append({"name": name, "type": type(mod).__name__,
                                 "weight_dtype": str(getattr(w, "dtype", "?")),
                                 "packed": bool(packed)})
        if not packed:
            continue
        if name in mha_out_names:
            mha_out.append(name)
        if leaf == "out_proj" or name in mha_out_names:
            named_out.append(name)
        if "vision" in name.lower():
            vision_packed.append(name)
        if any(k in name.lower() for k in ("attention", "head")):
            head_packed.append(name)

    by_name = {c[0]: c for c in candidates}
    # v19：out_proj 族不设上限。这是唯一会触发 (1x1152)@(1x331776) 的层族；
    # 视觉塔里 q_proj/k_proj/v_proj/fc1/fc2 是作为 module 调用的，
    # Linear4bit.forward 会自行解包，绝不能全量解包（显存红线）。
    out_proj_targets = [n for n in dict.fromkeys(mha_out + named_out) if n in by_name]
    if out_proj_targets:
        target_names = out_proj_targets
        mode = "mha-out-proj" if mha_out else "named-out-proj"
    else:
        # 兜底：新版本改了名字/层级时，恢复 vision / head-attention 下打包层（≤8）
        target_names = [n for n in dict.fromkeys(vision_packed + head_packed)
                        if n in by_name][:8]
        mode = ("all-packed-vision" if vision_packed else
                "all-packed-head" if head_packed else "none")
    out["scan_mode"] = mode
    out["target_names"] = target_names
    out["out_proj_target_count"] = len(out_proj_targets)

    # 只列不改：全模型所有打包权重层（含 LLM），便于下一轮精确指名定位。
    for name, mod in list(mods.items())[:8000]:
        w, p = packed_of(mod)
        if p and w is not None:
            out["all_packed"].append({
                "name": name, "type": type(mod).__name__,
                "weight_dtype": str(getattr(w, "dtype", "?")),
                "in": getattr(mod, "in_features", None),
                "out": getattr(mod, "out_features", None),
                "shape": getattr(getattr(w, "quant_state", None), "shape", None),
                "restored": name in target_names})
            if len(out["all_packed"]) >= 40:
                break

    def _dequantize(w, proj, qs, out_f, in_f):
        """按优先级还原真实权重；失败返回 None（交给官方随机初始化回退）。"""
        full = None
        try:
            import bitsandbytes
            f = getattr(getattr(bitsandbytes, "functional", None),
                        "dequantize_4bit", None)
            if f is not None and qs is not None:
                full = f(w, qs)
        except Exception:
            full = None
        if full is None:
            # bnb >= 0.43 的 Params4bit 自带 dequantize()；
            # transformers 5.4~5.5 边车键改名导致 quant_state 丢失时靠它兜底。
            dq = getattr(w, "dequantize", None)
            if callable(dq):
                try:
                    full = dq()
                except Exception:
                    full = None
        if full is None or tuple(getattr(full, "shape", ())) != (int(out_f), int(in_f)):
            return None
        return full

    for name in target_names:
        name, proj, w, _packed = by_name[name]
        parent_name, _, attr = name.rpartition(".")
        parent = mods.get(parent_name) if parent_name else model
        if parent is None:
            continue
        qs = (getattr(w, "quant_state", None) or getattr(w, "_quant_state", None)
              or getattr(proj, "quant_state", None))
        shape = getattr(qs, "shape", None)
        in_f = getattr(proj, "in_features", None)
        out_f = getattr(proj, "out_features", None)
        if shape is not None and len(shape) >= 2:
            out_f, in_f = int(shape[0]), int(shape[1])
        if not in_f or not out_f:
            numel = getattr(w, "numel", None)
            n = int(numel()) if callable(numel) else 0
            # uint8 打包：numel = out*in/2；bfloat16 quant_storage：out*in/4
            per = 2 if getattr(w, "dtype", None) == torch.uint8 else 4
            guess = int((per * n) ** 0.5) if n else 0
            in_f = out_f = guess or 1152
        dev = device or getattr(w, "device", None) or "cuda"
        has_bias = getattr(proj, "bias", None) is not None
        try:
            new = torch.nn.Linear(int(in_f), int(out_f), bias=has_bias,
                                  device=dev, dtype=dtype)
        except TypeError:
            # 极简替身/老 torch 不接受 bias 关键字
            new = torch.nn.Linear(int(in_f), int(out_f),
                                  device=dev, dtype=dtype)
        dequant = False
        full = _dequantize(w, proj, qs, out_f, in_f)
        if full is not None:
            try:
                new.weight.data.copy_(full.to(dev).to(dtype))
                if has_bias and getattr(proj, "bias", None) is not None:
                    new.bias.data.copy_(proj.bias.to(dev).to(dtype))
                dequant = True
            except Exception:
                dequant = False       # 退回官方做法：随机初始化的普通 Linear
        try:
            setattr(parent, attr, new)
        except Exception:
            pass
        # nn.Module.__setattr__ 会写 _modules；轻量替身需显式同步，
        # 保证后续 named_modules()/forward 看到的是新层而不是旧打包层。
        reg = getattr(parent, "_modules", None)
        if isinstance(reg, dict) and attr in reg:
            reg[attr] = new
        out["repaired"].append({
            "name": name, "previous": type(proj).__name__,
            "previous_weight_dtype": str(getattr(w, "dtype", "?")),
            "layer": f"Linear({int(in_f)}, {int(out_f)})",
            "dequantized": dequant, "had_quant_state": qs is not None,
            "device": str(dev), "dtype": str(dtype)})

    # v19：替换后复查，确保没有任何打包 out_proj 残留。
    remaining = []
    for name, mod in _named_modules_compat(model):
        leaf = name.split(".")[-1]
        if leaf != "out_proj" and name not in mha_out_names:
            continue
        w, p = packed_of(mod)
        if p and w is not None:
            remaining.append(name)
    out["remaining_packed_out_proj"] = remaining
    out["repaired_count"] = len(out["repaired"])
    out["restored"] = bool(out["repaired"])
    if len(out["repaired"]) == 1:
        r = out["repaired"][0]
        out.update({"previous": r["previous"],
                    "previous_weight_dtype": r["previous_weight_dtype"],
                    "layer": r["layer"], "device": r["device"],
                    "dtype": r["dtype"], "dequantized": r["dequantized"]})
    if not out["candidates"]:
        out["reason"] = "视觉塔下未发现 out_proj 层"
        out["vision_head_hints"] = [
            n for n in vision_names
            if any(k in n.lower() for k in ("head", "attention", "out_proj"))][:30]
    elif not out["restored"]:
        out["reason"] = "发现 out_proj 但均已是普通 Linear（无需恢复）"
    return out


def is_chat_template_shape_error(exc: BaseException) -> bool:
    """是否"conversation 形态与 Jinja 模板不匹配"类错误（v12）。

    JoyCaption Alpha Two 的 chat_template 是 Llama 3.1 风格，内部会对
    `message['content']` 调 `.replace(...)`；传 OpenAI 多模态 content list 时
    Jinja 抛 `UndefinedError: 'list object' has no attribute 'replace'`。
    这类错误可以换 conversation 形态重试，其它异常必须原样抛出。
    """
    name = type(exc).__name__
    msg = str(exc).lower()
    return ("undefinederror" in name.lower()
            or "has no attribute" in msg
            or "expected string" in msg
            or "conversation" in msg and "content" in msg)


def call_image_text_processor(processor, text: str, image):
    """processor(text=..., images=..., return_tensors='pt') 的签名兼容。

    官方 JoyCaption / LLaVA 用法是 `processor(text=[convo_string], images=[image],
    return_tensors='pt')`；部分版本只接受单值。只在 TypeError（签名不符）时
    换姿势，真正的推理错误照常抛出。
    """
    attempts = (
        lambda: processor(text=[text], images=[image], return_tensors="pt"),
        lambda: processor(text=text, images=image, return_tensors="pt"),
        lambda: processor(text=[text], images=[image], return_tensors="pt", padding=True),
    )
    errors: list[str] = []
    for fn in attempts:
        try:
            return fn()
        except TypeError as e:
            errors.append(str(e))
    raise RuntimeError("processor 调用失败：" + " | ".join(errors))


def decode_generated_text(processor, ids, skip_special_tokens: bool = True) -> str:
    """从生成 token id 解出文本（官方用 processor.tokenizer.decode）。

    LlavaProcessor 不保证代理 `decode`，processor 自身也可能只有 batch_decode；
    逐级兜底，避免"模型跑完了却挂在解码这一步"。
    """
    tok = getattr(processor, "tokenizer", None)
    dec = getattr(processor, "decode", None) or getattr(tok, "decode", None)
    if dec is not None:
        try:
            return str(dec(ids, skip_special_tokens=skip_special_tokens)).strip()
        except TypeError:
            return str(dec(ids)).strip()
    bd = getattr(processor, "batch_decode", None) or getattr(tok, "batch_decode", None)
    if bd is not None:
        out = bd(ids, skip_special_tokens=skip_special_tokens)
        return str(out[0] if isinstance(out, (list, tuple)) else out).strip()
    raise RuntimeError("processor 不提供 decode / tokenizer.decode / batch_decode")


def florence_prepare_inputs(processor, text: str, image):
    """v5 原生 Florence2Processor 与旧远端 processor 的调用签名兼容。

    原生实现通常接受 (text=str|list[str], images=PIL|list)，旧远端代码对
    单/批量参数的类型要求不同；逐级降级，只在 TypeError（签名不符）时换姿势，
    真正的推理错误照常抛出。
    """
    attempts = (
        lambda: processor(text=text, images=image, return_tensors="pt"),
        lambda: processor(text=[text], images=[image], return_tensors="pt"),
        lambda: processor(text=text, images=image, return_tensors="pt", padding=True),
    )
    errors: list[str] = []
    for fn in attempts:
        try:
            return fn()
        except TypeError as e:
            errors.append(str(e))
    raise RuntimeError("Florence-2 processor 调用失败：" + " | ".join(errors))


def florence_decode(processor, generated) -> str:
    """processor 自身或内嵌 tokenizer 的 batch_decode 兜底。"""
    dec = getattr(processor, "batch_decode", None) or getattr(
        getattr(processor, "tokenizer", None), "batch_decode", None)
    if dec is None:
        raise RuntimeError("Florence-2 processor 不提供 batch_decode/tokenizer")
    out = dec(generated, skip_special_tokens=True)
    return (out[0] if isinstance(out, (list, tuple)) else str(out)).strip()


# ---------------------------------------------------------------------------
# AWQ / transformers 4.5x 量化加载兼容（v6）
# ---------------------------------------------------------------------------

def _qc_get(qc, key, default=None):
    """quantization_config 可能是 dict（手工构造）或 AwqConfig 对象。"""
    if isinstance(qc, dict):
        return qc.get(key, default)
    return getattr(qc, key, default)


def _qc_set(qc, key, value) -> None:
    if isinstance(qc, dict):
        qc[key] = value
    else:
        try:
            setattr(qc, key, value)
        except Exception:
            pass


def _checkpoint_has_lm_head_qweight(snapshot_dir) -> bool:
    """检查 AWQ 快照的权重索引里是否真的含 lm_head.qweight 等键。"""
    if not snapshot_dir:
        return False
    for idx in sorted(Path(snapshot_dir).glob("*.index.json")):
        try:
            data = json.loads(idx.read_text(encoding="utf-8"))
            if any(str(k).startswith("lm_head.q") for k in (data.get("weight_map") or {})):
                return True
        except Exception:
            continue
    return False


def prepare_awq_config(config, snapshot_dir=None, dtype=None) -> dict:
    """加载 AWQ 模型前修 config，返回用于 model_load_info 的诊断 notes。

    两个已知坑（transformers PR #37383 与 AWQ 量化器源码）：

    1. **dtype**：`torch_dtype="auto"` 会被解析成 config 的 bfloat16；
       `AwqHfQuantizer.update_torch_dtype` 只警告不纠正，于是 AWQ 的
       `scales` 保持 bfloat16，而 AWQ GEMM kernel 只收 float16 →
       `RuntimeError: expected scalar type Half but found BFloat16`。
       这里把 config.torch_dtype 固定为 float16（调用方也显式传 float16）。

    2. **tie_word_embeddings 与 lm_head**：checkpoint 的
       `modules_to_not_convert` 只写了 `["visual"]`，量化器便不再调用
       `get_keys_to_not_convert`，把本该与 embed_tokens 绑定的 lm_head
       也转成 WQLinear_GEMM。权重文件里没有 `lm_head.qweight/qzeros/scales`
       → 三个参数随机初始化 → 即使不报 dtype 错，输出也是乱码。
       这里在确认快照确实没有 lm_head 量化键后，把 "lm_head" 加进
       modules_to_not_convert，让 tie_weights() 正常绑定。
    """
    notes: dict = {"quant_method": None, "skip_lm_head": False,
                   "tie_word_embeddings": bool(getattr(config, "tie_word_embeddings", False)),
                   "modules_to_not_convert": [], "dtype": str(dtype) if dtype else None,
                   "checkpoint_has_lm_head_qweight": _checkpoint_has_lm_head_qweight(snapshot_dir)}
    if dtype is not None:
        try:
            setattr(config, "torch_dtype", dtype)
        except Exception:
            pass
    qc = getattr(config, "quantization_config", None)
    if qc is None:
        return notes
    method = _qc_get(qc, "quant_method")
    notes["quant_method"] = str(getattr(method, "value", method))
    if "awq" not in notes["quant_method"]:
        return notes
    mods = list(_qc_get(qc, "modules_to_not_convert", None) or [])
    if (notes["tie_word_embeddings"] and "lm_head" not in mods
            and not notes["checkpoint_has_lm_head_qweight"]):
        mods.append("lm_head")
        notes["skip_lm_head"] = True
    _qc_set(qc, "modules_to_not_convert", mods)
    notes["modules_to_not_convert"] = mods
    return notes


def cast_awq_scales_to_fp16(model, torch=None) -> int:
    """把 AWQ 模块里非 float16 的 scales 统一成 float16，返回改写数量。

    显式 float16 加载已能覆盖绝大多数情况；这里是最后一道保险，防止某些
    transformers 版本仍按 config 的 bfloat16 建 scales。整数张量
    (qweight / qzeros) 不动。
    """
    if torch is None:
        import torch as _torch
        torch = _torch
    fp16 = torch.float16
    cast = 0
    for _, mod in model.named_modules():
        s = getattr(mod, "scales", None)
        if s is None:
            continue
        try:
            if getattr(s, "dtype", None) == fp16:
                continue
            if not (hasattr(s, "is_floating_point") and s.is_floating_point()):
                continue
            is_param = isinstance(s, torch.nn.Parameter)
            data = s.data if hasattr(s, "data") else s
            new = data.to(fp16)
            mod.scales = torch.nn.Parameter(new, requires_grad=False) if is_param else new
            cast += 1
        except Exception:
            continue
    return cast


def cast_inputs_to_dtype(inputs: dict, device, dtype) -> dict:
    """把 processor 输出里的浮点张量转到 device+dtype，整数 token id 只转 device。

    一次性 `.to(device, dtype)` 会把 input_ids / attention_mask 也变成浮点，
    后续 embedding 索引直接报错；必须按 dtype 分流。
    """
    out: dict = {}
    for k, v in inputs.items():
        if not hasattr(v, "to"):
            out[k] = v
            continue
        try:
            if hasattr(v, "is_floating_point") and v.is_floating_point():
                out[k] = v.to(device, dtype)
            else:
                out[k] = v.to(device)
        except TypeError:
            out[k] = v.to(device)
    return out
