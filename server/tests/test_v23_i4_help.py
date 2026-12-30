"""v23 / I4（WP17）双语 HelpRegistry 契约锁。"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.core.container import container
from app.main import create_app
from app.services import help_content

EXPECTED_SECTIONS = ["quickstart", "models", "params", "recipes", "providers",
                     "vram", "faq", "glossary", "style_handbook", "mirrors"]


def test_eight_plus_two_sections():
    assert [s[0] for s in help_content.SECTIONS] == EXPECTED_SECTIONS
    assert len(help_content.SECTIONS) == 10
    assert "目标风格手册" in [s[1] for s in help_content.SECTIONS]
    assert "镜像与下载" in [s[1] for s in help_content.SECTIONS]


def test_every_help_key_has_both_languages():
    entries = help_content.all_entries()
    assert len(entries) >= 55
    keys = [e["key"] for e in entries]
    assert len(keys) == len(set(keys)), "help key 必须唯一"
    for e in entries:
        assert e["zh"].strip() and e["en"].strip(), f"{e['key']} 双语不齐"
        assert e["section"] in EXPECTED_SECTIONS
        assert e["context"], f"{e['key']} 缺 context"
    by_section = {s: sum(1 for e in entries if e["section"] == s)
                  for s in EXPECTED_SECTIONS}
    assert all(n >= 3 for n in by_section.values()), by_section


def test_field_help_keys_link_to_param_fields_schema():
    m = help_content.field_help_map()
    assert {"field.max_pixels", "field.max_new_tokens", "field.keep_alive",
            "field.negative"} <= set(m)
    assert m["field.max_pixels"]["canonical_key"] == "max_pixels / min_pixels"
    # 「实话原则」事实点必须出现在文案里
    zh = " ".join(e["zh"] for e in help_content.all_entries())
    en = " ".join(e["en"] for e in help_content.all_entries())
    for fact in ("总像素", "1300 token", "15s", "24h", "8 帧"):
        assert fact in zh, fact
    for fact in ("total pixels", "1300 tokens", "24h"):
        assert fact in en, fact


def test_seed_is_idempotent():
    container.init()
    assert help_content.seed_help(container.db) == 0     # 启动已播种
    rows = container.db.query("SELECT key,zh,en,context,section FROM help_registry")
    assert len(rows) == len(help_content.all_entries())
    assert all(r["zh"] and r["en"] and r["section"] and r["context"] for r in rows)


@pytest.mark.parametrize("lang", ["zh", "en", "fr"])
def test_api_help_language_switch_does_not_lose_entries(lang):
    with TestClient(create_app()) as c:
        r = c.get(f"/api/help?lang={lang}").json()
        expected = "en" if lang == "en" else "zh"
        assert r["language"] == expected
        assert r["count"] == len(help_content.all_entries())
        assert all(e["text"] for e in r["entries"])
        assert len(r["sections"]) == 10


def test_api_sections_fields_and_entry_deeplink():
    with TestClient(create_app()) as c:
        assert c.get("/api/help/sections").json()["count"] == 10
        fields = c.get("/api/help/fields").json()["fields"]
        assert "field.max_pixels" in fields
        r = c.get("/api/help/params.max_pixels").json()
        assert "总像素" in r["zh"] and "total pixels" in r["en"]
        assert r["section"] == "params"
        assert c.get("/api/help/no-such-key").status_code == 404
