"""声速测量实验上位机 - 用户登录界面"""

import os

from PyQt5.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit,
    QPushButton, QWidget, QGroupBox, QMessageBox, QFrame,
)
from PyQt5.QtCore import Qt
from PyQt5.QtGui import QFont, QPixmap

LOGIN_STYLE = """
QDialog {
    background-color: #1a1d23;
}
QGroupBox#loginForm {
    color: #c0c5ce;
    font-size: 14px;
    font-weight: bold;
    border: 1px solid #2d323a;
    border-radius: 8px;
    margin-top: 14px;
    padding: 24px 20px 16px 20px;
    background-color: #1e2128;
}
QGroupBox#loginForm::title {
    subcontrol-origin: margin;
    left: 16px;
    padding: 0 8px;
    color: #e8b44a;
}
QLineEdit {
    background-color: #1a1d23;
    border: 1px solid #363b44;
    border-radius: 6px;
    padding: 10px 14px;
    color: #c0c5ce;
    font-size: 13px;
}
QLineEdit:focus {
    border-color: #e8b44a;
    background-color: #1e2128;
}
QPushButton#loginBtn {
    background-color: #e8b44a;
    color: #1a1d23;
    border: none;
    border-radius: 6px;
    padding: 12px 0;
    font-size: 16px;
    font-weight: bold;
    letter-spacing: 4px;
}
QPushButton#loginBtn:hover {
    background-color: #f0c96a;
}
QPushButton#loginBtn:pressed {
    background-color: #d4a030;
}
QLabel#titleLabel {
    color: #e8b44a;
    font-size: 26px;
    font-weight: bold;
}
QLabel#hintLabel {
    color: #5a5f67;
    font-size: 11px;
}
QLabel#inputLabel {
    color: #80868e;
    font-size: 12px;
    font-weight: bold;
    padding: 0 2px;
}
QFrame#dividerLine {
    background-color: #2d323a;
    max-height: 1px;
}
"""


class LoginDialog(QDialog):
    """用户登录对话框"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("声速测量实验上位机 - 登录")
        self.setFixedSize(1000, 640)
        self.setStyleSheet(LOGIN_STYLE)
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowContextHelpButtonHint)

        self._setup_ui()
        self._load_device_images()

    def _setup_ui(self):
        main_layout = QHBoxLayout(self)
        main_layout.setContentsMargins(24, 20, 24, 20)
        main_layout.setSpacing(20)

        # ── 左侧：登录表单 ──
        left_widget = QWidget()
        left_widget.setFixedWidth(360)
        left_layout = QVBoxLayout(left_widget)
        left_layout.setContentsMargins(12, 30, 12, 30)
        left_layout.setSpacing(16)

        # 标题
        title = QLabel("声速测量实验")
        title.setObjectName("titleLabel")
        title.setAlignment(Qt.AlignCenter)
        left_layout.addWidget(title)

        subtitle = QLabel("Acoustic Velocity Measurement")
        subtitle.setStyleSheet("color: #5a5f67; font-size: 11px; letter-spacing: 2px;")
        subtitle.setAlignment(Qt.AlignCenter)
        left_layout.addWidget(subtitle)

        left_layout.addSpacing(8)

        # 分隔线
        divider = QFrame()
        divider.setObjectName("dividerLine")
        left_layout.addWidget(divider)

        left_layout.addSpacing(4)

        # 表单区域
        form_group = QGroupBox("用户登录")
        form_group.setObjectName("loginForm")
        form_layout = QVBoxLayout(form_group)
        form_layout.setContentsMargins(20, 28, 20, 20)
        form_layout.setSpacing(18)

        # 用户名
        user_label = QLabel("用户名")
        user_label.setObjectName("inputLabel")
        form_layout.addWidget(user_label)

        self.user_edit = QLineEdit()
        self.user_edit.setPlaceholderText("请输入用户名")
        form_layout.addWidget(self.user_edit)

        # 密码
        pwd_label = QLabel("密码")
        pwd_label.setObjectName("inputLabel")
        form_layout.addWidget(pwd_label)

        self.pwd_edit = QLineEdit()
        self.pwd_edit.setPlaceholderText("请输入密码")
        self.pwd_edit.setEchoMode(QLineEdit.Password)
        self.pwd_edit.returnPressed.connect(self._do_login)
        form_layout.addWidget(self.pwd_edit)

        form_layout.addSpacing(10)

        # 登录按钮
        login_btn = QPushButton("登  录")
        login_btn.setObjectName("loginBtn")
        login_btn.setCursor(Qt.PointingHandCursor)
        login_btn.clicked.connect(self._do_login)
        form_layout.addWidget(login_btn)

        hint = QLabel("默认账户  admin  /  admin123")
        hint.setObjectName("hintLabel")
        hint.setAlignment(Qt.AlignCenter)
        form_layout.addWidget(hint)

        left_layout.addWidget(form_group)
        left_layout.addStretch()

        # 底部版本信息
        version = QLabel("v1.0  ·  声速测量实验平台")
        version.setStyleSheet("color: #3d434c; font-size: 10px;")
        version.setAlignment(Qt.AlignCenter)
        left_layout.addWidget(version)

        main_layout.addWidget(left_widget)

        # ── 右侧：实验装置图 ──
        right_widget = QWidget()
        right_layout = QVBoxLayout(right_widget)
        right_layout.setContentsMargins(8, 0, 8, 0)
        right_layout.setSpacing(10)

        right_title = QLabel("实验装置示意图")
        right_title.setStyleSheet("color: #e8b44a; font-size: 15px; font-weight: bold; padding: 4px 0;")
        right_layout.addWidget(right_title)

        # 图片容器（带边框和背景）
        image_frame = QFrame()
        image_frame.setStyleSheet("""
            QFrame {
                background-color: #1e2128;
                border: 1px solid #2d323a;
                border-radius: 8px;
            }
        """)
        image_frame_layout = QVBoxLayout(image_frame)
        image_frame_layout.setContentsMargins(0, 0, 0, 0)
        image_frame_layout.setAlignment(Qt.AlignCenter)

        self.device_image = QLabel()
        self.device_image.setAlignment(Qt.AlignCenter)
        self.device_image.setStyleSheet("border: none; background: transparent;")
        image_frame_layout.addWidget(self.device_image)

        right_layout.addWidget(image_frame, 1)
        right_layout.addStretch()

        main_layout.addWidget(right_widget, 1)

    def _load_device_images(self):
        """加载实验装置图 - 展示文档中第29张图 (image78.png)"""
        assets_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "login_assets")
        target = os.path.join(assets_dir, "image78.png")
        if not os.path.isfile(target):
            target = os.path.join(assets_dir, "image78.wmf")
        if not os.path.isfile(target):
            target = None

        if target and os.path.isfile(target):
            pix = QPixmap(target)
            if not pix.isNull():
                scaled = pix.scaledToWidth(580, Qt.SmoothTransformation)
                self.device_image.setPixmap(scaled)
                return

        self.device_image.setText("暂无实验装置图")
        self.device_image.setStyleSheet("color: #5a5f67; font-size: 14px; padding: 40px; border: none;")

    def _do_login(self):
        """执行登录验证"""
        username = self.user_edit.text().strip()
        password = self.pwd_edit.text()

        if username == "admin" and password == "admin123":
            self.accept()
        else:
            QMessageBox.warning(
                self, "登录失败",
                "用户名或密码错误，请重试。",
                QMessageBox.Ok,
            )
            self.pwd_edit.clear()
            self.pwd_edit.setFocus()
