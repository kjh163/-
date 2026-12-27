"""工作台内的非模态工具菜单。保留 QAction 作为唯一的动作定义。"""
from core.theme import palette_text

from PyQt5.QtCore import Qt, QEvent, QPoint, QPointF, QRectF, QVariantAnimation, QEasingCurve
from PyQt5.QtGui import QColor, QPainter, QPen
from PyQt5.QtWidgets import QApplication, QFrame, QGraphicsOpacityEffect, QPushButton, QVBoxLayout, QWidget


class _Item(QPushButton):
    def __init__(self, action, title, parent):
        super().__init__(title, parent)
        self.action = action
        self.setEnabled(action is None or action.isEnabled())
        self.setFixedHeight(44)
        self.setCursor(Qt.PointingHandCursor)
        self.setAccessibleName(title.replace("　", "，"))
        if action and action.isCheckable():
            self.setCheckable(True)
            self.setChecked(action.isChecked())

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        focus = self.hasFocus()
        if self.isEnabled() and (self.underMouse() or focus or self.isDown()):
            p.setPen(QPen(QColor(palette_text("@carbon@"))) if focus else Qt.NoPen)
            p.setBrush(QColor(palette_text("@selection@") if self.isDown() else palette_text("@hover@")))
            p.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1), 6, 6)
        text, _, note = self.text().partition("　")
        p.setPen(QColor(palette_text("@carbon@") if self.isEnabled() else palette_text("@muted@")))
        p.drawText(self.rect().adjusted(40, 0, -12, 0), Qt.AlignLeft | Qt.AlignVCenter, text)
        if self.isCheckable():
            note = "已开启" if self.isChecked() else "已关闭"
        p.setPen(QColor(palette_text("@secondary@")))
        font = self.font()
        font.setPixelSize(12)
        p.setFont(font)
        p.drawText(self.rect().adjusted(0, 0, -12, 0), Qt.AlignRight | Qt.AlignVCenter, note)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(palette_text("@secondary@") if self.isEnabled() else palette_text("@muted@")), 1.5,
                      Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        if self.action and self.action.menu():
            p.translate(self.width()-24, 14)
            p.drawPolyline(QPointF(5, 4), QPointF(9, 8), QPointF(5, 12))
            p.resetTransform()
        p.translate(12, 14)

        def stroke(*points):
            p.drawPolyline(*(QPointF(x, y) for x, y in points))

        key = text[:2]
        if self.action is None:
            stroke((9, 3), (4, 8), (9, 13))
        elif key in ("导入", "导出"):
            stroke((1, 10), (1, 14), (15, 14), (15, 10))
            stroke((8, 1), (8, 10))
            y, end = (6, 10) if key == "导入" else (5, 1)
            stroke((4, y), (8, end), (12, y))
        elif key == "打开":
            stroke((1, 3), (6, 3), (8, 5), (15, 5), (15, 14), (1, 14), (1, 3))
            stroke((1, 7), (15, 7))
        elif key == "规划":
            p.drawRoundedRect(QRectF(1, 3, 14, 12), 2, 2)
            stroke((5, 1), (5, 5))
            stroke((11, 1), (11, 5))
            stroke((1, 7), (15, 7))
        elif key in ("当前", "显示"):
            stroke((1, 12), (4, 4), (8, 12), (12, 4), (15, 12))
        elif key in ("比较", "按温"):
            for x, y in ((3, 8), (8, 3), (13, 6)):
                stroke((x, y), (x, 14))
        elif key == "高级":
            for y, x in ((4, 5), (12, 11)):
                stroke((1, y), (x-2, y))
                stroke((x+2, y), (15, y))
                p.drawEllipse(QPointF(x, y), 2, 2)
        elif key == "清空":
            stroke((2, 4), (14, 4))
            stroke((6, 1), (10, 1))
            stroke((4, 4), (5, 14), (11, 14), (12, 4))
        elif self.isCheckable():
            stroke((1, 8), (5, 8), (7, 2), (10, 14), (12, 8), (15, 8))
        else:
            p.drawRoundedRect(QRectF(3, 1, 10, 14), 2, 2)
            stroke((6, 6), (10, 6))
            stroke((6, 10), (9, 10))


