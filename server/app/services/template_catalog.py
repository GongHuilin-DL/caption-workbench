"""目标风格模板目录（I3 / WP8、WP19）。

29 个模板 ID：28 个来自 `docs/target-style-models.md` §5.1/§5.2 清单，
外加 `hailuo_director`（§2.2 官方 cheat sheet 明确列出的 15 个方括号命令）。
6 个 grammar_family：tag_sd / nl_sd3_flux / struct_qwen / param_mj / nl_plain / shot_motion。
词表只从调研文档记录的官方指南口径抽取，不自造（§2.2 实话原则）。
"""
from __future__ import annotations

import json
import time

GRAMMAR_FAMILIES = ("tag_sd", "nl_sd3_flux", "struct_qwen", "param_mj",
                    "nl_plain", "shot_motion")
TASK_TYPES = ("t2i", "i2i", "t2v", "i2v")
RENDER_MODES = ("strict_template", "llm_fields", "llm_rewrite")

FAMILY_RULES = {
    "tag_sd": {"label": "SD 标签串", "joiner": ", ", "weight_syntax": "sd_brackets",
               "language": "en", "negative_mode": "required",
               "quality_tags": True, "brackets_ok": True},
    "nl_sd3_flux": {"label": "SD3/Flux 自然语言", "joiner": " ",
                    "weight_syntax": "none", "language": "en",
                    "negative_mode": "optional", "quality_tags": False,
                    "brackets_ok": False},
    "struct_qwen": {"label": "Qwen-Image 结构化中文", "joiner": "\n",
                    "weight_syntax": "none", "language": "zh",
                    "negative_mode": "optional", "quality_tags": True,
                    "brackets_ok": False},
    "param_mj": {"label": "Midjourney 参数尾缀", "joiner": " ",
                 "weight_syntax": "mj_colons", "language": "en",
                 "negative_mode": "param", "quality_tags": False,
                 "brackets_ok": False},
    "nl_plain": {"label": "通用自然语言", "joiner": " ",
                 "weight_syntax": "none", "language": "any",
                 "negative_mode": "optional", "quality_tags": False,
                 "brackets_ok": False},
    "shot_motion": {"label": "镜头/动作族", "joiner": "，",
                    "weight_syntax": "none", "language": "any",
                    "negative_mode": "optional", "quality_tags": False,
                    "brackets_ok": False},
}

WORDBOOKS = {
    "hailuo_director_commands": [
        "Push in", "Pull out", "Zoom in", "Zoom out", "Pan left", "Pan right",
        "Tilt up", "Tilt down", "Truck left", "Truck right", "Pedestal up",
        "Pedestal down", "Tracking shot", "Shake", "Static shot",
    ],
    "wan22_lighting": ["日光", "人工光", "月光", "实用光", "火光", "荧光", "阴天光",
                       "混合光", "晴天光"],
    "wan22_light_type": ["柔光", "硬光", "高对比度", "侧光", "底光", "低对比度",
                         "边缘光", "剪影"],
    "wan22_camera": ["pan", "tilt", "tracking", "orbit"],
    "hunyuan_motion": ["上下移动", "左右移动", "推拉", "俯仰", "环绕", "360°",
                       "跟随", "静止"],
    "seedance_references": ["@Image1", "@Video1", "@Audio1"],
    "wan_references": ["图n", "视频n"],
    "generic_motion": ["推近", "拉远", "环绕", "侧向", "垂直", "无运动", "手持", "航拍"],
}

