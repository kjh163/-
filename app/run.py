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
parser.add_argument("--smoke-check", action="store_true", help="启动自检：验证新构建界面初始化后立即退出")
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

import traceback
from PyQt5.QtWidgets import QApplication
from PyQt5.QtCore import Qt
from PyQt5.QtGui import QFont
from core.ui_utils import app_icon
from core.theme import app_font, FONT_FAMILY, FONT_PATH, is_exact_ui_font
from core.startup_ui import (
    APP_BUILD_TAG,
    StartupSplash,
    show_startup_error_dialog,
    write_startup_log,
)

if __name__ == "__main__":
    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)
    QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps, True)

    if sys.platform == "win32":
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Acoustics.SoundSpeed.Workbench")
    app = QApplication(sys.argv)
    app.setFont(app_font(11))
    app.setWindowIcon(app_icon())

    def _excepthook(exc_type, exc_val, exc_tb):
        detail = "".join(traceback.format_exception(exc_type, exc_val, exc_tb))
        log_path = write_startup_log("未捕获运行异常", detail)
        if _args.smoke_check:
            sys.exit(1)
        else:
            show_startup_error_dialog(
                "程序运行异常",
                "程序遇到未预期的错误，详细技术信息已写入启动日志。可先查看日志，需要时再展开详细信息。",
                detail,
                log_path,
            )

    sys.excepthook = _excepthook

    splash = None
    try:
        if not _args.smoke_check:
            splash = StartupSplash()
            splash.show()
            splash.set_status("正在加载主题与用户配置…", 30)

        from core.theme import THEME
        from core.login_dialog import LoginDialog

        app.setStyleSheet(THEME)

        # 打包登录验收沿用自检目录和离线设备，走完整的登录与退出循环。
        if _args.smoke_check and os.environ.get("ACOUSTICS_LOGIN_SMOKE") != "1":
            from PyQt5.QtGui import QFontInfo
            info = QFontInfo(app.font())
            if not FONT_PATH.is_file() or not is_exact_ui_font(app.font()):
                raise RuntimeError("思源黑体 CN Bold 字体资源或字体匹配不正确")

            from core.main_window import PreviewWindow
            login = LoginDialog()
            login.setAttribute(Qt.WA_DontShowOnScreen, True)
            login.show()
            win = PreviewWindow(offline=True)
            for widget in (app, login, win):
                sizes = {size.width() for size in widget.windowIcon().availableSizes()}
                if not {16, 32, 48, 256}.issubset(sizes):
                    raise RuntimeError("应用图标资源不完整")
            login.close()
            win.setAttribute(Qt.WA_DontShowOnScreen, True)
            win.resize(1280, 800)
            win.show()
            app.processEvents()
            from experiment_report.ui import ExperimentReportDialog
            report = ExperimentReportDialog(win)
            report.setAttribute(Qt.WA_DontShowOnScreen, True)
            report.show()
            report.tabs.setCurrentWidget(report.score_view)
            app.processEvents()
            if "暂不计分" not in report._generate_html():
                raise RuntimeError("空报告自检失败")
            report.close()
            print(f"SMOKE_OK build={APP_BUILD_TAG} title={win.windowTitle()}", flush=True)
            win.close()
            sys.exit(0)

        first_launch = True
        while True:
            if splash is not None:
                splash.hide()
            login = LoginDialog()
            if not login.authenticate(allow_auto=first_launch):
                break
            if splash is not None:
                splash.show()
                splash.set_status("正在初始化波形工作台与分析引擎…", 75)

            from core.main_window import PreviewWindow
            first_launch = False
            window = PreviewWindow(offline=_args.smoke_check, username=login.logged_in_user["username"])
            login.deleteLater()
            if splash is not None:
                splash.set_status("准备就绪", 100)
                splash.close()
                splash = None
            window.showMaximized()
            app.exec_()
            if not window.logout_requested:
                break
            window.deleteLater()

        sys.exit(0)
    except Exception:
        if splash is not None:
            splash.close()
        detail = traceback.format_exc()
        log_path = write_startup_log("启动失败", detail)
        if _args.smoke_check:
            sys.exit(1)
        show_startup_error_dialog(
            "启动失败 — 温频可控声速测量系统",
            "程序未能打开测量工作台。请先查看启动日志；如需技术堆栈，可展开详细信息。",
            detail,
            log_path,
        )
        sys.exit(1)
