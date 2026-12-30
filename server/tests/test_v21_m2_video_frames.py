"""v21 / I2（M2 · WP5–WP7）视频反推 P0 契约回归锁。

沙盒无 ffmpeg / NVIDIA 权重：一律用注入式 runner 与纯计算断言，
真机 OOM 边界仍以 WP15 压测为准（此处只锁估算口径）。
"""
from __future__ import annotations

import json
from pathlib import Path

import yaml
from fastapi.testclient import TestClient

from app.core.container import container
from app.core.paths import data_dir
from app.main import create_app
from app.services import ffmpeg_probe, video_merge
from app.services import video_frames as vf
from app.workers.frame_messages import MAX_FRAMES, build_frame_messages, frames_of
from app.workers.worker_base import BaseWorker

MODELS = Path(__file__).resolve().parents[2] / "models"


# ---------- WP5：迁移 / manifest / ffprobe ----------

def test_wp5_migration_004_and_items_column(tmp_path):
    container.init(tmp_path)
    assert 4 in container.applied_migrations
    cols = {r["name"] for r in container.db.query("PRAGMA table_info(items)")}
    assert "video_extract_json" in cols
    assert container.db.query(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='video_segments'")


def test_wp6_five_manifests_declare_input_mode_and_video():
    files = sorted(MODELS.glob("*/manifest.yaml"))
    assert len(files) == 5
    seen = {}
    for f in files:
        raw = yaml.safe_load(f.read_text(encoding="utf-8"))
        seen[raw["id"]] = raw
        assert "input_mode" in raw and "video" in raw
        v = raw["video"]
        assert v["max_frames"] == 8 and v["fps"] == 1.0
        assert v["max_pixels"] == 401408 and v["max_new_tokens"] == 512
        assert set(v["strategies"]) == set(vf.FRAME_STRATEGIES)
    assert seen["qwen25-vl-3b-fp16"]["video"]["supported"] is True
    assert seen["qwen25-vl-3b-awq"]["video"]["supported"] is True
    assert "video_frames" in seen["qwen25-vl-3b-fp16"]["input_mode"]
    for mid in ("florence-2-large", "joycaption-alpha-two-nf4", "wd14-vit-tagger-v3"):
        assert seen[mid]["video"]["supported"] is False
        assert "video_frames" not in seen[mid]["input_mode"]


def test_wp5_ffprobe_injected_runner():
    p = Path(__file__).resolve()
    payload = json.dumps({"streams": [{"width": 1280, "height": 720,
                                       "codec_name": "h264",
                                       "avg_frame_rate": "30/1",
                                       "duration": "12.5"}],
                          "format": {"duration": "12.5"}})
    r = ffmpeg_probe.probe_video(p, runner=lambda args: {"ok": True, "stdout": payload})
    assert r["ok"] and r["fps"] == 30.0 and r["duration"] == 12.5
    assert r["width"] == 1280 and r["frames_est"] == 375
    assert r["filename"] == p.name and "codec" in r


def test_wp5_ffprobe_failures_are_structured(tmp_path):
    missing = ffmpeg_probe.probe_video(tmp_path / "nope.mp4")
    assert missing == {"ok": False, "error_code": "VIDEO_NOT_FOUND",
                       "error_message": "视频文件不存在"}
    bad = ffmpeg_probe.probe_video(Path(__file__).resolve(),
                                   runner=lambda a: {"ok": False,
                                                     "error_code": "DECODE_FAILED",
                                                     "error_message": "Invalid data"})
    assert bad["ok"] is False and bad["error_code"] == "DECODE_FAILED"


# ---------- WP5：像素 / token / 阶梯 / 分段 ----------

def test_wp5_max_pixels_is_total_pixels_aligned_to_28():
    w, h = vf.scale_to_max_pixels(3840, 2160, 401408)
    assert w % 28 == 0 and h % 28 == 0 and w * h <= 401408
    # 对齐到 28 的倍数会带来少量宽高比误差，允许 0.15 以内
    assert abs(w / h - 3840 / 2160) < 0.15
    # 1280×720 缩到 840×448（对齐 28），即 30×16=480 token/帧，不超过 512 安全阀
    assert vf.estimate_visual_tokens(1280, 720, 401408, 1) == 480
    assert vf.estimate_visual_tokens(1280, 720, 401408, 8) <= 512 * 8


def test_wp5_vram_ladder_1_4_8_16():
    # v34：档位扩到含用户可选的 12/16/18（最大帧数由用户决定，不静默降档）
    r = vf.vram_ladder()
    assert [x["frames"] for x in r["items"]] == [1, 4, 8, 12, 16, 18]
    assert all("visual_tokens" in x and "risk" in x for x in r["items"])
    assert r["items"][0]["visual_tokens"] * 4 == r["items"][1]["visual_tokens"]
    assert r["items"][3]["over_max_frames"] is True
    assert r["items"][2]["over_max_frames"] is False
    assert r["oom_boundary_frames_est"] in (None, 12, 16, 18)
    assert "估算" in r["note"]


def test_wp5_offload_conflicts():
    assert any("互斥" in w for w in vf.offload_conflicts({"offload": True}, 16))
    assert any("互斥" in w for w in vf.offload_conflicts({"offload": True}, 4, 1003520))
    assert any("安全阀" in w for w in vf.offload_conflicts({}, 16))
    assert vf.offload_conflicts({}, 8) == []


def test_wp7_plan_segments():
    s = vf.plan_segments(75.0, 30.0)
    assert [x["segment_no"] for x in s] == [0, 1, 2]
    assert s[0]["start_s"] == 0 and s[-1]["end_s"] == 75.0
    assert vf.plan_segments(0) == []


def test_wp5_ffmpeg_args_single_vf():
    args = vf.build_ffmpeg_args("v.mp4", Path("/tmp/frames"), strategy="fixed_fps",
                               fps=1.0, max_frames=8, max_pixels=401408,
                               width=1280, height=720)
    assert args.count("-vf") == 1
    vf_expr = args[args.index("-vf") + 1]
    assert "fps=1.0" in vf_expr and "scale=" in vf_expr
    assert "8" in args[args.index("-frames:v") + 1]
    key = vf.build_ffmpeg_args("v.mp4", Path("/tmp/frames"), strategy="keyframes",
                               fps=1.0, max_frames=8, max_pixels=401408)
    assert "eq(pict_type,I)" in key[key.index("-vf") + 1]


# ---------- WP5：抽帧与资产登记 ----------

def test_wp5_extract_frames_injected_runner(tmp_path):
    container.init(tmp_path)
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"fake")
    out_root = data_dir() / "frames"
    item_id = "item-x"

    def runner(args):
        out = Path(args[-1]).parent
        out.mkdir(parents=True, exist_ok=True)
        for i in range(1, 5):
            (out / f"frame_{i:03d}.jpg").write_bytes(b"jpeg")
        return {"ok": True}

    r = vf.extract_frames(str(video), item_id=item_id, strategy="fixed_fps",
                          max_frames=8, out_root=out_root,
                          probe={"ok": True, "width": 1280, "height": 720},
                          runner=runner, db=container.db)
    assert r.ok and len(r.frames) == 4
    assert [f.ts for f in r.frames] == [0.0, 1.0, 2.0, 3.0]
    assert Path(r.timestamps_path).exists()
    text = Path(r.timestamps_path).read_text(encoding="utf-8")
    assert "strategy=fixed_fps" in text and "frame_001.jpg" in text
    assert container.db.query("SELECT COUNT(*) AS c FROM assets WHERE kind='local'")[0]["c"] == 4
    assert container.db.query("SELECT COUNT(*) AS c FROM item_assets WHERE role='frame'")[0]["c"] == 4
    payload = json.loads(vf.extract_payload(r))
    assert payload["params"]["max_frames"] == 8


