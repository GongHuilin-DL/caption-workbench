"""模板体系 / 指令 API（I3 · WP8–WP10、WP19）。"""
from __future__ import annotations

import json
import time
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.core.container import container
from app.services import instructions
from app.services.template_catalog import (
    FAMILY_RULES,
    GRAMMAR_FAMILIES,
    RENDER_MODES,
    VALIDATOR_RULES,
    WORDBOOKS,
)
from app.services.template_engine import StyleValidator, TemplateEngine, normalize

router = APIRouter(tags=["templates"])

JSON_COLS = ("input_fields_json", "truncation_json", "validator_json", "wordbook_json")


_ARRAY_COLS = ("input_fields_json", "validator_json")


def _row(r) -> dict:
    d = dict(r)
    for c in JSON_COLS:
        default: Any = [] if c in _ARRAY_COLS else {}
        try:
            d[c] = json.loads(d.get(c) or "null") if d.get(c) else default
        except (json.JSONDecodeError, TypeError):
            d[c] = default
    return d


def _get(template_id: str) -> dict:
    rows = container.db.query("SELECT * FROM templates WHERE id=?", (template_id,))
    if not rows:
        raise HTTPException(404, "template not found")
    return _row(rows[0])


def _snapshot(d: dict) -> str:
    return json.dumps({k: v for k, v in d.items()
                       if k not in ("created_at", "updated_at")}, ensure_ascii=False,
                      sort_keys=True)


def _versions(template_id: str) -> list[dict]:
    return [{"id": r["id"], "version": r["version"], "created_at": r["created_at"],
             "snapshot": json.loads(r["snapshot_json"])}
            for r in container.db.query(
                "SELECT * FROM template_versions WHERE template_id=? ORDER BY version",
                (template_id,))]


def _write_version(template_id: str, version: int, snap: dict) -> None:
    container.db.execute(
        "INSERT OR REPLACE INTO template_versions(id,template_id,version,snapshot_json,created_at) "
        "VALUES(?,?,?,?,?)",
        (f"tv-{template_id}-{version}", template_id, version,
         json.dumps(snap, ensure_ascii=False), time.time()))


def _llm_call(prompt: str, kind: str) -> str | None:
    reg = container.provider_registry
    rows = container.db.query(
        "SELECT * FROM providers WHERE kind='llm' AND enabled=1 "
        "ORDER BY CASE adapter WHEN 'ollama' THEN 0 WHEN 'llama_server' THEN 1 ELSE 2 END, "
        "created_at")
    if not rows:
        return None
    row = dict(rows[0])
    adapter = reg.adapter(row["id"])
    if adapter is None:
        return None
    result = adapter.chat([{"role": "user", "content": prompt}],
                          {"output_limit": 1536, "temperature": 0.2},
                          reg.secret(row["id"]))
    if not result or not result.ok:
        return None
    resp = (result.data or {}).get("response")
    if isinstance(resp, dict):
        try:
            return resp["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError):
            msg = resp.get("message")
            if isinstance(msg, dict):
                return str(msg.get("content") or "")
    return str((result.data or {}).get("text") or "")


class PatchBody(BaseModel):
    patch: dict[str, Any]
    expected_version: int | None = None


class RollbackBody(BaseModel):
    version: int


class CreateTemplateBody(BaseModel):
    id: str
    name: str
    grammar_family: str
    task_type: str = "t2i"
    patch: dict[str, Any] = {}


class RenderBody(BaseModel):
    template_id: str
    raw: str
    fields: dict[str, Any] | None = None
    mode: str = "strict_template"
    user_edits: str | None = None


class ValidateBody(BaseModel):
    template_id: str
    text: str
    fields: dict[str, Any] | None = None
    mode: str = "strict_template"


class InstructionRunBody(BaseModel):
    text: str
    instruction_key: str
    provider_id: str | None = None
    item_id: str | None = None


@router.get("/api/templates/families")
def families() -> dict:
    return {"families": FAMILY_RULES, "ids": list(GRAMMAR_FAMILIES),
            "render_modes": list(RENDER_MODES), "validator_rules": VALIDATOR_RULES}


@router.get("/api/templates/wordbooks")
def wordbooks() -> dict:
    return {"wordbooks": WORDBOOKS, "source": "官方指南口径抽取（docs/target-style-models.md §2.2）"}


@router.get("/api/templates/rules")
def rules() -> dict:
    return {"rules": VALIDATOR_RULES, "count": len(VALIDATOR_RULES)}


@router.get("/api/instructions")
def list_instr() -> dict:
    return {"items": instructions.list_instructions(container.db)}


@router.post("/api/instructions/run")
def run_instr(body: InstructionRunBody) -> dict:
    return instructions.run_instruction(container.db, container.provider_registry,
                                        body.text, body.instruction_key,
                                        body.provider_id, body.item_id)


@router.post("/api/templates/render")
def render(body: RenderBody) -> dict:
    t = _get(body.template_id)
    engine = TemplateEngine(llm_call=_llm_call)
    return engine.render(t, body.raw, body.fields, body.mode, body.user_edits)


@router.post("/api/templates/validate")
def validate(body: ValidateBody) -> dict:
    t = _get(body.template_id)
    n = normalize(body.text, body.fields)
    return StyleValidator.validate(body.text, t, n, body.mode)


@router.get("/api/templates")
def list_templates(grammar_family: str | None = None, task_type: str | None = None,
                   source_kind: str | None = None, verified: str | None = None) -> dict:
    rows = container.db.query("SELECT * FROM templates ORDER BY id")
    items = [_row(r) for r in rows]
    for key, val in (("grammar_family", grammar_family), ("task_type", task_type),
                     ("source_kind", source_kind), ("verified", verified)):
        if val:
            items = [x for x in items if x[key] == val]
    return {"items": items, "total": len(items), "families": list(GRAMMAR_FAMILIES)}


@router.post("/api/templates")
def create_template(body: CreateTemplateBody) -> dict:
    if body.grammar_family not in GRAMMAR_FAMILIES:
        raise HTTPException(400, f"grammar_family 必须是 {GRAMMAR_FAMILIES}")
    if container.db.query("SELECT 1 FROM templates WHERE id=?", (body.id,)):
        raise HTTPException(409, "模板 id 已存在")
    t = {"id": body.id, "name": body.name, "grammar_family": body.grammar_family,
         "task_type": body.task_type, "source_kind":
         "video" if body.task_type in ("t2v", "i2v") else "image",
         "language": FAMILY_RULES[body.grammar_family]["language"],
         "input_fields_json": [], "render_syntax": "", "example": "",
         "negative": None, "negative_mode": FAMILY_RULES[body.grammar_family]["negative_mode"],
         "weight_syntax": FAMILY_RULES[body.grammar_family]["weight_syntax"],
         "truncation_json": {}, "render_mode": "strict_template",
         "llm_instruction_id": None, "validator_json": [r["id"] for r in VALIDATOR_RULES],
         "wordbook_json": {}, "prompt_extend_policy": "none", "support_audio": 0,
         "reference_syntax": None, "verified": "community", "base_template_id": None,
         "version": 1}
    t.update({k: v for k, v in body.patch.items() if k in t})
    now = time.time()
    container.db.execute(
        "INSERT INTO templates(id,name,grammar_family,task_type,source_kind,language,"
        " input_fields_json,render_syntax,example,negative,negative_mode,weight_syntax,"
        " truncation_json,render_mode,llm_instruction_id,validator_json,wordbook_json,"
        " prompt_extend_policy,support_audio,reference_syntax,verified,base_template_id,"
        " version,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (t["id"], t["name"], t["grammar_family"], t["task_type"], t["source_kind"],
         t["language"], json.dumps(t["input_fields_json"]), t["render_syntax"],
         t["example"], t["negative"], t["negative_mode"], t["weight_syntax"],
         json.dumps(t["truncation_json"]), t["render_mode"], t["llm_instruction_id"],
         json.dumps(t["validator_json"]), json.dumps(t["wordbook_json"]),
         t["prompt_extend_policy"], t["support_audio"], t["reference_syntax"],
         t["verified"], t["base_template_id"], 1, now, now))
    _write_version(t["id"], 1, t)
    return _get(t["id"])


