"""WSL Ubuntu 本机安装检测与受控启停（用户新增需求 2）。

与 local_services.py 的区别（重要，别混）：
- local_services 只按**可配置 HTTP 端点**探测；Win11 侧 Ollama / llama-server
  走 127.0.0.1（WSL2 的 localhostForwarding 或 host 网关），只读、不管理进程；
- 本模块探测**WSL Ubuntu 本机**是否安装 ollama / llama.cpp 二进制、版本、
  是否运行、监听端口；在 `managed` 模式下允许受控启动/停止 **WSL 自己的**
  进程（硬边界仍然成立：不启停 Windows exe、不读 stdout、不代改 Win 侧环境变量）。

安全：不接受任意命令；命令由 kind 生成 + 白名单参数；模型路径过路径白名单；
`runner` 可注入，沙盒契约回归不真的拉起进程。
"""
from __future__ import annotations

import json
import os
import shlex
import shutil
import signal
import socket
import subprocess
import time
from pathlib import Path

from app.core.paths import data_dir
from app.core.security import is_path_allowed
from app.services import runtime_context

OLLAMA_NAMES = ("ollama",)
LLAMA_NAMES = ("llama-server", "llama-cli", "server")
COMMON_PATHS = {
    "ollama": ["/usr/local/bin/ollama", "/usr/bin/ollama", "/bin/ollama",
               "~/.local/bin/ollama", "~/.ollama/bin/ollama"],
    "llama_cpp": ["/usr/local/bin/llama-server", "/usr/bin/llama-server",
                  "~/llama.cpp/build/bin/llama-server",
                  "~/llama.cpp/build/bin/server",
                  "~/.local/bin/llama-server"],
}
PORTS = {"ollama": 11434, "llama_cpp": 8080}
BOUNDARY = ("仅探测当前运行环境的 PATH 与本机回环：Windows 就探 Windows，"
            "Linux（含 WSL Ubuntu）就探 Linux；把可执行文件目录加入 PATH 即可检测到。"
            "managed 模式可受控启停本环境自身进程，不管理其它系统的进程")


def _expand(p: str) -> Path:
    return Path(os.path.expanduser(p))


def _port_open(port: int, host: str = "127.0.0.1", timeout: float = 0.25) -> bool:
    """只探测本机回环，不扫描内网。"""
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def _version(binary: Path, kind: str, runner=None) -> str:
    args = [str(binary), "--version"] if kind == "ollama" else [str(binary), "--version"]
    try:
        if runner is not None:
            out = runner(args)
        else:
            p = subprocess.run(args, capture_output=True, text=True, timeout=4)
            out = (p.stdout or p.stderr or "") if p.returncode == 0 else ""
        return (out or "").strip().splitlines()[0][:120] if out else ""
    except (OSError, subprocess.SubprocessError, IndexError):
        return ""


def _probe_path(raw: str, names: tuple[str, ...]) -> Path | None:
    """解析一条候选路径：可执行文件全路径，或可执行文件所在目录。"""
    p = _expand(raw)
    if p.is_file() and os.access(p, os.X_OK):
        return p
    if p.is_dir():
        for name in names:
            q = p / name
            if q.is_file() and os.access(q, os.X_OK):
                return q
    return None


def _find_binary(kind: str, extra_paths: list[str] | None = None) -> Path | None:
    """查找顺序（v29）：显式配置 > 当前运行环境 PATH > 常见固定路径。

    用户在设置里填的 `services.local_probe.custom_paths` 是显式选择，
    必须优先于 PATH 里偶然存在的同名二进制（例如 /snap/bin/ollama），
    否则「非标路径」配了也不生效。
    """
    names = OLLAMA_NAMES if kind == "ollama" else LLAMA_NAMES
    for raw in (extra_paths or []):
        hit = _probe_path(raw, names)
        if hit:
            return hit
    for name in names:
        hit = shutil.which(name)
        if hit:
            return Path(hit)
    for raw in COMMON_PATHS[kind]:
        hit = _probe_path(raw, names)
        if hit:
            return hit
    return None


def _start_command(kind: str, binary: Path, model_path: str | None = None,
                   port: int | None = None) -> str:
    if kind == "ollama":
        return f"{shlex.quote(str(binary))} serve"
    port = port or PORTS["llama_cpp"]
    base = f"{shlex.quote(str(binary))} --host 127.0.0.1 --port {int(port)}"
    if model_path:
        base += f" -m {shlex.quote(model_path)}"
    return base


