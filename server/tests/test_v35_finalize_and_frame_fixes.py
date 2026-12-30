"""v35 契约锁：多帧文本→LLM 最终描述链路 + v34 抽帧三处真 bug 修复。

用户问题：视频多帧推理生成文本后，还需要输入给 LLM 生成最终的视频描述文本，
这条路径是否打通？结论：v34 只有「分段局部描述 → 文本 LLM 归并」，必须勾
segmented 才触发；单次多帧 VLM 输出被直接当作最终结果。v35 补成独立、
可注入、可手动触发的 finalize 步骤，并在三条提交路线与任务完成后自动执行。

顺带修的 v34 缺陷：
A. selection 路径下分段窗失效（候选按全局 duration 生成，每段抽同一批帧）；
B. TransNetV2 要求帧数为 100 倍数 + 硬编码 25fps，真机几乎必然无结果；
C. 32×18 灰度去重 fingerprint 生产路径从未接入；
D. 真机未注入 runner 时 keyframes/scene_change 直接 FFMPEG_MISSING；
E. merge_segments 把空串写进 generations.item_id。
"""
from __future__ import annotations

import json
import time
from pathlib import Path

from fastapi.testclient import TestClient

from app.core.container import container
from app.core.paths import data_dir
from app.main import create_app
from app.services import frame_detection as fd
from app.services import provider_vision, video_finalize, video_merge
from app.services import video_frames as vf

ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / "web" / "src"


def _item():
    """建一个真实条目（供版本快照断言）。"""
    now = time.time()
    qid, tid, iid = "q" + "0" * 31, "t" + "0" * 31, "i" + "0" * 31
    container.db.execute("INSERT OR IGNORE INTO queues(id,name,state,created_at,updated_at) "
                         "VALUES(?,?, 'active',?,?)", (qid, "q", now, now))
    container.db.execute("INSERT OR IGNORE INTO tasks(id,queue_id,model_id,kind,status,"
                         "priority,effective_params_json,created_at,updated_at) "
                         "VALUES(?,?,?, 'image','pending',0,'{}',?,?)",
                         (tid, qid, "mock", now, now))
    container.db.execute("INSERT OR IGNORE INTO items(id,task_id,idx,kind,status,"
                         "source_ref,created_at,updated_at) VALUES(?,?,0,'image','pending','x',?,?)",
                         (iid, tid, now, now))
    return iid, tid


def _llm_provider():
    return container.provider_registry.create({
        "name": "本地文本 LLM", "kind": "llm", "adapter": "ollama",
        "base_url": "http://127.0.0.1:11434", "model_id": "qwen2.5:7b",
        "capabilities": {"chat": True}})


# ---------- 1. finalize 服务 ----------

def test_finalize_turns_frame_text_into_final_description():
    container.init()
    iid, _ = _item()
    _llm_provider()
    seen = {}
    def llm_call(messages, params):
        seen["messages"], seen["params"] = messages, params
        return "一只猫从窗台跳下，镜头缓慢推向雨中的街道。"
    r = video_finalize.finalize_description(
        container.db, container.provider_registry,
        text="[帧1 t=0.00s] 猫在窗台\n[帧2 t=1.00s] 猫跃起",
        item_id=iid, llm_call=llm_call,
        instruction="写成适合 Wan 的镜头语言")
    assert r["ok"] and r["mode"] == "llm_finalize" and not r["degraded"]
    assert r["text"] == "一只猫从窗台跳下，镜头缓慢推向雨中的街道。"
    assert r["version_id"] and r["version"]["version_no"] == 1
    assert "适合 Wan" in seen["messages"][1]["content"]
    assert "猫在窗台" in seen["messages"][1]["content"]
    v = container.db.query("SELECT * FROM prompt_versions WHERE item_id=?", (iid,))
    assert v and v[0]["text_zh"] == r["text"] and v[0]["is_current"] == 1
    g = container.db.query("SELECT * FROM generations WHERE id=?",
                           (r["generation_id"],))[0]
    assert g["kind"] == "video_finalize" and g["status"] == "succeeded"
    assert g["item_id"] == iid and g["output_text"] == r["text"]


