"""声速测量实验上位机 - 启动入口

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

# jieba 分词缓存重定向到项目目录
os.environ['JIEBA_CACHE_DIR'] = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data')
# Python 临时文件重定向到 D 盘（避免 C 盘堆积）
_D3_TEMP = r'D:\Temp'
os.makedirs(_D3_TEMP, exist_ok=True)
os.environ['TMPDIR'] = _D3_TEMP
os.environ['TEMP'] = _D3_TEMP
os.environ['TMP'] = _D3_TEMP

print("[run.py] 环境变量已设置", file=sys.stderr, flush=True)

# ═══ 解析命令行参数 ═══
parser = argparse.ArgumentParser(description="声速测量实验上位机")
parser.add_argument("--correction", "-c", type=str, default=None,
                    help="设置修正值（写入 config/app.json），例如: -c 0.00857")
_args = parser.parse_args()

if _args.correction is not None:
    try:
        _corr_val = float(_args.correction)
        _config_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "config")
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
from PyQt5.QtGui import QFont
from core.login_dialog import LoginDialog
from core.user_manager import UserManager
from core.theme import THEME

if __name__ == "__main__":
    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)
    QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps, True)

    app = QApplication(sys.argv)
    app.setFont(QFont("Microsoft YaHei", 11))
    app.setStyleSheet(THEME)

    while True:
        # 检查自动登录
        user_mgr = UserManager()
        auto_user = user_mgr.get_auto_login()
        skip_login = auto_user is not None

        if skip_login:
            print(f"[run.py] 自动登录: {auto_user['username']}", file=sys.stderr, flush=True)
            from core.main_window import PreviewWindow
            window = PreviewWindow()
            window.showMaximized()
            app.exec_()
            # 窗口关闭后检查是否是登出（auto_login 被清除）
            if not UserManager().get_auto_login():
                continue  # 重新显示登录界面
            break
        else:
            # 显示登录界面
            login = LoginDialog()
            if login.exec_() == LoginDialog.Accepted:
                from core.main_window import PreviewWindow
                window = PreviewWindow()
                window.showMaximized()
                app.exec_()
                # 窗口关闭后检查是否是登出
                if not UserManager().get_auto_login():
                    continue  # 重新显示登录界面
                break
            else:
                break

    sys.exit(0)