def test_wp5_extract_invalid_strategy_and_missing_video(tmp_path):
    r = vf.extract_frames("x.mp4", strategy="magic")
    assert r.error_code == "INVALID_STRATEGY"
    r2 = vf.extract_frames(str(tmp_path / "nope.mp4"), probe={"ok": True})
    assert r2.error_code == "VIDEO_NOT_FOUND"
    r3 = vf.extract_frames("x.mp4", max_frames=0)
    assert r3.error_code == "INVALID_INPUT"


# ---------- WP6：多图消息 ----------

def test_wp6_single_image_degrades_to_v19_shape():
    messages, warnings = build_frame_messages("sys", "描述", {"ref": "/tmp/a.jpg"})
    assert warnings == []
    assert messages == [
        {"role": "system", "content": "sys"},
        {"role": "user", "content": [{"type": "image", "image": "/tmp/a.jpg"},
                                     {"type": "text", "text": "描述"}]}]


def test_wp6_multiframe_interleaves_timestamps(tmp_path):
    paths = []
    for i in range(3):
        p = tmp_path / f"f{i}.jpg"
        p.write_bytes(b"x")
        paths.append({"path": str(p), "ts": i * 1.5, "index": i + 1})
    messages, warnings = build_frame_messages("sys", "描述这组帧", {"frames": paths})
    assert warnings == []
    content = messages[1]["content"]
    images = [c for c in content if c["type"] == "image"]
    assert len(images) == 3
    assert content[0]["text"].startswith("[帧1 00:00.000]")
    assert "00:03.000" in content[4]["text"]
    assert content[-1] == {"type": "text", "text": "描述这组帧"}