def test_finalize_no_item_does_not_fake_version_snapshot():
    container.init()
    _llm_provider()
    r = video_finalize.finalize_description(
        container.db, container.provider_registry, text="多帧描述",
        llm_call=lambda m, p: "最终描述")
    assert r["ok"] and r["version_id"] is None
    assert "不写版本快照" in r["note"]
    g = container.db.query("SELECT * FROM generations WHERE id=?",
                           (r["generation_id"],))[0]
    assert g["item_id"] is None and g["status"] == "succeeded"


def test_finalize_no_llm_degrades_to_raw_text_structurally():
    container.init()
    r = video_finalize.finalize_description(
        container.db, None, text="原始多帧描述")
    assert not r["ok"] and r["degraded"] and r["mode"] == "passthrough_fallback"
    assert r["text"] == "原始多帧描述" and r["error_code"] == "NO_LLM_PROVIDER"
    assert any("未找到已启用" in w for w in r["warnings"])
    g = container.db.query("SELECT * FROM generations WHERE id=?",
                           (r["generation_id"],))[0]
    assert g["status"] == "degraded"


def test_finalize_empty_text_and_llm_failure_are_structured():
    container.init()
    r = video_finalize.finalize_description(container.db, None, text="   ")
    assert r["error_code"] == "EMPTY_SOURCE_TEXT" and not r["ok"]
    _llm_provider()
    r2 = video_finalize.finalize_description(
        container.db, container.provider_registry, text="abc",
        llm_call=lambda m, p: "")
    assert r2["degraded"] and r2["text"] == "abc"
    assert r2["error_code"] == "EMPTY_LLM_OUTPUT"
    r3 = video_finalize.finalize_description(
        container.db, container.provider_registry, text="abc",
        llm_call=lambda m, p: (_ for _ in ()).throw(RuntimeError("boom")))
    assert r3["degraded"] and r3["error_code"] == "LLM_CALL_FAILED"
    assert any("降级为原文" in w for w in r3["warnings"])


def test_finalize_api_endpoint():
    container.init()
    with TestClient(create_app()) as c:
        r = c.post("/api/videos/finalize-description",
                   json={"text": "帧描述", "instruction": "整理成最终描述"}).json()
    assert r["degraded"] and r["text"] == "帧描述"
    assert "text" in r and "generation_id" in r


# ---------- 2. 三条提交路线都带 finalize ----------

def test_run_vision_finalize_attaches_final_description(monkeypatch):
    """单次多帧 API 反推：VLM 文本自动交 LLM 生成最终描述并写版本快照。"""
    container.init()
    iid, _ = _item()
    _llm_provider()
    container.provider_registry.create({
        "name": "本地视觉", "kind": "vision", "adapter": "ollama",
        "base_url": "http://127.0.0.1:11434", "model_id": "qwen2.5vl:3b",
        "capabilities": {"vision_image": True, "multi_image": True, "chat": True}})
    v = data_dir() / "objects" / "v35.mp4"
    v.parent.mkdir(parents=True, exist_ok=True)
    v.write_bytes(b"fake")
    monkeypatch.setattr("app.services.provider_vision._roots",
                        lambda settings=None: [v.parent])
    fr = [vf.Frame(index=1, path=str(v), ts=0.0, strategy="fixed_fps"),
          vf.Frame(index=2, path=str(v), ts=1.0, strategy="fixed_fps")]
    monkeypatch.setattr("app.services.provider_vision.video_frames.extract_frames",
                        lambda *a, **k: vf.ExtractResult(True, fr, "fixed_fps", {},
                                                          warnings=[]))
    monkeypatch.setattr("app.services.provider_vision.load_images",
                        lambda paths, settings=None: ([
                            {"bare": "AA", "data_uri": "data:image/png;base64,AA",
                             "mime": "image/png", "name": "f.jpg", "size": 1}] * 2, None))
    class _T:
        def post(self, url, body, headers):
            return {"status_code": 200,
                    "json": {"message": {"content": "按时间戳的帧描述"}}}
    # v36：直接透传 finalize_llm_call，不 monkeypatch 服务、不依赖本机 ollama
    r = provider_vision.run_vision(
        container.db, container.provider_registry,
        source_id="ollama:qwen2.5vl:3b", video_path=str(v),
        item_id=iid, transport=_T(), finalize=True,
        finalize_llm_call=lambda m, p: "最终视频描述文本",
        settings={"paths.allowed_source_dirs": [str(v.parent)]})
    assert r["ok"] and r["mode"] == "video_frames"
    assert r["text"] == "按时间戳的帧描述"
    assert r["final_description"]["text"] == "最终视频描述文本"
    assert r["final_description"]["version_id"]
    cur = container.db.query(
        "SELECT * FROM prompt_versions WHERE item_id=? AND is_current=1", (iid,))[0]
    assert cur["text_zh"] == "最终视频描述文本"


