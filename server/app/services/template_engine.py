"""TemplateEngine + StyleValidator（I3 / WP8、WP19）。

四层数据模型：raw → normalized → rendered → user_edits。
三模式：strict_template / llm_fields / llm_rewrite。
15 条校验规则见 template_catalog.VALIDATOR_RULES；llm_call 可注入，沙盒不触网。
"""
from __future__ import annotations

import json
import re
from typing import Callable

from app.services.template_catalog import FAMILY_RULES, VALIDATOR_RULES

SD_BRACKET = re.compile(r"\([^)]*:[0-9.]+\)|\[[^\]]+\]|\bBREAK\b|\bAND\b")
MJ_PARAM = re.compile(r"--[a-z]+|::")
CJK = re.compile(r"[\u4e00-\u9fff]")
ORBIT = re.compile(r"(?:环绕|orbit|360)[^\d]{0,6}(\d{1,3})\s*(?:°|度|deg)?", re.I)
CONFLICT = [("照片级真实", "卡通"), ("photorealistic", "cartoon"),
            ("realistic", "anime style")]
MOTION_WORDS = ("推近", "拉远", "环绕", "跟随", "平移", "pan", "tilt", "tracking",
                "orbit", "zoom", "走向", "转身", "抬起", "飘动", "移动")

FIELD_CONTRACT = ["subject", "subject_details", "scene", "style", "camera_shot",
                  "camera_angle", "lens", "lighting", "motion_subject", "motion_scene",
                  "camera_motion", "quality_tags", "lora_triggers", "text_to_render",
                  "references", "negative", "audio", "constraints"]


def normalize(raw: str, fields: dict | None = None) -> dict:
    """raw 文本 + 结构化字段 → normalized 层。字段优先，文本做启发式兜底。"""
    n = {k: "" for k in FIELD_CONTRACT}
    for k in ("quality_tags", "lora_triggers", "references", "constraints"):
        n[k] = []
    n["raw"] = raw or ""
    for k, v in (fields or {}).items():
        if k in n:
            n[k] = v
    if not fields:
        parts = [p.strip() for p in re.split(r"[,，\n]|BREAK", raw or "") if p.strip()]
        if parts:
            n["subject"] = parts[0]
        if len(parts) > 1:
            n["subject_details"] = parts[1]
        if len(parts) > 2:
            n["scene"] = "，".join(parts[2:4])
        if len(parts) > 4:
            n["style"] = "，".join(parts[4:])
        if SD_BRACKET.search(raw or ""):
            n["lora_triggers"] = SD_BRACKET.findall(raw)
        if MJ_PARAM.search(raw or ""):
            n["constraints"] = MJ_PARAM.findall(raw)
    return n


def _as_list(v) -> list[str]:
    if not v:
        return []
    if isinstance(v, list):
        return [str(x) for x in v if str(x).strip()]
    return [x.strip() for x in str(v).split(",") if x.strip()]


