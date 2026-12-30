"""WD14 Tagger worker（ONNX Runtime，CUDA 优先 CPU 回退）。

标签分类依据 selected_tags.csv 的 category 列（9=rating，0=general，4=character）。
"""
from __future__ import annotations

import csv
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "server"))

from app.workers import protocol as P
from app.workers.worker_base import BaseWorker, WorkerFailure, main_for


def static_batch_of_shape(shape: list) -> int | None:
    """ONNX 输入第一维是固定整数时返回该 batch 值，否则 None（动态维）。

    v11：静态图必须按固定 batch 推理，调度器据此对余数批做样本填充。
    """
    first = shape[0] if shape else None
    return int(first) if isinstance(first, int) and first > 0 else None


def infer_input_layout(shape: list) -> tuple[str, int]:
    """从 ONNX 输入 shape 推 (布局, 边长)。

    典型 WD v3: ["batch", 448, 448, 3] → ("nhwc", 448)
    少数 NCHW 导出: ["batch", 3, 448, 448] → ("nchw", 448)
    """
    if len(shape) >= 4 and shape[-1] == 3:
        layout = "nhwc"
        spatial = [shape[1], shape[2]]
    elif len(shape) >= 4 and shape[1] == 3:
        layout = "nchw"
        spatial = [shape[2], shape[3]]
    else:
        return "nhwc", 448
    size = next((int(x) for x in spatial if isinstance(x, int)), 448)
    return layout, size