def test_run_segmented_vision_finalize_on_merged_text(monkeypatch):
    """分段归并结果再交 LLM 生成最终描述（默认不叠加，显式开启才执行）。"""
    container.init()
    _llm_provider()
    container.provider_registry.create({
        "name": "云视觉", "kind": "vision", "adapter": "openai_compat",
        "base_url": "https://api.example.com/v1", "model_id": "cloud-vl",
        "capabilities": {"vision_image": True, "multi_image": True, "chat": True}})
    from app.services import model_sources
    sid = next((x["id"] for x in model_sources.list_sources(container.db, {})["items"]
                if x["source_kind"] == "cloud"), None)
    assert sid
    import tempfile
    v = Path(tempfile.gettempdir()) / "cw-v35-seg.mp4"
    v.write_bytes(b"fake")
    monkeypatch.setattr("app.services.ffmpeg_probe.probe_video",
                        lambda *a, **k: {"ok": True, "duration": 60.0, "fps": 25,
                                         "width": 1280, "height": 720, "codec": "h264"})
    monkeypatch.setattr("app.services.provider_vision._roots",
                        lambda settings=None: [v.parent])
    fr = [vf.Frame(index=1, path=str(v), ts=0.0, strategy="fixed_fps")]
    monkeypatch.setattr("app.services.provider_vision.video_frames.extract_frames",
                        lambda *a, **k: vf.ExtractResult(True, fr, "fixed_fps", {},
                                                          warnings=[]))
    monkeypatch.setattr("app.services.provider_vision.load_images",
                        lambda paths, settings=None: ([
                            {"bare": "AA", "data_uri": "data:image/png;base64,AA",
                             "mime": "image/png", "name": "f.jpg", "size": 1}], None))
    class _T:
        def post(self, url, body, headers):
            return {"status_code": 200, "json": {"choices": [{"message": {
                "content": "分段描述"}}]}}
    # v37：连「分段归并」这一步也不再依赖本机 LLM 服务。v36 只注入了最终描述
    # 的 LLM，merge_segments 仍走真实 adapter.chat；真机 ollama 在线时归并模型
    # 会自由生成一段文本（实测为厨师做菜描述），把 _T 的确定性分段文本冲掉。
    # 强制无归并 LLM → concat_fallback，归并结果就是各分段文本的拼接。
    import app.services.video_merge as vm
    monkeypatch.setattr(vm, "_pick_llm", lambda db, pid: None)
    r = provider_vision.run_segmented_vision(
        container.db, container.provider_registry, source_id=sid,
        video_path=str(v), segment_seconds=30.0, transport=_T(),
        settings={"paths.allowed_source_dirs": [str(v.parent)]})
    assert r["ok"] and r["final_description"] is None   # 默认不叠加二次 LLM
    assert r["merge_mode"] == "concat_fallback" and "分段描述" in r["text"]

    # v36：用 finalize_llm_call 注入把最终描述做成确定性契约，不再假设
    # 「本机 127.0.0.1:11434 没有 ollama」——真机上 ollama 常驻时该假设不成立，
    # 旧断言 degraded=True 会假红（v35 包在用户机器上唯一失败项）。
    r2 = provider_vision.run_segmented_vision(
        container.db, container.provider_registry, source_id=sid,
        video_path=str(v), segment_seconds=30.0, transport=_T(), finalize=True,
        finalize_llm_call=lambda m, p: "归并后整理出的最终视频描述",
        settings={"paths.allowed_source_dirs": [str(v.parent)]})
    assert r2["ok"] and r2["final_description"] is not None
    assert not r2["final_description"]["degraded"]
    assert r2["final_description"]["text"] == "归并后整理出的最终视频描述"
    assert "分段描述" in r2["final_description"]["raw"]

    # 降级分支：_pick_llm 已由 monkeypatch 固定为 None，不依赖网络
    r3 = provider_vision.run_segmented_vision(
        container.db, container.provider_registry, source_id=sid,
        video_path=str(v), segment_seconds=30.0, transport=_T(), finalize=True,
        settings={"paths.allowed_source_dirs": [str(v.parent)]})
    assert r3["ok"] and r3["final_description"]["degraded"]
    assert r3["final_description"]["error_code"] == "NO_LLM_PROVIDER"
    assert r3["final_description"]["text"]


