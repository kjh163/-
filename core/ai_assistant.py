"""AI 实验助手（DeepSeek版）。

设计要点：
- 对话与实验状态解耦：每次提问前重新抓取主窗口快照，避免模型“脑补”读数；
- 计划与执行解耦：模型只输出白名单动作，必须经过校验和人工确认；
- 所有请求/回复/计划/执行结果写入 data/ai_sessions/*.jsonl，便于论文复现；
- 不依赖 openai SDK，使用标准库直连 DeepSeek 的 OpenAI 兼容接口。
"""

from __future__ import annotations

import html
import json
import re
import time
from typing import Any, Dict, List, Optional, Tuple

from PyQt5.QtCore import Qt, QThread, QUrl, pyqtSignal
from PyQt5.QtGui import QColor, QDesktopServices, QFont, QTextCursor
from PyQt5.QtWidgets import (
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
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from .ai_context import build_context, context_digest, format_context
from .ai_logger import AISessionLogger
from .ai_plan import (
    ACTION_SPECS,
    PlanExecutor,
    extract_plan,
    plan_contains_motion,
    plan_rows,
)
from .deepseek_client import (
    DEFAULT_BASE_URL,
    DEFAULT_MODEL,
    SUPPORTED_MODELS,
    DeepSeekCancelled,
    DeepSeekClient,
    DeepSeekConfig,
    DeepSeekError,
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
- 纯知识问答不要输出计划；只有用户明确要求“设置/开始/停止/做实验/生成计划”时才输出计划。

需要控制设备时，在回答最后另起一行输出：
[PLAN_JSON]{"plan_name":"计划名","summary":"一句话说明","steps":[{"action":"set_temperature","params":{"value":35},"delay":2,"description":"等待温度稳定"},{"action":"start_measurement","delay":5,"description":"采集 5 秒"}]}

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
class DeepSeekWorker(QThread):
    done = pyqtSignal(str, dict)
    failed = pyqtSignal(str)
    cancelled = pyqtSignal()

    def __init__(self, client: DeepSeekClient, messages: List[Dict[str, str]],
                 parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.client = client
        self.messages = messages

    def run(self) -> None:
        try:
            text, meta = self.client.chat(self.messages)
            self.done.emit(text, meta)
        except DeepSeekCancelled:
            self.cancelled.emit()
        except DeepSeekError as exc:
            self.failed.emit(str(exc))
        except Exception as exc:  # 兜底，避免线程静默死亡
            self.failed.emit(f"AI 请求异常：{exc}")

    def cancel(self) -> None:
        self.client.cancel()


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
        if self._config.source == "environment" and not self.key_edit.text().strip():
            cfg.api_key = ""
        try:
            cfg.save()
        except OSError as exc:
            QMessageBox.critical(self, "保存失败", f"无法写入配置：{exc}")
            return
        self.result_config = cfg
        self.accept()

    def reject(self) -> None:  # 关闭时取消测试线程
        if self._worker is not None and self._worker.isRunning():
            self._worker.cancel()
            self._worker.wait(1200)
        super().reject()

    def accept(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            self._worker.cancel()
            self._worker.wait(1200)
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
        self.setMinimumSize(680, 560)
        self.resize(900, min(780, self.screen().availableGeometry().height() - 50))
        self.setModal(False)

        self.config = DeepSeekConfig.load()
        self.client = DeepSeekClient(self.config)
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

        self._build_ui()
        self._apply_style()
        self._refresh_context()
        self._refresh_config_state()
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
        header.setFixedHeight(76)
        hl = QHBoxLayout(header)
        hl.setContentsMargins(18, 10, 14, 10)

        titles = QVBoxLayout()
        titles.setSpacing(2)
        title = QLabel("AI 实验助手")
        title.setObjectName("aiTitle")
        subtitle = QLabel("DeepSeek · 实时实验状态注入 · 计划需人工确认")
        subtitle.setObjectName("aiSubtitle")
        titles.addWidget(title)
        titles.addWidget(subtitle)
        hl.addLayout(titles)
        hl.addStretch()

        self.status_badge = QLabel("● 未配置")
        self.status_badge.setObjectName("aiBadge")
        hl.addWidget(self.status_badge)
        hl.addSpacing(8)

        self.settings_btn = QPushButton("AI 设置")
        self.settings_btn.setObjectName("aiGhostBtn")
        self.settings_btn.setFixedHeight(28)
        self.settings_btn.clicked.connect(self._open_settings)
        hl.addWidget(self.settings_btn)

        self.new_btn = QPushButton("新对话")
        self.new_btn.setObjectName("aiGhostBtn")
        self.new_btn.setFixedHeight(28)
        self.new_btn.clicked.connect(self._new_chat)
        hl.addWidget(self.new_btn)
        root.addWidget(header)

        # 未配置提示条
        self.setup_banner = QFrame()
        self.setup_banner.setObjectName("aiBanner")
        bl = QHBoxLayout(self.setup_banner)
        bl.setContentsMargins(16, 8, 16, 8)
        self.setup_label = QLabel(
            "还没有配置 DeepSeek API Key。配置后即可基于当前实验数据对话、生成并执行实验计划。"
        )
        self.setup_label.setWordWrap(True)
        self.setup_label.setObjectName("aiBannerText")
        bl.addWidget(self.setup_label, 1)
        go = QPushButton("去配置")
        go.setObjectName("aiPrimarySmall")
        go.setFixedHeight(26)
        go.clicked.connect(self._open_settings)
        bl.addWidget(go)
        root.addWidget(self.setup_banner)

        # 实验快照条
        ctx_bar = QFrame()
        ctx_bar.setObjectName("aiCtxBar")
        cl = QHBoxLayout(ctx_bar)
        cl.setContentsMargins(16, 6, 16, 6)
        self.context_label = QLabel("实验快照：—")
        self.context_label.setObjectName("aiCtxText")
        self.context_label.setWordWrap(True)
        self.context_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        cl.addWidget(self.context_label, 1)
        refresh = QPushButton("刷新快照")
        refresh.setObjectName("aiLinkBtn")
        refresh.setFixedHeight(22)
        refresh.clicked.connect(self._refresh_context)
        cl.addWidget(refresh)
        root.addWidget(ctx_bar)

        # 聊天区
        self.chat_view = QTextBrowser()
        self.chat_view.setObjectName("aiChat")
        self.chat_view.setOpenExternalLinks(False)
        self.chat_view.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        root.addWidget(self.chat_view, 1)

        # 计划卡片
        self.plan_box = QGroupBox("AI 实验计划")
        self.plan_box.setObjectName("aiPlanBox")
        self.plan_box.setVisible(False)
        pl = QVBoxLayout(self.plan_box)
        pl.setContentsMargins(10, 8, 10, 8)
        pl.setSpacing(6)
        self.plan_summary = QLabel("")
        self.plan_summary.setWordWrap(True)
        self.plan_summary.setObjectName("aiPlanSummary")
        pl.addWidget(self.plan_summary)

        self.plan_table = QTableWidget(0, 5)
        self.plan_table.setHorizontalHeaderLabels(["步骤", "动作", "参数", "说明", "状态"])
        self.plan_table.verticalHeader().setVisible(False)
        self.plan_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.plan_table.setSelectionMode(QTableWidget.NoSelection)
        self.plan_table.setMaximumHeight(170)
        self.plan_table.horizontalHeader().setStretchLastSection(True)
        for col, width in enumerate((48, 92, 130, 280, 70)):
            self.plan_table.setColumnWidth(col, width)
        pl.addWidget(self.plan_table)

        btn_row = QHBoxLayout()
        self.exec_btn = QPushButton("确认并执行")
        self.exec_btn.setObjectName("aiPrimarySmall")
        self.exec_btn.setFixedHeight(28)
        self.exec_btn.clicked.connect(self._execute_plan)
        self.cancel_plan_btn = QPushButton("放弃计划")
        self.cancel_plan_btn.setObjectName("aiGhostBtn")
        self.cancel_plan_btn.setFixedHeight(28)
        self.cancel_plan_btn.clicked.connect(self._discard_plan)
        btn_row.addStretch()
        btn_row.addWidget(self.exec_btn)
        btn_row.addWidget(self.cancel_plan_btn)
        pl.addLayout(btn_row)
        root.addWidget(self.plan_box)

        # 快捷问题
        quick = QHBoxLayout()
        quick.setContentsMargins(14, 6, 14, 2)
        quick.setSpacing(6)
        for text, prompt in [
            ("分析当前波形", "请分析当前声压-距离曲线和拟合结果，指出波形质量、可能的异常，并给出改进建议。"),
            ("误差来源", "请结合当前实验快照，分析声速测量误差的主要来源，按影响大小排序。"),
            ("下一步建议", "请根据当前实验进度，给出下一步的操作建议；如果数据不足，请明确说明还缺什么。"),
            ("实验小结", "请基于当前数据写一段可用于实验报告的分析小结，包含方法、结果、误差和结论，不要编造数据。"),
            ("生成控制计划", "请根据当前状态，生成一个安全、可执行的实验计划，用 PLAN_JSON 输出。计划要包含必要的等待和停止步骤。"),
        ]:
            btn = QPushButton(text)
            btn.setObjectName("aiChip")
            btn.setFixedHeight(26)
            btn.clicked.connect(lambda _=False, p=prompt: self._quick_send(p))
            quick.addWidget(btn)
        quick.addStretch()
        root.addLayout(quick)

        # 输入区
        input_frame = QFrame()
        input_frame.setObjectName("aiInputFrame")
        il = QHBoxLayout(input_frame)
        il.setContentsMargins(14, 8, 14, 8)
        il.setSpacing(8)
        self.input = _ChatInput()
        self.input.setObjectName("aiInput")
        self.input.setPlaceholderText("问实验现象、误差、下一步；或说“把温度设到 35℃ 并测量 5 秒”…")
        self.input.setFixedHeight(64)
        self.input.submit.connect(self._send)
        il.addWidget(self.input, 1)

        send_col = QVBoxLayout()
        send_col.setSpacing(4)
        self.send_btn = QPushButton("发送")
        self.send_btn.setObjectName("aiSendBtn")
        self.send_btn.setFixedSize(76, 34)
        self.send_btn.clicked.connect(self._send)
        send_col.addWidget(self.send_btn)
        hint = QLabel("Enter 发送\nShift+Enter 换行")
        hint.setObjectName("aiHint")
        hint.setAlignment(Qt.AlignCenter)
        send_col.addWidget(hint)
        il.addLayout(send_col)
        root.addWidget(input_frame)

        footer = QHBoxLayout()
        footer.setContentsMargins(16, 2, 16, 6)
        self.footer_label = QLabel("AI 可能出错，请核对数据后再采纳。")
        self.footer_label.setObjectName("aiFooter")
        footer.addWidget(self.footer_label, 1)
        self.log_label = QLabel("")
        self.log_label.setObjectName("aiFooter")
        footer.addWidget(self.log_label)
        root.addLayout(footer)

        self._append_system(
            "欢迎使用 AI 实验助手。我会读取当前温度、频率、曲线、拟合结果和最近数据组；"
            "涉及电机运动的计划必须由你确认后才会执行。"
        )

    def _apply_style(self) -> None:
        self.setStyleSheet(
            """
            QDialog { background: #FFFFFF; }
            QFrame#aiHeader {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                    stop:0 #172E49, stop:1 #24578F);
                border: none;
            }
            QLabel#aiTitle { color: #FFFFFF; font-size: 18px; font-weight: bold; }
            QLabel#aiSubtitle { color: #DDEAF9; font-size: 13px; }
            QLabel#aiBadge {
                color: #FFFFFF; background: rgba(255,255,255,0.16);
                border: 1px solid rgba(255,255,255,0.35);
                border-radius: 10px; padding: 2px 8px; font-size: 13px;
            }
            QPushButton#aiGhostBtn {
                background: rgba(255,255,255,0.10); color: #FFFFFF;
                border: 1px solid rgba(255,255,255,0.35);
                border-radius: 5px; padding: 3px 10px; font-size: 13px;
            }
            QPushButton#aiGhostBtn:hover { background: rgba(255,255,255,0.22); }
            QFrame#aiBanner { background: #FFFBEA; border-bottom: 1px solid #F6E05E; }
            QLabel#aiBannerText { color: #744210; font-size: 13px; }
            QFrame#aiCtxBar { background: #F7FAFC; border-bottom: 1px solid #E5E7EB; }
            QLabel#aiCtxText { color: #182E46; font-size: 13px; }
            QPushButton#aiLinkBtn {
                background: transparent; border: none; color: #18548B;
                font-size: 13px; padding: 1px 4px;
            }
            QPushButton#aiLinkBtn:hover { text-decoration: underline; }
            QTextBrowser#aiChat {
                background: #FFFFFF; border: none; padding: 14px 18px;
                font-family: "Microsoft YaHei", "Segoe UI", sans-serif;
                font-size: 14px; color: #0E2036;
            }
            QGroupBox#aiPlanBox {
                background: #F3F7FC; border: 1px solid #B9CEE5;
                border-radius: 8px; margin: 6px 14px; padding: 10px 8px 8px 8px;
                font-size: 14px; font-weight: bold; color: #173758;
            }
            QGroupBox#aiPlanBox::title {
                subcontrol-origin: margin; left: 10px; padding: 0 4px;
                color: #143F70; background: #F3F7FC;
            }
            QLabel#aiPlanSummary { color: #173758; font-size: 13px; font-weight: normal; }
            QTableWidget#aiPlanTable, QTableWidget {
                background: #FFFFFF; border: 1px solid #DDEAF9;
                gridline-color: #DDEAF9; font-family: "Microsoft YaHei", sans-serif;
                font-size: 13px;
            }
            QPushButton#aiChip {
                background: #FFFFFF; border: 1px solid #B9CEE5;
                border-radius: 12px; color: #143F70; font-size: 13px;
                padding: 2px 10px;
            }
            QPushButton#aiChip:hover { background: #E3EDFC; }
            QPushButton#aiChip:disabled { color: #405670; border-color: #E2E8F0; }
            QFrame#aiInputFrame { background: #FAFAFF; border-top: 1px solid #DDEAF9; }
            QPlainTextEdit#aiInput {
                background: #FFFFFF; border: 1px solid #B9CEE5; border-radius: 7px;
                padding: 6px 8px; font-family: "Microsoft YaHei", sans-serif;
                font-size: 14px; color: #0E2036;
            }
            QPlainTextEdit#aiInput:focus { border: 1px solid #24578F; }
            QPushButton#aiSendBtn {
                background: #24578F; color: #FFFFFF; border: none;
                border-radius: 6px; font-size: 14px; font-weight: bold;
            }
            QPushButton#aiSendBtn:hover { background: #143F70; }
            QPushButton#aiSendBtn:disabled { background: #CBD5E0; color: #FFFFFF; }
            QPushButton#aiPrimarySmall {
                background: #24578F; color: #FFFFFF; border: none;
                border-radius: 5px; padding: 3px 12px; font-size: 13px;
            }
            QPushButton#aiPrimarySmall:hover { background: #143F70; }
            QPushButton#aiPrimarySmall:disabled { background: #CBD5E0; }
            QLabel#aiHint { color: #405670; font-size: 12px; }
            QLabel#aiFooter { color: #405670; font-size: 12px; }
            """
        )

    # ── 状态与上下文 ────────────────────────────────────────────
    def _refresh_config_state(self) -> None:
        configured = self.config.configured
        self.setup_banner.setVisible(not configured)
        if configured:
            src = {"env": "环境变量", "file": "本地配置", "legacy_file": "本地 Key 文件"}.get(
                self.config.source, "配置"
            )
            self.status_badge.setText(f"● {self.config.model}")
            self.status_badge.setToolTip(
                f"{src}：{mask_key(self.config.api_key)}\n{self.config.base_url}"
            )
        else:
            self.status_badge.setText("● 未配置")
            self.status_badge.setToolTip("请点击“AI 设置”填写 DeepSeek API Key")
        self.send_btn.setEnabled(configured and not self._busy)
        if self.logger:
            self.log_label.setText(f"日志：{self.logger.relative_path()}")

    def maybe_prompt_api_key(self) -> bool:
        """首次使用且没有 Key 时弹窗；返回是否刚刚保存了 Key。"""
        if not self.config.needs_key_prompt:
            return False
        parent = self.main if isinstance(self.main, QWidget) else self
        dlg = APIKeyPromptDialog(self.config, parent)
        dlg.exec_()
        if dlg.result_config is not None:
            self.config = dlg.result_config
            self.client = DeepSeekClient(self.config)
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

    def _refresh_context(self) -> None:
        try:
            self._context = build_context(self.main)
            self.context_label.setText("实验快照：" + context_digest(self._context))
        except Exception as exc:
            self._context = {}
            self.context_label.setText(f"实验快照读取失败：{exc}")

    def _new_chat(self) -> None:
        if self._busy:
            return
        if self._executor is not None:
            self._executor.stop("新对话，已取消原计划")
            self._executor = None
        self._history.clear()
        self._discard_plan()
        self.chat_view.clear()
        self._append_system("已开始新对话。每次提问都会重新读取当前实验快照。")
        if self.logger:
            self.logger.close()
        try:
            self.logger = AISessionLogger()
        except OSError:
            self.logger = None
        self._refresh_config_state()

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

    def _append(self, role: str, text: str) -> None:
        body = self._md_to_html(text)
        if role == "user":
            block = (
                '<div style="margin:10px 0 10px 40px;padding:9px 11px;'
                'background:#EBF8FF;border-left:3px solid #18548B;'
                'border-radius:4px;"><b style="color:#2B6CB0;">你</b><br>'
                + body
                + "</div>"
            )
        elif role == "ai":
            block = (
                '<div style="margin:10px 40px 10px 0;padding:9px 11px;'
                'background:#F1F6FD;border-left:3px solid #24578F;'
                'border-radius:4px;"><b style="color:#24578F;">AI</b><br>'
                + body
                + "</div>"
            )
        elif role == "error":
            block = (
                '<div style="margin:8px 30px 8px 0;padding:8px 10px;'
                'background:#FFF5F5;border-left:3px solid #E53E3E;'
                'border-radius:4px;color:#9B2C2C;"><b>错误</b><br>'
                + body
                + "</div>"
            )
        else:
            block = (
                '<div style="margin:6px 0;padding:5px 2px;color:#253E59;'
                'font-size:12px;">'
                + body
                + "</div>"
            )
        self.chat_view.moveCursor(QTextCursor.End)
        self.chat_view.insertHtml(block)
        self.chat_view.moveCursor(QTextCursor.End)
        self.chat_view.ensureCursorVisible()

    def _append_system(self, text: str) -> None:
        self._append("system", text)

    # ── 发送 ────────────────────────────────────────────────────
    def _quick_send(self, prompt: str) -> None:
        if self._busy:
            return
        self.input.setPlainText(prompt)
        self._send()

    def _send(self) -> None:
        if self._busy:
            return
        text = self.input.toPlainText().strip()
        if not text:
            return
        if not self.config.configured:
            self._open_settings()
            if not self.config.configured:
                return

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

        self._worker = DeepSeekWorker(self.client, messages, self)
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

    def _set_busy(self, busy: bool, status: str = "") -> None:
        self._busy = busy
        self.send_btn.setEnabled(self.config.configured and not busy)
        self.input.setEnabled(not busy)
        self.settings_btn.setEnabled(not busy)
        if status:
            self.footer_label.setText(status)
        elif not busy:
            self.footer_label.setText("AI 可能出错，请核对数据后再采纳。")

    def _on_done(self, text: str, meta: dict) -> None:
        self._history.append({"role": "assistant", "content": text})
        self._append("ai", text)
        latency = meta.get("latency_ms", 0)
        usage = meta.get("usage") or {}
        self.footer_label.setText(
            f"模型 {meta.get('model', self.config.model)} · {latency} ms · "
            f"tokens {usage.get('total_tokens', '—')}"
        )
        self._set_busy(False)
        self.footer_label.setText(
            f"模型 {meta.get('model', self.config.model)} · {latency} ms · "
            f"tokens {usage.get('total_tokens', '—')}"
        )

        plan, errors, raw = extract_plan(text)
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

    def _on_failed(self, error: str) -> None:
        self._append("error", error)
        self._set_busy(False)
        self.footer_label.setText("请求失败，请检查网络/Key/额度后重试。")
        if self.logger:
            self.logger.log("assistant_error", error=error)

    def _on_cancelled(self) -> None:
        self._append_system("请求已取消。")
        self._set_busy(False)

    def _on_worker_finished(self) -> None:
        self._worker = None
        if not self._busy:
            self.send_btn.setEnabled(self.config.configured)

    # ── 设置 ────────────────────────────────────────────────────
    def _open_settings(self) -> None:
        dlg = AISettingsDialog(self.config, self)
        if dlg.exec_() == QDialog.Accepted and dlg.result_config is not None:
            self.config = dlg.result_config
            self.client = DeepSeekClient(self.config)
            self._refresh_config_state()
            self._append_system(
                f"AI 配置已更新：{self.config.model}（Key {mask_key(self.config.api_key)}）。"
            )
            if self.logger:
                self.logger.log("config_changed", config=self.config.public_dict())

    # ── 计划展示/执行 ───────────────────────────────────────────
    def _show_plan(self, plan: Dict[str, Any], raw: str) -> None:
        self._plan = plan
        self._raw_plan = raw
        self.plan_summary.setText(
            f"{plan.get('plan_name', '实验计划')} ｜ {plan.get('summary', '')}  "
            f"｜ 共 {len(plan.get('steps', []))} 步 / 等待 {plan.get('total_delay', 0)} s"
        )
        rows = plan_rows(plan)
        self.plan_table.setRowCount(len(rows))
        for r, row in enumerate(rows):
            for c, value in enumerate(row):
                item = QTableWidgetItem(value)
                if c == 0:
                    item.setTextAlignment(Qt.AlignCenter)
                self.plan_table.setItem(r, c, item)
            self.plan_table.setItem(r, 4, QTableWidgetItem("待执行"))
        self.plan_box.setVisible(True)
        self.exec_btn.setEnabled(True)
        if self.logger:
            self.logger.log("plan_generated", plan=plan, raw_plan=raw)
        self._append_system("已生成实验计划，请核对参数和现场安全后点击“确认并执行”。")

    def _discard_plan(self) -> None:
        self._plan = None
        self._raw_plan = ""
        self.plan_box.setVisible(False)
        self.plan_table.setRowCount(0)

    def _execute_plan(self) -> None:
        if not self._plan or self._executor is not None:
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
        self.cancel_plan_btn.setEnabled(True)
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
            self.plan_table.setItem(index - 1, 4, QTableWidgetItem("完成" if ok else "失败"))
            if not ok:
                self.plan_table.item(index - 1, 4).setForeground(QColor("#C53030"))
        if self.logger:
            self.logger.log("plan_step_finished", index=index, ok=ok, detail=detail)

    def _on_plan_finished(self, ok: bool, summary: str) -> None:
        self._append_system(("✅ " if ok else "⛔ ") + summary)
        self.footer_label.setText(summary)
        self.exec_btn.setEnabled(True)
        self._executor = None
        if self.logger:
            self.logger.log("plan_finished", ok=ok, summary=summary)
        self._refresh_context()

    # ── 关闭 ────────────────────────────────────────────────────
    def closeEvent(self, event) -> None:  # type: ignore[override]
        if self._executor is not None:
            self._executor.stop("窗口关闭，计划已取消")
            self._executor = None
        if self._worker is not None and self._worker.isRunning():
            self._worker.cancel()
            self._worker.wait(1500)
        if self.logger:
            self.logger.log("session_end")
            self.logger.close()
            self.logger = None
        super().closeEvent(event)
        super().closeEvent(event)
