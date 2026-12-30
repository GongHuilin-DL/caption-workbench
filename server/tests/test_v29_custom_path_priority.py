"""v29 契约锁：custom_paths 显式配置优先于 PATH 与常见固定路径。

真机回归：Windows/WSL 上 PATH 存在 /snap/bin/ollama 时，v28 的
_find_binary 先走 shutil.which 抢先返回，导致设置页填的非标路径不生效。
"""
from __future__ import annotations

from pathlib import Path

from app.services import local_installs as li


def test_explicit_dir_beats_path_hit(tmp_path, monkeypatch):
    d = tmp_path / "my-ollama"
    d.mkdir()
    exe = d / "ollama"
    exe.write_text("#!/bin/sh\n", encoding="utf-8")
    exe.chmod(0o755)
    monkeypatch.setattr(li.shutil, "which", lambda name: "/snap/bin/ollama" if name == "ollama" else None)
    assert li._find_binary("ollama", [str(d)]) == exe


def test_explicit_file_beats_path_hit(tmp_path, monkeypatch):
    exe = tmp_path / "ollama-custom"
    exe.write_text("#!/bin/sh\n", encoding="utf-8")
    exe.chmod(0o755)
    monkeypatch.setattr(li.shutil, "which", lambda name: "/usr/bin/ollama" if name == "ollama" else None)
    assert li._find_binary("ollama", [str(exe)]) == exe


def test_path_hit_used_when_no_explicit_config(monkeypatch):
    monkeypatch.setattr(li.shutil, "which", lambda name: "/usr/local/bin/llama-server" if name == "llama-server" else None)
    assert li._find_binary("llama_cpp", []) == Path("/usr/local/bin/llama-server")


def test_common_paths_are_last_resort(monkeypatch, tmp_path):
    monkeypatch.setattr(li.shutil, "which", lambda name: None)
    monkeypatch.setattr(li, "COMMON_PATHS", {"ollama": [str(tmp_path / "usr-bin")],
                                             "llama_cpp": []})
    d = tmp_path / "usr-bin"
    d.mkdir()
    exe = d / "ollama"
    exe.write_text("#!/bin/sh\n", encoding="utf-8")
    exe.chmod(0o755)
    assert li._find_binary("ollama", []) == exe


def test_probe_path_helper_handles_dir_and_file(tmp_path):
    d = tmp_path / "bin"
    d.mkdir()
    exe = d / "server"
    exe.write_text("#!/bin/sh\n", encoding="utf-8")
    exe.chmod(0o755)
    assert li._probe_path(str(d), li.LLAMA_NAMES) == exe
    assert li._probe_path(str(exe), li.LLAMA_NAMES) == exe
    assert li._probe_path(str(tmp_path / "missing"), li.LLAMA_NAMES) is None
