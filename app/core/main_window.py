"""
声速测量实验上位机 - 高级配色预览
基于 main_window.py 的完整功能布局
"""
from core.theme import palette_text, app_font, mpl_font, configure_matplotlib_font

import sys
import os
import json
import threading
import time
import numpy as np
from PyQt5.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QGridLayout, QSplitter, QGroupBox, QLabel, QPushButton, QComboBox,
    QScrollArea, QTextEdit, QLineEdit, QTableWidget, QTableWidgetItem, QHeaderView,
    QFrame, QSpinBox, QDoubleSpinBox, QAbstractSpinBox, QMessageBox, QDialog,
    QGraphicsDropShadowEffect, QShortcut, QStyledItemDelegate, QStyle,
    QMenu, QSizePolicy, QStackedWidget, QTabBar,
)
from PyQt5.QtCore import Qt, QSize, QPoint, pyqtSignal, QTimer, QSignalBlocker
from PyQt5.QtGui import QFont, QColor, QKeySequence, QPixmap, QPainter, QPen, QPolygon, QIcon
from matplotlib.backends.backend_qt5agg import FigureCanvasQTAgg as FigureCanvas
from matplotlib.figure import Figure
from matplotlib import rcParams

from ui.workbench_motion import AssistantButton, EventTitle, SidebarButton, Slide, WaveformCanvas, system_motion
from ui.workbench_tools import ToolsPopup
from .fitting_thread import FittingThread
from . import trials
from .measurements import detect_extrema, make_group, read_groups, read_waveform
from .serial_protocol import SerialProtocol
from .device_serial import DeviceLink
from .storage import USER_ROOT, DATA_DIR
from waveform_model.manager import WaveformModelManager
from waveform_model.ui import WaveformModelUI
from .theme import THEME, DASHBOARD_STYLE, SCIENCE_DIALOG_STYLE, DEMO_DIALOG_STYLE
from .ui_utils import apply_adaptive_size, adaptive_size, app_icon, FormDialog, NotesEdit

# 导入数据后动态播放时长(ms)：在此时长内逐个点显示；设为 0 则关闭，直接全部显示（临时功能）
IMPORT_PLAYBACK_MS = 4800


class _EmptyReadingDelegate(QStyledItemDelegate):
    """空读数格只画淡色占位，单元格文本仍保持空白，避免改动数据索引。"""

    def paint(self, painter, option, index):
        text = index.data(Qt.DisplayRole)
        if index.row() >= 1 and not text:
            painter.save()
            if option.state & QStyle.State_Selected:
                painter.fillRect(option.rect, option.palette.highlight())
            painter.setPen(QColor(palette_text("@border_dark@")))
            painter.drawText(option.rect.adjusted(0, 0, -4, 0), Qt.AlignRight | Qt.AlignVCenter, "—")
            painter.restore()
            return
        super().paint(painter, option, index)


def _chevron_icon(expanded: bool, color: str = palette_text("@secondary@")) -> QIcon:
    """用 Qt 绘制折叠箭头，避免依赖字体里的罕见三角字符。"""
    pix = QPixmap(24, 24)
    pix.setDevicePixelRatio(2.)
    pix.fill(Qt.transparent)
    painter = QPainter(pix)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setPen(QPen(QColor(color), 1.5, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    if expanded:
        painter.drawPolyline(QPolygon([QPoint(2, 4), QPoint(6, 8), QPoint(10, 4)]))
    else:
        painter.drawPolyline(QPolygon([QPoint(4, 2), QPoint(8, 6), QPoint(4, 10)]))
    painter.end()
    return QIcon(pix)


class CollapsibleSection(QWidget):
    """克制平面的可折叠分组容器，用于主次参数分层。"""

    def __init__(self, title: str, expanded: bool = True, meta: str = "", parent=None):
        super().__init__(parent)
        self._title = title
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(6)

        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(6)

        self.toggle_btn = QPushButton(title)
        self.toggle_btn.setObjectName("sectionToggle")
        self.toggle_btn.setCheckable(True)
        self.toggle_btn.setCursor(Qt.PointingHandCursor)
        self.toggle_btn.setIconSize(QSize(12, 12))
        self.toggle_btn.toggled.connect(self._sync)
        head.addWidget(self.toggle_btn, 1)

        self.meta_label = QLabel(meta)
        self.meta_label.setObjectName("sectionMeta")
        if not meta:
            self.meta_label.hide()
        head.addWidget(self.meta_label)
        root.addLayout(head)

        self.body = QWidget()
        self.body_layout = QVBoxLayout(self.body)
        self.body_layout.setContentsMargins(2, 2, 2, 4)
        self.body_layout.setSpacing(8)
        self.slide = Slide(self.body)
        root.addWidget(self.slide)

        self.set_expanded(expanded)

    def _sync(self, expanded: bool):
        self.toggle_btn.setIcon(_chevron_icon(expanded))
        self.toggle_btn.setText(self._title)
        button = getattr(self.window(), "ai_btn", None)
        self.slide.set_open(expanded, self.isVisible() and button and button.motion)

    def set_expanded(self, expanded: bool):
        if self.toggle_btn.isChecked() == bool(expanded):
            self._sync(bool(expanded))
        else:
            self.toggle_btn.setChecked(bool(expanded))

    def is_expanded(self) -> bool:
        return self.toggle_btn.isChecked()


class OfflineDemoDialog(QDialog):
    """独立非模态离线演示。合成数据只留在本窗口，不改主工作台。"""

    MARK = "离线演示·合成数据·非实测"
    STEPS = (
        "实验条件与驻波原理",
        "合成驻波与极值",
        "半波长、波长与声速",
        "本地核对与复核问题",
        "报告来源与人工复核",
    )

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("离线演示（60秒）")
        self.setModal(False)
        self.setWindowModality(Qt.NonModal)
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowContextHelpButtonHint)
        apply_adaptive_size(self, min_w=720, min_h=560, max_w=980, max_h=760)
        self.setStyleSheet(DEMO_DIALOG_STYLE)
        self._data = self._build_data()
        self._step = 0

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(8)
        banner = QLabel(self.MARK)
        banner.setObjectName("demoBanner")
        banner.setAlignment(Qt.AlignCenter)
        banner.setWordWrap(True)
        root.addWidget(banner)
        self.step_label = QLabel()
        self.step_label.setObjectName("demoStep")
        self.step_label.setWordWrap(True)
        root.addWidget(self.step_label)
        source = QLabel("数据来源：合成示例 · 非实测。本窗口不读取主工作台，不写入记录。")
        source.setObjectName("demoSource")
        source.setWordWrap(True)
        root.addWidget(source)

        self.stack = QStackedWidget()
        for page in (self._page_condition(), self._page_wave(), self._page_speed(), self._page_review(), self._page_report()):
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QFrame.NoFrame)
            scroll.setWidget(page)
            self.stack.addWidget(scroll)
        root.addWidget(self.stack, 1)

        hint = QLabel("手动翻页，约 60–90 秒。可随时退出演示。")
        hint.setObjectName("demoHint")
        hint.setWordWrap(True)
        root.addWidget(hint)

        nav = QHBoxLayout()
        self.prev_btn = QPushButton("上一步")
        self.prev_btn.clicked.connect(self._prev)
        self.next_btn = QPushButton("下一步")
        self.next_btn.setObjectName("demoNext")
        self.next_btn.clicked.connect(self._next)
        exit_btn = QPushButton("退出演示")
        exit_btn.clicked.connect(self.close)
        nav.addWidget(self.prev_btn)
        nav.addStretch()
        nav.addWidget(exit_btn)
        nav.addWidget(self.next_btn)
        root.addLayout(nav)
        self._show_step(0)

    @staticmethod
    def _build_data():
        """用已知合成驻波检出极值，再用已有 make_group 计算。不调用分析流水线。"""
        temp, freq = 30.0, 1.6
        first_min, half = 113.5, 107.0
        distance_mm = np.arange(80.0, 520.0 + 0.25, 0.5)
        pressure = 47.5 - 12.5 * np.cos(2.0 * np.pi * (distance_mm - first_min) / half)
        lows, highs = detect_extrema((distance_mm / 10.0).tolist(), pressure.tolist())
        min_mm = [round(x * 10.0, 1) for x, _ in lows[:4]]
        max_mm = [round(x * 10.0, 1) for x, _ in highs[:4]]
        if len(min_mm) < 4 or len(max_mm) < 4 or any(a >= b for a, b in zip(min_mm, min_mm[1:])):
            min_mm = [113.5, 220.5, 327.5, 434.5]
            max_mm = [167.0, 274.0, 381.0, 488.0]
        group = make_group(temp, freq, min_mm, max_mm)
        gaps = [round(min_mm[i + 1] - min_mm[i], 2) for i in range(3)]
        return {
            "temp": temp,
            "freq": freq,
            "distance_mm": distance_mm,
            "pressure": pressure,
            "min_mm": min_mm,
            "max_mm": max_mm,
            "gaps": gaps,
            "group": group,
        }

    def _card(self):
        card = QFrame()
        card.setObjectName("demoCard")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(6)
        return card, layout

    def _body(self, text):
        label = QLabel(text)
        label.setObjectName("demoBody")
        label.setWordWrap(True)
        label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        return label

    def _hero(self, title, subtitle):
        label = self._body(title)
        label.setObjectName("demoHero")
        desc = self._body(subtitle)
        desc.setObjectName("demoSubtitle")
        return label, desc

    def _metric(self, label, value, note):
        box = QFrame()
        box.setObjectName("demoMetric")
        lay = QVBoxLayout(box)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(4)
        name = self._body(label)
        name.setObjectName("demoMetricLabel")
        number = self._body(value)
        number.setObjectName("demoMetricValue")
        detail = self._body(note)
        detail.setObjectName("demoSubtitle")
        lay.addWidget(name)
        lay.addWidget(number)
        lay.addWidget(detail)
        return box

    def _page_condition(self):
        card, layout = self._card()
        data = self._data
        title, desc = self._hero("从驻波读出声速", "温度与频率可控 · 驻波法 · AI 辅助证据复核")
        layout.addWidget(title)
        layout.addWidget(desc)
        row = QHBoxLayout()
        row.addWidget(self._metric("合成温度", f"{data['temp']:.1f} ℃", "仅演示设定"))
        row.addWidget(self._metric("合成频率", f"{data['freq']:.3f} kHz", "非仪器实测"))
        layout.addLayout(row)
        layout.addSpacing(12)
        layout.addWidget(self._body("接收器沿传播方向移动，声压呈周期性极大和极小；相邻极小值之间的距离等于半个波长。"))
        layout.addWidget(self._body("证据路径： 合成驻波 → 极值间距 → 波长 λ → 声速 v → 本地核对与报告复核"))
        layout.addStretch()
        layout.addWidget(self._body("下一步：查看同一组合成波形和极小、极大各四点。"))
        return card

    def _page_wave(self):
        card, layout = self._card()
        data = self._data
        fig = Figure(figsize=(6.4, 2.6), dpi=100)
        fig.set_facecolor(palette_text("@surface@"))
        ax = fig.add_subplot(111)
        ax.set_facecolor(palette_text("@surface@"))
        ax.plot(data["distance_mm"], data["pressure"], color=palette_text("@signal@"), linewidth=1.4, label="合成声压")
        min_db = [float(np.interp(x, data["distance_mm"], data["pressure"])) for x in data["min_mm"]]
        max_db = [float(np.interp(x, data["distance_mm"], data["pressure"])) for x in data["max_mm"]]
        ax.scatter(data["min_mm"], min_db, c=palette_text("@carbon@"), marker="v", s=36, zorder=3, label="极小值")
        ax.scatter(data["max_mm"], max_db, c=palette_text("@plot_max@"), s=36, marker="^", zorder=3, label="极大值")
        from matplotlib.font_manager import FontProperties
        font = mpl_font(9)
        ax.set_xlabel("距离 (mm)", fontproperties=font)
        ax.set_ylabel("声压 (dB)", fontproperties=font)
        ax.grid(True, alpha=0.6, color=palette_text("@border@"))
        legend = ax.legend(loc="lower center", bbox_to_anchor=(0.5, 1.0), ncol=3, frameon=False, prop=font)
        for text in legend.get_texts():
            text.set_fontproperties(font)
        fig.subplots_adjust(left=0.105, right=0.97, bottom=0.27, top=0.78)
        canvas = FigureCanvas(fig)
        canvas.setMinimumHeight(170)
        canvas.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Ignored)
        layout.addWidget(canvas, 1)
        table = QTableWidget(4, 4)
        table.setHorizontalHeaderLabels(["序号", "极小值 (mm)", "序号", "极大值 (mm)"])
        table.verticalHeader().hide()
        table.setEditTriggers(QTableWidget.NoEditTriggers)
        table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        for i in range(4):
            values = (str(i + 1), f"{data['min_mm'][i]:.1f}", str(i + 1), f"{data['max_mm'][i]:.1f}")
            for col, text in enumerate(values):
                item = QTableWidgetItem(text)
                item.setTextAlignment(Qt.AlignCenter)
                table.setItem(i, col, item)
        table.verticalHeader().setSectionResizeMode(QHeaderView.Fixed)
        table.verticalHeader().setMinimumSectionSize(21)
        table.verticalHeader().setDefaultSectionSize(23)
        table.horizontalHeader().setFixedHeight(28)
        table.setFixedHeight(126)
        layout.addWidget(table)
        layout.addWidget(self._body("向下的三角标出波谷。读出四个极小值位置，用它们计算波长。"))
        return card

    def _page_speed(self):
        card, layout = self._card()
        data = self._data
        group = data["group"]
        title, desc = self._hero("从四个极小值到声速", "用合成示例的四个波谷计算波长，再乘以频率求声速。")
        layout.addWidget(title)
        layout.addWidget(desc)
        nums = QHBoxLayout()
        nums.addWidget(self._metric("平均半波长", f"{group['half_wl']:.2f} mm", "(第4点 − 第1点) / 3"))
        nums.addWidget(self._metric("波长 λ", f"{group['wavelength']:.2f} mm", "2 × 平均半波长"))
        nums.addWidget(self._metric("合成声速 v", f"{group['v_exp']:.2f} m/s", "v = λf"))
        layout.addLayout(nums)
        layout.addWidget(self._body(f"极小值：{'、'.join(f'{v:.1f}' for v in data['min_mm'])} mm；相邻间距：{'、'.join(f'{v:.2f}' for v in data['gaps'])} mm"))
        compare = QHBoxLayout()
        compare.addWidget(self._metric("理论对照", f"{group['v_theory']:.2f} m/s", "331.3 + 0.606T"))
        compare.addWidget(self._metric("相对误差", f"{group['error']:.2f}%", "保留差异，不向理论值修正"))
        layout.addLayout(compare)
        layout.addStretch()
        layout.addWidget(self._body("u / U95 与质量判据：未记录。"))
        return card

    def _page_review(self):
        card, layout = self._card()
        group = self._data["group"]
        title, desc = self._hero("怎样请 AI 复核结果", "本页只演示本地计算和提问方法，不调用模型。")
        layout.addWidget(title)
        layout.addWidget(desc)
        metrics = QHBoxLayout()
        metrics.addWidget(self._metric("合成声速", f"{group['v_exp']:.2f} m/s", "来自四个极小值"))
        metrics.addWidget(self._metric("理论对照", f"{group['v_theory']:.2f} m/s", "相对误差 " + f"{group['error']:.2f}%"))
        layout.addLayout(metrics)
        layout.addWidget(self._body("核对：极小值、相邻间距、平均半波长、λ、声速及理论对照。u / U95 与质量原因未记录。"))
        layout.addWidget(self._body("可复制的复核问题"))
        self.draft = QTextEdit()
        self.draft.setObjectName("demoDraft")
        self.draft.setReadOnly(True)
        positions = "、".join(f"{v:.1f}" for v in self._data["min_mm"])
        self.draft.setPlainText(
            f"合成示例（非实测）　{self._data['temp']:g} ℃，{self._data['freq']:g} kHz，"
            f"四个极小值位置为 {positions} mm，计算声速 {group['v_exp']:.2f} m/s。"
            "请复核间距、波长和声速，并解释与理论值的差异。不要修改原始点。"
        )
        self.draft.setFixedHeight(76)
        layout.addWidget(self.draft)
        copy_btn = QPushButton("复制复核问题")
        copy_btn.clicked.connect(self._copy_draft)
        actions = QHBoxLayout()
        actions.addWidget(copy_btn)
        self.copy_note = QLabel("")
        self.copy_note.setObjectName("demoHint")
        actions.addWidget(self.copy_note, 1)
        layout.addLayout(actions)
        layout.addStretch()
        return card

    def _page_report(self):
        card, layout = self._card()
        data = self._data
        group = data["group"]
        title, desc = self._hero("让每一项结果都有出处", "报告示意仅供演示，结论由人复核，不生成真实报告或评分。")
        layout.addWidget(title)
        layout.addWidget(desc)
        row = QHBoxLayout()
        row.addWidget(self._metric("合成声速", f"{group['v_exp']:.2f} m/s", "理论 " + f"{group['v_theory']:.2f} m/s"))
        row.addWidget(self._metric("相对误差", f"{group['error']:.2f}%", "非实测，不修饰异常"))
        layout.addLayout(row)
        layout.addWidget(self._body(f"数据来源：合成示例 · 非实测\n合成设定：{data['temp']:.1f} ℃ · {data['freq']:.3f} kHz（非仪器读数）\n记录条件、u / U95、质量原因：未记录"))
        layout.addWidget(self._body("人工复核：确认数据来源、原始极值、单位、与理论的差异及实验局限。"))
        layout.addStretch()
        layout.addWidget(self._body("关闭演示即可返回，设备状态和已有记录保持不变。"))
        return card

    def _copy_draft(self):
        QApplication.clipboard().setText(self.draft.toPlainText())
        self.copy_note.setText("已复制到剪贴板。未联网，也未发送。")

    def _show_step(self, index):
        self._step = index
        self.stack.setCurrentIndex(index)
        self.step_label.setText(f"{index + 1} / 5　{self.STEPS[index]}")
        self.prev_btn.setEnabled(index > 0)
        self.next_btn.setText("完成演示" if index == 4 else "下一步")

    def _prev(self):
        if self._step > 0:
            self._show_step(self._step - 1)

    def _next(self):
        if self._step >= 4:
            self.close()
            return
        self._show_step(self._step + 1)


