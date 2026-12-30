"""视频目标风格模板专项（I4 / WP20）。

依赖 WP19 的 29 模板注册表与 I2 的视频 normalized：
- shot_motion 族字段映射（调研 §3.5）；
- T2V / I2V 分模板，I2V 丢弃外观与场景字段；
- 引用编号与上传顺序校验（编号按上传顺序，不按提示词提及顺序）；
- 音画支持过滤；镜头词表从官方指南口径抽取；
- 同一份视频反推可四路渲染：Wan T2V / Wan I2V / Hailuo 方括号运镜 / Seedance @引用。
"""
from __future__ import annotations

import re
from typing import Any

from app.services.template_catalog import CATALOG_BY_ID, WORDBOOKS
from app.services.template_engine import TemplateEngine, normalize

VIDEO_IDS = [t["id"] for t in CATALOG_BY_ID.values() if t["source_kind"] == "video"]
SHOT_MOTION_IDS = [t for t in CATALOG_BY_ID.values()
                   if t["source_kind"] == "video" and t["grammar_family"] == "shot_motion"]

# §3.5 字段映射（shot_motion 族）
SHOT_MOTION_FIELD_MAP: dict[str, dict[str, Any]] = {
    "subject": {"t2v": "主体", "i2v": "丢弃"},
    "subject_details": {"t2v": "主体细节", "i2v": "丢弃"},
    "scene": {"t2v": "场景", "i2v": "丢弃"},
    "style": {"t2v": "风格", "i2v": "风格"},
    "lighting": {"t2v": "光线", "i2v": "光线"},
    "camera_shot": {"t2v": "景别", "i2v": "景别"},
    "camera_angle": {"t2v": "视角", "i2v": "视角"},
    "lens": {"t2v": "镜头", "i2v": "镜头"},
    "motion_subject": {"t2v": "主体动作（必填）", "i2v": "主体动作（必填）"},
    "motion_scene": {"t2v": "场景运动（必填）", "i2v": "场景运动（必填）"},
    "camera_motion": {"t2v": "运镜", "i2v": "运镜"},
    "quality_tags": {"t2v": "仅 tag_sd/struct_qwen 输出", "i2v": "不输出"},
    "lora_triggers": {"t2v": "仅 tag_sd/struct_qwen 输出", "i2v": "不输出"},
    "text_to_render": {"t2v": "一律加引号", "i2v": "一律加引号"},
    "references": {"t2v": "按族引用语法", "i2v": "按族引用语法"},
    "negative": {"t2v": "按 negative_mode", "i2v": "按 negative_mode"},
    "audio": {"t2v": "仅音画同 pass 族", "i2v": "仅音画同 pass 族"},
    "constraints": {"t2v": "约束", "i2v": "约束"},
}

FOUR_WAYS = ["wan_t2v", "wan_i2v", "hailuo_director", "seedance_ref"]
AT_REF = re.compile(r"@(Image|Video|Audio)(\d+)", re.I)
WAN_REF = re.compile(r"(图|视频)(\d+)", re.I)
BRACKET_CMD = re.compile(r"\[[^\[\]]+\]")


def camera_wordbook(template_id: str) -> dict:
    """镜头/运镜词表，只取该模板声明过的官方词表。"""
    t = CATALOG_BY_ID.get(template_id)
    if not t:
        return {}
    names = t.get("wordbook") or {}
    if isinstance(names, dict):
        return {k: list(v) for k, v in names.items()}
    return {n: WORDBOOKS[n] for n in names if n in WORDBOOKS}


def validate_reference_order(template_id: str, references: list[str],
                             upload_order: list[str] | None = None) -> dict:
    """引用编号与上传顺序校验（R13 的 WP20 细化）。

    - Seedance：@Image1/@Video1/@Audio1，最多 12 参考；
    - Wan：图n/视频n；
    - 编号按上传顺序而非提示词提及顺序：给出 upload_order 时，
      返回按上传顺序重排后的引用清单与是否发生错位。
    """
    t = CATALOG_BY_ID.get(template_id)
    if not t:
        return {"ok": False, "error_code": "TEMPLATE_NOT_FOUND", "reordered": [],
                "findings": [f"模板不存在：{template_id}"]}
    syntax = t.get("reference_syntax") or ""
    findings: list[str] = []
    refs = [str(r) for r in (references or [])]
    if syntax.startswith("@"):
        if len(refs) > 12:
            findings.append(f"Seedance 最多 12 参考槽，当前 {len(refs)}")
        for r in refs:
            m = AT_REF.fullmatch(r.strip())
            if not m:
                findings.append(f"引用 {r} 不匹配 @Image1/@Video1/@Audio1 语法")
            elif int(m.group(2)) > 12:
                findings.append(f"引用编号 {r} 超过 12 槽")
        if any(not AT_REF.fullmatch(r.strip()) for r in refs):
            findings.append("编号必须按上传顺序，不能按提示词提及顺序自造")
    elif refs and ("图n" in syntax or "视频n" in syntax):
        for r in refs:
            if not WAN_REF.fullmatch(r.strip()):
                findings.append(f"引用 {r} 不匹配「图n/视频n」语法")
    elif refs:
        findings.append("该模板未声明引用语法；引用将被忽略")

    reordered = list(refs)
    misordered = False
    if upload_order:
        ordered = [r for r in upload_order if r in refs]
        ordered += [r for r in refs if r not in ordered]
        misordered = ordered != refs
        reordered = ordered
        if misordered:
            findings.append("已按上传顺序重排引用编号（原顺序与上传顺序不一致）")
    return {"ok": not findings, "template_id": template_id, "syntax": syntax,
            "reordered": reordered, "misordered": misordered,
            "count": len(refs), "findings": findings}


