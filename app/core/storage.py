"""源码沿用项目目录，免安装版优先使用 Windows 的个人文件夹。"""

import os
import sys
from pathlib import Path
from uuid import uuid4


def _check_writable(directory):
    directory.mkdir(parents=True, exist_ok=True)
    # Windows 可能报告目录可写却拒绝创建文件。只尝试一次，避免临时文件库反复重试。
    probe = directory / f".write-{uuid4().hex}"
    probe.touch(exist_ok=False)
    probe.unlink()
    return directory


def _writable_dir(preferred, fallback):
    if preferred:
        try:
            return _check_writable(preferred)
        except OSError:
            pass
    return _check_writable(fallback)


def _portable_paths(local, documents, app_dir):
    config = _writable_dir(
        Path(local) / "声速测量实验" / "config" if local else None,
        app_dir / "本机数据" / "config",
    )
    data = _writable_dir(
        Path(documents) / "声速测量实验" if documents else None,
        config.parent / "实验记录",
    )
    return config.parent, data


USER_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = USER_ROOT / "data"
if getattr(sys, "frozen", False):
    from PyQt5.QtCore import QStandardPaths
    USER_ROOT, DATA_DIR = _portable_paths(
        os.environ.get("LOCALAPPDATA"),
        # 自检无需探测或创建用户的实验记录目录。
        None if "--smoke-check" in sys.argv else QStandardPaths.writableLocation(QStandardPaths.DocumentsLocation),
        Path(sys.executable).parent,
    )
    os.environ.setdefault("MPLCONFIGDIR", str(USER_ROOT / "matplotlib"))
