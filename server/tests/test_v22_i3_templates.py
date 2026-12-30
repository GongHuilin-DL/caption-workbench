"""v22 / I3（M3 · WP8–WP10、WP19）模板体系契约锁。"""
from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from app.core.container import container
from app.main import create_app
from app.services.template_catalog import (
    CATALOG,
    FAMILY_RULES,
    GRAMMAR_FAMILIES,
    VALIDATOR_RULES,
    WORDBOOKS,
)
from app.services.template_engine import StyleValidator, TemplateEngine, normalize

# ---------- WP19 目录事实 ----------

def test_catalog_has_29_templates_and_6_families():
    assert len(CATALOG) == 29
    assert len({t["id"] for t in CATALOG}) == 29
    assert set(GRAMMAR_FAMILIES) == set(FAMILY_RULES)
    assert {t["grammar_family"] for t in CATALOG} <= set(GRAMMAR_FAMILIES)
    images = [t for t in CATALOG if t["source_kind"] == "image"]
    videos = [t for t in CATALOG if t["source_kind"] == "video"]
    assert len(images) + len(videos) == 29
    assert all(t["task_type"] in ("t2i", "i2i") for t in images)
    assert all(t["task_type"] in ("t2v", "i2v") for t in videos)
    assert len(VALIDATOR_RULES) == 15
    assert [r["id"] for r in VALIDATOR_RULES] == [f"R{i:02d}" for i in range(1, 16)]
    assert len(WORDBOOKS["hailuo_director_commands"]) == 15
    assert "@Image1" in WORDBOOKS["seedance_references"]


def test_catalog_facts_and_verified_states():
    by = {t["id"]: t for t in CATALOG}
    assert by["sd15_tag"]["truncation"]["tokens"] == 77
    assert by["qwen_image_struct"]["truncation"]["tokens"] == 1300
    assert by["flux1_nl"]["negative_mode"] == "unsupported"
    assert by["midjourney_param"]["weight_syntax"] == "mj_colons"
    assert by["wan_i2v"]["truncation"]["words"] == 100
    assert by["seedance_ref"]["reference_syntax"] == "@Image1/@Video1/@Audio1"
    assert by["seedance_ref"]["support_audio"] == 1
    assert by["hailuo_director"]["wordbook"]["hailuo_director_commands"]
    assert by["qwen_image_struct"]["prompt_extend_policy"] == "default_true"
    unverified = [t["id"] for t in CATALOG if t["verified"] == "unverified"]
    assert "nl_plain_generic" in unverified and "video_nl_generic" in unverified
    assert "hailuo_director" in by


# ---------- WP8 四层与三模式 ----------

def test_four_layers_and_strict_render():
    t = {x["id"]: x for x in CATALOG}["sd15_tag"]
    r = TemplateEngine().render(t, "1girl, smile, outdoors", mode="strict_template")
    assert r["raw"] == "1girl, smile, outdoors"
    assert "subject" in r["normalized"] and r["normalized"]["subject"]
    assert r["rendered"] and r["user_edits"] == r["rendered"]
    assert r["template_id"] == "sd15_tag" and r["grammar_family"] == "tag_sd"
    assert r["degraded"] is False and r["validator"]["passed"] is True


def test_four_way_render_from_same_raw():
    by = {x["id"]: x for x in CATALOG}
    fields = {"subject": "一位穿红裙的女孩", "scene": "雨夜的街角", "style": "电影感",
              "camera_shot": "中景", "lighting": "霓虹侧光",
              "text_to_render": "OPEN", "quality_tags": ["masterpiece", "best quality"]}
    sd = TemplateEngine().render(by["sd15_tag"], "", fields)["rendered"]
    flux = TemplateEngine().render(by["flux1_nl"], "", fields)["rendered"]
    qwen = TemplateEngine().render(by["qwen_image_struct"], "", fields)["rendered"]
    mj = TemplateEngine().render(by["midjourney_param"], "", fields)["rendered"]
    assert "masterpiece" in sd and "," in sd
    assert "masterpiece" not in flux and "OPEN" in flux
    assert "主体：" in qwen and "画面文字：" in qwen and '"OPEN"' in qwen
    assert "--ar" in mj


