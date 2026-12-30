from pathlib import Path

from fastapi import APIRouter, File, HTTPException, UploadFile

from app.core.container import container
from app.services.events import emit
from app.services.files import UploadTooLarge, store_upload

router = APIRouter(tags=["uploads"])

ALLOWED_EXT = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}


@router.post("/api/uploads")
async def upload_files(files: list[UploadFile] = File(...)) -> list[dict]:
    # v17：显式 None 判定（配 0 时按 0 处理，而不是被 `or` 悄悄回默认值）
    mf = container.settings.get("uploads.max_files")
    mb = container.settings.get("uploads.max_file_mb")
    max_files = int(mf) if mf is not None else 200
    max_bytes = int(float(mb if mb is not None else 50) * 2**20)
    if len(files) > max_files:
        raise HTTPException(
            413, f"单次最多上传 {max_files} 个文件，本次 {len(files)} 个；"
                 "可在 设置 → 上传 调大单次上限，或由前端自动分片重试")
    out: list[dict] = []
    for f in files:
        ext = Path(f.filename or "").suffix.lower()
        if ext not in ALLOWED_EXT:
            raise HTTPException(400, f"不支持的文件类型：{f.filename}（允许 {sorted(ALLOWED_EXT)}）")
        try:
            result = store_upload(f.file, f.filename, max_bytes=max_bytes)
        except UploadTooLarge as e:
            raise HTTPException(413, str(e))
        emit(container.db, "system", result["hash"], "object_stored",
             {"filename": result["filename"], "size": result["size"],
              "existed": result["existed"]})
        out.append(result)
    return out
