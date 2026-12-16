"""源码沿用项目目录，Windows 发行版按系统用户分开保存设置和实验记录。"""

import os
import sys
from pathlib import Path

USER_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = USER_ROOT / "data"
if getattr(sys, "frozen", False):
    from PyQt5.QtCore import QStandardPaths
    USER_ROOT = Path(os.environ["LOCALAPPDATA"]) / "声速测量实验"
    DATA_DIR = Path(QStandardPaths.writableLocation(QStandardPaths.DocumentsLocation)) / "声速测量实验"
