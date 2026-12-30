"""Provider 预设：广泛覆盖云 API 兼容端点 + 本地 Ollama / llama-server（WP3）。

base_url 均来自各厂官方文档口径；`verified` 表示是否拿到一手文档。
"""
from __future__ import annotations

PRESETS: list[dict] = [
    {"id": "openai", "name": "OpenAI", "base_url": "https://api.openai.com/v1", "verified": "official"},
    {"id": "deepseek", "name": "DeepSeek", "base_url": "https://api.deepseek.com", "verified": "official"},
    {"id": "dashscope", "name": "阿里云百炼（兼容模式）",
     "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1", "verified": "official"},
    {"id": "ark", "name": "火山方舟", "base_url": "https://ark.cn-beijing.volces.com/api/v3",
     "verified": "official"},
    {"id": "zhipu", "name": "智谱 BigModel", "base_url": "https://open.bigmodel.cn/api/paas/v4",
     "verified": "official"},
    {"id": "moonshot", "name": "Kimi / Moonshot", "base_url": "https://api.moonshot.cn/v1",
     "verified": "community"},
    {"id": "siliconflow", "name": "硅基流动 SiliconFlow",
     "base_url": "https://api.siliconflow.cn/v1", "verified": "community"},
    {"id": "modelscope", "name": "魔搭 ModelScope",
     "base_url": "https://api-inference.modelscope.cn/v1", "verified": "community"},
    {"id": "minimax", "name": "MiniMax", "base_url": "https://api.minimaxi.com/v1",
     "verified": "community"},
    {"id": "baichuan", "name": "百川智能", "base_url": "https://api.baichuan-ai.com/v1",
     "verified": "community"},
    {"id": "stepfun", "name": "阶跃星辰", "base_url": "https://api.stepfun.com/v1",
     "verified": "community"},
    {"id": "qianfan", "name": "百度千帆", "base_url": "https://qianfan.baidubce.com/v2",
     "verified": "community"},
    {"id": "hunyuan", "name": "腾讯混元 / TokenHub",
     "base_url": "https://api.hunyuan.cloud.tencent.com/v1", "verified": "community"},
    {"id": "spark", "name": "讯飞星火", "base_url": "https://spark-api-open.xf-yun.com/v1",
     "verified": "community"},
    {"id": "mimo", "name": "小米 MiMo", "base_url": "https://api.xiaomimimo.com/v1",
     "verified": "community"},
    {"id": "360", "name": "360 智脑", "base_url": "https://api.360.cn/v1", "verified": "community"},
    {"id": "ppio", "name": "PPIO 派欧云", "base_url": "https://api.ppinfra.com/v3/openai",
     "verified": "community"},
    {"id": "infini", "name": "无问芯穹", "base_url": "https://cloud.infini-ai.com/maas/v1",
     "verified": "community"},
    {"id": "baidu-models", "name": "模力方舟", "base_url": "https://api.suanli.cn/v1",
     "verified": "community"},
    {"id": "groq", "name": "Groq", "base_url": "https://api.groq.com/openai/v1",
     "verified": "community"},
    {"id": "anthropic", "name": "Anthropic（OpenAI 兼容）",
     "base_url": "https://api.anthropic.com/v1", "verified": "community"},
    {"id": "ollama-local", "name": "本地 Ollama（Win11 / WSL 直连）",
     "base_url": "http://127.0.0.1:11434", "adapter": "ollama", "verified": "official",
     "bypass_local": True},
    {"id": "llama-server-local", "name": "本地 llama.cpp / llama-server",
     "base_url": "http://127.0.0.1:8080", "adapter": "llama_server", "verified": "official",
     "bypass_local": True},
]

# 云翻译 Provider 预设（WP4；不安装本地 LibreTranslate）
TRANSLATE_PRESETS: list[dict] = [
    {"id": "deepl", "name": "DeepL", "base_url": "https://api.deepl.com/v2/translate"},
    {"id": "google-translate", "name": "Google Translate",
     "base_url": "https://translation.googleapis.com/language/translate/v2"},
    {"id": "azure-translator", "name": "Azure Translator",
     "base_url": "https://api.cognitive.microsofttranslator.com/translate"},
    {"id": "youdao", "name": "有道翻译", "base_url": "https://openapi.youdao.com/api"},
    {"id": "baidu-translate", "name": "百度翻译", "base_url": "https://fanyi-api.baidu.com/api/trans/vip/translate"},
    {"id": "tencent-translate", "name": "腾讯云翻译", "base_url": "https://tmt.tencentcloudapi.com"},
    {"id": "ali-translate", "name": "阿里云机器翻译", "base_url": "https://mt.aliyuncs.com"},
    {"id": "caiyun", "name": "彩云小译", "base_url": "http://api.interpreter.caiyunai.com/v1/translator"},
    {"id": "papago", "name": "Papago", "base_url": "https://papago.apigw.ntruss.com/translation/v1"},
]


def presets_payload() -> dict:
    return {"llm": PRESETS, "translate": TRANSLATE_PRESETS,
            "count": len(PRESETS) + len(TRANSLATE_PRESETS)}
