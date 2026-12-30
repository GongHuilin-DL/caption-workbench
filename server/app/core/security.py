from __future__ import annotations

from pathlib import Path


def is_path_allowed(path: Path, allowed_roots: list[Path]) -> bool:
    """路径白名单（§5.4 / AC-20）：目标必须位于任一允许根目录之下。"""
    try:
        p = Path(path).resolve()
    except OSError:
        return False
    for root in allowed_roots:
        try:
            p.relative_to(Path(root).resolve())
            return True
        except (ValueError, OSError):
            continue
    return False
