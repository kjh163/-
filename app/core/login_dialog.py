"""声速测量实验上位机 - 用户登录界面"""
from core.theme import palette_text, app_font

import os

from PyQt5.QtWidgets import (
    QVBoxLayout, QHBoxLayout, QLabel, QLineEdit,
    QPushButton, QWidget, QMessageBox, QFrame,
    QCheckBox, QSizePolicy,
)
from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtGui import QPainter, QPen, QPixmap

try:
    from .user_manager import UserManager
except ImportError:
    from user_manager import UserManager

try:
    from .ui_utils import apply_adaptive_size, app_icon, FormDialog
except ImportError:
    from ui_utils import apply_adaptive_size, app_icon, FormDialog

LOGIN_STYLE = palette_text("""
QDialog {
    background-color: @white@;
    color: @carbon@;
    font-family:Source Han Sans CN;
    font-size: 13px;
}
QFrame#brandPanel {
    background-color: @carbon@;
    border: none;
}
QLabel#titleLabel {
    color: @white@;
    font-size: 24px;
    font-weight:bold;
}
QLabel#brandSub {
    color: @border@;
    font-size: 13px;
}
QLabel#diagramTitle {
    color: @on_dark_muted@;
    font-size: 13px;
    font-weight:bold;
}
QFrame#diagramFrame {
    background-color: @white@;
    border: 1px solid @secondary@;
    border-radius: 8px;
}
QFrame#formPanel {
    background-color: @surface@;
    border: none;
}
QLabel#formTitle {
    color: @carbon@;
    font-size: 22px;
    font-weight:bold;
}
QLabel#inputLabel {
    color: @carbon@;
    font-size: 13px;
    font-weight:bold;
}
QLineEdit {
    background-color: @white@;
    border: 1px solid @border@;
    border-radius: 6px;
    padding: 10px 14px;
    color: @carbon@;
    font-size: 14px;
    min-height: 22px;
}
QLineEdit:focus {
    border-color: @carbon@;
    background-color: @white@;
}
QPushButton#loginBtn {
    background-color: @carbon@;
    color: @white@;
    border: none;
    border-radius: 6px;
    padding: 6px 0;
    font-size: 15px;
    font-weight:bold;
    min-height: 36px;
}
QPushButton#loginBtn:hover { background-color: @primary_hover@; }
QPushButton#loginBtn:pressed { background-color: @primary_pressed@; }
QCheckBox {
    color: @carbon@;
    font-size: 13px;
    spacing: 6px;
}
QCheckBox::indicator {
    width: 16px; height: 16px;
    border: 1px solid @border@;
    border-radius: 3px;
    background: @white@;
}
QCheckBox:focus { color:@carbon@; text-decoration:underline; }
QCheckBox::indicator:checked {
    background: @carbon@;
    border-color: @carbon@;
}
QPushButton#registerLink {
    background: transparent;
    border: none;
    color: @carbon@;
    font-size: 13px;
    font-weight:bold;
    padding: 4px 0;
}
QPushButton#registerLink:hover { color: @primary_hover@; }
QPushButton#registerLink:focus { border: 1px solid @carbon@; }
QPushButton#loginBtn:focus { background: @carbon@; border: 2px solid @on_dark_dim@; }
""")


class LoginOption(QCheckBox):
    """样式表覆盖了系统勾号，补回选中标记。"""

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.isChecked():
            painter = QPainter(self)
            painter.setRenderHint(QPainter.Antialiasing)
            painter.setPen(QPen(Qt.white, 2, Qt.SolidLine, Qt.RoundCap))
            y = self.height() // 2
            painter.drawLine(4, y, 8, y + 3)
            painter.drawLine(8, y + 3, 14, y - 4)


