"""当前运行环境上下文（v27）。

用户口径：重新检测只检测**当前运行环境**里的 ollama / llama.cpp ——
服务端跑在 Linux（WSL Ubuntu）就只探 Linux 的 PATH，跑在 Windows 就只探
Windows 的 PATH；只要把可执行文件目录加进系统 PATH 就能检测到。
不再默认认为「服务一定在 Win11 侧、WSL 只能只读HTTP 探测」。
"""
from __future__ import annotations

import os
import platform
import shutil


def runtime() -> dict:
    system = platform.system().lower()          # linux / windows / darwin
    is_wsl = False
    if system == "linux":
        try:
            from pathlib import Path
            rel = Path("/proc/sys/kernel/osrelease").read_text(encoding="utf-8", errors="ignore").lower()
            is_wsl = "microsoft" in rel or "wsl" in rel
        except OSError:
            is_wsl = False
    label = ("Linux（WSL Ubuntu）" if is_wsl else
             "Windows" if system == "windows" else
             "Linux" if system == "linux" else platform.system())
    return {
        "os": system, "label": label, "is_wsl": is_wsl,
        "host_context": "current_runtime",
        "path_hint": ("把 ollama / llama-server 可执行文件所在目录加入系统 PATH 后重启本服务，"
                      "点「重新检测」即可；非标路径可在 设置 → services.local_probe.custom_paths 添加"),
        "path_dirs": [p for p in (os.environ.get("PATH") or "").split(os.pathsep) if p][:40],
        "boundary": (f"仅检测当前运行环境 {label} 的 PATH 与本机回环；"
                     "不扫描内网、不启停其它系统的进程、不代改环境变量"),
    }


def on_path(name: str) -> str | None:
    return shutil.which(name)