class WD14Worker(BaseWorker):
    name = "wd14"

    def load_model(self, params_snapshot: dict) -> dict:
        import onnxruntime as ort
        from huggingface_hub import snapshot_download

        repo = (self.manifest or {}).get("hf_repo") or "SmilingWolf/wd-vit-tagger-v3"
        t0 = time.time()
        # 权重已本地缓存时不再联网校验（HF_HUB_OFFLINE 由 spawn.worker_env 注入；
        # 这里再显式声明一次，避免任何版本差异触发退避重试）。
        local = Path(snapshot_download(repo, allow_patterns=["*.onnx", "*.csv"],
                                       local_files_only=True))
        onnx_files = list(local.glob("*.onnx"))
        if not onnx_files:
            raise WorkerFailure(P.ERR_LOAD_FAILED,
                                f"未找到 .onnx 权重（离线缓存）：{local}；"
                                f"如需下载请设 CW_OFFLINE=0 后先跑一次")
        cuda_hint = None
        try:
            self.sess = ort.InferenceSession(
                str(onnx_files[0]),
                providers=["CUDAExecutionProvider", "CPUExecutionProvider"])
        except Exception:
            self.sess = ort.InferenceSession(str(onnx_files[0]),
                                             providers=["CPUExecutionProvider"])
        # WD v3 ONNX 输入是 NHWC / BGR / 0-255 float32（官方 inference 代码）：
        #   image = np.asarray(im)[:, :, ::-1]; np.expand_dims(image, 0).astype(np.float32)
        # 早期实现按 NCHW + /255 送进去，onnxruntime 直接报
        #   "index 1 Got: 3 Expected: 448 / index 3 Got: 448 Expected: 3"。
        # 这里按实际图输入 shape 判定布局，兼容 NHWC 与 NCHW 两种导出。
        shape = list(self.sess.get_inputs()[0].shape)
        self.layout, self.size = infer_input_layout(shape)
        # v11：ONNX 输入第一维是 "batch" 字符串时是动态维（任意余数批都能跑）；
        # 若导出时写死为整数（如 8），余数批 np.stack 出的形状与图不匹配，
        # 会报 INVALID_ARGUMENT，最后几个条目就"没执行"。把契约回报给调度器，
        # 由调度器用填充样本补齐，并把填充位的结果丢掉。
        self.static_batch_size = static_batch_of_shape(shape)
        self.static_batch = self.static_batch_size is not None
        active = self.sess.get_providers()
        if "CUDAExecutionProvider" not in active:
            # onnxruntime 对 CUDA EP 创建失败只打 stderr warning、不抛异常，
            # 于是"加载成功"其实已回退 CPU。必须把这点显式回报，否则用户会
            # 以为 GPU 推理已就绪，看到的是 CPU 慢推理/莫名失败。
            cuda_hint = ("CUDAExecutionProvider 不可用，已回退 CPU（需 CUDA 12.*、"
                         "cuDNN 9.*、libcublasLt.so.12 且对 onnxruntime-gpu 可见）；"
                         "CPU 推理明显更慢，WSL 下请安装对应依赖或忽略此提示")
        self.input_name = self.sess.get_inputs()[0].name
        csv_path = local / "selected_tags.csv"
        if not csv_path.exists():
            raise WorkerFailure(P.ERR_LOAD_FAILED, "未找到 selected_tags.csv")
        self._load_tags(csv_path)
        return {"actual_vram_mb": None,
                "load_seconds": round(time.time() - t0, 2),
                "provider": self.sess.get_providers()[0],
                "cuda_fallback": cuda_hint is not None,
                "cuda_hint": cuda_hint,
                "static_batch": self.static_batch,
                "static_batch_size": self.static_batch_size,
                "tags_loaded": len(self.tags)}

    def _load_tags(self, csv_path: Path) -> None:
        self.tags: list[str] = []
        self.idx_rating: list[int] = []
        self.idx_general: list[int] = []
        self.idx_character: list[int] = []
        with open(csv_path, "r", encoding="utf-8") as f:
            reader = csv.reader(f)
            header = next(reader)
            name_col = header.index("name") if "name" in header else 1
            cat_col = header.index("category") if "category" in header else 2
            i = 0
            for row in reader:
                if len(row) <= max(name_col, cat_col):
                    continue
                self.tags.append(row[name_col])
                cat = int(row[cat_col])
                if cat == 9:
                    self.idx_rating.append(i)
                elif cat == 0:
                    self.idx_general.append(i)
                elif cat == 4:
                    self.idx_character.append(i)
                i += 1

    def _load_image(self, ref: str):
        from PIL import Image
        p = Path(ref)
        if not p.is_file():
            raise WorkerFailure(P.ERR_INVALID_INPUT, f"文件不存在：{ref}")
        im = Image.open(p)
        if im.mode in ("RGBA", "LA", "P"):
            im = im.convert("RGBA")
            bg = Image.new("RGBA", im.size, (255, 255, 255, 255))
            im = Image.alpha_composite(bg, im)
        return im.convert("RGB")

    def _preprocess(self, im):
        import numpy as np
        from PIL import Image   # F35：Image.LANCZOS 需要本函数内导入
        # 官方预处理先白底补成正方形再缩放，避免长图被拉伸
        w, h = im.size
        side = max(w, h)
        if w != h:
            canvas = Image.new("RGB", (side, side), (255, 255, 255))
            canvas.paste(im, ((side - w) // 2, (side - h) // 2))
            im = canvas
        im = im.resize((self.size, self.size), Image.LANCZOS)
        arr = np.asarray(im, dtype=np.float32)[:, :, ::-1]   # RGB → BGR，保持 0-255
        return arr if getattr(self, "layout", "nhwc") == "nhwc" else arr.transpose(2, 0, 1)

    def infer_batch(self, request: dict) -> dict:
        import numpy as np

        p = self.effective_params(request)
        rid = str(request.get("request_id") or "")
        th_g = float(p.get("threshold_general", 0.35))
        th_c = float(p.get("threshold_character", 0.85))
        # WD v3 ONNX 图内已含 sigmoid，输出即概率；再做一次会把所有分数抬到
        # >0.5，阈值 0.35 形同虚设。保留参数仅用于非 v3 导出。
        apply_sig = bool(p.get("apply_sigmoid", False))
        exclude = {str(x).strip().lower() for x in (p.get("exclude_tags") or [])}

        t0 = time.time()
        inputs = list(request["inputs"])
        # 调度器已按契约填充；这里再兜一道，保证任何调用路径都不会把
        # 非静态尺寸的 blobs 送进固定 batch 的 ONNX 图。
        if getattr(self, "static_batch", False) and self.static_batch_size \
                and inputs and len(inputs) < self.static_batch_size:
            inputs += [dict(inputs[-1])] * (self.static_batch_size - len(inputs))
        imgs = [self._load_image(inp["ref"]) for inp in inputs]
        blobs = np.stack([self._preprocess(im) for im in imgs]).astype(np.float32)
        scores = self.sess.run(None, {self.input_name: blobs})[0]
        if apply_sig:
            scores = 1.0 / (1.0 + np.exp(-scores))
        self.report_progress(rid, 80)

        items = []
        for row in scores:
            general = sorted(
                ((self.tags[i], float(row[i])) for i in self.idx_general
                 if row[i] >= th_g and self.tags[i].lower() not in exclude),
                key=lambda x: -x[1])
            character = sorted(
                ((self.tags[i], float(row[i])) for i in self.idx_character
                 if row[i] >= th_c),
                key=lambda x: -x[1])
            rating_name, rating_conf = max(
                ((self.tags[i], float(row[i])) for i in self.idx_rating),
                key=lambda x: x[1], default=("", 0.0))
            text_raw = ", ".join([n for n, _ in general] + [n for n, _ in character])
            tags = ([{"name": n, "confidence": round(c, 4), "category": "general"}
                     for n, c in general]
                    + [{"name": n, "confidence": round(c, 4), "category": "character"}
                       for n, c in character])
            items.append({
                "text_raw": text_raw,
                "tags": tags,
                "rating": f"{rating_name} ({rating_conf:.2f})" if rating_name else None,
            })
            self.report_progress(rid, 90)

        return {"outputs": {"items": items}, "vram_peak_mb": None,
                "timings": {"infer": round(time.time() - t0, 3)}}

    def capabilities(self) -> dict:
        return {"backends": ["onnx"], "max_batch": 8,
                "tasks": ["single_image", "batch_image"]}


if __name__ == "__main__":
    main_for(WD14Worker, "wd14-vit-tagger-v3 worker")
