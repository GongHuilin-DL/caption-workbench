from __future__ import annotations

import hashlib
import os
import shutil
import time
import uuid
from pathlib import Path

from app.core.paths import data_dir


def objects_dir() -> Path:
    d = data_dir() / "objects"
    d.mkdir(parents=True, exist_ok=True)
    return d


def thumbs_dir() -> Path:
    d = data_dir() / "thumbs"
    d.mkdir(parents=True, exist_ok=True)
    return d


def object_path(digest: str) -> Path:
    return objects_dir() / digest[:2] / digest


def object_digest_of(ref: str | None) -> str | None:
    """source_ref → 对象 digest（仅当路径位于 objects/ 内；否则 None）。"""
    if not ref:
        return None
    try:
        p = Path(ref).resolve()
        p.relative_to(objects_dir().resolve())
        return p.name
    except (ValueError, OSError):
        return None


def thumb_path(digest: str) -> Path:
    return thumbs_dir() / f"{digest}.jpg"


def hash_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def make_thumb(src: Path, digest: str) -> str | None:
    try:
        from PIL import Image
        dest = thumb_path(digest)
        if dest.exists():
            return str(dest)
        im = Image.open(src).convert("RGB")
        im.thumbnail((256, 256))
        im.save(dest, "JPEG", quality=85)
        return str(dest)
    except Exception:
        return None


class UploadTooLarge(Exception):
    """上传体积超过 settings.uploads.max_file_mb；API 层转 413。"""


def store_upload(stream, filename: str | None, max_bytes: int | None = None) -> dict:
    """浏览器上传链路：流式落盘 + sha256 去重 + 缩略图（固定复制模式）。

    max_bytes 不为 None 时边读边判定，超限立即删除临时分片，
    不会让大文件真正落进 objects/。
    """
    tmp_dir = objects_dir() / ".tmp"
    tmp_dir.mkdir(exist_ok=True)
    tmp = tmp_dir / f"{uuid.uuid4().hex}.part"
    h = hashlib.sha256()
    size = 0
    try:
        with open(tmp, "wb") as out:
            while True:
                chunk = stream.read(1024 * 1024)
                if not chunk:
                    break
                size += len(chunk)
                if max_bytes is not None and size > max_bytes:
                    raise UploadTooLarge(
                        f"文件超过单文件上限 {max_bytes / 2**20:.1f} MB：{filename or ''}")
                h.update(chunk)
                out.write(chunk)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    digest = h.hexdigest()
    dest = object_path(digest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    existed = dest.exists()
    if existed:
        tmp.unlink()
        make_thumb(dest, digest)   # F64：对象在但缩略图缺失时补建
    else:
        shutil.move(str(tmp), str(dest))
        make_thumb(dest, digest)
    return {"hash": digest, "filename": filename or digest, "size": size,
            "existed": existed, "path": str(dest)}


def ingest_file(src: Path, mode: str = "copy") -> dict:
    """本地已有文件纳入 objects/ 管理（三模式 + 跨卷/权限回退，AC-17）。"""
    src = Path(src)
    if not src.is_file():
        raise FileNotFoundError(f"源文件不存在：{src}")
    digest = hash_file(src)
    dest = object_path(digest)
    existed = dest.exists() or dest.is_symlink()
    if dest.is_symlink() and not dest.exists():
        dest.unlink()          # B6：断链符号链接 → 移除后按当前模式重建
        existed = False
    mode_used = mode if mode in ("copy", "hardlink", "symlink") else "copy"
    fell_back = False
    if not existed:
        dest.parent.mkdir(parents=True, exist_ok=True)
        if mode_used == "hardlink":
            try:
                os.link(src, dest)
            except OSError:
                mode_used, fell_back = "copy", True
                shutil.copyfile(src, dest)
        elif mode_used == "symlink":
            try:
                os.symlink(str(src.resolve()), str(dest))
            except OSError:
                mode_used, fell_back = "copy", True
                shutil.copyfile(src, dest)
        else:
            shutil.copyfile(src, dest)
        make_thumb(dest, digest)
    else:
        make_thumb(dest, digest)   # F64：已存在对象补缩略图
    return {"hash": digest, "path": str(dest), "existed": existed,
            "mode_used": mode_used, "fell_back": fell_back, "source": str(src)}


def object_ref_count(db, digest: str) -> int:
    """对象引用计数 = images 表中指向该 hash 的行数（唯一权威来源）。"""
    return db.query("SELECT COUNT(*) AS c FROM images WHERE object_hash=?",
                    (digest,))[0]["c"]


def ensure_image_row(db, item_id: str, digest: str) -> None:
    count = object_ref_count(db, digest)
    tp = thumb_path(digest)
    db.execute(
        "INSERT INTO images(id, item_id, object_hash, thumb_path, ref_count, created_at)"
        " VALUES(?,?,?,?,?,?)",
        (uuid.uuid4().hex, item_id, digest,
         str(tp) if tp.exists() else None, count + 1, time.time()),
    )
    if count:
        db.execute("UPDATE images SET ref_count=? WHERE object_hash=?",
                   (count + 1, digest))


def delete_objects_if_unref(db, digests: list[str]) -> tuple[list[str], list[str]]:
    """引用计数为 0 才物理删除对象与缩略图（AC-18）。"""
    deleted: list[str] = []
    retained: list[str] = []
    for h in digests:
        c = object_ref_count(db, h)
        dest = object_path(h)
        if c:
            retained.append(h)     # F63：仍有引用即 retained，无论文件是否在
            continue
        if dest.exists() or dest.is_symlink():
            dest.unlink()
        tp = thumb_path(h)
        if tp.exists():
            tp.unlink()
        deleted.append(h)
    return deleted, retained
