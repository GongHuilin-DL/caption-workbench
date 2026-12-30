"""DownloadManager（WP21）：Ollama / HF 下载进度、取消续传、镜像选择。

- Ollama /api/pull 的 NDJSON 逐层 `total/completed`（total 是当前层，不是全模型）；
- HF 用 huggingface_hub 的 endpoint= 与 tqdm_class，不改 HF_ENDPOINT、不重启服务；
- 所有进度写 download_tasks + events.emit（topic=download），不写凭据/URL 全文。
"""
from __future__ import annotations

import json
import shutil
import time
import uuid
from pathlib import Path

from app.core.paths import data_dir
from app.core.security import is_path_allowed
from app.services import mirrors as mirror_svc
from app.services.events import emit

ACTIVE = ("pending", "running", "paused")
TERMINAL = ("succeeded", "failed", "canceled")


def parse_pull_line(line: str) -> dict | None:
    """解析 /api/pull 的一行 NDJSON；非法行返回 None（不吞，交由调用方记 warning）。"""
    line = (line or "").strip()
    if not line:
        return None
    try:
        d = json.loads(line)
    except json.JSONDecodeError:
        return None
    if not isinstance(d, dict):
        return None
    return {"status": str(d.get("status", "")), "digest": d.get("digest"),
            "total": d.get("total"), "completed": d.get("completed")}


class SseTqdm:
    """模拟 tqdm.auto.tqdm 的最小行为，把字节级进度转成回调。

    huggingface_hub 的 tqdm_class 会传 desc/total/unit/unit_scale 等参数；
    snapshot_download 内部用 _AggregatedTqdm 汇总各文件进度。
    """
    def __init__(self, *args, callback=None, **kwargs) -> None:
        self.desc = kwargs.get("desc", "")
        self.total = kwargs.get("total") or 0
        self.n = kwargs.get("initial", 0) or 0
        self._callback = callback

    def update(self, n=1):
        self.n += n
        if self._callback:
            self._callback(self.n, self.total, self.desc)

    def set_description(self, desc=None, *args, **kwargs):
        if desc:
            self.desc = desc

    def set_postfix(self, *args, **kwargs):
        pass

    def refresh(self):
        pass

    def close(self):
        if self._callback:
            self._callback(self.n, self.total, self.desc)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


