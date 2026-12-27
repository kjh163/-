"""AI 实验助手（DeepSeek版）。

设计要点：
- 对话与实验状态解耦：本地核对使用完整记录，聊天只附阶段和学生主动发送的问答；
- 计划与执行解耦：模型只输出白名单动作，必须经过校验和人工确认；
- 所有请求/回复/计划/执行结果写入 data/ai_sessions/*.jsonl，便于论文复现；
- 不依赖 openai SDK，使用标准库直连 DeepSeek 的 OpenAI 兼容接口。
"""

from __future__ import annotations
from core.theme import palette_text

import html
import re
import threading
import time
from queue import Empty, SimpleQueue
from typing import Any, Dict, List, Optional

from PyQt5.QtCore import Qt, QObject, QPointF, QTimer, pyqtSignal
from PyQt5.QtGui import QColor, QPainter, QPolygonF, QTextCursor
from PyQt5.QtWidgets import (
    QApplication,
    QHeaderView,
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QStyle,
    QStyleOptionComboBox,
    QStyleOptionSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from .ui_utils import FormDialog
from .ai_context import build_context, local_reading_report, review_lines, stage_brief
from .measurements import make_group
from .ai_logger import AISessionLogger
from .ai_plan import (
    PlanExecutor,
    extract_plan,
    plan_contains_motion,
    plan_rows,
)
from .deepseek_client import (
    DEFAULT_BASE_URL,
    DEFAULT_MODEL,
    SUPPORTED_MODELS,
    DeepSeekClient,
    DeepSeekConfig,
    mask_key,
)

SYSTEM_PROMPT = """你是“声速测量实验上位机”的 AI 实验助手，服务对象是大学物理实验的学生和教师。
实验用共振干涉法（驻波法）测声速：步进电机带动接收端移动，下位机回传声压与位置，
上位机绘制声压-距离曲线、拟合波长，并用 v=λf 与 v=331.3+0.606T 比较。

你的任务：
1. 结合实验阶段与学生的问题，解释现象、分析误差、给出下一步建议；
2. 学生要求操作设备时，生成安全、可执行的分步计划；
3. 需要写实验报告时，给出结构化、可引用的分析文字。

必须遵守：
- 工作台不会上传读数和波形。只能使用学生在本轮问题里明确提供的数据，缺项时说明无法判断，绝不编造。
- 先给结论，再给依据；中文回答，简洁分点，避免空话。
- 必须区分实测声速、显示插值、拟合曲线和理论对照。不得建议修改原始数据或读数去贴近理论声速。
- 趋势拟合、散点和相关系数只能使用原始实验点。不得把插值点、补点或平滑点说成实验点。相关系数只称 R，不称 R²。样本不足时不得编造拟合或 R。
- 导入回放只能称回放声速且非实测；离线模拟只能称模拟声速且非实测。只有真实采集才能称实测声速或实验声速。
- 必须区分当前设定温度/频率与记录条件温度/频率。没有记录快照时，记录条件写“未记录”，不得把当前设定写成实验条件。
- 若记录频率缺失而结果按当前设定估算，必须明确说“按当前设定估算、非实测”。
- 本地确定性诊断不是你的推理结论。你可以解释它，但不要把它说成模型已经做出的决定。
- 若快照含不确定度、交叉验证离散度和质量原因，据此解释误差，不要空泛地说“注意误差”。
- 不生成串口十六进制帧，不讨论底层寄存器；你只调用白名单动作。
- 涉及电机运动/开始测量时，必须提醒学生确认现场安全、行程小于 500 mm。
- 不要建议拆机、绕过限位、修改串口协议或关闭急停。
- 温度与频率操作仅填写界面数值，需要用户点击下发。计划中不要将填值与启动测量混在一起。
- 每次开始测量必须安排停止。只按极小值间距计算波长，极大值用于对照。
- 纯知识问答不要输出计划；只有用户明确要求“设置/开始/停止/做实验/生成计划”时才输出计划。

需要控制设备时，在回答最后另起一行输出：
[PLAN_JSON]{"plan_name":"计划名","summary":"一句话说明","steps":[{"action":"start_measurement","delay":5,"description":"采集 5 秒"},{"action":"stop_measurement"}]}

可用 action 仅限（参数越界会被上位机拒绝）：
- set_speed: {"speed": 0-255}
- set_direction: {"dir": 0 后退 / 1 前进}
- set_temperature: {"value": 0-100 ℃}
- set_frequency: {"value": 0.001-100000 kHz}
- start_measurement: {}
- stop_measurement: {}
- estop: {}
- delay: {"seconds": 0-60}
最多 20 步，总等待不超过 180 秒；delay 字段表示该步执行后等待几秒。
"""


# ────────────────────────────────────────────────────────────────
# 线程
# ────────────────────────────────────────────────────────────────
class DeepSeekWorker(QObject):
    """网络线程只写队列，界面按帧合并更新，取消无需等待网络超时。"""

    done = pyqtSignal(str, dict)
    failed = pyqtSignal(str)
    cancelled = pyqtSignal()
    finished = pyqtSignal()
    partial = pyqtSignal(str)

    def __init__(self, client, messages, parent, stream=False):
        super().__init__(parent)
        self.client = client
        self.messages = messages
        self.stream = stream
        self.events = SimpleQueue()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._drain)

    def start(self):
        self.timer.start(45)
        threading.Thread(target=self.run, daemon=True).start()

    def isRunning(self):
        return self.timer.isActive()

    def run(self):
        try:
            callback = self.events.put if self.stream else None
            self.events.put(self.client.chat(self.messages, on_delta=callback))
        except Exception as exc:
            self.events.put(exc)

    def _drain(self):
        chunks = []
        while True:
            try:
                item = self.events.get_nowait()
            except Empty:
                if chunks:
                    self.partial.emit("".join(chunks))
                return
            if isinstance(item, str):
                chunks.append(item)
                continue
            self.timer.stop()
            if isinstance(item, Exception):
                self.failed.emit(str(item))
            else:
                self.done.emit(*item)
            self.finished.emit()
            self.deleteLater()
            return

    def cancel(self):
        self.timer.stop()
        self.client.cancel()
        self.cancelled.emit()
        self.finished.emit()
        self.deleteLater()


class _ChatInput(QPlainTextEdit):
    submit = pyqtSignal()

    composing = False

    def inputMethodEvent(self, event):
        self.composing = bool(event.preeditString())
        super().inputMethodEvent(event)

    def keyPressEvent(self, event):
        if event.key() not in (Qt.Key_Return, Qt.Key_Enter):
            return super().keyPressEvent(event)
        event.accept()
        if self.composing or event.isAutoRepeat():
            return
        if event.modifiers() & Qt.ShiftModifier:
            self.insertPlainText("\n")
        elif not event.modifiers() & (Qt.ControlModifier | Qt.AltModifier | Qt.MetaModifier):
            self.submit.emit()


# ────────────────────────────────────────────────────────────────
# 设置对话框
# ────────────────────────────────────────────────────────────────
def _draw_settings_arrow(widget, rect, up=False):
    """Keep arrows visible with the warm QSS on native Windows and HiDPI."""
    if rect.isEmpty():
        return
    x, y = rect.center().x(), rect.center().y()
    shift = -1 if up else 1
    poly = QPolygonF([
        QPointF(x-4, y-shift*2), QPointF(x+4, y-shift*2),
        QPointF(x, y+shift*2),
    ])
    painter = QPainter(widget)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor(palette_text("@secondary@") if widget.isEnabled() else palette_text("@border_dark@")))
    painter.drawPolygon(poly)
    painter.end()


class _SettingsCombo(QComboBox):
    def paintEvent(self, event):
        super().paintEvent(event)
        opt = QStyleOptionComboBox()
        self.initStyleOption(opt)
        rect = self.style().subControlRect(QStyle.CC_ComboBox, opt, QStyle.SC_ComboBoxArrow, self)
        _draw_settings_arrow(self, rect)


class _SettingsSpin(QDoubleSpinBox):
    def paintEvent(self, event):
        super().paintEvent(event)
        opt = QStyleOptionSpinBox()
        self.initStyleOption(opt)
        for sub, up in ((QStyle.SC_SpinBoxUp, True), (QStyle.SC_SpinBoxDown, False)):
            rect = self.style().subControlRect(QStyle.CC_SpinBox, opt, sub, self)
            _draw_settings_arrow(self, rect, up=up)


