"""MiniCPM-V-2_6-int4 候选 worker（v27，权重下载后启用）。

官方契约（openbmb/MiniCPM-V-2_6-int4 模型卡）：
  AutoModel.from_pretrained(..., trust_remote_code=True)
  AutoTokenizer.from_pretrained(..., trust_remote_code=True)
  msgs = [{'role':'user','content':[PIL.Image, PIL.Image, ..., question]}]
  res = model.chat(image=None, msgs=msgs, tokenizer=tokenizer)
视频由项目公共层 FFmpeg 抽帧，本 worker 只把多帧组成一条多图消息。
依赖组固定在 cw-video 环境（transformers 4.40.0 / torch 2.1.2 / bnb 0.43.1）。
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "server"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.workers import protocol as P
from app.workers.worker_base import BaseWorker, WorkerFailure, main_for


class MiniCPMInt4Worker(BaseWorker):
    name = "minicpm-v-2-6-int4"

    def load_model(self, params_snapshot: dict) -> dict:
        import torch
        from PIL import Image  # noqa: F401  确认依赖组可用
        from transformers import AutoModel, AutoTokenizer

        repo = (self.manifest or {}).get("hf_repo") or "openbmb/MiniCPM-V-2_6-int4"
        t0 = time.time()
        self.torch = torch
        if not torch.cuda.is_available():
            raise WorkerFailure(P.ERR_LOAD_FAILED,
                                "MiniCPM int4 需要 CUDA；8GB 卡可 offload 但不提供纯 CPU 路径")
        try:
            self.model = AutoModel.from_pretrained(repo, trust_remote_code=True)
            self.tokenizer = AutoTokenizer.from_pretrained(repo, trust_remote_code=True)
        except Exception as e:
            raise WorkerFailure(P.ERR_LOAD_FAILED,
                                f"权重未就绪或加载失败：{type(e).__name__}；"
                                f"请先运行 scripts/download_video_models.py --model minicpm-v-2-6-int4")
        self.model.eval().to("cuda")
        torch.cuda.reset_peak_memory_stats()
        return {"actual_vram_mb": round(torch.cuda.memory_allocated() / 2**20),
                "load_seconds": round(time.time() - t0, 2), "device": "cuda",
                "note": "trust_remote_code=True；官方 int4 不额外传 quantization_config"}

    def infer_batch(self, request: dict) -> dict:
        from PIL import Image
        p = self.effective_params(request)
        prompt = str(p.get("user_prompt") or "请描述这段视频。")
        items = []
        t0 = time.time()
        for inp in (request.get("inputs") or []):
            frames = self.frames_of(inp)[:self.max_frames(request)]
            imgs = []
            for f in frames:
                path = Path(str(f.get("path") or ""))
                if path.is_file():
                    imgs.append(Image.open(path).convert("RGB"))
            if not imgs:
                ref = Path(str(inp.get("ref") or ""))
                if ref.is_file():
                    imgs.append(Image.open(ref).convert("RGB"))
            if not imgs:
                raise WorkerFailure(P.ERR_INVALID_INPUT, "该条目既无可用帧也无原图")
            stamp = " ".join(f"[帧{f['index']} {float(f.get('ts') or 0):.1f}s]"
                             for f in frames[:len(imgs)])
            msgs = [{"role": "user", "content": [*imgs, (stamp + " " + prompt).strip()]}]
            with self.torch.no_grad():
                text = self.model.chat(image=None, msgs=msgs, tokenizer=self.tokenizer,
                                       sampling=bool(p.get("do_sample", True)),
                                       temperature=float(p.get("temperature", 0.7)),
                                       max_new_tokens=int(p.get("max_new_tokens", 512)))
            items.append({"text_raw": str(text), "caption_en": str(text),
                          "text_zh": str(text), "frames": len(imgs)})
        return {"outputs": {"items": items},
                "timings": {"infer": round(time.time() - t0, 3)},
                "vram_peak_mb": round(self.torch.cuda.max_memory_allocated() / 2**20)
                                if self.torch.cuda.is_available() else None}


if __name__ == "__main__":
    main_for(MiniCPMInt4Worker, "MiniCPM-V-2.6 int4 video-frame worker")