# 15 条校验规则（WP19；依据调研 §3.7 常见误配与 §2 跨族规律）
VALIDATOR_RULES = [
    {"id": "R01", "name": "跨族括号权重", "severity": "error",
     "note": "(word:1.2)/BREAK/AND 送进非 tag_sd 族会被剥离或当字面量"},
    {"id": "R02", "name": "MJ 参数误用", "severity": "error",
     "note": "--ar/--s/:: 只属于 param_mj 族"},
    {"id": "R03", "name": "不支持的负向字段", "severity": "error",
     "note": "negative_mode=unsupported 时不得给 negative/guidance/seed"},
    {"id": "R04", "name": "静默截断", "severity": "warning",
     "note": "超过 truncation 上限需前置提示，不可静默截断"},
    {"id": "R05", "name": "中文送进英文族", "severity": "warning",
     "note": "tag_sd/param_mj 等族只吃英文"},
    {"id": "R06", "name": "静态标签串当视频提示", "severity": "error",
     "note": "标签串当视频提示会输出几乎静止画面"},
    {"id": "R07", "name": "无声模型写声音", "severity": "warning",
     "note": "support_audio=0 时对白/BGM 会被忽略"},
    {"id": "R08", "name": "环绕角度过大", "severity": "warning",
     "note": "Wan2.2 建议环绕 ≤45°"},
    {"id": "R09", "name": "矛盾风格", "severity": "warning",
     "note": "照片级真实 + 卡通风格"},
    {"id": "R10", "name": "主体过多", "severity": "warning", "note": "社区指南四大高频错误之一"},
    {"id": "R11", "name": "动作模糊/未指定镜头运动", "severity": "warning",
     "note": "视频族动作必须描述过程"},
    {"id": "R12", "name": "I2V 冗余描述", "severity": "warning",
     "note": "I2V 只写运动与约束，丢弃 subject_details/scene"},
    {"id": "R13", "name": "引用编号与顺序", "severity": "error",
     "note": "编号按上传顺序而非提示词提及顺序；Seedance 最多 12 参考"},
    {"id": "R14", "name": "渲染文字未加引号", "severity": "warning",
     "note": "text_to_render 一律加引号，否则被当普通描述"},
    {"id": "R15", "name": "二次扩写", "severity": "warning",
     "note": "prompt_extend 默认 true 又叠加 llm_rewrite 会语义漂移"},
]

# (id, family, task_type, 差异字段)
_SPECS = [
    # ---- 图像侧 14 个（§5.1） ----
    ("sd15_tag", "tag_sd", "t2i", {"truncation": {"tokens": 77},
        "negative": "lowres, bad anatomy, extra fingers", "verified": "official",
        "prompt_extend_policy": "none", "example": "1girl, smile, (soft lighting:1.2), BREAK, outdoors"}),
    ("sdxl_tag", "tag_sd", "t2i", {"truncation": {"tokens": 77},
        "negative": "blurry, watermark", "verified": "official",
        "example": "a red fox, forest, cinematic lighting"}),
    ("sd3_nl", "nl_sd3_flux", "t2i", {"truncation": {"tokens": 512},
        "negative_mode": "optional", "verified": "official"}),
    ("flux1_nl", "nl_sd3_flux", "t2i", {"negative_mode": "unsupported",
        "verified": "official", "truncation": {"tokens": 512}}),
    ("flux_kontext_edit", "nl_sd3_flux", "i2i", {"negative_mode": "unsupported",
        "verified": "official", "truncation": {"tokens": 512}}),
    ("flux2_nl", "nl_sd3_flux", "t2i", {"negative_mode": "unsupported",
        "verified": "official", "truncation": {"tokens": 512}}),
    ("zimage_turbo", "nl_plain", "t2i", {"negative_mode": "unsupported",
        "language": "zh", "verified": "official"}),
    ("qwen_image_struct", "struct_qwen", "t2i", {"language": "zh",
        "negative_mode": "optional", "truncation": {"tokens": 1300, "negative_chars": 500},
        "prompt_extend_policy": "default_true", "verified": "official"}),
    ("midjourney_param", "param_mj", "t2i", {"negative_mode": "param",
        "weight_syntax": "mj_colons", "verified": "official",
        "example": "a lighthouse at dusk --ar 16:9 --s 250"}),
    ("anime_sdxl_tag", "tag_sd", "t2i", {"verified": "community",
        "truncation": {"tokens": 77}}),
    ("wan_image", "nl_plain", "t2i", {"language": "zh-en",
        "prompt_extend_policy": "default_true", "verified": "official"}),
    ("dalle_nl", "nl_plain", "t2i", {"verified": "community"}),
    ("nl_plain_generic", "nl_plain", "t2i", {"verified": "unverified"}),
    ("zh_nl_generic", "nl_plain", "t2i", {"language": "zh", "verified": "unverified"}),
    # ---- 视频侧 15 个（§5.2 + hailuo_director） ----
    ("wan_t2v", "shot_motion", "t2v", {"language": "zh-en", "verified": "official",
        "wordbook": ["wan22_lighting", "wan22_light_type", "wan22_camera"]}),
    ("wan_i2v", "shot_motion", "i2v", {"language": "zh-en", "verified": "official",
        "truncation": {"words": 100}}),
    ("wan_ref", "shot_motion", "t2v", {"language": "zh-en", "verified": "community",
        "reference_syntax": "图n/视频n", "support_audio": 1}),
    ("minimax_h3", "shot_motion", "t2v", {"verified": "official",
        "support_audio": 1, "reference_syntax": "自然语言点名参考"}),
    ("hailuo02", "shot_motion", "t2v", {"verified": "community",
        "wordbook": ["hailuo_director_commands"]}),
    ("hailuo_director", "shot_motion", "t2v", {"verified": "official",
        "wordbook": ["hailuo_director_commands"],
        "render_syntax": "[Push in] 单括号单动作；同括号内逗号表示同时执行"}),
    ("seedance_ref", "shot_motion", "t2v", {"verified": "official",
        "reference_syntax": "@Image1/@Video1/@Audio1", "support_audio": 1,
        "wordbook": ["seedance_references"]}),
    ("kling_t2v", "shot_motion", "t2v", {"verified": "community"}),
    ("hunyuan_t2v", "shot_motion", "t2v", {"verified": "official",
        "wordbook": ["hunyuan_motion"]}),
    ("cogvideo_zh", "shot_motion", "t2v", {"language": "zh", "verified": "unverified"}),
    ("veo_nl", "nl_plain", "t2v", {"verified": "unverified"}),
    ("sora_nl", "nl_plain", "t2v", {"verified": "unverified"}),
    ("runway_luma_pika", "nl_plain", "t2v", {"verified": "unverified"}),
    ("ltx_mochi_svd", "nl_plain", "t2v", {"verified": "unverified"}),
    ("video_nl_generic", "nl_plain", "t2v", {"verified": "unverified"}),
]

