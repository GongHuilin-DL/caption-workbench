"""v5 主动加固回归：调用签名兼容、上传限额、events 保留清理。"""
import io
import json
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "models"))

import compat.transformers_compat as tc  # noqa: E402

from app.core.container import container  # noqa: E402
from app.main import create_app  # noqa: E402
from app.services.events import emit, prune_events, retention_rows  # noqa: E402
from app.services.files import UploadTooLarge, store_upload  # noqa: E402

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 64


# ---------- apply_chat_template_text ----------

class _Proc:
    def __init__(self, out, accept_tokenize=True, tokenizer=None):
        self.out = out
        self.accept_tokenize = accept_tokenize
        self.tokenizer = tokenizer
        self.calls = []

    def apply_chat_template(self, conv, **kw):
        if not self.accept_tokenize:
            kw.pop("tokenize", None)
        self.calls.append(kw)
        if "tokenize" not in kw and self.accept_tokenize:
            raise TypeError("unexpected")
        return self.out

    def batch_decode(self, ids, **kw):
        return ["decoded"]


def test_chat_template_plain_str():
    p = _Proc("hello prompt")
    assert tc.apply_chat_template_text(p, []) == "hello prompt"
    assert p.calls[0]["tokenize"] is False


def test_chat_template_list_of_str():
    assert tc.apply_chat_template_text(_Proc(["hello", "world"]), []) == "hello"


def test_chat_template_batch_encoding_fallback():
    class Enc:
        input_ids = [1, 2, 3]

    assert tc.apply_chat_template_text(_Proc(Enc()), []) == "decoded"


def test_chat_template_processor_without_tokenize_kw():
    p = _Proc("ok", accept_tokenize=False)
    p.apply_chat_template = lambda conv, **kw: "ok"
    assert tc.apply_chat_template_text(p, []) == "ok"


def test_chat_template_undecodable_raises():
    class Bare:
        pass

    class BareProc:
        def apply_chat_template(self, conv, **kw):
            return Bare()

    with pytest.raises(RuntimeError) as ei:
        tc.apply_chat_template_text(BareProc(), [])
    assert "非文本" in str(ei.value)


# ---------- Florence processor 调用/解码 ----------

def test_florence_prepare_inputs_first_attempt():
    class P:
        def __call__(self, **kw):
            return {"ok": kw}

    out = tc.florence_prepare_inputs(P(), "<CAPTION>", "IMG")
    assert out["ok"]["text"] == "<CAPTION>" and out["ok"]["images"] == "IMG"


def test_florence_prepare_inputs_falls_back_on_typeerror():
    calls = []

    class P:
        def __call__(self, **kw):
            calls.append(kw)
            if not isinstance(kw.get("text"), list):
                raise TypeError("text must be a list")
            return {"ok": True}

    assert tc.florence_prepare_inputs(P(), "T", "I") == {"ok": True}
    assert len(calls) == 2 and calls[1]["text"] == ["T"]


def test_florence_prepare_inputs_does_not_mask_real_errors():
    class P:
        def __call__(self, **kw):
            raise ValueError("real model error")

    with pytest.raises(ValueError, match="real model error"):
        tc.florence_prepare_inputs(P(), "T", "I")


def test_florence_prepare_inputs_all_signatures_fail_reports():
    class P:
        def __call__(self, **kw):
            raise TypeError("nope")

    with pytest.raises(RuntimeError) as ei:
        tc.florence_prepare_inputs(P(), "T", "I")
    assert "调用失败" in str(ei.value) and "nope" in str(ei.value)


def test_florence_decode_via_processor():
    class P:
        def batch_decode(self, ids, **kw):
            return ["  a caption  "]

    assert tc.florence_decode(P(), [1]) == "a caption"


def test_florence_decode_via_tokenizer():
    class Tok:
        def batch_decode(self, ids, **kw):
            return ["via tokenizer"]

    class P:
        tokenizer = Tok()

    assert tc.florence_decode(P(), [1]) == "via tokenizer"


def test_florence_decode_missing_raises():
    with pytest.raises(RuntimeError):
        tc.florence_decode(object(), [1])


# ---------- 上传限额 ----------

def test_store_upload_size_limit_no_part_left(tmp_path, monkeypatch):
    monkeypatch.setenv("CW_DATA_DIR", str(tmp_path))
    with pytest.raises(UploadTooLarge) as ei:
        store_upload(io.BytesIO(b"x" * 100), "big.png", max_bytes=10)
    assert "上限" in str(ei.value)
    parts = list((tmp_path / "objects" / ".tmp").glob("*.part"))
    assert parts == []


def test_store_upload_under_limit_ok(tmp_path, monkeypatch):
    monkeypatch.setenv("CW_DATA_DIR", str(tmp_path))
    r = store_upload(io.BytesIO(PNG), "a.png", max_bytes=1024)
    assert r["size"] == len(PNG)
    assert Path(r["path"]).is_file()


def test_upload_api_rejects_too_many_files(tmp_path, monkeypatch):
    monkeypatch.setenv("CW_DATA_DIR", str(tmp_path))
    with TestClient(create_app()) as c:
        container.settings.update({"uploads": {"max_files": 1}})
        r = c.post("/api/uploads", files=[
            ("files", ("a.png", PNG, "image/png")),
            ("files", ("b.png", PNG + b"1", "image/png")),
        ])
        assert r.status_code == 413 and "最多上传" in r.json()["detail"]


def test_upload_api_rejects_oversized_file(tmp_path, monkeypatch):
    monkeypatch.setenv("CW_DATA_DIR", str(tmp_path))
    with TestClient(create_app()) as c:
        container.settings.update({"uploads": {"max_file_mb": 0.00001}})
        r = c.post("/api/uploads", files=[("files", ("a.png", PNG, "image/png"))])
        assert r.status_code == 413 and "上限" in r.json()["detail"]


def test_upload_settings_exist():
    container.init()
    s = container.settings
    assert s.get("uploads.max_file_mb") == 50
    assert s.get("uploads.max_files") == 200   # v17：单次上限放宽，前端自动分片
    assert s.get("system.event_retention") == 5000


# ---------- events 保留清理 ----------

def test_prune_events_keeps_recent_and_continues_id():
    container.init()
    db = container.db
    for i in range(30):
        emit(db, "task", None, "ping", {"i": i})
    deleted = prune_events(db, keep=5)
    assert deleted == 25
    rows = db.query("SELECT id, data_json FROM events ORDER BY id")
    assert len(rows) == 5
    assert [json.loads(r["data_json"])["i"] for r in rows] == [25, 26, 27, 28, 29]
    # 自增 id 不重置，SSE since_id 续传语义保持
    emit(db, "task", None, "ping", {"i": 30})
    assert db.query("SELECT MAX(id) AS m FROM events")[0]["m"] == rows[-1]["id"] + 1


def test_prune_events_noop_when_under_limit():
    container.init()
    db = container.db
    emit(db, "task", None, "ping", {})
    assert prune_events(db, keep=1000) == 0


def test_retention_rows_reads_settings(monkeypatch):
    container.init()
    db = container.db
    container.settings.update({"system": {"event_retention": 123}})
    assert retention_rows(db) == 123
