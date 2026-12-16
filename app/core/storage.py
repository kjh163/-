"""源码沿用项目目录，免安装版优先使用 Windows 的个人文件夹。"""

import os
import sys
from pathlib import Path
from tempfile import NamedTemporaryFile


def _writable_dir(preferred, fallback):
    if preferred:
        try:
            preferred.mkdir(parents=True, exist_ok=True)
            # Windows 目录存在也可能没有创建文件的权限。
            with NamedTemporaryFile(dir=preferred):
                pass
            return preferred
        except OSError:
            pass
    fallback.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=fallback):
        pass
    return fallback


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
        QStandardPaths.writableLocation(QStandardPaths.DocumentsLocation),
        Path(sys.executable).parent,
    )
    os.environ.setdefault("MPLCONFIGDIR", str(USER_ROOT / "matplotlib"))