class ToolsPopup(QFrame):
    def __init__(self, parent, anchor, menu):
        super().__init__(parent)
        self.anchor, self.menu = anchor, menu
        self.setObjectName("toolsPopup")
        self.setStyleSheet(palette_text("QFrame#toolsPopup {background:@surface@; border:1px solid @border_dark@; border-radius:12px;}"))
        self.setFocusPolicy(Qt.StrongFocus)
        self.items = QVBoxLayout(self)
        self.items.setContentsMargins(8, 8, 8, 8)
        self.items.setSpacing(0)
        self.opacity = QGraphicsOpacityEffect(self)
        self.setGraphicsEffect(self.opacity)
        self.motion = QVariantAnimation(self)
        self.motion.setStartValue(0.)
        self.motion.setEndValue(1.)
        self.motion.setDuration(200)
        self.motion.setEasingCurve(QEasingCurve.OutCubic)
        self.motion.valueChanged.connect(self._position)
        self.motion.finished.connect(self._finish)
        self.opened = False
        self.hide()

    def _page(self, menu):
        self.active_menu = menu
        while self.items.count():
            old = self.items.takeAt(0).widget()
            old.hide()
            old.deleteLater()
        self.rows = []
        if menu is not self.menu:
            self.rows.append(_Item(None, "返回　" + menu.title(), self))
        self.rows.extend(_Item(a, a.text(), self) for a in menu.actions() if not a.isSeparator() and a.isVisible())
        for row in self.rows:
            row.clicked.connect(self._choose)
            self.items.addWidget(row)
            row.show()
        self.setFixedSize(244, 18 + 44*len(self.rows))
        self._position(self.motion.currentValue())

    def _choose(self):
        action = self.sender().action
        if action is None or action.menu():
            self._page(self.menu if action is None else action.menu())
            self.rows[0].setFocus()
        else:
            self.dismiss()
            action.trigger()

    def _position(self, t):
        origin = self.anchor.mapTo(self.parentWidget(), QPoint(self.anchor.width(), self.anchor.height()))
        self.move(origin.x() - self.width(), origin.y() + 4 + round(8*t))
        self.opacity.setOpacity(t)

    def toggle(self):
        if self.opened:
            self.dismiss()
            return
        self.opened = True
        self.setAttribute(Qt.WA_TransparentForMouseEvents, False)
        if self.isHidden():
            self.parentWidget()._rebuild_tools_menu()
            self._page(self.menu)
            self.show()
            self.raise_()
            QApplication.instance().installEventFilter(self)
        self.setFocus(Qt.PopupFocusReason)
        self._animate(False)

    def dismiss(self, immediate=False):
        if self.isHidden():
            return
        self.opened = False
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        focus = QApplication.focusWidget()
        if self.hasFocus() or (focus and self.isAncestorOf(focus)):
            self.anchor.setFocus(Qt.PopupFocusReason)
        self._animate(immediate)

    def _animate(self, immediate):
        if immediate or not self.parentWidget().ai_btn.motion:
            self.motion.stop()
            self.motion.setCurrentTime(self.motion.duration() if self.opened else 0)
            self._position(float(self.opened))
            self._finish()
            return
        self.motion.setDirection(self.motion.Forward if self.opened else self.motion.Backward)
        if self.motion.state() != self.motion.Running:
            self.motion.start()

    def _finish(self):
        if not self.opened:
            QApplication.instance().removeEventFilter(self)
            self.hide()

    def eventFilter(self, obj, event):
        kind = event.type()
        if obj is self.parentWidget():
            if kind in (QEvent.WindowDeactivate, QEvent.Hide):
                self.dismiss(immediate=True)
            elif kind == QEvent.Resize:
                self._position(self.motion.currentValue())
        if self.opened and kind == QEvent.MouseButtonPress and isinstance(obj, QWidget):
            if obj is not self and obj is not self.anchor and not self.isAncestorOf(obj):
                self.dismiss()
        if self.opened and kind == QEvent.KeyPress and (obj is self or obj in self.rows):
            key = event.key()
            if key == Qt.Key_Escape:
                self.dismiss()
            elif key == Qt.Key_Left and self.active_menu is not self.menu:
                self.rows[0].click()
            elif key in (Qt.Key_Down, Qt.Key_Up, Qt.Key_Tab, Qt.Key_Backtab):
                rows = [row for row in self.rows if row.isEnabled()]
                direction = -1 if key in (Qt.Key_Up, Qt.Key_Backtab) else 1
                current = rows.index(obj) if obj in rows else (-1 if direction > 0 else 0)
                rows[(current + direction) % len(rows)].setFocus()
            elif key in (Qt.Key_Enter, Qt.Key_Return) and obj in self.rows:
                obj.click()
            elif key == Qt.Key_Right and obj in self.rows and obj.action and obj.action.menu():
                obj.click()
            else:
                return False
            return True
        return False
