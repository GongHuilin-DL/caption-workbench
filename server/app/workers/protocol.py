"""Worker 协议 v1：JSONL over stdio。

帧规则：每行一个完整 JSON 对象（UTF-8）；信封
  {"v": 1, "type": "...", "id": <correlation|null>, "ts": <float>, "payload": {...}}
主版本号不同即不兼容。本模块只依赖标准库。
"""
from __future__ import annotations

import json
import time

PROTOCOL_VERSION = 1

# 主服务 → Worker
MSG_HELLO = "hello"
MSG_LOAD = "load"
MSG_INFER = "infer"
MSG_CANCEL = "cancel"
MSG_UNLOAD = "unload"
MSG_PING = "ping"
MSG_SHUTDOWN = "shutdown"

# Worker → 主服务
MSG_HELLO_ACK = "hello_ack"
MSG_READY = "ready"
MSG_PROGRESS = "progress"
MSG_RESULT = "result"
MSG_ERROR = "error"
MSG_HEARTBEAT = "heartbeat"
MSG_LOG = "log"
MSG_BYE = "bye"

# 错误码（ERR_WORKER_DEAD / ERR_INTERRUPTED 为主服务侧入库使用的协议外码）
ERR_OOM = "OOM"
ERR_LOAD_FAILED = "LOAD_FAILED"
ERR_INVALID_INPUT = "INVALID_INPUT"
ERR_TIMEOUT = "TIMEOUT"
ERR_CANCELLED = "CANCELLED"
ERR_INTERNAL = "INTERNAL"
ERR_WORKER_DEAD = "WORKER_DEAD"
ERR_INTERRUPTED = "INTERRUPTED"


def now_ts() -> float:
    return time.time()


def encode_message(msg_type: str, payload: dict | None = None, msg_id: str | None = None) -> str:
    envelope = {
        "v": PROTOCOL_VERSION,
        "type": msg_type,
        "id": msg_id,
        "ts": now_ts(),
        "payload": payload or {},
    }
    return json.dumps(envelope, ensure_ascii=False)


def decode_message(line: str) -> dict:
    env = json.loads(line)
    if not isinstance(env, dict):
        raise ProtocolError("envelope must be an object")
    if env.get("v") != PROTOCOL_VERSION:
        raise ProtocolError(f"protocol version mismatch: {env.get('v')!r}")
    if not isinstance(env.get("type"), str) or not env["type"]:
        raise ProtocolError("missing 'type'")
    if not isinstance(env.get("payload"), dict):
        raise ProtocolError("'payload' must be an object")
    env.setdefault("id", None)
    env.setdefault("ts", now_ts())
    return env


class ProtocolError(Exception):
    pass
