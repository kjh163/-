"""声速测量实验上位机 - 启动入口a

启动参数:
    --correction, -c VALUE   设置修正值（写入 config/app.json）
                             示例: python run.py --correction 0.00857
"""                                                         

import argparse
import json
import os
import sys

# ═══ 必须在所有其他导入之前设置 ═══
# 确保 BLAS/OpenMP 线程数限制在任何库初始化之前生效
# Windows 上 daemon 线程 + PyTorch/FAISS 跨线程使用会导致卡死/闪退
os.environ['HF_HUB_OFFLINE'] = '1'
os.environ['HF_HOME'] = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data', 'huggingface_cache')
os.environ['TRANSFORMERS_OFFLINE'] = '1'
os.environ['HF_DATASETS_OFFLINE'] = '1'
os.environ['HF_HUB_DISABLE_PROGRESS_BARS'] = '1'
os.environ['HF_HUB_DISABLE_TELEMETRY'] = '1'
os.environ['HF_HUB_DISABLE_SYMLINKS_WARNING'] = '1'
os.environ['HF_HUB_DISABLE_FILE_LOCKING'] = '1'
os.environ['HF_HUB_DISABLE_IMPLICIT_TOKEN'] = '1'
os.environ['CUDA_VISIBLE_DEVICES'] = '1'
os.environ['TOKENIZERS_PARALLELISM'] = 'false'
os.environ['OMP_NUM_THREADS'] = '1'
os.environ['MKL_NUM_THREADS'] = '1'
os.environ['OPENBLAS_NUM_THREADS'] = '1'

# ═══ Qt 插件路径（源码运行）═══
# PyQt5 安装在含中文的路径下时，Qt 自己算出的插件目录会变成 "D:/????/..."，
# 启动时报 "Could not find the Qt platform plugin"，窗口打不开。
# 这里用 Python 拿到的真实路径显式指定；打包成 exe 后由 PyInstaller 处理，不动它。
if not getattr(sys, "frozen", False):
    try:
        import PyQt5

        _qt_plugins = os.path.join(os.path.dirname(PyQt5.__file__), "Qt5", "plugins")
        if os.path.isdir(_qt_plugins):
            os.environ.setdefault("QT_PLUGIN_PATH", _qt_plugins)
            _qt_platforms = os.path.join(_qt_plugins, "platforms")
            if os.path.isdir(_qt_platforms):
                os.environ.setdefault("QT_QPA_PLATFORM_PLUGIN_PATH", _qt_platforms)
    except Exception:
        pass

# jieba 分词缓存重定向到项目目录
os.environ['JIEBA_CACHE_DIR'] = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data')
try:
    from core.storage import USER_ROOT
except OSError as error:
    if not getattr(sys, "frozen", False):
        raise
    from PyQt5.QtWidgets import QApplication, QMessageBox
    app = QApplication(sys.argv)
    QMessageBox.critical(None, "无法保存实验设置",
                         f"请将「声速测量实验.exe」移到有写入权限的文件夹，再打开软件。\n\n{error}")
    sys.exit(1)

print("[run.py] 环境变量已设置", file=sys.stderr, flush=True)

# ═══ 解析命令行参数 ═══
parser = argparse.ArgumentParser(description="声速测量实验上位机")
parser.add_argument("--correction", "-c", type=str, default=None,
                    help="设置修正值（写入 config/app.json），例如: -c 0.00857")
_args = parser.parse_args()

if _args.correction is not None:
    try:
        _corr_val = float(_args.correction)
        _config_dir = USER_ROOT / "config"
        os.makedirs(_config_dir, exist_ok=True)
        _config_path = os.path.join(_config_dir, "app.json")
        with open(_config_path, 'w', encoding='utf-8') as _f:
            json.dump({"correction": str(_args.correction)}, _f, indent=2)
        print(f"[run.py] 修正值已设置为: {_args.correction}", file=sys.stderr, flush=True)
    except ValueError:
        print(f"[run.py] 错误: 修正值必须是数字，收到: {_args.correction}", file=sys.stderr, flush=True)
        sys.exit(1)

from PyQt5.QtWidgets import QApplication
from PyQt5.QtCore import Qt
from PyQt5.QtGui import QFont, QIcon
from core.login_dialog import LoginDialog
from core.user_manager import UserManager
from core.theme import THEME

if __name__ == "__main__":
    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)
    QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps, True)

    app = QApplication(sys.argv)
    app.setFont(QFont("Microsoft YaHei", 11))
    app.setStyleSheet(THEME)
    app.setWindowIcon(QIcon(os.path.join(os.path.dirname(__file__), "packaging", "acoustic.ico")))

    while True:
        if not UserManager().get_auto_login():
            login = LoginDialog()
            if login.exec_() != LoginDialog.Accepted:
                break

        from core.main_window import PreviewWindow
        window = PreviewWindow()
        window.showMaximized()
        app.exec_()
        if not window.logout_requested:
            break
        window.deleteLater()

    sys.exit(0)