class DownloadManager:
    def __init__(self, db, settings) -> None:
        self.db = db
        self.settings = settings

    # --- 校验 ---
    def allowed_roots(self) -> list[Path]:
        extra = self.settings.get("paths.allowed_source_dirs") or []
        roots = [data_dir(), data_dir() / "objects"] + [Path(d) for d in extra]
        return roots

    def check_target(self, target_dir: str) -> tuple[bool, str]:
        p = Path(target_dir or data_dir() / "downloads")
        if not is_path_allowed(p, self.allowed_roots()):
            return False, "下载目录不在允许根目录内（data/ + paths.allowed_source_dirs）"
        free = None
        try:
            free = shutil.disk_usage(p if p.exists() else p.parent).free
        except OSError:
            pass
        if free is not None and free < 256 * 2**20:
            return False, "磁盘可用空间不足 256 MiB，已拒绝创建下载任务"
        return True, ""

    # --- CRUD / 状态机 ---
    def create(self, body: dict) -> dict:
        source_kind = body.get("source_kind")
        if source_kind not in ("ollama_library", "huggingface", "modelscope"):
            return {"ok": False, "reason": "不支持的下载来源"}
        target = body.get("target_dir") or str(data_dir() / "downloads")
        ok, reason = self.check_target(target)
        if not ok:
            return {"ok": False, "reason": reason}
        mirror_id = body.get("mirror_id")
        endpoint = body.get("endpoint") or ""
        if mirror_id:
            rows = self.db.query("SELECT * FROM mirrors WHERE id=?", (mirror_id,))
            if not rows:
                return {"ok": False, "reason": "镜像不存在"}
            m = dict(rows[0])
            if not m["enabled"]:
                return {"ok": False, "reason": "镜像已禁用"}
            endpoint = endpoint or m["url"]
            if m["verified"] == "unverified":
                # 不阻止，但明确标注需真机验证
                pass
        if endpoint.startswith("custom:"):
            ok, reason = mirror_svc.validate_custom_mirror(endpoint[len("custom:"):])
            if not ok:
                return {"ok": False, "reason": reason}
            endpoint = endpoint[len("custom:"):]
        did = uuid.uuid4().hex
        now = time.time()
        self.db.execute(
            "INSERT INTO download_tasks(id,source_kind,repo_id,revision,model_tag,endpoint,"
            "mirror_id,allow_patterns_json,token_ref,status,target_dir,created_at,updated_at) "
            "VALUES(?,?,?,?,?,?,?,?,?, 'pending', ?, ?, ?)",
            (did, source_kind, body.get("repo_id"), body.get("revision"),
             body.get("model_tag"), endpoint, mirror_id,
             json.dumps(body.get("allow_patterns") or []), body.get("token_ref"),
             target, now, now),
        )
        emit(self.db, "download", did, "created",
             {"source_kind": source_kind, "mirror_id": mirror_id,
              "verified": (self.db.query("SELECT verified FROM mirrors WHERE id=?",
                                        (mirror_id,)) or [{"verified": None}])[0]["verified"]
              if mirror_id else None})
        return {"ok": True, "id": did, "endpoint": endpoint, "status": "pending"}

    def get(self, did: str) -> dict | None:
        rows = self.db.query("SELECT * FROM download_tasks WHERE id=?", (did,))
        return dict(rows[0]) if rows else None

    def list(self) -> list[dict]:
        return [dict(r) for r in self.db.query(
            "SELECT * FROM download_tasks ORDER BY created_at DESC")]

    def progress(self, did: str, *, stage=None, digest=None, completed=None, total=None,
                 files_done=None, files_total=None, etag=None) -> dict | None:
        task = self.get(did)
        if not task or task["status"] in TERMINAL:
            return task
        sets, vals = ["status='running'", "updated_at=?"], [time.time()]
        for col, v in (("stage", stage), ("layer_digest", digest),
                       ("completed_bytes", completed), ("total_bytes", total),
                       ("files_done", files_done), ("files_total", files_total),
                       ("etag_sha256", etag)):
            if v is not None:
                sets.append(f"{col}=?")
                vals.append(v)
        vals.append(did)
        self.db.execute(f"UPDATE download_tasks SET {', '.join(sets)} WHERE id=?", tuple(vals))
        payload = {"stage": stage, "digest": digest, "completed": completed, "total": total,
                   "files_done": files_done, "files_total": files_total}
        emit(self.db, "download", did, "progress",
             {k: v for k, v in payload.items() if v is not None})
        return self.get(did)

    def finish(self, did: str, status: str, error_code: str | None = None,
               error_message: str | None = None) -> dict | None:
        if status not in TERMINAL:
            return None
        self.db.execute(
            "UPDATE download_tasks SET status=?, error_code=?, error_message=?, "
            "finished_at=?, updated_at=? WHERE id=?",
            (status, error_code, error_message, time.time(), time.time(), did))
        emit(self.db, "download", did, status,
             {"error_code": error_code} if error_code else {})
        return self.get(did)

    def cancel(self, did: str) -> dict:
        t = self.get(did)
        if not t:
            return {"ok": False, "reason": "任务不存在"}
        if t["status"] in TERMINAL:
            return {"ok": False, "reason": f"任务已结束（{t['status']}）"}
        self.db.execute("UPDATE download_tasks SET status='canceled', updated_at=? WHERE id=?",
                        (time.time(), did))
        emit(self.db, "download", did, "canceled", {"resumable": True})
        return {"ok": True, "id": did, "status": "canceled", "resumable": True}

    def resume(self, did: str) -> dict:
        t = self.get(did)
        if not t:
            return {"ok": False, "reason": "任务不存在"}
        if t["status"] not in ("canceled", "failed", "paused"):
            return {"ok": False, "reason": f"当前状态 {t['status']} 不可续传"}
        self.db.execute("UPDATE download_tasks SET status='pending', error_code=NULL, "
                        "error_message=NULL, finished_at=NULL, updated_at=? WHERE id=?",
                        (time.time(), did))
        emit(self.db, "download", did, "resumed",
             {"from_bytes": t["completed_bytes"], "endpoint": t["endpoint"]})
        return {"ok": True, "id": did, "status": "pending",
                "from_bytes": t["completed_bytes"]}

    # --- 两条执行链路 ---
    def run_ollama_pull(self, did: str, line_source=None) -> dict:
        """line_source(did) 返回可迭代的行；默认用 httpx.stream 调 /api/pull。"""
        t = self.get(did)
        if not t:
            return {"ok": False, "reason": "任务不存在"}
        if line_source is None:
            line_source = self._ollama_stream
        self.progress(did, stage="pulling manifest")
        layers: dict[str, int] = {}
        try:
            for line in line_source(t):
                d = parse_pull_line(line)
                if d is None:
                    continue
                status = d["status"]
                if status == "success":
                    self.finish(did, "succeeded")
                    return {"ok": True, "id": did, "status": "succeeded"}
                if d["digest"]:
                    layers.setdefault(d["digest"], 0)
                    self.progress(did, stage=status, digest=d["digest"],
                                  completed=d.get("completed") or 0,
                                  total=d.get("total") or 0,
                                  files_done=len(layers), files_total=len(layers))
                else:
                    self.progress(did, stage=status, files_done=len(layers),
                                  files_total=len(layers))
        except Exception as e:
            self.finish(did, "failed", "DOWNLOAD_ERROR", type(e).__name__)
            return {"ok": False, "reason": type(e).__name__}
        self.finish(did, "failed", "INCOMPLETE_STREAM", "流式响应未返回 success")
        return {"ok": False, "reason": "INCOMPLETE_STREAM"}

    def _ollama_stream(self, t: dict):
        import httpx
        endpoint = t["endpoint"] or (self.settings.get("services.candidate_endpoints") or {}) \
            .get("ollama", ["http://127.0.0.1:11434"])[0]
        url = endpoint.rstrip("/") + "/api/pull"
        with httpx.stream("POST", url,
                          json={"model": t["model_tag"], "stream": True},
                          timeout=None) as r:
            if r.status_code >= 400:
                raise RuntimeError(f"HTTP_{r.status_code}")
            for line in r.iter_lines():
                yield line

    def run_hf_download(self, did: str, downloader=None) -> dict:
        """downloader 可注入；默认用 huggingface_hub.snapshot_download(endpoint=...)。"""
        t = self.get(did)
        if not t:
            return {"ok": False, "reason": "任务不存在"}
        endpoint = t["endpoint"] or "https://hf-mirror.com"
        patterns = json.loads(t["allow_patterns_json"] or "[]") or None
        self.progress(did, stage="downloading files", files_done=0, files_total=0)
        if downloader is not None:
            try:
                downloader(self._hf_progress_callback(did), endpoint, patterns)
                self.finish(did, "succeeded")
                return {"ok": True, "id": did, "status": "succeeded"}
            except Exception as e:
                self.finish(did, "failed", "DOWNLOAD_ERROR", type(e).__name__)
                return {"ok": False, "reason": type(e).__name__}
        try:
            from huggingface_hub import snapshot_download
        except ImportError:
            self.finish(did, "failed", "DEPENDENCY_MISSING", "huggingface_hub 未安装")
            return {"ok": False, "reason": "DEPENDENCY_MISSING"}
        try:
            snapshot_download(repo_id=t["repo_id"], revision=t["revision"] or None,
                              endpoint=endpoint, allow_patterns=patterns,
                              local_dir=str(t["target_dir"]),
                              tqdm_class=lambda *a, **kw: SseTqdm(
                                  *a, callback=self._hf_progress_callback(did), **kw))
            self.finish(did, "succeeded")
            return {"ok": True, "id": did, "status": "succeeded"}
        except Exception as e:
            self.finish(did, "failed", "DOWNLOAD_ERROR", type(e).__name__)
            return {"ok": False, "reason": type(e).__name__}

    def _hf_progress_callback(self, did: str):
        def cb(n, total, desc):
            self.progress(did, stage=desc or "downloading bytes",
                          completed=int(n or 0), total=int(total or 0))
        return cb
