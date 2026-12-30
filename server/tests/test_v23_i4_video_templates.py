"""v23 / I4（WP20 视频目标风格模板）契约锁。"""
from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import create_app
from app.services import video_templates as vt
from app.services.template_catalog import WORDBOOKS

FIELDS = {
    "subject": "一位穿红裙的女孩", "subject_details": "长发、白鞋",
    "scene": "雨夜的街角", "style": "电影感", "lighting": "霓虹侧光",
    "motion_subject": "慢慢转身并撑开伞", "motion_scene": "雨水沿着路灯飘落",
    "camera_motion": "推近", "text_to_render": "OPEN",
    "references": ["@Image1", "@Video1"], "audio": "她说：\"你好\"",
}


def test_video_template_ids_and_shot_motion_map():
    assert len(vt.VIDEO_IDS) == 15       # 调研 14 + hailuo_director
    assert "wan_t2v" in vt.VIDEO_IDS and "wan_i2v" in vt.VIDEO_IDS
    assert "hailuo_director" in vt.VIDEO_IDS and "seedance_ref" in vt.VIDEO_IDS
    assert vt.FOUR_WAYS == ["wan_t2v", "wan_i2v", "hailuo_director", "seedance_ref"]
    assert vt.SHOT_MOTION_FIELD_MAP["subject_details"]["i2v"] == "丢弃"
    assert vt.SHOT_MOTION_FIELD_MAP["subject"]["i2v"] == "丢弃"
    assert vt.SHOT_MOTION_FIELD_MAP["scene"]["i2v"] == "丢弃"
    assert "必填" in vt.SHOT_MOTION_FIELD_MAP["motion_subject"]["t2v"]
    assert vt.SHOT_MOTION_FIELD_MAP["text_to_render"]["t2v"] == "一律加引号"
    assert vt.SHOT_MOTION_FIELD_MAP["audio"]["t2v"] == "仅音画同 pass 族"


def test_official_wordbooks_not_invented():
    assert len(WORDBOOKS["hailuo_director_commands"]) == 15
    cb = vt.camera_wordbook("hailuo_director")
    assert "hailuo_director_commands" in cb
    assert "Push in" in cb["hailuo_director_commands"]
    assert "wan22_lighting" in vt.camera_wordbook("wan_t2v")
    assert "hunyuan_motion" in vt.camera_wordbook("hunyuan_t2v")
    assert vt.camera_wordbook("wan_i2v") == {}


def test_i2v_drops_appearance_and_scene():
    r = vt.render_video_template("wan_i2v", vt.normalize_video_reverse("", FIELDS))
    assert r["ok"] and r["dropped_fields"] == ["subject", "subject_details", "scene"]
    assert "一位穿红裙的女孩" not in r["rendered"]
    assert "长发、白鞋" not in r["rendered"] and "雨夜的街角" not in r["rendered"]
    assert "慢慢转身并撑开伞" in r["rendered"]
    assert "雨水沿着路灯飘落" in r["rendered"]
    assert '"OPEN"' in r["rendered"]
    assert r["audio_filter"]["supported"] is False and r["audio_filter"]["audio"] is None
    assert any("无声模型" in w for w in [r["audio_filter"]["note"]])


def test_reference_order_and_seedance_12_slots():
    ok = vt.validate_reference_order("seedance_ref", ["@Image1", "@Video1"])
    assert ok["ok"] and ok["syntax"].startswith("@")
    over = vt.validate_reference_order("seedance_ref",
                                       [f"@Image{i}" for i in range(1, 14)])
    assert not over["ok"] and any("12" in f for f in over["findings"])
    bad = vt.validate_reference_order("seedance_ref", ["图1"])
    assert not bad["ok"]
    wan = vt.validate_reference_order("wan_ref", ["图1", "视频2"])
    assert wan["ok"]
    reordered = vt.validate_reference_order(
        "seedance_ref", ["@Video1", "@Image1"],
        upload_order=["@Image1", "@Video1", "@Audio1"])
    assert reordered["misordered"] and reordered["reordered"] == ["@Image1", "@Video1"]
    assert any("上传顺序" in f for f in reordered["findings"])


def test_audio_filter_by_family():
    assert vt.filter_audio("seedance_ref", "BGM")["supported"] is True
    assert vt.filter_audio("minimax_h3", "对白")["audio"] == "对白"
    assert vt.filter_audio("wan_t2v", "台词")["audio"] is None
    assert "忽略" in vt.filter_audio("wan_t2v", "台词")["note"]


def test_bracket_commands_official_wordbook():
    v = vt.validate_brackets("hailuo_director", "[Push in] 一位女孩 [Tracking shot]")
    assert v["ok"] and v["commands"] == ["[Push in]", "[Tracking shot]"]
    bad = vt.validate_brackets("hailuo_director", "[Fly to the moon]")
    assert not bad["ok"] and "15 命令" in bad["findings"][0]
    simultaneous = vt.validate_brackets("hailuo_director", "[Push in, Tilt up]")
    assert simultaneous["ok"] and "单括号单动作" in simultaneous["note"]


def test_four_ways_from_same_video_reverse():
    r = vt.render_four_ways("一位女孩在雨夜街角", FIELDS)
    assert r["template_ids"] == vt.FOUR_WAYS
    assert r["normalized"]["motion_subject"] == "慢慢转身并撑开伞"
    t2v = r["renders"]["wan_t2v"]["rendered"]
    i2v = r["renders"]["wan_i2v"]["rendered"]
    hailuo = r["renders"]["hailuo_director"]
    seedance = r["renders"]["seedance_ref"]
    assert "一位穿红裙的女孩" in t2v and "一位穿红裙的女孩" not in i2v
    assert hailuo["wordbook"]["hailuo_director_commands"]
    assert seedance["audio_filter"]["supported"] is True
    assert "@Image1" in seedance["rendered"] or "@Image1" in str(seedance["reference_check"])
    assert seedance["reference_check"]["count"] == 2
    assert all(x["ok"] for x in r["renders"].values())


def test_non_video_template_rejected():
    r = vt.render_video_template("sd15_tag", {})
    assert r["error_code"] == "NOT_VIDEO_TEMPLATE"


def test_video_templates_api():
    with TestClient(create_app()) as c:
        lst = c.get("/api/video-templates").json()
        assert lst["total"] == 15 and lst["four_ways"] == vt.FOUR_WAYS
        assert "shot_motion" in c.get("/api/video-templates").json()
        assert len(c.get("/api/video-templates/wordbooks").json()["wordbooks"]) == 15
        assert c.get("/api/video-templates/sd15_tag").status_code == 404
        r = c.post("/api/video-templates/four-ways",
                   json={"raw": "一位女孩", "fields": FIELDS}).json()
        assert len(r["renders"]) == 4
        v = c.post("/api/video-templates/validate-references",
                   json={"template_id": "seedance_ref",
                         "references": ["@Image1", "@Video1"]}).json()
        assert v["ok"]
        render = c.post("/api/video-templates/render",
                        json={"template_id": "wan_i2v", "fields": FIELDS}).json()
        assert render["ok"] and render["dropped_fields"]