class AISettingsDialog(FormDialog):
    def __init__(self, config: DeepSeekConfig, parent: Optional[QWidget] = None):
        super().__init__(parent)
        from PyQt5.QtWidgets import QScrollArea, QSizePolicy

        self.setObjectName("aiSettings")
        self.setWindowTitle("AI 设置 · DeepSeek")
        screen = self.screen().availableGeometry() if self.screen() is not None else None
        max_w = 620 if screen is None else max(380, screen.width() - 48)
        max_h = 490 if screen is None else max(360, screen.height() - 80)
        self.setMinimumSize(min(430, max_w), min(390, max_h))
        self.resize(min(620, max_w), min(490, max_h))
        self._config = config
        self._worker: Optional[DeepSeekWorker] = None
        self.result_config: Optional[DeepSeekConfig] = None
        self.setStyleSheet(palette_text("""
            QDialog#aiSettings {
                background:@paper@; color:@carbon@;
                font-family:Source Han Sans CN;
                font-size:13px;
            }
            QLabel { color:@carbon@; font-size:13px; }
            QFrame#settingsHeader {
                background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 @carbon@,stop:1 @dark_panel@);
                border:none; border-radius:8px;
            }
            QLabel#settingsTitle { color:@on_dark@; font-size:18px; font-weight:bold; }
            QLabel#settingsSubtitle { color:@on_dark_muted@; font-size:13px; }
            QFrame#settingsFields { background:@surface@; border:none; border-radius:8px; }
            QLabel#sectionTitle { color:@carbon@; font-size:14px; font-weight:bold; }
            QLabel#fieldLabel { color:@carbon@; font-size:13px; font-weight:bold; }
            QLabel#settingsTip { color:@secondary@; font-size:12px; }
            QLabel#settingsLink { color:@carbon@; font-size:12px; }
            QScrollArea#settingsScroll { background:transparent; border:none; }
            QScrollArea#settingsScroll > QWidget > QWidget { background:transparent; }
            QLineEdit, QComboBox, QDoubleSpinBox {
                background:@white@; color:@carbon@;
                border:1px solid @border@; border-radius:6px;
                padding:4px 8px; font-size:13px; min-height:24px;
                selection-background-color:@selection@; selection-color:@carbon@;
            }
            QLineEdit:hover, QComboBox:hover, QDoubleSpinBox:hover,
            QLineEdit:focus, QComboBox:focus, QDoubleSpinBox:focus {
                border-color:@carbon@;
            }
            QComboBox QLineEdit { border:none; background:transparent; padding:0; }
            QComboBox::drop-down { width:22px; border-left:1px solid @border@;
                background:@paper@; border-top-right-radius:6px; border-bottom-right-radius:6px; }
            QComboBox QAbstractItemView { background:@surface@; color:@carbon@;
                border:1px solid @border@; selection-background-color:@hover@;
                selection-color:@carbon@; }
            QDoubleSpinBox::up-button, QDoubleSpinBox::down-button {
                background:@paper@; border-left:1px solid @border@; width:22px;
            }
            QDoubleSpinBox::up-button { border-bottom:1px solid @border@; border-top-right-radius:6px; }
            QDoubleSpinBox::down-button { border-bottom-right-radius:6px; }
            QComboBox::down-arrow, QDoubleSpinBox::up-arrow, QDoubleSpinBox::down-arrow {
                image:none;
            }
            QCheckBox { color:@carbon@; font-size:13px; spacing:6px; }
            QPushButton { background:@surface@; color:@carbon@;
                border:1px solid @border@; border-radius:6px; font-size:13px;
                padding:4px 14px; min-height:24px; }
            QPushButton:hover, QPushButton:focus { background:@paper@; border-color:@carbon@; }
            QPushButton:pressed { background:@selection@; }
            QPushButton#saveBtn { background:@carbon@; color:@white@;
                border:none; font-weight:bold; min-width:82px; }
            QPushButton#saveBtn:hover, QPushButton#saveBtn:focus { background:@primary_hover@; }
            QPushButton#saveBtn:pressed { background:@primary_pressed@; }
            QPushButton#testBtn { color:@carbon@; border-color:@border_dark@; background:@hover@; }
            QPushButton#testBtn:hover, QPushButton#testBtn:focus { background:@selection@; border-color:@carbon@; }
            QPushButton:disabled, QPushButton#testBtn:disabled, QPushButton#saveBtn:disabled {
                color:@secondary@; border-color:@border@; background:@disabled@; }
            QScrollBar:vertical { background:@paper@; width:8px; border-radius:4px; }
            QScrollBar::handle:vertical { background:@border_dark@; min-height:24px; border-radius:4px; }
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height:0; }
            QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background:transparent; }
        """))

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 14, 14, 12)
        root.setSpacing(10)

        header = QFrame()
        header.setObjectName("settingsHeader")
        header_layout = QVBoxLayout(header)
        header_layout.setContentsMargins(14, 10, 14, 10)
        header_layout.setSpacing(3)
        title = QLabel("AI 设置")
        title.setObjectName("settingsTitle")
        header_layout.addWidget(title)
        subtitle = QLabel("DeepSeek · 在线问答连接")
        subtitle.setObjectName("settingsSubtitle")
        header_layout.addWidget(subtitle)
        root.addWidget(header)

        scroll = QScrollArea()
        scroll.setObjectName("settingsScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        body = QWidget()
        form = QVBoxLayout(body)
        form.setContentsMargins(0, 0, 3, 0)
        form.setSpacing(9)

        fields = QFrame()
        fields.setObjectName("settingsFields")
        grid = QGridLayout(fields)
        grid.setContentsMargins(14, 12, 14, 12)
        grid.setHorizontalSpacing(13)
        grid.setVerticalSpacing(9)
        grid.setColumnStretch(1, 1)

        section = QLabel("连接参数")
        section.setObjectName("sectionTitle")
        grid.addWidget(section, 0, 0, 1, 2)
        def field_label(text, buddy, row):
            label = QLabel(text)
            label.setObjectName("fieldLabel")
            label.setBuddy(buddy)
            grid.addWidget(label, row, 0, Qt.AlignVCenter)

        self.key_edit = QLineEdit()
        self.key_edit.setEchoMode(QLineEdit.Password)
        self.key_edit.setMinimumWidth(0)
        if config.source == "env":
            self.key_edit.setPlaceholderText(f"已从环境变量读取（{mask_key(config.api_key)}）")
        else:
            self.key_edit.setPlaceholderText("sk-...")
            self.key_edit.setText(config.api_key)
        field_label("API Key", self.key_edit, 1)
        key_row = QHBoxLayout()
        key_row.setSpacing(9)
        key_row.addWidget(self.key_edit, 1)
        self.show_key = QCheckBox("显示")
        self.show_key.toggled.connect(
            lambda on: self.key_edit.setEchoMode(
                QLineEdit.Normal if on else QLineEdit.Password
            )
        )
        key_row.addWidget(self.show_key)
        grid.addLayout(key_row, 1, 1)

        self.base_edit = QLineEdit(config.base_url or DEFAULT_BASE_URL)
        self.base_edit.setMinimumWidth(0)
        field_label("Base URL", self.base_edit, 2)
        grid.addWidget(self.base_edit, 2, 1)

        self.model_combo = _SettingsCombo()
        self.model_combo.setEditable(True)
        self.model_combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.model_combo.setMinimumContentsLength(10)
        for model in SUPPORTED_MODELS:
            self.model_combo.addItem(model)
        if config.model and self.model_combo.findText(config.model) < 0:
            self.model_combo.addItem(config.model)
        self.model_combo.setCurrentText(config.model or DEFAULT_MODEL)
        field_label("模型", self.model_combo, 3)
        grid.addWidget(self.model_combo, 3, 1)

        self.timeout_spin = _SettingsSpin()
        self.timeout_spin.setRange(5, 300)
        self.timeout_spin.setValue(config.timeout)
        self.timeout_spin.setDecimals(0)
        field_label("超时（秒）", self.timeout_spin, 4)
        grid.addWidget(self.timeout_spin, 4, 1)

        link = QLabel(
            palette_text('<a href="https://platform.deepseek.com/api_keys" style="color:@carbon@;">'
            '在 DeepSeek 开放平台获取 API Key</a>')
        )
        link.setObjectName("settingsLink")
        link.setOpenExternalLinks(True)
        link.setWordWrap(True)
        grid.addWidget(link, 5, 1)
        form.addWidget(fields)

        privacy = QLabel("隐私与数据")
        privacy.setObjectName("sectionTitle")
        form.addWidget(privacy)
        tip = QLabel(
            "Key 保存在本机 config/deepseek.json，不写日志；"
            "优先读取 DEEPSEEK_API_KEY 环境变量。\n"
            "测试只发探测请求；提问发送实验阶段与最近八轮对话，"
            "不附带工作台读数。请勿输入隐私信息。"
        )
        tip.setObjectName("settingsTip")
        tip.setWordWrap(True)
        tip.setAlignment(Qt.AlignLeft | Qt.AlignTop)
        tip.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Minimum)
        form.addWidget(tip)
        form.addStretch()
        scroll.setWidget(body)
        root.addWidget(scroll, 1)

        self.status = QLabel("")
        self.status.setObjectName("settingsStatus")
        self.status.setWordWrap(True)
        self.status.setStyleSheet(palette_text("font-size: 12px; color: @secondary@;"))
        self.status.hide()
        root.addWidget(self.status)

        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        self.test_btn = QPushButton("测试连接")
        self.test_btn.setObjectName("testBtn")
        self.test_btn.setAutoDefault(False)
        self.test_btn.clicked.connect(self._test)
        buttons.addWidget(self.test_btn)
        buttons.addStretch()
        cancel_btn = QPushButton("取消")
        cancel_btn.setObjectName("cancelBtn")
        cancel_btn.setAutoDefault(False)
        cancel_btn.clicked.connect(self.reject)
        save_btn = QPushButton("保存")
        save_btn.setObjectName("saveBtn")
        save_btn.setAutoDefault(False)
        save_btn.clicked.connect(self._save)
        buttons.addWidget(cancel_btn)
        buttons.addWidget(save_btn)
        root.addLayout(buttons)

    def _set_settings_status(self, text: str, color: str = palette_text("@secondary@")) -> None:
        self.status.setText(text)
        self.status.setStyleSheet(f"font-size: 12px; color: {color};")
        self.status.setVisible(bool(text))

    def _current_config(self) -> DeepSeekConfig:
        key = self.key_edit.text().strip()
        if not key and self._config.source == "env":
            key = self._config.api_key
        return DeepSeekConfig(
            api_key=key,
            base_url=self.base_edit.text().strip().rstrip("/") or DEFAULT_BASE_URL,
            model=self.model_combo.currentText().strip() or DEFAULT_MODEL,
            timeout=max(5.0, self.timeout_spin.value()),
            temperature=self._config.temperature,
            max_tokens=self._config.max_tokens,
            source=self._config.source,
        )

    def _validate(self) -> Optional[DeepSeekConfig]:
        cfg = self._current_config()
        if not cfg.api_key:
            self._set_settings_status("请先填写 API Key（或设置 DEEPSEEK_API_KEY 环境变量）。", palette_text("@attention@"))
            return None
        if not cfg.base_url.startswith(("http://", "https://")):
            self._set_settings_status("Base URL 必须以 http:// 或 https:// 开头。", palette_text("@attention@"))
            return None
        return cfg

    def _test(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            return
        cfg = self._validate()
        if cfg is None:
            return
        self.test_btn.setEnabled(False)
        self._set_settings_status("正在测试连接…")
        client = DeepSeekClient(cfg)
        self._worker = DeepSeekWorker(
            client,
            [
                {"role": "system", "content": "只回复 OK。"},
                {"role": "user", "content": "请回复 OK"},
            ],
            self,
        )
        self._worker.done.connect(self._test_done)
        self._worker.failed.connect(self._test_failed)
        self._worker.cancelled.connect(lambda: self._test_failed("已取消"))
        self._worker.finished.connect(lambda: self.test_btn.setEnabled(True))
        self._worker.finished.connect(lambda: setattr(self, "_worker", None))
        self._worker.start()

    def _test_done(self, text: str, meta: dict) -> None:
        self._set_settings_status(
            f"连接成功：{meta.get('model', '')} 返回“{text[:40]}”"
            f"（{meta.get('latency_ms', 0)} ms）。"
        )
        self.status.setStyleSheet(palette_text("font-size: 12px; color: @carbon@;"))

    def _test_failed(self, error: str) -> None:
        self._set_settings_status(f"连接失败：{error}")
        self.status.setStyleSheet(palette_text("font-size: 12px; color: @attention@;"))

    def _save(self) -> None:
        cfg = self._validate()
        if cfg is None:
            return
        # 环境变量来源且输入框留空时，不把环境变量里的 Key 复制进配置文件
        if self._config.source == "env" and not self.key_edit.text().strip():
            cfg.api_key = ""
        try:
            cfg.save()
        except OSError as exc:
            QMessageBox.critical(self, "保存失败", f"无法写入配置：{exc}")
            return
        self.result_config = DeepSeekConfig.load()
        self.accept()

    def reject(self) -> None:  # 关闭时取消测试线程
        if self._worker is not None and self._worker.isRunning():
            self._worker.cancel()
        super().reject()

    def accept(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            self._worker.cancel()
        super().accept()


# ────────────────────────────────────────────────────────────────
# 首次使用：API Key 引导
# ────────────────────────────────────────────────────────────────
class APIKeyPromptDialog(FormDialog):
    """本地没有 Key 时，在第一次打开助手时引导填写。

    提供两条路径：
    - 直接输入 Key，保存后继续；
    - 勾选“不再提示”，稍后从「AI 设置」里填写。
    """

    def __init__(self, config: DeepSeekConfig, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.config = config
        self.result_config: Optional[DeepSeekConfig] = None
        self.dismissed = False
        self.setWindowTitle("配置 DeepSeek API Key")
        self.setModal(True)
        self.setMinimumWidth(430)
        self.setStyleSheet(
            palette_text("""
            QDialog { background: @paper@; font-family:Source Han Sans CN; }
            QLabel#keyTitle { font-size: 18px; font-weight:bold; color: @carbon@; }
            QLabel#keyBody { color: @carbon@; font-size: 13px; }
            QLabel#keyHint { color: @secondary@; font-size: 13px; }
            QLabel#keyLink { color: @carbon@; font-size: 13px; }
            QLineEdit {
                border: 1px solid @border@; border-radius: 6px;
                padding: 7px 9px; font-size: 14px; background: @surface@;
            }
            QLineEdit:focus { border: 1px solid @carbon@; }
            QCheckBox { color: @carbon@; font-size: 13px; }
            QPushButton#keyPrimary {
                background: @carbon@; color: @white@; border: none;
                border-radius: 6px; padding: 8px 18px; font-weight:bold;
            }
            QPushButton#keyPrimary:hover { background: @primary_hover@; }
            QPushButton#keyGhost {
                background: @surface@; color: @carbon@;
                border: 1px solid @border@; border-radius: 6px; padding: 8px 14px;
            }
            QPushButton#keyGhost:hover { border-color: @carbon@; color: @carbon@; }
            """)
        )

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 22, 24, 18)
        root.setSpacing(10)

        title = QLabel("配置 DeepSeek API Key")
        title.setObjectName("keyTitle")
        root.addWidget(title)

        body = QLabel(
            "在线问答需要配置 DeepSeek 模型。请粘贴 API Key；"
            "Key 保存在本机配置文件，不写入日志，连接时用于身份验证。"
        )
        body.setObjectName("keyBody")
        body.setWordWrap(True)
        root.addWidget(body)

        key_row = QHBoxLayout()
        key_row.setSpacing(8)
        key_label = QLabel("API Key")
        key_label.setObjectName("keyBody")
        key_label.setFixedWidth(64)
        key_row.addWidget(key_label)
        self.key_edit = QLineEdit()
        self.key_edit.setEchoMode(QLineEdit.Password)
        self.key_edit.setPlaceholderText("sk-...")
        key_row.addWidget(self.key_edit, 1)
        root.addLayout(key_row)

        self.show_key = QCheckBox("显示 Key")
        self.show_key.toggled.connect(self._toggle_echo)
        root.addWidget(self.show_key)

        hint = QLabel(
            "也可以先不填：勾选下方“不再提示”，之后在助手右上角「AI 设置」中配置。"
        )
        hint.setObjectName("keyHint")
        hint.setWordWrap(True)
        root.addWidget(hint)

        link = QLabel(
            palette_text('获取 Key：<a href="https://platform.deepseek.com/api_keys" style="color:@carbon@;">'
            "platform.deepseek.com/api_keys</a>")
        )
        link.setObjectName("keyLink")
        link.setOpenExternalLinks(True)
        root.addWidget(link)

        self.dismiss_check = QCheckBox("不再提示，稍后在「AI 设置」中填写")
        root.addWidget(self.dismiss_check)

        root.addSpacing(4)
        buttons = QHBoxLayout()
        buttons.addStretch()
        later = QPushButton("暂不配置")
        later.setObjectName("keyGhost")
        later.clicked.connect(self._later)
        buttons.addWidget(later)
        save = QPushButton("保存并继续")
        save.setObjectName("keyPrimary")
        save.setAutoDefault(False)
        save.clicked.connect(self._save)
        buttons.addWidget(save)
        root.addLayout(buttons)

    def _toggle_echo(self, checked: bool) -> None:
        self.key_edit.setEchoMode(QLineEdit.Normal if checked else QLineEdit.Password)

    def _build_config(self, api_key: str, prompt_dismissed: bool) -> DeepSeekConfig:
        return DeepSeekConfig(
            api_key=api_key,
            base_url=self.config.base_url,
            model=self.config.model,
            timeout=self.config.timeout,
            temperature=self.config.temperature,
            max_tokens=self.config.max_tokens,
            prompt_dismissed=prompt_dismissed,
            source="file",
        )

    def _save(self) -> None:
        key = self.key_edit.text().strip()
        if not key:
            QMessageBox.warning(self, "还没有填写", "请输入 DeepSeek API Key，或点“暂不配置”。")
            self.key_edit.setFocus()
            return
        cfg = self._build_config(key, False)
        try:
            cfg.save()
        except OSError as exc:
            QMessageBox.critical(self, "保存失败", f"无法写入配置文件：{exc}")
            return
        self.result_config = cfg
        self.accept()

    def _later(self) -> None:
        if not self.dismiss_check.isChecked():
            self.reject()
            return
        if self._save_dismissed():
            self.reject()

    def _save_dismissed(self) -> bool:
        if self.dismissed:
            return True
        cfg = self._build_config(self.config.api_key, True)
        try:
            cfg.save()
        except OSError as exc:
            QMessageBox.critical(self, "保存失败", f"无法写入配置文件：{exc}")
            return False
        self.dismissed = True
        return True

    def reject(self) -> None:
        # 勾选“不再提示”后直接关窗，也应该记住这个选择
        if self.dismiss_check.isChecked() and not self.dismissed:
            if not self._save_dismissed():
                return
        super().reject()


# ────────────────────────────────────────────────────────────────
# 主助手窗口
# ────────────────────────────────────────────────────────────────
class AIAssistantDialog(FormDialog):
    def __init__(self, main_window: Any, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.main = main_window
        self.setWindowTitle("AI 实验助手")
        self.setMinimumSize(640, 480)
        screen = self.screen().availableGeometry()
        self.resize(min(1060, screen.width() - 40), min(780, screen.height() - 50))
        self.setModal(False)

        self.config = DeepSeekConfig.load()
        self.logger: Optional[AISessionLogger] = None
        try:
            self.logger = AISessionLogger()
        except OSError:
            self.logger = None

        self._history: List[Dict[str, str]] = []
        self._context: Dict[str, Any] = {}
        self._plan: Optional[Dict[str, Any]] = None
        self._raw_plan: str = ""
        self._worker: Optional[DeepSeekWorker] = None
        self._executor: Optional[PlanExecutor] = None
        self._busy = False
        self._last_reply = ""
        self._stream_text = ""
        self._stream_start = None

        self._build_ui()
        self._apply_style()
        self._refresh_context()
        self._refresh_config_state()
        self._live_timer = QTimer(self)
        self._live_timer.timeout.connect(self._refresh_context)
        self._welcome()
        if self.logger:
            self.logger.log(
                "config_loaded",
                config=self.config.public_dict(),
                log_path=self.logger.relative_path(),
            )

    # ── 界面 ────────────────────────────────────────────────────
    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        header = QFrame()
        header.setObjectName("aiHeader")
        hl = QHBoxLayout(header)
        hl.setContentsMargins(16, 8, 16, 8)
        hl.setSpacing(8)
        logo = QLabel()
        logo.setPixmap(QApplication.windowIcon().pixmap(40, 40))
        hl.addWidget(logo)
        title = QLabel("AI 实验助手")
        title.setObjectName("aiTitle")
        hl.addWidget(title)
        self.status_badge = QLabel()
        self.status_badge.setObjectName("aiBadge")
        hl.addWidget(self.status_badge)
        hl.addStretch()
        self.settings_btn = QPushButton("AI 设置")
        self.settings_btn.clicked.connect(self._open_settings)
        hl.addWidget(self.settings_btn)
        self.new_btn = QPushButton("＋ 新对话")
        self.new_btn.clicked.connect(self._new_chat)
        hl.addWidget(self.new_btn)
        root.addWidget(header)

        stage_bar = QFrame()
        stage_bar.setObjectName("aiStageBar")
        stage_layout = QHBoxLayout(stage_bar)
        stage_layout.setContentsMargins(16, 8, 16, 8)
        stage_layout.setSpacing(8)
        self.stage_labels = []
        for name in ("实验前规划", "采集与校验", "测后复核", "报告审核"):
            chip = QLabel(name)
            chip.setObjectName("aiStage")
            chip.setAlignment(Qt.AlignCenter)
            stage_layout.addWidget(chip, 1)
            self.stage_labels.append(chip)
        root.addWidget(stage_bar)

        body = QHBoxLayout()
        root.addLayout(body, 1)
        side = QFrame()
        side.setObjectName("aiSide")
        side.setFixedWidth(224)
        self.side = side
        sl = QVBoxLayout(side)
        self._side_layout = sl
        sl.setContentsMargins(16, 12, 16, 12)
        sl.setSpacing(8)
        bar = QHBoxLayout()
        label = QLabel("当前状态")
        label.setObjectName("sideTitle")
        bar.addWidget(label)
        self.context_label = QLabel()
        self.context_label.setObjectName("aiState")
        bar.addWidget(self.context_label, 0, Qt.AlignRight)
        sl.addLayout(bar)
        values = QGridLayout()
        values.setVerticalSpacing(8)
        self.metrics = {}
        for row, text in enumerate(("当前设定温度", "当前设定频率", "记录条件", "采样点", "极小 / 极大", "小车")):
            values.addWidget(QLabel(text), row, 0)
            value = QLabel("—")
            value.setObjectName("metric")
            value.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            value.setWordWrap(True)
            values.addWidget(value, row, 1)
            self.metrics[text] = value
        sl.addLayout(values)
        self.local_btn = QPushButton("核对读数")
        self.local_btn.setObjectName("local")
        self.local_btn.clicked.connect(self._local_check)
        sl.addWidget(self.local_btn)
        label = self.prompt_title = QLabel("推荐提问")
        label.setObjectName("sideTitle")
        sl.addWidget(label)
        self.shortcuts = []
        self._shortcut_prompts = {}
        for title, prompt in (
            ("分析这次波形", "结合当前曲线和极大、极小值，分析波形质量和异常点。"),
            ("排查误差", "结合当前读数和来源，列出主要误差来源和可验证的改进办法。不要把回放或模拟写成实测。"),
            ("下一步怎么做", "根据当前实验进度，说明下一步怎么操作，还缺哪些数据。"),
            ("写实验小结", "根据现有读数写一段实验小结，包含计算、误差及结论，并标明数据来源和记录条件。"),
            ("拟定测量计划", "请根据当前设备状态拟定测量计划，包含停止步骤，等待我确认。"),
        ):
            button = QPushButton(title)
            button.setObjectName("aiChip")
            button.setToolTip(prompt)
            button.clicked.connect(lambda _, p=prompt: self._quick_send(p))
            sl.addWidget(button)
            self.shortcuts.append(button)
            self._shortcut_prompts[title] = button
        sl.addStretch()
        body.addWidget(side)

        pane = QVBoxLayout()
        pane.setContentsMargins(16, 12, 16, 12)
        pane.setSpacing(8)
        body.addLayout(pane, 1)
        self.evidence_view = QTextBrowser()
        self.evidence_view.setObjectName("aiEvidence")
        self.evidence_view.setOpenLinks(False)
        self.evidence_view.setMinimumHeight(120)
        self.evidence_view.document().setDocumentMargin(12)
        pane.addWidget(self.evidence_view, 2)
        self.chat_view = QTextBrowser()
        self.chat_view.setObjectName("aiChat")
        self.chat_view.setOpenLinks(False)
        self.chat_view.document().setDocumentMargin(8)
        self.chat_view.setMinimumHeight(68)
        self.chat_view.hide()
        pane.addWidget(self.chat_view, 1)
        self.status_line = QLabel("")
        self.status_line.setObjectName("aiFooter")
        self.status_line.setWordWrap(True)
        self.status_line.hide()
        self.shortcut_bar = QFrame()
        self.shortcut_row = QHBoxLayout(self.shortcut_bar)
        self.shortcut_row.setContentsMargins(0, 0, 0, 0)
        self.shortcut_row.setSpacing(4)
        self.shortcut_bar.hide()
        self.shortcut_row.addWidget(self.status_line, 1)
        pane.insertWidget(0, self.shortcut_bar)

        # 计划卡片
        self.plan_box = QGroupBox("AI 实验计划")
        self.plan_box.setObjectName("aiPlanBox")
        self.plan_box.setVisible(False)
        pl = QVBoxLayout(self.plan_box)
        pl.setContentsMargins(10, 8, 10, 8)
        pl.setSpacing(6)
        self.plan_summary = QLabel("")
        self.plan_summary.setTextFormat(Qt.PlainText)
        self.plan_summary.setWordWrap(True)
        self.plan_summary.setMaximumHeight(50)
        self.plan_summary.setObjectName("aiPlanSummary")
        pl.addWidget(self.plan_summary)

        self.plan_table = QTableWidget(0, 5)
        self.plan_table.setHorizontalHeaderLabels(["步骤", "动作", "参数", "说明", "状态"])
        self.plan_table.verticalHeader().setVisible(False)
        self.plan_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.plan_table.setSelectionMode(QTableWidget.NoSelection)
        self.plan_table.setFixedHeight(112)
        self.plan_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.plan_table.horizontalHeader().setSectionResizeMode(3, QHeaderView.Stretch)
        self.plan_table.setWordWrap(False)
        self.plan_table.verticalHeader().setDefaultSectionSize(32)
        pl.addWidget(self.plan_table)

        btn_row = QHBoxLayout()
        self.exec_btn = QPushButton("确认并执行")
        self.exec_btn.setObjectName("aiPrimarySmall")
        self.exec_btn.setFixedHeight(28)
        self.exec_btn.clicked.connect(self._execute_plan)
        self.cancel_plan_btn = QPushButton("放弃计划")
        self.cancel_plan_btn.setFixedHeight(28)
        self.cancel_plan_btn.clicked.connect(self._discard_plan)
        btn_row.addStretch()
        btn_row.addWidget(self.exec_btn)
        btn_row.addWidget(self.cancel_plan_btn)
        pl.addLayout(btn_row)
        pane.addWidget(self.plan_box)
        actions = QHBoxLayout()
        self.footer_label = QLabel("")
        self.footer_label.setWordWrap(True)
        self.footer_label.setObjectName("aiFooter")
        actions.addWidget(self.footer_label, 1)
        self.retry_btn = QPushButton("重试")
        self.retry_btn.clicked.connect(self._retry)
        self.retry_btn.hide()
        actions.addWidget(self.retry_btn)
        self.copy_btn = QPushButton("复制结果")
        self.copy_btn.setEnabled(False)
        self.copy_btn.clicked.connect(self._copy_reply)
        actions.addWidget(self.copy_btn)
        pane.addLayout(actions)

        editor = self.editor = QFrame()
        editor.setObjectName("editor")
        il = QVBoxLayout(editor)
        il.setContentsMargins(12, 8, 12, 8)
        il.setSpacing(4)
        self.input = _ChatInput()
        self.input.setPlaceholderText("例如，为什么相邻两个极小值之间是半个波长？")
        self.input.setFixedHeight(68)
        self.input.submit.connect(self._send)
        il.addWidget(self.input)
        bottom = QHBoxLayout()
        hint = QLabel("Enter 发送  ·  Shift + Enter 换行  ·  只附阶段及最近八轮对话")
        hint.setObjectName("aiFooter")
        bottom.addWidget(hint, 1)
        self.send_btn = QPushButton("发送")
        self.send_btn.setObjectName("aiSendBtn")
        self.send_btn.setMinimumWidth(76)
        self.send_btn.setFixedHeight(36)
        self.send_btn.clicked.connect(self._send_or_stop)
        bottom.addWidget(self.send_btn)
        il.addLayout(bottom)
        pane.addWidget(editor)

    def _apply_style(self):
        self.setStyleSheet(palette_text("""
            QDialog { background: @paper@; font-family:Source Han Sans CN; }
            QLabel { color: @carbon@; font:bold 13px Source Han Sans CN; }
            QFrame#aiHeader { background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 @carbon@,stop:1 @dark_panel@); border:none; }
            QFrame#aiStageBar, QFrame#aiSide { background:@surface@; border:none; }
            QLabel#aiStage { color:@secondary@; border:none; border-radius:6px; padding:4px 8px; }
            QLabel#aiStage[current="true"] { color:@carbon@; background:@selection@; border-bottom:2px solid @signal@; }
            QLabel#aiTitle { font-size:17px; font-weight:bold; color:@on_dark@; }
            QLabel#aiBadge { color:@on_dark_muted@; font-size:13px; padding-left:4px; }
            QLabel#sideTitle { color:@carbon@; font-size:15px; font-weight:bold; }
            QLabel#aiState { font-size:13px; color:@carbon@; }
            QLabel#metric { font:bold 13px Source Han Sans CN; color:@carbon@; }
            QLabel#aiFooter { color:@secondary@; font-size:13px; }
            QPushButton { border:1px solid @border@; border-radius:6px; color:@carbon@;
                          background:@surface@; font-size:13px; padding:4px 12px; min-height:22px; }
            QPushButton:hover, QPushButton:focus { background: @paper@; border-color: @carbon@; }
            QFrame#aiHeader QPushButton { background: @dark_hover@; color: @on_dark@; border-color: @dark_edge@; }
            QFrame#aiHeader QPushButton:hover { background:@dark_hover@; }
            QFrame#aiHeader QPushButton:focus { border-color:@on_dark_dim@; }
            QPushButton:pressed { background:@selection@; }
            QPushButton#aiChip { text-align: left; padding: 5px 8px; }
            QPushButton#aiChip[relevant="true"] { border-color: @carbon@; background: @hover@; font-weight:bold; }
            QPushButton#local { background: @hover@; border-color: @carbon@; font-weight:bold; color: @carbon@; }
            QPushButton#local:hover, QPushButton#local:focus { background:@selection@; border-color:@primary_pressed@; }
            QPushButton#aiSendBtn, QPushButton#aiPrimarySmall {
                background: @carbon@; color: white; border: none; font-weight:bold; }
            QPushButton#aiSendBtn { min-height: 26px; }
            QPushButton#aiSendBtn:hover, QPushButton#aiPrimarySmall:hover { background: @primary_hover@; }
            QPushButton:disabled, QPushButton#local:disabled, QPushButton#aiSendBtn:disabled {
                background: @disabled@; color: @secondary@; border-color: @border@; }
            QTextBrowser#aiEvidence, QTextBrowser#aiChat { background:@surface@; border:none; border-radius:12px;
                                 font:bold 15px Source Han Sans CN; color: @carbon@; }
            QFrame#editor { border: 1px solid @border_dark@; background: @white@; border-radius: 8px; }
            QPlainTextEdit { background: transparent; border: none;
                             color: @carbon@; font:bold 14px Source Han Sans CN; padding: 2px; }
            QGroupBox#aiPlanBox { background: @surface@; border: 1px solid @border@;
                border-radius: 8px; margin-top: 10px; padding-top: 9px; font-size: 13px; }
            QGroupBox#aiPlanBox::title { subcontrol-origin: margin; left: 12px; color: @carbon@; }
            QTableWidget { border: 1px solid @border@; background: @surface@;
                           gridline-color: @border_soft@; font-size: 13px; color: @carbon@; }
        """))

    # ── 状态与上下文 ────────────────────────────────────────────
    def _refresh_config_state(self) -> None:
        configured = self.config.configured
        self.editor.setVisible(configured or bool(self.input.toPlainText()))
        self.new_btn.setVisible(configured)
        self.prompt_title.setVisible(configured)
        self._render_workbench(self._context)
        if configured:
            self.footer_label.setText("工作台记录仅在本机核对。请勿在对话中输入隐私信息。")
            src = {"env": "环境变量", "file": "本地配置", "legacy_file": "本地 Key 文件"}.get(
                self.config.source, "配置"
            )
            self.status_badge.setText(f"● {self.config.model[:30]}")
            self.status_badge.setToolTip(
                f"{src}：{mask_key(self.config.api_key)}\n{self.config.base_url}"
            )
        else:
            self.status_badge.setText("本机分析 · 离线可用")
            self.status_badge.setToolTip("请点击右上角「AI 设置」填写 DeepSeek API Key")
        if not self._busy:
            self.send_btn.setText("发送" if configured else "未配置")
            self.send_btn.setEnabled(configured)


    def maybe_prompt_api_key(self) -> bool:
        """首次使用且没有 Key 时弹窗；返回是否刚刚保存了 Key。"""
        if not self.config.needs_key_prompt:
            self._open_settings()
            return self.config.configured
        parent = self.main if isinstance(self.main, QWidget) else self
        dlg = APIKeyPromptDialog(self.config, parent)
        dlg.exec_()
        if dlg.result_config is not None:
            self.config = dlg.result_config
            self._refresh_config_state()
            self._append_system("已保存 DeepSeek API Key，可以开始提问或生成实验计划。")
            if self.logger:
                self.logger.log("config_changed", config=self.config.public_dict())
            return True
        if dlg.dismissed:
            self.config.prompt_dismissed = True
            if self.logger:
                self.logger.log("key_prompt_dismissed")
        return False

    def refresh_context(self) -> None:
        """供主窗口在打开窗口前调用。"""
        self._ensure_logger()
        self._refresh_context()

    def prefill_question(self, prompt: str) -> None:
        """只预填复核问题，不发送、不联网、不改原始数据。"""
        text = (prompt or "").strip()
        if not text or getattr(self, "_busy", False):
            return
        self.editor.show()
        self.input.setPlainText(text)
        self.input.moveCursor(QTextCursor.End)
        self.input.setFocus()

    def _ensure_logger(self) -> None:
        if self.logger is not None:
            return
        try:
            self.logger = AISessionLogger()
            self.logger.log(
                "session_resumed",
                config=self.config.public_dict(),
                log_path=self.logger.relative_path(),
            )
        except OSError:
            self.logger = None

    def showEvent(self, event):
        super().showEvent(event)
        self._refresh_context()
        self._live_timer.start(1000)

    def _refresh_context(self):
        self._context = c = build_context(self.main)
        self.context_label.setText("采集中" if c["measuring"] else "回放中" if c["replaying"] else
                                   "已记录" if c["reading_rows"] or c["data_groups"] else "待机")
        low, high = c.get("live_counts", (len(c["min_points_mm"]), len(c["max_points_mm"])))
        values = [
            "未记录" if c.get("setting_temperature_c") is None else f"{c['setting_temperature_c']:g} ℃",
            "未记录" if c.get("setting_frequency_khz") is None else f"{c['setting_frequency_khz']:g} kHz",
            c.get("recorded_condition_text") or "未记录 · 未记录",
            str(c["point_count"]), f"{low} / {high}",
            "已连接" if c["cart_confirmed"] else "等待数据" if c["serial_connected"] else "未连接",
        ]
        for label, value in zip(self.metrics.values(), values):
            label.setText(value)
        self._render_workbench(c)

    def _welcome(self):
        self.chat_view.setHtml(
            palette_text('<p style="color:@muted@;">本地诊断已显示在上方。模型解释需手动发送，且不会自动执行设备动作。</p>')
        )
        self._showing_welcome = True
        self.chat_view.hide()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._arrange_narrow(self.width() < 860)

    def _arrange_narrow(self, narrow):
        if not hasattr(self, "side"):
            return
        if getattr(self, "_narrow", None) is narrow:
            return
        first = not hasattr(self, "_narrow")
        self._narrow = narrow
        self.side.setVisible(not narrow)
        self.status_line.setVisible(narrow)
        self.shortcut_bar.setVisible(narrow)
        if first and not narrow:
            return
        if narrow:
            self.status_line.setText(self.context_label.text() + " · " + " · ".join(
                f"{name} {label.text()}" for name, label in self.metrics.items()
            ))
            self.shortcut_row.addWidget(self.local_btn)
            for button in self.shortcuts:
                self.shortcut_row.addWidget(button)
        else:
            self._side_layout.insertWidget(self._side_layout.indexOf(self.prompt_title), self.local_btn)
            for button in self.shortcuts:
                self._side_layout.insertWidget(self._side_layout.count() - 1, button)

    def _render_workbench(self, context):
        brief = stage_brief(context)
        diagnosis = context.get("diagnosis") or {}
        stage = brief.get("stage") or "实验前规划"
        for chip in getattr(self, "stage_labels", []):
            current = chip.text() == stage
            if chip.property("current") == current:
                continue
            chip.setProperty("current", current)
            chip.style().unpolish(chip)
            chip.style().polish(chip)
        relevant = {
            "实验前规划": ("下一步怎么做", "拟定测量计划"),
            "采集与校验": ("分析这次波形", "下一步怎么做"),
            "测后复核": ("排查误差", "分析这次波形"),
            "报告审核": ("写实验小结", "排查误差"),
        }.get(stage, ())
        for title, button in self._shortcut_prompts.items():
            button.setVisible(self.config.configured and title in relevant)
        self.local_btn.setEnabled(not self._busy and bool(context.get("reading_rows")) and
                                  not context["replaying"] and not context["measuring"])
        text = review_lines(context)
        if context["measuring"] or context["replaying"]:
            text = []
        elif not context["point_count"] and not context["reading_rows"] and context["data_groups"]:
            text = [f"第 {i} 组　{g['source']}　{g['temp_c']} ℃　{g['freq_khz']} kHz　{g['v_exp_mps']} m/s"
                    for i, g in enumerate(context["data_groups"], context["group_count"] - len(context["data_groups"]) + 1)]
        elif not context["point_count"] and not context["reading_rows"]:
            text = ["实验准备"]
        advice = context.get("advice", [])
        text.extend(item for item in advice if not item.startswith("报告建议"))
        lines = [palette_text("<p style='color:@carbon@;margin:0 0 8px'><b>下一步</b>　")
                 + html.escape(brief["next_step"]) + "</p>"]
        if context["point_count"] or context["reading_rows"]:
            lines.append(palette_text("<p style='color:@secondary@;font-size:13px;margin:0 0 8px'>")
                         + html.escape(context["source_note"] + "　·　记录条件 " + context["recorded_condition_text"]) + "</p>")
        for item in advice:
            if item.startswith("报告建议"):
                lines.append(palette_text("<p style='color:@secondary@;margin:4px 0 8px'>") + html.escape(item) + "</p>")
        if context["trace"]:
            lines.append(f"<p style='margin:8px 0 4px'><b>第 {context['waveform_row']} 次 · 波谷与极小值表</b></p>")
            lines.append("<table width='98%' cellpadding='2' cellspacing='0' style='font-size:13px'>")
            for row in [("采样序号", "波谷 / mm", "声压 / dB", "表中 / mm"), *context["trace"]]:
                lines.append("<tr>" + "".join(
                    "<td align='{}' style='{}'>{}</td>".format(
                        "right" if col else "left", "font-family:Source Han Sans CN" if row[0].startswith("#") else palette_text("color:@secondary@"),
                        html.escape(cell)) for col, cell in enumerate(row)) + "</tr>")
            lines.append("</table>")
        for item in text:
            if item.startswith(("第 ", "波形分析", "实验准备")):
                lines.append(palette_text("<p style='color:@carbon@;font-size:15px;margin:12px 0 4px'><b>")
                             + html.escape(item) + "</b></p>")
            else:
                lines.append("<p style='margin:0 0 4px'>" + html.escape(item) + "</p>")
        if not self.config.configured and not getattr(self, "_local_text", ""):
            self.footer_label.setText("按序号核对本次采样。点击「核对读数」可查看全部记录。" if context["trace"] else
                                      "本机只分析已有数据。设备操作须在工作台手动确认。")
        if getattr(self, "_local_text", ""):
            latest = local_reading_report(context)
            if latest != self._local_text:
                if self._last_reply == self._local_text:
                    self._last_reply = ""
                    self.copy_btn.setEnabled(False)
                self._local_text = ""
                self.footer_label.setText("读数已变化，请重新核对。")
            else:
                lines = ["<p><b>逐行核对</b></p>", self._md_to_html(latest)]
        self.local_btn.setText("返回本次" if getattr(self, "_local_text", "") else "核对读数")
        content = "".join(lines)
        if content != getattr(self, "_evidence_html", None):
            self._evidence_html = content
            scroll = self.evidence_view.verticalScrollBar()
            pos = scroll.value() if getattr(self, "_evidence_stage", None) == stage else 0
            self.evidence_view.setHtml(content)
            self._evidence_stage = stage
            scroll.setValue(pos)
        self.status_line.setText(diagnosis["evidence"])
        if not self.input.toPlainText().strip() and brief.get("prompt"):
            self.input.setPlaceholderText(brief.get("prompt"))

    def _local_check(self):
        self._refresh_context()
        text = local_reading_report(self._context)
        if getattr(self, "_local_text", "") == text:
            self._local_text = ""
            self._last_reply = ""
            self.copy_btn.setEnabled(False)
            self._render_workbench(self._context)
            self.footer_label.setText("已返回本次波形的核对依据。")
            return
        self._local_text = text
        self._append("local", text)
        self._render_workbench(self._context)
        self.evidence_view.verticalScrollBar().setValue(0)
        self.footer_label.setText("已在本机核对读数，未发送到网络。")

    def _copy_reply(self):
        QApplication.clipboard().setText(self._last_reply)
        self.footer_label.setText("已复制，可粘贴到报告中。")

    def _new_chat(self):
        if self._busy or self._executor:
            return
        self._history.clear()
        self._discard_plan()
        self._last_reply = ""
        self.copy_btn.setEnabled(False)
        self.retry_btn.hide()
        self.input.clear()
        self._local_text = ""
        self._refresh_context()
        self._welcome()
        self.footer_label.setText("已开始新对话。")
        if self.logger:
            self.logger.close()
            self.logger = None
        self._ensure_logger()
        self.input.setFocus()

    # ── 消息渲染 ────────────────────────────────────────────────
    @staticmethod
    def _md_to_html(text: str) -> str:
        text = (text or "").replace("\r\n", "\n")
        placeholders: List[str] = []

        def stash_code(match: re.Match) -> str:
            code = html.escape(match.group(1).strip("\n"))
            placeholders.append(
                palette_text('<pre style="background:@paper@;border:1px solid @border@;'
                'border-radius:5px;padding:8px;white-space:pre-wrap;'
                'font-family:Source Han Sans CN;font-weight:bold;font-size:12px;">')
                + code
                + "</pre>"
            )
            return f"\x00CODE{len(placeholders) - 1}\x00"

        text = re.sub(r"```(?:\w+)?\n?(.*?)```", stash_code, text, flags=re.S)
        text = html.escape(text)
        text = re.sub(r"`([^`\n]+)`", palette_text(r'<code style="background:@border_soft@;padding:1px 3px;">\1</code>'), text)
        text = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", text)
        text = re.sub(r"^### (.+)$", r"<b>\1</b>", text, flags=re.M)
        text = re.sub(r"^## (.+)$", r"<b>\1</b>", text, flags=re.M)
        text = re.sub(r"^# (.+)$", r"<b>\1</b>", text, flags=re.M)
        text = re.sub(r"^- (.+)$", r"• \1", text, flags=re.M)
        text = text.replace("\n", "<br>")
        for i, block in enumerate(placeholders):
            text = text.replace(f"\x00CODE{i}\x00", block)
        return text

    def _append(self, role, text):
        if role != "local":
            self.chat_view.show()
        if self._showing_welcome:
            self.chat_view.clear()
            self._showing_welcome = False
        title, color = {
            "user": ("我的问题", palette_text("@carbon@")), "ai": ("实验助手", palette_text("@carbon@")),
            "local": ("读数核对  ·  本地计算", palette_text("@carbon@")), "error": ("暂时无法回答", palette_text("@attention@")),
            "system": ("提示", palette_text("@secondary@")),
        }[role]
        cursor = QTextCursor(self.chat_view.document())
        cursor.movePosition(QTextCursor.End)
        if cursor.position():
            cursor.insertBlock()
        cursor.insertHtml(
            palette_text(f'<p style="color:{color};font-size:14px;"><b>{title}</b>　{time.strftime("%H:%M")}</p>'
            f'<p style="margin-top:7px;color:@carbon@;">{self._md_to_html(text)}</p>')
        )
        cursor.insertBlock()
        self.chat_view.setTextCursor(cursor)
        self.chat_view.ensureCursorVisible()
        if role in ("ai", "local"):
            self._last_reply = text
            self.copy_btn.setEnabled(True)

    def _on_partial(self, delta):
        self._stream_text += delta
        # 不向对话框逐字输出计划指令，完整响应校验后单独展示。
        visible = self._stream_text.split("[PLAN_JSON]", 1)[0].split("```json", 1)[0]
        self.chat_view.show()
        if self._stream_start is None:
            self._stream_start = self.chat_view.document().characterCount() - 1
            self.footer_label.setText("正在生成回答…")
        cursor = QTextCursor(self.chat_view.document())
        cursor.movePosition(QTextCursor.End)
        displayed = cursor.position() - self._stream_start
        if len(visible) > displayed:
            cursor.insertText(visible[displayed:])
            self.chat_view.setTextCursor(cursor)
            self.chat_view.ensureCursorVisible()

    def _clear_stream(self):
        if self._stream_start is not None:
            cursor = QTextCursor(self.chat_view.document())
            cursor.setPosition(self._stream_start)
            cursor.movePosition(QTextCursor.End, QTextCursor.KeepAnchor)
            cursor.removeSelectedText()
        self._stream_start = None
        self._stream_text = ""

    def _append_system(self, text: str) -> None:
        self._append("system", text)

    # ── 发送 ────────────────────────────────────────────────────
    def _quick_send(self, prompt: str) -> None:
        if self._busy:
            return
        if self.input.toPlainText().strip():
            self.input.appendPlainText(prompt)
        else:
            self.input.setPlainText(prompt)
        self.input.moveCursor(QTextCursor.End)
        self.input.setFocus()

    def _send_or_stop(self):
        if self._busy:
            self._worker.cancel()
        elif not self.config.configured:
            self._open_settings()
        else:
            self._send()

    def _retry(self):
        draft = self.input.toPlainText()
        self.input.setPlainText(self._failed_question)
        self._send()
        self.input.setPlainText(draft)

    def _send(self):
        if self._busy or self._executor:
            return
        text = self.input.toPlainText().strip()
        if not text:
            self.input.setFocus()
            return
        if not self.config.configured:
            self._open_settings()
            return
        self.retry_btn.hide()
        self._discard_plan()
        self._refresh_context()
        self.input.clear()
        self._append("user", text)
        self._history.append({"role": "user", "content": text})

        messages = self._build_messages()
        self._set_busy(True, "DeepSeek 思考中…")
        if self.logger:
            self.logger.log(
                "user_message",
                text=text,
                context=self._context,
                model=self.config.model,
                history_turns=max(0, (len(self._history) - 1) // 2),
            )

        self._worker = DeepSeekWorker(DeepSeekClient(self.config), messages, self, stream=True)
        self._worker.partial.connect(self._on_partial)
        self._worker.done.connect(self._on_done)
        self._worker.failed.connect(self._on_failed)
        self._worker.cancelled.connect(self._on_cancelled)
        self._worker.finished.connect(self._on_worker_finished)
        self._worker.start()

    def _build_messages(self) -> List[Dict[str, str]]:
        # 不传本机读数、条件、波形、下一步建议或设备标识。
        context_text = "当前实验阶段：" + self._context["diagnosis"]["stage"]
        messages: List[Dict[str, str]] = [
            {"role": "system", "content": SYSTEM_PROMPT + "\n\n" + context_text}
        ]
        # 只保留最近 8 轮，避免上下文无限增长；当前问题已包含在 history 末尾
        for item in self._history[-16:]:
            role = item.get("role")
            content = str(item.get("content", ""))
            if role in ("user", "assistant") and content:
                messages.append({"role": role, "content": content})
        return messages

    def _set_busy(self, busy, status=""):
        self._busy = busy
        if busy:
            self.send_btn.setText("停止生成")
            self.send_btn.setEnabled(True)
        else:
            configured = self.config.configured
            self.send_btn.setText("发送" if configured else "未配置")
            self.send_btn.setEnabled(configured)
        self.settings_btn.setEnabled(not busy)
        self.new_btn.setEnabled(not busy)
        self.local_btn.setEnabled(not busy and bool(self._context.get("reading_rows")) and
                                  not self._context["replaying"] and not self._context["measuring"])
        for button in self.shortcuts:
            button.setEnabled(not busy)
        self.footer_label.setText(status)

    def _on_done(self, text, meta):
        self._clear_stream()
        self._history.append({"role": "assistant", "content": text})
        plan, errors, raw = extract_plan(text)
        answer = text.split("[PLAN_JSON]", 1)[0].strip()
        if raw:
            answer = answer.replace(raw, "").replace("```json", "").strip("` \n")
        if answer:
            self._append("ai", answer)
        if "[PLAN_JSON]" in text and not plan and not errors:
            errors = ["计划格式不完整，请重新生成。"]
        self._set_busy(False, f"已完成  ·  用时 {meta.get('latency_ms', 0) / 1000:.1f} 秒")
        if errors:
            self._append_system("计划未通过校验，已拦截：\n- " + "\n- ".join(errors))
        if plan:
            self._show_plan(plan, raw)
        if self.logger:
            self.logger.log(
                "assistant_message",
                text=text,
                meta=meta,
                plan=plan,
                plan_errors=errors,
                raw_plan=raw,
            )
        self._refresh_context()

    def _on_failed(self, error):
        self._clear_stream()
        self._failed_question = self._history.pop()["content"]
        self._append("error", error)
        self._set_busy(False, "可重试上次提问，或检查 AI 设置。")
        self.retry_btn.show()
        if self.logger:
            self.logger.log("assistant_error", error=error)

    def _on_cancelled(self):
        self._clear_stream()
        question = self._history.pop()["content"]
        if not self.input.toPlainText():
            self.input.setPlainText(question)
        self._set_busy(False, "已停止生成。")

    def _on_worker_finished(self):
        self._worker = None

    # ── 设置 ────────────────────────────────────────────────────
    def _open_settings(self) -> None:
        dlg = AISettingsDialog(self.config, self)
        if dlg.exec_() == QDialog.Accepted and dlg.result_config is not None:
            self.config = dlg.result_config
            self._refresh_config_state()
            self._append_system(
                f"AI 配置已更新：{self.config.model}（Key {mask_key(self.config.api_key)}）。"
            )
            if self.logger:
                self.logger.log("config_changed", config=self.config.public_dict())

    # ── 计划展示/执行 ───────────────────────────────────────────
    def _show_plan(self, plan: Dict[str, Any], raw: str) -> None:
        self.cancel_plan_btn.setText("放弃计划")
        self._plan = plan
        self._raw_plan = raw
        self.plan_summary.setText(
            f"{plan.get('plan_name', '实验计划')} ｜ {plan.get('summary', '')}  "
            f"｜ 共 {len(plan.get('steps', []))} 步 / 等待 {plan.get('total_delay', 0)} s"
        )
        self.plan_summary.setToolTip(self.plan_summary.text())
        rows = plan_rows(plan)
        self.plan_table.setRowCount(len(rows))
        for r, row in enumerate(rows):
            for c, value in enumerate(row):
                item = QTableWidgetItem(value)
                item.setToolTip(value)
                if c == 0:
                    item.setTextAlignment(Qt.AlignCenter)
                self.plan_table.setItem(r, c, item)
            self.plan_table.setItem(r, 4, QTableWidgetItem("待执行"))
        self.plan_box.setVisible(True)
        self.exec_btn.setEnabled(True)
        if self.logger:
            self.logger.log("plan_generated", plan=plan, raw_plan=raw)
        actions = [step["action"] for step in plan["steps"]]
        if "start_measurement" in actions and any(a in actions for a in ("set_temperature", "set_frequency")):
            self.exec_btn.setEnabled(False)
            self._append_system("温度和频率需要手动下发。请确认仪表读数后，单独生成测量计划。")
        else:
            self._append_system("请先核对计划参数和现场安全，再确认执行。")

    def _discard_plan(self) -> None:
        if self._executor:
            self._executor.stop("用户已停止计划")
        self._plan = None
        self._raw_plan = ""
        self.plan_box.setVisible(False)
        self.plan_table.setRowCount(0)

    def _execute_plan(self) -> None:
        if not self._plan or self._executor is not None or not self.exec_btn.isEnabled():
            return
        plan = self._plan
        if plan.get("steps") and any(
            s.get("action") == "start_measurement" for s in plan["steps"]
        ) and not getattr(self.main, "serial_protocol", None):
            QMessageBox.warning(self, "无法开始测量", "串口对象不存在，无法执行测量计划。")
            return

        if any(s.get("action") == "start_measurement" for s in plan["steps"]):
            serial = getattr(self.main, "serial_protocol", None)
            if serial is None or not getattr(serial, "is_connected", False):
                QMessageBox.warning(
                    self,
                    "串口未连接",
                    "计划包含“开始测量”，但串口未连接。请先在左侧连接下位机，"
                    "或把计划改成纯问答/参数设置。",
                )
                return

        lines = []
        for row in plan_rows(plan)[:10]:
            lines.append(f"{row[0]}. {row[1]}  {row[2]}  {row[3]}")
        if len(plan.get("steps", [])) > 10:
            lines.append(f"… 另有 {len(plan['steps']) - 10} 步")
        warning = ""
        if plan_contains_motion(plan):
            warning = (
                "\n\n⚠ 计划包含电机运动/测量动作。请确认：\n"
                "• 现场人员与运动部件保持安全距离；\n"
                "• 行程不会超过 500 mm；\n"
                "• 手边可以随时按“急停”。"
            )
        answer = QMessageBox.question(
            self,
            "确认执行 AI 计划",
            "即将执行以下计划：\n\n" + "\n".join(lines) + warning + "\n\n确认执行？",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if answer != QMessageBox.Yes:
            if self.logger:
                self.logger.log("plan_rejected", plan=plan)
            return

        if self.logger:
            self.logger.log("plan_approved", plan=plan)
        self.exec_btn.setEnabled(False)
        self.cancel_plan_btn.setText("停止计划")
        self.new_btn.setEnabled(False)
        self.send_btn.setEnabled(False)
        self._executor = PlanExecutor(self.main, plan, self)
        self._executor.step_started.connect(self._on_step_started)
        self._executor.step_finished.connect(self._on_step_finished)
        self._executor.finished.connect(self._on_plan_finished)
        self._executor.start()

    def _on_step_started(self, index: int, label: str, params: str) -> None:
        if 0 <= index - 1 < self.plan_table.rowCount():
            self.plan_table.setItem(index - 1, 4, QTableWidgetItem("执行中"))
            self.plan_table.item(index - 1, 0).setBackground(QColor(palette_text("@hover@")))
            self.plan_table.scrollToItem(self.plan_table.item(index - 1, 0))
        self.footer_label.setText(f"执行第 {index} 步：{label} {params}")
        if self.logger:
            self.logger.log("plan_step_started", index=index, action=label, params=params)

    def _on_step_finished(self, index: int, ok: bool, detail: str) -> None:
        if 0 <= index - 1 < self.plan_table.rowCount():
            status = QTableWidgetItem("完成" if ok else "失败")
            status.setToolTip(detail)
            self.plan_table.setItem(index - 1, 4, status)
            if not ok:
                self.plan_table.item(index - 1, 4).setForeground(QColor(palette_text("@signal_hover@")))
        if self.logger:
            self.logger.log("plan_step_finished", index=index, ok=ok, detail=detail)

    def _on_plan_finished(self, ok: bool, summary: str) -> None:
        self._append_system(summary)
        self.footer_label.setText(summary)
        self.exec_btn.setEnabled(False)
        self.cancel_plan_btn.setText("收起计划")
        self.send_btn.setEnabled(self.config.configured)
        self.new_btn.setEnabled(True)
        self._executor.deleteLater()
        self._executor = None
        if self.logger:
            self.logger.log("plan_finished", ok=ok, summary=summary)
        self._refresh_context()

    # ── 关闭 ────────────────────────────────────────────────────
    def hideEvent(self, event):
        self._live_timer.stop()
        if self._executor is not None:
            self._executor.stop("窗口关闭，计划已取消")
            self._executor = None
        if self._worker is not None and self._worker.isRunning():
            self._worker.cancel()
        if self.logger:
            self.logger.log("session_end")
            self.logger.close()
            self.logger = None
        super().hideEvent(event)