@router.get("/api/templates/{template_id}")
def get_template(template_id: str) -> dict:
    t = _get(template_id)
    t["versions"] = _versions(template_id)
    return t


@router.get("/api/templates/{template_id}/diff")
def diff(template_id: str, frm: int = 1, to: int = 2) -> dict:
    vs = {v["version"]: v["snapshot"] for v in _versions(template_id)}
    if frm not in vs or to not in vs:
        raise HTTPException(404, "版本不存在")
    a, b = vs[frm], vs[to]
    changes = []
    keys = [
        "grammar_family", "task_type", "source_kind", "language", "render_syntax",
        "negative_mode", "weight_syntax", "truncation_json", "render_mode",
        "llm_fields", "llm_mode", "validator_json", "wordbook_json",
        "prompt_extend_policy", "support_audio", "reference_syntax", "verified",
        "example", "negative",
    ]
    for k in keys:
        if a.get(k) != b.get(k):
            changes.append({"field": k, "from": a.get(k), "to": b.get(k)})
    return {"template_id": template_id, "from": frm, "to": to, "changes": changes}


@router.put("/api/templates/{template_id}")
def update_template(template_id: str, body: PatchBody) -> dict:
    t = _get(template_id)
    if body.expected_version is not None and body.expected_version != t["version"]:
        raise HTTPException(409, f"乐观锁冲突：当前 version={t['version']}，"
                            f"提交的是 {body.expected_version}")
    allowed = {"name", "grammar_family", "task_type", "source_kind", "language",
               "input_fields_json", "render_syntax", "example", "negative",
               "negative_mode", "weight_syntax", "truncation_json", "render_mode",
               "llm_instruction_id", "validator_json", "wordbook_json",
               "prompt_extend_policy", "support_audio", "reference_syntax", "verified"}
    patch = {k: v for k, v in body.patch.items() if k in allowed}
    if patch.get("grammar_family") and patch["grammar_family"] not in GRAMMAR_FAMILIES:
        raise HTTPException(400, "grammar_family 不合法")
    sets, vals = [], []
    for k, v in patch.items():
        sets.append(f"{k}=?")
        vals.append(json.dumps(v, ensure_ascii=False) if k.endswith("_json") else v)
    new_ver = t["version"] + 1
    sets += ["version=?", "updated_at=?"]
    vals += [new_ver, time.time(), template_id]
    container.db.execute(f"UPDATE templates SET {', '.join(sets)} WHERE id=?", tuple(vals))
    fresh = _get(template_id)
    _write_version(template_id, new_ver, fresh)
    return fresh


@router.post("/api/templates/{template_id}/rollback")
def rollback(template_id: str, body: RollbackBody) -> dict:
    t = _get(template_id)
    vs = {v["version"]: v["snapshot"] for v in _versions(template_id)}
    if body.version not in vs:
        raise HTTPException(404, "目标版本不存在")
    snap = vs[body.version]
    patch = {k: v for k, v in snap.items() if k in t and k not in
             ("id", "version", "created_at", "updated_at")}
    return update_template(template_id,
                           PatchBody(patch=patch, expected_version=t["version"]))
