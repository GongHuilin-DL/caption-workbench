"""v34 契约锁：帧检测升级、用户自定义最大帧数、ORT EP 与 A/B 回归轴。

用户确认口径：
1. 允许 vision_models 装 scenedetect + opencv-python 并回填权威包清单；
2. 新策略「新增 + 旧策略保留」，界面可选；
3. ORT CPU/GPU EP 可选，GPU 不支持回退 CPU；
4. max_frames 是用户最终上限：候选 ≤ 它全取，> 才按首/中/尾+去重+跳过转场
   选到它；档位 8/10/12/14/16/18；OOM/offload 由用户调档位；
5. 帧选择质量 A/B 纳入 WP15 回归集，作为 draft→measured 证据之一；
   且 transnet_v2 权重按需下载，运行时不在线下载。
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import yaml
from fastapi.testclient import TestClient

from app.core.container import container
from app.core.paths import data_dir
from app.main import create_app
from app.services import frame_detection as fd
from app.services import regression
from app.services import video_frames as vf

ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / "web" / "src"
MODELS = ROOT / "models"


# ---------- 1. 策略与档位契约（旧策略保留、新增可选） ----------

def test_five_strategies_and_choices():
    assert vf.FRAME_STRATEGIES == ("fixed_fps", "keyframes", "scene_change",
                                   "scene_content", "scene_transnet")
    assert vf.MAX_FRAMES_CHOICES == (8, 10, 12, 14, 16, 18)
    assert vf.ORT_EPS == ("cpu", "cuda") and vf.DEFAULT_ORT_EP == "cpu"
    for p in sorted(MODELS.glob("*/manifest.yaml")):
        raw = yaml.safe_load(p.read_text(encoding="utf-8"))
        assert set(raw["video"]["strategies"]) == set(vf.FRAME_STRATEGIES), p


def test_tools_exposes_five_strategies_detectors_and_choices():
    with TestClient(create_app()) as c:
        t = c.get("/api/videos/tools").json()
    assert set(t["strategies"]) == set(vf.FRAME_STRATEGIES)
    assert set(t["strategy_info"]) == set(vf.FRAME_STRATEGIES)
    assert t["max_frames_choices"] == list(vf.MAX_FRAMES_CHOICES)
    assert t["ort_eps"] == list(vf.ORT_EPS)
    assert "首/中/尾" in t["selection_rule"] and "不与来源能力上限取 min" in t["selection_rule"]
    assert set(t["detectors"]) >= {"scenedetect", "cv2", "onnxruntime", "ort_weight"}
    assert t["defaults"]["ort_ep"] == "cpu"
    assert "PySceneDetect" in t["strategy_info"]["scene_content"]["vf"]
    assert "TransNetV2" in t["strategy_info"]["scene_transnet"]["vf"]


def test_old_three_strategies_still_build_ffmpeg_args():
    """旧策略行为保留（旧任务重跑按当时口径还原）。"""
    for s, frag in (("fixed_fps", "fps=1.0"), ("keyframes", "eq(pict_type,I)"),
                    ("scene_change", "gt(scene,0.4)")):
        a = vf.build_ffmpeg_args("v.mp4", Path(data_dir()) / "frames" / "x",
                                 strategy=s, fps=1.0, max_frames=8, max_pixels=401408)
        assert frag in a[a.index("-vf") + 1] and "showinfo" in a[a.index("-vf") + 1]


# ---------- 2. 候选选择：用户最终上限口径 ----------

def test_all_candidates_kept_when_under_max_frames():
    times, info = fd.select_frame_times([0.0, 1.0, 2.0, 3.0], 8)
    assert times == [0.0, 1.0, 2.0, 3.0]
    assert info["selection_rule"] == "all_candidates"
    assert info["candidate_count"] == 4


def test_candidates_over_max_use_head_middle_tail():
    cands = [round(i * 0.5, 3) for i in range(40)]   # 20 秒，40 候选
    times, info = fd.select_frame_times(cands, 12)
    assert len(times) == 12
    assert times[0] == cands[0] and times[-1] == cands[-1]   # 首/尾保留
    assert info["selection_rule"] == "head_middle_tail_dedupe"
    assert info["candidate_count"] == 40
    # 时序覆盖：相邻选中帧间隔大致均匀，不挤在开头
    gaps = [b - a for a, b in zip(times, times[1:])]
    assert max(gaps) < 3 * min(gaps)
    assert times[1] > 0.5 and times[-2] < cands[-1] - 0.5


def test_transitions_skipped_and_dedupe_is_structural():
    cands = [float(i) for i in range(20)]
    times, info = fd.select_frame_times(cands, 8, [(4.0, 6.0), (14.0, 16.0)])
    assert all(not (4.0 <= t <= 6.0 or 14.0 <= t <= 16.0) for t in times)
    assert info["skipped_transitions"] == 6
    assert info["dedupe_applied"] is False
    import numpy as np
    def fp(t, shape):
        return np.zeros(shape, dtype=float) + t
    times2, info2 = fd.select_frame_times(cands, 8, [(4.0, 6.0)], fp)
    assert info2["dedupe_applied"] is True
    assert len(times2) == 8


def test_expand_shot_candidates_covers_head_middle_tail():
    times, _ = fd.expand_shot_candidates([(0.0, 10.0), (10.0, 22.0)], fps=2.0)
    assert times[0] >= 0.05 and times[-1] <= 22.0 - 0.1
    assert 10.0 < times[-1] < 22.0
    assert len(times) > 4
    assert all(b - a >= fd.MIN_GAP_S - 1e-6 for a, b in zip(times, times[1:]))


# ---------- 3. ORT EP 与按需权重（运行时不触网） ----------

def test_ort_ep_fallback_is_structured():
    assert fd.resolve_ort_ep("cpu") == ("cpu", [])
    ep, w = fd.resolve_ort_ep("cuda", available=["CPUExecutionProvider"])
    assert ep == "cpu" and any("ORT_EP_FALLBACK" in x for x in w)
    ep2, w2 = fd.resolve_ort_ep("cuda", available=["CUDAExecutionProvider", "CPUExecutionProvider"],
                                session_factory=lambda p: (_ for _ in ()).throw(RuntimeError("no cuda")))
    assert ep2 == "cpu" and any("会话创建失败" in x for x in w2)
    ep3, w3 = fd.resolve_ort_ep("cuda", available=["CUDAExecutionProvider", "CPUExecutionProvider"])
    assert ep3 == "cuda" and w3 == []
    ep4, w4 = fd.resolve_ort_ep("weird")
    assert ep4 == "cpu" and any("ORT_EP_INVALID" in x for x in w4)


def test_missing_ort_weight_is_offline_error(monkeypatch, tmp_path):
    monkeypatch.setattr(fd, "ort_weight_path", lambda: tmp_path / "nope.onnx")
    c = fd.detect_candidates(strategy="scene_transnet", video="v.mp4",
                             probe={"ok": True, "duration": 10}, runner=lambda a: {"ok": True})
    assert c.error_code == "ORT_WEIGHTS_MISSING"
    assert "download_video_models.py --model transnet_v2" in c.error_message


def test_missing_detector_dependency_is_structured(monkeypatch):
    monkeypatch.setattr(fd, "has_module", lambda n: False)
    c = fd.detect_candidates(strategy="scene_content", video="v.mp4",
                             probe={"ok": True, "duration": 10})
    assert c.error_code == "DETECTOR_UNAVAILABLE"
    assert "scenedetect" in c.error_message


def test_detector_injection_returns_detector_pts(tmp_path):
    """注入式检测器：验证新策略不依赖真机包即可走通契约。"""
    shots = [(0.0, 5.0), (5.0, 12.0), (12.0, 20.0)]
    c = fd.detect_candidates(strategy="scene_content", video="v.mp4",
                             probe={"ok": True, "duration": 20},
                             detector=lambda v, s, e: (shots, [(4.8, 5.2)]))
    assert c.ok and c.ts_source == "detector_pts"
    assert c.detector == "scenedetect_adaptive+threshold"
    assert len(c.times) > 3 and [(a, b) for a, b in c.transitions] == [(4.8, 5.2)]


def test_ffmpeg_scan_args_and_pts_parse():
    a = fd._ffmpeg_scan_args("v.mp4", "keyframes", 0.4, None, None)
    assert "eq(pict_type,I)" in " ".join(a) and "showinfo" in " ".join(a)
    assert "-f" in a and "null" in a
    assert fd._parse_pts("n:0 pts_time:1.5\nn:1 pts_time:3.75\n") == [1.5, 3.75]


# ---------- 4. extract_frames(selection=True) 全链路 ----------

def test_selection_path_fixed_fps_uses_user_max_frames_12(tmp_path):
    container.init(tmp_path)
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"fake")
    out_root = tmp_path / "frames"
    seen = {}

    def runner(args):
        seen["args"] = args
        out = Path(args[-1]).parent
        out.mkdir(parents=True, exist_ok=True)
        expr = args[args.index("-vf") + 1]
        n = int(args[args.index("-frames:v") + 1])
        for i in range(1, n + 1):
            (out / f"frame_{i:03d}.jpg").write_bytes(b"\xff\xd8\xff\xd9")
        return {"ok": True, "stderr": "", "expr": expr}

    r = vf.extract_frames(str(video), strategy="fixed_fps", fps=1.0,
                          max_frames=12, max_pixels=401408,
                          probe={"ok": True, "duration": 30.0, "width": 1280, "height": 720},
                          out_root=out_root, runner=runner, selection=True,
                          db=container.db, item_id="it-1")
    assert r.ok and len(r.frames) == 12
    assert int(seen["args"][seen["args"].index("-frames:v") + 1]) == 12
    assert "between(t," in seen["args"][seen["args"].index("-vf") + 1]
    assert r.params["max_frames"] == 12 and r.params["selection"] is True
    assert r.params["candidate_count"] == 31
    assert r.params["selection_rule"] == "head_middle_tail_dedupe"
    assert r.params["ts_source"] == "detector_pts"
    assert any("CANDIDATES_TRUNCATED" in w for w in (r.warnings or []))
    assert any("MAX_FRAMES_OVER_8" in w for w in (r.warnings or []))
    # 覆盖整段：最后一帧接近视频末尾，不是前 12 帧全挤在开头
    assert r.frames[-1].ts > 20
    payload = json.loads(vf.extract_payload(r))
    assert payload["params"]["max_frames"] == 12


def test_selection_path_all_candidates_when_under_limit(tmp_path):
    video = tmp_path / "v.mp4"
    video.write_bytes(b"fake")

    def runner(args):
        out = Path(args[-1]).parent
        out.mkdir(parents=True, exist_ok=True)
        for i in range(1, int(args[args.index("-frames:v") + 1]) + 1):
            (out / f"frame_{i:03d}.jpg").write_bytes(b"jpeg")
        return {"ok": True}

    r = vf.extract_frames(str(video), strategy="fixed_fps", fps=1.0, max_frames=18,
                          probe={"ok": True, "duration": 5.0, "width": 640, "height": 360},
                          out_root=tmp_path / "f", runner=runner, selection=True)
    assert r.ok and len(r.frames) == 6           # 候选 6 ≤ 18，全部保留
    assert r.params["selection_rule"] == "all_candidates"
    assert not any("CANDIDATES_TRUNCATED" in w for w in (r.warnings or []))


def test_selection_path_structured_failure_does_not_silently_pass(tmp_path, monkeypatch):
    monkeypatch.setattr(fd, "ort_weight_path", lambda: tmp_path / "missing.onnx")
    video = tmp_path / "v.mp4"
    video.write_bytes(b"fake")
    r = vf.extract_frames(str(video), strategy="scene_transnet", max_frames=8,
                          probe={"ok": True, "duration": 10, "width": 640, "height": 360},
                          out_root=tmp_path / "f", selection=True,
                          runner=lambda a: {"ok": True})
    assert not r.ok and r.error_code == "ORT_WEIGHTS_MISSING"


def test_legacy_path_unchanged_when_selection_false(tmp_path):
    """selection=False 保持 v21~v33 原路径，旧任务重跑口径逐字节兼容。"""
    video = tmp_path / "v.mp4"
    video.write_bytes(b"fake")

    def runner(args):
        out = Path(args[-1]).parent
        out.mkdir(parents=True, exist_ok=True)
        for i in range(1, 4):
            (out / f"frame_{i:03d}.jpg").write_bytes(b"jpeg")
        return {"ok": True}

    r = vf.extract_frames(str(video), strategy="fixed_fps", max_frames=8,
                          probe={"ok": True, "width": 640, "height": 360},
                          out_root=tmp_path / "f", runner=runner)
    assert r.ok and [f.ts for f in r.frames] == [0.0, 1.0, 2.0]
    assert r.params["selection"] is False
    assert "candidate_count" not in r.params


# ---------- 5. 三条路线都不做能力上限降档 ----------

def test_provider_vision_no_capability_cap_on_max_frames(monkeypatch):
    """API 路线：max_frames 不再被 capabilities.max_frames / DEFAULT_MAX_FRAMES 截断。"""
    import app.services.provider_vision as pv
    captured = {}

    def fake_extract(video, **kw):
        captured.update(kw)
        return vf.ExtractResult(True, [vf.Frame(1, "f.jpg", 0.0, "fixed_fps")],
                                kw.get("strategy", "fixed_fps"), {})

    monkeypatch.setattr(pv.video_frames, "extract_frames", fake_extract)
    monkeypatch.setattr(pv, "load_images", lambda paths, settings: ([], None))
    monkeypatch.setattr(pv, "_roots", lambda settings: [Path("/tmp")])
    monkeypatch.setattr(pv.model_sources, "resolve", lambda *a, **k: {
        "source_kind": "ollama", "model_id": "qwen3-vl:4b",
        "capabilities": {"max_frames": 8, "vision_image": True},
        "provider_id": None, "adapter": "ollama"})
    # 只需验证抽帧参数；后续 adapter 调用用 stub registry 提前终止
    class _Reg:
        def get(self, pid): return None
    try:
        pv.run_vision(container.db, _Reg(), source_id="ollama:qwen3-vl:4b",
                      video_path="/tmp/v.mp4", extract={"max_frames": 18, "ort_ep": "cpu"},
                      settings={})
    except Exception:
        pass
    assert captured["max_frames"] == 18
    assert captured["selection"] is True and captured["ort_ep"] == "cpu"


def test_download_script_registers_transnet_v2_offline():
    script = ROOT / "scripts" / "download_video_models.py"
    out = subprocess.run([sys.executable, str(script), "--list"],
                         capture_output=True, text=True, check=True)
    data = json.loads(out.stdout)
    t = next(x for x in data["catalog"] if x["id"] == "transnet_v2")
    assert t["backend"].startswith("onnxruntime") and t["mmproj_required"] is False
    assert "按需下载" in t["note"] and "绝不在线下载" in t["note"]
    dry = subprocess.run([sys.executable, str(script), "--model", "transnet_v2",
                          "--dry-run"], capture_output=True, text=True, check=True)
    assert "transnet_v2" in dry.stdout and "endpoint" in dry.stdout
    assert "huggingface_hub" not in dry.stderr


# ---------- 6. WP26 A/B 回归轴与前端契约 ----------

def test_frame_ab_spec_is_evidence_not_measured():
    spec = regression.FRAME_AB_SPEC
    assert set(spec["strategies"]) == set(vf.FRAME_STRATEGIES)
    assert spec["max_frames_choices"] == vf.MAX_FRAMES_CHOICES
    assert set(spec["metrics"]) == {"information_coverage", "redundancy",
                                    "temporal_omission"}
    assert spec["status"] == "spec_only" and spec["measured"] is False
    container.init()
    r = regression.report(container.db)
    assert r["status"] == "draft" and r["unmeasured_items"] == 6
    assert r["summary"]["frame_ab"]["measured"] is False
    assert "帧选择质量 A/B" in r["report_md"]


def test_frontend_contract_for_strategies_choices_and_ort_ep():
    s = (WEB / "components/VideoTaskPanel.vue").read_text(encoding="utf-8")
    for v in ("scene_content", "scene_transnet", "fixed_fps", "keyframes", "scene_change"):
        assert f"'{v}'" in s
    assert "maxFramesChoices" in s and "[8, 10, 12, 14, 16, 18]" in s
    assert "ortEpChoices" in s and "opts.ort_ep" in s
    assert "download_video_models.py --model transnet_v2" in s
    assert "候选帧不足时全部保留" in s
    assert "toolsInfo?.detectors" in s
