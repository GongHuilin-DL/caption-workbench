"""两段式长视频归并（WP7）。

分段局部描述 → 文本 LLM 归并（可用 Ollama qwen2.5:7b / llama3.1:8b）。
无可用 LLM 时降级为拼接，并明确标 degraded，不伪装成模型归并；
归并结果写 generations 与 prompt_versions（决策 4：进版本快照）。
"""
from __future__ import annotations

import json
import time
import uuid

SYSTEM_PROMPT = (
    "你是视频提示词编辑。下面按时间顺序给出同一段视频各分段的局部描述。"
    "请归并成一段连贯的中文描述：按时间顺序写清主体动作过程、场景动态、"
    "镜头运动与光线风格；去掉重复信息，不要编造未出现的物体或情节。"
    "只输出归并后的描述，不要解释。"
)

FALLBACK_JOIN = "\n"


def segments_from_task(db, task_id: str) -> dict:
    """v27：从「分段局部描述」任务的实际推理结果组装归并输入。

    每条 item 的局部描述取当前版本快照（origin=inference，is_current=1），
    时间窗取 items.video_extract_json 的 segment_no/start_s/end_s。
    不臆造描述、不把未成功的段算进来。
    """
    t = db.query("SELECT * FROM tasks WHERE id=?", (task_id,))
    if not t:
        return {"ok": False, "error_code": "TASK_NOT_FOUND",
                "error_message": "任务不存在"}
    row = dict(t[0])
    try:
        meta = json.loads(row.get("video_extract_json") or "{}")
    except (json.JSONDecodeError, TypeError):
        meta = {}
    if not meta.get("segmented"):
        return {"ok": False, "error_code": "NOT_SEGMENTED_TASK",
                "error_message": "该任务不是分段任务；请用 segmented=true 创建，或用 /api/videos/merge 手动提交分段"}
    items = db.query("SELECT * FROM items WHERE task_id=? ORDER BY idx", (task_id,))
    out, missing = [], []
    for it in items:
        i = dict(it)
        try:
            vej = json.loads(i.get("video_extract_json") or "{}")
        except (json.JSONDecodeError, TypeError):
            vej = {}
        v = db.query("SELECT * FROM prompt_versions WHERE item_id=? AND is_current=1 "
                     "ORDER BY version_no DESC LIMIT 1", (i["id"],))
        text = ""
        if v:
            pv = dict(v[0])
            text = str(pv.get("text_zh") or pv.get("text_en") or pv.get("raw") or "").strip()
        if not text:
            missing.append(i["id"])
            text = ""
        out.append({"segment_no": int(vej.get("segment_no") or i["idx"] or 0),
                    "start_s": float(vej.get("start_s") or 0),
                    "end_s": float(vej.get("end_s") or 0),
                    "frame_count": len(vej.get("frames") or []),
                    "local_text": text, "item_id": i["id"],
                    "item_status": i["status"]})
    return {"ok": True, "task_id": task_id, "segmented": True,
            "merge_provider_id": meta.get("merge_provider_id"),
            "primary_item_id": meta.get("primary_item_id") or out[0]["item_id"] if out else None,
            "segments": out, "segment_count": len(out), "missing_text": missing,
            "note": "局部描述来自各条目当前版本快照；缺文本的段已标出，归并时会跳过"}


def _pick_llm(db, provider_id: str | None):
    if provider_id:
        rows = db.query("SELECT * FROM providers WHERE id=? AND enabled=1", (provider_id,))
    else:
        rows = db.query(
            "SELECT * FROM providers WHERE kind='llm' AND enabled=1 "
            "AND adapter IN ('ollama','llama_server','openai_compat') ORDER BY created_at")
    return dict(rows[0]) if rows else None


