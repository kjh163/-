"""启动引导页与中文 GUI 故障诊断对话框。"""

import datetime
import os
import sys
import traceback
from pathlib import Path

from PyQt5.QtCore import Qt, QTimer
from .ui_utils import app_icon
from PyQt5.QtWidgets import (
    QApplication,
    QDialog,
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
)

APP_BUILD_TAG = "2026.12.27-R19"


def get_startup_log_path() -> Path:
    try:
        from core.storage import USER_ROOT
        log_dir = Path(USER_ROOT) / "logs"
    except Exception:
        log_dir = Path(__file__).resolve().parents[1] / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    return log_dir / "startup_error.log"


def write_startup_log(title: str, detail: str) -> Path:
    log_path = get_startup_log_path()
    stamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    entry = (
        f"\n{'=' * 68}\n"
        f"[{stamp}] {title} | {APP_BUILD_TAG}\n"
        f"Python: {sys.version.splitlines()[0]}\n"
        f"Executable: {sys.executable}\n"
        f"{'-' * 68}\n"
        f"{detail.rstrip()}\n"
    )
    try:
        with open(log_path, "a", encoding="utf-8") as f:
            f.write(entry)
    except Exception:
        pass
    return log_path


class StartupSplash(QFrame):
    """克制实验室风格启动标识与加载状态页（无黑窗、快速关闭）。"""

    def __init__(self, parent=None):
        super().__init__(parent, Qt.SplashScreen | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.setObjectName("startupSplash")
        self.setFixedSize(468, 156)
        self.setStyleSheet("""
            QFrame#startupSplash {
                background-color: #FFFFFF;
                border: 1px solid #CBD5E1;
                border-radius: 10px;
                font-family: "Microsoft YaHei UI", "Microsoft YaHei", "Segoe UI", sans-serif;
            }
            QLabel#splashTitle {
                color: #0F172A;
                font-size: 20px;
                font-weight: 700;
            }
            QLabel#splashBadge {
                color: #1D4ED8;
                background-color: #EFF6FF;
                border: 1px solid #BFDBFE;
                border-radius: 4px;
                padding: 2px 8px;
                font-size: 11px;
                font-weight: 600;
            }
            QLabel#splashSub {
                color: #64748B;
                font-size: 12px;
            }
            QLabel#splashStatus {
                color: #334155;
                font-size: 12px;
                font-weight: 500;
            }
            QLabel#splashBuild {
                color: #94A3B8;
                font-family: "Cascadia Mono", "Consolas", monospace;
                font-size: 11px;
            }
            QProgressBar {
                background-color: #E2E8F0;
                border: none;
                border-radius: 2px;
                max-height: 4px;
                min-height: 4px;
            }
            QProgressBar::chunk {
                background-color: #1D4ED8;
                border-radius: 2px;
            }
        """)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 18, 22, 16)
        layout.setSpacing(12)

        head = QHBoxLayout()
        head.setSpacing(12)
        logo = QLabel()
        logo.setPixmap(app_icon().pixmap(64, 64))
        head.addWidget(logo, 0, Qt.AlignVCenter)

        title_col = QVBoxLayout()
        title_col.setSpacing(4)
        title = QLabel("温频可控声速测量系统")
        title.setObjectName("splashTitle")
        title_col.addWidget(title)
        sub = QLabel("正在打开测量工作台，随后进入登录或已保存会话。")
        sub.setObjectName("splashSub")
        title_col.addWidget(sub)
        head.addLayout(title_col, 1)
        layout.addLayout(head)

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.setTextVisible(False)
        layout.addWidget(self.progress)

        self.status_label = QLabel("正在初始化测量工作台…")
        self.status_label.setObjectName("splashStatus")
        layout.addWidget(self.status_label)

        self._center_on_screen()

    def _center_on_screen(self):
        screen = QApplication.primaryScreen()
        if screen is not None:
            geo = screen.availableGeometry()
            self.move(
                geo.x() + (geo.width() - self.width()) // 2,
                geo.y() + (geo.height() - self.height()) // 2,
            )

    def set_status(self, text: str, percent: int = None):
        self.status_label.setText(text)
        if percent is not None:
            self.progress.setValue(max(0, min(100, int(percent))))
        app = QApplication.instance()
        if app is not None:
            app.processEvents()


