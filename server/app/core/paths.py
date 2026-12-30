import os
from pathlib import Path


def data_dir() -> Path:
    """运行期数据根目录：CW_DATA_DIR 优先，默认 <repo>/data。"""
    env = os.environ.get("CW_DATA_DIR")
    if env:
        return Path(env).resolve()
    return Path(__file__).resolve().parents[3] / "data"
