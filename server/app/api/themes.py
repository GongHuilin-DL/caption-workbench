"""自定义主题 CRUD（用户新增需求 1）。

内置 50 套由前端 themes.ts 提供；这里只管用户自定义主题，落 themes 表。
校验严格：仅允许 8 个已知 CSS 变量、值必须是颜色字面量，防 CSS 注入。
"""
from __future__ import annotations

import json
import re
import time
import uuid

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.core.container import container

router = APIRouter(tags=["themes"])

VARS = ("--cw-bg", "--cw-surface", "--cw-text", "--cw-text-muted",
        "--cw-primary", "--cw-border", "--cw-danger", "--cw-warning")
COLOR_RE = re.compile(r"^(#[0-9a-fA-F]{3,8}|(?:rgb|rgba|hsl|hsla)\(\s*[\d.%\s,]+\))$")


class ThemeBody(BaseModel):
    name: str
    isDark: bool = True
    vars: dict[str, str]
    id: str | None = None


def _validate(body: ThemeBody) -> None:
    if not body.name.strip() or len(body.name.strip()) > 40:
        raise HTTPException(400, "主题名称需为 1–40 字符")
    if set(body.vars.keys()) != set(VARS):
        raise HTTPException(400, f"必须恰好提供这些变量：{sorted(VARS)}")
    for k, v in body.vars.items():
        if not isinstance(v, str) or not COLOR_RE.fullmatch(v.strip()):
            raise HTTPException(400, f"{k} 不是合法颜色字面量：{v}")


def _row(r) -> dict:
    return {"id": r["id"], "name": r["name"], "isDark": bool(r["is_dark"]),
            "vars": json.loads(r["css_json"]), "builtin": False,
            "group": "自定义", "updated_at": r["updated_at"]}


@router.get("/api/themes")
def list_themes() -> dict:
    rows = container.db.query(
        "SELECT * FROM themes WHERE builtin=0 ORDER BY updated_at DESC")
    # 24 色系 × 暗/亮 48 + 2 默认 + 2 特色（OLED / 纸墨）= 52 套内置
    return {"items": [_row(r) for r in rows], "builtin_count": 52}


@router.post("/api/themes")
def create_theme(body: ThemeBody) -> dict:
    _validate(body)
    tid = body.id or ("custom-" + uuid.uuid4().hex[:10])
    if not tid.startswith("custom-"):
        raise HTTPException(400, "自定义主题 id 必须以 custom- 开头")
    if container.db.query("SELECT 1 FROM themes WHERE id=?", (tid,)):
        raise HTTPException(409, "主题 id 已存在")
    now = time.time()
    container.db.execute(
        "INSERT INTO themes(id,name,css_json,builtin,is_dark,updated_at) VALUES(?,?,?,0,?,?)",
        (tid, body.name.strip(), json.dumps(body.vars, ensure_ascii=False),
         1 if body.isDark else 0, now))
    return _row(container.db.query("SELECT * FROM themes WHERE id=?", (tid,))[0])


@router.put("/api/themes/{theme_id}")
def update_theme(theme_id: str, body: ThemeBody) -> dict:
    _validate(body)
    rows = container.db.query("SELECT * FROM themes WHERE id=? AND builtin=0", (theme_id,))
    if not rows:
        raise HTTPException(404, "自定义主题不存在")
    container.db.execute(
        "UPDATE themes SET name=?, css_json=?, is_dark=?, updated_at=? WHERE id=?",
        (body.name.strip(), json.dumps(body.vars, ensure_ascii=False),
         1 if body.isDark else 0, time.time(), theme_id))
    return _row(container.db.query("SELECT * FROM themes WHERE id=?", (theme_id,))[0])


@router.delete("/api/themes/{theme_id}")
def delete_theme(theme_id: str) -> dict:
    cur = container.db.execute("DELETE FROM themes WHERE id=? AND builtin=0", (theme_id,))
    if cur.rowcount == 0:
        raise HTTPException(404, "自定义主题不存在")
    return {"deleted": theme_id}


@router.post("/api/themes/import")
def import_themes(body: dict) -> dict:
    items = body.get("items") or []
    created, skipped = [], []
    for it in items:
        try:
            b = ThemeBody(**{k: it.get(k) for k in ("name", "isDark", "vars", "id")
                             if it.get(k) is not None})
            _validate(b)
            tid = b.id or ("custom-" + uuid.uuid4().hex[:10])
            if container.db.query("SELECT 1 FROM themes WHERE id=?", (tid,)):
                skipped.append(tid)
                continue
            now = time.time()
            container.db.execute(
                "INSERT INTO themes(id,name,css_json,builtin,is_dark,updated_at) "
                "VALUES(?,?,?,0,?,?)",
                (tid, b.name.strip(), json.dumps(b.vars, ensure_ascii=False),
                 1 if b.isDark else 0, now))
            created.append(tid)
        except HTTPException as e:
            skipped.append(str(e.detail))
        except Exception:
            skipped.append("invalid-item")
    return {"created": created, "skipped": skipped}
