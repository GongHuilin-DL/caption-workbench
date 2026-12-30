"""Qwen2.5-VL-3B-Instruct-AWQ worker（Transformers，中文直出）。"""
from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "server"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.workers import protocol as P
from app.workers.worker_base import BaseWorker, WorkerFailure, main_for
from compat.transformers_compat import (
    cast_awq_scales_to_fp16,
    cast_inputs_to_dtype,
    dtype_kwargs,
    prepare_awq_config,
    resolve_offline_snapshot,
    transformers_version,
)


class QwenVLWorker(BaseWorker):
    name = "qwen25-vl"

    def load_model(self, params_snapshot: dict) -> dict:
        import torch

        # autoawq 0.2.9 最后验证配置是 torch 2.6.0 + transformers 4.51.3，
        # 它从 transformers.modeling_utils 导入 no_init_weights，而 v5 已移除该符号。
        # 与其让 ImportError 原文飘到 UI，不如直接给出可执行的路由指引。
        major, _ = transformers_version()
        if major >= 5:
            raise WorkerFailure(
                P.ERR_LOAD_FAILED,
                "autoawq 0.2.9 不兼容 transformers>=5（no_init_weights 已移除）；"
                "请为 qwen25-vl-3b-awq 单独建 transformers==4.51.3 的环境，"
                "并用 CW_CONDA_ENV_MAP={\"qwen25-vl-3b-awq\":\"cw-awq\"} 路由")
        from transformers import AutoConfig, AutoProcessor, Qwen2_5_VLForConditionalGeneration

        repo = (self.manifest or {}).get("hf_repo") or "Qwen/Qwen2.5-VL-3B-Instruct-AWQ"
        t0 = time.time()
        self.torch = torch
        self.device = "cuda" if torch.cuda.is_available() else "cpu"
        self.dtype = torch.float16
        if self.device != "cuda":
            raise WorkerFailure(P.ERR_LOAD_FAILED,
                                "AWQ 形态需要 CUDA 环境（CPU 回退请等待全量形态包）")
        try:
            src = str(resolve_offline_snapshot(repo))
        except RuntimeError as e:
            raise WorkerFailure(P.ERR_LOAD_FAILED, str(e)) from e
        # config.torch_dtype 是 bfloat16，torch_dtype="auto" 会让 AWQ 的 scales
        # 也变成 bfloat16，而 AWQ GEMM kernel 只接受 float16 →
        # "expected scalar type Half but found BFloat16"。显式传 float16，
        # 并在加载前把 tied 的 lm_head 排除出量化（否则 qweight/qzeros/scales
        # 随机初始化，能跑但输出乱码）。
        cfg = AutoConfig.from_pretrained(src, local_files_only=True)
        awq_notes = prepare_awq_config(cfg, src, dtype=torch.float16)
        self.model = Qwen2_5_VLForConditionalGeneration.from_pretrained(
            src, config=cfg, local_files_only=True,
            **dtype_kwargs(torch.float16), device_map={"": 0})
        awq_notes["scales_cast"] = cast_awq_scales_to_fp16(self.model)
        self.processor = AutoProcessor.from_pretrained(
            src, local_files_only=True,
            min_pixels=256 * 28 * 28, max_pixels=1280 * 28 * 28)
        torch.cuda.reset_peak_memory_stats()
        return {"actual_vram_mb": round(torch.cuda.memory_allocated() / 2**20),
                "load_seconds": round(time.time() - t0, 2), "device": self.device,
                "dtype": "float16", "awq": awq_notes}

    def infer_batch(self, request: dict) -> dict:
        torch = self.torch
        from qwen_vl_utils import process_vision_info

        p = self.effective_params(request)
        rid = str(request.get("request_id") or "")
        if p.get("seed") is not None:
            torch.manual_seed(int(p["seed"]))
        gen: dict = {"max_new_tokens": int(p.get("max_new_tokens", 512)),
                     "do_sample": bool(p.get("do_sample", True))}
        if gen["do_sample"]:
            gen.update({
                "temperature": float(p.get("temperature", 0.7)),
                "top_p": float(p.get("top_p", 0.9)),
                "top_k": int(p.get("top_k", 20)),
                "repetition_penalty": float(p.get("repetition_penalty", 1.05)),
            })
        system = (p.get("system_prompt")
                  or ((self.manifest or {}).get("defaults", {}) or {}).get("system_prompt")
                  or "你是一位专业的图像描述助手。")
        user_prompt = p.get("user_prompt", "请详细描述这张图片。")

        items = []
        frame_warnings_all: list[str] = []
        t0 = time.time()
        for i, inp in enumerate(request["inputs"]):
            if self.is_cancelled(rid):
                break
            path = str(Path(inp.get("ref") or ""))
            messages, frame_warnings = self.messages_for(system, user_prompt, inp)
            frame_warnings_all.extend(frame_warnings)
            if not self.frames_of(inp) and not Path(path).is_file():
                raise WorkerFailure(P.ERR_INVALID_INPUT, f"文件不存在：{path}")
            text = self.processor.apply_chat_template(
                messages, tokenize=False, add_generation_prompt=True)
            image_inputs, _ = process_vision_info(messages)
            # pixel_values 默认是 float32，而 AWQ 模型全部是 float16；直接
            # .to(device) 会在视觉编码器里撞上 "expected Half but found Float"。
            # 整数 token id 保持整数，只把浮点张量转到 float16。
            inputs = cast_inputs_to_dtype(
                dict(self.processor(text=[text], images=image_inputs,
                                    padding=True, return_tensors="pt")),
                self.device, self.dtype)
            out = self.model.generate(**inputs, **gen)
            trimmed = out[:, inputs["input_ids"].shape[1]:]
            answer = self.processor.batch_decode(
                trimmed, skip_special_tokens=True)[0].strip()
            items.append({"text_raw": answer, "text_zh": answer})
            self.report_progress(rid, int(90 * (i + 1) / len(request["inputs"])))
        peak = torch.cuda.max_memory_allocated() / 2**20
        return {"outputs": {"items": items}, "vram_peak_mb": round(peak),
                "warnings": frame_warnings_all,
                "timings": {"infer": round(time.time() - t0, 3)}}

    def capabilities(self) -> dict:
        return {"backends": ["transformers"], "max_batch": 1,
                "tasks": ["single_image", "image_multi", "video_frames"],
                "max_frames": self.max_frames()}


if __name__ == "__main__":
    main_for(QwenVLWorker, "qwen2.5-vl-3b-awq worker")