class LoginDialog(FormDialog):
    """用户登录对话框"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowIcon(app_icon())
        self.setWindowTitle("温频可控声速测量系统 - 登录")
        # 自适应屏幕：按可用区域计算（上限即原固定尺寸 1000×660，小屏自动收缩）
        apply_adaptive_size(self, min_w=820, min_h=560, max_w=1000, max_h=660, fix=True)
        self.setStyleSheet(LOGIN_STYLE)
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowContextHelpButtonHint)

        self.user_manager = UserManager()
        self.logged_in_user: dict = None  # 登录成功后设置

        self._setup_ui()
        self._load_device_images()

    def _setup_ui(self):
        main_layout = QHBoxLayout(self)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        brand = QFrame()
        brand.setObjectName("brandPanel")
        brand.setMinimumWidth(420)
        brand_layout = QVBoxLayout(brand)
        brand_layout.setContentsMargins(28, 28, 28, 24)
        brand_layout.setSpacing(12)

        logo = QLabel()
        logo.setObjectName("brandIcon")
        logo.setPixmap(self.windowIcon().pixmap(64, 64))
        brand_layout.addWidget(logo, 0, Qt.AlignLeft)

        title = QLabel("温频可控声速测量系统")
        title.setObjectName("titleLabel")
        title.setWordWrap(True)
        title.setMinimumWidth(280)
        brand_layout.addWidget(title)
        subtitle = QLabel("驻波法采集 · 极值读数 · 不确定度评估")
        subtitle.setObjectName("brandSub")
        subtitle.setWordWrap(True)
        brand_layout.addWidget(subtitle)

        diag_title = QLabel("实验装置示意图")
        diag_title.setObjectName("diagramTitle")
        brand_layout.addSpacing(8)
        brand_layout.addWidget(diag_title)

        image_frame = QFrame()
        image_frame.setObjectName("diagramFrame")
        image_frame_layout = QVBoxLayout(image_frame)
        image_frame_layout.setContentsMargins(10, 10, 10, 10)
        self.device_image = QLabel()
        self.device_image.setAccessibleName("实验装置图，标有信号发生器、温控系统、驻波管和传声器小车")
        self.device_image.setAlignment(Qt.AlignCenter)
        self.device_image.setStyleSheet("border: none; background: transparent;")
        self.device_image.setMinimumSize(1, 1)
        self.device_image.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
        image_frame_layout.addWidget(self.device_image)
        brand_layout.addWidget(image_frame, 1)
        main_layout.addWidget(brand, 5)

        form_panel = QFrame()
        form_panel.setObjectName("formPanel")
        form_layout = QVBoxLayout(form_panel)
        form_layout.setContentsMargins(36, 16, 36, 40)
        form_layout.setSpacing(10)
        form_layout.addStretch()

        form_title = QLabel("用户登录")
        form_title.setObjectName("formTitle")
        form_layout.addWidget(form_title)
        form_layout.addSpacing(8)

        user_label = QLabel("用户名")
        user_label.setObjectName("inputLabel")
        form_layout.addWidget(user_label)
        self.user_edit = QLineEdit()
        self.user_edit.setPlaceholderText("请输入用户名")
        form_layout.addWidget(self.user_edit)

        pwd_label = QLabel("密码")
        pwd_label.setObjectName("inputLabel")
        form_layout.addWidget(pwd_label)
        self.pwd_edit = QLineEdit()
        self.pwd_edit.setPlaceholderText("请输入密码")
        self.pwd_edit.setEchoMode(QLineEdit.Password)
        form_layout.addWidget(self.pwd_edit)

        form_layout.addSpacing(6)
        login_btn = QPushButton("登录")
        login_btn.setObjectName("loginBtn")
        login_btn.setFixedHeight(48)
        login_btn.setCursor(Qt.PointingHandCursor)
        login_btn.clicked.connect(self._do_login)
        form_layout.addWidget(login_btn)

        bottom_row = QHBoxLayout()
        bottom_row.setSpacing(14)
        self.remember_check = LoginOption("记住用户名")
        self.remember_check.setToolTip("仅填入用户名，下次仍需输入密码")
        bottom_row.addWidget(self.remember_check)
        self.auto_login_check = LoginOption("自动登录")
        self.auto_login_check.setToolTip("仅限当前 Windows 用户，7 天内有效。请勿在共用账号上启用。退出登录即可取消。")
        bottom_row.addWidget(self.auto_login_check)
        bottom_row.addStretch()
        register_btn = QPushButton("注册新用户")
        register_btn.setObjectName("registerLink")
        register_btn.setCursor(Qt.PointingHandCursor)
        register_btn.clicked.connect(self._show_register)
        bottom_row.addWidget(register_btn)
        form_layout.addLayout(bottom_row)
        form_layout.addStretch()
        self.setTabOrder(self.user_edit, self.pwd_edit)
        self.setTabOrder(self.pwd_edit, login_btn)
        self.setTabOrder(login_btn, self.remember_check)
        self.setTabOrder(self.remember_check, self.auto_login_check)
        self.setTabOrder(self.auto_login_check, register_btn)
        remembered = self.user_manager.remembered_user()
        self.remember_check.setChecked(bool(remembered))
        self.user_edit.setText(remembered["username"] if remembered else self.user_manager.DEFAULT_USERNAME)
        self.pwd_edit.setFocus()
        main_layout.addWidget(form_panel, 4)

    def _load_device_images(self):
        """加载实验装置图（保存原图，显示时按可用区域等比缩放）"""
        assets_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "login_assets")
        target = os.path.join(assets_dir, "实验装置.png")
        if not os.path.isfile(target):
            target = os.path.join(assets_dir, "image78.png")
        if not os.path.isfile(target):
            target = os.path.join(assets_dir, "image78.wmf")
        if not os.path.isfile(target):
            target = None

        self._device_pixmap = None
        if target and os.path.isfile(target):
            pix = QPixmap(target)
            if not pix.isNull():
                self._device_pixmap = pix
                QTimer.singleShot(0, self._fit_device_image)
                return

        self.device_image.setText("暂无实验装置图")
        self.device_image.setStyleSheet(palette_text("color: @carbon@; font-size: 14px; padding: 40px; border: none;"))

    def _fit_device_image(self):
        """把装置图等比缩放到标签可用区域：既完整显示、又不撑大布局"""
        pix = getattr(self, "_device_pixmap", None)
        if pix is None:
            return
        size = self.device_image.size()
        if size.width() <= 2 or size.height() <= 2:
            return
        self.device_image.setPixmap(
            pix.scaled(size, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        )

    def resizeEvent(self, event):
        super().resizeEvent(event)
        # 布局稳定后再按可用区域缩放装置图
        QTimer.singleShot(0, self._fit_device_image)

    def authenticate(self, *, allow_auto):
        """启动时仅尝试一次，退出和切换一律返回手动登录。"""
        if allow_auto:
            self.logged_in_user = self.user_manager.restore_session()
            if self.logged_in_user:
                return True
        return self.exec_() == self.Accepted and self.logged_in_user is not None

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

        auto = self.auto_login_check.isChecked()
        success, msg, user_info = self.user_manager.login(username, password, auto_login=auto)
        if success:
            self.pwd_edit.clear()
            if auto and not self.user_manager.session_saved:
                self.auto_login_check.setChecked(False)
                QMessageBox.information(self, "已登录", "无法安全保存会话，下次请手动登录。")
            self.user_manager.remember_username(username, self.remember_check.isChecked())
            self.logged_in_user = user_info
            self.accept()
        else:
            QMessageBox.warning(self, "登录失败", msg, QMessageBox.Ok)
            self.pwd_edit.clear()
            self.pwd_edit.setFocus()

    def _show_register(self):
        """显示注册对话框"""
        dlg = FormDialog(self)
        dlg.setWindowTitle("注册新用户")
        apply_adaptive_size(dlg, min_w=400, min_h=480, max_w=460, max_h=540, fix=True)
        dlg.setStyleSheet(palette_text("""
            QDialog {
                background-color: @paper@;
                color: @carbon@;
                font-family:Source Han Sans CN;
                font-size: 13px;
            }
            QLabel {
                color: @carbon@;
                font-size: 13px;
                font-weight:bold;
            }
            QLabel#regTitle {
                color: @carbon@;
                font-size: 20px;
                font-weight:bold;
            }
            QLineEdit {
                background-color: @white@;
                border: 1px solid @border@;
                border-radius: 6px;
                padding: 8px 12px;
                color: @carbon@;
                font-size: 14px;
                min-height: 22px;
            }
            QLineEdit:focus { border-color: @carbon@; }
            QPushButton#regBtn {
                background-color: @carbon@;
                color: @white@;
                border: none;
                border-radius: 6px;
                padding: 8px 0;
                font-size: 14px;
                font-weight:bold;
            }
            QPushButton#regBtn:hover { background-color: @primary_hover@; }
            QPushButton#cancelBtn {
                background: @white@;
                border: 1px solid @border@;
                border-radius: 6px;
                padding: 8px 0;
                color: @carbon@;
                font-size: 14px;
            }
            QPushButton#cancelBtn:hover { border-color: @carbon@; color: @carbon@; }
        """))

        layout = QVBoxLayout(dlg)
        layout.setContentsMargins(28, 24, 28, 24)
        layout.setSpacing(8)

        title = QLabel("注册新用户")
        title.setObjectName("regTitle")
        title.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        layout.addWidget(title)
        layout.addSpacing(6)

        user_label = QLabel("用户名")
        layout.addWidget(user_label)
        user_edit = QLineEdit()
        user_edit.setPlaceholderText("2-20位字母/数字/下划线")
        layout.addWidget(user_edit)

        name_label = QLabel("显示名称（可选）")
        layout.addWidget(name_label)
        name_edit = QLineEdit()
        name_edit.setPlaceholderText("用于显示的昵称")
        layout.addWidget(name_edit)

        pwd_label = QLabel("密码")
        layout.addWidget(pwd_label)
        pwd_edit = QLineEdit()
        pwd_edit.setPlaceholderText("4-32位")
        pwd_edit.setEchoMode(QLineEdit.Password)
        layout.addWidget(pwd_edit)

        pwd2_label = QLabel("确认密码")
        layout.addWidget(pwd2_label)
        pwd2_edit = QLineEdit()
        pwd2_edit.setPlaceholderText("再次输入密码")
        pwd2_edit.setEchoMode(QLineEdit.Password)
        layout.addWidget(pwd2_edit)

        layout.addSpacing(10)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(12)

        cancel_btn = QPushButton("取消")
        cancel_btn.setObjectName("cancelBtn")
        cancel_btn.setFixedHeight(38)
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
                self.auto_login_check.setChecked(False)
                self.user_edit.setText(username)
                self.pwd_edit.setText(password)
                self.pwd_edit.setFocus()
                dlg.accept()
            else:
                QMessageBox.warning(dlg, "注册失败", msg)

        reg_btn = QPushButton("注  册")
        reg_btn.setObjectName("regBtn")
        reg_btn.setFixedHeight(38)
        reg_btn.clicked.connect(_do_register)
        btn_row.addWidget(reg_btn)

        layout.addLayout(btn_row)

        dlg.exec_()


if __name__ == "__main__":
    import sys
    from PyQt5.QtWidgets import QApplication
    from PyQt5.QtGui import QFont
    app = QApplication(sys.argv)
    app.setFont(app_font(10))
    dlg = LoginDialog()
    dlg.exec_()

