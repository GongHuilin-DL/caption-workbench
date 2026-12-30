"""Qwen2.5-VL-3B-Instruct-AWQ worker（Transformers，中文直出）。"""
from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "server"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.workers import protocol as P
from app.workers.worker_base import BaseWorker, WorkerFailure, main_for
from compat.transformers_compat import dtype_kwargs


class QwenVLWorker(BaseWorker):
    name = "qwen25-vl"

    def load_model(self, params_snapshot: dict) -> dict:
        import torch
        from transformers import AutoProcessor, Qwen2_5_VLForConditionalGeneration

        repo = (self.manifest or {}).get("hf_repo") or "Qwen/Qwen2.5-VL-3B-Instruct"
        t0 = time.time()
        self.torch = torch
        self.device = "cuda" if torch.cuda.is_available() else "cpu"
        if not torch.cuda.is_available():
            raise WorkerFailure(P.ERR_LOAD_FAILED,
                                "全量形态目标为 8GB GPU offload，不提供 CPU 路径")
        self.model = Qwen2_5_VLForConditionalGeneration.from_pretrained(
            repo,
            **dtype_kwargs(torch.float16),
            device_map="auto",
            max_memory={0: "6.5GiB", "cpu": "20GiB"},
        )
        self.processor = AutoProcessor.from_pretrained(
            repo, min_pixels=256 * 28 * 28, max_pixels=1280 * 28 * 28)
        torch.cuda.reset_peak_memory_stats()
        return {"actual_vram_mb": round(torch.cuda.memory_allocated() / 2**20),
                "load_seconds": round(time.time() - t0, 2), "device": self.device}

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
            if not self.frames_of(inp) and not Path(path).is_file():
                raise WorkerFailure(P.ERR_INVALID_INPUT, f"文件不存在：{path}")
            frame_warnings_all.extend(frame_warnings)
            text = self.processor.apply_chat_template(
                messages, tokenize=False, add_generation_prompt=True)
            image_inputs, _ = process_vision_info(messages)
            inputs = self.processor(text=[text], images=image_inputs,
                                    padding=True, return_tensors="pt").to(self.device)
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
    main_for(QwenVLWorker, "qwen2.5-vl-3b-fp16 worker")
