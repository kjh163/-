"""AI 实验助手（DeepSeek版）。

设计要点：
- 对话与实验状态解耦：每次提问前重新抓取主窗口快照，避免模型“脑补”读数；
- 计划与执行解耦：模型只输出白名单动作，必须经过校验和人工确认；
- 所有请求/回复/计划/执行结果写入 data/ai_sessions/*.jsonl，便于论文复现；
- 不依赖 openai SDK，使用标准库直连 DeepSeek 的 OpenAI 兼容接口。
"""

from __future__ import annotations

import html
import re
import threading
import time
from queue import Empty, SimpleQueue
from typing import Any, Dict, List, Optional

from PyQt5.QtCore import Qt, QObject, QTimer, pyqtSignal
from PyQt5.QtGui import QColor, QTextCursor
from PyQt5.QtWidgets import (
    QApplication,
    QHeaderView,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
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
    QTableWidget,
    QTableWidgetItem,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from .ai_context import build_context, format_context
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
1. 基于“实验快照”解释现象、分析误差、给出下一步建议；
2. 学生要求操作设备时，生成安全、可执行的分步计划；
3. 需要写实验报告时，给出结构化、可引用的分析文字。

必须遵守：
- 只使用快照中的真实读数；快照没有的数据就明确说“当前没有”，绝不编造。
- 先给结论，再给依据；中文回答，简洁分点，避免空话。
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

    def keyPressEvent(self, event) -> None:  # type: ignore[override]
        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            if event.modifiers() & Qt.ShiftModifier:
                super().keyPressEvent(event)
            else:
                self.submit.emit()
                event.accept()
                return
        super().keyPressEvent(event)


# ────────────────────────────────────────────────────────────────
# 设置对话框
# ────────────────────────────────────────────────────────────────
class AISettingsDialog(QDialog):
    def __init__(self, config: DeepSeekConfig, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setWindowTitle("AI 设置 · DeepSeek")
        self.setMinimumWidth(560)
        self._config = config
        self._worker: Optional[DeepSeekWorker] = None
        self.result_config: Optional[DeepSeekConfig] = None

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 14)
        root.setSpacing(10)

        title = QLabel("接入 DeepSeek（OpenAI 兼容）")
        title.setStyleSheet("font-size: 16px; font-weight: bold; color: #0E2036;")
        root.addWidget(title)

        tip = QLabel(
            "API Key 只保存在本机 config/deepseek.json（已加入 .gitignore），不会写入日志。\n"
            "也可以设置环境变量 DEEPSEEK_API_KEY，程序会优先读取环境变量。"
        )
        tip.setWordWrap(True)
        tip.setStyleSheet("color: #182E46; font-size: 13px;")
        root.addWidget(tip)

        form = QGridLayout()
        form.setHorizontalSpacing(10)
        form.setVerticalSpacing(8)

        form.addWidget(QLabel("API Key"), 0, 0)
        self.key_edit = QLineEdit()
        self.key_edit.setEchoMode(QLineEdit.Password)
        if config.source == "env":
            self.key_edit.setPlaceholderText(f"已从环境变量读取：{mask_key(config.api_key)}")
        else:
            self.key_edit.setPlaceholderText("sk-...")
            self.key_edit.setText(config.api_key)
        form.addWidget(self.key_edit, 0, 1)

        self.show_key = QCheckBox("显示")
        self.show_key.toggled.connect(
            lambda on: self.key_edit.setEchoMode(
                QLineEdit.Normal if on else QLineEdit.Password
            )
        )
        form.addWidget(self.show_key, 0, 2)

        form.addWidget(QLabel("Base URL"), 1, 0)
        self.base_edit = QLineEdit(config.base_url or DEFAULT_BASE_URL)
        form.addWidget(self.base_edit, 1, 1, 1, 2)

        form.addWidget(QLabel("模型"), 2, 0)
        self.model_combo = QComboBox()
        self.model_combo.setEditable(True)
        for model in SUPPORTED_MODELS:
            self.model_combo.addItem(model)
        if config.model and self.model_combo.findText(config.model) < 0:
            self.model_combo.addItem(config.model)
        self.model_combo.setCurrentText(config.model or DEFAULT_MODEL)
        form.addWidget(self.model_combo, 2, 1, 1, 2)

        form.addWidget(QLabel("超时(s)"), 3, 0)
        self.timeout_spin = QDoubleSpinBox()
        self.timeout_spin.setRange(5, 300)
        self.timeout_spin.setValue(config.timeout)
        self.timeout_spin.setDecimals(0)
        form.addWidget(self.timeout_spin, 3, 1)
        root.addLayout(form)

        link = QLabel(
            '<a href="https://platform.deepseek.com/api_keys">打开 DeepSeek 开放平台获取 API Key</a>'
        )
        link.setOpenExternalLinks(True)
        link.setStyleSheet("font-size: 13px;")
        root.addWidget(link)

        self.test_btn = QPushButton("测试连接")
        self.test_btn.setFixedHeight(30)
        self.test_btn.clicked.connect(self._test)
        root.addWidget(self.test_btn)

        self.status = QLabel("")
        self.status.setWordWrap(True)
        self.status.setStyleSheet("font-size: 13px; color: #182E46;")
        root.addWidget(self.status)

        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Save).setText("保存")
        buttons.button(QDialogButtonBox.Cancel).setText("取消")
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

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
            self.status.setText("请先填写 API Key（或设置 DEEPSEEK_API_KEY 环境变量）。")
            return None
        if not cfg.base_url.startswith(("http://", "https://")):
            self.status.setText("Base URL 必须以 http:// 或 https:// 开头。")
            return None
        return cfg

    def _test(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            return
        cfg = self._validate()
        if cfg is None:
            return
        self.test_btn.setEnabled(False)
        self.status.setText("正在测试连接…")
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
        self.status.setText(
            f"连接成功：{meta.get('model', '')} 返回“{text[:40]}”"
            f"（{meta.get('latency_ms', 0)} ms）。"
        )
        self.status.setStyleSheet("font-size: 13px; color: #0A633C;")

    def _test_failed(self, error: str) -> None:
        self.status.setText(f"连接失败：{error}")
        self.status.setStyleSheet("font-size: 13px; color: #C53030;")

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
class APIKeyPromptDialog(QDialog):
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
        self.setMinimumWidth(540)
        self.setStyleSheet(
            """
            QDialog { background: #FFFFFF; }
            QLabel#keyTitle { font-size: 18px; font-weight: 700; color: #0E2036; }
            QLabel#keyBody { color: #182E46; font-size: 13px; }
            QLabel#keyHint { color: #253E59; font-size: 13px; }
            QLabel#keyLink { color: #24578F; font-size: 13px; }
            QLineEdit {
                border: 1px solid #CBD5E0; border-radius: 6px;
                padding: 7px 9px; font-size: 14px; background: #FFFFFF;
            }
            QLineEdit:focus { border: 1px solid #24578F; }
            QCheckBox { color: #182E46; font-size: 13px; }
            QPushButton#keyPrimary {
                background: #24578F; color: #FFFFFF; border: none;
                border-radius: 6px; padding: 8px 18px; font-weight: 600;
            }
            QPushButton#keyPrimary:hover { background: #143F70; }
            QPushButton#keyGhost {
                background: #FFFFFF; color: #182E46;
                border: 1px solid #CBD5E0; border-radius: 6px; padding: 8px 14px;
            }
            QPushButton#keyGhost:hover { border-color: #24578F; color: #24578F; }
            """
        )

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 22, 24, 18)
        root.setSpacing(10)

        title = QLabel("配置 DeepSeek API Key")
        title.setObjectName("keyTitle")
        root.addWidget(title)

        body = QLabel(
            "AI 实验助手需要调用 DeepSeek 模型。请粘贴你的 API Key；"
            "Key 只保存在本机配置文件，不会上传到其他位置。"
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
        self.key_edit.returnPressed.connect(self._save)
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
            '获取 Key：<a href="https://platform.deepseek.com/api_keys">'
            "platform.deepseek.com/api_keys</a>"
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
        save.setDefault(True)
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
class AIAssistantDialog(QDialog):
    def __init__(self, main_window: Any, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.main = main_window
        self.setWindowTitle("AI 实验助手 · DeepSeek")
        self.setMinimumSize(700, 560)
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
        hl.setContentsMargins(20, 13, 20, 13)
        hl.setSpacing(10)
        logo = QLabel()
        logo.setPixmap(QApplication.windowIcon().pixmap(36, 36))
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

        body = QHBoxLayout()
        root.addLayout(body, 1)
        side = QFrame()
        side.setObjectName("aiSide")
        side.setFixedWidth(218)
        sl = QVBoxLayout(side)
        sl.setContentsMargins(17, 18, 17, 18)
        sl.setSpacing(6)
        bar = QHBoxLayout()
        label = QLabel("实验概览")
        label.setObjectName("sideTitle")
        bar.addWidget(label)
        self.context_label = QLabel()
        self.context_label.setObjectName("aiState")
        bar.addWidget(self.context_label, 0, Qt.AlignRight)
        sl.addLayout(bar)
        values = QGridLayout()
        values.setVerticalSpacing(9)
        self.metrics = {}
        for row, text in enumerate(("实测温度", "目标温度", "频率", "采样点", "极小 / 极大", "小车")):
            values.addWidget(QLabel(text), row, 0)
            value = QLabel("—")
            value.setObjectName("metric")
            value.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            values.addWidget(value, row, 1)
            self.metrics[text] = value
        sl.addLayout(values)
        self.local_btn = QPushButton("核对读数")
        self.local_btn.setObjectName("local")
        self.local_btn.clicked.connect(self._local_check)
        sl.addWidget(self.local_btn)
        sl.addSpacing(9)
        label = QLabel("常用提问")
        label.setObjectName("sideTitle")
        sl.addWidget(label)
        self.shortcuts = []
        for title, prompt in (
            ("分析这次波形", "结合当前曲线和极大、极小值，分析波形质量和异常点。"),
            ("排查误差", "结合实测数据，列出主要误差来源和可验证的改进办法。"),
            ("下一步怎么做", "根据当前实验进度，说明下一步怎么操作，还缺哪些数据。"),
            ("写实验小结", "根据现有读数写一段实验小结，包含计算、误差及结论。"),
            ("拟定测量计划", "请根据当前设备状态拟定测量计划，包含停止步骤，等待我确认。"),
        ):
            button = QPushButton(title + "     ›")
            button.setObjectName("aiChip")
            button.setToolTip(prompt)
            button.clicked.connect(lambda _, p=prompt: self._quick_send(p))
            sl.addWidget(button)
            self.shortcuts.append(button)
        sl.addStretch()
        body.addWidget(side)

        pane = QVBoxLayout()
        pane.setContentsMargins(18, 14, 18, 14)
        pane.setSpacing(10)
        body.addLayout(pane, 1)
        self.setup_banner = QFrame()
        self.setup_banner.setObjectName("aiBanner")
        bl = QHBoxLayout(self.setup_banner)
        bl.setContentsMargins(12, 8, 12, 8)
        self.setup_label = QLabel("核对读数可离线使用。连接 DeepSeek 后可继续提问。")
        self.setup_label.setWordWrap(True)
        bl.addWidget(self.setup_label, 1)
        go = QPushButton("连接 AI")
        go.clicked.connect(self.maybe_prompt_api_key)
        bl.addWidget(go)
        pane.addWidget(self.setup_banner)
        self.chat_view = QTextBrowser()
        self.chat_view.setObjectName("aiChat")
        self.chat_view.setOpenLinks(False)
        self.chat_view.document().setDocumentMargin(10)
        self.chat_view.setMinimumHeight(68)
        pane.addWidget(self.chat_view, 1)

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
        self.footer_label = QLabel("发送前可修改问题，实验计划需另行确认。")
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

        editor = QFrame()
        editor.setObjectName("editor")
        il = QVBoxLayout(editor)
        il.setContentsMargins(12, 8, 12, 9)
        il.setSpacing(4)
        self.input = _ChatInput()
        self.input.setPlaceholderText("例如，为什么相邻两个极小值之间是半个波长？")
        self.input.setFixedHeight(54)
        self.input.submit.connect(self._send)
        il.addWidget(self.input)
        bottom = QHBoxLayout()
        hint = QLabel("Enter 发送    Shift + Enter 换行")
        hint.setObjectName("aiFooter")
        bottom.addWidget(hint, 1)
        self.send_btn = QPushButton("发送")
        self.send_btn.setObjectName("aiSendBtn")
        self.send_btn.setFixedSize(92, 34)
        self.send_btn.clicked.connect(self._send_or_stop)
        bottom.addWidget(self.send_btn)
        il.addLayout(bottom)
        pane.addWidget(editor)

    def _apply_style(self):
        self.setStyleSheet("""
            QDialog { background: white; }
            QLabel { color: #19334C; font: 14px 'Microsoft YaHei'; }
            QFrame#aiHeader { background: #152E49; border: none; }
            QFrame#aiSide { background: #F1F5FA; border-right: 1px solid #DBE4EF; }
            QLabel#aiTitle { font-size: 19px; font-weight: bold; color: white; }
            QLabel#aiBadge { color: #E2F0FF; font-size: 13px; padding-left: 6px; }
            QLabel#sideTitle { color: #0B223B; font-size: 16px; font-weight: bold; }
            QLabel#aiState { font-size: 13px; color: #165681; }
            QLabel#metric { font-weight: bold; color: #0F2B46; }
            QLabel#aiFooter { color: #354F69; font-size: 13px; }
            QPushButton { border: 1px solid #CCD9E8; border-radius: 7px; color: #163A61;
                          background: white; font-size: 14px; padding: 5px 11px; }
            QPushButton:hover { background: #E5F0FC; border-color: #97B3D2; }
            QFrame#aiHeader QPushButton { background: #233F5D; color: white; border-color: #45617D; }
            QFrame#aiHeader QPushButton:hover { background: #38597A; }
            QPushButton#aiChip { text-align: left; border-color: #E0E8F1; padding: 6px 12px; }
            QPushButton#local { background: #DEEBFA; border-color: #C6DBF1; font-weight: bold; }
            QPushButton#local:hover { background: #CDE2F8; }
            QPushButton#aiSendBtn, QPushButton#aiPrimarySmall {
                background: #1B538C; color: white; border: none; font-weight: bold; }
            QPushButton#aiSendBtn:hover, QPushButton#aiPrimarySmall:hover { background: #123E6F; }
            QPushButton:disabled, QPushButton#aiSendBtn:disabled {
                background: #E7EDF4; color: #51657C; border-color: #E3EAF2; }
            QFrame#aiBanner { background: #ECF4FF; border-radius: 9px; }
            QTextBrowser#aiChat { background: white; border: none;
                                 font: 15px 'Microsoft YaHei'; color: #102941; }
            QFrame#editor { border: 1px solid #A8BFD8; background: #F8FBFF; border-radius: 12px; }
            QPlainTextEdit { background: transparent; border: none;
                             color: #102941; font: 15px 'Microsoft YaHei'; padding: 2px; }
            QGroupBox#aiPlanBox { background: #F4F8FC; border: 1px solid #C9DBEF;
                border-radius: 9px; margin-top: 10px; padding-top: 9px; font-size: 14px; }
            QGroupBox#aiPlanBox::title { subcontrol-origin: margin; left: 12px; color: #19466F; }
            QTableWidget { border: 1px solid #D6E1ED; background: white;
                           gridline-color: #DBE6F0; font-size: 13px; color: #102941; }
        """)

    # ── 状态与上下文 ────────────────────────────────────────────
    def _refresh_config_state(self) -> None:
        configured = self.config.configured
        self.setup_banner.setVisible(not configured and not self._plan)
        if configured:
            src = {"env": "环境变量", "file": "本地配置", "legacy_file": "本地 Key 文件"}.get(
                self.config.source, "配置"
            )
            self.status_badge.setText(f"● {self.config.model[:30]}")
            self.status_badge.setToolTip(
                f"{src}：{mask_key(self.config.api_key)}\n{self.config.base_url}"
            )
        else:
            self.status_badge.setText("● 未配置")
            self.status_badge.setToolTip("请点击“AI 设置”填写 DeepSeek API Key")
        self.send_btn.setText("发送" if configured else "配置 AI")
        self.send_btn.setEnabled(True)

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
        self.context_label.setText("采集中" if c["measuring"] else "回放中" if c["replaying"] else "待机")
        values = [
            "—" if c["temperature_current_c"] is None else f"{c['temperature_current_c']:g} ℃",
            f"{c['temperature_target_c']} ℃", f"{c['frequency_khz']} kHz",
            str(c["point_count"]), f"{len(c['min_points_mm'])} / {len(c['max_points_mm'])}",
            "已连接" if c["cart_confirmed"] else "等待数据" if c["serial_connected"] else "未连接",
        ]
        for label, value in zip(self.metrics.values(), values):
            label.setText(value)

    def _welcome(self):
        self.chat_view.setHtml(
            '<p style="font-size:24px;color:#112C4B;margin-top:22px;"><b>从哪一步开始？</b></p>'
            '<p style="font-size:15px;color:#284869;">先核对读数，或从左侧挑一个问题，修改后发送。</p>'
            '<p style="margin-top:26px;color:#145B91;"><b>01　检查峰谷</b></p>'
            '<p>对照曲线和表格，检查读数是否缺失、位置是否按顺序排列。</p>'
            '<p style="margin-top:16px;color:#145B91;"><b>02　复核声速</b></p>'
            '<p>用相邻极小值的平均间距求波长，再与当前温度下的理论声速比较。</p>'
            '<p style="margin-top:16px;color:#145B91;"><b>03　分析误差</b></p>'
            '<p>提问时会附上当时的读数和曲线抽样。设备操作需单独确认。</p>'
        )
        self._showing_welcome = True

    def _local_check(self):
        self._refresh_context()
        c = self._context
        rows = c["reading_rows"]
        lines = []
        if not rows:
            lines.append("当前还没有读数。请完成一次测量，或在主窗口导入波形并点击「显示全部」。")
        for row in rows:
            lows, highs = row["min_mm"], row["max_mm"]
            heading = f"**第 {row['row']} 次　{row['temp_c']:g} ℃ · {row['freq_khz']:g} kHz**"
            if None in lows:
                lines.append(heading + f"\n还缺 {lows.count(None)} 个极小值，暂不计算声速。")
                continue
            try:
                result = make_group(row["temp_c"], row["freq_khz"], lows, highs)
            except ValueError as error:
                lines.append(heading + "\n" + str(error))
                continue
            peaks = [x for x in highs if x is not None]
            note = f"极大值已记录 {len(peaks)} / 4 个。"
            if any(a >= b for a, b in zip(peaks, peaks[1:])):
                note = "极大值位置未依次递增，请对照波形复核。"
            lines.append(
                f"{heading}\n平均间距 {result['half_wl']:.2f} mm　波长 {result['wavelength']:.2f} mm\n"
                f"实验声速 **{result['v_exp']:.2f} m/s**　理论值 {result['v_theory']:.2f} m/s　"
                f"相对误差 {result['error']:.2f}%\n{note}"
            )
        if rows:
            lines.append("计算依据　波长 = 2 × (第 4 个极小值位置 − 第 1 个位置) ÷ 3。极大值单独记录。")
        self._append("local", "\n\n".join(lines))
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
                '<pre style="background:#F1F5F9;border:1px solid #E2E8F0;'
                'border-radius:5px;padding:8px;white-space:pre-wrap;'
                'font-family:Consolas,monospace;font-size:12px;">'
                + code
                + "</pre>"
            )
            return f"\x00CODE{len(placeholders) - 1}\x00"

        text = re.sub(r"```(?:\w+)?\n?(.*?)```", stash_code, text, flags=re.S)
        text = html.escape(text)
        text = re.sub(r"`([^`\n]+)`", r'<code style="background:#EDF2F7;padding:1px 3px;">\1</code>', text)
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
        if self._showing_welcome:
            self.chat_view.clear()
            self._showing_welcome = False
        title, color = {
            "user": ("我的问题", "#205D9A"), "ai": ("实验助手", "#0D645E"),
            "local": ("读数核对  ·  本地计算", "#0D645E"), "error": ("暂时无法回答", "#A93439"),
            "system": ("提示", "#47596D"),
        }[role]
        cursor = QTextCursor(self.chat_view.document())
        cursor.movePosition(QTextCursor.End)
        if cursor.position():
            cursor.insertBlock()
        cursor.insertHtml(
            f'<p style="color:{color};font-size:14px;"><b>{title}</b>　{time.strftime("%H:%M")}</p>'
            f'<p style="margin-top:7px;color:#0D243E;">{self._md_to_html(text)}</p>'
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
        context_text = format_context(self._context) if self._context else "【实验快照】不可用。"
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
        self.send_btn.setText("停止生成" if busy else "发送")
        self.settings_btn.setEnabled(not busy)
        self.new_btn.setEnabled(not busy)
        self.local_btn.setEnabled(not busy)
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
        self.setup_banner.hide()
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
        self.setup_banner.setVisible(not self.config.configured)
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
            self.plan_table.item(index - 1, 0).setBackground(QColor("#E3EDFC"))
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
                self.plan_table.item(index - 1, 4).setForeground(QColor("#C53030"))
        if self.logger:
            self.logger.log("plan_step_finished", index=index, ok=ok, detail=detail)

    def _on_plan_finished(self, ok: bool, summary: str) -> None:
        self._append_system(summary)
        self.footer_label.setText(summary)
        self.exec_btn.setEnabled(False)
        self.cancel_plan_btn.setText("收起计划")
        self.send_btn.setEnabled(True)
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