def _extract_text(result) -> str:
    if not result or not result.ok:
        return ""
    data = result.data or {}
    if data.get("text"):
        return str(data["text"])
    resp = data.get("response")
    if isinstance(resp, dict):
        try:
            return resp["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError):
            msg = resp.get("message")
            if isinstance(msg, dict):
                return str(msg.get("content") or "")
    return ""


def merge_segments(db, registry, item_id: str, segments: list[dict],
                   provider_id: str | None = None,
                   target_lang: str = "zh-CN") -> dict:
    """segments: [{segment_no, start_s, end_s, local_text, frame_count}]。"""
    gid = uuid.uuid4().hex
    now = time.time()
    # v35：无条目时写 NULL 而非空串（空串会污染 generations.item_id 的关联查询）
    db.execute("INSERT INTO generations(id,item_id,kind,provider_id,status,created_at,updated_at) "
               "VALUES(?,?, 'video_merge', ?, 'running', ?, ?)",
               (gid, item_id or None, provider_id or "", now, now))

    parts = []
    for s in segments:
        text = str(s.get("local_text") or "").strip()
        if text:
            parts.append(f"[{s.get('segment_no', 0)} "
                         f"{float(s.get('start_s') or 0):.1f}s-"
                         f"{float(s.get('end_s') or 0):.1f}s] {text}")
    joined = "\n".join(parts)
    if not joined:
        db.execute("UPDATE generations SET status='failed', error_code='EMPTY_SEGMENTS', "
                   "updated_at=?, finished_at=? WHERE id=?", (time.time(), time.time(), gid))
        return {"ok": False, "generation_id": gid, "error_code": "EMPTY_SEGMENTS",
                "mode": "none", "degraded": True}

    row = _pick_llm(db, provider_id)
    mode, degraded, text, error_code = "llm_merge", False, "", None
    if row is None:
        mode, degraded, text = "concat_fallback", True, joined
        error_code = "NO_LLM_PROVIDER"
    else:
        adapter = registry.adapter(row["id"])
        key = registry.secret(row["id"])
        result = adapter.chat([
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": joined},
        ], {"output_limit": 1024, "temperature": 0.3}, key) if adapter else None
        text = _extract_text(result)
        if not text:
            mode, degraded, text = "concat_fallback", True, joined
            error_code = (result.error_code if result else "NO_ADAPTER")

    # v31：API 分段反推可能没有条目（item_id 为空），此时只回归并文本，
    # 不强写带 FK 的分段表与版本快照；有条目时行为与 v27 完全一致。
    has_item = bool(item_id and db.query("SELECT 1 FROM items WHERE id=?", (item_id,)))
    if has_item:
        for s in segments:
            db.execute(
                "INSERT INTO video_segments(id,item_id,segment_no,start_s,end_s,frame_count,"
                " local_text,merged_text,status,created_at,updated_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (uuid.uuid4().hex, item_id, int(s.get("segment_no") or 0),
                 float(s.get("start_s") or 0), float(s.get("end_s") or 0),
                 int(s.get("frame_count") or 0), str(s.get("local_text") or ""),
                 text, "succeeded" if not degraded else "degraded", now, now))

    # 归并结果进版本快照（决策 4）
    version_id = None
    try:
        if not has_item:
            raise ValueError("no item to attach version snapshot")
        rows = db.query("SELECT COALESCE(MAX(version_no),0)+1 AS n FROM prompt_versions "
                        "WHERE item_id=?", (item_id,))
        version_no = int(rows[0]["n"]) if rows else 1
        version_id = uuid.uuid4().hex
        db.execute("UPDATE prompt_versions SET is_current=0 WHERE item_id=?", (item_id,))
        db.execute(
            "INSERT INTO prompt_versions(id,item_id,version_no,origin,model_id,params_json,"
            " text_zh,raw,is_current,created_at) VALUES(?,?,?,?,?,?,?,?,1,?)",
            (version_id, item_id, version_no, "video_merge",
             row["id"] if row else None,
             json.dumps({"mode": mode, "provider_id": row["id"] if row else None,
                         "segment_count": len(segments), "target_lang": target_lang},
                        ensure_ascii=False),
             text, joined, now))
        db.execute("UPDATE items SET current_version_id=?, updated_at=? WHERE id=?",
                   (version_id, now, item_id))
    except Exception:
        version_id = None       # 归并成功但快照失败：不吞，调用方可见 None

    db.execute(
        "UPDATE generations SET status=?, provider_id=?, error_code=?, "
        "updated_at=?, finished_at=? WHERE id=?",
        ("succeeded" if not degraded else "degraded", row["id"] if row else None,
         error_code, time.time(), time.time(), gid))
    return {"ok": True, "generation_id": gid, "version_id": version_id,
            "mode": mode, "degraded": degraded, "provider_id": row["id"] if row else None,
            "error_code": error_code, "text": text, "segments": len(segments)}
