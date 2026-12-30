import pytest

from app.workers import protocol as P


def test_roundtrip():
    line = P.encode_message(P.MSG_INFER, {"request_id": "r1", "batch": 2}, "mid")
    env = P.decode_message(line)
    assert env["v"] == P.PROTOCOL_VERSION
    assert env["type"] == P.MSG_INFER
    assert env["payload"]["batch"] == 2
    assert "\n" not in line


def test_version_mismatch():
    with pytest.raises(P.ProtocolError):
        P.decode_message('{"v": 2, "type": "hello", "payload": {}}')


def test_missing_type():
    with pytest.raises(P.ProtocolError):
        P.decode_message('{"v": 1, "payload": {}}')


def test_payload_must_be_object():
    with pytest.raises(P.ProtocolError):
        P.decode_message('{"v": 1, "type": "hello", "payload": 3}')


def test_error_codes_present():
    # F19 修复：常量带 ERR_ 前缀
    for c in ("OOM", "LOAD_FAILED", "INVALID_INPUT", "TIMEOUT", "CANCELLED", "INTERNAL"):
        assert hasattr(P, "ERR_" + c)
