"""声速测量实验上位机 - 用户登录界面"""

import os

from PyQt5.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit,
    QPushButton, QWidget, QGroupBox, QMessageBox, QFrame,
    QCheckBox,
)
from PyQt5.QtCore import Qt
from PyQt5.QtGui import QFont, QPixmap

from .user_manager import UserManager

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

        self.user_manager = UserManager()
        self.logged_in_user: dict = None  # 登录成功后设置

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

        # 记住我 + 注册
        bottom_row = QHBoxLayout()
        bottom_row.setSpacing(8)

        self.remember_check = QCheckBox("记住我")
        self.remember_check.setStyleSheet("""
            QCheckBox {
                color: #80868e;
                font-size: 11px;
                spacing: 4px;
            }
            QCheckBox::indicator {
                width: 14px; height: 14px;
                border: 1px solid #4a505a;
                border-radius: 3px;
                background: #1a1d23;
            }
            QCheckBox::indicator:checked {
                background: #e8b44a;
                border-color: #e8b44a;
            }
        """)
        bottom_row.addWidget(self.remember_check)

        bottom_row.addStretch()

        register_btn = QPushButton("注册新用户")
        register_btn.setCursor(Qt.PointingHandCursor)
        register_btn.setStyleSheet("""
            QPushButton {
                background: transparent;
                border: none;
                color: #6a8aba;
                font-size: 11px;
                text-decoration: underline;
            }
            QPushButton:hover { color: #88b8e8; }
        """)
        register_btn.clicked.connect(self._show_register)
        bottom_row.addWidget(register_btn)

        form_layout.addLayout(bottom_row)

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

        if not username:
            QMessageBox.warning(self, "提示", "请输入用户名")
            return
        if not password:
            QMessageBox.warning(self, "提示", "请输入密码")
            return

        success, msg, user_info = self.user_manager.login(username, password)
        if success:
            # 处理"记住我"
            self.user_manager.set_auto_login(username, self.remember_check.isChecked())
            self.logged_in_user = user_info
            self.accept()
        else:
            QMessageBox.warning(self, "登录失败", msg, QMessageBox.Ok)
            self.pwd_edit.clear()
            self.pwd_edit.setFocus()

    def _show_register(self):
        """显示注册对话框"""
        dlg = QDialog(self)
        dlg.setWindowTitle("注册新用户")
        dlg.setFixedSize(380, 320)
        dlg.setStyleSheet("""
            QDialog {
                background-color: #1e2128;
                color: #c0c5ce;
            }
            QLabel {
                color: #80868e;
                font-size: 12px;
                font-weight: bold;
            }
            QLineEdit {
                background-color: #1a1d23;
                border: 1px solid #363b44;
                border-radius: 6px;
                padding: 8px 12px;
                color: #c0c5ce;
                font-size: 13px;
            }
            QLineEdit:focus { border-color: #e8b44a; }
            QPushButton#regBtn {
                background-color: #e8b44a;
                color: #1a1d23;
                border: none;
                border-radius: 6px;
                padding: 10px 0;
                font-size: 14px;
                font-weight: bold;
            }
            QPushButton#regBtn:hover { background-color: #f0c96a; }
            QPushButton#cancelBtn {
                background: transparent;
                border: 1px solid #4a505a;
                border-radius: 6px;
                padding: 8px 0;
                color: #80868e;
                font-size: 12px;
            }
            QPushButton#cancelBtn:hover { border-color: #6a707a; color: #a0a5ae; }
        """)

        layout = QVBoxLayout(dlg)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(14)

        title = QLabel("注册新用户")
        title.setStyleSheet("color: #e8b44a; font-size: 18px; font-weight: bold;")
        title.setAlignment(Qt.AlignCenter)
        layout.addWidget(title)

        layout.addSpacing(6)

        layout.addWidget(QLabel("用户名"))
        user_edit = QLineEdit()
        user_edit.setPlaceholderText("2-20位字母/数字/下划线")
        layout.addWidget(user_edit)

        layout.addWidget(QLabel("显示名称（可选）"))
        name_edit = QLineEdit()
        name_edit.setPlaceholderText("用于显示的昵称")
        layout.addWidget(name_edit)

        layout.addWidget(QLabel("密码"))
        pwd_edit = QLineEdit()
        pwd_edit.setPlaceholderText("4-32位")
        pwd_edit.setEchoMode(QLineEdit.Password)
        layout.addWidget(pwd_edit)

        layout.addWidget(QLabel("确认密码"))
        pwd2_edit = QLineEdit()
        pwd2_edit.setPlaceholderText("再次输入密码")
        pwd2_edit.setEchoMode(QLineEdit.Password)
        layout.addWidget(pwd2_edit)

        layout.addSpacing(8)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(10)

        cancel_btn = QPushButton("取消")
        cancel_btn.setObjectName("cancelBtn")
        cancel_btn.clicked.connect(dlg.reject)
        btn_row.addWidget(cancel_btn)

        def _do_register():
            username = user_edit.text().strip()
            password = pwd_edit.text()
            password2 = pwd2_edit.text()
            display_name = name_edit.text().strip() or None

            if not username:
                QMessageBox.warning(dlg, "提示", "请输入用户名")
                return
            if password != password2:
                QMessageBox.warning(dlg, "提示", "两次输入的密码不一致")
                return

            success, msg = self.user_manager.register(username, password, display_name)
            if success:
                QMessageBox.information(dlg, "注册成功", msg)
                # 自动填入登录框
                self.user_edit.setText(username)
                self.pwd_edit.setText(password)
                self.pwd_edit.setFocus()
                dlg.accept()
            else:
                QMessageBox.warning(dlg, "注册失败", msg)

        reg_btn = QPushButton("注  册")
        reg_btn.setObjectName("regBtn")
        reg_btn.clicked.connect(_do_register)
        btn_row.addWidget(reg_btn)

        layout.addLayout(btn_row)

        dlg.exec_()