class StartupErrorDialog(QDialog):
    """清晰的中文 GUI 启动/运行故障对话框，提供「查看日志」入口。"""

    def __init__(self, title: str, summary: str, detail_text: str, log_path: Path, parent=None):
        super().__init__(parent)
        self.log_path = Path(log_path)
        self.setWindowTitle(title)
        self.setMinimumSize(560, 260)
        self.resize(620, 280)
        self.setStyleSheet("""
            QDialog {
                background-color: #FFFFFF;
                font-family: "Microsoft YaHei UI", "Microsoft YaHei", "Segoe UI", sans-serif;
            }
            QLabel#errTitle {
                color: #991B1B;
                font-size: 16px;
                font-weight: 700;
            }
            QLabel#errSummary {
                color: #1E293B;
                font-size: 13px;
            }
            QLabel#errPath {
                color: #475569;
                font-family: "Cascadia Mono", "Consolas", monospace;
                font-size: 11px;
                background-color: #F8FAFC;
                border: 1px solid #E2E8F0;
                border-radius: 6px;
                padding: 6px 10px;
            }
            QTextEdit {
                background-color: #F8FAFC;
                border: 1px solid #CBD5E1;
                border-radius: 6px;
                color: #0F172A;
                font-family: "Cascadia Mono", "Consolas", monospace;
                font-size: 11px;
                padding: 8px;
            }
            QPushButton#openLogBtn {
                background-color: #1D4ED8;
                color: #FFFFFF;
                border: 1px solid #1D4ED8;
                border-radius: 6px;
                padding: 6px 16px;
                font-size: 13px;
                font-weight: 600;
            }
            QPushButton#openLogBtn:hover { background-color: #1E40AF; }
            QPushButton#closeBtn {
                background-color: #FFFFFF;
                color: #0F172A;
                border: 1px solid #CBD5E1;
                border-radius: 6px;
                padding: 6px 16px;
                font-size: 13px;
            }
            QPushButton#closeBtn:hover { background-color: #F8FAFC; }
        """)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(10)

        head = QLabel(title)
        head.setObjectName("errTitle")
        layout.addWidget(head)

        desc = QLabel(summary)
        desc.setObjectName("errSummary")
        desc.setWordWrap(True)
        layout.addWidget(desc)

        path_lbl = QLabel(f"日志文件：{self.log_path}")
        path_lbl.setObjectName("errPath")
        path_lbl.setTextInteractionFlags(Qt.TextSelectableByMouse)
        layout.addWidget(path_lbl)

        self.detail_toggle = QPushButton("查看详细信息")
        self.detail_toggle.setObjectName("closeBtn")
        self.detail_toggle.setCheckable(True)
        self.detail_toggle.toggled.connect(self._toggle_detail)
        layout.addWidget(self.detail_toggle, 0, Qt.AlignLeft)

        self.detail_box = QTextEdit()
        self.detail_box.setReadOnly(True)
        self.detail_box.setPlainText(detail_text)
        self.detail_box.hide()
        layout.addWidget(self.detail_box, 1)

        btns = QHBoxLayout()
        btns.addStretch()
        self.open_log_btn = QPushButton("查看日志")
        self.open_log_btn.setObjectName("openLogBtn")
        self.open_log_btn.clicked.connect(self._open_log_file)
        self.close_btn = QPushButton("关闭")
        self.close_btn.setObjectName("closeBtn")
        self.close_btn.clicked.connect(self.accept)
        btns.addWidget(self.open_log_btn)
        btns.addWidget(self.close_btn)
        layout.addLayout(btns)

    def _toggle_detail(self, visible: bool):
        self.detail_box.setVisible(bool(visible))
        self.detail_toggle.setText("收起详细信息" if visible else "查看详细信息")
        if visible:
            self.setMinimumSize(560, 380)
            self.resize(max(self.width(), 620), max(self.height(), 420))

    def _open_log_file(self):
        try:
            if os.name == "nt" and self.log_path.exists():
                os.startfile(str(self.log_path))
        except Exception:
            pass


def show_startup_error_dialog(title: str, summary: str, detail_text: str, log_path: Path = None):
    if log_path is None:
        log_path = write_startup_log(title, detail_text)
    app = QApplication.instance()
    created = False
    if app is None:
        app = QApplication(sys.argv[:1])
        created = True
    dlg = StartupErrorDialog(title, summary, detail_text, log_path)
    dlg.exec_()
    if created:
        app.quit()
