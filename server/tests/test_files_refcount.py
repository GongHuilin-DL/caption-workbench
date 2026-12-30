import io
import os
from pathlib import Path

from fastapi import UploadFile
from PIL import Image

from app.api.tasks import TaskCreate, create_task, delete_task
from app.api.uploads import upload_files
from app.core.container import container
from app.services.files import (
    ingest_file,
    object_path,
    object_ref_count,
    thumb_path,
)


def _real_png(tag: bytes) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (64, 64), (120, 40, len(tag) % 255)).save(buf, "PNG")
    return buf.getvalue() + tag


def test_ingest_modes_with_fallback(tmp_path):
    """AC-17：三模式；硬链接跨卷/符号链接无权限 → 自动回退复制并标记。"""
    src1 = tmp_path / "a.png"
    src1.write_bytes(_real_png(b"a"))
    ing = ingest_file(src1, "copy")
    assert ing["mode_used"] == "copy" and not ing["fell_back"]
    assert object_path(ing["hash"]).exists()
    assert thumb_path(ing["hash"]).exists()

    src2 = tmp_path / "b.png"
    src2.write_bytes(_real_png(b"b"))
    ing2 = ingest_file(src2, "hardlink")
    assert ing2["mode_used"] == "hardlink" and not ing2["fell_back"]

    src3 = tmp_path / "c.png"
    src3.write_bytes(_real_png(b"c"))
    orig_link = os.link
    try:
        os.link = lambda *a, **k: (_ for _ in ()).throw(OSError("cross-volume"))
        ing3 = ingest_file(src3, "hardlink")
        assert ing3["mode_used"] == "copy" and ing3["fell_back"] is True
        assert object_path(ing3["hash"]).exists()
    finally:
        os.link = orig_link

    src4 = tmp_path / "d.png"
    src4.write_bytes(_real_png(b"d"))
    orig_symlink = os.symlink
    try:
        os.symlink = lambda *a, **k: (_ for _ in ()).throw(OSError("no privilege"))
        ing4 = ingest_file(src4, "symlink")
        assert ing4["mode_used"] == "copy" and ing4["fell_back"] is True
    finally:
        os.symlink = orig_symlink


async def test_refcount_delete_protection(make_queue):
    """AC-18：删文件勾选后，被其他任务引用的对象保留，引用清零才物理删除。"""
    container.init()
    container.worker_manager.seed_all()   # 直接调用 API 函数时需先注册 mock 模型

    ha = (await upload_files(files=[
        UploadFile(file=io.BytesIO(_real_png(b"a")), filename="a.png")]))[0]["hash"]
    hb = (await upload_files(files=[
        UploadFile(file=io.BytesIO(_real_png(b"b")), filename="b.png")]))[0]["hash"]
    q = make_queue("q")
    t1 = (await create_task(TaskCreate(queue_id=q, model_id="mock-fast",
                                       image_hashes=[ha, hb])))["task_id"]
    t2 = (await create_task(TaskCreate(queue_id=q, model_id="mock-fast",
                                       image_hashes=[ha])))["task_id"]
    assert object_ref_count(container.db, ha) == 2
    assert object_ref_count(container.db, hb) == 1

    r = await delete_task(t1, delete_files=True)
    assert hb in r["files_deleted"] and ha in r["files_retained"]
    assert object_path(ha).exists()
    assert not object_path(hb).exists()
    assert object_ref_count(container.db, ha) == 1

    await delete_task(t2, delete_files=True)
    assert not object_path(ha).exists()


async def test_upload_generates_thumb():
    container.init()
    up = await upload_files(files=[
        UploadFile(file=io.BytesIO(_real_png(b"t")), filename="t.png")])
    assert Path(up[0]["path"]).exists()
    assert thumb_path(up[0]["hash"]).exists()