def detect_installs(settings, db, *, runner=None, extra_paths: dict | None = None) -> dict:
    """探测 WSL Ubuntu 本机安装态并落表；失败标 degraded，不抛异常。"""
    cfg = settings.get("services.local_probe") or {}
    enabled = bool(cfg.get("enabled", True))
    now = time.time()
    ctx = runtime_context.runtime()
    out: list[dict] = []
    if not enabled:
        return {"enabled": False, "items": [], "boundary": BOUNDARY,
                "runtime": ctx, "note": "本机安装探测已在设置中关闭"}
    for kind in ("ollama", "llama_cpp"):
        custom = (extra_paths or {}).get(kind) or cfg.get("custom_paths", {}).get(kind) or []
        binary = _find_binary(kind, list(custom))
        port = PORTS[kind]
        running = _port_open(port)
        version = _version(binary, kind, runner=runner) if binary else ""
        endpoint = f"http://127.0.0.1:{port}"
        health = "running" if running else ("installed" if binary else "not_installed")
        start_cmd = _start_command(kind, binary) if binary else None
        note = (f"当前运行环境 {ctx['label']} 已安装且端口在监听（可切 managed 接管 HTTP 能力）" if running else
                f"当前运行环境 {ctx['label']} 已安装但未运行；可在 managed 模式受控启动" if binary else
                f"当前运行环境 {ctx['label']} 的 PATH 未检测到二进制；{ctx['path_hint']}")
        row = {
            "id": f"install-wsl-{kind}", "kind": kind,
            # 兼容既有启动逻辑（host_context=wsl_local 表示「本环境可受控启停」）
            "host_context": "wsl_local", "runtime": ctx["label"], "runtime_os": ctx["os"],
            "binary_path": str(binary) if binary else None, "version": version,
            "running": running, "endpoint": endpoint, "start_command": start_cmd,
            "health": health, "note": note, "detected_at": now,
        }
        out.append(row)
        db.execute(
            "INSERT INTO service_installs(id,kind,host_context,binary_path,version,running,"
            " endpoint,start_command,health,note,detected_at) VALUES(?,?,?,?,?,?,?,?,?,?,?) "
            "ON CONFLICT(id) DO UPDATE SET binary_path=excluded.binary_path, "
            "version=excluded.version, running=excluded.running, endpoint=excluded.endpoint, "
            "start_command=excluded.start_command, health=excluded.health, "
            "note=excluded.note, detected_at=excluded.detected_at",
            (row["id"], kind, "wsl_local", row["binary_path"], version,
             1 if running else 0, endpoint, start_cmd, health, note, now))
    return {"enabled": True, "items": out, "boundary": BOUNDARY,
            "runtime": ctx, "note": "仅探测当前运行环境 PATH 与本机回环；不扫描内网"}


def list_installs(db) -> list[dict]:
    rows = db.query("SELECT * FROM service_installs ORDER BY kind")
    return [dict(r) for r in rows]


def _pid_file(install_id: str) -> Path:
    return data_dir() / "run" / f"{install_id}.pid"


def validate_model_path(path: str, settings) -> tuple[bool, str]:
    extra = settings.get("paths.allowed_source_dirs") or []
    roots = [data_dir(), Path.home()] + [Path(d) for d in extra]
    p = Path(path)
    if not p.is_file():
        return False, "模型文件不存在"
    if not is_path_allowed(p, roots):
        return False, "模型路径不在允许根目录内（data/ + $HOME + 自定义白名单）"
    if p.suffix.lower() not in (".gguf", ".bin", ".safetensors"):
        return False, "模型文件后缀不支持"
    return True, ""


def start_install(db, settings, install_id: str, *, model_path: str | None = None,
                  port: int | None = None, runner=None) -> dict:
    """managed 模式：拉起 WSL 本机服务；命令由服务端生成，不接受任意命令。"""
    rows = db.query("SELECT * FROM service_installs WHERE id=?", (install_id,))
    if not rows:
        return {"ok": False, "reason": "安装记录不存在，请先重新检测"}
    r = dict(rows[0])
    if r["host_context"] != "wsl_local":
        return {"ok": False, "reason": "Win11 侧服务不可从 WSL 启停"}
    svc = db.query("SELECT manage_mode FROM local_services WHERE id=?",
                   (f"local-{r['kind']}",))
    if not svc or svc[0]["manage_mode"] != "managed":
        return {"ok": False, "reason": "请先在服务卡片把对应服务切换为「系统接管」"}
    binary = r["binary_path"]
    if not binary or not Path(binary).is_file():
        return {"ok": False, "reason": "未检测到二进制，无法启动"}
    if r["running"]:
        return {"ok": False, "reason": "端口已在监听，服务可能已运行"}
    if model_path:
        ok, reason = validate_model_path(model_path, settings)
        if not ok:
            return {"ok": False, "reason": reason}
    cmd = _start_command(r["kind"], Path(binary), model_path, port)
    try:
        if runner is not None:
            pid = runner(shlex.split(cmd))
        else:
            proc = subprocess.Popen(shlex.split(cmd), stdout=subprocess.DEVNULL,
                                    stderr=subprocess.DEVNULL, start_new_session=True)
            pid = proc.pid
        pf = _pid_file(install_id)
        pf.parent.mkdir(parents=True, exist_ok=True)
        pf.write_text(str(pid), encoding="utf-8")
        db.execute("UPDATE service_installs SET running=1, health='running', "
                   "note='managed 模式已受控启动', detected_at=? WHERE id=?",
                   (time.time(), install_id))
        return {"ok": True, "id": install_id, "pid": pid, "command": cmd,
                "note": "命令已由服务端生成；Win11 侧服务不受影响"}
    except (OSError, ValueError) as e:
        return {"ok": False, "reason": type(e).__name__}


def stop_install(db, install_id: str, *, killer=None) -> dict:
    rows = db.query("SELECT * FROM service_installs WHERE id=?", (install_id,))
    if not rows:
        return {"ok": False, "reason": "安装记录不存在"}
    pf = _pid_file(install_id)
    if not pf.exists():
        return {"ok": False, "reason": "没有由本程序启动的进程记录"}
    try:
        pid = int(pf.read_text(encoding="utf-8").strip())
        if killer is not None:
            killer(pid)
        else:
            os.killpg(os.getpgid(pid), signal.SIGTERM)
        pf.unlink(missing_ok=True)
        db.execute("UPDATE service_installs SET running=0, health='installed', "
                   "note='managed 模式已停止', detected_at=? WHERE id=?",
                   (time.time(), install_id))
        return {"ok": True, "id": install_id, "pid": pid}
    except (OSError, ValueError) as e:
        return {"ok": False, "reason": type(e).__name__}


def probe_payload(items: list[dict]) -> str:
    return json.dumps(items, ensure_ascii=False)
