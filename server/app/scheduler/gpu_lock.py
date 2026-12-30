import asyncio
import time


class GpuLock:
    """全局 GPU 锁：同一时刻仅一个推理占用。"""

    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self.owner: str | None = None
        self.acquired_at: float | None = None

    async def acquire(self, owner: str) -> None:
        await self._lock.acquire()
        self.owner = owner
        self.acquired_at = time.time()

    def release(self) -> None:
        self.owner = None
        self.acquired_at = None
        self._lock.release()

    @property
    def locked(self) -> bool:
        return self._lock.locked()
