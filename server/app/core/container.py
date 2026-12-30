from __future__ import annotations

from pathlib import Path

from app.core.keyvault import KeyVault
from app.core.paths import data_dir
from app.core.settings import SettingsService
from app.db.engine import Database
from app.db.runner import migrate
from app.models.manifest import ModelRegistry
from app.providers.registry import ProviderRegistry
from app.scheduler.scheduler import Scheduler
from app.scheduler.worker_manager import WorkerManager
from app.services import help_content, instructions
from app.services.downloads import DownloadManager
from app.services.local_services import LocalServiceManager
from app.services.mirrors import seed_mirrors
from app.services.model_capability import seed_capabilities
from app.services.preset_editor import seed_presets
from app.services.regression import seed_sets
from app.services.template_catalog import seed_templates


class Container:
    def __init__(self) -> None:
        self.db: Database | None = None
        self.settings: SettingsService | None = None
        self.worker_manager: WorkerManager | None = None
        self.scheduler: Scheduler | None = None
        self.vault: KeyVault | None = None
        self.provider_registry: ProviderRegistry | None = None
        self.local_services: LocalServiceManager | None = None
        self.download_manager: DownloadManager | None = None
        self.applied_migrations: list[int] = []
        self.provider_load: dict = {}

    def init(self, data_root: Path | None = None) -> None:
        if self.db is not None:
            return
        root = Path(data_root) if data_root else data_dir()
        self.db = Database(root / "db" / "app.db")
        self.applied_migrations = migrate(self.db.conn)
        self.settings = SettingsService(self.db.conn)
        self.settings.load()
        # I1：镜像注册表 + KeyVault + Provider 启动自动加载（不触发网络探测）
        seed_mirrors(self.db)
        seed_templates(self.db)
        instructions.seed_instructions(self.db)
        help_content.seed_help(self.db)
        seed_presets(self.db)
        seed_capabilities(self.db)
        seed_sets(self.db)
        self.vault = KeyVault(root)
        self.provider_registry = ProviderRegistry(self.db, self.vault)
        self.provider_load = self.provider_registry.load_all()
        self.local_services = LocalServiceManager(self.db, self.settings)
        self.download_manager = DownloadManager(self.db, self.settings)
        self.worker_manager = WorkerManager(self.db, self.settings, ModelRegistry())
        self.scheduler = Scheduler(self.db, self.settings, self.worker_manager)

    def reset(self) -> None:
        if self.scheduler is not None:
            self.scheduler.stop_sync()
        if self.worker_manager is not None:
            self.worker_manager.stop_sync()
        if self.db is not None:
            self.db.close()
        self.db = None
        self.settings = None
        self.worker_manager = None
        self.scheduler = None
        self.vault = None
        self.provider_registry = None
        self.local_services = None
        self.download_manager = None
        self.provider_load = {}
        self.applied_migrations = []


container = Container()
