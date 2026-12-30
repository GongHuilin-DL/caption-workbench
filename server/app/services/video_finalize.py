"""v35 · 视频多帧推理文本 → 文本 LLM → 最终视频描述（决策 4 / WP7 补链）。

v34 及以前只有「分段局部描述 → 文本 LLM 归并」一条 LLM 链路，且必须勾选
segmented 才触发；**单次多帧推理的 VLM 输出被直接当作最终结果**，没有再输入
给 LLM 生成最终视频描述。本模块把这一步做成独立、可复用、可注入的纯附加动作：

- 输入既可以是多帧 VLM 的按时间戳描述，也可以是分段归并结果；
- LLM 从已启用的 llm Provider 里挑（ollama / llama_server / openai_compat，
  与 video_merge 同源），支持用户自定义指令；
- 结果写 generations（kind=video_finalize）与 prompt_versions 版本快照
  （有条目时），无条目时**不伪造**版本快照并给出结构化说明；
- 无可用 LLM / 调用失败时降级为原文并标 degraded + error_code，不静默；
- 任何异常都不改变上游任务/推理的终态。
"""
from __future__ import annotations

import json

from app.services import asset_gallery, generation_service, video_merge
from app.services.events import emit

SYSTEM_PROMPT = (
    "你是视频提示词编辑。下面是一段视频由多帧视觉模型生成的按时间戳/分段描述。"
    "请整理成一段连贯、可直接使用的最终视频描述：按时间顺序写清主体动作过程、"
    "场景动态、镜头运动、光线与风格；合并重复信息，补齐时序衔接，"
    "不要编造未出现的物体或情节，不要输出解释、标题或时间戳列表。"
    "只输出最终描述正文。"
)

DEFAULT_INSTRUCTION = "把以上多帧描述整理成最终视频描述文本。"


def current_version_text(db, item_id: str | None) -> str:
    """取条目当前版本快照文本（single-segment 任务完成后用它作 LLM 输入）。"""
    if not item_id:
        return ""
    rows = db.query(
        "SELECT * FROM prompt_versions WHERE item_id=? AND is_current=1 "
        "ORDER BY version_no DESC LIMIT 1", (item_id,))
    if not rows:
        return ""
    v = dict(rows[0])
    return str(v.get("text_zh") or v.get("text_en") or v.get("raw") or "").strip()


def finalize_description(db, registry, *, text: str,
                         item_id: str | None = None,
                         provider_id: str | None = None,
                         instruction: str = "",
                         source_kind: str = "video_frames",
                         llm_call=None) -> dict:
    """把多帧/分段描述整理成最终视频描述；返回结构化结果，绝不抛 500。

    llm_call(messages, params) -> str 可注入（契约回归不触网）；None 时走真实 Provider。
    """
    raw = str(text or "").strip()
    gid = generation_service.new_generation(
        db, kind="video_finalize", item_id=item_id,
        provider_id=provider_id or "", llm_mode="llm_finalize")
    generation_service._set_status(db, gid, "running")
    if not raw:
        generation_service._set_status(db, gid, "failed", error_code="EMPTY_SOURCE_TEXT")
        return {"ok": False, "text": "", "raw": raw, "mode": "none",
                "degraded": True, "generation_id": gid,
                "error_code": "EMPTY_SOURCE_TEXT",
                "error_message": "多帧推理文本为空，无法生成最终描述"}

    row = video_merge._pick_llm(db, provider_id)
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": (instruction.strip() or DEFAULT_INSTRUCTION)
                                    + "\n\n" + raw},
    ]
    warnings: list[str] = []
    degraded = False
    error_code = None
    final_text = raw
    mode = "llm_finalize"

    if llm_call is not None:
        try:
            out = str(llm_call(messages, {"output_limit": 1024, "temperature": 0.3}) or "").strip()
            if out:
                final_text = out
            else:
                degraded, error_code = True, "EMPTY_LLM_OUTPUT"
        except Exception as e:
            degraded, error_code = True, "LLM_CALL_FAILED"
            warnings.append(f"最终描述 LLM 调用异常（{type(e).__name__}），已降级为原文")
    elif row is None or registry is None:
        mode, degraded, error_code = "passthrough_fallback", True, "NO_LLM_PROVIDER"
        warnings.append("未找到已启用的文本 LLM Provider（可在 /providers 配置或 /services 应用），"
                        "已降级返回原始多帧描述")
    else:
        try:
            adapter = registry.adapter(row["id"])
            key = registry.secret(row["id"])
            out = ""
            if adapter is not None:
                result = adapter.chat(messages, {"output_limit": 1024,
                                                 "temperature": 0.3}, key)
                out = video_merge._extract_text(result)
                if not out and result is not None and not result.ok:
                    error_code = result.error_code or "LLM_CALL_FAILED"
            if out:
                final_text = out.strip()
            else:
                mode, degraded = "passthrough_fallback", True
                error_code = error_code or "EMPTY_LLM_OUTPUT"
                warnings.append("文本 LLM 未返回可用最终描述，已降级为原始多帧描述")
        except Exception as e:
            mode, degraded, error_code = "passthrough_fallback", True, "LLM_CALL_FAILED"
            warnings.append(f"最终描述 LLM 调用异常（{type(e).__name__}），已降级为原文")

    status = "degraded" if degraded else "succeeded"
    generation_service._set_status(
        db, gid, status, output_text=final_text,
        provider_id=row["id"] if row else None,
        result_payload_json=json.dumps({"mode": mode, "source_kind": source_kind,
                                        "degraded": degraded, "error_code": error_code},
                                       ensure_ascii=False))

    version = None
    has_item = bool(item_id and db.query("SELECT 1 FROM items WHERE id=?", (item_id,)))
    if has_item:
        try:
            version = asset_gallery.attach_generation_to_version(
                db, item_id=item_id, generation_id=gid, text=final_text)
        except Exception:
            version = None
            warnings.append("最终描述已生成，但写回版本快照失败（可见 version_id=null）")
    emit(db, "video", item_id or "video-finalize", "video_finalized",
         {"mode": mode, "degraded": degraded, "source_kind": source_kind,
          "generation_id": gid, "has_item": has_item, "error_code": error_code})
    return {"ok": not degraded, "text": final_text, "raw": raw, "mode": mode,
            "degraded": degraded, "generation_id": gid,
            "version_id": version["version_id"] if version else None,
            "version": version, "provider_id": row["id"] if row else None,
            "error_code": error_code, "warnings": warnings,
            "note": ("无条目时不写版本快照，最终描述已写入 generations" if not has_item
                     else "最终描述已关联回条目并写进版本快照")}