def test_cross_family_bracket_cleanup_and_i2v_drop():
    by = {x["id"]: x for x in CATALOG}
    fields = {"subject": "a fox", "subject_details": "red fur", "scene": "forest",
              "lora_triggers": ["(detail:1.2)"], "motion_subject": "慢慢转身",
              "camera_motion": "推近"}
    flux = TemplateEngine().render(by["flux1_nl"], "", fields)
    assert "(detail:1.2)" not in flux["rendered"]
    i2v = TemplateEngine().render(by["wan_i2v"], "", fields)
    assert "red fur" not in i2v["rendered"] and "forest" not in i2v["rendered"]
    assert "慢慢转身" in i2v["rendered"] and "推近" in i2v["rendered"]


def test_llm_fields_mode_and_degradation():
    by = {x["id"]: x for x in CATALOG}
    payload = json.dumps({"subject": "a cat", "scene": "sofa", "style": "watercolor"})
    r = TemplateEngine(llm_call=lambda prompt, kind: payload).render(
        by["flux1_nl"], "a cat on a sofa", mode="llm_fields")
    assert r["mode"] == "llm_fields" and "a cat" in r["rendered"]
    assert r["normalized"]["scene"] == "sofa" and r["degraded"] is False
    bad = TemplateEngine(llm_call=lambda p, k: "not-json").render(
        by["flux1_nl"], "a cat on a sofa", mode="llm_fields")
    assert bad["degraded"] is True and bad["mode"] == "strict_template"
    assert any("降级" in w for w in bad["warnings"])


def test_llm_rewrite_mode_with_stub():
    by = {x["id"]: x for x in CATALOG}
    r = TemplateEngine(llm_call=lambda p, k: "A cat rests on a sofa, watercolor style")\
        .render(by["flux1_nl"], "a cat", mode="llm_rewrite")
    assert r["mode"] == "llm_rewrite" and r["user_edits"].startswith("A cat")
    assert r["validator"]["rule_count"] == 15


def test_user_edits_layer_is_independent():
    by = {x["id"]: x for x in CATALOG}
    r = TemplateEngine().render(by["sd15_tag"], "a fox", user_edits="用户手改后的提示词")
    assert r["rendered"] != r["user_edits"] and r["user_edits"] == "用户手改后的提示词"
    assert r["normalized"]["raw"] == "a fox"


# ---------- WP19 StyleValidator 15 条 ----------

@pytest.mark.parametrize("rid,template_id,text,fields", [
    ("R01", "flux1_nl", "(word:1.2) BREAK", {}),
    ("R02", "flux1_nl", "a fox --ar 16:9", {}),
    ("R03", "flux1_nl", "a fox", {"negative": "blur"}),
    ("R04", "wan_i2v", " ".join(["word"] * 101), {}),
    ("R05", "sd15_tag", "一只猫", {"subject": "一只猫"}),
    ("R06", "wan_t2v", "a,b,c,d,e,f", {}),
    ("R07", "wan_t2v", "他说:\"你好\"", {}),
    ("R08", "wan_t2v", "环绕 90° 推近", {}),
    ("R09", "flux1_nl", "photorealistic cartoon", {}),
    ("R11", "wan_t2v", "a cat", {}),
    ("R12", "wan_i2v", "慢慢转身", {"subject_details": "red fur", "motion_subject": "转身"}),
    ("R13", "wan_t2v", "@Image1 推近", {"references": [f"@Image{i}" for i in range(1, 14)]}),
    ("R14", "flux1_nl", "a sign", {"text_to_render": "OPEN"}),
    ("R15", "qwen_image_struct", "一只猫", {}),
])
def test_validator_rule_fires(rid, template_id, text, fields):
    by = {x["id"]: x for x in CATALOG}
    t = by[template_id]
    n = normalize(text, fields)
    mode = "llm_rewrite" if rid == "R15" else "strict_template"
    v = StyleValidator.validate(text, t, n, mode)
    assert rid in [f["rule_id"] for f in v["findings"]], (rid, v)


def test_validator_errors_vs_warnings():
    by = {x["id"]: x for x in CATALOG}
    v = StyleValidator.validate("(word:1.2) --ar 16:9", by["flux1_nl"], {}, "strict_template")
    assert v["passed"] is False
    assert all(f["severity"] == "error" for f in v["findings"]
               if f["rule_id"] in ("R01", "R02"))
    assert v["errors"]


# ---------- WP9 版本 / diff / 乐观锁 / 回滚 ----------

def test_template_api_catalog_and_filters():
    with TestClient(create_app()) as c:
        r = c.get("/api/templates").json()
        assert r["total"] == 29
        assert len(c.get("/api/templates?grammar_family=tag_sd").json()["items"]) >= 3
        assert c.get("/api/templates/rules").json()["count"] == 15
        assert c.get("/api/templates/families").json()["ids"] == list(GRAMMAR_FAMILIES)
        assert "hailuo_director_commands" in c.get("/api/templates/wordbooks").json()["wordbooks"]
        one = c.get("/api/templates/sd15_tag").json()
        assert one["versions"][0]["version"] == 1


