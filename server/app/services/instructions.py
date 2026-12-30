"""InstructionRunner（I3 / WP10）：五种内置指令 + 自定义。

默认走本已配置 LLM（本地 Ollama qwen2.5:7b / llama3.1:8b 优先），
可显式 provider_id 覆盖为云 LLM；无可用 Provider 时结构化降级，不伪装成已加工。
"""
from __future__ import annotations

import time
import uuid

SYSTEM_ZH = "你是提示词编辑。只输出加工后的提示词正文，不要解释、不要加标题。"

BUILTIN = [
    ("polish", "润色", "在不改变事实的前提下润色措辞、去掉重复与口语化表达，使描述更准确流畅。"),
    ("condense", "精炼", "压缩长度但保留主体、动作、场景、风格与镜头信息；删除冗余修饰。"),
    ("expand", "拓展", "补充合理的细节层次（光线、材质、构图、氛围），不得编造新物体或新情节。"),
    ("enrich", "丰富", "增强风格与氛围表达、加入可解释的质感词，不改变原有事实。"),
    ("summarize", "摘要", "提炼为一到两句核心描述，保留主体与最关键动作。"),
]


def seed_instructions(db) -> int:
    now = time.time()
    n = 0
    for key, label, body in BUILTIN:
        cur = db.execute(
            "INSERT OR IGNORE INTO instructions(id,key,label,system_zh,system_en,builtin,"
            " created_at,updated_at) VALUES(?,?,?,?,?,1,?,?)",
            (f"instr-{key}", key, label, SYSTEM_ZH + body,
             "You are a prompt editor. Output only the edited prompt text.", now, now))
        n += cur.rowcount
    return n


def list_instructions(db) -> list[dict]:
    return [dict(r) for r in db.query("SELECT * FROM instructions ORDER BY builtin DESC, key")]


def _pick(db, provider_id: str | None):
    if provider_id:
        rows = db.query("SELECT * FROM providers WHERE id=? AND enabled=1", (provider_id,))
    else:
        rows = db.query(
            "SELECT * FROM providers WHERE kind='llm' AND enabled=1 "
            "ORDER BY CASE adapter WHEN 'ollama' THEN 0 WHEN 'llama_server' THEN 1 ELSE 2 END, "
            "created_at")
    return dict(rows[0]) if rows else None


def _text(result) -> str:
    if not result or not result.ok:
        return ""
    resp = (result.data or {}).get("response")
    if isinstance(resp, dict):
        try:
            return resp["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError):
            msg = resp.get("message")
            if isinstance(msg, dict):
                return str(msg.get("content") or "")
    return str((result.data or {}).get("text") or "")


def run_instruction(db, registry, text: str, instruction_key: str,
                    provider_id: str | None = None,
                    item_id: str | None = None) -> dict:
    rows = db.query("SELECT * FROM instructions WHERE key=?", (instruction_key,))
    instr = dict(rows[0]) if rows else None
    if instr is None:
        return {"ok": False, "error_code": "UNKNOWN_INSTRUCTION",
                "error_message": f"指令不存在：{instruction_key}"}
    row = _pick(db, provider_id)
    gid = uuid.uuid4().hex
    now = time.time()
    db.execute("INSERT INTO generations(id,item_id,kind,provider_id,status,created_at,updated_at) "
               "VALUES(?,?, 'instruction', ?, 'running', ?, ?)",
               (gid, item_id, row["id"] if row else "", now, now))
    if row is None:
        db.execute("UPDATE generations SET status='degraded', error_code='NO_LLM_PROVIDER', "
                   "updated_at=?, finished_at=? WHERE id=?", (now, now, gid))
        return {"ok": True, "degraded": True, "mode": "passthrough",
                "text": text, "generation_id": gid,
                "error_code": "NO_LLM_PROVIDER",
                "error_message": "无可用 LLM Provider；已原样返回，可在 Provider 页配置本地 Ollama"}
    adapter = registry.adapter(row["id"])
    key = registry.secret(row["id"])
    result = adapter.chat([
        {"role": "system", "content": instr["system_zh"] or ""},
        {"role": "user", "content": text},
    ], {"output_limit": 1024, "temperature": 0.4}, key) if adapter else None
    out = _text(result)
    ok = bool(out)
    if not ok:
        out = text      # 降级为原样返回，但明确标 degraded
    db.execute("INSERT INTO llm_runs(id,item_id,backend,model,mode,input_text,output_text,"
               " params_json,status,error,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
               (uuid.uuid4().hex, item_id, row["adapter"], row["model_id"],
                instruction_key, text, out, '{"temperature":0.4}',
                "succeeded" if ok else "degraded",
                None if ok else (result.error_code if result else "NO_ADAPTER"), now))
    db.execute("UPDATE generations SET status=?, provider_id=?, error_code=?, "
               "updated_at=?, finished_at=? WHERE id=?",
               ("succeeded" if ok else "degraded", row["id"],
                None if ok else "LLM_FAILED", now, now, gid))
    return {"ok": True, "degraded": not ok, "mode": instruction_key,
            "text": out, "generation_id": gid, "provider_id": row["id"],
            "error_code": None if ok else "LLM_FAILED"}
