"""按温度和频率列出要做的实验。只填写界面，下发仍由用户点击。"""
from core.theme import palette_text

from PyQt5.QtCore import Qt
from core.ui_utils import FormDialog
from PyQt5.QtWidgets import (
    QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox, QPushButton,
    QTableWidget, QTableWidgetItem, QVBoxLayout,
)


def parse_list(text, cast=float):
    values = []
    for part in text.replace("，", ",").split(","):
        part = part.strip()
        if part:
            values.append(cast(part))
    return values


class MatrixDialog(FormDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("一次测几组")
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowContextHelpButtonHint)
        self.resize(560, 420)
        self.setStyleSheet(
            palette_text("QDialog { background: @paper@; }"
            "QLabel { color: @carbon@; font-size: 14px; }"
            "QLineEdit { background: @white@; color: @carbon@; border: 1px solid @border@;"
            " border-radius: 6px; padding: 4px 8px; }"
            "QTableWidget { background: @white@; color: @carbon@; gridline-color: @border_soft@;"
            " alternate-background-color: @paper@; }"
            "QHeaderView::section { background: @paper@; color: @carbon@; padding: 4px; }"
            "QPushButton { background: @white@; color: @carbon@; border: 1px solid @border@;"
            " border-radius: 6px; padding: 5px 12px; }")
        )
        self.parent_window = parent
        self.cells = []
        self.index = 0
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 18, 22, 16)
        layout.setSpacing(12)
        intro = QLabel(
            "只测一个温度、一个频率时，关掉这里，直接在左边填写。\n"
            "要测好几组时，写下温度和频率，点「列出组合」。"
            "「填到界面」只改左边的目标值，仪表仍要自己点「下发」。"
        )
        intro.setWordWrap(True)
        layout.addWidget(intro)
        row = QHBoxLayout()
        self.temp_edit = QLineEdit("30, 35, 40")
        self.freq_edit = QLineEdit("1.5, 2.0, 2.5")
        self.temp_edit.setPlaceholderText("例如 30, 35, 40")
        self.freq_edit.setPlaceholderText("例如 1.5, 2.0, 2.5")
        row.addWidget(QLabel("温度 ℃"))
        row.addWidget(self.temp_edit)
        row.addWidget(QLabel("频率 kHz"))
        row.addWidget(self.freq_edit)
        layout.addLayout(row)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["第几组", "温度 ℃", "频率 kHz", "做到哪了"])
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.table.setAlternatingRowColors(True)
        layout.addWidget(self.table, 1)
        self.status = QLabel("还没有列出组合。写好温度和频率后，点「列出组合」。")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        buttons = QHBoxLayout()
        build_btn = QPushButton("列出组合")
        apply_btn = QPushButton("填到界面")
        next_btn = QPushButton("下一组")
        close_btn = QPushButton("关闭")
        build_btn.clicked.connect(self._build)
        apply_btn.clicked.connect(self._apply)
        next_btn.clicked.connect(self._next)
        close_btn.clicked.connect(self.accept)
        for btn in (build_btn, apply_btn, next_btn):
            buttons.addWidget(btn)
        buttons.addStretch()
        buttons.addWidget(close_btn)
        layout.addLayout(buttons)

    def _build(self):
        try:
            temps = parse_list(self.temp_edit.text())
            freqs = parse_list(self.freq_edit.text())
        except ValueError:
            QMessageBox.warning(self, "数字不对", "温度和频率必须是数字，中间用逗号隔开。")
            return
        if not temps or not freqs:
            QMessageBox.warning(self, "还没写全", "温度和频率至少各写一个。")
            return
        if any(t < 0 or t > 100 or t != int(t) for t in temps):
            QMessageBox.warning(self, "温度超限", "温控表只接受 0 到 100 的整数温度。")
            return
        if any(f <= 0 or f > 65.535 for f in freqs):
            QMessageBox.warning(self, "频率超限", "频率须在信号源允许范围内。")
            return
        self.cells = [(t, f) for t in temps for f in freqs]
        self.index = 0
        self.table.setRowCount(len(self.cells))
        for i, (temp, freq) in enumerate(self.cells):
            for c, text in enumerate((str(i + 1), f"{temp:.0f}", f"{freq:.3f}", "还没做")):
                self.table.setItem(i, c, QTableWidgetItem(text))
        self.status.setText(f"一共 {len(self.cells)} 组。现在是第 1 组。")

    def _apply(self):
        if not self.cells:
            self._build()
        if not self.cells or self.parent_window is None:
            return
        temp, freq = self.cells[self.index]
        self.parent_window.temp_input.setValue(temp)
        self.parent_window.sig_freq_input.setValue(freq)
        self.table.item(self.index, 3).setText("已填到界面，请自己下发")
        self.status.setText(
            f"第 {self.index + 1} 组已填到左边：{temp:.0f} ℃、{freq:.3f} kHz。"
            "请核对后，分别点温度和频率旁边的「下发」。"
        )
        if hasattr(self.parent_window, "_show_status"):
            self.parent_window._show_status(self.status.text())

    def _next(self):
        if not self.cells:
            return
        if self.index < len(self.cells) - 1:
            self.table.item(self.index, 3).setText("这组先放下")
            self.index += 1
            self.status.setText(f"现在是第 {self.index + 1} / {len(self.cells)} 组。")
        else:
            self.status.setText("已经是最后一组。")
