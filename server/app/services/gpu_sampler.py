from __future__ import annotations

import threading


class GpuSampler:
    """进程外 GPU 总量采样（pynvml 可选依赖），torch 读数缺失时兜底 AC-14。"""

    def __init__(self, interval_s: float = 0.5) -> None:
        self.interval_s = interval_s
        self._peak = 0.0
        self._stop = threading.Event()
        self._t: threading.Thread | None = None
        self._handle = None

    def start(self) -> None:
        try:
            import pynvml
            pynvml.nvmlInit()
            self._handle = pynvml.nvmlDeviceGetHandleByIndex(0)
        except Exception:
            return
        self._t = threading.Thread(target=self._loop, daemon=True)
        self._t.start()

    def _loop(self) -> None:
        import pynvml
        while not self._stop.is_set():
            try:
                used = pynvml.nvmlDeviceGetMemoryInfo(self._handle).used / 2**20
                self._peak = max(self._peak, used)
            except Exception:
                break
            self._stop.wait(self.interval_s)

    def peak_mb(self) -> float | None:
        return round(self._peak) if self._peak else None

    def stop(self) -> None:
        self._stop.set()
        if self._t is not None:
            self._t.join(timeout=1.0)