class PreviewWindow(QMainWindow):
    """完整功能预览窗口"""

    # 拟合信号
    fit_complete = pyqtSignal(dict)
    fit_error = pyqtSignal(str)

    # 串口信号 (voice_db: dB精度0.01, time_s: 秒精度0.01)
    serial_data_received = pyqtSignal(float, float)
    # 带距离的上报 (voice_db, time_s, distance_cm)，对应下位机 0x02 帧
    serial_position_received = pyqtSignal(float, float, float)
    serial_error = pyqtSignal(str)

    def __init__(self, *, offline=False, username=""):
        super().__init__()
        self.setFont(app_font(11))
        self.setWindowTitle("温频可控声速测量系统")
        self.setWindowIcon(app_icon())
        self.setMinimumSize(QSize(760, 520))

        # 拟合线程
        self.fitting_thread = FittingThread()
        self.fitting_thread.on_fit_complete = self._on_fit_complete
        self.fitting_thread.on_error = self._on_fit_error

        # 串口协议
        self.serial_protocol = SerialProtocol()
        self.serial_protocol.on_data_received = self._on_serial_data
        self.serial_protocol.on_position_received = self._on_serial_position
        self.serial_protocol.on_error = self._on_serial_error

        self._device_rows = {}
        self._links = {}
        self._ports = []
        self._last_ports = {"cart": "", "temp": "", "sig": ""}
        self._need_reconnect = set()
        self._cart_confirmed = False
        self._closing = False
        self.logout_requested = False

        # 连接信号
        self.fit_complete.connect(self._handle_fit_complete)
        self.fit_error.connect(self._handle_fit_error)
        self.serial_data_received.connect(self._handle_serial_data)
        self.serial_position_received.connect(self._handle_serial_data)
        self.serial_error.connect(self._handle_serial_error)

        # 安装全局事件过滤器：点击表格外任意区域提交编辑
        QApplication.instance().installEventFilter(self)

        # 数据存储
        self.distance_data = []
        self.voice_data = []
        self.time_data = []

        # 拟合结果
        self.fit_result = None
        self.fit_curve_data = None
        self.fit_curves = []  # 存储多次拟合: [{freq, curve, color, result}]

        # 测量状态
        self.is_measuring = False
        self._is_simulated_data = False
        self._data_source = "none"  # none / measured / simulated / imported
        self._file_conditions = None  # 仅保存导入文件名里实际解析到的温度/频率
        self._dir_value = 1  # 0=后退, 1=前进，与方向按钮同步
        self._last_distance_cm = 0.0  # 最近一次距离(cm)，停测时也更新，供小车到达检测用

        # “移动到目标”状态
        self._positioning = False
        self._position_target_mm = None
        self._position_dir = 1

        # 缓存高频读取的配置值（避免每次串口数据包都解析UI控件）
        self._cached_correction = 0.00857
        self._cached_init_reading = 60.0

        # 实验评分跟踪
        self._init_read_error_count = 0   # 初始读数错误次数
        self._temp_freq_records = []       # [(temp, freq_khz), ...] 每次变更记录
        self._did_refresh = False          # 是否已刷新恢复出厂设置
        self._data_groups = []             # 已记录或导入的数据组
        self._experiment_conclusion = ""   # 实验结论（比较结果与实验报告同步）
        self._waveform_row = None
        self._playback_conditions = None
        self._min_row_meta = {}            # 两张表中同一次测量共用温度、频率
        self._waveform_origin = None       # 历史波形保留采集时的初始读数
        self._extrema = ([], [])  # 当前波形的谷底和波峰 (cm, dB)

        # AI 实验助手（懒加载，避免启动时初始化网络/RAG）
        self._ai_dialog = None
        self._demo_dialog = None

        # 标准数据库（懒加载，首次打开报告时初始化）
        self._standards_manager = None
        self._standard_point = None
        self._groups_dialog = None


        # 下位机响应跟踪
        self._waiting_response = False
        self._response_timer = QTimer(self)
        self._response_timer.setSingleShot(True)
        self._response_timer.timeout.connect(self._on_response_timeout)

        # “移动到目标”超时保护：1.5 秒收不到下位机数据就急停
        self._move_watchdog = QTimer(self)
        self._move_watchdog.setSingleShot(True)
        self._move_watchdog.setInterval(1500)
        self._move_watchdog.timeout.connect(self._on_move_watchdog)

        # 实时图表更新定时器
        self._chart_update_timer = QTimer(self)
        self._chart_update_timer.timeout.connect(self._draw_if_changed)
        self._chart_update_interval = 50
        self._last_draw_count = 0

        # 每 2 秒刷新三个设备的串口列表
        self._port_refresh_timer = QTimer(self)
        self._port_refresh_timer.timeout.connect(self._auto_refresh_ports)
        self._port_refresh_timer.setInterval(2000)

        # 导入动态回放
        self._playback = None
        self._playback_timer = None
        self._chart_limits = None
        self._manual_view = False
        self._mean_row = None
        self._row_waves = {}
        self._last_snapshot = None
        self._series_groups = []

        main_widget = QWidget()
        main_widget.setObjectName("workspace")
        main_widget.setStyleSheet(DASHBOARD_STYLE)
        self.setCentralWidget(main_widget)
        outer_layout = QVBoxLayout(main_widget)
        outer_layout.setContentsMargins(0, 0, 0, 0)
        outer_layout.setSpacing(0)

        # ═══ 顶部通栏：浅白平面 + 克制工具层级 ═══
        top_bar = QFrame()
        top_bar.setObjectName("masthead")
        top_bar.setFixedHeight(48)
        top_bar_layout = QHBoxLayout(top_bar)
        top_bar_layout.setContentsMargins(4, 0, 16, 0)
        top_bar_layout.setSpacing(8)

        self.settings_btn = SidebarButton()
        top_bar_layout.addWidget(self.settings_btn)
        logo = QLabel()
        logo.setObjectName("brandIcon")
        logo.setPixmap(self.windowIcon().pixmap(32, 32))
        top_bar_layout.addWidget(logo)

        app_title = QLabel("温频可控声速测量系统")
        app_title.setObjectName("appTitle")
        top_bar_layout.addWidget(app_title)
        self.mode_label = QLabel("未采集")
        self.mode_label.setObjectName("modeBadge")
        self.mode_label.setFixedHeight(24)
        top_bar_layout.addWidget(self.mode_label)
        top_bar_layout.addStretch()

        # 辅助工具（轻量无边框）
        self.guide_btn = QPushButton("实验指引")
        self.guide_btn.setToolTip("按顺序查看实验操作步骤。")
        self.guide_btn.clicked.connect(self._open_guide)
        top_bar_layout.addWidget(self.guide_btn)

        self.matrix_btn = QPushButton("多组计划")
        self.matrix_btn.setToolTip("规划多组温度/频率组合并逐组填入左侧；下发仍需手动确认。")
        self.matrix_btn.clicked.connect(self._open_matrix)
        top_bar_layout.addWidget(self.matrix_btn)

        self.summary_btn = QPushButton("导出摘要")
        self.summary_btn.setToolTip("将当前波长、声速与已记录数据组导出为文本摘要。")
        self.summary_btn.clicked.connect(self._export_analysis_summary)
        top_bar_layout.addWidget(self.summary_btn)

        self.data_proc_btn = QPushButton("数据处理")
        self.data_proc_btn.setObjectName("topSecondary")
        self.data_proc_btn.setToolTip("打开实验数据处理页：温度-声速图 / 频率-声速图")
        self.data_proc_btn.clicked.connect(self._open_data_processing)
        top_bar_layout.addWidget(self.data_proc_btn)

        self.ai_btn = AssistantButton()
        self.ai_btn.setObjectName("aiEntry")
        self.ai_btn.setToolTip("打开实验助手：先看本地诊断和当前阶段，提问需手动发送")
        self.ai_btn.clicked.connect(self._open_ai_assistant)
        top_bar_layout.addWidget(self.ai_btn)
        for btn in (self.guide_btn, self.matrix_btn, self.summary_btn, self.data_proc_btn):
            btn.hide()

        self.tools_btn = QPushButton("实验工具 ▾")
        self.tools_btn.setObjectName("topSecondary")
        self.tools_btn.setToolTip("导入、清空、导出、报告、数据处理和实验辅助")
        self.tools_menu = QMenu(self.tools_btn)
        top_bar_layout.addWidget(self.tools_btn)

        for button in (self.tools_btn, self.ai_btn):
            button.setFixedSize(104, 36)
        outer_layout.addWidget(top_bar)

        # ═══ 内容区：左侧分组参数导轨 + 右侧波形与实测结果主工作区 ═══
        content_layout = QHBoxLayout()
        content_layout.setContentsMargins(0, 0, 0, 0)
        content_layout.setSpacing(0)

        left_panel = QFrame()
        left_panel.setObjectName("settings")
        left_sidebar = QVBoxLayout(left_panel)
        left_sidebar.setContentsMargins(16, 12, 16, 12)
        left_sidebar.setSpacing(12)

        # 预构建设备连接行（保持三通道串口独立协议与 _device_rows 结构不变）
        cart_status = QLabel("未连接")
        temp_status = QLabel("未连接")
        sig_status = QLabel("未连接")
        for st_lbl in (cart_status, temp_status, sig_status):
            st_lbl.setObjectName("channelStatus")
            st_lbl.setAlignment(Qt.AlignCenter)
            st_lbl.setStyleSheet(
                palette_text("color: @secondary@; font-size: 12px; font-weight:bold;"
                " background-color: transparent; border: none;"
                " border-radius: 8px; padding: 4px 8px;")
            )
        cart_conn_w = self._create_device_panel("cart", cart_status)
        temp_conn_w, temp_param_w = self._create_device_panel("temp", temp_status)
        sig_conn_w, sig_param_w, sig_amp_w = self._create_device_panel("sig", sig_status)
        self.port_combo, self.connect_btn, self.status_label = self._device_rows["cart"]

        # 分组 1（默认展开）：设备连接
        self._sec_devices = CollapsibleSection("设备连接", expanded=True, meta="三通道串口")
        channel_hints = {"小车": "位移与声压", "温控": "恒温控制", "信号源": "频率输出"}
        for title_txt, st_lbl, conn_w in (
            ("小车", cart_status, cart_conn_w),
            ("温控", temp_status, temp_conn_w),
            ("信号源", sig_status, sig_conn_w),
        ):
            row_head = QHBoxLayout()
            row_head.setContentsMargins(0, 0, 0, 0)
            row_head.setSpacing(8)
            name_col = QVBoxLayout()
            name_col.setContentsMargins(0, 0, 0, 0)
            name_col.setSpacing(0)
            lbl = QLabel(title_txt)
            lbl.setObjectName("channelName")
            hint = QLabel(channel_hints[title_txt])
            hint.setObjectName("channelHint")
            name_col.addWidget(lbl)
            name_col.addWidget(hint)
            st_lbl.setObjectName("channelStatus")
            st_lbl.setAlignment(Qt.AlignCenter)
            row_head.addLayout(name_col, 1)
            row_head.addWidget(st_lbl, 0, Qt.AlignVCenter)
            self._sec_devices.body_layout.addLayout(row_head)
            self._sec_devices.body_layout.addWidget(conn_w)
        left_sidebar.addWidget(self._sec_devices)

        # 分组 2（默认展开）：温频参数
        self._sec_params = CollapsibleSection("温频参数", expanded=True, meta="核心条件")
        self._sec_params.body_layout.addWidget(temp_param_w)
        self._sec_params.body_layout.addWidget(sig_param_w)
        left_sidebar.addWidget(self._sec_params)

        # 分组 3（默认收起）：位置与校准（次要项）
        self._sec_position = CollapsibleSection("位置与校准", expanded=False, meta="次要")
        self._sec_position.body_layout.addWidget(self._create_calibration_panel())
        self._sec_position.body_layout.addWidget(self._create_target_panel())
        self._sec_position.body_layout.addWidget(sig_amp_w)
        left_sidebar.addWidget(self._sec_position)

        # 分组 4（默认收起）：会话与账号（次要项）
        self._sec_session = CollapsibleSection("会话与账号", expanded=False, meta="更多")
        if username:
            account = QLabel("当前账号　" + username)
            account.setTextFormat(Qt.PlainText)
            account.setWordWrap(True)
            self._sec_session.body_layout.addWidget(account)
        logout_btn = QPushButton("切换用户 / 退出登录")
        logout_btn.setObjectName("subtleBtn")
        logout_btn.clicked.connect(self._logout)
        self._sec_session.body_layout.addWidget(logout_btn)
        left_sidebar.addWidget(self._sec_session)

        self.rail_note = QLabel("连接、下发和测量都需手动确认。急停随时可用。")
        self.rail_note.setObjectName("railNote")
        self.rail_note.setWordWrap(True)
        left_sidebar.addWidget(self.rail_note)
        left_sidebar.addStretch()

        self._left_scroll = QScrollArea()
        self._left_scroll.setObjectName("settingsScroll")
        self._left_scroll.setFixedWidth(272)
        self._left_scroll.setWidgetResizable(True)
        self._left_scroll.setFrameShape(QFrame.NoFrame)
        self._left_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self._left_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self._left_scroll.setWidget(left_panel)
        self._rail = Slide(self._left_scroll, horizontal=True)
        content_layout.addWidget(self._rail)
        self._rail.animation.finished.connect(self._settle_rail)

        # ═══ 右侧主工作区：顶部实测结果条 + 核心波形区 + 底部清晰操作栏 ═══
        right_panel = QWidget()
        right_area = QVBoxLayout(right_panel)
        self._workspace_layout = right_area

        from ui.analysis_panel import AnalysisPanel
        self.analysis_panel = AnalysisPanel()

        self.device_strip = QFrame()
        self.device_strip.setObjectName("deviceStrip")
        strip_layout = QHBoxLayout(self.device_strip)
        strip_layout.setContentsMargins(0, 0, 0, 0)
        strip_layout.setSpacing(16)
        self._strip_labels = {}
        for key, name in (("cart", "小车"), ("temp", "温控"), ("sig", "信号源")):
            chip = QLabel(f"{name} 未连接")
            chip.setObjectName("stripChannel")
            chip.setAlignment(Qt.AlignCenter)
            self._strip_labels[key] = chip
            strip_layout.addWidget(chip)
        strip_layout.addStretch()
        self.alert_label = QLabel("")
        self.alert_label.setObjectName("alertBar")
        self.alert_label.setMinimumHeight(24)
        self.alert_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.alert_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        status = QHBoxLayout()
        status.setSpacing(8)
        self.mode_select = QTabBar()
        self.mode_select.setObjectName("seriesMode")
        self.mode_select.setDrawBase(False)
        self.mode_select.addTab("重复测量")
        self.mode_select.addTab("变条件测量")
        self.mode_select.setFixedSize(192, 32)
        self.mode_select.setAccessibleName("测量方式")
        self.mode_select.setToolTip("重复测量要求温度、频率和来源一致。变条件测量可逐次修改条件，分别统计。")
        self.mode_select.currentChanged.connect(self._change_mode)
        status.addWidget(self.mode_select)
        self.conditions_btn = QPushButton("逐次条件与结果")
        self.conditions_btn.setFixedSize(128, 32)
        self.conditions_btn.setObjectName("seriesButton")
        self.conditions_btn.clicked.connect(self._show_trials)
        status.addWidget(self.conditions_btn)
        self.finish_replay_btn = QPushButton("显示全部")
        self.finish_replay_btn.setFixedSize(96, 32)
        self.finish_replay_btn.setObjectName("seriesButton")
        self.finish_replay_btn.clicked.connect(self._import_or_finish_playback)
        self.finish_replay_btn.hide()
        status.addWidget(self.finish_replay_btn)
        status.addWidget(self.device_strip)
        status.addWidget(self.alert_label, 1)
        right_area.addLayout(status)

        self.chart_title_label = EventTitle("声压驻波波形")
        self.chart_title_label.setObjectName("chartTitle")
        self.reading_status = QLabel("")
        self.reading_status.hide()

        # 只滚动实验内容，设备状态与安全操作始终留在窗口内。
        page = QWidget()
        page.setObjectName("workspace")
        self._body = QVBoxLayout(page)
        self._body.setContentsMargins(0, 0, 0, 0)
        self._body.setSpacing(8)
        self._body.addWidget(self._create_chart_panel(), 1)
        self.work_scroll = QScrollArea()
        self.work_scroll.setObjectName("workScroll")
        self.work_scroll.setFrameShape(QFrame.NoFrame)
        self.work_scroll.setWidgetResizable(True)
        self.work_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.work_scroll.setWidget(page)
        right_area.addWidget(self.work_scroll, 1)
        content_layout.addWidget(right_panel, stretch=1)
        outer_layout.addLayout(content_layout, stretch=1)
        outer_layout.addWidget(self._create_control_bar())
        self.tools_popup = ToolsPopup(self, self.tools_btn, self.tools_menu)
        self.tools_btn.clicked.connect(self.tools_popup.toggle)

        # 波形模型管理器（创建于 chart_panel 之后，供拟合使用）
        self.waveform_model_manager = WaveformModelManager()
        self.waveform_model_ui = WaveformModelUI(self.waveform_model_manager)

        self._realtime_panel = self._create_realtime_panel()

        # 配置文件路径
        self._config_path = str(USER_ROOT / "config" / "app.json")

        # 初始化串口（必须在 UI 创建之后）
        if not offline:
            self._init_serial()

        # 加载保存的配置（修正值）
        self._load_config()
        if hasattr(self, "temp_input"):
            self.temp_input.valueChanged.connect(lambda _value: self._sync_reading_context())
        if hasattr(self, "sig_freq_input"):
            self.sig_freq_input.valueChanged.connect(lambda _value: self._sync_reading_context())
        self._refresh_source_ui()

    def eventFilter(self, obj, event):
        """全局事件过滤：
        1) 数值框/下拉框上的滚轮不改数值，改为滚动其所在滚动区域；
        2) 点击表格外任意位置提交极值表格编辑。
        """
        from PyQt5.QtCore import QEvent
        # 小屏优先滚到完整读数。画布用 Ctrl + 滚轮单独缩放。
        if event.type() == QEvent.Wheel and hasattr(self, "work_scroll"):
            on_chart = obj is self.canvas and not (event.modifiers() & Qt.ControlModifier)
            on_table = any(obj is t.viewport() for t in self.reading_tables)
            if (on_chart or on_table) and self.work_scroll.verticalScrollBar().maximum():
                QApplication.sendEvent(self.work_scroll.viewport(), event)
                return True
        # 1) 滚轮只用于滚动界面，不改变 SpinBox / ComboBox 数值
        if event.type() == QEvent.Wheel and isinstance(obj, (QAbstractSpinBox, QComboBox)):
            p = obj.parentWidget()
            while p is not None and not isinstance(p, QScrollArea):
                p = p.parentWidget()
            if isinstance(p, QScrollArea):
                QApplication.sendEvent(p.viewport(), event)
            return True
        if event.type() == QEvent.MouseButtonPress:
            for table in getattr(self, 'reading_tables', ()):
                if table.state() == QTableWidget.EditingState:
                    pos = table.viewport().mapFromGlobal(event.globalPos())
                    if not table.viewport().rect().contains(pos):
                        table.clearFocus()
        return super().eventFilter(obj, event)

    def _create_calibration_panel(self):
        widget = QWidget()
        grid = QGridLayout(widget)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(6)
        grid.setColumnMinimumWidth(0, 56)
        grid.setColumnStretch(1, 1)
        self.corr_input = QLineEdit("0.00857", widget)
        self.corr_input.editingFinished.connect(self._on_correction_changed)
        self.corr_input.hide()
        self.init_read_input = QLineEdit("60.0")
        self.init_read_input.setAlignment(Qt.AlignCenter)
        self.init_read_input.setToolTip("初始读数，默认 60.0 mm，精度 0.1 mm")
        self.init_read_input.editingFinished.connect(self._on_init_reading_changed)
        self.restore_btn = QPushButton("恢复")
        self.restore_btn.setObjectName("subtleBtn")
        self.restore_btn.setToolTip("恢复初始读数 60.0 mm，并将当前位置设为起点")
        self.restore_btn.clicked.connect(self._refresh_init_reading)
        self.restore_btn.setFixedWidth(56)
        grid.addWidget(QLabel("初始读数"), 0, 0)
        grid.addWidget(self.init_read_input, 0, 1)
        grid.addWidget(self.restore_btn, 0, 2)
        return widget

    def _create_target_panel(self):
        """“移动到目标”：目标位置(mm) + 移动按钮。"""
        widget = QWidget()
        grid = QGridLayout(widget)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(6)
        grid.setColumnMinimumWidth(0, 56)
        grid.setColumnStretch(1, 1)

        self.target_pos_input = QDoubleSpinBox()
        self.target_pos_input.setDecimals(1)
        self.target_pos_input.setRange(0.0, 500.0)
        self.target_pos_input.setSingleStep(1.0)
        self.target_pos_input.setValue(200.0)
        self.target_pos_input.setAlignment(Qt.AlignCenter)
        self.target_pos_input.setButtonSymbols(QAbstractSpinBox.NoButtons)
        self.target_pos_input.setToolTip("目标位置（mm），与图中“距离(mm)”一致（含起点）")

        self.move_to_btn = QPushButton("移动")
        self.move_to_btn.setObjectName("subtleBtn")
        self.move_to_btn.setFixedWidth(56)
        self.move_to_btn.setToolTip("按当前速度移动到目标位置（不开始测量）")
        self.move_to_btn.clicked.connect(self._move_to_target)

        grid.addWidget(QLabel("目标 mm"), 0, 0)
        grid.addWidget(self.target_pos_input, 0, 1)
        grid.addWidget(self.move_to_btn, 0, 2)
        return widget

    def _create_reading_table(self):
        """四个位置、六次重复测量，首尾为只读标题和平均值。"""
        table = QTableWidget(8, 4)
        table.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        table.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        table.setMinimumWidth(0)
        table.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        table.horizontalHeader().hide()
        table.horizontalHeader().setMinimumSectionSize(32)
        table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        table.verticalHeader().setMinimumSectionSize(24)
        table.verticalHeader().setSectionResizeMode(QHeaderView.Fixed)
        table.verticalHeader().setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        table.setVerticalHeaderLabels(["位置", *[f"第{i}次" for i in range(1, 7)], "均值"])
        table.setSelectionMode(QTableWidget.SingleSelection)
        table.setEditTriggers(QTableWidget.DoubleClicked | QTableWidget.EditKeyPressed |
                              QTableWidget.AnyKeyPressed | QTableWidget.SelectedClicked)
        table.setShowGrid(False)
        table.setItemDelegate(_EmptyReadingDelegate(table))
        table.setStyleSheet(palette_text("""
            QTableWidget { border:none; background:@surface@; color:@carbon@;
                font:bold 15px Source Han Sans CN; selection-background-color:@hover@; selection-color:@carbon@; }
            QTableWidget[compact="true"] { font-size:13px; }
            QTableWidget::item { padding:0; border:none; }
            QHeaderView::section { background:@surface@; color:@secondary@;
                font:bold 13px Source Han Sans CN; padding:0; border:none; }
            QLineEdit { min-height:0; padding:0 4px; border-radius:4px; }
        """))
        for r in range(8):
            for c in range(4):
                item = QTableWidgetItem(f"第{c+1}点" if r == 0 else "")
                item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                if r in (0, 7):
                    item.setFlags(Qt.ItemIsEnabled)
                    item.setForeground(QColor(palette_text("@carbon@") if r == 7 else palette_text("@secondary@")))
                    if r == 0:
                        font = app_font(11)
                        font.setPixelSize(12)
                        item.setFont(font)
                elif not item.text():
                    item.setForeground(QColor(palette_text("@border_dark@")))
                table.setItem(r, c, item)
        table.itemChanged.connect(self._on_reading_changed)
        table.cellClicked.connect(lambda r, _: self._select_trial(r))
        table.verticalHeader().setSectionsClickable(True)
        table.verticalHeader().sectionClicked.connect(self._select_trial)
        return table

    def _create_chart_panel(self) -> QWidget:
        """波形与两张常驻极值表共用主工作区。"""
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        chart_card = QFrame()
        chart_card.setObjectName("panel")
        self._chart_card = chart_card
        chart_layout = QVBoxLayout(chart_card)
        chart_layout.setContentsMargins(12, 8, 12, 8)
        chart_layout.setSpacing(4)

        chart_head = QHBoxLayout()
        chart_head.setSpacing(8)
        chart_head.addWidget(self.chart_title_label)

        self._point_summary = QHBoxLayout()
        self.latest_point_label = QLabel()
        self.extrema_label = QLabel()
        for label in (self.latest_point_label, self.extrema_label):
            label.setObjectName("latestPoint")
            label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            self._point_summary.addWidget(label)
        self._point_summary.setStretch(0, 1)
        chart_head.addLayout(self._point_summary, 1)
        chart_layout.addLayout(chart_head)

        self.empty_actions = QFrame()
        ready = QHBoxLayout(self.empty_actions)
        ready.setContentsMargins(0, 0, 0, 0)
        ready.setSpacing(12)
        self.ready_title = QLabel()
        self.ready_title.setObjectName("startLead")
        ready.addWidget(self.ready_title)
        self.ready_import_btn = QPushButton("导入 CSV")
        self.ready_import_btn.setObjectName("emptyAction")
        self.ready_import_btn.setFixedSize(104, 44)
        self.ready_import_btn.setToolTip("选择已有实验记录，只回放文件中的原始采样点")
        ready.addWidget(self.ready_import_btn)
        self.ready_import_btn.clicked.connect(self._import_or_finish_playback)
        chart_layout.addWidget(self.empty_actions, 1, Qt.AlignCenter)
        self._chart_row = QHBoxLayout()
        self._chart_row.setSpacing(12)
        self._chart_row.addWidget(chart_card, 1)
        self._chart_row.addWidget(self.analysis_panel)
        layout.addLayout(self._chart_row, 1)

        configure_matplotlib_font()
        rcParams['axes.unicode_minus'] = False

        self.figure = Figure(figsize=(7, 4.4), dpi=100, facecolor=palette_text('@surface@'))
        self.canvas = WaveformCanvas(self.figure)
        self.canvas.setStyleSheet(palette_text("background-color: @surface@;"))
        self.canvas.setMinimumHeight(160)
        self.canvas.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
        chart_layout.addWidget(self.canvas, 1)

        self.ax = self.figure.add_subplot(111, facecolor=palette_text('@surface@'))
        self.canvas.mpl_connect("resize_event", self._position_plot)
        self._style_waveform()
        self.canvas.setToolTip("圆点为原始采样值，按记录顺序直线连接。Ctrl + 滚轮缩放，左键拖拽平移，双击复原。")
        self.canvas.draw_idle()

        # ── 交互：鼠标拖拽平移 + 滚轮缩放 ──
        self._pan_active = False
        self._pan_x0 = None
        self._pan_y0 = None
        self._pan_xlim0 = None
        self._pan_ylim0 = None
        self.canvas.mpl_connect('button_press_event', self._on_chart_press)
        self.canvas.mpl_connect('button_release_event', self._on_chart_release)
        self.canvas.mpl_connect('motion_notify_event', self._on_chart_motion)
        self.canvas.mpl_connect('scroll_event', self._on_chart_scroll)

        self._inline_readings = QFrame()
        self._inline_readings.setObjectName("readingPanel")
        self.readings_heading = EventTitle("极值读数")
        self.readings_heading.setObjectName("readingsHeading")
        self.readings_meta = QLabel("记录 0 / 6")
        self.readings_meta.setObjectName("readingsMeta")

        self.min_table = self._create_reading_table()
        self.max_table = self._create_reading_table()
        self.reading_tables = (self.min_table, self.max_table)
        self._min_table_label = QLabel("极小值（mm）")
        self._max_table_label = QLabel("极大值（mm）")
        self._min_table_label.setObjectName("minTableTitle")
        self._max_table_label.setObjectName("maxTableTitle")
        for table, label in (
            (self.min_table, self._min_table_label),
            (self.max_table, self._max_table_label),
        ):
            table.setAccessibleName(label.text())
            table.setToolTip("单击已记录行核对该次波形与同组均值。双击编辑，按位置递增填写。")

        self.table_result = QLabel()
        self.table_result.setObjectName("tableResult")
        self.table_result.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.record_group_btn = QPushButton("保存实验")
        self.record_group_btn.setObjectName("record")
        self.record_group_btn.clicked.connect(self._on_record_group_clicked)

        self.import_groups_btn = QPushButton("导入数据组")
        self.import_groups_btn.setObjectName("subtleBtn")
        self.import_groups_btn.setToolTip("从 CSV 导入温度、频率、四个极小值位置以及可选的极大值位置")
        self.import_groups_btn.clicked.connect(self._import_groups_csv)
        self.process_groups_btn = QPushButton("比较结果")
        self.process_groups_btn.setObjectName("subtleBtn")
        self.process_groups_btn.clicked.connect(self._process_data_groups)
        self.report_btn = QPushButton("生成报告")
        self.report_btn.setObjectName("subtleBtn")
        self.report_btn.clicked.connect(self._open_report)
        for btn in (self.import_groups_btn, self.process_groups_btn, self.report_btn):
            btn.setMinimumHeight(36)

        grid = QGridLayout(self._inline_readings)
        grid.setContentsMargins(12, 8, 12, 8)
        grid.setHorizontalSpacing(16)
        grid.setVerticalSpacing(4)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        title = QHBoxLayout()
        title.setSpacing(12)
        title.addWidget(self.readings_heading, 0, Qt.AlignBaseline)
        title.addWidget(self.readings_meta, 0, Qt.AlignBaseline)
        title.addStretch()
        self._reading_header = QHBoxLayout()
        self._reading_header.setSpacing(8)
        self._reading_header.addLayout(title, 1)
        self._reading_header.addWidget(self.analysis_panel.condition_group)
        grid.addLayout(self._reading_header, 0, 0, 1, 2)
        grid.addWidget(self._min_table_label, 1, 0)
        grid.addWidget(self._max_table_label, 1, 1)
        grid.addWidget(self.min_table, 2, 0)
        grid.addWidget(self.max_table, 2, 1)
        footer = QHBoxLayout()
        self.record_group_btn.setFixedSize(128, 44)
        footer.addWidget(self.record_group_btn)
        footer.setSpacing(16)
        detail = QVBoxLayout()
        detail.setSpacing(4)
        detail.addWidget(self.analysis_panel.diag_evidence)
        detail.addWidget(self.analysis_panel.diag_quality)
        footer.addLayout(detail, 1)
        self.table_result.setWordWrap(True)
        self.table_result.setMinimumWidth(216)
        footer.addWidget(self.table_result)
        grid.addLayout(footer, 3, 0, 1, 2)
        layout.addWidget(self._inline_readings)
        for btn in (self.import_groups_btn, self.process_groups_btn, self.report_btn):
            btn.hide()
        return widget

    def _rebuild_tools_menu(self):
        menu = self.tools_menu
        menu.clear()
        def entry(parent, text, button):
            action = parent.addAction(text)
            action.setEnabled(button.isEnabled())
            action.triggered.connect(button.click)

        busy = self.is_measuring or self._positioning or bool(self._playback)
        entry(menu, "显示全部　完成回放" if self._playback else "导入 CSV　历史波形", self.import_data_btn)
        reopen = menu.addAction("打开实验　恢复读数")
        reopen.setEnabled(not busy)
        reopen.triggered.connect(self._open_series)
        entry(menu, "比较结果　声速与误差", self.process_groups_btn)
        entry(menu, "生成报告　证据与评分", self.report_btn)
        export = menu.addMenu("导出")
        entry(export, "实验摘要　文本", self.summary_btn)
        wave = export.addAction("当前波形　原始 CSV")
        wave.setEnabled(bool(self.distance_data) and not busy)
        wave.triggered.connect(self._export_csv)
        advanced = menu.addMenu("高级")
        for text, button in (
            ("查看实验指引", self.guide_btn),
            ("规划多次测量", self.matrix_btn),
            ("导入读数表 CSV", self.import_groups_btn),
            ("按温度和频率绘图", self.data_proc_btn),
        ):
            entry(advanced, text, button)
        motion = advanced.addAction("界面动效")
        motion.setCheckable(True)
        motion.setEnabled(system_motion())
        motion.setChecked(self.ai_btn.motion and motion.isEnabled())
        motion.toggled.connect(self._set_motion)
        motion.toggled.connect(self._save_config)
        entry(advanced, "清空工作台", self.clear_data_btn)

    def _set_motion(self, enabled):
        self.ai_btn.motion = enabled and system_motion()
        if not self.ai_btn.motion:
            self.tools_popup.dismiss(immediate=True)
            if self._rail.animation.state():
                self._settle_rail()
            for section in self.findChildren(CollapsibleSection):
                if section.slide.animation.state():
                    section.slide.set_open(section.is_expanded(), False)
            self.ai_btn._fade(0.)
            self.chart_title_label.signal(False)
            self.readings_heading.signal(False)

    def _cart_is_simulated(self) -> bool:
        port = ""
        if hasattr(self, "port_combo"):
            port = self.port_combo.currentText() or ""
        return bool(self._is_simulated_data) or str(port).upper().startswith("SIM-")

    def _active_source(self) -> str:
        # 来源在导入/测量开始时确定，不依赖是否已有采样点。
        if self._data_source in ("measured", "simulated", "imported"):
            return self._data_source
        if self._cart_is_simulated():
            return "simulated"
        return "none"

    def _start_button_text(self) -> str:
        return "开始模拟" if self._cart_is_simulated() else "开始测量"

    def _source_terms(self, source=None) -> dict:
        source = source or self._active_source()
        table = {
            "measured": {
                "badge": "硬件实测",
                "badge_tip": "当前为真实硬件采集结果",
                "curve": "实测声压",
                "min": "极小值 (实测)",
                "max": "极大值 (实测)",
                "start": "开始测量",
                "empty_title": "尚无实测波形",
                "empty_hint": "在左侧连接设备或点击底部「导入数据」，随后点击「开始测量」。",
                "point": "实测",
            },
            "simulated": {
                "badge": "离线模拟",
                "badge_tip": "离线模拟模式：图中波形与读数为模拟数据，非真实硬件采集",
                "curve": "模拟声压",
                "min": "极小值 (模拟)",
                "max": "极大值 (模拟)",
                "start": "开始模拟",
                "empty_title": "尚无模拟波形",
                "empty_hint": "已连接模拟设备。点击底部「开始模拟」，或点击「导入数据」回放历史波形。",
                "point": "模拟",
            },
            "imported": {
                "badge": "导入回放",
                "badge_tip": "当前为导入或回放波形，不是本次硬件实测",
                "curve": "声压",
                "min": "极小值",
                "max": "极大值",
                "start": "开始模拟" if self._cart_is_simulated() else "开始测量",
                "empty_title": "尚无回放波形",
                "empty_hint": "点击底部「导入数据」回放历史波形。",
                "point": "",
            },
            "none": {
                "badge": "",
                "badge_tip": "",
                "curve": "声压",
                "min": "极小值",
                "max": "极大值",
                "start": "开始模拟" if self._cart_is_simulated() else "开始测量",
                "empty_title": "尚无波形",
                "empty_hint": "在左侧连接设备或点击底部「导入数据」，随后点击开始按钮。",
                "point": "",
            },
        }
        return table.get(source, table["none"])

    def _set_data_source(self, source: str, redraw: bool = False):
        self._data_source = source if source in ("measured", "simulated", "imported") else "none"
        self._refresh_source_ui()
        if redraw and self.distance_data:
            self._draw_chart()

    def _refresh_source_ui(self):
        terms = self._source_terms()
        source = self._active_source()
        if hasattr(self, "analysis_panel") and hasattr(self.analysis_panel, "set_source"):
            self.analysis_panel.set_source(source)
        elif hasattr(self, "analysis_panel") and hasattr(self.analysis_panel, "set_simulated"):
            self.analysis_panel.set_simulated(source == "simulated")
        if hasattr(self, "start_measure_btn") and not self.is_measuring:
            self.start_measure_btn.setText(self._start_button_text())
            self._sync_start_button_look()
        if hasattr(self, "mode_label"):
            if getattr(self, "is_measuring", False):
                running = "模拟采集中 · 非实测" if source == "simulated" else "采集中"
            elif getattr(self, "_playback", None) is not None:
                running = "回放中"
            else:
                running = {
                    "measured": "硬件实测",
                    "simulated": "离线模拟 · 非实测",
                    "imported": "文件回放",
                    "none": "未采集",
                }.get(source, "未采集")
            self.mode_label.setText(running)
            self.mode_label.setToolTip(terms["badge_tip"])
        empty = not self.distance_data
        if hasattr(self, "empty_actions"):
            self.empty_actions.setVisible(empty)
        if hasattr(self, "canvas"):
            if self.canvas.isHidden() != empty:
                # 参数栏重排后，让滚动页按新宽度重算首帧高度，不沿用上次的换行缓存。
                QTimer.singleShot(0, self.work_scroll.widget().updateGeometry)
            self.canvas.setVisible(not empty)
        if hasattr(self, "latest_point_label"):
            self.latest_point_label.setVisible(not empty)
            self.extrema_label.setVisible(not empty)
        self._sync_device_strip()
        self._sync_reading_context()

    def _refresh_ready_panel(self):
        if self.is_measuring:
            title = "等待模拟采样" if self._active_source() == "simulated" else "等待小车采样"
        elif self._playback:
            title = "正在读取波形"
        elif self.serial_protocol.is_connected:
            title = "核对条件后开始测量"
        else:
            title = "选择串口并连接小车" if self.settings_btn.isChecked() else "展开参数栏连接小车"
        self.ready_title.setText(title)
        self.ready_import_btn.setVisible(not self.is_measuring and not self._playback)

    def _sync_start_button_look(self):
        if not hasattr(self, "start_measure_btn"):
            return
        blocked = (not self.is_measuring) and (not getattr(self.serial_protocol, "is_connected", False))
        self.start_measure_btn.setProperty("blocked", blocked)
        self.start_measure_btn.style().unpolish(self.start_measure_btn)
        self.start_measure_btn.style().polish(self.start_measure_btn)
        if blocked:
            self.start_measure_btn.setToolTip("小车尚未连接。开始前请先在左侧连接设备；点击后仍按原安全检查提示。")
        else:
            self.start_measure_btn.setToolTip("")

    def _record_count(self):
        if not hasattr(self, "reading_tables"):
            return 0
        return sum(1 for r in range(1, 7) if not self._empty_reading_row(r))

    def _recorded_condition_text(self):
        if self._min_row_meta.get(self._waveform_row, {}).get("edited"):
            t, f = self._row_conditions(self._waveform_row)
            return f"修订 {t:g} ℃ · {f:g} kHz", f"{f:g} kHz"
        if self._data_source == "imported":
            if self._file_conditions:
                temp, freq = self._file_conditions
                temp_txt = "未记录" if temp is None else f"{float(temp):g} ℃"
                freq_txt = "未记录" if not freq else f"{float(freq):g} kHz"
                if temp is None and not freq:
                    return "未记录", "未记录"
                return f"{temp_txt} · {freq_txt}", freq_txt
            return "未记录", "未记录"
        if self.distance_data:
            if self._waveform_row not in self._min_row_meta:
                return "未记录", "未记录"
            temp, freq = self._row_conditions(self._waveform_row)
            return f"{temp:g} ℃ · {freq:g} kHz", f"{freq:g} kHz"
        metas = list(self._min_row_meta.values())
        if metas:
            temps = {round(float(item["temp"]), 3) for item in metas}
            freqs = {round(float(item["freq_khz"]), 3) for item in metas}
            if len(temps) == 1 and len(freqs) == 1:
                temp = next(iter(temps))
                freq = next(iter(freqs))
                return f"{temp:g} ℃ · {freq:g} kHz", f"{freq:g} kHz"
            return "各组条件不同", "未记录"
        return "未记录", "未记录"

    def _sync_reading_context(self):
        if not hasattr(self, "analysis_panel") or not hasattr(self.analysis_panel, "set_context"):
            return
        source = self._active_source()
        source_short = {
            "measured": "硬件实测",
            "simulated": "离线模拟 · 非实测",
            "imported": "导入回放 · 非实测",
            "none": "未采集",
        }.get(source, "未采集")
        actual = "—"
        if hasattr(self, "temp_current_input"):
            raw = (self.temp_current_input.text() or "").strip()
            if raw and raw != "—":
                actual = raw if raw.endswith("℃") else f"{raw} ℃"
        target = "—"
        freq = "—"
        if hasattr(self, "temp_input"):
            target = f"{self.temp_input.value():.1f} ℃"
        if hasattr(self, "sig_freq_input"):
            freq = f"{self.sig_freq_input.value():.3f} kHz"
        record_condition, _ = self._recorded_condition_text()
        count = self._record_count()
        self.analysis_panel.set_context({
            "source_text": source_short if source != "none" else "尚无数据",
            "source_short": source_short,
            "target_temp": target,
            "actual_temp": actual,
            "frequency": freq,
            "setting_freq": freq,
            "record_condition": record_condition,
            "record_count": f"{count} / 6",
        })
        if hasattr(self.analysis_panel, "set_diagnosis"):
            from .ai_context import build_context
            context = build_context(self)
            issue = context["group_issue"]
            self.analysis_panel.set_diagnosis(context["diagnosis"])
            chain = context["formula_chain"]
            busy = self.is_measuring or bool(self._playback) or self._positioning
            self.conditions_btn.setEnabled(not busy)
            self.record_group_btn.setEnabled(bool(count) and not issue and not busy)
            self.table_result.setStyleSheet(palette_text("color:@attention@") if issue else "")
            self.table_result.setWordWrap(bool(issue))
            if issue:
                self.table_result.setText(issue)
            elif count > 1 and not busy:
                results = trials.summarize(self._trials())
                if len(results) == 1:
                    self.table_result.setText(f"均值 {results[0]['v_exp']:.2f} m/s  ·  {results[0]['uncertainty']}")
                else:
                    self.table_result.setText(f"{len(results)} 组独立统计  ·  点选行查看同组均值")
            elif chain["row"] and chain["speed_mps"] is not None:
                basis = "估算" if chain["estimated_from_setting"] else ""
                self.table_result.setText(f"第 {chain['row']} 次 · 四点法{basis}   {chain['speed_mps']:.2f} m/s")
            else:
                self.table_result.setText("四个极小值算声速，极大值单独记录")
            self.record_group_btn.setToolTip(issue or "将逐次读数与原始波形保存为实验文件，分组均值追加至 experiment_data.xlsx")
        if hasattr(self, "readings_meta"):
            self._update_readings_caption()
        if hasattr(self, "chart_title_label"):
            row = self._waveform_row
            self.chart_title_label.setText(f"声压驻波 · 第 {row} 次" if row else "声压驻波波形")

    def set_simulation_mode(self, active: bool):
        """明确标记当前是否处于离线模拟数据状态，避免与真实硬件实测混淆。"""
        self._is_simulated_data = bool(active)
        # 已显示波形保留采集时来源，不把模拟历史改标为实测。
        self._refresh_source_ui()
        if not self.distance_data:
            self.ax.clear()
            self._style_waveform()
            self.canvas.draw_idle()

    def _create_realtime_panel(self) -> QGroupBox:
        """实时数据"""
        group = QGroupBox("实时数据")
        layout = QVBoxLayout(group)
        layout.setContentsMargins(8, 6, 8, 6)
        layout.setSpacing(4)

        _card_qss = palette_text("QFrame { background-color: @white@; border: 1px solid @border@; border-radius: 4px; }")
        _lbl_qss = palette_text("color: @carbon@; font-size: 10px; border: none; background: transparent;")
        _val_qss = palette_text("color: @carbon@; font-size: 14px; font-weight:bold; font-family:Source Han Sans CN; border: none; background: transparent;")

        # 基础数据卡片 - 2列网格布局
        grid_layout = QGridLayout()
        grid_layout.setSpacing(4)

        self.realtime_cards = {}
        cards_data = [("距离", "— cm", 0, 0), ("声压", "— dB", 0, 1),
                      ("数据点", "0", 1, 0), ("采样率", "10 Hz", 1, 1)]

        for title, value, row, col in cards_data:
            card = QFrame()
            card.setStyleSheet(_card_qss)
            card_layout = QVBoxLayout(card)
            card_layout.setContentsMargins(6, 4, 6, 4)
            card_layout.setSpacing(1)
            lbl = QLabel(title)
            lbl.setStyleSheet(_lbl_qss)
            val = QLabel(value)
            val.setStyleSheet(_val_qss)
            card_layout.addWidget(lbl)
            card_layout.addWidget(val)
            self.realtime_cards[title] = val
            grid_layout.addWidget(card, row, col)

        layout.addLayout(grid_layout)

        # 拟合结果卡片 - 2列网格布局
        fit_title = QLabel("拟合结果")
        fit_title.setStyleSheet(palette_text("color: @carbon@; font-size: 11px; font-weight:bold; margin-top: 2px;"))
        layout.addWidget(fit_title)

        fit_grid = QGridLayout()
        fit_grid.setSpacing(4)

        self.pred_max_frame = QFrame()
        self.pred_max_frame.setStyleSheet(_card_qss)
        pred_max_layout = QVBoxLayout(self.pred_max_frame)
        pred_max_layout.setContentsMargins(6, 4, 6, 4)
        pred_max_layout.setSpacing(1)
        pred_max_lbl = QLabel("最大值")
        pred_max_lbl.setStyleSheet(_lbl_qss)
        self.pred_max_val = QLabel("— dB")
        self.pred_max_val.setStyleSheet(_val_qss)
        pred_max_layout.addWidget(pred_max_lbl)
        pred_max_layout.addWidget(self.pred_max_val)

        self.pred_min_frame = QFrame()
        self.pred_min_frame.setStyleSheet(_card_qss)
        pred_min_layout = QVBoxLayout(self.pred_min_frame)
        pred_min_layout.setContentsMargins(6, 4, 6, 4)
        pred_min_layout.setSpacing(1)
        pred_min_lbl = QLabel("最小值")
        pred_min_lbl.setStyleSheet(_lbl_qss)
        self.pred_min_val = QLabel("— dB")
        self.pred_min_val.setStyleSheet(_val_qss)
        pred_min_layout.addWidget(pred_min_lbl)
        pred_min_layout.addWidget(self.pred_min_val)

        self.pred_period_frame = QFrame()
        self.pred_period_frame.setStyleSheet(_card_qss)
        pred_period_layout = QVBoxLayout(self.pred_period_frame)
        pred_period_layout.setContentsMargins(6, 4, 6, 4)
        pred_period_layout.setSpacing(1)
        pred_period_lbl = QLabel("周期")
        pred_period_lbl.setStyleSheet(_lbl_qss)
        self.pred_period_val = QLabel("— cm")
        self.pred_period_val.setStyleSheet(_val_qss)
        pred_period_layout.addWidget(pred_period_lbl)
        pred_period_layout.addWidget(self.pred_period_val)

        fit_grid.addWidget(self.pred_max_frame, 0, 0)
        fit_grid.addWidget(self.pred_min_frame, 0, 1)
        fit_grid.addWidget(self.pred_period_frame, 1, 0, 1, 2)

        layout.addLayout(fit_grid)

        layout.addStretch()
        return group

    def _make_label(self, text: str) -> QLabel:
        """创建紧凑标签"""
        lbl = QLabel(text)
        lbl.setFixedWidth(25)
        lbl.setStyleSheet(palette_text("color: @carbon@; font-size: 11px;"))
        return lbl

    def _create_control_bar(self) -> QWidget:
        """底部操作栏：左侧运动控制与急停，右侧主操作（开始测量）与次要数据操作。"""
        widget = QFrame()
        widget.setObjectName("controls")
        bar = QHBoxLayout(widget)
        bar.setContentsMargins(16, 8, 16, 8)
        bar.setSpacing(8)

        # 速度控件先创建，稍后按数据 / 运动 / 运行 / 急停分组放入底栏
        spd_lbl = QLabel("速度")
        spd_lbl.setStyleSheet(palette_text("color: @secondary@; font-size: 13px; font-weight:bold;"))
        self.speed_input = QSpinBox()
        self.speed_input.setRange(0, 255)
        self.speed_input.setValue(120)
        self.speed_input.setButtonSymbols(QAbstractSpinBox.NoButtons)
        self.speed_input.setFixedHeight(32)
        self.speed_input.setFixedWidth(64)
        self.speed_input.setAlignment(Qt.AlignCenter)

        self.dir_btn = QPushButton("前进")
        self.dir_btn.setObjectName("direction")
        self.dir_btn.clicked.connect(self._toggle_direction)

        self.reset_btn = QPushButton("复位")
        self.reset_btn.setObjectName("subtleBtn")
        self.reset_btn.clicked.connect(self._send_reset)

        self.estop_btn = QPushButton("急停")
        self.estop_btn.setObjectName("estop_btn")
        self.estop_btn.clicked.connect(self._send_estop)

        # 右侧：次要数据操作 + 主测量按钮
        self.import_data_btn = QPushButton("导入数据")
        self.import_data_btn.setObjectName("subtleBtn")
        self.import_data_btn.clicked.connect(self._import_or_finish_playback)

        self.clear_data_btn = QPushButton("清空")
        self.clear_data_btn.setObjectName("subtleBtn")
        self.clear_data_btn.setToolTip("清空当前波形与极值读数")
        self.clear_data_btn.clicked.connect(self._clear_data)

        self.stop_measure_btn = QPushButton("停止测量")
        self.stop_measure_btn.setObjectName("stop_measure_btn")
        self.stop_measure_btn.setEnabled(False)
        self.stop_measure_btn.clicked.connect(self._stop_measurement)

        self.start_measure_btn = QPushButton("开始测量")
        self.start_measure_btn.setObjectName("start_measure_btn")
        self.start_measure_btn.clicked.connect(self._start_measurement)

        self._control_buttons = (
            self.dir_btn, self.reset_btn, self.estop_btn,
            self.import_data_btn, self.clear_data_btn,
            self.stop_measure_btn, self.start_measure_btn,
        )
        for button in self._control_buttons:
            button.setFixedHeight(38)

        for button in (self.dir_btn, self.reset_btn):
            button.setFixedSize(64, 32)
        for button in (self.start_measure_btn, self.stop_measure_btn, self.estop_btn):
            button.setFixedSize(112, 44)
        self.import_data_btn.setMinimumWidth(82)
        self.clear_data_btn.setMinimumWidth(60)

        self.import_data_btn.hide()
        self.clear_data_btn.hide()
        bar.addWidget(spd_lbl)
        bar.addWidget(self.speed_input)
        bar.addWidget(self.dir_btn)
        bar.addWidget(self.reset_btn)
        bar.addStretch()
        bar.addWidget(self.stop_measure_btn, 0, Qt.AlignVCenter)
        bar.addWidget(self.start_measure_btn, 0, Qt.AlignVCenter)
        bar.addWidget(self.estop_btn, 0, Qt.AlignVCenter)

        self._control_grid = bar
        self.settings_btn.toggled.connect(self._toggle_rail)
        self._settle_rail()

        # 极小值点（自动从每次测量数据中提取）
        self._min_points_list = []

        # 隐藏日志控件（_log 方法仍需要）
        self.log_text = QTextEdit()
        self.log_text.setReadOnly(True)
        self.log_text.document().setMaximumBlockCount(500)

        # 隐藏消息控件（保留以承载系统/操作日志）
        self.chat_display = QTextEdit()
        self.chat_display.setReadOnly(True)
        self.chat_display.document().setMaximumBlockCount(500)

        return widget

    def _width_mode(self) -> str:
        width = self.width()
        if width >= 1240:
            return "full"
        if width >= 1080:
            return "compact"
        if width >= 920:
            return "summary"
        if width >= 760:
            return "narrow"
        return "min"

    def _left_rail_width(self) -> int:
        return 224 if self.width() < 920 else 248

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if not hasattr(self, '_control_grid'):
            return
        old_width = event.oldSize().width()
        if old_width < 0 or (old_width < 1080) != (self.width() < 1080):
            with QSignalBlocker(self.settings_btn):
                self.settings_btn.setChecked(self.width() >= 1080)
            self.settings_btn._describe(self.settings_btn.isChecked())
        self._settle_rail()

    def _toggle_rail(self, opened):
        if not self.isVisible() or not self.ai_btn.motion:
            self._settle_rail()
            return
        self.canvas.begin_slide()
        # 展开前先让窄屏内容换行，收起后再恢复宽屏排版。
        if opened:
            self._layout_controls()
        self._rail.set_open(opened, True)

    def _settle_rail(self):
        self._left_scroll.setFixedWidth(self._left_rail_width())
        pad = 8 if self.width() < 920 else 16
        self._left_scroll.widget().layout().setContentsMargins(pad, 12, pad, 12)
        self._rail.set_open(self.settings_btn.isChecked(), False)
        self._layout_controls()
        self.canvas.end_slide()

    def _layout_controls(self):
        rail = self.settings_btn.isChecked()
        self.device_strip.setVisible(not rail)
        self._sync_device_strip()
        available = self.width() - (self._left_rail_width() if rail else 0)
        compact = self.height() < 760 or available < 960
        stacked = available < 848
        self._point_summary.setDirection(QHBoxLayout.TopToBottom if available < 1024 else QHBoxLayout.LeftToRight)
        self._point_summary.setSpacing(0 if available < 1024 else 16)
        # 读数表横跨波形与结果两栏。窄到无法并排时，只将分析区移至表格之后。
        target = self._body if stacked else self._chart_row
        if target.indexOf(self.analysis_panel) < 0:
            previous = self._chart_row if stacked else self._body
            previous.removeWidget(self.analysis_panel)
            target.addWidget(self.analysis_panel)
        self._reading_header.setDirection(QHBoxLayout.TopToBottom if available < 800 else QHBoxLayout.LeftToRight)
        self.analysis_panel.set_compact(compact)
        self.analysis_panel.setFixedWidth(272 if compact else 304)
        if stacked:
            self.analysis_panel.setMaximumWidth(16777215)
        margin = 8 if compact else 12
        self._workspace_layout.setContentsMargins(margin, 4 if compact else 8, margin, 4 if compact else margin)
        self._workspace_layout.setSpacing(4 if compact else 8)
        # 短而宽的工作区收紧上下留白，让保存行与图、表同时可见。
        short = compact and available >= 1024
        inset = 4 if short else 8
        self._chart_card.layout().setContentsMargins(12, inset, 12, inset)
        self._inline_readings.layout().setContentsMargins(12, inset, 12, inset)
        # A compact two-line diagnosis must not increase the shared chart row.
        self._chart_card.setMinimumHeight(216 if short or compact else 256)
        row_height = 24 if compact else 32
        for table in self.reading_tables:
            table.verticalHeader().setFixedWidth(48 if compact else 64)
            table.verticalHeader().setDefaultSectionSize(row_height)
            table.setFixedHeight(8 * row_height)
            if table.property("compact") != compact:
                table.setProperty("compact", compact)
                table.style().unpolish(table)
                table.style().polish(table)

    def _open_ai_assistant(self):
        """打开/前置 AI 实验助手。懒加载，避免启动时初始化网络与 RAG。"""
        try:
            if self._ai_dialog is None:
                from .ai_assistant import AIAssistantDialog
                self._ai_dialog = AIAssistantDialog(self)
            self._ai_dialog.refresh_context()
            self._ai_dialog.show()
            self._ai_dialog.raise_()
            self._ai_dialog.activateWindow()
        except Exception as e:
            QMessageBox.critical(
                self, "AI 实验助手",
                f"AI 助手启动失败：{e}\n\n请检查 core/ai_assistant.py 与依赖。",
            )

    def ai_set_speed(self, speed: int):
        if self._positioning:
            raise RuntimeError("定位期间不能更改速度或方向。")
        self.speed_input.setValue(max(0, min(255, int(speed))))
        self.chat_display.append(f"[AI] 速度设为 {self.speed_input.value()}")

    def ai_set_direction(self, direction: int):
        if self._positioning:
            raise RuntimeError("定位期间不能更改速度或方向。")
        direction = 1 if int(direction) else 0
        if direction == 1 and self._display_mm() >= 500.0:
            raise RuntimeError("已到达 500 mm 边界，禁止继续前进。")
        self._dir_value = direction
        self._update_dir_btn()
        if self.is_measuring and self.serial_protocol.is_connected:
            self._send_control(direction)
        self.chat_display.append(
            f"[AI] 方向设为{'前进' if direction else '后退'}"
        )

    def ai_set_temperature(self, value: float):
        self.temp_input.setValue(value)
        self._show_status("目标温度已填入，点击温度控制中的「下发」确认")

    def ai_set_frequency(self, value: float):
        self.sig_freq_input.setValue(value)
        self._show_status("频率已填入，点击信号调节中的「下发」确认")

    def ai_start_measurement(self):
        if not self.serial_protocol.is_connected:
            raise RuntimeError("串口未连接，无法开始测量。请先在左侧连接下位机。")
        if self.is_measuring:
            raise RuntimeError("测量已在进行中。")
        self._start_measurement()
        if not self.is_measuring:
            raise RuntimeError(self.reading_status.text())

    def ai_stop_measurement(self):
        if self.is_measuring:
            self._stop_measurement()
        else:
            self._send_estop()
            self.chat_display.append("[AI] 当前未在测量，已发送急停帧。")

    def ai_estop(self):
        self._send_estop()

    def _create_device_panel(self, device, status):
        conn_widget = QWidget()
        cgrid = QGridLayout(conn_widget)
        cgrid.setContentsMargins(0, 0, 0, 2)
        cgrid.setHorizontalSpacing(8)
        cgrid.setColumnStretch(0, 1)

        combo = QComboBox()
        combo.setMinimumWidth(110)
        combo.setFixedHeight(36)
        button = QPushButton("连接")
        button.setFixedWidth(60)
        button.setFixedHeight(36)
        button.setObjectName("connect_btn")
        button.clicked.connect(lambda: self._toggle_device(device))
        combo.setAccessibleName({"cart": "小车串口", "temp": "温控串口", "sig": "信号源串口"}[device])
        combo.currentIndexChanged.connect(lambda index: button.setEnabled(index > 0))
        if device == "cart":
            combo.currentIndexChanged.connect(lambda _index: self._refresh_source_ui())
        self._device_rows[device] = combo, button, status
        cgrid.addWidget(combo, 0, 0)
        cgrid.addWidget(button, 0, 1)
        if device == "cart":
            return conn_widget

        param_widget = QWidget()
        pgrid = QGridLayout(param_widget)
        pgrid.setContentsMargins(0, 0, 0, 0)
        pgrid.setHorizontalSpacing(8)
        pgrid.setVerticalSpacing(6)
        pgrid.setColumnMinimumWidth(0, 56)
        pgrid.setColumnStretch(1, 1)

        field = QDoubleSpinBox()
        field.setAlignment(Qt.AlignCenter)
        field.setButtonSymbols(QAbstractSpinBox.NoButtons)
        field.setMinimumWidth(64)
        apply_btn = QPushButton("下发")
        apply_btn.setObjectName("subtleBtn")
        apply_btn.setFixedWidth(60)
        apply_btn.setFixedHeight(36)
        field.setFixedHeight(36)
        apply_btn.setEnabled(False)
        apply_btn.clicked.connect(lambda: self._apply_device(device))
        pgrid.addWidget(field, 0, 1)
        pgrid.addWidget(apply_btn, 0, 2)

        if device == "temp":
            self.temp_input, self.temp_apply_btn = field, apply_btn
            field.setDecimals(1)
            field.setRange(0, 100)
            field.setValue(30)
            pgrid.addWidget(QLabel("目标 ℃"), 0, 0)
            self.temp_current_input = QLineEdit("—")
            self.temp_current_input.setReadOnly(True)
            self.temp_current_input.setAlignment(Qt.AlignCenter)
            pgrid.addWidget(QLabel("实测 ℃"), 1, 0)
            pgrid.addWidget(self.temp_current_input, 1, 1, 1, 2)
            return conn_widget, param_widget

        self.sig_freq_input, self.sig_apply_btn = field, apply_btn
        field.setDecimals(3)
        field.setRange(0.001, 100000.0)
        field.setValue(1.6)
        field.setSingleStep(0.1)
        pgrid.addWidget(QLabel("频率 kHz"), 0, 0)

        # 幅值手动记录归入“位置与校准”次要折叠组
        amp_widget = QWidget()
        agrid = QGridLayout(amp_widget)
        agrid.setContentsMargins(0, 0, 0, 0)
        agrid.setHorizontalSpacing(6)
        agrid.setColumnMinimumWidth(0, 56)
        agrid.setColumnStretch(1, 1)
        self.sig_amp_input = QDoubleSpinBox()
        self.sig_amp_input.setRange(0.01, 20.0)
        self.sig_amp_input.setValue(20.0)
        self.sig_amp_input.setAlignment(Qt.AlignCenter)
        self.sig_amp_input.setButtonSymbols(QAbstractSpinBox.NoButtons)
        self.sig_amp_input.setToolTip("在信号源上手动调节幅值，此处仅记录数值")
        hint = QLabel("记录")
        hint.setObjectName("mutedHint")
        hint.setFixedWidth(56)
        hint.setAlignment(Qt.AlignCenter)
        agrid.addWidget(QLabel("幅值 Vpp"), 0, 0)
        agrid.addWidget(self.sig_amp_input, 0, 1)
        agrid.addWidget(hint, 0, 2)
        return conn_widget, param_widget, amp_widget

    def _init_serial(self):
        self._refresh_ports()
        self._port_refresh_timer.start()
        QTimer.singleShot(0, self._auto_refresh_ports)

    def _device_status(self, device, text, color=palette_text("@border@"), detail=""):
        status = self._device_rows[device][2]
        status.setText(text)
        ink = {
            palette_text("@device_connected@"): (palette_text("@carbon@"), palette_text("@hover@"), palette_text("@border@")),
            palette_text("@device_pending@"): (palette_text("@plot_max@"), palette_text("@light_gray@"), palette_text("@border@")),
            palette_text("@device_fault@"): (palette_text("@attention@"), palette_text("@attention_bg@"), palette_text("@attention_edge@")),
        }.get(color, (palette_text("@secondary@"), palette_text("@light_gray@"), palette_text("@border@")))
        status.setStyleSheet(
            f"color: {ink[0]}; font-size: 12px; font-weight:bold;"
            f" background-color: {ink[1]}; border: none;"
            " border-radius: 8px; padding: 4px 8px;"
        )
        status.setToolTip(detail)
        self._sync_device_strip()
        self._refresh_live_status()

    def _sync_device_strip(self):
        if not hasattr(self, "_strip_labels"):
            return
        names = {"cart": "小车", "temp": "温控", "sig": "信号源"}
        for key, chip in self._strip_labels.items():
            raw = self._device_rows[key][2].text().replace("● ", "")
            chip.setText(f"{names[key]} {raw}")
            chip.setToolTip(self._device_rows[key][2].toolTip())
        if hasattr(self, "ready_title"):
            self._refresh_ready_panel()
        self._sync_start_button_look()

    def _refresh_ports(self):
        reserved = {key: link.port for key, link in self._links.items()}
        if self.serial_protocol.is_connected:
            reserved["cart"] = self.port_combo.currentText()
        for key, (combo, button, _) in self._device_rows.items():
            if key in reserved:
                combo.setEnabled(False)
                button.setText("断开")
                continue
            available = [p for p in self._ports if p not in reserved.values()]
            items = ["选择串口" if available else "暂无可用串口", *available]
            previous = combo.currentText()
            preferred = previous if previous in available else self._last_ports.get(key, "")
            if items != [combo.itemText(i) for i in range(combo.count())] or (
                    preferred in available and combo.currentText() != preferred):
                with QSignalBlocker(combo):
                    combo.clear()
                    combo.addItems(items)
                    if preferred in available:
                        combo.setCurrentText(preferred)
            combo.setEnabled(bool(available))
            reconnect = key in self._need_reconnect and combo.currentText() in available
            button.setText("重连" if reconnect else "连接")
            button.setEnabled(combo.currentIndex() > 0)
            if reconnect:
                button.setToolTip(f"上次使用 {combo.currentText()}，点击后重新连接")
            else:
                button.setToolTip("")

    def _auto_refresh_ports(self):
        if self._closing:
            return
        try:
            self._ports = SerialProtocol.list_ports()
        except OSError as error:
            self._log(f"串口扫描失败：{error}")
            return
        if self.serial_protocol.is_connected and self.port_combo.currentText() not in self._ports:
            self._need_reconnect.add("cart")
            self._disconnect_cart("已掉线")
        for link in list(self._links.values()):
            if link.port not in self._ports:
                self._need_reconnect.add(link.device)
                link.error = "串口已移除"
                link.stop()
        self._refresh_ports()

    def _toggle_device(self, device):
        combo, button, _ = self._device_rows[device]
        if device == "cart" and self.serial_protocol.is_connected:
            self._disconnect_cart("未连接")
            return
        if device in self._links:
            button.setEnabled(False)
            self._links[device].stop()
            apply_btn = self.temp_apply_btn if device == "temp" else self.sig_apply_btn
            apply_btn.setEnabled(False)
            return
        port = combo.currentText()
        self._last_ports[device] = port
        if device == "cart":
            if self.serial_protocol.connect(port, 115200):
                self._need_reconnect.discard("cart")
                self._device_status("cart", "等待数据", palette_text("@device_pending@"), "串口已打开，收到有效的小车数据后确认连接")
            else:
                self._need_reconnect.add("cart")
                self._device_status("cart", "连接失败", palette_text("@device_fault@"))
                self._show_status(f"{port} 连接失败，可点「重连」再试")
            self._refresh_source_ui()
        else:
            link = DeviceLink(device, port, self)
            self._links[device] = link
            link.received.connect(self._device_received)
            link.finished.connect(self._device_finished)
            self._device_status(device, "检测中", palette_text("@device_pending@"))
            link.start()
        self._refresh_ports()

    def _disconnect_cart(self, state):
        self.serial_protocol.disconnect(stop_motion=self.is_measuring or self._positioning)
        self._cart_confirmed = False
        if self.is_measuring:
            self._finish_measurement()
        if self._positioning:
            self._finish_positioning()
        if state == "已掉线":
            self._need_reconnect.add("cart")
            last = self._last_ports.get("cart") or self.port_combo.currentText()
            self._show_status(f"{last} 已掉线，端口恢复后可点「重连」")
        elif state == "未连接":
            self._need_reconnect.discard("cart")
        self._device_status("cart", state, palette_text("@device_fault@") if state == "已掉线" else palette_text("@border@"))
        self._refresh_ports()
        self._refresh_source_ui()

    def _apply_device(self, device):
        if device == "temp":
            value = self.temp_input.value()
            if not value.is_integer():
                self._show_status("当前温控表分辨率为 1 ℃，请填写整数温度")
                return
            button = self.temp_apply_btn
        else:
            value = self.sig_freq_input.value()
            if value * 1000 > 65535.5:
                self._show_status("信号源下发频率不能超过 65.535 kHz")
                return
            button = self.sig_apply_btn
        button.setEnabled(False)
        self._links[device].pending.put(value)

    def _device_received(self, reading, applied):
        link = self.sender()
        if self._closing or link.isInterruptionRequested():
            return
        device = link.device
        button = self.temp_apply_btn if device == "temp" else self.sig_apply_btn
        if device == "temp":
            self.temp_current_input.setText(str(reading))
        if applied is not None:
            unit = "℃" if device == "temp" else "kHz"
            self._show_status(f"{link.port} 已确认设定值 {applied:g} {unit}")
        if not link.is_connected or applied is not None:
            link.is_connected = True
            self._need_reconnect.discard(device)
            self._device_status(device, "已连接", palette_text("@device_connected@"))
            button.setEnabled(True)

    def _device_finished(self):
        link = self.sender()
        device = link.device
        del self._links[device]
        link.deleteLater()
        if self._closing:
            return
        if device == "temp":
            self.temp_current_input.setText("—")
            self.temp_apply_btn.setEnabled(False)
        else:
            self.sig_apply_btn.setEnabled(False)
        if link.error:
            state = "已掉线" if link.is_connected else "连接失败"
            self._need_reconnect.add(device)
            self._last_ports[device] = link.port
            self._device_status(device, state, palette_text("@device_fault@"), link.error)
            self._show_status(f"{link.port} {state}，{link.error}。可点「重连」再试")
        else:
            self._need_reconnect.discard(device)
            self._device_status(device, "未连接", palette_text("@border@"))
        self._refresh_ports()

    def _clear_buffer(self):
        """清空缓冲区"""
        self.serial_protocol.clear_buffer()
        self._log("缓冲区已清空")

    def _send_control(self, direction: int):
        """发送控制命令（使用界面速度值）"""
        speed = self.speed_input.value()
        self._send_control_raw(direction, speed)

    def _display_mm(self):
        """当前显示位置(mm) = 里程计(cm)×10 + 初始读数（使用缓存值避免每次解析UI）"""
        return getattr(self, '_last_distance_cm', 0.0) * 10.0 + self._cached_init_reading

    def _sync_position(self, cm: float):
        """将里程计变量同步为同一值（到达/归零时调用）。"""
        self._odometer_cm = cm
        self._odometer_base = cm
        self._last_distance_cm = cm

    def _refresh_cached_config(self):
        """刷新缓存的修正值和初始读数（配置变更时调用）"""
        try:
            self._cached_correction = float(self.corr_input.text())
        except (ValueError, AttributeError):
            self._cached_correction = 0.00857
        try:
            self._cached_init_reading = float(self.init_read_input.text())
        except (ValueError, AttributeError):
            self._cached_init_reading = 60.0

    def _send_control_raw(self, direction: int, speed: int):
        """发送控制命令（指定速度值）"""
        try:
            if not self.serial_protocol.is_connected:
                self.chat_display.append("[TX] 控制失败 | 串口未连接")
                return

            # 限位保护：500mm边界禁止前进
            if direction == 1 and self._display_mm() >= 500.0:
                self.chat_display.append("[TX] 已到达500mm边界，禁止前进")
                return

            frame = self.serial_protocol.build_tx_frame(dir=direction, speed=speed, estop=0, reset=0)
            success = self.serial_protocol.send_control(direction, speed)
            status = "成功" if success else "失败"
            self.chat_display.append(f"[TX] 控制命令 {status} | 方向={'前进' if direction else '后退'}, 速度={speed}")
        except Exception as e:
            self.chat_display.append(f"[TX] 控制异常: {str(e)}")

    def _toggle_direction(self):
        """点击切换方向（500mm边界禁止前进）"""
        if self._positioning:
            return
        try:
            if self._dir_value == 0 and self._display_mm() >= 500.0:
                self.chat_display.append("[限位] 已到达500mm边界，禁止前进")
                return
        except Exception as e:
            self.chat_display.append(f"[限位] 检查异常: {e}")
        self._dir_value = 1 - self._dir_value  # 0↔1 翻转
        self._update_dir_btn()
        # 测量中切换方向时发送新控制帧
        if self.is_measuring and self.serial_protocol.is_connected:
            self._send_control(self._dir_value)

    def _update_dir_btn(self):
        """更新方向按钮文字和样式"""
        self.dir_btn.setText("前进" if self._dir_value == 1 else "后退")

    def _send_estop(self):
        """急停：立即停止本地演示回放；若串口已连接再发送急停帧"""
        playing = self._playback is not None
        self._stop_import_playback()
        # 优先发送急停，之后才计算波形。
        if self.serial_protocol.is_connected:
            success = self.serial_protocol.send_estop()
            self.chat_display.append(f"[TX] 急停命令 {'已提交' if success else '失败'}")
        if self.is_measuring:
            self._finish_measurement()
        elif self._positioning:
            self._finish_positioning("已急停，移动到目标取消")
        elif playing:
            self._refresh_after_import(len(self.distance_data))

    def _send_reset(self):
        """发送复位命令（采用控制面板实时速度）"""
        try:
            if not self.serial_protocol.is_connected:
                self._show_status("复位失败，请先连接串口")
                return

            speed = self.speed_input.value()
            frame = self.serial_protocol.build_tx_frame(dir=0, speed=speed, estop=0, reset=1)
            success = self.serial_protocol.send_reset(speed=speed)
            status = "成功" if success else "失败"
            self._log(f"[TX] 复位命令 {status} | 速度={speed} | {frame.hex(' ').upper()}")
        except Exception as e:
            self._log(f"[TX] 复位异常: {str(e)}")

    # ═══ 移动到目标位置 ═══

    def _position_lock_widgets(self):
        """移动到目标期间禁用的控件，避免中途改方向/速度/目标。"""
        return (self.start_measure_btn, self.move_to_btn, self.dir_btn,
                self.reset_btn, self.speed_input, self.target_pos_input,
                self.restore_btn, self.init_read_input, self.import_data_btn, self.clear_data_btn)

    def _move_to_target(self):
        """按当前速度移动到目标位置（mm，与图中“距离(mm)”坐标一致，含起点）。"""
        if self.is_measuring:
            self._show_status("测量中不能移动到目标位置，请先停止测量")
            return
        if self._positioning:
            return
        if not self.serial_protocol.is_connected:
            self._show_status("请先在左侧连接小车，再移动到目标位置")
            return

        if self._playback is not None:
            self._show_status("请先结束数据回放")
            return
        if self.speed_input.value() == 0:
            self._show_status("移动速度必须大于 0")
            return
        target = float(self.target_pos_input.value())
        init_reading = self._cached_init_reading
        if not (0 <= init_reading <= target <= 500.0):
            self._show_status(f"目标位置需在 {init_reading:.1f} ~ 500.0 mm 之间")
            return

        current = self._display_mm()
        gap = target - current
        if abs(gap) < 0.5:
            self._show_status(f"当前位置 {current:.1f} mm，已在目标位置附近")
            return

        direction = 1 if gap > 0 else 0
        speed = self.speed_input.value()
        # 0x04 指令：下位机按相对位移用位置模式走，驱动器到位自动停
        frame = self.serial_protocol.build_move_frame(gap / 10.0, speed)
        if not self.serial_protocol.send_frame(frame):
            self._show_status("移动命令发送失败")
            return

        self._dir_value = direction
        self._update_dir_btn()
        self._positioning = True
        self._sync_reading_context()
        self._position_target_mm = target
        self._position_dir = direction
        self._distance_base_pending = True   # 下位机位移从 0 重新计，先把基准对齐当前位置
        self._move_watchdog.start()
        for widget in self._position_lock_widgets():
            widget.setEnabled(False)
        self._log(f"[移动] 目标 {target:.1f} mm | 当前 {current:.1f} mm | "
                  f"{'前进' if direction else '后退'} | 速度 {speed} | {frame.hex(' ').upper()}")
        self.reading_status.setText(f"移动中：{current:.1f} / {target:.1f} mm")

    def _update_positioning(self):
        """移动中每收到一帧：刷新显示，到达目标就发急停。"""
        if not self._positioning or self._position_target_mm is None:
            return
        current = self._display_mm()
        target = self._position_target_mm
        self.reading_status.setText(f"移动中：{current:.1f} / {target:.1f} mm")
        reached = current >= target if self._position_dir == 1 else current <= target
        if current < self._cached_init_reading or current > 500:
            self.serial_protocol.send_estop()
            self._finish_positioning("位置超出范围，已请求急停，请核对初始读数")
            return
        if reached:
            self.serial_protocol.send_estop()
            self._finish_positioning(
                f"已到达 {current:.1f} mm（目标 {target:.1f} mm），起点已更新",
                arrived=True)

    def _finish_positioning(self, message=None, arrived=False):
        """结束“移动到目标”，恢复控件；到位时把起点更新为当前位置。"""
        self._positioning = False
        self._position_target_mm = None
        self._move_watchdog.stop()
        self._sync_reading_context()
        if arrived:
            self._update_init_reading_to_current()
        for widget in self._position_lock_widgets():
            widget.setEnabled(True)
        if message:
            self._show_status(message)

    def _update_init_reading_to_current(self):
        """把当前位置记为新的“起点”（初始读数）：里程计清零，显示位置不变。"""
        current = self._display_mm()
        self.init_read_input.setText(f"{current:.1f}")
        self._cached_init_reading = round(current, 1)
        self._sync_position(0.0)
        self._zero_dialog_shown = False

    def _on_move_watchdog(self):
        """移动期间收不到下位机数据：结束移动状态并急停。"""
        if not self._positioning:
            return
        self.serial_protocol.send_estop()
        current = self._display_mm()
        self._finish_positioning(
            f"已请求急停：1.5 秒未收到位置反馈，未更新起点（当前 {current:.1f} mm）")

    def _start_measurement(self):
        """开始测量 - 发送控制命令启动下位机"""
        if self.is_measuring:
            return
        if self._positioning:
            self._show_status("正在移动到目标位置，请先急停")
            return
        if not self.serial_protocol.is_connected:
            self._show_status("请先在左侧连接小车，再开始测量")
            return
        direction = self._dir_value
        # 限位保护：500mm边界禁止前进
        try:
            if direction == 1 and self._display_mm() >= 500.0:
                self._show_status("已到达 500 mm 边界，禁止前进")
                return
        except Exception as e:
            self._show_status(f"限位检查失败：{e}")
            return
        speed = self.speed_input.value()
        frame = self.serial_protocol.build_tx_frame(dir=direction, speed=speed, estop=0, reset=0)
        success = self.serial_protocol.send_control(direction, speed)
        if not success:
            self._show_status("开始测量失败，已保留原数据")
            return
        self._reset_waveform()
        self._playback_conditions = (self.temp_input.value(), self.sig_freq_input.value())
        self._set_data_source("simulated" if self._cart_is_simulated() else "measured")
        self.is_measuring = True
        self._refresh_source_ui()
        self._show_status("")
        self.connect_btn.setEnabled(False)
        self.port_combo.setEnabled(False)
        self.restore_btn.setEnabled(False)
        self.init_read_input.setEnabled(False)
        self.import_data_btn.setEnabled(False)
        self.clear_data_btn.setEnabled(False)
        # 刷新缓存配置（用户可能修改了修正值/初始读数）
        self._refresh_cached_config()

        self.start_measure_btn.setEnabled(False)
        self.stop_measure_btn.setEnabled(True)
        # 启动实时图表更新
        self._chart_update_timer.start(self._chart_update_interval)
        status = "成功" if success else "失败"
        self._log(f"[TX] 开始测量 {status} | 方向={'前进' if direction else '后退'}, 速度={speed} | {frame.hex(' ').upper()}")
        try:
            from core.app_log import log_event
            log_event(f"开始测量 direction={direction} speed={speed}")
        except Exception:
            pass

    def _stop_measurement(self):
        """停止测量 - 发送急停帧给下位机"""
        frame = self.serial_protocol.build_tx_frame(dir=0, speed=0, estop=1, reset=0)
        if not self.is_measuring:
            return
        if self.serial_protocol.is_connected:
            self.serial_protocol.send_frame(frame)
        self._finish_measurement()

    def _finish_measurement(self):
        self.is_measuring = False
        self.start_measure_btn.setEnabled(True)
        self.stop_measure_btn.setEnabled(False)
        self.connect_btn.setEnabled(True)
        self.port_combo.setEnabled(not self.serial_protocol.is_connected)
        self.restore_btn.setEnabled(True)
        self.init_read_input.setEnabled(True)
        self.import_data_btn.setEnabled(True)
        self.clear_data_btn.setEnabled(True)
        self._chart_update_timer.stop()
        self._refresh_source_ui()
        self._auto_fill_extrema()
        self._run_scientific_analysis()
        self._draw_chart()

    def _on_serial_data(self, voice_db: float, time_s: float):
        """串口数据接收回调（线程安全）"""
        self.serial_data_received.emit(voice_db, time_s)

    def _on_serial_position(self, voice_db: float, time_s: float, distance_cm: float):
        """带距离的串口数据回调（0x02 帧，线程安全）"""
        self.serial_position_received.emit(voice_db, time_s, distance_cm)

    def _handle_serial_data(self, voice_db: float, time_s: float, distance_cm=None):
        """处理接收的串口数据（声压0.01dB精度，时间0.01s精度）。

        ``distance_cm`` 不为 ``None`` 时表示下位机在 0x02 帧里直接上报了
        带符号距离（单位 cm），此时不再用「时间 × 速度 × 修正系数」推算。
        """
        if not self.serial_protocol.is_connected:
            return
        if not self._cart_confirmed:
            self._cart_confirmed = True
            self._device_status("cart", "已连接", palette_text("@device_connected@"))
        if self._waiting_response:
            self._waiting_response = False
            self._response_timer.stop()
            self._log("[RX] 下位机响应正常")

        # 始终计算当前距离，供到达检测使用（使用缓存修正值，避免每次解析UI）
        # 0x02 帧：直接用下位机上报的带符号距离；0x01 帧：沿用 时间×速度 推算
        measured = distance_cm is not None
        # 定点移动必须有真实位移反馈。旧协议只用于正常测量。
        if self._positioning and not measured:
            return
        if measured:
            dist_cm = distance_cm
        else:
            speed = self.speed_input.value()
            dist_cm = time_s * speed * self._cached_correction

        # ── 里程计累积 ──
        if not hasattr(self, '_odometer_cm'):
            self._odometer_cm = 0.0
            self._odometer_base = 0.0
            self._last_distance_cm = 0.0
        active = self.is_measuring or self._positioning
        if active:
            if measured:
                if getattr(self, '_distance_base_pending', False):
                    # 新一轮测量：下位机的位移从 0 重新计，先把基准对齐到当前位置
                    self._odometer_base = self._odometer_cm
                    self._distance_base_pending = False
                # 下位机上报的位移已带符号，直接叠加到基准上，不再按方向翻转
                self._odometer_cm = self._odometer_base + dist_cm
            else:
                prev_odo = self._odometer_cm
                if dist_cm < prev_odo * 0.3 and prev_odo > 1.0 and not getattr(self, '_odo_reset_done', False):
                    self._odometer_base = prev_odo
                    self._odo_reset_done = True
                    self.chat_display.append(f"[里程计] 计数器归零，基值={self._odometer_base:.2f}cm")
                move_dir = self._dir_value
                if move_dir == 0:
                    self._odometer_cm = self._odometer_base - dist_cm
                else:
                    self._odometer_cm = self._odometer_base + dist_cm
            self._last_distance_cm = self._odometer_cm
        self._refresh_live_status()

        # 移动到目标：刷新显示，到达就停
        if self._positioning:
            self._move_watchdog.start()
            self._update_positioning()

        # ── 限位保护 ──
        init_reading = self._cached_init_reading
        try:
            display_mm = self._display_mm()
            moving = self.is_measuring
            # 前端边界：超过500mm急停
            if display_mm > 500.0 and moving:
                self._dir_value = 0
                self._update_dir_btn()
                self.chat_display.append(f"[限位] 距离 {display_mm:.1f}mm 超过 500mm，自动急停")
                self._stop_measurement()
                self._send_estop()
            # 后端边界：到达初始读数时弹出提示（仅一次，不回弹）
            if display_mm <= init_reading and moving and self._dir_value == 0 and not getattr(self, '_zero_dialog_shown', False):
                self._zero_dialog_shown = True
                self._stop_measurement()
                self._send_estop()
                reply = QMessageBox.question(
                    self, "零点限位",
                    f"已到达初始读数({init_reading:.1f}mm，当前{display_mm:.1f}mm)\n\n是否继续后退？",
                    QMessageBox.Yes | QMessageBox.No, QMessageBox.No
                )
                if reply == QMessageBox.Yes:
                    self.chat_display.append("[限位] 用户选择继续后退，零点限位已解除")
                else:
                    self.chat_display.append("[限位] 已到达初始读数，方向已切换为前进")
                    self._dir_value = 1
                    self._update_dir_btn()
        except Exception as e:
            self.chat_display.append(f"[限位] 异常: {e}")

        if self.is_measuring:
            # 保留平台两端的采样位置，便于定位平顶、平底的中心。
            # 存储累积位置（而非原始增量），消除里程计回绕/方向切换的不一致
            cumulative_cm = self._odometer_cm
            self.distance_data.append(cumulative_cm)
            self.voice_data.append(voice_db)
            self.time_data.append(time_s)

            # 更新实时数据卡片
            self.realtime_cards["距离"].setText(f"{cumulative_cm:.2f} cm")
            self.realtime_cards["声压"].setText(f"{voice_db:.2f} dB")
            self.realtime_cards["数据点"].setText(str(len(self.distance_data)))
        else:
            # 非测量状态：静默更新位置，不刷屏
            pass

    def _on_serial_error(self, error: str):
        """串口错误回调（线程安全）"""
        self.serial_error.emit(error)

    def _handle_serial_error(self, error: str):
        """处理串口错误 - 检测自发断开"""
        self._log(f"[错误] {error}")
        if self.serial_protocol.is_connected:
            self._need_reconnect.add("cart")
            self._disconnect_cart("已掉线")
        self._show_status(error)

    def _start_response_wait(self):
        """开始等待下位机响应"""
        self._waiting_response = True
        self._response_timer.start(1000)  # 1秒超时

    def _on_response_timeout(self):
        """下位机响应超时（不打印日志，下位机不回传确认）"""
        self._waiting_response = False

    def _log(self, message: str):
        """添加日志"""
        from datetime import datetime
        timestamp = datetime.now().strftime("%H:%M:%S")
        self.log_text.append(f"[{timestamp}] {message}")
        try:
            from core.app_log import log_event
            log_event(message)
        except Exception:
            pass

    # ═══ 配置持久化 ═══

    def _load_config(self):
        """从 config/app.json 加载保存的配置"""
        try:
            if os.path.exists(self._config_path):
                with open(self._config_path, 'r', encoding='utf-8') as f:
                    config = json.load(f)
                self._set_motion(config.get("motion", True))
                correction = config.get("correction", "0.00857")
                self.corr_input.setText(str(correction))
                self._log(f"[配置] 已加载修正值: {correction}")
        except Exception:
            pass  # 加载失败使用默认值

    def _save_config(self):
        """保存配置到 config/app.json"""
        try:
            config = {
                "motion": self.ai_btn.motion,
                "correction": self.corr_input.text()
            }
            os.makedirs(os.path.dirname(self._config_path), exist_ok=True)
            with open(self._config_path, 'w', encoding='utf-8') as f:
                json.dump(config, f, indent=2)
        except Exception:
            pass

    def _on_correction_changed(self):
        """修正值输入框编辑完成时保存"""
        self._save_config()
        self._refresh_cached_config()
        self._log(f"[配置] 修正值已更新: {self.corr_input.text()}")

    def _on_init_reading_changed(self):
        """初始读数输入框编辑完成时校验，强制保留一位小数（0.1mm 精度）"""
        try:
            val = float(self.init_read_input.text())
            if not np.isfinite(val):
                raise ValueError
        except ValueError:
            self._show_status("初始读数无效，已恢复默认值 60.0 mm")
            self.init_read_input.setText("60.0")
            self._init_read_error_count += 1
            self._refresh_cached_config()
            self._draw_chart()
            return
        # 强制保留一位小数（0.1mm 精度）
        self.init_read_input.setText(f"{val:.1f}")
        # 将当前位置设为初始位置（里程计归零，默认前进方向）
        self._sync_position(0.0)
        self._refresh_cached_config()
        self._zero_dialog_shown = False
        self._dir_value = 1
        self._update_dir_btn()
        self.chat_display.append(f"[配置] 初始读数已更新: {val:.1f}mm，当前位置已设为初始位置")
        # 已完成测量的波形和读数保留采集时的坐标。
        self._draw_chart()

    def _refresh_init_reading(self):
        """刷新按钮：恢复初始读数为出厂设置 60.0mm，并将当前位置设为初始位置"""
        self.init_read_input.setText("60.0")
        self._did_refresh = True
        self._show_status("已恢复初始读数 60.0 mm，历史读数保持不变")
        self._sync_position(0.0)
        self._refresh_cached_config()
        self._zero_dialog_shown = False
        self._dir_value = 1
        self._update_dir_btn()
        self.chat_display.append("[操作] 初始读数已恢复出厂设置 60.0mm，当前位置已设为初始位置")
        self._draw_chart()

    def _show_status(self, text):
        error = any(word in text for word in ("失败", "无效", "已满", "禁止", "请填写有效"))
        color = palette_text("@attention@") if error else palette_text("@secondary@")
        self.reading_status.setStyleSheet(f"color: {color}; font-size: 13px;")
        self.reading_status.setText(text)
        self.reading_status.setToolTip(text)
        self.chat_display.append(text)
        if hasattr(self, "alert_label"):
            self.alert_label.setToolTip(text)
            self.alert_label.setText(text)
            self.alert_label.setStyleSheet(
                palette_text("color: @attention@; background: @attention_bg@; padding: 4px 8px; border-radius: 4px;")
                if error else
                palette_text("color: @secondary@; background: transparent; padding: 4px 0;")
            )

    def _on_reading_changed(self, item):
        table, r = item.tableWidget(), item.row()
        if not 1 <= r <= 6:
            return
        text = item.text().strip()
        with QSignalBlocker(table):
            try:
                if text:
                    value = float(text)
                    if not np.isfinite(value):
                        raise ValueError
                    text = f"{value:.1f}"
            except ValueError:
                text = item.data(Qt.UserRole) or ""
                self._show_status("请填写有效的毫米读数，已恢复原值")
            item.setText(text)
            item.setData(Qt.UserRole, text)
            item.setForeground(QColor(palette_text("@carbon@") if text else palette_text("@border_dark@")))
            font = item.font()
            font.setBold(bool(text))
            item.setFont(font)
        if self._empty_reading_row(r):
            if self._waveform_row == r:
                self._waveform_row = None
            self._min_row_meta.pop(r, None)
            self._row_waves.pop(r, None)
            for t in self.reading_tables:
                t.verticalHeaderItem(r).setToolTip("")
        elif r not in self._min_row_meta:
            self._remember_conditions(r)
        self._select_mean(r)
        self._sync_reading_context()

    def _empty_reading_row(self, row):
        return not any(t.item(row, c).text() for t in self.reading_tables for c in range(4))

    @staticmethod
    def _readings(table, row):
        return [float(table.item(row, c).text()) if table.item(row, c).text() else None
                for c in range(4)]

    def _update_readings_caption(self):
        groups = trials.split_trials(self._trials())
        caption = f"记录 {self._record_count()} / 6"
        if len(groups) > 1:
            for members in groups.values():
                if any(r["row"] == self._mean_row for r in members):
                    numbers = "、".join(str(r["row"]) for r in members if not trials.check_row(r))
                    caption += f" · 第{numbers}次均值" if numbers else " · 待补齐"
                    break
        self.readings_meta.setText(caption)

    def _select_trial(self, row):
        if row not in self._min_row_meta or self.is_measuring or self._playback or self._positioning:
            return
        self._select_mean(row)
        if row in self._row_waves and self._waveform_row != row:
            if self.distance_data and self._waveform_row is None:
                self._show_status("当前波形未入表，导出后再清空或重测")
                return
            self._reset_waveform()
            self._display_trial_wave(row)
            self._refresh_source_ui()
            self._show_status("")

    def _select_mean(self, row):
        if row in self._min_row_meta:
            self._mean_row = row
        if self._mean_row not in self._min_row_meta:
            self._mean_row = next(reversed(self._min_row_meta), None)
        self._update_readings_caption()
        for table in self.reading_tables:
            header = table.verticalHeaderItem(7)
            header.setToolTip("仅统计与所选行同条件、同来源且完整的读数。单击任意数据行切换。")
            self._refresh_average(table)

    def _refresh_average(self, table):
        r = self._mean_row
        key = "pts" if table is self.min_table else "max_pts"
        rows = [row[key] for row in self._trials() if not trials.check_row(row)
                and self._row_conditions(row["row"]) == self._row_conditions(r)
                and self._row_source_label(row["row"]) == self._row_source_label(r)]
        if not rows:
            rows = [[None] * 4]
        with QSignalBlocker(table):
            for c, column in enumerate(zip(*rows)):
                vals = [v for v in column if v is not None]
                item = table.item(7, c)
                item.setText(f"{sum(vals)/len(vals):.1f}" if vals else "")
                item.setForeground(QColor(palette_text("@carbon@")))
                item.setBackground(QColor(palette_text("@light_gray@")))
                font = item.font()
                font.setBold(True)
                item.setFont(font)

    def closeEvent(self, event):
        """窗口关闭事件"""
        self._closing = True
        # Qt 会在下一轮事件中销毁窗口，先停止仍可能回调子控件的动画。
        self.tools_popup.dismiss(immediate=True)
        for slide in self.findChildren(Slide):
            slide.animation.stop()
        self.ai_btn.glow.stop()
        self.chart_title_label.pulse.stop()
        self.readings_heading.pulse.stop()
        if self._demo_dialog is not None:
            self._demo_dialog.close()
        if self._ai_dialog is not None:
            self._ai_dialog.close()
            self._ai_dialog.deleteLater()
        self._port_refresh_timer.stop()
        if self.serial_protocol.is_connected:
            self.serial_protocol.disconnect(stop_motion=self.is_measuring or self._positioning)
        self._move_watchdog.stop()
        self._positioning = False
        self.is_measuring = False

        # 停止响应检测定时器
        if self._response_timer.isActive():
            self._response_timer.stop()

        # 停止实时图表更新定时器
        if self._chart_update_timer.isActive():
            self._chart_update_timer.stop()

        # 停止导入回放定时器
        self._stop_import_playback()

        for link in self._links.values():
            link.stop()
        for link in self._links.values():
            link.wait()

        event.accept()


    # ═══ 数据管理方法 ═══

    def _report_data_source(self) -> str:
        if self.distance_data:
            if self._waveform_row in self._min_row_meta:
                return self._row_source_label(self._waveform_row)
            return self._group_source_text({"source": self._active_source()})
        if self._data_groups:
            return self._groups_source_summary(self._data_groups)
        if self._min_row_meta:
            return self._groups_source_summary([{"source": self._row_source_label(r)} for r in self._min_row_meta])
        source = self._active_source()
        return {
            "measured": "实测",
            "imported": "导入回放",
            "simulated": "离线模拟",
        }.get(source, "来源未知")

    def _report_recorded_condition(self) -> str:
        if self.distance_data:
            if self._data_source == "imported":
                return self._recorded_condition_text()[0]
            if self._waveform_row in self._min_row_meta:
                temp, freq = self._row_conditions(self._waveform_row)
                return f"{temp:g} ℃ · {freq:g} kHz"
            return "未记录"
        groups = list(self._data_groups or [])
        if groups:
            temps = sorted({round(float(g["temp"]), 3) for g in groups if g.get("temp") is not None})
            freqs = sorted({round(float(g["freq_khz"]), 3) for g in groups if g.get("freq_khz") is not None})
            temp_text = " / ".join(f"{t:g} ℃" for t in temps) if temps else "未记录"
            freq_text = " / ".join(f"{f:g} kHz" for f in freqs) if freqs else "未记录"
            return f"{temp_text} · {freq_text}"
        metas = getattr(self, "_min_row_meta", None) or {}
        temps = sorted({
            round(float(item["temp"]), 3)
            for item in metas.values()
            if isinstance(item, dict) and item.get("temp") is not None
        })
        freqs = sorted({
            round(float(item["freq_khz"]), 3)
            for item in metas.values()
            if isinstance(item, dict) and item.get("freq_khz") is not None
        })
        if not temps and not freqs:
            return "未记录"
        temp_text = " / ".join(f"{t:g} ℃" for t in temps) if temps else "未记录"
        freq_text = " / ".join(f"{f:g} kHz" for f in freqs) if freqs else "未记录"
        return f"{temp_text} · {freq_text}"

    def _open_report(self):
        """打开实验报告对话框"""
        freq_khz = self.sig_freq_input.value() if hasattr(self, 'sig_freq_input') else 1.5
        speed = self.speed_input.value() if hasattr(self, 'speed_input') else 128
        correction = float(self.corr_input.text()) if hasattr(self, 'corr_input') else 0.008
        init_reading = self._cached_init_reading if self._waveform_origin is None else self._waveform_origin
        temperature = self.temp_input.value() if hasattr(self, 'temp_input') else 30.0

        setting_temp, setting_freq = temperature, freq_khz
        if self.distance_data and self._playback_conditions:
            temperature, freq_khz = self._playback_conditions
        if self.distance_data and self._analysis_result:
            temperature = self._analysis_result["temperature_c"]
            freq_khz = self._analysis_result["frequency_hz"] / 1000.0

        # 懒加载标准数据库 & 查询当前温度/频率的标准插值点
        if self._standards_manager is None:
            try:
                from .standards_manager import get_standards_manager
                self._standards_manager = get_standards_manager()
            except Exception as e:
                print(f"[系统] 标准数据库加载失败: {e}", flush=True)
                self._standards_manager = None

        self._standard_point = None
        if self._standards_manager is not None:
            self._standard_point = self._standards_manager.query(temperature, freq_khz * 1000.0)



        # 只汇总与本次实验条件一致的重复测量，按位置分列供评分使用。
        rows = [self._readings(self.min_table, r) for r in range(1, 7)
                if self._row_conditions(r) == (temperature, freq_khz)
                and self._row_source_label(r) == self._report_data_source()
                and None not in self._readings(self.min_table, r)]
        columns = [[v for v in col if v is not None] for col in zip(*rows)]
        from experiment_report.ui import ExperimentReportDialog
        dlg = ExperimentReportDialog(
            self,
            distance_data=self.distance_data,
            voice_data=self.voice_data,
            fit_result=self.fit_result,
            freq_khz=freq_khz,
            speed=speed,
            correction=correction,
            # 评分跟踪数据
            init_read_error_count=self._init_read_error_count,
            did_refresh=self._did_refresh,
            temp_freq_records=self._temp_freq_records,
            min_reading_columns=columns,
            init_reading=init_reading,
            temperature=temperature,
            # 标准数据库
            standards_manager=getattr(self, '_standards_manager', None),
            standard_point=getattr(self, '_standard_point', None),
            experiment_conclusion=self._experiment_conclusion,
            data_source=self._report_data_source(),
            setting_temperature=setting_temp,
            setting_frequency=setting_freq,
            recorded_condition=self._report_recorded_condition(),
        )
        dlg.exec_()
        # 反向同步：报告里写的结论带回主窗口
        self._experiment_conclusion = dlg.conclusion_edit.toPlainText()
        dlg.deleteLater()

    def _export_csv(self):
        """原精度导出，前三列仍可由旧版读取。"""
        if not self.distance_data:
            self.chat_display.append("[系统] 没有数据可导出")
            return

        from PyQt5.QtWidgets import QFileDialog

        default_dir = str(USER_ROOT / "collect") if not getattr(sys, "frozen", False) else str(DATA_DIR)
        os.makedirs(default_dir, exist_ok=True)

        file_path, _ = QFileDialog.getSaveFileName(
            self, "导出 CSV", default_dir, "CSV 文件 (*.csv);;所有文件 (*)"
        )

        if file_path:
            try:
                import csv
                with open(file_path, 'w', newline='', encoding='utf-8-sig') as f:
                    writer = csv.writer(f)
                    writer.writerow(["距离(cm)", "声压(dB)", "时间(s)", "数据来源", "条件", "起点(mm)"])
                    for d, p, t in zip(self.distance_data, self.voice_data, self.time_data):
                        writer.writerow([d, p, t, self._report_data_source(), self._recorded_condition_text()[0],
                                         self._waveform_origin])
                self._show_status("已导出当前原始波形")
            except Exception as e:
                self._show_status(f"导出失败: {str(e)}")

    def _import_or_finish_playback(self):
        pb = self._playback
        if pb is None:
            self._import_csv()
            return
        self._stop_import_playback()
        self._append_import_points(pb['d'], pb['v'], pb['t'], pb['n'])
        self._refresh_after_import(pb['n'], played=True)

    def _import_csv(self):
        """导入 CSV（自动从文件名解析温度/频率）；导入后动态播放"""
        from PyQt5.QtWidgets import QFileDialog
        file_path, _ = QFileDialog.getOpenFileName(
            self, "导入 CSV", "", "CSV 文件 (*.csv);;所有文件 (*)"
        )
        if file_path:
            self._load_waveform_file(file_path)

    def _load_waveform_file(self, path):
        try:
            d, v, t = read_waveform(path)
        except (OSError, ValueError) as e:
            self._show_status(f"导入失败：{e}")
            return
        params = WaveformModelUI.parse_csv_filename(path)
        for key, control in (("freq_khz", self.sig_freq_input), ("temperature", self.temp_input)):
            value = params.get(key)
            if value is not None and (not control.minimum() <= value <= control.maximum()
                                      or round(value, control.decimals()) != value):
                self._show_status("导入失败：文件名中的频率或温度超出可用范围或精度，已保留原数据")
                return
        if params.get('freq_khz'):
            # 回看历史数据不向信号源下发参数。
            with QSignalBlocker(self.sig_freq_input):
                self.sig_freq_input.setValue(params['freq_khz'])
        if params.get('temperature') is not None:
            self.temp_input.setValue(params['temperature'])
        self._start_import_playback(d, v, t, file_conditions=(params.get("temperature"), params.get("freq_khz")))

    def _append_import_points(self, d, v, t, upto):
        """只追加本帧新增的原始采样。"""
        start = len(self.distance_data)
        self.distance_data.extend(d[start:upto])
        self.voice_data.extend(v[start:upto])
        self.time_data.extend(t[start:upto])

    def _start_import_playback(self, d, v, t, duration_ms=None, file_conditions=None):
        """导入后动态播放：在 duration_ms 内逐个点显示（临时功能）"""
        if self.is_measuring:
            return
        self._reset_waveform()
        self._file_conditions = file_conditions
        self._playback_conditions = (self.temp_input.value(), self.sig_freq_input.value())
        self._waveform_origin = self._cached_init_reading
        if len(d):
            self._chart_limits = self._plot_bounds(np.asarray(d) * 10 + self._waveform_origin, np.asarray(v))
        self._set_data_source("imported")
        n = len(d)
        duration_ms = IMPORT_PLAYBACK_MS if duration_ms is None else duration_ms
        if n == 0:
            return
        if not duration_ms or duration_ms <= 0:
            # 关闭动态播放：一次性全部显示
            self._append_import_points(d, v, t, n)
            self._refresh_after_import(n, played=False)
            return

        self._playback = {'d': d, 'v': v, 't': t, 'n': n}
        self.import_data_btn.setText("显示全部")
        self._show_status("")
        self.finish_replay_btn.show()
        self._refresh_source_ui()
        self._playback_start = time.monotonic()
        self._playback_duration = float(duration_ms)
        self._playback_timer = QTimer(self)
        self._playback_timer.setInterval(40)
        self._playback_timer.timeout.connect(self._playback_tick)
        self._playback_timer.start()
        self.chat_display.append(
            f"[回放] 开始动态播放 {n} 个点（约 {duration_ms / 1000.0:.0f} 秒）"
        )

    def _playback_tick(self):
        """按已用时间比例逐点显示；到齐后收尾"""
        pb = getattr(self, '_playback', None)
        if not pb:
            return
        n = pb['n']
        frac = (time.monotonic() - self._playback_start) / (self._playback_duration / 1000.0)
        target = min(n, max(1, int(n * frac)))
        if target == len(self.distance_data):
            return
        self._append_import_points(pb['d'], pb['v'], pb['t'], target)
        if self.distance_data:
            self.realtime_cards["距离"].setText(f"{self.distance_data[-1]:.2f} cm")
            self.realtime_cards["声压"].setText(f"{self.voice_data[-1]:.2f} dB")
            self.realtime_cards["数据点"].setText(str(len(self.distance_data)))
        if len(self.distance_data) >= n:
            self._stop_import_playback()
            self._refresh_after_import(n, played=True)
        else:
            self._refresh_source_ui()
            self._draw_chart()

    def _stop_import_playback(self):
        if self._playback_timer is not None:
            self.finish_replay_btn.hide()
            self.import_data_btn.setText("导入数据")
            self._playback_timer.stop()
            self._playback_timer.deleteLater()
            self._playback_timer = None
        self._playback = None

    def _refresh_after_import(self, n, played=False):
        if self.distance_data:
            self.realtime_cards["距离"].setText(f"{self.distance_data[-1]:.2f} cm")
            self.realtime_cards["声压"].setText(f"{self.voice_data[-1]:.2f} dB")
            self.realtime_cards["数据点"].setText(str(n))
        self._refresh_source_ui()
        self._auto_fill_extrema()
        self._run_scientific_analysis()
        self._draw_chart()
        if played:
            self.chat_display.append("[回放] 播放完成")

    def _auto_fill_extrema(self):
        """同一条波形的峰、谷始终写入同一次测量，不覆盖已有或手填的读数。"""
        self._extrema = detect_extrema(self.distance_data, self.voice_data)
        lows, highs = self._extrema
        if self._waveform_origin is None:
            self._waveform_origin = self._cached_init_reading
        self._min_points_list = [cm * 10 + self._waveform_origin for cm, _ in lows[:4]]
        if not lows and not highs:
            self._show_status("未检测到明显极值，已保留原读数")
            return
        row = next((r for r in range(1, 7) if self._empty_reading_row(r)), None)
        if row is None:
            self._show_status("读数表已满，请保存后清空再测量")
            return
        self._waveform_row = row
        self._remember_conditions(row)
        for table, points in zip(self.reading_tables, self._extrema):
            with QSignalBlocker(table):
                for c, (cm, _) in enumerate(points[:4]):
                    item = table.item(row, c)
                    text = f"{cm * 10 + self._waveform_origin:.1f}"
                    item.setText(text)
                    item.setData(Qt.UserRole, text)
                    item.setForeground(QColor(palette_text("@carbon@")))
                    font = item.font()
                    font.setBold(True)
                    item.setFont(font)
        self._row_waves[row] = dict(d=list(self.distance_data), p=list(self.voice_data),
                                    t=list(self.time_data), origin=self._waveform_origin)
        self._select_mean(row)
        self.readings_heading.signal(self.ai_btn.motion)
        self._show_status("")
        self._sync_reading_context()

    def _open_guide(self):
        from ui.guide import GuideDialog
        GuideDialog(self).exec_()

    def _open_offline_demo(self):
        """打开独立非模态演示。不改主工作台，不写磁盘，不调用设备。"""
        dialog = self._demo_dialog
        if dialog is not None:
            try:
                dialog.show()
                dialog.raise_()
                dialog.activateWindow()
                return
            except RuntimeError:
                self._demo_dialog = None
        dialog = OfflineDemoDialog(self)
        dialog.setAttribute(Qt.WA_DeleteOnClose, True)

        def _clear(*_args):
            if self._demo_dialog is dialog:
                self._demo_dialog = None

        dialog.destroyed.connect(_clear)
        self._demo_dialog = dialog
        dialog.show()
        dialog.raise_()

    def _open_matrix(self):
        from ui.matrix import MatrixDialog
        MatrixDialog(self).exec_()

    def _refresh_live_status(self):
        return

    def _run_scientific_analysis(self):
        self._analysis_result = None
        if not hasattr(self, "analysis_panel"):
            return
        if len(self.distance_data) < 8:
            self.analysis_panel.clear()
            self._sync_reading_context()
            return
        try:
            from analysis.pipeline import analyze_waveform, format_analysis_brief
            origin = self._cached_init_reading if self._waveform_origin is None else self._waveform_origin
            temp, freq = self._playback_conditions or (self.temp_input.value(), self.sig_freq_input.value())
            result = analyze_waveform(
                self.distance_data, self.voice_data,
                freq_hz=freq * 1000.0,
                temp_c=temp,
                origin_mm=origin,
            )
            self._analysis_result = result
            self.analysis_panel.show_result(result)
            self.analysis_panel.show()
            self._sync_reading_context()
            quality = result.get("quality") or {}
            brief = format_analysis_brief(result)
            self.chat_display.append("[分析] " + brief.replace("\n", " | "))
            if quality.get("score", 100) < 55:
                self._show_status("质量偏低：" + "；".join(quality.get("reasons") or []))
        except Exception as error:
            self.analysis_panel.clear()
            self.chat_display.append(f"[分析] 未能完成科研分析：{error}")

    def _export_analysis_summary(self):
        from PyQt5.QtWidgets import QFileDialog
        from ui.report_export import write_summary
        analysis = getattr(self, "_analysis_result", None)
        if not analysis and not self._data_groups:
            QMessageBox.information(
                self, "还没有结果",
                "先完成一次测量，或导入一份波形，再保存结果。",
            )
            return
        path, _ = QFileDialog.getSaveFileName(self, "保存实验结果", "实验结果.txt", "文本文件 (*.txt)")
        if not path:
            return
        groups = [dict(g, source=self._group_source_text(g)) for g in self._data_groups]
        write_summary(path, analysis, groups, {
            "source": self._report_data_source() if self.distance_data else "无当前波形",
            "conditions": self._recorded_condition_text()[0],
            "estimated": self._active_source() == "imported" and not self._min_row_meta.get(self._waveform_row, {}).get("edited") and (
                not self._file_conditions or None in self._file_conditions
            ),
        })
        self._show_status(f"已保存实验结果：{path}")

    def _logout(self):
        """退出登录，返回登录界面"""
        from core.user_manager import UserManager
        reply = QMessageBox.question(
            self, "退出登录",
            "确定要退出当前账户吗？\n\n退出后需要重新登录。",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No
        )
        if reply == QMessageBox.Yes:
            # 清除自动登录
            if not UserManager().clear_auto_login():
                QMessageBox.warning(self, "退出失败", "无法撤销自动登录，请检查配置目录权限后重试。")
                return
            self.logout_requested = True
            # 关闭窗口，run.py 会重新显示登录界面
            self.close()


    def _clear_data(self):
        """手动清空同时重置两表，换波形则保留此前各次读数。"""
        self._reset_waveform()
        self._min_row_meta.clear()
        self._row_waves.clear()
        self._mean_row = None
        self._last_snapshot = None
        self._series_groups = []
        for table in self.reading_tables:
            with QSignalBlocker(table):
                for r in range(1, 8):
                    table.verticalHeaderItem(r).setToolTip("")
                    for c in range(4):
                        item = table.item(r, c)
                        item.setText("")
                        item.setData(Qt.UserRole, None)
                        item.setForeground(QColor(palette_text("@border_dark@")))
                        if r == 7:
                            item.setBackground(QColor(palette_text("@light_gray@")))
        self._sync_reading_context()
        self._select_mean(None)
        self._show_status("已清空读数，保留已存实验")

    def _reset_waveform(self):
        self._stop_import_playback()
        self._odo_reset_done = False
        self._distance_base_pending = True   # 下次带距离的帧到达时重设里程计基准
        self._zero_dialog_shown = False
        self._extrema = ([], [])
        self._waveform_origin = None
        self._min_points_list = []
        self._analysis_result = None
        self._file_conditions = None
        self._waveform_row = None
        self._playback_conditions = None
        self._next_diagnosis = 0
        if hasattr(self, "analysis_panel"):
            self.analysis_panel.clear()
            self.analysis_panel.show()
        self._last_draw_count = 0
        self._chart_limits = None
        self._manual_view = False
        self._pan_active = False
        self.distance_data.clear()
        self.voice_data.clear()
        self.time_data.clear()
        self.fit_curve_data = None
        self.fit_result = None
        self.fit_curves.clear()
        self.pred_max_val.setText("— dB")
        self.pred_min_val.setText("— dB")
        self.pred_period_val.setText("— cm")
        self.realtime_cards["距离"].setText("— cm")
        self.realtime_cards["声压"].setText("— dB")
        self.realtime_cards["数据点"].setText("0")
        self.latest_point_label.clear()
        self.extrema_label.clear()
        # 先清空数组，再更新来源；此时不得重绘旧波形。
        self._data_source = "none"
        self._refresh_source_ui()
        self.ax.clear()
        self._style_waveform()
        self.canvas.draw_idle()

    def _remember_conditions(self, row):
        temp, freq = self.temp_input.value(), self.sig_freq_input.value()
        source = self._active_source()
        if row == self._waveform_row and self._playback_conditions:
            temp, freq = self._playback_conditions
        elif row != self._waveform_row:
            source = "none"
        self._min_row_meta[row] = {
            "temp": temp, "freq_khz": freq, "source": source,
            "file_conditions": self._file_conditions if source == "imported" else None,
        }
        self._track_conditions(temp, freq)
        for table in self.reading_tables:
            table.verticalHeaderItem(row).setToolTip(f"{temp:g} ℃  ·  {freq:g} kHz")

    def _track_conditions(self, temp, freq):
        current = (temp, freq)
        if not self._temp_freq_records or self._temp_freq_records[-1] != current:
            self._temp_freq_records.append(current)

    def _row_conditions(self, row):
        meta = self._min_row_meta.get(row)
        if meta:
            return meta['temp'], meta['freq_khz']
        return self.temp_input.value(), self.sig_freq_input.value()

    def _trials(self):
        return [dict(meta, row=r, pts=self._readings(self.min_table, r),
                     max_pts=self._readings(self.max_table, r), wave=self._row_waves.get(r))
                for r, meta in sorted(self._min_row_meta.items())]

    def _change_mode(self):
        self._sync_reading_context()
        self._show_status("仅同条件、同来源取均值" if self.mode_select.currentIndex() else "保持温度、频率与来源一致")

    def _show_trials(self):
        if self.is_measuring or self._playback or self._positioning:
            return
        from ui.trial_conditions import TrialConditions
        dialog = TrialConditions(self, self._trials(), self.mode_select.currentIndex() == 1)
        if dialog.exec_() == QDialog.Accepted:
            for row in dialog.rows:
                r = row["row"]
                self._min_row_meta[r].update({k: row[k] for k in ("temp", "freq_khz", "original", "edited")})
                for t in self.reading_tables:
                    t.verticalHeaderItem(r).setToolTip(f"{row['temp']:g} ℃  ·  {row['freq_khz']:g} kHz")
            self._select_mean(self._mean_row)
            if self._waveform_row:
                self._playback_conditions = self._row_conditions(self._waveform_row)
                self._run_scientific_analysis()
            self._sync_reading_context()
            self._show_status("已更新计算条件，未下发设备")
        dialog.deleteLater()

    def _group_issue(self):
        return trials.issue(self._trials(), self.mode_select.currentIndex() == 1)

    def _on_record_group_clicked(self):
        if self.is_measuring or self._playback or self._positioning:
            return
        rows = self._trials()
        issue = self._group_issue()
        if issue or not rows:
            self._show_status(issue or "请先填写四个极小值位置，极大值可留空")
            return
        snapshot = dict(format="sound-speed/1", mode=self.mode_select.currentIndex(), rows=rows)
        if snapshot == self._last_snapshot:
            self._show_status("本次实验已保存，未重复写入")
            return
        records = trials.summarize(rows)
        try:
            self._save_to_excel(records, snapshot)
        except Exception as e:
            self._show_status(f"实验保存失败：{e}")
            return
        self._remember_saved(records, snapshot)
        self._sync_reading_context()
        self._show_status(f"已保存 {len(rows)} 次 · {len(records)} 组")

    def _remember_saved(self, records, snapshot):
        self._data_groups[:] = [g for g in self._data_groups if not any(g is old for old in self._series_groups)]
        self._data_groups.extend(records)
        self._series_groups = records
        self._last_snapshot = snapshot

    def _save_to_excel(self, records, snapshot):
        """同一次提交只打开一次工作簿。保留旧格式列及历史记录。"""
        from datetime import datetime
        from pathlib import Path
        from openpyxl import Workbook, load_workbook
        folder = Path(DATA_DIR)
        folder.mkdir(parents=True, exist_ok=True)
        now = datetime.now()
        path = folder / now.strftime("实验_%Y%m%d_%H%M%S_%f.sound.json")
        excel = folder / "experiment_data.xlsx"
        staging = path.with_suffix(".xlsx")
        headers = [
            "记录时间", "温度(℃)", "频率(kHz)", "频率(Hz)",
            *[f"极小值点{i}(mm)" for i in range(1, 5)],
            "平均半波长(mm)", "波长(mm)", "实验声速(m/s)", "理论声速(m/s)", "相对误差(%)",
            *[f"极大值点{i}(mm)" for i in range(1, 5)], "数据来源", "次数", "均值标准不确定度", "实验文件",
        ]
        wb = load_workbook(excel) if excel.exists() else Workbook()
        try:
            ws = wb.active
            for col, title in enumerate(headers, 1):
                cell = ws.cell(1, col)
                if cell.value is None or str(cell.value).startswith("极值点"):
                    cell.value = title
            for g in records:
                ws.append([now.strftime("%Y-%m-%d %H:%M:%S"), g["temp"], g["freq_khz"], g["freq_hz"],
                           *g["pts"], g["half_wl"], g["wavelength"], g["v_exp"], g["v_theory"], g["error"],
                           *g["max_pts"], g["source"], g.get("n", 1), g.get("uncertainty"), path.name])
            wb.save(staging)
            payload = json.dumps(snapshot, ensure_ascii=False, allow_nan=False)
            with path.open("x", encoding="utf-8") as f:
                f.write(payload)
            try:
                staging.replace(excel)
            except OSError:
                path.unlink()
                raise
        finally:
            wb.close()
            staging.unlink(missing_ok=True)

    def _open_series(self):
        from PyQt5.QtWidgets import QFileDialog
        from pathlib import Path
        if self.is_measuring or self._playback or self._positioning:
            return
        name, _ = QFileDialog.getOpenFileName(self, "打开实验", str(DATA_DIR), "声速实验 (*.sound.json)")
        if not name:
            return
        try:
            snapshot = json.loads(Path(name).read_text(encoding="utf-8-sig"))
            rows = trials.restore(snapshot)
        except (OSError, ValueError, TypeError, KeyError, OverflowError) as error:
            self._show_status(f"打开失败，原数据保留：{error}")
            return
        if self._min_row_meta or self.distance_data or self._data_groups:
            if QMessageBox.question(self, "打开实验", "替换当前工作台和比较列表？请先保存需要保留的读数。",
                                    QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
                return
        self._clear_data()
        self._data_groups.clear()
        self._experiment_conclusion = ""
        self._temp_freq_records.clear()
        self.mode_select.setCurrentIndex(snapshot["mode"])
        for row in rows:
            r = row["row"]
            self._min_row_meta[r] = {k: v for k, v in row.items() if k not in ("pts", "max_pts", "wave", "row")}
            self._track_conditions(row["temp"], row["freq_khz"])
            for table, key in zip(self.reading_tables, ("pts", "max_pts")):
                with QSignalBlocker(table):
                    table.verticalHeaderItem(r).setToolTip(f"{row['temp']:g} ℃  ·  {row['freq_khz']:g} kHz")
                    for c, x in enumerate(row[key]):
                        if x is not None:
                            item = table.item(r, c)
                            text = f"{x:.1f}"
                            item.setText(text)
                            item.setData(Qt.UserRole, text)
                            item.setForeground(QColor(palette_text("@carbon@")))
                            font = item.font()
                            font.setBold(True)
                            item.setFont(font)
            if row.get("wave"):
                self._row_waves[r] = row["wave"]
        self._remember_saved(trials.summarize(rows), snapshot)
        self._select_mean(rows[-1]["row"])
        if self._row_waves:
            self._display_trial_wave(next(reversed(self._row_waves)))
        self._refresh_source_ui()
        self._show_status(f"已恢复 {len(rows)} 次读数")

    def _display_trial_wave(self, row):
        """只重新显示该行保存的原始采样，不重新填表或改变设备设定。"""
        self._waveform_row = row
        wave = self._row_waves[row]
        meta = self._min_row_meta[row]
        self._waveform_origin = wave["origin"]
        self._playback_conditions = self._row_conditions(row)
        self._file_conditions = meta.get("file_conditions") if meta["source"] == "imported" else self._playback_conditions
        self._data_source = "imported" if meta.get("history") else meta["source"]
        self._append_import_points(wave["d"], wave["p"], wave["t"], len(wave["d"]))
        self._extrema = detect_extrema(self.distance_data, self.voice_data)
        self._min_points_list = [x * 10 + wave["origin"] for x, _ in self._extrema[0][:4]]
        self._chart_limits = self._plot_bounds(np.asarray(wave["d"]) * 10 + wave["origin"], np.asarray(wave["p"]))
        self._run_scientific_analysis()
        self._draw_chart()

    def _row_source_label(self, row):
        return trials.source_label(self._min_row_meta[row]) if row in self._min_row_meta else "来源未知"

    def _groups_from_min_table(self):
        return [trials.individual(r) for r in self._trials() if not trials.check_row(r)]

    _parse_groups_csv = staticmethod(read_groups)

    def _import_groups_csv(self):
        """导入数据组 CSV → _data_groups（供「比较结果」使用）"""
        from PyQt5.QtWidgets import QFileDialog, QMessageBox

        default_dir = str(DATA_DIR)
        path, _ = QFileDialog.getOpenFileName(
            self, "导入数据组", default_dir if os.path.isdir(default_dir) else "",
            "CSV 文件 (*.csv);;所有文件 (*)"
        )
        if not path:
            return
        try:
            groups = self._parse_groups_csv(path)
        except Exception as e:
            self._show_status(f"导入数据组失败：{e}")
            return
        if not groups:
            self._show_status("没有有效数据组，请检查温度、频率和四个递增的极小值位置")
            return
        # 保留文件原始声明，同时让报告能区分导入记录与本次采集。
        for group in groups:
            group["from_csv"] = True
        if self._data_groups:
            reply = QMessageBox.question(
                self, "导入数据组",
                f"当前已有 {len(self._data_groups)} 组数据。\n"
                f"是 = 用导入的 {len(groups)} 组替换；否 = 追加到现有数据之后。",
                QMessageBox.Yes | QMessageBox.No | QMessageBox.Cancel, QMessageBox.Yes
            )
            if reply == QMessageBox.Cancel:
                return
            if reply == QMessageBox.Yes:
                self._data_groups = groups
            else:
                self._data_groups.extend(groups)
        else:
            self._data_groups = groups
        self._sync_reading_context()
        self._show_status(f"已导入 {len(groups)} 组，点击「比较结果」查看")

    @staticmethod
    def _group_source_text(rec) -> str:
        """历史组没有来源字段时写来源未知，不把当前模式套到该组。"""
        from .ai_context import _group_source_label
        return _group_source_label(rec)

    @staticmethod
    def _group_optional_text(rec, key) -> str:
        if not isinstance(rec, dict):
            return "未记录"
        value = rec.get(key)
        if value in (None, ""):
            return "未记录"
        return str(value)

    def _groups_source_summary(self, groups) -> str:
        labels = []
        for rec in groups or []:
            label = self._group_source_text(rec)
            if label not in labels:
                labels.append(label)
        if not labels:
            return "来源未知"
        if len(labels) == 1:
            return labels[0]
        return "来源不一：" + " / ".join(labels)

    @staticmethod
    def _source_is_measured(label: str) -> bool:
        return label == "实测"

    @staticmethod
    def _speed_axis_limits(values):
        nums = [float(v) for v in values if v is not None]
        if not nums:
            return 0.0, 1.0
        lo, hi = min(nums), max(nums)
        span = hi - lo
        pad = max(span * 0.12, 2.0) if span > 0 else 5.0
        return lo - pad, hi + pad

    def _fit_original_points(self, xs, ys):
        """只用原始点做一次线性拟合。样本不足时返回 None。"""
        x = np.asarray(xs, dtype=float)
        y = np.asarray(ys, dtype=float)
        n = int(len(x))
        if n < 3 or len(np.unique(x)) < 2 or len(y) != n:
            return None
        coefs = np.polyfit(x, y, 1)
        slope, intercept = float(coefs[0]), float(coefs[1])
        y_pred = np.polyval(coefs, x)
        ss_res = float(np.sum((y - y_pred) ** 2))
        ss_tot = float(np.sum((y - np.mean(y)) ** 2))
        r2 = 1.0 - ss_res / ss_tot if ss_tot > 0 else None
        return {
            "n": n,
            "slope": slope,
            "intercept": intercept,
            "r": self._corr_coef(r2, slope) if r2 is not None else None,
            "x_min": float(np.min(x)),
            "x_max": float(np.max(x)),
        }

    @staticmethod
    def _fit_formula_text(fit, x_symbol, x_unit) -> str:
        if not fit:
            return "样本不足，未拟合"
        slope = fit["slope"]
        intercept = fit["intercept"]
        sign = "+" if intercept >= 0 else "-"
        corr = f"{fit['r']:.4f}" if fit["r"] is not None else "未定义（声速无变化）"
        return (
            f"v/(m/s) = {slope:.4g}·({x_symbol}/{x_unit}) {sign} {abs(intercept):.4g}"
            f"    相关系数 R = {corr}    n = {fit['n']}"
        )

    def _open_ai_review(self, kind="processing"):
        """打开 AI 助手并只预填复核问题，不自动发送。"""
        from .ai_context import review_prompt
        self._open_ai_assistant()
        dialog = getattr(self, "_ai_dialog", None)
        if dialog is not None and hasattr(dialog, "prefill_question"):
            dialog.prefill_question(review_prompt(kind))

    def _process_data_groups(self):
        """已保存和导入的数据独立于当前读数，避免浏览时覆盖记录。"""
        table_groups = self._groups_from_min_table()
        groups = self._data_groups or table_groups
        if not groups:
            # 无任何可用数据：给出可见反馈（chat_display 是隐藏控件，之前导致"点了没反应"）
            self._show_status("请至少填写一行四个递增的极小值位置")
            QMessageBox.information(
                self, "暂无数据组",
                "暂无数据组可处理。\n\n"
                "请先完成以下任一操作后再点击「比较结果」：\n"
                "  • 在「极小值点读数表」中填入至少一行完整的 4 个递增的极小值读数；\n"
                "  • 或点击「导入读数表 CSV」导入 CSV 数据组。"
            )
            return

        dialog = FormDialog(self)
        self._groups_dialog = dialog
        dialog.setWindowTitle("比较结果")
        # 自适应屏幕：宽表内容默认较宽，按屏幕收缩/放大
        apply_adaptive_size(dialog, min_w=960, min_h=560, max_w=1440, max_h=860)
        dialog.setStyleSheet(SCIENCE_DIALOG_STYLE)

        main_layout = QVBoxLayout(dialog)
        main_layout.setContentsMargins(14, 12, 14, 12)
        main_layout.setSpacing(8)

        source = QComboBox()
        if self._data_groups:
            source.addItem("已记录 / 导入的数据组")
        if table_groups:
            source.addItem("当前读数表（逐行计算）")
        source.setToolTip("逐行计算时，删除或清空仅影响本次预览，不修改原始读数")

        head_row = QHBoxLayout()
        head_row.addWidget(source, 0, Qt.AlignLeft)
        view_btn = QPushButton("查看原始极值证据")
        head_row.addWidget(view_btn)
        head_row.addStretch()
        source_note = QLabel()
        source_note.setObjectName("scienceNote")
        source_note.setWordWrap(True)
        head_row.addWidget(source_note, 1)
        main_layout.addLayout(head_row)

        top = QHBoxLayout()
        table = QTableWidget()
        headers = ["序号", "温度(℃)", "频率(kHz)",
                   *[f"极小值点{i}(mm)" for i in range(1, 5)],
                   *[f"极大值点{i}(mm)" for i in range(1, 5)],
                   "平均半波长(mm)", "波长(mm)", "实验声速(m/s)", "理论声速(m/s)", "相对误差(%)",
                   "不确定度", "质量", "数据来源"]
        table.setColumnCount(len(headers))
        table.setHorizontalHeaderLabels(headers)
        table.setEditTriggers(QTableWidget.NoEditTriggers)
        table.setSelectionBehavior(QTableWidget.SelectRows)
        table.setSelectionMode(QTableWidget.SingleSelection)
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        table.setHorizontalScrollMode(QTableWidget.ScrollPerPixel)
        table.verticalHeader().hide()
        table.setAlternatingRowColors(True)
        core_indices = {0, 1, 2, 12, 13, 16, 17, 18}
        def set_evidence_view(show_evidence):
            for column in range(table.columnCount()):
                table.setColumnHidden(column, not show_evidence and column not in core_indices)
            header = table.horizontalHeader()
            header.setSectionResizeMode(QHeaderView.ResizeToContents if show_evidence else QHeaderView.Stretch)
            if not show_evidence:
                header.setSectionResizeMode(18, QHeaderView.ResizeToContents)
            view_btn.setText("返回核心结果" if show_evidence else "查看原始极值证据")
        top.addWidget(table, 3)
        set_evidence_view(False)

        charts_v = QVBoxLayout()
        charts_v.setSpacing(6)
        fig1, fig2 = Figure(figsize=(5.2, 3.4), dpi=100), Figure(figsize=(5.2, 3.4), dpi=100)
        fig1.set_facecolor(palette_text("@surface@"))
        fig2.set_facecolor(palette_text("@surface@"))
        canvas1 = FigureCanvas(fig1)
        canvas2 = FigureCanvas(fig2)
        canvas1.setMinimumHeight(220)
        canvas2.setMinimumHeight(220)
        charts_v.addWidget(canvas1, 1)
        charts_v.addWidget(canvas2, 1)
        top.addLayout(charts_v, 2)
        main_layout.addLayout(top, stretch=1)

        def _fill_table(target, rows):
            target.setRowCount(len(rows))
            for i, row in enumerate(rows):
                for j, val in enumerate(row):
                    item = QTableWidgetItem(val)
                    item.setTextAlignment(Qt.AlignCenter)
                    target.setItem(i, j, item)

        def refresh():
            evidence_rows = []
            for i, rec in enumerate(groups):
                source_text = self._group_source_text(rec)
                unc = self._group_optional_text(rec, "uncertainty")
                quality = self._group_optional_text(rec, "quality")
                evidence_rows.append([
                    str(i + 1), f"{rec['temp']:g}", f"{rec['freq_khz']:g}",
                    *[str(v) if v is not None else "" for v in rec['pts'] + rec['max_pts']],
                    *[f"{rec[k]:.2f}" for k in ('half_wl', 'wavelength', 'v_exp', 'v_theory', 'error')],
                    unc, quality, source_text,
                ])
            _fill_table(table, evidence_rows)
            summary = self._groups_source_summary(groups)
            measured = self._source_is_measured(summary)
            source_note.setText(
                f"共 {len(groups)} 组    数据来源：{summary}"
                + ("" if measured else "    非实测或来源未确认")
            )
            temps = np.array([g['temp'] for g in groups], dtype=float)
            freqs = np.array([g['freq_khz'] for g in groups], dtype=float)
            speeds = np.array([g['v_exp'] for g in groups], dtype=float)
            same_source = len({self._group_source_text(g) for g in groups}) == 1 and "来源未知" not in summary
            comparable_temp = len(set(freqs)) == 1 and same_source
            comparable_freq = len(set(temps)) == 1 and same_source
            fig1.clear()
            fig2.clear()
            self._draw_fit_chart(
                fig1.subplots(), temps, speeds, "温度 (℃)", "实验声速 (m/s)", "温度-声速",
                x_symbol="T", x_unit="℃", source_text=summary,
                condition_text="同频率、同来源" if comparable_temp else "仅展示分布，不作归因",
                show_fit=comparable_temp,
            )
            self._draw_fit_chart(
                fig2.subplots(), freqs, speeds, "频率 (kHz)", "实验声速 (m/s)", "频率-声速",
                x_symbol="f", x_unit="kHz", source_text=summary,
                condition_text="同温度、同来源" if comparable_freq else "仅展示分布，不作归因",
                show_fit=comparable_freq,
            )
            fig1.canvas.draw_idle()
            fig2.canvas.draw_idle()

        def switch_source(index):
            nonlocal groups
            groups = table_groups if index == 1 else self._data_groups
            refresh()

        def toggle_view():
            set_evidence_view(table.isColumnHidden(3))

        def delete_row():
            i = table.currentRow()
            if i >= 0:
                del groups[i]
                refresh()

        def clear_rows():
            if groups and QMessageBox.question(dialog, "清空记录", "确定清空当前列表吗？磁盘文件将保留。",
                                               QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.Yes:
                groups.clear()
                refresh()

        source.currentIndexChanged.connect(switch_source)
        view_btn.clicked.connect(toggle_view)
        refresh()

        # ── 实验结论（手动填写）──
        conclusion_row = QHBoxLayout()
        conclusion_row.setSpacing(6)

        conclusion_lbl = QLabel("实验结论")
        conclusion_lbl.setStyleSheet(palette_text("color: @carbon@; font-size: 12px;"))
        conclusion_text = NotesEdit()
        conclusion_text.setReadOnly(False)
        conclusion_text.setFixedHeight(84)
        conclusion_text.setStyleSheet(
            palette_text("QTextEdit { background-color: @white@; color: @carbon@; border: 1px solid @border@; "
            "font-size: 12px; padding: 4px; }")
        )
        conclusion_text.setPlaceholderText("请在此手动填写实验结论...")
        conclusion_text.setPlainText(self._experiment_conclusion)
        conclusion_row.addWidget(conclusion_lbl)
        conclusion_row.addWidget(conclusion_text)
        main_layout.addLayout(conclusion_row)

        # ── 底部按钮：低频操作收入工具菜单，删除/清空仍保留原按钮与确认逻辑 ──
        btn_row = QHBoxLayout()
        tools_btn = QPushButton("工具")
        tools_menu = QMenu(tools_btn)
        tools_menu.addAction("导出温度图", lambda: self._export_chart(fig1, "温度-声速图"))
        tools_menu.addAction("导出频率图", lambda: self._export_chart(fig2, "频率-声速图"))
        tools_menu.addAction("导出 CSV", lambda: self._export_groups_csv(table))
        tools_btn.setMenu(tools_menu)
        btn_row.addWidget(tools_btn)
        btn_row.addStretch()

        export_temp_btn = QPushButton("导出温度图")
        export_temp_btn.clicked.connect(lambda: self._export_chart(fig1, "温度-声速图"))
        export_temp_btn.hide()
        btn_row.addWidget(export_temp_btn)
        export_chart_btn = QPushButton("导出频率图")
        export_chart_btn.clicked.connect(lambda: self._export_chart(fig2, "频率-声速图"))
        export_chart_btn.hide()
        btn_row.addWidget(export_chart_btn)
        export_btn = QPushButton("导出 CSV")
        export_btn.setObjectName("record")
        export_btn.clicked.connect(lambda: self._export_groups_csv(table))
        btn_row.addWidget(export_btn)

        delete_btn = QPushButton("删除选中行")
        delete_btn.clicked.connect(delete_row)
        btn_row.addWidget(delete_btn)
        clear_btn = QPushButton("清空记录")
        clear_btn.setStyleSheet(palette_text("QPushButton { color: @attention@; }"))
        clear_btn.clicked.connect(clear_rows)
        btn_row.addWidget(clear_btn)

        close_btn = QPushButton("关闭")
        close_btn.clicked.connect(dialog.accept)
        btn_row.addWidget(close_btn)

        main_layout.addLayout(btn_row)

        # 关闭时保存实验结论
        def _on_dialog_finished(result):
            self._experiment_conclusion = conclusion_text.toPlainText()

        dialog.finished.connect(_on_dialog_finished)
        # 最大化打开，为两组读数和图表留出空间。
        dialog.setWindowFlags(
            dialog.windowFlags() | Qt.WindowMinimizeButtonHint | Qt.WindowMaximizeButtonHint
        )
        dialog.showMaximized()
        dialog.exec_()
        self._groups_dialog = None
        dialog.deleteLater()

    @staticmethod
    def _corr_coef(r2, slope):
        """由决定系数 R² 与斜率符号得到线性相关系数 R = sign(slope)·√R²"""
        if r2 is None or r2 <= 0:
            return 0.0
        return (1.0 if slope >= 0 else -1.0) * (float(r2) ** 0.5)

    def _draw_fit_chart(self, ax, x, y, xlabel, ylabel, title, show_fit=True,
                        x_symbol="x", x_unit="", source_text="来源未知",
                        condition_text="", compact_ui=False):
        """只用传入的原始点绘制散点。样本足够时才拟合，并按全部点自适应纵轴。"""
        import numpy as np

        xs = np.asarray(x, dtype=float)
        ys = np.asarray(y, dtype=float)
        ax.set_facecolor(palette_text("@surface@"))
        ax.scatter(xs, ys, c=palette_text("@signal@"), s=36, zorder=3, label="实验点")

        fit = self._fit_original_points(xs, ys) if show_fit else None
        axis_values = list(ys)
        if fit:
            x_line = np.linspace(fit["x_min"], fit["x_max"], 50)
            y_line = fit["slope"] * x_line + fit["intercept"]
            ax.plot(x_line, y_line, color=palette_text("@plot_max@"), linewidth=1.6, zorder=2, label="拟合直线")
            axis_values.extend([float(y_line[0]), float(y_line[-1])])
            formula = self._fit_formula_text(fit, x_symbol, x_unit or xlabel)
        else:
            formula = "样本不足，未拟合" if show_fit else ""

        if len(ys):
            ax.set_ylim(*self._speed_axis_limits(axis_values))

        n = int(len(xs))
        source_text = source_text or "来源未知"
        mark = "" if self._source_is_measured(source_text) or "非实测" in source_text else " · 非实测"
        meta = f"n = {n}    来源：{source_text}{mark}"
        if condition_text:
            meta += f"    {condition_text}"
        heading = "" if compact_ui else title + "\n"
        ax.set_title(heading + (formula + "\n" if formula else "") + meta, color=palette_text("@carbon@"), fontsize=8.5, pad=8)
        ax.set_xlabel(xlabel, color=palette_text("@carbon@"), fontsize=9)
        ax.set_ylabel(ylabel, color=palette_text("@carbon@"), fontsize=9)
        ax.tick_params(colors=palette_text("@carbon@"), labelsize=8)
        ax.grid(True, alpha=0.7, color=palette_text("@border@"), linestyle=(0, (1, 1)))
        for spine in ax.spines.values():
            spine.set_color(palette_text("@border@"))
        fig = ax.figure
        fig.set_facecolor(palette_text("@surface@"))
        try:
            fig.set_layout_engine("tight")
        except Exception:
            fig.tight_layout()
        return fit

    def _export_groups_csv(self, table):
        """导出数据组为 CSV"""
        from PyQt5.QtWidgets import QFileDialog
        path, _ = QFileDialog.getSaveFileName(self, "导出CSV", "data_groups.csv",
                                               "CSV文件 (*.csv)")
        if not path:
            return
        import csv
        try:
            with open(path, 'w', newline='', encoding='utf-8-sig') as f:
                writer = csv.writer(f)
                cols = range(table.columnCount())
                writer.writerow([table.horizontalHeaderItem(j).text() for j in cols])
                for i in range(table.rowCount()):
                    writer.writerow([table.item(i, j).text() for j in cols])
        except OSError as e:
            QMessageBox.warning(self._groups_dialog, "导出失败", str(e))
            return
        self._show_status(f"已导出 {table.rowCount()} 组数据至 {os.path.basename(path)}")

    def _export_chart(self, fig, name):
        """把「数据组处理」窗口中的某张图（温度-声速图 / 频率-声速图）导出为 PNG"""
        from PyQt5.QtWidgets import QFileDialog
        path, _ = QFileDialog.getSaveFileName(
            self, f"导出{name}", f"{name}.png", "PNG图片 (*.png)")
        if not path:
            return
        if not path.lower().endswith('.png'):
            path += '.png'
        cur = fig.get_size_inches()
        try:
            fig.set_size_inches(4.6, 3.0)  # 固定导出尺寸，避免随窗口大小变化
            fig.savefig(path, dpi=150, bbox_inches='tight', facecolor=palette_text('@surface@'))
            self.chat_display.append(f"[系统] {name}已导出到 {path}")
        except Exception as e:
            self.chat_display.append(f"[错误] 导出{name}失败: {e}")
        finally:
            fig.set_size_inches(*cur)
            try:
                fig.canvas.draw_idle()
            except Exception:
                pass

    # ═══ 实验数据处理页（按频率出 6 幅图） ═══
    @staticmethod
    def _style_mini_axes(ax, xlabel, ylabel):
        """统一设置小图的坐标轴/网格/边框样式"""
        ax.set_xlabel(xlabel, color=palette_text('@carbon@'), fontsize=9)
        ax.set_ylabel(ylabel, color=palette_text('@carbon@'), fontsize=9)
        ax.tick_params(colors=palette_text('@carbon@'), labelsize=8)
        ax.grid(True, alpha=0.7, color=palette_text('@border@'), linestyle=(0, (1, 1)))
        for spine in ax.spines.values():
            spine.set_color(palette_text('@border@'))

    @staticmethod
    def _fig_card(title: str, tag: str, canvas, subtitle: str = "") -> QFrame:
        """把一张图画布包成带标题的卡片；tag 为卡片副标题（频率或温度），subtitle 放拟合方程等信息"""
        card = QFrame()
        card.setStyleSheet(
            palette_text("QFrame { background-color: @surface@; border: 1px solid @border@; border-radius: 6px; }")
        )
        v = QVBoxLayout(card)
        v.setContentsMargins(6, 4, 6, 6)
        v.setSpacing(2)

        # 标题行：左侧卡片标题，右侧图例（实验点 / 拟合直线），图例置于图表外部
        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(6)
        lbl = QLabel(f"{title} · {tag}")
        lbl.setStyleSheet(palette_text("border: none; background: transparent; color: @carbon@;"
                          " font-size: 12px; font-weight:bold;"))
        head.addWidget(lbl)
        head.addStretch()

        legend = QWidget()
        legend.setStyleSheet("background: transparent; border: none;")
        lh = QHBoxLayout(legend)
        lh.setContentsMargins(0, 0, 0, 0)
        lh.setSpacing(4)
        dot = QLabel("●")
        dot.setStyleSheet(palette_text("border: none; background: transparent; color: @signal@; font-size: 13px;"))
        lh.addWidget(dot)
        t1 = QLabel("实验点")
        t1.setStyleSheet(palette_text("border: none; background: transparent; color: @carbon@; font-size: 11px;"))
        lh.addWidget(t1)
        dash = QLabel("─")
        dash.setStyleSheet(palette_text("border: none; background: transparent; color: @plot_max@;"
                           " font-size: 13px; font-weight:bold;"))
        lh.addWidget(dash)
        t2 = QLabel("拟合直线")
        t2.setStyleSheet(palette_text("border: none; background: transparent; color: @carbon@; font-size: 11px;"))
        lh.addWidget(t2)
        head.addWidget(legend)
        v.addLayout(head)

        if subtitle:
            sub = QLabel(subtitle)
            sub.setStyleSheet(palette_text("border: none; background: transparent; color: @carbon@;"
                              " font-size: 11px;"))
            v.addWidget(sub)
        canvas.setStyleSheet(palette_text("background-color: @surface@;"))
        v.addWidget(canvas)
        return card

    def _open_data_processing(self):
        """打开「实验数据处理」页：
        左列 温度-声速图（按频率分组，横轴温度）；右列 频率-声速图（按温度 30/40/50℃ 分组，横轴频率）。"""
        import numpy as np
        import matplotlib.pyplot as plt

        # 数据来源：优先用已记录/导入的数据组，否则从极小值表逐行计算
        groups = list(self._data_groups) or self._groups_from_min_table()
        recs = []
        for g in groups:
            try:
                recs.append({
                    'temp': float(g['temp']),
                    'freq_khz': float(g['freq_khz']),
                    'v_exp': float(g['v_exp']),
                    'source': self._group_source_text(g),
                })
            except (KeyError, TypeError, ValueError):
                continue
        if not recs:
            QMessageBox.information(
                self, "实验数据处理",
                "暂无数据，请先在主窗口「保存实验」或「导入读数表 CSV」，再打开本页。"
            )
            return

        # 中文字体
        configure_matplotlib_font()
        rcParams['axes.unicode_minus'] = False

        freqs = sorted({r["freq_khz"] for r in recs})
        temps = [r['temp'] for r in recs]
        page_source = self._groups_source_summary(groups)

        dialog = FormDialog(self)
        dialog.setWindowTitle("按温度和频率绘图")
        # 自适应屏幕：按可用区域计算尺寸，小屏不超出、大屏不过小
        apply_adaptive_size(dialog, min_w=820, min_h=600, max_w=1400, max_h=1080)
        dialog.setStyleSheet(SCIENCE_DIALOG_STYLE)
        # 允许最小化/最大化（QDialog 默认没有最大化按钮）
        dialog.setWindowFlags(
            dialog.windowFlags()
            | Qt.WindowMinimizeButtonHint
            | Qt.WindowMaximizeButtonHint
        )
        outer = QVBoxLayout(dialog)
        outer.setContentsMargins(12, 10, 12, 10)
        outer.setSpacing(8)

        source_bar = QFrame()
        source_bar.setObjectName("sourceBanner")
        source_layout = QVBoxLayout(source_bar)
        source_layout.setContentsMargins(10, 8, 10, 8)
        source_layout.setSpacing(2)
        head = QLabel(
            f"共 {len(recs)} 组原始数据    频率: {' / '.join(f'{f:g}' for f in freqs)} kHz"
            f"    温度: {min(temps):g} ~ {max(temps):g} ℃"
        )
        head.setObjectName("scienceHead")
        head.setWordWrap(True)
        source_line = QLabel(
            f"数据来源：{page_source}"
            + ("" if self._source_is_measured(page_source) else "    非实测或来源未确认")
            + "    拟合只使用原始实验点，异常点保留。"
        )
        source_line.setObjectName("scienceNote")
        source_line.setWordWrap(True)
        source_layout.addWidget(head)
        source_layout.addWidget(source_line)
        outer.addWidget(source_bar)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setStyleSheet(palette_text("QScrollArea { border: none; background-color: @paper@; }"))
        body = QWidget()
        grid = QGridLayout(body)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(10)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)

        figures = []  # [(文件名, Figure, 导出标题)] 供导出

        def _chart_source(rows):
            labels = []
            for row in rows:
                label = row.get('source') or "来源未知"
                if label not in labels:
                    labels.append(label)
            if not labels:
                return "来源未知"
            if len(labels) == 1:
                return labels[0]
            return "来源不一：" + " / ".join(labels)

        # 左列：温度-声速图（按频率分组，横轴温度）。只用该频率下的原始点。
        for ri, (f, label) in enumerate(sorted({(r["freq_khz"], r["source"]) for r in recs})):
            f_recs = [r for r in recs if r['freq_khz'] == f and r['source'] == label]
            xs = np.array([r['temp'] for r in f_recs], dtype=float)
            ys = np.array([r['v_exp'] for r in f_recs], dtype=float)
            chart_source = _chart_source(f_recs)

            fig_t = Figure(figsize=(5.0, 3.6), dpi=100)
            fig_t.set_facecolor(palette_text('@surface@'))
            ax = fig_t.add_subplot(111, facecolor=palette_text('@surface@'))
            fit = self._draw_fit_chart(
                ax, xs, ys, "温度 (℃)", "实验声速 (m/s)",
                f"温度-声速 · {f:g} kHz",
                x_symbol="T", x_unit="℃", source_text=chart_source,
                condition_text=f"分组条件 f = {f:g} kHz",
                compact_ui=True, show_fit="来源未知" not in chart_source,
            )
            grid.addWidget(self._fig_card("温度-声速图", f"{f:g} kHz",
                                          FigureCanvas(fig_t)), ri, 0)
            mark = "" if self._source_is_measured(chart_source) or "非实测" in chart_source else " · 非实测"
            temp_title = (
                f"温度-声速 · {f:g} kHz\n{self._fit_formula_text(fit, 'T', '℃')}\n"
                f"n = {len(xs)}    来源：{chart_source}{mark}    分组条件 f = {f:g} kHz"
            )
            figures.append((f"温度-声速_{ri+1}_{f:g}kHz", fig_t, temp_title))

        # 右列：频率-声速图（按温度分组，横轴频率）。只用该温度下的原始点。
        for ri, (T, label) in enumerate(sorted({(r["temp"], r["source"]) for r in recs})):
            t_recs = sorted([r for r in recs if r['temp'] == T and r['source'] == label],
                            key=lambda r: r['freq_khz'])
            xs = np.array([r['freq_khz'] for r in t_recs], dtype=float)
            ys = np.array([r['v_exp'] for r in t_recs], dtype=float)
            chart_source = _chart_source(t_recs)

            fig_f = Figure(figsize=(5.0, 3.6), dpi=100)
            fig_f.set_facecolor(palette_text('@surface@'))
            axf = fig_f.add_subplot(111, facecolor=palette_text('@surface@'))
            fit = self._draw_fit_chart(
                axf, xs, ys, "频率 (kHz)", "实验声速 (m/s)",
                f"频率-声速 · {T:g} ℃",
                x_symbol="f", x_unit="kHz", source_text=chart_source,
                condition_text=f"分组条件 T = {T:g} ℃",
                compact_ui=True, show_fit="来源未知" not in chart_source,
            )
            grid.addWidget(self._fig_card("频率-声速图", f"{T:g} ℃",
                                          FigureCanvas(fig_f)), ri, 1)
            mark = "" if self._source_is_measured(chart_source) or "非实测" in chart_source else " · 非实测"
            freq_title = (
                f"频率-声速 · {T:g} ℃\n{self._fit_formula_text(fit, 'f', 'kHz')}\n"
                f"n = {len(xs)}    来源：{chart_source}{mark}    分组条件 T = {T:g} ℃"
            )
            figures.append((f"频率-声速_{ri+1}_{T:g}℃", fig_f, freq_title))

        scroll.setWidget(body)
        outer.addWidget(scroll, stretch=1)

        # 底部按钮
        btn_row = QHBoxLayout()
        ai_btn = QPushButton("AI 复核趋势与误差")
        ai_btn.clicked.connect(lambda: self._open_ai_review("processing"))
        btn_row.addWidget(ai_btn)
        btn_row.addStretch()
        export_btn = QPushButton("导出全部图片(PNG)")
        export_btn.setObjectName("sciencePrimary")
        export_btn.clicked.connect(lambda: self._export_processing_figures(figures))
        btn_row.addWidget(export_btn)

        # F11 快捷键切换全屏（窗口标题栏也带最大化按钮）
        def _toggle_fullscreen():
            if dialog.isFullScreen():
                dialog.showNormal()
            else:
                dialog.showFullScreen()

        QShortcut(QKeySequence(Qt.Key_F11), dialog, _toggle_fullscreen)

        close_btn = QPushButton("关闭")
        close_btn.clicked.connect(dialog.accept)
        btn_row.addWidget(close_btn)
        outer.addLayout(btn_row)

        dialog.exec_()

    def _export_processing_figures(self, figures):
        """把实验数据处理页的每幅图导出为 PNG（存到用户选择的文件夹）"""
        from PyQt5.QtWidgets import QFileDialog
        from matplotlib.font_manager import FontProperties

        out_dir = QFileDialog.getExistingDirectory(self, "选择导出图片的文件夹")
        if not out_dir:
            return
        saved = 0
        for name, fig, title in figures:
            try:
                ax = fig.axes[0] if fig.axes else None
                added_legend = None
                previous_title = ax.get_title() if ax is not None else ""
                if ax is not None and title:
                    ax.set_title(title, fontproperties=mpl_font(9),
                                 color=palette_text('@carbon@'))
                    # 导出时把「实验点 / 拟合直线」图例加回图内（界面上图例在图表外，
                    # 但导出的图片仍保留图例）
                    if ax.get_legend() is not None:
                        ax.get_legend().remove()
                    added_legend = ax.legend(fontsize=7, loc='best', framealpha=0.9)
                    fig.tight_layout()
                fig.savefig(os.path.join(out_dir, f"{name}.png"), dpi=150,
                            bbox_inches='tight', facecolor=palette_text('@surface@'))
                saved += 1
                if ax is not None and title:
                    ax.set_title(previous_title)
                    if added_legend is not None:
                        added_legend.remove()
                    fig.tight_layout()
            except Exception as e:
                self.chat_display.append(f"[错误] 导出 {name} 失败: {e}")
        if saved:
            self.chat_display.append(f"[系统] 已导出 {saved} 张图片到 {out_dir}")

    def _on_fit_complete(self, result: dict):
        """拟合完成回调"""
        self.fit_complete.emit(result)

    def _handle_fit_complete(self, result: dict):
        """处理拟合结果"""
        self.fit_result = result
        self.fit_curve_data = result.get('fit_curve', None)

        # 清除旧拟合曲线，只保留最新一次
        self.fit_curves.clear()

        # 存储本次拟合
        freq_hz = result.get('frequency_hz', 0)
        source = result.get('source', '')
        color = palette_text('@signal@')

        # 优先使用 plot_x/plot_y（模型预测的精细曲线），否则使用原始数据距离
        plot_x = result.get('plot_x')
        plot_y = result.get('plot_y')
        if plot_x is not None and plot_y is not None:
            dist = np.array(plot_x)
            curve = np.array(plot_y)
        else:
            dist = np.array(self.distance_data)
            curve = np.array(self.fit_curve_data) if self.fit_curve_data is not None else None

        if curve is not None and dist is not None and len(curve) == len(dist) and len(curve) > 0:
            self.fit_curves.append({
                'freq': freq_hz,
                'curve': curve,
                'dist': dist,
                'color': color,
                'result': result,
            })

        # 主显示使用实测波长；理论波长只作对照，不覆盖测量值。
        wavelength = result.get('wavelength', 0) or 0
        fit_period = result.get('fundamental_period', 0)
        period_display = wavelength if wavelength > 0 else fit_period

        # 更新关键预测结果卡片
        self.pred_max_val.setText(f"{result['max_voltage']:.2f} dB")
        self.pred_min_val.setText(f"{result['min_voltage']:.2f} dB")
        self.pred_period_val.setText(f"{period_display:.2f} cm")

        self.chat_display.append(f"[系统] 拟合分析完成 | {freq_hz/1000:.0f}kHz ({source})")
        self._run_scientific_analysis()

        # 更新图表
        self._draw_chart()

    def _on_fit_error(self, error: str):
        """拟合错误回调"""
        self.fit_error.emit(error)

    def _handle_fit_error(self, error: str):
        """处理拟合错误"""
        self.chat_display.append(f"[错误] 拟合失败: {error}")

    def _fit_waveform(self):
        """拟合当前数据（不添加训练样本）"""
        if len(self.distance_data) < 10:
            self.chat_display.append("[系统] 数据点不足，需要至少 10 个点")
            return

        freq_khz = self.sig_freq_input.value()
        freq_hz = freq_khz * 1000.0
        temperature = self.temp_input.value()

        self._track_conditions(temperature, freq_khz)

        # 如果模型已训练，使用模型预测
        if self.waveform_model_manager.trained:
            self._predict_with_model(freq_hz, temperature)
        else:
            # 否则使用普通拟合
            self.fitting_thread.fit_data(self.distance_data, self.voice_data, freq_hz, temperature)

    def _predict_with_model(self, freq_hz, temperature=None):
        """使用训练好的模型预测波形"""
        def _worker():
            try:
                x, y, params = self.waveform_model_manager.predict_waveform(
                    freq_hz,
                    temperature,
                    np.array(self.distance_data),
                    np.array(self.voice_data)
                )
                result = {
                    'frequency_hz': freq_hz,
                    'fundamental_freq': 1.0 / params['period'] if params['period'] > 0 else 0,
                    'fundamental_period': params['period'],
                    'wavelength': params['period'] * 2,
                    'fit_curve': y.tolist() if isinstance(y, np.ndarray) else y,
                    'fit_params': None,
                    'max_voltage': params['peak_voltage'],
                    'min_voltage': params['valley_voltage'],
                    'max_distance': float(x[np.argmax(y)]),
                    'min_distance': float(x[np.argmin(y)]),
                    'rmse': 0,
                    'r_squared': params['r_squared'] if params['r_squared'] else 0,
                    'source': '模型预测',
                    'plot_x': x.tolist() if isinstance(x, np.ndarray) else x,
                    'plot_y': y.tolist() if isinstance(y, np.ndarray) else y,
                }
                self.fit_complete.emit(result)
            except Exception as e:
                self.fit_error.emit(str(e))

        threading.Thread(target=_worker, daemon=True).start()

    # ═══ 图表交互：平移 + 缩放 ═══

    def _on_chart_press(self, event):
        """鼠标按下 → 开始平移"""
        if event.inaxes != self.ax:
            return
        if event.button != 1:  # 仅左键
            return
        if event.dblclick:
            self._manual_view = self._pan_active = False
            self._draw_chart()
            return
        self._pan_active = True
        self._pan_x0 = event.x
        self._pan_y0 = event.y
        self._pan_xlim0 = self.ax.get_xlim()
        self._pan_ylim0 = self.ax.get_ylim()

    def _on_chart_release(self, event):
        """鼠标释放 → 结束平移"""
        self._pan_active = False

    def _on_chart_motion(self, event):
        """鼠标拖动 → 平移"""
        if not self._pan_active:
            return
        if event.inaxes != self.ax:
            return
        if self._pan_x0 is None:
            return
        self._manual_view = True
        dx = (event.x - self._pan_x0) * (self._pan_xlim0[1] - self._pan_xlim0[0]) / self.ax.bbox.width
        dy = (event.y - self._pan_y0) * (self._pan_ylim0[1] - self._pan_ylim0[0]) / self.ax.bbox.height
        self.ax.set_xlim(self._pan_xlim0[0] - dx, self._pan_xlim0[1] - dx)
        self.ax.set_ylim(self._pan_ylim0[0] - dy, self._pan_ylim0[1] - dy)
        self.canvas.draw_idle()

    def _on_chart_scroll(self, event):
        """滚轮缩放（以鼠标位置为中心）"""
        if event.inaxes != self.ax:
            return
        self._manual_view = True
        scale = 1.15 if event.button == 'down' else 1 / 1.15
        xlim = self.ax.get_xlim()
        ylim = self.ax.get_ylim()
        xdata, ydata = event.xdata, event.ydata
        # 以鼠标位置为中心缩放
        self.ax.set_xlim(xdata - (xdata - xlim[0]) * scale,
                         xdata + (xlim[1] - xdata) * scale)
        self.ax.set_ylim(ydata - (ydata - ylim[0]) * scale,
                         ydata + (ylim[1] - ydata) * scale)
        self.canvas.draw_idle()

    @staticmethod
    def _plot_bounds(x, y):
        dx = max(2., float(np.ptp(x)) * .025)
        dy = max(.5, float(np.ptp(y)) * .09)
        return ((float(x.min()) - dx, float(x.max()) + dx),
                (float(y.min()) - dy, float(y.max()) + dy))

    def _expand_live_limits(self, x, y):
        if self._chart_limits is None:
            self._chart_limits = ((x[0] - 10., x[0] + 10.), (y[0] - 4., y[0] + 4.))
        limits = []
        for (lo, hi), data in zip(self._chart_limits, (x, y)):
            a, b = float(data.min()), float(data.max())
            pad = (hi - lo) * .03
            step = (hi - lo) * .35
            limits.append((min(lo - step, a - pad) if a < lo + pad else lo,
                           max(hi + step, b + pad) if b > hi - pad else hi))
        self._chart_limits = tuple(limits)

    def _position_plot(self, event=None):
        w, h = max(160, self.canvas.width()), max(100, self.canvas.height())
        self.ax.set_position([40/w, 24/h, 1 - 56/w, 1 - 48/h])

    def _style_waveform(self):
        ax = self.ax
        ax.set_facecolor(palette_text("@surface@"))
        from matplotlib.ticker import MaxNLocator, FuncFormatter
        self._position_plot()
        if self.distance_data:
            ax.annotate("声压 (dB)", (0, 1), xycoords="axes fraction", xytext=(-26, 4),
                        textcoords="offset points", color=palette_text("@secondary@"), fontsize=9, va="bottom")
            ax.annotate("距离 (mm)", (1, 0), xycoords="axes fraction", xytext=(8, -6),
                        textcoords="offset points", color=palette_text("@secondary@"), fontsize=9, ha="right", va="top")
            ax.yaxis.set_major_locator(MaxNLocator(5, min_n_ticks=3))
            def distance_tick(x, _):
                left, right = ax.get_xlim()
                return f"{x:g}" if (right - x) * (self.canvas.width() - 56) > (right - left) * 70 else ""
            ax.xaxis.set_major_formatter(FuncFormatter(distance_tick))
        ax.tick_params(colors=palette_text("@secondary@"), labelsize=9, length=3, width=0.6)
        ax.grid(True, which="major", color=palette_text("@border_soft@"), linewidth=0.6, linestyle="-", alpha=0.9)
        ax.set_axisbelow(True)
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)
        for side in ("left", "bottom"):
            ax.spines[side].set_visible(True)
            ax.spines[side].set_color(palette_text("@border@"))
            ax.spines[side].set_linewidth(0.7)
        if not self.distance_data:
            ax.set_xticks([])
            ax.set_yticks([])
            ax.set_xlabel("")
            ax.set_ylabel("")
            for spine in ax.spines.values():
                spine.set_visible(False)

    def _draw_if_changed(self):
        if len(self.distance_data) != self._last_draw_count:
            self._draw_chart()
            now = time.monotonic()
            if self.is_measuring and now >= getattr(self, "_next_diagnosis", 0):
                self._next_diagnosis = now + .4
                self._sync_reading_context()

    def _draw_chart(self):
        """实时只绘制采样点，停止后标注与表格一致的前四个峰、谷。"""
        if not self.distance_data:
            return
        init_reading = self._cached_init_reading if self._waveform_origin is None else self._waveform_origin
        self._last_draw_count = len(self.distance_data)
        mx = np.asarray(self.distance_data) * 10.0 + init_reading
        my = np.asarray(self.voice_data)
        if not self.ax.lines:
            self.chart_title_label.signal(self.ai_btn.motion)
        if self.is_measuring or self._chart_limits is None or (not self._playback and not self._waveform_row and self._data_source != "imported"):
            self._expand_live_limits(mx, my)
        view = (self.ax.get_xlim(), self.ax.get_ylim()) if self._manual_view else self._chart_limits
        terms = self._source_terms()
        live = bool(self.is_measuring or self._playback)
        if live and self.ax.lines and not self.fit_curves:
            self.ax.lines[0].set_data(mx, my)
            self.ax.lines[0].set_label(terms["curve"])
        else:
            self.ax.clear()
            self._style_waveform()
            self.ax.plot(
                mx, my,
                color=palette_text("@signal@"), linewidth=1.6, antialiased=True,
                solid_joinstyle="round", marker="o", markersize=2.4,
                markevery=1, markerfacecolor=palette_text("@signal@"), markeredgewidth=0,
                label=terms["curve"], zorder=3,
            )
        self.ax.lines[0].get_path().should_simplify = False
        for points, marker, color, lbl in zip(
            self._extrema,
            ("v", "^"),
            (palette_text("@carbon@"), palette_text("@plot_max@")),
            (terms["min"], terms["max"]),
        ):
            if points:
                xs, ys = zip(*points[:4])
                self.ax.scatter(
                    np.asarray(xs) * 10 + init_reading, ys,
                    marker=marker, color=color, s=64,
                    edgecolor=palette_text("@field@"), linewidth=1.0, label=lbl, zorder=6,
                )

        for idx, fc in enumerate(self.fit_curves):
            curve = fc['curve']
            fdist = fc.get('dist')
            result = fc.get('result') or {}
            # 只绘制真实算法产出的拟合曲线，不把理论对照伪装成拟合。
            if (
                curve is not None and fdist is not None and len(curve) == len(fdist)
                and result.get("source") not in ("理论", "理论值", "theory")
            ):
                fdist_mm = np.array(fdist) * 10.0 + init_reading
                self.ax.plot(
                    fdist_mm, curve,
                    color=palette_text("@muted@"), linewidth=1.4, linestyle="--",
                    label="拟合曲线 (参考)" if idx == 0 else None, zorder=4,
                )

        if not live:
            leg = self.ax.legend(
                loc="lower right", bbox_to_anchor=(1., 1.02), borderaxespad=0, borderpad=0, frameon=False,
                fontsize=8.6, ncol=4, handlelength=1.5, columnspacing=1.0,
            )
            for txt in leg.get_texts():
                txt.set_color(palette_text("@secondary@"))

        prefix = terms["point"]
        latest_name = f"{prefix}最新" if prefix else "最新"
        latest = f"{latest_name} <b>{mx[-1]:.1f} mm / {my[-1]:.2f} dB</b>"
        low_i, high_i = int(np.argmin(my)), int(np.argmax(my))
        extrema = (
            f"最低 <b>{mx[low_i]:.1f} mm / {my[low_i]:.2f} dB</b> &nbsp; "
            f"最高 <b>{mx[high_i]:.1f} mm / {my[high_i]:.2f} dB</b>"
        )
        self.latest_point_label.setText(latest)
        self.extrema_label.setText(extrema)

        self.ax.set_xlim(*view[0])
        self.ax.set_ylim(*view[1])
        self.canvas.draw_idle()

def main():
    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)
    QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps, True)

    app = QApplication(sys.argv)
    app.setFont(app_font(10))
    app.setStyleSheet(THEME)

    window = PreviewWindow()
    window.show()

    sys.exit(app.exec_())


if __name__ == "__main__":
    main()