def _strict_render(template: dict, n: dict) -> tuple[str, str | None]:
    """返回 (rendered, negative)。按 grammar_family 与 task_type 分族渲染。"""
    family = template.get("grammar_family", "nl_plain")
    task = template.get("task_type", "t2i")
    rule = FAMILY_RULES.get(family, FAMILY_RULES["nl_plain"])
    joiner = rule["joiner"]
    negative_mode = template.get("negative_mode") or rule["negative_mode"]

    # §3.5 规则 4：I2V 只取运动与约束，丢弃 subject_details / scene
    if task == "i2v":
        n = {**n, "subject": "", "subject_details": "", "scene": ""}
    # §3.5 规则 1：质量标签只进 tag_sd / struct_qwen，其它归并成风格句
    quality = _as_list(n.get("quality_tags"))
    lora = _as_list(n.get("lora_triggers"))
    if rule["quality_tags"]:
        tags = quality + lora
    else:
        tags = []
        # §3.5 规则 1：Flux 等自然语言族不输出质量标签串；Qwen-Image 2.0
        # 结构化族才把它们归并成正向风格句（不是丢弃事实，而是换表达）。
        if quality and family == "struct_qwen":
            n = {**n, "style": (str(n.get("style") or "") + " " + " ".join(quality)).strip()}

    # §3.5 规则 2：text_to_render 一律加引号
    rendered_text = n.get("text_to_render") or ""
    if rendered_text and not (rendered_text.startswith(('"', "“", "'"))):
        rendered_text = f'"{rendered_text}"'
    # §3.5 规则 5：按族用不同引用语法、按上传顺序编号
    refs = _as_list(n.get("references"))
    syntax = template.get("reference_syntax") or ""
    if refs and syntax.startswith("@"):
        ref_text = " ".join(f"@{r}" if not str(r).startswith("@") else str(r) for r in refs)
    elif refs:
        ref_text = " ".join(str(r) for r in refs)
    else:
        ref_text = ""
    # §3.5 规则 7：audio 仅音画同 pass 族输出
    audio = str(n.get("audio") or "") if template.get("support_audio") else ""

    if family == "tag_sd":
        chunks = [str(n.get(k) or "") for k in ("subject", "subject_details", "scene",
                                                "style", "lighting", "camera_shot",
                                                "lens")] + tags
        out = joiner.join(c for c in chunks if c.strip())
        if rendered_text:
            out += joiner + rendered_text
    elif family == "struct_qwen":
        lines = []
        for key, label in (("subject", "主体"), ("subject_details", "主体细节"),
                           ("scene", "场景"), ("style", "风格"), ("lighting", "光线"),
                           ("camera_shot", "景别"), ("camera_angle", "视角"),
                           ("lens", "镜头"), ("motion_subject", "主体动作"),
                           ("motion_scene", "场景运动"), ("camera_motion", "运镜")):
            v = n.get(key)
            if v:
                lines.append(f"{label}：{', '.join(_as_list(v)) if isinstance(v, list) else v}")
        if tags:
            lines.append("质量标签：" + "，".join(tags))
        if rendered_text:
            lines.append(f"画面文字：{rendered_text}")
        if audio:
            lines.append(f"声音：{audio}")
        out = joiner.join(lines)
    elif family == "param_mj":
        base = " ".join(str(n.get(k) or "") for k in
                        ("subject", "subject_details", "scene", "style", "lighting",
                         "camera_shot") if n.get(k))
        tail = " ".join(_as_list(n.get("constraints")))
        ar = n.get("camera_shot") or ""
        out = " ".join(x for x in (base, rendered_text) if x)
        if tail:
            out += " " + tail
        elif ar:
            out += " --ar 16:9"
    elif family == "shot_motion":
        parts = []
        for k in ("motion_subject", "motion_scene", "camera_motion", "lighting",
                  "style", "constraints"):
            v = n.get(k)
            if isinstance(v, list):
                v = "，".join(_as_list(v))
            if v:
                parts.append(str(v))
        if task == "t2v":
            parts.insert(0, str(n.get("subject") or ""))
            if n.get("scene"):
                parts.insert(1, str(n["scene"]))
        if tags:
            parts = tags + parts
        if ref_text:
            parts.append(ref_text)
        if rendered_text:
            parts.append(rendered_text)
        if audio:
            parts.append(audio)
        out = joiner.join(p for p in parts if p.strip())
        if syntax.startswith("[") or template.get("id") == "hailuo_director":
            if n.get("camera_motion") and not str(n["camera_motion"]).startswith("["):
                out = f"[{n['camera_motion']}]" + joiner + out
    else:  # nl_sd3_flux / nl_plain
        chunks = [str(n.get(k) or "") for k in
                  ("subject", "subject_details", "scene", "style", "lighting",
                   "camera_shot", "camera_angle", "lens", "motion_subject",
                   "motion_scene", "camera_motion") if n.get(k)]
        out = joiner.join(c.strip() for c in chunks if c.strip())
        if rendered_text:
            out += " " + rendered_text
        if ref_text:
            out += " " + ref_text
        if audio:
            out += " " + audio
    # 跨族括号清洗（§3.7）：非 tag_sd 族去掉 SD 权重语法字面量
    if not rule["brackets_ok"]:
        out = SD_BRACKET.sub("", out).strip()
    negative = str(n.get("negative") or "") if negative_mode not in ("unsupported", "param") else None
    return out.strip(), negative