def test_scheduler_auto_finalize_single_segment_writes_version():
    """单段任务完成后按 meta.finalize 自动把多帧文本交 LLM 并写版本快照。"""
    container.init()
    iid, tid = _item()
    now = time.time()
    container.db.execute("UPDATE tasks SET kind='video', video_extract_json=? WHERE id=?",
                         (json.dumps({"finalize": True,
                                      "finalize_provider_id": None,
                                      "finalize_instruction": "",
                                      "primary_item_id": iid}), tid))
    container.db.execute(
        "INSERT INTO prompt_versions(id,item_id,version_no,origin,text_zh,is_current,created_at) "
        "VALUES('pv-v35',?,1,'inference','多帧推理描述',1,?)", (iid, now))
    _llm_provider()
    import app.services.video_finalize as vz
    orig = video_merge._pick_llm
    real = vz.finalize_description
    video_merge._pick_llm = lambda db, pid: {"id": "llm-x"}
    def fake(db, registry, **kw):
        kw["llm_call"] = lambda m, p: "最终视频描述文本"
        return real(db, registry, **kw)
    vz.finalize_description = fake
    try:
        container.scheduler._auto_merge_video(tid, "completed")
    finally:
        vz.finalize_description = real
        video_merge._pick_llm = orig
    rows = container.db.query("SELECT * FROM generations WHERE kind='video_finalize'")
    assert rows and rows[0]["status"] == "succeeded"
    assert rows[0]["item_id"] == iid
    v = container.db.query("SELECT * FROM prompt_versions WHERE item_id=? AND is_current=1",
                           (iid,))
    assert v and v[0]["text_zh"] == "最终视频描述文本"


def test_scheduler_source_text_helper():
    container.init()
    iid, _ = _item()
    assert video_finalize.current_version_text(container.db, iid) == ""
    container.db.execute(
        "INSERT INTO prompt_versions(id,item_id,version_no,origin,text_zh,is_current,created_at) "
        "VALUES('pv-h',?,1,'inference','当前描述',1,?)", (iid, time.time()))
    assert video_finalize.current_version_text(container.db, iid) == "当前描述"


# ---------- 3. v34 分段窗 / TransNetV2 / 去重 / runner ----------

def test_segment_window_candidates_do_not_overlap():
    probe = {"ok": True, "duration": 90.0, "fps": 25}
    a = fd.detect_candidates(strategy="fixed_fps", video="v.mp4", probe=probe,
                             fps=1.0, start_s=0.0, end_s=30.0)
    b = fd.detect_candidates(strategy="fixed_fps", video="v.mp4", probe=probe,
                             fps=1.0, start_s=30.0, end_s=60.0)
    assert a.ok and b.ok
    assert a.times[0] == 0.0 and max(a.times) <= 30.0
    assert b.times[0] == 30.0 and max(b.times) <= 60.0
    # 闭区间边界帧 30.0 可共享，其余不得重叠（v34 是每段都用全局候选）
    assert len(set(a.times) & set(b.times)) <= 1
    assert len(a.times) == 31 and len(b.times) == 31  # 段窗内按 1fps 等间隔


def test_detector_absolute_seconds_are_not_double_offset():
    shots = [(0.0, 20.0), (20.0, 45.0), (45.0, 90.0)]
    c = fd.detect_candidates(strategy="scene_content", video="v.mp4",
                             probe={"ok": True, "duration": 90.0, "fps": 25},
                             detector=lambda v, s, e: (shots, [(19.8, 20.2)]),
                             start_s=30.0, end_s=60.0)
    assert c.ok and c.times
    assert all(30.0 <= t <= 60.0 for t in c.times)
    # 段外（19.8~20.2s）的渐变转场被裁掉，段内转场才需跳过；绝不叠加段偏移
    assert c.transitions == []


