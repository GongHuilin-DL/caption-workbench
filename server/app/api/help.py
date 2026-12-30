"""双语使用指南 API（I4 / WP17）。"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException

from app.core.container import container
from app.services import help_content

router = APIRouter(tags=["help"])


@router.get("/api/help")
def get_help(lang: str = "zh") -> dict:
    return help_content.payload(lang)


@router.get("/api/help/sections")
def sections() -> dict:
    return {"sections": [{"id": i, "title_zh": z, "title_en": e}
                         for i, z, e in help_content.SECTIONS],
            "count": len(help_content.SECTIONS)}


@router.get("/api/help/fields")
def field_help() -> dict:
    return {"fields": help_content.field_help_map()}


@router.get("/api/help/{key:path}")
def entry(key: str, lang: str = "zh") -> dict:
    for e in help_content.all_entries():
        if e["key"] == key:
            return {"key": key, "text": e[lang if lang in ("zh", "en") else "zh"],
                    "zh": e["zh"], "en": e["en"], "context": e["context"],
                    "section": e["section"],
                    "linked_param_fields": [r["canonical_key"] for r in
                                            container.db.query(
                                                "SELECT canonical_key FROM param_fields "
                                                "WHERE help_key=?", (key,))]}
    raise HTTPException(404, "help key not found")
