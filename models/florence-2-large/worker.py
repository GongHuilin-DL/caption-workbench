"""Florence-2-large worker（Transformers，FP16 on CUDA / FP32 on CPU）。

v7 关键修复：区分两类权重格式。

- **legacy**：`microsoft/Florence-2-large` 的 trust_remote_code 时代权重
  （`pytorch_model.bin` + `modeling_florence2.py`）。它只能配 transformers 4.4x；
  在 >=5 下会出现 tied embeddings MISSING（LOAD REPORT）与
  `Attention mask should be of size ... but is torch.Size([1,1,14,14])`。
- **native**：官方转换版 `florence-community/Florence-2-large`，
  transformers>=5 原生 `Florence2ForConditionalGeneration` 直接可用。

加载优先级：model_path 覆盖 → hf_repo 覆盖 → 自动发现的 native 替代快照
→ 主 repo 快照。命中 legacy 且 transformers>=5 时不再硬加载，而是报出
带下载命令与 model_path 填法的明确诊断。
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "server"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.workers import protocol as P
from app.workers.worker_base import BaseWorker, WorkerFailure, main_for
from compat.transformers_compat import (
    cast_inputs_to_dtype,
    dtype_kwargs,
    find_alt_snapshots,
    find_snapshot_dirs,
    florence_config_matches,
    florence_decode,
    florence_prepare_inputs,
    florence_snapshot_kind,
    load_florence_processor,
    patch_florence_processor_tokenizer,
    patch_legacy_attn_flags,
    resolve_offline_snapshot,
    snapshot_weight_issues,
    transformers_version,
)

FLORENCE_NATIVE_REPO = "florence-community/Florence-2-large"

LEGACY_HINT = (
    "检测到 legacy trust_remote_code 权重（pytorch_model.bin + modeling_florence2.py），"
    "与 transformers>=5 原生 Florence2 不兼容：会出现 tied embeddings 随机初始化与 "
    "'Attention mask should be of size ...' 推理错误。"
    "请用官方转换版权重：① HF_ENDPOINT=https://hf-mirror.com "
    "python scripts/download_models.py --only florence2-native；"
    "② 把下载后的 snapshot 目录填到 设置 → 模型配置 → model_path；"
    "③ 或设 CW_OFFLINE=0 并把 hf_repo 覆盖为 florence-community/Florence-2-large。"
    "详情见 python scripts/check_snapshots.py 与 docs/env-matrix.md"
)


def _candidate_dirs(repo: str, override: str | None) -> tuple[list[Path], str]:
    """按优先级收集候选本地目录，返回 (目录列表, 来源说明)。"""
    if override:
        p = Path(str(override))
        if not p.is_dir():
            raise WorkerFailure(P.ERR_LOAD_FAILED, f"model_path 目录不存在：{p}")
        return [p], f"model_path:{p}"
    out: list[Path] = []
    # v9：官方转换版权重**显式排在前面**。用户缓存里
    # `florence-community/Florence-2-large` 是完整的 1.5G native 权重，
    # 而 microsoft 主 repo 只有 8.2M 的残片；不能让主 repo 抢先。
    for d in find_snapshot_dirs(FLORENCE_NATIVE_REPO):
        if (d not in out and florence_config_matches(d)
                and snapshot_weight_issues(d)["complete"]):
            out.append(d)
    try:
        p = resolve_offline_snapshot(
            repo, require_files=["config.json", "preprocessor_config.json"])
        if p not in out:
            out.append(p)
    except Exception:
        pass
    out.extend(d for d in find_snapshot_dirs(repo) if d not in out)
    # 自动发现缓存里其它 repo 的同模型快照（如 florence-community 转换版）
    for a in find_alt_snapshots(repo, "Florence-2-large"):
        p = Path(a["path"])
        # v8：只接纳真的可用、且 config 属于 Florence 的候选；
        # unusable 快照可能是缺分片的半成品或无关模型。
        if (a["usable"] and florence_config_matches(p)
                and p.is_dir() and p not in out):
            out.append(p)
    return out, f"hub-cache:{repo}"


def _pick_florence_source(repo: str, override: str | None, major: int) -> tuple[Path, str, str]:
    """挑一个可用快照目录，返回 (path, kind, source_note)。"""
    dirs, note = _candidate_dirs(repo, override)
    if not dirs:
        raise WorkerFailure(P.ERR_LOAD_FAILED, LEGACY_HINT)
    # 优先 native（权重分片齐全）；v5 下 legacy 只在无 native 时用于报错
    native = [d for d in dirs if florence_snapshot_kind(d) == "native"
              and snapshot_weight_issues(d)["complete"]
              and florence_config_matches(d)]
    if native:
        return native[0], "native", note
    legacy = [d for d in dirs if florence_snapshot_kind(d) == "legacy"]
    if legacy:
        if major >= 5:
            raise WorkerFailure(P.ERR_LOAD_FAILED, LEGACY_HINT)
        return legacy[0], "legacy", note + "(transformers<5 走远端代码路径)"
    # unknown 但配置+权重齐全：按 v5 原生试一次
    usable = [d for d in dirs if (d / "config.json").is_file()
              and snapshot_weight_issues(d)["complete"]
              and florence_config_matches(d)]
    if usable:
        return usable[0], "unknown", note
    raise WorkerFailure(P.ERR_LOAD_FAILED, LEGACY_HINT)


class Florence2Worker(BaseWorker):
    name = "florence2"

    def load_model(self, params_snapshot: dict) -> dict:
        import torch
        from transformers import AutoConfig, AutoModelForCausalLM, AutoProcessor

        repo = (params_snapshot.get("hf_repo")
                or (self.manifest or {}).get("hf_repo")
                or "microsoft/Florence-2-large")
        override = params_snapshot.get("model_path")
        t0 = time.time()
        self.torch = torch
        self.device = "cuda" if torch.cuda.is_available() else "cpu"
        self.dtype = torch.float16 if self.device == "cuda" else torch.float32
        major, _ = transformers_version()

        src, kind, note = _pick_florence_source(repo, override, major)
        compat = ""
        compat_extra = ""
        proc_mode = ""
        if kind == "native" or (kind == "unknown" and major >= 5):
            # v5 原生路径：不传 trust_remote_code，避免拉起 repo 里的旧远端代码。
            # 官方示例用具体类 Florence2ForConditionalGeneration；
            # AutoModelForCausalLM 在部分版本不映射 florence2，故仅作回退。
            try:
                from transformers import Florence2ForConditionalGeneration as _F2
            except ImportError:
                _F2 = None
            loader = _F2 or AutoModelForCausalLM
            self.model = loader.from_pretrained(
                str(src), local_files_only=True,
                **dtype_kwargs(self.dtype)).to(self.device).eval()
            self.processor = AutoProcessor.from_pretrained(
                str(src), local_files_only=True)
            proc_mode = f"native:{src}"
        else:
            # transformers 4.x + legacy 远端代码（历史兼容路径）
            compat = patch_legacy_attn_flags()
            load_kw: dict = {"trust_remote_code": True, **dtype_kwargs(self.dtype)}
            try:
                cfg = AutoConfig.from_pretrained(str(src), trust_remote_code=True)
                cfg._attn_implementation = "eager"
                for sub in ("vision_config", "text_config", "florence_config"):
                    c = getattr(cfg, sub, None)
                    if c is not None:
                        try:
                            c._attn_implementation = "eager"
                        except Exception:
                            pass
                load_kw["config"] = cfg
            except Exception:
                pass
            load_kw["attn_implementation"] = "eager"
            try:
                model = AutoModelForCausalLM.from_pretrained(str(src), **load_kw)
            except TypeError:
                load_kw.pop("trust_remote_code", None)
                load_kw.pop("attn_implementation", None)
                model = AutoModelForCausalLM.from_pretrained(str(src), **load_kw)
            self.model = model.to(self.device).eval()
            compat_extra = patch_florence_processor_tokenizer()
            self.processor, proc_mode = load_florence_processor(repo, src)
        if self.device == "cuda":
            torch.cuda.reset_peak_memory_stats()
        return {"actual_vram_mb": (round(torch.cuda.memory_allocated() / 2**20)
                                   if self.device == "cuda" else None),
                "load_seconds": round(time.time() - t0, 2),
                "device": self.device,
                "transformers_version": ".".join(map(str, transformers_version())),
                "attn_implementation": "eager" if kind == "legacy" else "native",
                "processor": proc_mode,
                "snapshot_kind": kind,
                "load_source": note,
                "snapshot_path": str(src),
                "compat": ",".join(x for x in (compat, compat_extra) if x) or "none"}

    def _load_image(self, ref: str):
        from PIL import Image
        p = Path(ref)
        if not p.is_file():
            raise WorkerFailure(P.ERR_INVALID_INPUT, f"文件不存在：{ref}")
        im = Image.open(p).convert("RGB")
        # Florence-2 的 DaViT 主干里有
        #   h, w = int(num_tokens ** 0.5), int(num_tokens ** 0.5)
        #   assert h * w == num_tokens, 'only support square feature maps for now'
        # processor 的 CLIPImageProcessor 按最短边缩放，长宽不等的图会产出
        # 非方形特征图（num_tokens 不是完全平方数）→ generate 阶段 AssertionError。
        # 白底补成正方形后再交给 processor，缩放/裁剪结果都保持方形。
        w, h = im.size
        if w != h:
            side = max(w, h)
            canvas = Image.new("RGB", (side, side), (255, 255, 255))
            canvas.paste(im, ((side - w) // 2, (side - h) // 2))
            im = canvas
        return im

    def infer_batch(self, request: dict) -> dict:
        torch = self.torch
        p = self.effective_params(request)
        rid = str(request.get("request_id") or "")
        task = p.get("task_prompt", "<MORE_DETAILED_CAPTION>")
        gen_kwargs = {
            "max_new_tokens": int(p.get("max_new_tokens", 1024)),
            "num_beams": int(p.get("num_beams", 3)),
            "do_sample": bool(p.get("do_sample", False)),
        }
        if gen_kwargs["do_sample"]:
            gen_kwargs["temperature"] = float(p.get("temperature", 0.7))
            gen_kwargs["top_p"] = float(p.get("top_p", 0.9))
        if p.get("seed") is not None:
            torch.manual_seed(int(p["seed"]))

        items = []
        t0 = time.time()
        shape: list[int] = []
        for i, inp in enumerate(request["inputs"]):
            if self.is_cancelled(rid):
                break
            img = self._load_image(inp["ref"])
            inputs = florence_prepare_inputs(self.processor, task, img)
            pv = inputs.get("pixel_values")
            if pv is not None and hasattr(pv, "shape"):
                shape = [int(x) for x in pv.shape]
                if len(shape) == 4 and shape[-2] != shape[-1]:
                    # 兜底：某些 processor 版本仍可能产出非方形 pixel_values，
                    # 这里中心裁成方形，避免 DaViT 的 square feature maps 断言。
                    s = min(shape[-2], shape[-1])
                    y, x = (shape[-2] - s) // 2, (shape[-1] - s) // 2
                    pv = pv[..., y:y + s, x:x + s]
                    inputs["pixel_values"] = pv
                    shape = [int(x) for x in pv.shape]
            inputs = cast_inputs_to_dtype(dict(inputs), self.device, self.dtype)
            generated = self.model.generate(**inputs, **gen_kwargs)
            text = florence_decode(self.processor, generated)
            items.append({"text_raw": text, "caption_en": text})
            self.report_progress(rid, int(90 * (i + 1) / len(request["inputs"])))
        peak = (torch.cuda.max_memory_allocated() / 2**20) if self.device == "cuda" else None
        return {"outputs": {"items": items},
                "vram_peak_mb": round(peak) if peak else None,
                "timings": {"infer": round(time.time() - t0, 3)},
                "image_input_shape": shape}

    def capabilities(self) -> dict:
        return {"backends": ["transformers"], "max_batch": 1,
                "tasks": ["single_image"]}


if __name__ == "__main__":
    main_for(Florence2Worker, "florence-2-large worker")
