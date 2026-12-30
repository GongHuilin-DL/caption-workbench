"""v12 回归：JoyCaption 推理期 UndefinedError（chat template 形态）。

用户 v10 实测（v11 同源）：加载成功、743/743 权重载入后，提交任务即
    worker error code=INTERNAL message=UndefinedError: 'list object' has no attribute 'replace'

根因：主 repo 的 chat_template 是 Llama 3.1 风格，内部对 `message['content']`
调 `.replace()`；worker 传了 OpenAI 多模态 content list。官方示例一律用纯
字符串 content，图片通过 processor 的 images= 参数单独传，并明确警告
LLaVA 的 chat 处理很脆弱、input_ids 必须保持整数（只有 pixel_values 转 dtype）。
"""
import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MODELS = ROOT / "models"
sys.path.insert(0, str(MODELS))

import compat.transformers_compat as tc  # noqa: E402


def load_worker():
    path = MODELS / "joycaption-alpha-two-nf4" / "worker.py"
    spec = importlib.util.spec_from_file_location("v12_joycaption", path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


class UndefinedError(Exception):
    """模拟 jinja2.UndefinedError（类名一致即可）。"""


class TextOnlyTemplateProcessor:
    """只对纯字符串 content 工作；list 抛与真机一致的 UndefinedError。"""

    def apply_chat_template(self, conv, **kw):
        for m in conv:
            if isinstance(m.get("content"), list):
                raise UndefinedError("'list object' has no attribute 'replace'")
        assert kw.get("tokenize") is False
        return "<|begin_of_text|>SYSTEM USER<|eot_id|>assistant"


class ListTemplateProcessor:
    """结构化模板：要求 content list（含 {"type":"image"}）。"""

    def apply_chat_template(self, conv, **kw):
        user = conv[-1]["content"]
        if isinstance(user, str):
            raise UndefinedError("'str object' has no attribute 'get'")
        return "structured prompt"


# ---------------------------------------------------------------------------
# 1. 形态判定与 prompt 自适应
# ---------------------------------------------------------------------------

def test_shape_error_detection():
    assert tc.is_chat_template_shape_error(
        UndefinedError("'list object' has no attribute 'replace'"))
    assert tc.is_chat_template_shape_error(RuntimeError("expected string or bytes-like object"))
    assert not tc.is_chat_template_shape_error(RuntimeError("CUDA out of memory"))
    assert not tc.is_chat_template_shape_error(ValueError("bad image tensor"))


def test_build_prompt_uses_plain_text_first():
    jc = load_worker()
    out = jc.build_joycaption_prompt(TextOnlyTemplateProcessor(), "sys", "caption this")
    assert out.startswith("<|begin_of_text|>")
    convs = jc._joycaption_conversations("sys", "caption this")
    assert convs[0][1]["content"] == "caption this"      # 纯字符串形态排首位
    assert convs[1][1]["content"][0] == {"type": "image"}  # 多模态形态兜底


def test_build_prompt_falls_back_to_multimodal_shape():
    jc = load_worker()
    p = ListTemplateProcessor()
    assert jc.build_joycaption_prompt(p, "sys", "caption this") == "structured prompt"


def test_build_prompt_all_shapes_fail_gives_diagnosis():
    jc = load_worker()

    class AlwaysBroken:
        def apply_chat_template(self, conv, **kw):
            raise UndefinedError("'list object' has no attribute 'replace'")

    try:
        jc.build_joycaption_prompt(AlwaysBroken(), "sys", "x")
    except Exception as e:
        msg = str(e)
        assert "两种 conversation 形态" in msg
        assert "UndefinedError" in msg and "processor=AlwaysBroken" in msg
        assert "chat_template.json" in msg
    else:
        raise AssertionError("应抛 WorkerFailure")


def test_build_prompt_does_not_swallow_real_errors():
    jc = load_worker()

    class GpuBoom:
        def apply_chat_template(self, conv, **kw):
            raise RuntimeError("CUDA out of memory")

    try:
        jc.build_joycaption_prompt(GpuBoom(), "sys", "x")
    except RuntimeError as e:
        assert "CUDA out of memory" in str(e)
    else:
        raise AssertionError("真实错误必须原样抛出")


# ---------------------------------------------------------------------------
# 2. processor 调用签名与解码兜底
# ---------------------------------------------------------------------------

def test_processor_called_with_lists_like_official_example():
    seen = {}

    class P:
        def __call__(self, text, images, return_tensors=None, padding=None):
            seen.update(text=text, images=images, return_tensors=return_tensors)
            return {"input_ids": "ids"}

    tc.call_image_text_processor(P(), "PROMPT", "IMG")
    assert seen == {"text": ["PROMPT"], "images": ["IMG"], "return_tensors": "pt"}


def test_processor_signature_fallback_on_type_error():
    seen = {}

    class P:
        def __call__(self, text=None, images=None, return_tensors=None, padding=None):
            if isinstance(text, list):
                raise TypeError("text must be str")
            seen["text"] = text
            return {}

    tc.call_image_text_processor(P(), "PROMPT", "IMG")
    assert seen["text"] == "PROMPT"


def test_decode_uses_tokenizer_decode_like_official_example():
    class Tok:
        def decode(self, ids, skip_special_tokens=True, **kw):
            assert ids == [1, 2, 3]
            return "  a detailed caption  "

    class P:
        tokenizer = Tok()

    assert tc.decode_generated_text(P(), [1, 2, 3]) == "a detailed caption"


def test_decode_falls_back_to_batch_decode():
    class P:
        def batch_decode(self, ids, skip_special_tokens=True):
            return ["caption from batch_decode"]

    assert tc.decode_generated_text(P(), [1]) == "caption from batch_decode"


# ---------------------------------------------------------------------------
# 3. dtype 分流：input_ids 不能变 half
# ---------------------------------------------------------------------------

class FakeTensor:
    def __init__(self, floating, shape=(1, 4)):
        self.floating = floating
        self.shape = shape
        self.calls = []

    def is_floating_point(self):
        return self.floating

    def to(self, *args):
        self.calls.append(args)
        return self


def test_cast_inputs_keeps_token_ids_integral():
    ids, pixel = FakeTensor(False), FakeTensor(True, (1, 3, 384, 384))
    out = tc.cast_inputs_to_dtype({"input_ids": ids, "pixel_values": pixel},
                                  "cuda", "float16")
    assert set(out) == {"input_ids", "pixel_values"}
    assert ids.calls == [("cuda",)], "整数 token id 只能转 device"
    assert pixel.calls == [("cuda", "float16")], "浮点张量必须转 fp16"


# ---------------------------------------------------------------------------
# 4. 完整 infer_batch：真 PIL 图 + stub 模型/processor 跑通
# ---------------------------------------------------------------------------

class FakeOut:
    def __init__(self, tokens):
        self.tokens = tokens

    def __getitem__(self, i):
        if isinstance(i, int):
            return _Slice(self.tokens)
        raise TypeError("unexpected index")


class _Slice(list):
    pass


def test_infer_batch_end_to_end(tmp_path, monkeypatch):
    from PIL import Image

    img = tmp_path / "pic.png"
    Image.new("RGB", (8, 8), (200, 100, 50)).save(img)

    jc = load_worker()
    seen: dict = {}

    class Tok:
        def decode(self, ids, skip_special_tokens=True, **kw):
            return "a detailed caption"

    class Processor(TextOnlyTemplateProcessor):
        tokenizer = Tok()

        def __call__(self, text=None, images=None, return_tensors=None, padding=None):
            seen["text"] = text
            seen["images"] = images
            return {"input_ids": FakeTensor(False),
                    "attention_mask": FakeTensor(False),
                    "pixel_values": FakeTensor(True, (1, 3, 384, 384))}

    class Model:
        def generate(self, **kw):
            seen["generate"] = kw
            return FakeOut([0, 1, 2, 3, 4, 5])

    class Torch:
        float16 = "float16"

        def manual_seed(self, x):
            pass

        class cuda:
            @staticmethod
            def max_memory_allocated():
                return 1024 * 2**20

    w = jc.JoyCaptionWorker()
    w.torch = Torch()
    w.device = "cuda"
    w.processor = Processor()
    w.model = Model()
    w.manifest = {"defaults": {"system_prompt": "You are a helpful image captioner."}}

    res = w.infer_batch({"request_id": "r1", "inputs": [{"ref": str(img)}],
                         "params": {"user_prompt": "Write a detailed caption for this image."}})
    assert len(res["outputs"]["items"]) == 1
    assert res["outputs"]["items"][0]["caption_en"] == "a detailed caption"
    # 官方形态：text 为单元素列表、images 为单元素列表
    assert isinstance(seen["text"], list) and seen["text"][0].startswith("<|begin_of_text|>")
    assert len(seen["images"]) == 1
    # input_ids / attention_mask 保持整数，pixel_values 被转 fp16
    g = seen["generate"]
    assert g["input_ids"].calls == [("cuda",)]
    assert g["attention_mask"].calls == [("cuda",)]
    assert g["pixel_values"].calls == [("cuda", "float16")]
    # 模板再也没收到 content list（否则会 UndefinedError）
    assert "max_new_tokens" in g and "do_sample" in g
