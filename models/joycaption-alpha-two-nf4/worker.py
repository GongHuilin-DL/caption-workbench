"""JoyCaption Alpha Two worker（LLaVA + Llama3.1-8B，bitsandbytes NF4 在线量化）。

支持离线预量化 NF4：通过 /api/models/{id}/config 设置 model_path 或 hf_repo 覆盖。
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "server"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.workers import protocol as P
from app.workers.worker_base import BaseWorker, WorkerFailure, main_for
from compat.transformers_compat import (
    PROCESSOR_REQUIRED,
    apply_chat_template_text,
    call_image_text_processor,
    cast_inputs_to_dtype,
    decode_generated_text,
    dtype_kwargs,
    expand_image_tokens,
    find_alt_snapshots,
    has_processor_files,
    is_chat_template_shape_error,
    joycaption_nf4_pixel_values,
    resolve_offline_snapshot,
    resolve_processor_source,
    restore_vision_head_out_proj,
    snapshot_weight_issues,
)


def _require_complete_weights(src: Path, repo: str) -> None:
    """加载前确认权重分片齐全；缺分片时给出可执行出路而不是让 transformers 吞掉。

    v7：v6 只校验了 config/preprocessor/tokenizer，于是"只有 index.json、
    四个 safetensors 分片一个没下"的快照也能进 from_pretrained，
    最终以 IncompleteSnapshotError 形式炸在加载阶段。
    """
    w = snapshot_weight_issues(Path(src))
    if w["complete"]:
        return
    alts = [a["path"] for a in find_alt_snapshots(repo, "joycaption") if a["usable"]][:2]
    hint = ("；缓存里发现可直接填到 model_path 的替代快照：" + " | ".join(alts)) if alts else ""
    missing = w["missing"]
    detail = ("缺权重分片 " + ", ".join(missing[:8])
              + (" ..." if len(missing) > 8 else "")) if missing else "目录里没有任何权重文件"
    raise WorkerFailure(
        P.ERR_LOAD_FAILED,
        f"权重 {repo} 本地快照不完整：{detail}（快照目录 {src}）。"
        f"这不是缺 LICENSE/README 之类附带文件，必须补齐下载或换用替代快照；"
        f"补齐办法：① CW_OFFLINE=0 + HF_ENDPOINT=https://hf-mirror.com "
        f"python scripts/download_models.py --only joycaption；"
        f"② 运行 python scripts/check_snapshots.py 核对；"
        f"③ 设置 → 模型配置 → model_path 指向完整快照" + hint)


# v9：严格 AND 关键词，只匹配同版本 alpha-two 的替代 repo（预量化 NF4），
# 不会把 beta-one 或 .bak 之类的不同版本模型悄悄拿来跑 alpha-two 的配置。
ALT_KEYWORD = "joycaption-alpha-two"


def _prequantized(src: Path) -> bool:
    """快照 config.json 是否已带 bitsandbytes 量化配置（离线预量化 NF4）。"""
    try:
        cfg = json.loads((Path(src) / "config.json").read_text(encoding="utf-8"))
        qc = (cfg.get("quantization_config") or {}) if isinstance(cfg, dict) else {}
        return bool(qc.get("load_in_4bit") or qc.get("_load_in_4bit")
                    or qc.get("quant_method") == "bitsandbytes")
    except Exception:
        return False


def _resolve_source(repo: str, local_path: str | None) -> tuple[Path, str, bool]:
    """返回 (快照目录, 来源说明, 是否自动替代)。

    v9：主 repo 不完整时**自动使用缓存里完整的同版本 NF4 快照**，
    而不是把 503 丢给用户再让他手填 model_path。用户缓存里
    `models--John6666--llama-joycaption-alpha-two-hf-llava-nf4`（5.6G）正是可用项。
    """
    # v10：不强求 preprocessor_config.json 与权重同目录——预量化 NF4 仓库
    # 通常只带权重 + tokenizer，processor 配置留在原始 repo，由
    # _resolve_processor_source 单独补齐。
    req = ["config.json", "tokenizer_config.json"]
    if local_path:
        src = Path(str(local_path))
        if not src.is_dir():
            raise WorkerFailure(P.ERR_LOAD_FAILED, f"离线模型目录不存在：{src}")
        if not (src / "config.json").exists():
            raise WorkerFailure(P.ERR_LOAD_FAILED, f"目录缺少 config.json：{src}")
        _require_complete_weights(src, repo)
        return src, f"offline:{src}", False
    try:
        snap = resolve_offline_snapshot(repo, require_files=req)
        _require_complete_weights(snap, repo)
        return snap, f"offline-cache+quantize:{snap}", False
    except RuntimeError as e:
        alts = [Path(a["path"]) for a in find_alt_snapshots(repo, ALT_KEYWORD)
                if a["usable"]]
        if not alts:
            usable = [a["path"] for a in find_alt_snapshots(repo, "joycaption")
                      if a["usable"]][:2]
            hint = ("；缓存里其它可用的 joycaption 快照（需把 hf_repo 或 "
                    "model_path 显式切到对应版本）：" + " | ".join(usable)) if usable else ""
            raise WorkerFailure(P.ERR_LOAD_FAILED, str(e) + hint) from e
        snap = alts[0]
        _require_complete_weights(snap, repo)
        return snap, f"offline-alt+quantize:{snap}", True


def _resolve_processor_src(repo: str, src: Path) -> Path:
    """确定 processor 配置目录（可能与权重目录不同）。

    v10 实测：NF4 快照 `.../snapshots/ad32eb70.../` 有
    `.gitattributes`, `LLAMA_LICENSE`, `LLAMA_USE_POLICY.md`, `README.md`,
    `config.json`, 2 个 safetensors 分片, `model.safetensors.index.json`,
    `special_tokens_map.json`, `tokenizer.json`, `tokenizer_config.json`，
    **唯独没有 preprocessor_config.json / processor_config.json**，
    于是 `AutoProcessor.from_pretrained(NF4目录)` 报
    "Can't load image processor for ..."。主 repo 快照恰好有全套 processor 配置。
    """
    p = resolve_processor_source(repo, src)
    if p is None:
        files = sorted(x.name for x in Path(src).iterdir() if x.is_file()) \
            if Path(src).is_dir() else []
        raise WorkerFailure(
            P.ERR_LOAD_FAILED,
            f"找不到 processor 配置（需 {', '.join(PROCESSOR_REQUIRED)}）："
            f"权重目录 {src} 现有文件：{files}；已扫描主 repo 与同模型其它 repo "
            f"的 snapshots。补齐办法：① HF_ENDPOINT=https://hf-mirror.com "
            f"python scripts/download_models.py --only joycaption；"
            f"② 运行 python scripts/check_snapshots.py 核对；"
            f"③ 设置 → 模型配置 → model_path 指向自带 processor 配置的完整快照")
    return p


def _joycaption_conversations(system: str, user_prompt: str) -> list[list[dict]]:
    """两种 conversation 形态，按模板兼容性依次尝试（v12）。

    官方 JoyCaption Alpha Two 用法是纯文本 content（Llama 3.1 模板内部会对
    `message['content']` 调 `.replace()`，传多模态 list 会抛
    `UndefinedError: 'list object' has no attribute 'replace'`）；
    少数 transformers 版本的结构化模板则期望 content list。
    图片一律走 processor 的 images= 参数，由 LlavaProcessor 插入 image token，
    不在文本里手写 `<image>`，避免官方警告的"重复 image token"问题。
    """
    return [
        [{"role": "system", "content": system},
         {"role": "user", "content": user_prompt}],
        [{"role": "system", "content": system},
         {"role": "user", "content": [{"type": "image"},
                                      {"type": "text", "text": user_prompt}]}],
    ]


def build_joycaption_prompt(processor, system: str, user_prompt: str) -> str:
    """拿纯文本 prompt；模板形态不匹配时换另一种，都失败给明确诊断。"""
    errors: list[str] = []
    for i, conv in enumerate(_joycaption_conversations(system, user_prompt)):
        try:
            out = apply_chat_template_text(processor, conv,
                                           add_generation_prompt=True)
            if isinstance(out, str) and out:
                return out
            errors.append(f"形态{i} 返回空/非文本：{type(out).__name__}")
        except Exception as e:
            errors.append(f"形态{i} {type(e).__name__}: {e}")
            if is_chat_template_shape_error(e):
                continue   # 换 conversation 形态重试
            raise           # 其余错误（真正的模板/processor 故障）不吞
    raise WorkerFailure(
        P.ERR_INTERNAL,
        "JoyCaption chat template 与两种 conversation 形态均不兼容："
        + " | ".join(errors[:4])
        + f"；processor={type(processor).__name__}，"
        f"tokenizer={type(getattr(processor, 'tokenizer', None)).__name__}，"
        "请检查主 repo 快照的 chat_template.json / tokenizer_config.json 是否完整")


def _load_processor(processor_src: Path):
    """加载 processor；AutoProcessor 失败时手工组合 tokenizer + image processor。"""
    from transformers import AutoImageProcessor, AutoProcessor, AutoTokenizer

    try:
        return AutoProcessor.from_pretrained(str(processor_src), local_files_only=True)
    except Exception as auto_err:
        try:
            from transformers import LlavaProcessor
        except ImportError:
            raise auto_err from None
        try:
            tokenizer = AutoTokenizer.from_pretrained(str(processor_src), local_files_only=True)
            image = AutoImageProcessor.from_pretrained(str(processor_src), local_files_only=True)
            return LlavaProcessor(image_processor=image, tokenizer=tokenizer)
        except Exception:
            # 手工组合也失败时抛 AutoProcessor 的原始错误，信息比组合错误更完整
            raise auto_err from None


class JoyCaptionWorker(BaseWorker):
    name = "joycaption-alpha-two"

    def load_model(self, params_snapshot: dict) -> dict:
        import torch
        from transformers import BitsAndBytesConfig, LlavaForConditionalGeneration

        t0 = time.time()
        self.torch = torch
        self.device = "cuda"   # F40：infer_batch 的 .to(self.device) 依赖此属性
        if not torch.cuda.is_available():
            raise WorkerFailure(P.ERR_LOAD_FAILED, "JoyCaption NF4 需要 CUDA 环境")

        local_path = params_snapshot.get("model_path")
        repo = params_snapshot.get("hf_repo") \
            or (self.manifest or {}).get("hf_repo") \
            or "fancyfeast/llama-joycaption-alpha-two-hf-llava"
        max_mem = {0: "6.5GiB", "cpu": "20GiB"}

        # 离线模式下直接把 repo 解析成本地 snapshot 目录再加载：
        # 传 repo id 给 from_pretrained 时，transformers 仍会尝试联网校验
        # 并逐个找 adapter_config.json / preprocessor_config.json 等附带文件，
        # 缓存缺一个就报 "We couldn't connect to 'https://huggingface.co'"，
        # 而真实原因只是本地快照不完整。
        src, source, auto_alt = _resolve_source(repo, local_path)
        processor_src = _resolve_processor_src(repo, src)
        prequantized = _prequantized(src)
        # v13：预量化 NF4 与在线量化是**两套不同的官方契约**，不能混用。
        #  · 预量化（John6666 ...-nf4）：config.json 自带 quantization_config，
        #    权重以 bfloat16 存储 → torch_dtype="bfloat16"、device_map=0
        #    （全 GPU，绝不 CPU offload）、不显式传 quantization_config、
        #    推理绕开 AutoProcessor（官方 README 明确其 image processor 有
        #    buggy behavior），手工构造 pixel_values 与 input_ids。
        #  · 在线量化（FP16 主 repo）：显式 BitsAndBytesConfig + fp16 +
        #    device_map="auto" + max_memory，走正常 LlavaProcessor 路径。
        # 混用会在 forward 第一步炸
        # "mat1 and mat2 shapes cannot be multiplied (1x1152 and 1x331776)"：
        # 331776 正是打包的 NF4 qweight 尺寸，说明量化层权重没被正确解包
        # （CPU offload 或 compute dtype 与 quant_storage 不一致）。
        self.dtype = torch.bfloat16 if prequantized else torch.float16
        self.inference_mode = "nf4-native" if prequantized else "fp16-online"
        load_kw: dict = {"local_files_only": True, **dtype_kwargs(self.dtype)}
        if prequantized:
            load_kw["device_map"] = 0        # 官方：全部放第一张 GPU
        else:
            load_kw["device_map"] = "auto"
            load_kw["max_memory"] = max_mem
            load_kw["quantization_config"] = BitsAndBytesConfig(
                load_in_4bit=True,
                bnb_4bit_quant_type="nf4",
                bnb_4bit_compute_dtype=torch.float16,
                bnb_4bit_use_double_quant=True,
            )
        try:
            self.model = LlavaForConditionalGeneration.from_pretrained(
                str(src), **load_kw)
        except Exception as e:
            if prequantized and "out of memory" in str(e).lower():
                raise WorkerFailure(
                    P.ERR_LOAD_FAILED,
                    f"NF4 预量化权重无法全部放入显存（{type(e).__name__}: {e}）。"
                    f"官方要求 device_map=0 全 GPU 加载——CPU offload 会让 4bit "
                    f"打包权重无法解包；请卸载其它模型释放显存，或补齐主 repo 的 "
                    f"FP16 分片后改用在线量化路径") from e
            raise

        self.model.eval()
        # v14：官方 4bit 实现必有的一步——bnb 会把 SigLIP vision head 的
        # attention.out_proj 打包成 uint8（1152*1152/4=331776），transformers
        # 不解包它，forward 直接报 (1x1152) @ (1x331776)。两条 4bit 路径
        # （预量化 NF4 / 在线量化）都要恢复成普通 nn.Linear。
        # v19：一次修完所有打包 out_proj（v16 的 12 上限会留残余），
        # 并复查 remaining_packed_out_proj，必要时再扫几轮。
        self.vision_out_proj = _restore_out_proj_fully(
            self.model, torch, self.dtype, self.device)
        if self.vision_out_proj.get("restored"):
            import logging
            logging.getLogger("worker").info(
                "JoyCaption vision head out_proj 已恢复：%s", self.vision_out_proj)
        if prequantized:
            from transformers import AutoTokenizer
            try:
                self.nf4_tokenizer = AutoTokenizer.from_pretrained(
                    str(src), use_fast=True, local_files_only=True)
            except Exception:
                self.nf4_tokenizer = None
        files = sorted(p.name for p in processor_src.glob("*") if p.is_file()) \
            if processor_src.is_dir() else []
        try:
            self.processor = _load_processor(processor_src)
        except Exception as e:
            # 不要再退回 repo id：那会重新触发 hub 联网校验并给出误导性报错。
            raise WorkerFailure(
                P.ERR_LOAD_FAILED,
                f"processor 加载失败（{type(e).__name__}: {e}）；"
                f"processor 目录 {processor_src} 现有文件：{files}；"
                f"权重目录 {src}；请确认含 "
                f"preprocessor_config.json / tokenizer_config.json / "
                f"special_tokens_map.json / tokenizer.json") from e
        torch.cuda.reset_peak_memory_stats()
        return {"actual_vram_mb": round(torch.cuda.memory_allocated() / 2**20),
                "load_seconds": round(time.time() - t0, 2),
                "device": "cuda", "load_source": source,
                "snapshot_path": str(src),
                "processor_path": str(processor_src),
                "processor_from_weights": processor_src == src,
                "processor_ready": has_processor_files(src),
                "auto_alt": auto_alt,
                "prequantized": prequantized,
                "inference_mode": self.inference_mode,
                "native_dtype": str(self.dtype).replace("torch.", ""),
                "device_map": "0" if prequantized else "auto",
                "vision_out_proj_restored": self.vision_out_proj.get("restored"),
                "vision_out_proj_detail": self.vision_out_proj,
                "vision_out_proj_repaired_count": self.vision_out_proj.get("repaired_count"),
                "vision_out_proj_remaining": self.vision_out_proj.get(
                    "remaining_packed_out_proj"),
                "snapshot_file_count": len(files),
                "snapshot_files": files[:30]}

    def _nf4_inputs(self, image, prompt: str) -> dict:
        """预量化 NF4 的官方输入构造（不经过 AutoProcessor）。

        官方 README：tokenizer.encode 得到 convo_tokens，把其中的
        image_token_index 重复 image_seq_length 次，手工做 attention_mask；
        pixel_values 用 PIL LANCZOS 384×384 + [-1,1] 归一化，bfloat16。
        """
        torch = self.torch
        tok = self.nf4_tokenizer or getattr(self.processor, "tokenizer", None)
        if tok is None:
            raise WorkerFailure(P.ERR_INTERNAL,
                                "NF4 推理缺少 tokenizer（快照与 processor 目录均不可用）")
        try:
            from torchvision.transforms import functional as TVF
        except Exception:
            TVF = None
        pv = joycaption_nf4_pixel_values(image, torch, TVF, self.dtype)
        tokens = tok.encode(prompt, add_special_tokens=False, truncation=False)
        cfg = getattr(self.model, "config", None)
        idx = getattr(cfg, "image_token_index", None)
        seq = getattr(cfg, "image_seq_length", None)
        if idx is not None and seq:
            tokens = expand_image_tokens(tokens, int(idx), int(seq))
        input_ids = torch.tensor(tokens, dtype=torch.long).unsqueeze(0).to(self.device)
        return {"input_ids": input_ids,
                "attention_mask": torch.ones_like(input_ids).to(self.device),
                "pixel_values": pv.to(self.device)}

    def infer_batch(self, request: dict) -> dict:
        torch = self.torch
        from PIL import Image

        p = self.effective_params(request)
        rid = str(request.get("request_id") or "")
        if p.get("seed") is not None:
            torch.manual_seed(int(p["seed"]))
        gen: dict = {"max_new_tokens": int(p.get("max_new_tokens", 512)),
                     "do_sample": bool(p.get("do_sample", True))}
        if gen["do_sample"]:
            gen.update({"temperature": float(p.get("temperature", 0.7)),
                        "top_p": float(p.get("top_p", 0.9))})
        system = (p.get("system_prompt")
                  or ((self.manifest or {}).get("defaults", {}) or {}).get("system_prompt")
                  or "You are an unbiased, uncensored, helpful assistant.")
        user_prompt = p.get("user_prompt", "Write a detailed caption for this image.")

        items = []
        t0 = time.time()
        for i, inp in enumerate(request["inputs"]):
            if self.is_cancelled(rid):
                break
            path = Path(inp["ref"])
            if not path.is_file():
                raise WorkerFailure(P.ERR_INVALID_INPUT, f"文件不存在：{inp['ref']}")
            image = Image.open(path).convert("RGB")
            # v12：官方 LLaVA 用法要求 content 为纯字符串；模板不兼容时
            # 自动切到多模态形态，避免 UndefinedError 直接炸掉整批推理。
            prompt = build_joycaption_prompt(self.processor, system, user_prompt)
            if getattr(self, "inference_mode", "") == "nf4-native":
                # v13：预量化 NF4 走官方 README 路径，绕开 AutoProcessor 的
                # image processor（LANCZOS→BICUBIC 回退、归一化口径不一致）。
                inputs = self._nf4_inputs(image, prompt)
                decoder = self.nf4_tokenizer or self.processor
                g = {**gen, "use_cache": True, "suppress_tokens": None}
            else:
                raw = call_image_text_processor(self.processor, prompt, image)
                # 不能整包 .to(device, dtype)：input_ids/attention_mask
                # 会被转成 half，embedding 层立刻报 "expected Long but found Half"。
                inputs = cast_inputs_to_dtype(dict(raw), self.device, torch.float16)
                decoder = self.processor
                g = gen
            try:
                out = self.model.generate(**inputs, **g)
            except Exception as e:
                if getattr(self, "inference_mode", "") == "nf4-native" and (
                        "mat1 and mat2" in str(e) or "shapes cannot be multiplied" in str(e)):
                    # v19：出错时按确定性事实**全量**恢复所有打包 out_proj
                    # （v16 有 12 上限，修完一批仍漏一批），再重试 generate。
                    # 无状态推理，重试安全；最多 2 轮，每轮都重新扫描复查。
                    import logging
                    r = _restore_out_proj_fully(
                        self.model, torch, self.dtype, self.device)
                    self.vision_out_proj = r
                    logging.getLogger("worker").info(
                        "NF4 运行时自愈扫描：%s", r)
                    out = None
                    retry_err = e
                    for _ in range(2):
                        try:
                            out = self.model.generate(**inputs, **g)
                            break
                        except Exception as e2:
                            retry_err = e2
                            r = _restore_out_proj_fully(
                                self.model, torch, self.dtype, self.device)
                            self.vision_out_proj = r
                    if out is None:
                        raise WorkerFailure(
                            P.ERR_INTERNAL,
                            "4bit 权重未正确解包（全量恢复后仍失败）：请确认 "
                            "model_load_info 里 inference_mode=nf4-native、"
                            "device_map=0、native_dtype=bfloat16、"
                            "vision_out_proj_restored=true。"
                            f"scan_mode={r.get('scan_mode')}, "
                            f"repaired_count={r.get('repaired_count')}, "
                            f"remaining_packed_out_proj={r.get('remaining_packed_out_proj')}, "
                            f"candidates={r.get('candidates')}, "
                            f"mha_modules={r.get('mha_modules')}, "
                            f"all_packed={r.get('all_packed')}, "
                            f"vision_head_hints={r.get('vision_head_hints')}。"
                            f"原始错误：{type(e).__name__}: {e}；"
                            f"重试错误：{type(retry_err).__name__}: {retry_err}") from retry_err
                else:
                    raise
            text = decode_generated_text(
                decoder, out[0][inputs["input_ids"].shape[1]:],
                skip_special_tokens=True)
            items.append({"text_raw": text, "caption_en": text})
            self.report_progress(rid, int(90 * (i + 1) / len(request["inputs"])))
        peak = torch.cuda.max_memory_allocated() / 2**20
        return {"outputs": {"items": items}, "vram_peak_mb": round(peak),
                "timings": {"infer": round(time.time() - t0, 3)}}

    def capabilities(self) -> dict:
        return {"backends": ["transformers"], "max_batch": 1,
                "tasks": ["single_image"]}


def _restore_out_proj_fully(model, torch, dtype, device) -> dict:
    """v19：一次性恢复**全部**打包 out_proj，并复查直至无残留。

    v16 的加载期/运行时自愈各自只修 12 层（SigLIP 视觉塔有 24+ 个
    `encoder.layers.N.self_attn.out_proj`），于是出现用户日志里
    "运行时自愈后仍失败：repaired=[...layers.12..., ...layers.13...]"
    的情况：分批修复永远追不上 forward 真正走到的那一层。
    """
    import logging
    detail = restore_vision_head_out_proj(model, torch, dtype, device)
    for _ in range(4):
        if not detail.get("remaining_packed_out_proj"):
            break
        more = restore_vision_head_out_proj(model, torch, dtype, device)
        detail["repaired"] = detail.get("repaired", []) + more.get("repaired", [])
        detail["remaining_packed_out_proj"] = more.get("remaining_packed_out_proj", [])
        detail["repaired_count"] = len(detail["repaired"])
        detail["restored"] = bool(detail["repaired"])
        detail["scan_mode"] = more.get("scan_mode", detail.get("scan_mode"))
    if detail.get("remaining_packed_out_proj"):
        logging.getLogger("worker").warning(
            "NF4 仍有未恢复的打包 out_proj：%s", detail["remaining_packed_out_proj"])
    return detail


if __name__ == "__main__":
    main_for(JoyCaptionWorker, "joycaption-alpha-two-nf4 worker")