INPUT_FIELDS = ["subject", "subject_details", "scene", "style", "camera_shot",
                "camera_angle", "lens", "lighting", "motion_subject", "motion_scene",
                "camera_motion", "quality_tags", "lora_triggers", "text_to_render",
                "references", "negative", "audio", "constraints"]


def build_catalog() -> list[dict]:
    out = []
    for tid, family, task, diff in _SPECS:
        rule = FAMILY_RULES[family]
        t = {
            "id": tid, "name": tid, "grammar_family": family, "task_type": task,
            "source_kind": "video" if task in ("t2v", "i2v") else "image",
            "language": rule["language"], "input_fields": list(INPUT_FIELDS),
            "render_syntax": f"{family} 拼接规则（joiner={rule['joiner']!r}）",
            "example": "", "negative": None,
            "negative_mode": rule["negative_mode"],
            "weight_syntax": rule["weight_syntax"],
            "truncation": {}, "render_mode": "strict_template",
            "llm_instruction_id": None, "validator_json": [r["id"] for r in VALIDATOR_RULES],
            "wordbook": {}, "prompt_extend_policy": "none",
            "support_audio": 0, "reference_syntax": None,
            "verified": "official", "base_template_id": None, "version": 1,
        }
        t.update(diff)
        if "wordbook" in diff:
            names = diff["wordbook"]
            t["wordbook"] = {n: WORDBOOKS[n] for n in names}
        out.append(t)
    return out


CATALOG = build_catalog()
CATALOG_BY_ID = {t["id"]: t for t in CATALOG}


def seed_templates(db) -> int:
    now = time.time()
    n = 0
    for t in CATALOG:
        cur = db.execute(
            "INSERT OR IGNORE INTO templates(id,name,grammar_family,task_type,source_kind,"
            " language,input_fields_json,render_syntax,example,negative,negative_mode,"
            " weight_syntax,truncation_json,render_mode,llm_instruction_id,validator_json,"
            " wordbook_json,prompt_extend_policy,support_audio,reference_syntax,verified,"
            " base_template_id,version,created_at,updated_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (t["id"], t["name"], t["grammar_family"], t["task_type"], t["source_kind"],
             t["language"], json.dumps(t["input_fields"], ensure_ascii=False),
             t["render_syntax"], t["example"], t["negative"], t["negative_mode"],
             t["weight_syntax"], json.dumps(t["truncation"], ensure_ascii=False),
             t["render_mode"], t["llm_instruction_id"],
             json.dumps(t["validator_json"], ensure_ascii=False),
             json.dumps(t["wordbook"], ensure_ascii=False),
             t["prompt_extend_policy"], t["support_audio"], t["reference_syntax"],
             t["verified"], t["base_template_id"], t["version"], now, now))
        n += cur.rowcount
        if cur.rowcount:
            db.execute(
                "INSERT INTO template_versions(id,template_id,version,snapshot_json,created_at) "
                "VALUES(?,?,?,?,?)",
                (f"tv-{t['id']}-1", t["id"], 1,
                 json.dumps(t, ensure_ascii=False), now))
    return n