def test_transnet_handles_non_multiple_of_100_and_real_fps(monkeypatch, tmp_path):
    import numpy as np
    weight = tmp_path / "transnet_v2.onnx"
    weight.write_bytes(b"onnx")
    monkeypatch.setattr(fd, "ort_weight_path", lambda: weight)
    n = 237                       # 非 100 倍数：v34 会直接放弃
    frames = np.zeros((n, 3, 27, 48), dtype="float32")
    class _Sess:
        def get_inputs(self): return [type("I", (), {"name": "input"})()]
        def get_outputs(self): return [type("O", (), {"name": "output"})()]
        def run(self, outs, feed):
            return [np.zeros((1, fd.ORT_WINDOW), dtype="float32")]
    c = fd.detect_candidates(strategy="scene_transnet", video="v.mp4",
                             probe={"ok": True, "duration": n / 30.0, "fps": 30.0},
                             ort_ep="cpu", ort_session_factory=lambda p: _Sess(),
                             runner=lambda a: {"ok": True, "frames": frames})
    assert c.ok and c.detector == "transnet_v2_onnx"
    assert any("ORT_WINDOW_PAD" in w for w in c.warnings)
    assert c.times and max(c.times) < n / 30.0 + 0.5   # 按真实 30fps 还原秒数


def test_gray_fingerprint_is_constructible_with_injected_runner(tmp_path):
    from PIL import Image
    times = [0.0, 1.0, 2.0]
    work = tmp_path / "gray"
    def runner(args):
        work.mkdir(parents=True, exist_ok=True)
        for i, t in enumerate(times, 1):
            Image.fromarray(__import__("numpy").zeros((18, 32), dtype="uint8")).save(
                work / f"g_{i:05d}.pgm")
        return {"ok": True}
    fp = fd.make_gray_fingerprint("v.mp4", times, runner, work)
    assert fp is not None
    import numpy as np
    v = fp(1.0, (32, 18))
    assert np.asarray(v).shape == (18, 32)
    assert fd.make_gray_fingerprint("v.mp4", times, None, work) is None
    assert fd.make_gray_fingerprint("v.mp4", times,
                                    lambda a: {"ok": False}, work) is None


def test_selection_path_marks_dedupe_not_applied_in_contract_mode(tmp_path):
    """注入式 runner 不额外解码，但必须如实标注「去重未生效」。"""
    video = tmp_path / "v.mp4"
    video.write_bytes(b"fake")
    def runner(args):
        out = Path(args[-1]).parent
        out.mkdir(parents=True, exist_ok=True)
        for i in range(1, int(args[args.index("-frames:v") + 1]) + 1):
            (out / f"frame_{i:03d}.jpg").write_bytes(b"jpeg")
        return {"ok": True}
    r = vf.extract_frames(str(video), strategy="fixed_fps", fps=1.0, max_frames=8,
                          probe={"ok": True, "duration": 30.0, "width": 640, "height": 360},
                          out_root=tmp_path / "f", runner=runner, selection=True)
    assert r.ok
    assert any("DEDUPE_NOT_APPLIED" in w for w in (r.warnings or []))
    assert r.params["dedupe_removed"] == 0


def test_merge_segments_writes_null_item_id_when_no_item():
    container.init()
    r = video_merge.merge_segments(
        container.db, None, "",
        [{"segment_no": 0, "start_s": 0, "end_s": 10, "local_text": "片段A"}])
    assert r["ok"] and r["version_id"] is None
    g = container.db.query("SELECT * FROM generations WHERE id=?",
                           (r["generation_id"],))[0]
    assert g["item_id"] is None


def test_ffmpeg_scan_args_cover_segment_window():
    a = fd._ffmpeg_scan_args("v.mp4", "keyframes", 0.4, 30.0, 60.0)
    assert "-ss" in a and "30.000" in a and "-t" in a and "30.000" in a


# ---------- 4. 前端契约 ----------

def test_frontend_finalize_contract():
    s = (WEB / "components/VideoTaskPanel.vue").read_text(encoding="utf-8")
    assert "生成最终视频描述（文本 LLM）" in s
    assert "finalizeProviderId" in s and "finalizeInstruction" in s
    assert "doFinalize" in s and "currentVideoText" in s
    assert "api.finalizeDescription" in s
    assert "finalize: finalize.value" in s
    assert "if (r.final_description)" in s
    assert "finalize_provider_id" in s and "finalize_instruction" in s
    c = (WEB / "api/client.ts").read_text(encoding="utf-8")
    assert "finalizeDescription" in c and "/api/videos/finalize-description" in c