def test_wp6_frames_of_accepts_strings_and_dicts():
    assert frames_of({"frame_paths": ["a.jpg"]})[0]["path"] == "a.jpg"
    assert frames_of({"frames": [{"path": "b.jpg", "ts": 2.0}]})[0]["ts"] == 2.0
    assert frames_of({"ref": "x"}) == []


def test_wp6_truncation_and_missing_file_warning(tmp_path):
    real = tmp_path / "f.jpg"
    real.write_bytes(b"x")
    frames = [{"path": str(real), "ts": i, "index": i + 1} for i in range(3)]
    frames += [{"path": str(tmp_path / f"missing{i}.jpg"), "ts": i, "index": i + 4}
               for i in range(MAX_FRAMES)]
    messages, warnings = build_frame_messages("s", "p", {"frames": frames})
    assert any("截断" in w for w in warnings)
    assert any("不存在" in w for w in warnings)
    # 截断到前 8 帧，其中前 3 帧文件真实存在，其余被跳过
    assert len([c for c in messages[1]["content"] if c["type"] == "image"]) == 3


def test_wp6_worker_base_messages_for():
    w = BaseWorker()
    w.manifest = {"video": {"max_frames": 4}}
    assert w.max_frames() == 4
    msgs, _ = w.messages_for("s", "p", {"ref": "a.jpg"})
    assert msgs[1]["content"][0] == {"type": "image", "image": "a.jpg"}


def test_wp6_qwen_workers_use_messages_for():
    for mid in ("qwen25-vl-3b-fp16", "qwen25-vl-3b-awq"):
        src = (MODELS / mid / "worker.py").read_text(encoding="utf-8")
        assert "self.messages_for(" in src
        assert '"video_frames"' in src
        assert "warnings" in src
    # 另外三份模型不伪装成支持多图帧
    for mid in ("florence-2-large", "joycaption-alpha-two-nf4", "wd14-vit-tagger-v3"):
        src = (MODELS / mid / "worker.py").read_text(encoding="utf-8")
        assert "messages_for" not in src
    sched = (Path(__file__).resolve().parents[1] / "app/scheduler/scheduler.py") \
        .read_text(encoding="utf-8")
    assert "video_frames_attached" in sched and 'd["frames"]' in sched


# ---------- WP7：归并 ----------

def _make_item(tmp_path):
    container.init(tmp_path)
    now = 0.0
    qid, tid, iid = "q", "t", "item-merge"
    container.db.execute("INSERT INTO queues(id,name,state,created_at,updated_at) "
                         "VALUES(?, 'q','active',?,?)", (qid, now, now))
    container.db.execute("INSERT INTO tasks(id,queue_id,model_id,kind,status,effective_params_json,"
                         " created_at,updated_at) VALUES(?,?,?, 'video','pending','{}',?,?)",
                         (tid, qid, "qwen25-vl-3b-fp16", now, now))
    container.db.execute("INSERT INTO items(id,task_id,idx,kind,status,created_at,updated_at) "
                         "VALUES(?,?,0,'video','pending',?,?)", (iid, tid, now, now))
    return iid