class StyleValidator:
    """15 条规则；返回 findings（rule_id/severity/message），errors 不计通过。"""

    @staticmethod
    def validate(text: str, template: dict, n: dict, mode: str = "strict_template") -> dict:
        findings: list[dict] = []

        def add(rid: str, msg: str):
            sev = next((r["severity"] for r in VALIDATOR_RULES if r["id"] == rid), "warning")
            findings.append({"rule_id": rid, "severity": sev, "message": msg})

        family = template.get("grammar_family")
        task = template.get("task_type", "t2i")
        rule = FAMILY_RULES.get(family, FAMILY_RULES["nl_plain"])
        is_video = task in ("t2v", "i2v")
        truncation = template.get("truncation") or {}

        if family != "tag_sd" and SD_BRACKET.search(text):
            add("R01", "检测到 (word:1.2)/[word]/BREAK/AND，非 tag_sd 族会剥离或当字面量")
        if family != "param_mj" and MJ_PARAM.search(text):
            add("R02", "检测到 --ar/--s/::，只有 Midjourney 族支持参数尾缀")
        if (template.get("negative_mode") or rule["negative_mode"]) == "unsupported" \
                and (n.get("negative") or n.get("constraints")):
            if any(str(c).lower().startswith(("guidance", "seed", "negative")) for c in
                   _as_list(n.get("constraints"))) or n.get("negative"):
                add("R03", "该族不支持 negative_prompt/guidance/seed 字段")
        limit = truncation.get("tokens") or truncation.get("words") or truncation.get("chars")
        if limit:
            approx = len(text.split()) if truncation.get("words") else len(text)
            if approx > int(limit):
                add("R04", f"提示词约 {approx} 单位，超过上限 {limit}；需前置截断提示")
        if rule["language"] == "en" and CJK.search(text):
            add("R05", "中文提示词送进只吃英文的模型族，精度会下降")
        if is_video and text.count(",") >= 4 and not any(w in text for w in MOTION_WORDS):
            add("R06", "逗号标签串当作视频提示，输出会几乎静止")
        if not template.get("support_audio") and re.search(r"说[:：]|BGM|配乐|对白|台词|audio",
                                                            text, re.I):
            add("R07", "目标是无声模型，声音/对白会被忽略")
        m = ORBIT.search(text)
        if m and int(m.group(1)) > 45:
            add("R08", f"环绕角度 {m.group(1)}° 超过 Wan2.2 建议的 45°")
        low = text.lower()
        if any(a in low and b in low for a, b in CONFLICT):
            add("R09", "检测到矛盾风格（照片级真实 + 卡通/动漫）")
        if len(_as_list(n.get("subject"))) > 3 or text.count("、") > 12:
            add("R10", "主体过多，社区指南列为高频错误")
        if is_video and not any(w in text for w in MOTION_WORDS):
            add("R11", "未指定镜头运动或动作描述过于模糊")
        if task == "i2v" and (n.get("subject_details") or n.get("scene")):
            add("R12", "I2V 不应重新描述源图物体；应只写运动与约束")
        refs = _as_list(n.get("references"))
        if refs:
            syntax = template.get("reference_syntax") or ""
            if syntax.startswith("@") and len(refs) > 12:
                add("R13", "Seedance 最多 12 个参考槽")
            if any(str(r).startswith("@") for r in refs) and not syntax.startswith("@"):
                add("R13", "引用语法与目标族不匹配，编号须按上传顺序")
        ttr = str(n.get("text_to_render") or "")
        if ttr and '"' not in text and "“" not in text:
            add("R14", "要渲染的文字没有加引号，会被当作普通描述")
        if template.get("prompt_extend_policy") == "default_true" and mode == "llm_rewrite":
            add("R15", "官方 prompt_extend 默认 true 又叠加 llm_rewrite，可能二次扩写漂移")

        errors = [f for f in findings if f["severity"] == "error"]
        return {"passed": not errors, "findings": findings,
                "errors": [f["message"] for f in errors],
                "warnings": [f["message"] for f in findings if f["severity"] == "warning"],
                "rule_count": len(VALIDATOR_RULES)}


class TemplateEngine:
    def __init__(self, llm_call: Callable[[str, str], str] | None = None) -> None:
        self.llm_call = llm_call

    def render(self, template: dict, raw: str, fields: dict | None = None,
               mode: str = "strict_template", user_edits: str | None = None) -> dict:
        if mode not in ("strict_template", "llm_fields", "llm_rewrite"):
            mode = "strict_template"
        warnings: list[str] = []
        degraded = False
        n = normalize(raw, fields)

        if mode == "llm_fields":
            prompt = ("把下面的反推描述抽取为 JSON，键固定为：" +
                      ", ".join(FIELD_CONTRACT) + "。只输出 JSON，不要解释。\n\n" + raw)
            try:
                out = self.llm_call(prompt, "fields") if self.llm_call else None
                parsed = json.loads(out or "")
                if isinstance(parsed, dict):
                    n = normalize(raw, parsed)
                else:
                    raise ValueError("not an object")
            except Exception as e:
                degraded = True
                warnings.append(f"llm_fields 抽取失败（{type(e).__name__}），已降级 strict_template")
                mode = "strict_template"
        rendered, negative = _strict_render(template, n)
        if mode == "llm_rewrite":
            prompt = (f"按目标族 {template.get('grammar_family')} 的风格改写下面这段提示词，"
                      f"保留全部事实，不引入新物体；只输出改写结果。\n\n{rendered}")
            try:
                out = self.llm_call(prompt, "rewrite") if self.llm_call else None
                if out and str(out).strip():
                    rendered = str(out).strip()
            except Exception as e:
                degraded = True
                warnings.append(f"llm_rewrite 失败（{type(e).__name__}），保留 strict_template 结果")

        final = user_edits if user_edits is not None else rendered
        v = StyleValidator.validate(final, template, n, mode)
        return {"raw": raw, "normalized": n, "rendered": rendered,
                "user_edits": final, "negative": negative, "mode": mode,
                "template_id": template.get("id"), "grammar_family": template.get("grammar_family"),
                "task_type": template.get("task_type"), "validator": v,
                "warnings": warnings, "degraded": degraded}
