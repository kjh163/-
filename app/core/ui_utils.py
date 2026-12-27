"""对话框/窗口自适应尺寸辅助。

统一各弹窗按屏幕可用区域自适应大小，避免固定尺寸在小屏超出屏幕、在大屏过小。
"""

from pathlib import Path

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QIcon
from PyQt5.QtWidgets import QApplication, QDialog, QPushButton, QTextEdit
from core.theme import app_font


def app_icon():
    return QIcon(str(Path(__file__).resolve().parents[1] / "packaging" / "acoustic.ico"))


class FormDialog(QDialog):
    """回车只激活有焦点的按钮，不让单行输入触发默认按钮。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFont(app_font(11))

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            button = self.focusWidget()
            if isinstance(button, QPushButton) and not event.isAutoRepeat():
                button.click()
            event.accept()
            return
        super().keyPressEvent(event)


class NotesEdit(QTextEdit):
    """中文输入法组合时，回车留给选词。"""

    composing = False

    def inputMethodEvent(self, event):
        self.composing = bool(event.preeditString())
        super().inputMethodEvent(event)

    def keyPressEvent(self, event):
        if self.composing and event.key() in (Qt.Key_Return, Qt.Key_Enter):
            event.accept()
            return
        super().keyPressEvent(event)


def adaptive_size(min_w=640, min_h=480, max_w=None, max_h=None, frac=0.92):
    """按当前屏幕可用区域计算自适应尺寸，返回 ``(宽, 高)``。

    - 先取可用区域的 ``frac`` 比例（默认 0.92）；
    - 不超过 ``max_w`` / ``max_h``（若给出）；
    - 不小于 ``min_w`` / ``min_h``，且始终不超过实际可用区域（小屏不溢出）。
    """
    screen = QApplication.primaryScreen()
    if screen is None:
        return (max_w or min_w), (max_h or min_h)

    avail = screen.availableGeometry()
    aw, ah = avail.width(), avail.height()

    w = int(aw * frac)
    h = int(ah * frac)
    if max_w is not None:
        w = min(w, max_w)
    if max_h is not None:
        h = min(h, max_h)
    w = max(w, min(min_w, aw))
    h = max(h, min(min_h, ah))
    return w, h


def apply_adaptive_size(dlg, min_w=640, min_h=480, max_w=None, max_h=None,
                        frac=0.92, fix=False, min_size_w=None, min_size_h=None):
    """把自适应尺寸应用到对话框，返回实际设置的 ``(宽, 高)``。

    ``fix=True`` 时用 ``setFixedSize``（适合本身固定布局的小窗），
    否则 ``resize`` + ``setMinimumSize``（可自由缩放）。
    """
    w, h = adaptive_size(min_w, min_h, max_w, max_h, frac)
    if fix:
        dlg.setFixedSize(w, h)
    else:
        dlg.resize(w, h)
        dlg.setMinimumSize(min_size_w or min(640, w), min_size_h or min(480, h))
    return w, h