def test_wp7_merge_concat_fallback_writes_snapshot(tmp_path):
    iid = _make_item(tmp_path)
    segs = [{"segment_no": 0, "start_s": 0, "end_s": 30, "local_text": "一个人走进房间"},
            {"segment_no": 1, "start_s": 30, "end_s": 60, "local_text": "他坐下并打开灯"}]
    r = video_merge.merge_segments(container.db, container.provider_registry, iid, segs)
    assert r["ok"] and r["mode"] == "concat_fallback" and r["degraded"] is True
    assert r["error_code"] == "NO_LLM_PROVIDER"
    assert "一个人走进房间" in r["text"] and "他坐下" in r["text"]
    assert r["version_id"]
    pv = container.db.query("SELECT * FROM prompt_versions WHERE item_id=?", (iid,))
    assert len(pv) == 1 and pv[0]["origin"] == "video_merge" and pv[0]["is_current"] == 1
    assert json.loads(pv[0]["params_json"])["segment_count"] == 2
    assert container.db.query("SELECT COUNT(*) AS c FROM video_segments WHERE item_id=?",
                              (iid,))[0]["c"] == 2
    assert container.db.query("SELECT 1 FROM generations WHERE id=?", (r["generation_id"],))


def test_wp7_merge_empty_segments_is_structured(tmp_path):
    iid = _make_item(tmp_path)
    r = video_merge.merge_segments(container.db, container.provider_registry, iid, [])
    assert r["ok"] is False and r["error_code"] == "EMPTY_SEGMENTS"


def test_wp7_merge_uses_llm_when_provider_present(tmp_path):
    iid = _make_item(tmp_path)
    reg = container.provider_registry
    pid = reg.create({"name": "本地 qwen2.5:7b", "kind": "llm", "adapter": "ollama",
                      "base_url": "http://127.0.0.1:11434", "model_id": "qwen2.5:7b"})
    # 不触网：替换 adapter.chat 为桩
    adapter = reg.adapter(pid)
    adapter.chat = lambda messages, params, api_key=None: type(
        "R", (), {"ok": True, "data": {"response": {"choices": [
            {"message": {"content": "归并后的连贯描述"}}]}}})()
    reg.adapter = lambda _pid: adapter
    r = video_merge.merge_segments(container.db, reg, iid,
                                   [{"segment_no": 0, "start_s": 0, "end_s": 30,
                                     "local_text": "片段A"}],
                                   provider_id=pid)
    assert r["ok"] and r["mode"] == "llm_merge" and r["degraded"] is False
    assert r["text"] == "归并后的连贯描述"


# ---------- API 冒烟 ----------

def test_api_video_tools_and_ladder():
    with TestClient(create_app()) as client:
        tools = client.get("/api/videos/tools").json()
        assert tools["defaults"]["max_frames"] == 8
        assert set(tools["strategies"]) == set(vf.FRAME_STRATEGIES)
        ladder = client.get("/api/videos/vram-ladder").json()
        assert len(ladder["items"]) == 6
        assert tools["max_frames_choices"] == [8, 10, 12, 14, 16, 18]
        assert tools["ort_eps"] == ["cpu", "cuda"]


def test_api_video_path_whitelist():
    with TestClient(create_app()) as client:
        r = client.post("/api/videos/probe", json={"video_path": "/etc/passwd"})
        assert r.status_code == 403
        r = client.post("/api/videos/probe", json={"video_path": "/tmp/no-such.mp4"})
        assert r.status_code == 400


def test_api_video_task_rejects_non_multiframe_model(tmp_path):
    with TestClient(create_app()) as client:
        q = client.post("/api/queues", json={"name": "v"}).json()["id"]
        r = client.post("/api/videos/tasks", json={
            "queue_id": q, "model_id": "wd14-vit-tagger-v3",
            "video_path": str(tmp_path / "x.mp4")})
        assert r.status_code == 400 and "video_frames" in r.json()["detail"]


def test_api_segments_endpoint():
    with TestClient(create_app()) as client:
        assert client.get("/api/videos/segments/unknown").json() == {"items": []}