def test_template_api_diff_rollback_and_optimistic_lock():
    with TestClient(create_app()) as c:
        # 乐观锁冲突
        r = c.put("/api/templates/sd15_tag",
                  json={"patch": {"example": "x"}, "expected_version": 99})
        assert r.status_code == 409 and "乐观锁" in r.json()["detail"]
        r = c.put("/api/templates/sd15_tag",
                  json={"patch": {"example": "改写示例", "negative_mode": "optional"},
                        "expected_version": 1})
        assert r.status_code == 200 and r.json()["version"] == 2
        d = c.get("/api/templates/sd15_tag/diff?frm=1&to=2").json()
        assert any(x["field"] == "example" and x["to"] == "改写示例" for x in d["changes"])
        assert any(x["field"] == "negative_mode" for x in d["changes"])
        rb = c.post("/api/templates/sd15_tag/rollback", json={"version": 1}).json()
        assert rb["version"] == 3 and rb["example"] != "改写示例"
        assert len(c.get("/api/templates/sd15_tag").json()["versions"]) == 3
        assert c.get("/api/templates/sd15_tag/diff?frm=1&to=99").status_code == 404


def test_template_api_create_and_render():
    with TestClient(create_app()) as c:
        r = c.post("/api/templates", json={"id": "custom-tpl", "name": "我的模板",
                                           "grammar_family": "nl_plain", "task_type": "t2i"})
        assert r.status_code == 200 and r.json()["version"] == 1
        assert c.post("/api/templates", json={"id": "custom-tpl", "name": "重复",
                                              "grammar_family": "nl_plain"}).status_code == 409
        out = c.post("/api/templates/render", json={
            "template_id": "custom-tpl", "raw": "a fox, forest, cinematic",
            "mode": "strict_template"})
        assert out.status_code == 200
        body = out.json()
        assert body["raw"].startswith("a fox") and body["rendered"]
        assert body["validator"]["rule_count"] == 15


def test_render_and_validate_api():
    with TestClient(create_app()) as c:
        v = c.post("/api/templates/validate", json={
            "template_id": "flux1_nl", "text": "(word:1.2) --ar 16:9"}).json()
        assert v["passed"] is False
        r = c.post("/api/templates/render", json={
            "template_id": "qwen_image_struct", "raw": "一只猫",
            "fields": {"subject": "一只猫", "text_to_render": "OPEN"}}).json()
        assert "主体：" in r["rendered"] and '"OPEN"' in r["rendered"]


# ---------- WP10 指令 ----------

def test_instructions_seeded_and_run_degrades():
    with TestClient(create_app()) as c:
        items = c.get("/api/instructions").json()["items"]
        assert {x["key"] for x in items} >= {"polish", "condense", "expand",
                                            "enrich", "summarize"}
        assert all(x["builtin"] == 1 for x in items)
        r = c.post("/api/instructions/run", json={"text": "一只猫",
                                                  "instruction_key": "polish"}).json()
        assert r["degraded"] is True and r["text"] == "一只猫"
        assert r["error_code"] == "NO_LLM_PROVIDER"
        rows = container.db.query("SELECT * FROM generations WHERE id=?",
                                  (r["generation_id"],))
        assert rows and rows[0]["status"] == "degraded"
        bad = c.post("/api/instructions/run", json={"text": "x",
                                                    "instruction_key": "magic"}).json()
        assert bad["error_code"] == "UNKNOWN_INSTRUCTION"


def test_instruction_run_uses_llm_when_available(tmp_path, monkeypatch):
    container.init(tmp_path)
    reg = container.provider_registry
    pid = reg.create({"name": "本地 qwen2.5:7b", "kind": "llm", "adapter": "ollama",
                      "base_url": "http://127.0.0.1:11434", "model_id": "qwen2.5:7b"})
    adapter = reg.adapter(pid)
    adapter.chat = lambda messages, params, api_key=None: type(
        "R", (), {"ok": True, "data": {"response": {"message": {"content": "润色后的文本"}}}})()
    reg.adapter = lambda _pid: adapter
    from app.services import instructions
    r = instructions.run_instruction(container.db, reg, "原始文本", "polish", pid)
    assert r["ok"] and r["degraded"] is False and r["text"] == "润色后的文本"
    assert container.db.query("SELECT * FROM llm_runs WHERE mode='polish'")