def filter_audio(template_id: str, audio: str | None) -> dict:
    """音画支持过滤：无声模型忽略声音/对白并给出提示。"""
    t = CATALOG_BY_ID.get(template_id)
    if not t:
        return {"audio": None, "supported": False, "note": "模板不存在"}
    supported = bool(t.get("support_audio"))
    if supported:
        return {"audio": audio or None, "supported": True,
                "note": "音画同 pass 族，可输出台词/声音"}
    return {"audio": None, "supported": False,
            "note": "无声模型（如 Wan2.2）忽略声音/对白/台词/BGM，已过滤"}


def normalize_video_reverse(raw: str, fields: dict | None = None) -> dict:
    """I2 视频反推 normalized → WP20 字段层；补 references/audio 默认空。"""
    n = normalize(raw, fields)
    n.setdefault("references", [])
    n.setdefault("audio", "")
    n.setdefault("constraints", [])
    return n


def render_video_template(template_id: str, normalized: dict,
                          mode: str = "strict_template") -> dict:
    """单模板渲染 + WP20 专项结果（引用校验、音画过滤、镜头词表）。"""
    t = CATALOG_BY_ID.get(template_id)
    if not t or t["source_kind"] != "video":
        return {"ok": False, "error_code": "NOT_VIDEO_TEMPLATE",
                "error_message": f"非视频模板：{template_id}"}
    fields = dict(normalized)
    # I2V 丢弃外观与场景字段（§3.5 规则 4 的显式前置）
    if t["task_type"] == "i2v":
        for k in ("subject", "subject_details", "scene"):
            fields.pop(k, None)
    refs = validate_reference_order(template_id, fields.get("references") or [],
                                    fields.get("upload_order"))
    fields["references"] = refs["reordered"]
    audio = filter_audio(template_id, str(fields.get("audio") or ""))
    fields["audio"] = audio["audio"] or ""
    raw = str(fields.get("raw") or "")
    result = TemplateEngine().render(t, raw, fields, mode)
    result.update({"ok": True, "reference_check": refs, "audio_filter": audio,
                   "wordbook": camera_wordbook(template_id),
                   "shot_motion_map": SHOT_MOTION_FIELD_MAP if
                   t["grammar_family"] == "shot_motion" else {},
                   "dropped_fields": ["subject", "subject_details", "scene"]
                   if t["task_type"] == "i2v" else []})
    return result


def render_four_ways(raw: str, fields: dict | None = None) -> dict:
    """同一份视频反推四路渲染（WP20 验收项）。"""
    n = normalize_video_reverse(raw, fields)
    out = {}
    for tid in FOUR_WAYS:
        out[tid] = render_video_template(tid, dict(n))
    return {"normalized": n, "renders": out, "template_ids": list(FOUR_WAYS)}


def bracket_commands(text: str) -> list[str]:
    """抽 Hailuo 方括号运镜指令，用于校验「单括号单动作」。"""
    return [m.group(0) for m in BRACKET_CMD.finditer(text or "")]


def validate_brackets(template_id: str, text: str) -> dict:
    cmds = bracket_commands(text)
    known = set(WORDBOOKS["hailuo_director_commands"])
    findings = []
    for c in cmds:
        inner = c[1:-1]
        if "," in inner:
            continue     # 同括号内逗号表示同时执行，官方允许
        if inner.strip() not in known:
            findings.append(f"{c} 不在 Hailuo 官方 15 命令词表内")
    return {"ok": not findings, "commands": cmds, "findings": findings,
            "template_id": template_id,
            "note": "单括号单动作；同括号内逗号表示同时执行"}
