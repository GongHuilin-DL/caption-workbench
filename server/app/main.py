from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.assets import router as assets_router
from app.api.downloads import router as downloads_router
from app.api.generations import router as generations_router
from app.api.help import router as help_router
from app.api.isolation import router as isolation_router
from app.api.items import router as items_router
from app.api.model_sources import router as model_sources_router
from app.api.models import router as models_router
from app.api.presets import router as presets_router
from app.api.providers import router as providers_router
from app.api.services import router as services_router
from app.api.sse import router as sse_router
from app.api.system import router as system_router
from app.api.tasks import router as tasks_router
from app.api.templates import router as templates_router
from app.api.themes import router as themes_router
from app.api.uploads import router as uploads_router
from app.api.video_templates import router as video_templates_router
from app.api.videos import router as videos_router
from app.core.container import container
from app.core.logging import setup_logging


@asynccontextmanager
async def lifespan(app: FastAPI):
    setup_logging("INFO")
    container.init()
    from app.services.recovery import recover_after_restart
    recover_after_restart(container.db)   # AC-10
    container.worker_manager.seed_all()
    container.scheduler.start()
    container.worker_manager.start_watchdog()
    yield
    await container.scheduler.stop()
    await container.worker_manager.shutdown_async()
    container.reset()


def create_app() -> FastAPI:
    app = FastAPI(title="Caption Workbench", version="0.1.0", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:5173"],
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.include_router(system_router)
    app.include_router(sse_router)
    app.include_router(tasks_router)
    app.include_router(models_router)
    app.include_router(items_router)
    app.include_router(uploads_router)
    # I1 / M1 平台路由
    app.include_router(providers_router)
    app.include_router(services_router)
    app.include_router(downloads_router)
    # I2 / M2 视频反推 P0
    app.include_router(videos_router)
    # v22：自定义主题
    app.include_router(themes_router)
    # I3 / M3 模板体系与指令
    app.include_router(templates_router)
    # I4 / M4 条目详情闭环、生成、双语帮助、预设与视频模板
    app.include_router(generations_router)
    app.include_router(assets_router)
    app.include_router(help_router)
    app.include_router(presets_router)
    app.include_router(video_templates_router)
    # I5 / M5 隔离实验
    app.include_router(isolation_router)
    # v25 工作台 ② 四类来源
    app.include_router(model_sources_router)
    return app


app = create_app()
