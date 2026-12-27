"""工作台可中断的局部过渡，不更改采集状态。"""
from core.theme import palette_text

import ctypes
import sys

from PyQt5.QtCore import Qt, QVariantAnimation, QEasingCurve, QPointF, QRectF
from PyQt5.QtGui import QColor, QLinearGradient, QPainter, QPen, QResizeEvent
from PyQt5.QtWidgets import QLabel, QPushButton, QWidget, QSizePolicy
from matplotlib.backends.backend_qt5agg import FigureCanvasQTAgg


def system_motion():
    if sys.platform != "win32":
        return True
    enabled = ctypes.c_int()
    return bool(ctypes.windll.user32.SystemParametersInfoW(
        0x1042, 0, ctypes.byref(enabled), 0) and enabled.value)


def transition(widget, duration):
    animation = QVariantAnimation(widget)
    animation.setDuration(duration)
    animation.setEasingCurve(QEasingCurve.OutCubic)
    animation.valueChanged.connect(widget.update)
    return animation


def _pulse_color(role, alpha):
    color = QColor(palette_text("@" + role + "@"))
    color.setAlpha(alpha)
    return color


class SidebarButton(QPushButton):
    def __init__(self):
        super().__init__()
        self.setFixedSize(44, 44)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setCheckable(True)
        self.toggled.connect(self._describe)
        self.setChecked(True)

    def _describe(self, opened):
        label = "收起参数栏" if opened else "展开参数栏"
        self.setToolTip(label)
        self.setAccessibleName(label)
        self.setAccessibleDescription("设备与温频参数，" + ("已展开" if opened else "已收起"))

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Enter, Qt.Key_Return):
            self.click()
        else:
            super().keyPressEvent(event)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(QColor(palette_text("@on_dark_dim@")), 1.5) if self.hasFocus() else Qt.NoPen)
        p.setBrush(QColor(palette_text("@dark_hover@") if self.isDown() else palette_text("@dark_hover@")) if self.underMouse() or self.isDown() else Qt.NoBrush)
        p.drawRoundedRect(QRectF(4, 4, 36, 36), 6, 6)
        if self.isChecked():
            p.fillRect(QRectF(14, 15, 5, 14), _pulse_color("on_dark_muted", 80))
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(palette_text("@on_dark@") if self.isEnabled() else palette_text("@dim@")), 1.5))
        p.drawRoundedRect(QRectF(14, 15, 16, 14), 2.5, 2.5)
        p.drawLine(19, 15, 19, 29)


class Slide(QWidget):
    """只改变外层可见范围，内容保持原尺寸。反向时沿用当前帧。"""
    def __init__(self, child, horizontal=False):
        super().__init__()
        self.child = child
        self.horizontal = horizontal
        child.setParent(self)
        if not horizontal:
            self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.animation = QVariantAnimation(self)
        self.animation.setStartValue(0.)
        self.animation.setEndValue(1.)
        self.animation.setDuration(210)
        self.animation.setEasingCurve(QEasingCurve.InOutCubic)
        self.animation.valueChanged.connect(self._frame)
        self.animation.finished.connect(self._finish)

    def sizeHint(self):
        return self.child.sizeHint()

    def set_open(self, opened, animate):
        a = self.animation
        self.opened = opened
        if not animate:
            a.stop()
            self._finish()
            return
        self.show()
        a.setDirection(a.Forward if opened else a.Backward)
        if a.state() != a.Running:
            a.start()

    def _frame(self, fraction):
        if self.horizontal:
            self.setFixedWidth(round(self.child.width() * fraction))
        else:
            self.setFixedHeight(round(self.child.sizeHint().height() * fraction))

    def _finish(self):
        if self.opened and not self.horizontal:
            self.setMinimumHeight(0)
            self.setMaximumHeight(16777215)
        else:
            self._frame(float(self.opened))
        self.setVisible(self.opened)

    def resizeEvent(self, event):
        if self.horizontal:
            width = self.child.width()
            self.child.setGeometry(self.width()-width, 0, width, self.height())
        else:
            self.child.setGeometry(0, 0, self.width(), self.child.sizeHint().height())


class WaveformCanvas(FigureCanvasQTAgg):
    """滑动时只合成一次截取的画布，最终尺寸确定后才触发 Matplotlib 排版。"""
    preview = None

    def begin_slide(self):
        if self.preview is None and self.isVisible():
            self.preview = self.grab()

    def end_slide(self):
        if self.preview is not None:
            self.preview = None
            super().resizeEvent(QResizeEvent(self.size(), self.size()))
            self.update()

    def resizeEvent(self, event):
        if self.preview is None:
            super().resizeEvent(event)

    def paintEvent(self, event):
        if self.preview is None:
            return super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        painter.drawPixmap(self.rect(), self.preview)


class AssistantButton(QPushButton):
    def __init__(self):
        super().__init__("AI 实验助手")
        self.motion = system_motion()
        self.glow = transition(self, 180)
        self.setCursor(Qt.PointingHandCursor)

    def _fade(self, target):
        start = self.glow.currentValue() or 0.
        self.glow.stop()
        self.glow.setStartValue(start)
        self.glow.setEndValue(target)
        if self.motion:
            self.glow.start()
        else:
            self.glow.setCurrentTime(self.glow.duration())
        self.update()

    def enterEvent(self, event):
        super().enterEvent(event)
        self._fade(1.)

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self._fade(0.)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        box = self.rect().adjusted(1, 1, -1, -1)
        t = (self.glow.currentValue() or 0.) if self.isEnabled() else 0.
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(palette_text("@dark_hover@") if self.isDown() else palette_text("@dark_panel@")))
        painter.drawRoundedRect(box, 6, 6)
        if t:
            gradient = QLinearGradient(0, 0, self.width(), self.height())
            gradient.setColorAt(0, _pulse_color("dark_hover", int(200 * t)))
            gradient.setColorAt(1, _pulse_color("dark_edge", int(75 * t)))
            painter.setBrush(gradient)
            painter.drawRoundedRect(box, 6, 6)
            painter.setBrush(_pulse_color("on_dark_muted", int(80 * t)))
            for x, y in ((6, 9), (10, 5), (6, 17), (14, 9), (10, 13)):
                painter.drawEllipse(QPointF(x, y), 0.85, 0.85)
        if self.hasFocus() or self.isDown():
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(QColor(palette_text("@on_dark_dim@")), 1.5))
            painter.drawRoundedRect(box, 6, 6)
        painter.setPen(QColor(palette_text("@on_dark@") if self.isEnabled() else palette_text("@on_dark_dim@")))
        painter.drawText(self.rect(), Qt.AlignCenter, self.text())


class EventTitle(QLabel):
    def __init__(self, title):
        super().__init__(title)
        self.setContentsMargins(0, 0, 16, 0)
        self.pulse = transition(self, 220)
        self.pulse.setStartValue(0.)
        self.pulse.setEndValue(1.)

    def signal(self, enabled):
        self.pulse.stop()
        if enabled and self.isVisible():
            self.pulse.start()

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.pulse.state() == self.pulse.Running:
            t = self.pulse.currentValue()
            p = QPainter(self)
            p.setRenderHint(QPainter.Antialiasing)
            p.setPen(Qt.NoPen)
            p.setBrush(_pulse_color("signal", int(210 * (1 - t))))
            p.drawEllipse(QPointF(self.width()-8, self.height()/2), 2+5*t, 2+5*t)
