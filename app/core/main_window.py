"""
声速测量实验上位机 - 高级配色预览
基于 main_window.py 的完整功能布局
"""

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
    QGraphicsDropShadowEffect, QShortcut
)
from PyQt5.QtCore import Qt, QSize, pyqtSignal, QTimer, QSignalBlocker
from PyQt5.QtGui import QFont, QColor, QKeySequence, QPixmap, QPainter, QPen
from matplotlib.backends.backend_qt5agg import FigureCanvasQTAgg as FigureCanvas
from matplotlib.figure import Figure
from matplotlib import rcParams

from .fitting_thread import FittingThread
from .measurements import detect_extrema, make_group, read_groups, read_waveform
from .serial_protocol import SerialProtocol
from .device_serial import DeviceLink
from .storage import USER_ROOT, DATA_DIR
from waveform_model.manager import WaveformModelManager
from waveform_model.ui import WaveformModelUI
from .theme import THEME, DASHBOARD_STYLE
from .ui_utils import apply_adaptive_size, adaptive_size

# 导入数据后动态播放时长(ms)：在此时长内逐个点显示；设为 0 则关闭，直接全部显示（临时功能）
IMPORT_PLAYBACK_MS = 4800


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

    def __init__(self):
        super().__init__()
        self.setWindowTitle("声速测量实验上位机")
        self.setMinimumSize(QSize(780, 620))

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
        self._experiment_conclusion = ""   # 实验结论（处理数据组与实验报告同步）
        self._min_row_meta = {}            # 两张表中同一次测量共用温度、频率
        self._waveform_origin = None       # 历史波形保留采集时的初始读数
        self._extrema = ([], [])  # 当前波形的谷底和波峰 (cm, dB)

        # AI 实验助手（懒加载，避免启动时初始化网络/RAG）
        self._ai_dialog = None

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

        main_widget = QWidget()
        main_widget.setObjectName("workspace")
        main_widget.setStyleSheet(DASHBOARD_STYLE)
        self.setCentralWidget(main_widget)
        outer_layout = QVBoxLayout(main_widget)
        outer_layout.setContentsMargins(0, 0, 0, 0)
        outer_layout.setSpacing(0)

        top_bar = QFrame()
        top_bar.setObjectName("masthead")
        top_bar.setFixedHeight(54)
        top_bar_layout = QHBoxLayout(top_bar)
        top_bar_layout.setContentsMargins(20, 0, 18, 0)
        top_bar_layout.setSpacing(10)

        # 波形标志
        mark = QPixmap(60, 56)
        mark.setDevicePixelRatio(2)
        mark.fill(Qt.transparent)
        painter = QPainter(mark)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(QColor("#8FC7F1"), 3, Qt.SolidLine, Qt.RoundCap))
        for i, h in enumerate((3, 8, 12, 6, 3)):
            painter.drawLine(3 + i * 6, 14 - h, 3 + i * 6, 14 + h)
        painter.end()
        logo = QLabel()
        logo.setPixmap(mark)
        top_bar_layout.addWidget(logo)
        top_bar_layout.addWidget(QLabel("声速测量实验上位机"))
        top_bar_layout.addSpacing(20)
        self.settings_btn = QPushButton("收起设置")
        self.settings_btn.setCheckable(True)
        self.settings_btn.setChecked(True)
        top_bar_layout.addWidget(self.settings_btn)
        top_bar_layout.addStretch()

        # AI 实验助手（DeepSeek；懒加载，不阻塞启动）
        self.ai_btn = QPushButton("AI 实验助手")
        self.ai_btn.setToolTip("打开 DeepSeek AI 实验助手：分析数据、解释误差、生成并执行实验计划")
        self.ai_btn.clicked.connect(self._open_ai_assistant)
        top_bar_layout.addWidget(self.ai_btn)

        # 实验数据处理（独立页：温度-声速图 + 频率-声速图）
        self.data_proc_btn = QPushButton("实验数据处理")
        self.data_proc_btn.setToolTip("打开实验数据处理页：温度-声速图（按频率）/ 频率-声速图（按温度 30/40/50℃）")
        self.data_proc_btn.clicked.connect(self._open_data_processing)
        top_bar_layout.addWidget(self.data_proc_btn)

        outer_layout.addWidget(top_bar)

        # ═══ 内容区：左侧面板 + 右侧主内容 ═══
        content_layout = QHBoxLayout()
        content_layout.setContentsMargins(0, 0, 0, 0)
        content_layout.setSpacing(0)

        left_panel = QFrame()
        left_panel.setObjectName("settings")
        left_sidebar = QVBoxLayout(left_panel)
        left_sidebar.setContentsMargins(19, 18, 19, 16)
        left_sidebar.setSpacing(12)
        for device, title in (("cart", "小车连接"), ("origin", "初始读数"),
                              ("target", "移动到目标"),
                              ("temp", "温度控制"), ("sig", "信号调节")):
            if left_sidebar.count():
                line = QFrame()
                line.setFixedHeight(1)
                line.setStyleSheet("background: #E4EAF2;")
                left_sidebar.addWidget(line)
            header = QHBoxLayout()
            section = QLabel(title)
            section.setObjectName("section")
            header.addWidget(section)
            header.addStretch()
            left_sidebar.addLayout(header)
            if device == "origin":
                left_sidebar.addWidget(self._create_calibration_panel())
            elif device == "target":
                left_sidebar.addWidget(self._create_target_panel())
            else:
                status = QLabel("● 未连接")
                header.addWidget(status)
                left_sidebar.addWidget(self._create_device_panel(device, status))
        self.port_combo, self.connect_btn, self.status_label = self._device_rows["cart"]
        left_sidebar.addStretch()
        logout_btn = QPushButton("切换用户 / 退出登录")
        logout_btn.clicked.connect(self._logout)
        left_sidebar.addWidget(logout_btn)

        left_scroll = QScrollArea()
        left_scroll.setFixedWidth(304)
        left_scroll.setWidgetResizable(True)
        left_scroll.setFrameShape(QFrame.NoFrame)
        left_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        left_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        left_scroll.setWidget(left_panel)
        content_layout.addWidget(left_scroll)
        self.settings_btn.toggled.connect(left_scroll.setVisible)
        self.settings_btn.toggled.connect(
            lambda visible: self.settings_btn.setText("收起设置" if visible else "展开设置")
        )

        right_panel = QWidget()
        right_area = QVBoxLayout(right_panel)
        self._workspace_layout = right_area

        heading = QHBoxLayout()
        self.chart_title_label = QLabel("声压与距离")
        self.chart_title_label.setStyleSheet("color: #0D2038; font-size: 19px; font-weight: bold;")
        heading.addWidget(self.chart_title_label)
        self.reading_status = QLabel("导入波形或开始测量，结束后自动填表")
        self.reading_status.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.reading_status.setWordWrap(True)
        self.reading_status.setStyleSheet("color: #173750; font-size: 14px;")
        heading.addWidget(self.reading_status, 1)
        right_area.addLayout(heading)
        self.latest_point_label = QLabel("暂无采样数据")
        self.latest_point_label.setStyleSheet("color: #102843; font-size: 14px;")
        self.latest_point_label.setWordWrap(True)

        right_area.addWidget(self._create_chart_panel(), stretch=1)
        right_area.addWidget(self._create_control_bar())

        content_layout.addWidget(right_panel, stretch=1)
        outer_layout.addLayout(content_layout, stretch=1)

        # 波形模型管理器（创建于 chart_panel 之后，供拟合使用）
        self.waveform_model_manager = WaveformModelManager()
        self.waveform_model_ui = WaveformModelUI(self.waveform_model_manager)

        self._realtime_panel = self._create_realtime_panel()

        # 配置文件路径
        self._config_path = str(USER_ROOT / "config" / "app.json")

        # 初始化串口（必须在 UI 创建之后）
        self._init_serial()

        # 加载保存的配置（修正值）
        self._load_config()

    def eventFilter(self, obj, event):
        """全局事件过滤：
        1) 数值框/下拉框上的滚轮不改数值，改为滚动其所在滚动区域；
        2) 点击表格外任意位置提交极值表格编辑。
        """
        from PyQt5.QtCore import QEvent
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
        grid.setHorizontalSpacing(8)
        grid.setColumnMinimumWidth(0, 82)
        grid.setColumnStretch(1, 1)
        self.corr_input = QLineEdit("0.00857", widget)
        self.corr_input.editingFinished.connect(self._on_correction_changed)
        self.corr_input.hide()
        self.init_read_input = QLineEdit("60.0")
        self.init_read_input.setAlignment(Qt.AlignCenter)
        self.init_read_input.setToolTip("初始读数，默认 60.0 mm，精度 0.1 mm")
        self.init_read_input.editingFinished.connect(self._on_init_reading_changed)
        self.restore_btn = QPushButton("恢复")
        self.restore_btn.setToolTip("恢复初始读数 60.0 mm，并将当前位置设为起点")
        self.restore_btn.clicked.connect(self._refresh_init_reading)
        self.restore_btn.setFixedWidth(72)
        grid.addWidget(QLabel("起点 mm"), 0, 0)
        grid.addWidget(self.init_read_input, 0, 1)
        grid.addWidget(self.restore_btn, 0, 2)
        return widget

    def _create_target_panel(self):
        """“移动到目标”：目标位置(mm) + 移动按钮。"""
        widget = QWidget()
        grid = QGridLayout(widget)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(8)
        grid.setColumnMinimumWidth(0, 82)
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
        self.move_to_btn.setFixedWidth(72)
        self.move_to_btn.setToolTip("按当前速度移动到目标位置（不开始测量）")
        self.move_to_btn.clicked.connect(self._move_to_target)

        grid.addWidget(QLabel("目标 mm"), 0, 0)
        grid.addWidget(self.target_pos_input, 0, 1)
        grid.addWidget(self.move_to_btn, 0, 2)
        return widget

    def _create_reading_table(self, color, tint):
        """四个位置、六次重复测量，首尾为只读标题和平均值。"""
        table = QTableWidget(8, 4)
        table.setMinimumHeight(150)
        table.horizontalHeader().hide()
        table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        table.verticalHeader().setMinimumSectionSize(18)
        table.verticalHeader().setSectionResizeMode(QHeaderView.Stretch)
        table.verticalHeader().setDefaultAlignment(Qt.AlignCenter)
        table.verticalHeader().setFixedWidth(72)
        table.setVerticalHeaderLabels(["位置", *[f"第{i}次" for i in range(1, 7)], "平均值"])
        table.setSelectionMode(QTableWidget.SingleSelection)
        table.setEditTriggers(QTableWidget.DoubleClicked | QTableWidget.EditKeyPressed |
                              QTableWidget.AnyKeyPressed | QTableWidget.SelectedClicked)
        table.setStyleSheet(
            "QTableWidget { border: 1px solid #CEDBE9; gridline-color: #DCE5EF;"
            " color: #091D34; font-size: 15px; selection-background-color: #D9EAFF;"
            " selection-color: #081B33; font-family: 'Microsoft YaHei', 'Segoe UI'; }"
            "QTableWidget[shortRows=\"true\"] { font-size: 13px; }"
            "QTableWidget::item { padding: 0; }"
            "QHeaderView::section { background: #F4F7FB; color: #172D46;"
            " font-size: 14px; padding: 0; }"
            "QLineEdit { min-height: 0; padding: 0 2px; border-radius: 2px; }"
        )
        for r in range(8):
            for c in range(4):
                item = QTableWidgetItem(f"第{c+1}个" if r == 0 else "")
                item.setTextAlignment(Qt.AlignCenter)
                if r in (0, 7):
                    item.setFlags(Qt.ItemIsEnabled)
                    item.setBackground(QColor(tint))
                    item.setForeground(QColor(color))
                    font = item.font()
                    font.setBold(True)
                    item.setFont(font)
                table.setItem(r, c, item)
        table.itemChanged.connect(self._on_reading_changed)
        return table

    def _create_chart_panel(self) -> QWidget:
        """波形图 + 右侧参数面板"""
        widget = QWidget()
        layout = QHBoxLayout(widget)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(16)
        chart_card = QFrame()
        chart_card.setObjectName("panel")
        chart_layout = QVBoxLayout(chart_card)
        chart_layout.setContentsMargins(10, 16, 10, 10)
        chart_layout.setSpacing(4)
        self.latest_point_label.setAlignment(Qt.AlignCenter)
        chart_layout.addWidget(self.latest_point_label)
        layout.addWidget(chart_card, 1)
        rcParams['font.sans-serif'] = ['Microsoft YaHei', 'SimHei', 'DejaVu Sans']
        rcParams['axes.unicode_minus'] = False

        self.figure = Figure(figsize=(6, 4), dpi=100, facecolor='#FFFFFF')
        self.canvas = FigureCanvas(self.figure)
        self.canvas.setStyleSheet("background-color: #FFFFFF;")
        chart_layout.addWidget(self.canvas, 1)

        self.ax = self.figure.add_subplot(111, facecolor='#FFFFFF')
        if hasattr(self.figure, "set_layout_engine"):
            self.figure.set_layout_engine("tight", pad=1.2)
        else:
            self.figure.set_tight_layout(True)
        self._style_waveform()
        self.canvas.setToolTip("圆点为实测值，平滑连线仅用于显示。滚轮缩放，按住左键平移，双击恢复全图。")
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

        reading_card = QFrame()
        reading_card.setObjectName("panel")
        right_panel = QVBoxLayout(reading_card)
        self._readings_layout = right_panel
        self.min_table = self._create_reading_table("#0D4D90", "#E8F2FF")
        self.max_table = self._create_reading_table("#863707", "#FFF2E1")
        self.reading_tables = (self.min_table, self.max_table)
        for table, name, color in (
            (self.min_table, "▼  极小值点", "#0D4D90"),
            (self.max_table, "▲  极大值点", "#863707"),
        ):
            label = QLabel(f"{name}读数 (mm)")
            label.setStyleSheet(f"font-size: 15px; font-weight: bold; color: {color};")
            table.setAccessibleName(label.text())
            table.setToolTip("按位置从小到大记录前四个点，双击可修改。空白不计入平均值。")
            right_panel.addWidget(label)
            right_panel.addWidget(table, 1)

        self.record_group_btn = QPushButton("记录整组数据")
        self.record_group_btn.setMinimumHeight(32)
        self.record_group_btn.setObjectName("record")
        self.record_group_btn.setToolTip(f"按极小值间距计算波长和声速，平均读数保存到 {DATA_DIR / 'experiment_data.xlsx'}")
        self.record_group_btn.clicked.connect(self._on_record_group_clicked)

        self.import_groups_btn = QPushButton("导入数据组")
        self.import_groups_btn.setToolTip("从 CSV 导入温度、频率、四个极小值位置以及可选的极大值位置")
        self.import_groups_btn.clicked.connect(self._import_groups_csv)
        self.process_groups_btn = QPushButton("处理数据组")
        self.process_groups_btn.clicked.connect(self._process_data_groups)
        report_btn = QPushButton("生成报告")
        report_btn.clicked.connect(self._open_report)

        # 主按钮整行，其余三个操作并排
        btn_grid = QGridLayout()
        btn_grid.setContentsMargins(0, 0, 0, 0)
        btn_grid.setSpacing(8)
        btn_grid.addWidget(self.record_group_btn, 0, 0, 1, 3)
        btn_grid.addWidget(self.import_groups_btn, 1, 0)
        btn_grid.addWidget(self.process_groups_btn, 1, 1)
        btn_grid.addWidget(report_btn, 1, 2)
        right_panel.addLayout(btn_grid)

        layout.addWidget(reading_card)

        return widget

    def _create_realtime_panel(self) -> QGroupBox:
        """实时数据"""
        group = QGroupBox("实时数据")
        layout = QVBoxLayout(group)
        layout.setContentsMargins(8, 6, 8, 6)
        layout.setSpacing(4)

        _card_qss = "QFrame { background-color: #FFFFFF; border: 1px solid #E5E7EB; border-radius: 4px; }"
        _lbl_qss = "color: #000000; font-size: 10px; border: none; background: transparent;"
        _val_qss = "color: #3182CE; font-size: 14px; font-weight: bold; font-family: 'Cascadia Code', monospace; border: none; background: transparent;"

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
        fit_title.setStyleSheet("color: #3182CE; font-size: 11px; font-weight: bold; margin-top: 2px;")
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
        lbl.setStyleSheet("color: #000000; font-size: 11px;")
        return lbl

    def _create_control_bar(self) -> QWidget:
        """参数控制条（横排）：前进/速度/急停/复位/开始测量/停止测量/清空波形图"""
        widget = QFrame()
        widget.setObjectName("controls")
        bar = QHBoxLayout(widget)
        bar.setContentsMargins(0, 0, 0, 0)
        bar.setSpacing(8)

        # 速度
        spd_lbl = QLabel("速度")
        spd_lbl.setStyleSheet("color: #142841; font-size: 14px;")
        bar.addWidget(spd_lbl)
        self.speed_input = QSpinBox()
        self.speed_input.setRange(0, 255)
        self.speed_input.setValue(120)
        self.speed_input.setButtonSymbols(QAbstractSpinBox.NoButtons)
        self.speed_input.setFixedHeight(36)
        self.speed_input.setFixedWidth(56)
        bar.addWidget(self.speed_input)

        # 前进
        self.dir_btn = QPushButton("前进")
        self.dir_btn.setObjectName("direction")
        self.dir_btn.clicked.connect(self._toggle_direction)

        # 急停 / 复位
        self.estop_btn = QPushButton("急停")
        self.estop_btn.setObjectName("estop_btn")
        self.estop_btn.clicked.connect(self._send_estop)

        self.reset_btn = QPushButton("复位")
        self.reset_btn.clicked.connect(self._send_reset)

        # 开始 / 停止测量
        self.start_measure_btn = QPushButton("开始测量")
        self.start_measure_btn.setObjectName("start_measure_btn")
        self.start_measure_btn.clicked.connect(self._start_measurement)

        self.stop_measure_btn = QPushButton("停止测量")
        self.stop_measure_btn.setObjectName("stop_measure_btn")
        self.stop_measure_btn.setEnabled(False)
        self.stop_measure_btn.clicked.connect(self._stop_measurement)

        # 清空波形图
        self.clear_data_btn = QPushButton("清空波形与读数")
        self.clear_data_btn.clicked.connect(self._clear_data)

        # 导入数据
        self.import_data_btn = QPushButton("导入数据")
        self.import_data_btn.clicked.connect(self._import_or_finish_playback)

        # 窄窗口将测量和文件操作放到第二行，所有按钮始终可见。
        self._control_buttons = (self.dir_btn, self.estop_btn, self.reset_btn,
                                 self.start_measure_btn, self.stop_measure_btn,
                                 self.clear_data_btn, self.import_data_btn)
        self._control_grid = QGridLayout()
        self._control_grid.setSpacing(8)
        bar.addLayout(self._control_grid, 1)
        for button in self._control_buttons:
            button.setFixedHeight(36)
            button.setMinimumWidth(70)
        self.clear_data_btn.setMinimumWidth(112)
        self.settings_btn.toggled.connect(self._layout_controls)
        self._layout_controls()

        # 极小值点（自动从每次测量数据中提取）
        self._min_points_list = []  # AI 助手使用的当前极小值读数 (mm)

        # 隐藏日志控件（_log 方法仍需要）
        self.log_text = QTextEdit()
        self.log_text.setReadOnly(True)
        self.log_text.document().setMaximumBlockCount(500)

        # 隐藏消息控件（原 AI 面板聊天区，保留以承载系统/操作日志）
        self.chat_display = QTextEdit()
        self.chat_display.setReadOnly(True)
        self.chat_display.document().setMaximumBlockCount(500)

        return widget

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if not hasattr(self, '_control_grid'):
            return
        old_width = event.oldSize().width()
        if old_width < 0 or (old_width < 1120) != (self.width() < 1120):
            self.settings_btn.setChecked(self.width() >= 1120)
        self._layout_controls()

    def _layout_controls(self):
        # 按实际可用宽度为曲线留空间，低高度窗口优先保证两表完整可见。
        available = self.width() - (304 if self.settings_btn.isChecked() else 0)
        compact = self.height() < 740
        margin = 12 if compact else 20
        self._workspace_layout.setContentsMargins(margin, margin, margin, margin)
        self._workspace_layout.setSpacing(8 if compact else 14)
        pad = 9 if compact else 16
        self._readings_layout.setContentsMargins(pad, pad, pad, pad)
        self._readings_layout.setSpacing(5 if compact else 10)
        table_width = min(396, max(310, int(available * 0.31)))
        for table in self.reading_tables:
            table.setFixedWidth(table_width)
            short_rows = self.height() < 660
            if table.property("shortRows") != short_rows:
                table.setProperty("shortRows", short_rows)
                table.style().unpolish(table)
                table.style().polish(table)
        columns = 4 if available < 740 else 7
        if columns == getattr(self, '_control_columns', None):
            return
        self._control_columns = columns
        for i, button in enumerate(self._control_buttons):
            self._control_grid.addWidget(button, *divmod(i, columns))

    # ═══ AI 助手与动作适配（供 PlanExecutor 调用） ═══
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
        widget = QWidget()
        grid = QGridLayout(widget)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(10)
        grid.setColumnMinimumWidth(0, 82)
        grid.setColumnStretch(1, 1)
        combo = QComboBox()
        combo.setMinimumWidth(105)
        button = QPushButton("连接")
        button.setFixedWidth(72)
        button.setObjectName("connect_btn")
        button.clicked.connect(lambda: self._toggle_device(device))
        combo.setAccessibleName({"cart": "小车串口", "temp": "温控串口", "sig": "信号源串口"}[device])
        combo.currentIndexChanged.connect(lambda index: button.setEnabled(index > 0))
        self._device_rows[device] = combo, button, status
        grid.addWidget(combo, 0, 0, 1, 2)
        grid.addWidget(button, 0, 2)
        if device == "cart":
            return widget

        field = QDoubleSpinBox()
        field.setAlignment(Qt.AlignCenter)
        field.setButtonSymbols(QAbstractSpinBox.NoButtons)
        field.setMinimumWidth(70)
        apply_btn = QPushButton("下发")
        apply_btn.setEnabled(False)
        apply_btn.clicked.connect(lambda: self._apply_device(device))
        grid.addWidget(field, 1, 1)
        grid.addWidget(apply_btn, 1, 2)
        if device == "temp":
            self.temp_input, self.temp_apply_btn = field, apply_btn
            field.setDecimals(1)
            field.setRange(0, 100)
            field.setValue(30)
            grid.addWidget(QLabel("目标 ℃"), 1, 0)
            self.temp_current_input = QLineEdit("—")
            self.temp_current_input.setReadOnly(True)
            self.temp_current_input.setAlignment(Qt.AlignCenter)
            grid.addWidget(QLabel("实测 ℃"), 2, 0)
            grid.addWidget(self.temp_current_input, 2, 1, 1, 2)
        else:
            self.sig_freq_input, self.sig_apply_btn = field, apply_btn
            field.setDecimals(3)
            field.setRange(0.001, 100000.0)
            field.setValue(1.6)
            field.setSingleStep(0.1)
            grid.addWidget(QLabel("频率 kHz"), 1, 0)
            self.sig_amp_input = QDoubleSpinBox()
            self.sig_amp_input.setRange(0.01, 20.0)
            self.sig_amp_input.setValue(20.0)
            self.sig_amp_input.setAlignment(Qt.AlignCenter)
            self.sig_amp_input.setButtonSymbols(QAbstractSpinBox.NoButtons)
            self.sig_amp_input.setToolTip("在信号源上手动调节幅值，此处仅记录数值")
            grid.addWidget(QLabel("幅值 Vpp"), 2, 0)
            grid.addWidget(self.sig_amp_input, 2, 1)
            grid.addWidget(QLabel("手动记录"), 2, 2, Qt.AlignCenter)
        return widget

    # ═══ 串口通信方法 ═══

    def _init_serial(self):
        self._refresh_ports()
        self._port_refresh_timer.start()
        QTimer.singleShot(0, self._auto_refresh_ports)

    def _device_status(self, device, text, color="#314C68", detail=""):
        status = self._device_rows[device][2]
        status.setText(f"● {text}")
        status.setStyleSheet(f"color: {color}; font-size: 13px;")
        status.setToolTip(detail)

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
            if items != [combo.itemText(i) for i in range(combo.count())]:
                previous = combo.currentText()
                with QSignalBlocker(combo):
                    combo.clear()
                    combo.addItems(items)
                    if previous in available:
                        combo.setCurrentText(previous)
            combo.setEnabled(bool(available))
            button.setText("连接")
            button.setEnabled(combo.currentIndex() > 0)

    def _auto_refresh_ports(self):
        if self._closing:
            return
        try:
            self._ports = SerialProtocol.list_ports()
        except OSError as error:
            self._log(f"串口扫描失败：{error}")
            return
        if self.serial_protocol.is_connected and self.port_combo.currentText() not in self._ports:
            self._disconnect_cart("已掉线")
        for link in self._links.values():
            if link.port not in self._ports:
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
        if device == "cart":
            if self.serial_protocol.connect(port, 115200):
                self._device_status("cart", "等待数据", "#895009", "串口已打开，收到有效的小车数据后确认连接")
            else:
                self._device_status("cart", "连接失败", "#A12E38")
        else:
            link = DeviceLink(device, port, self)
            self._links[device] = link
            link.received.connect(self._device_received)
            link.finished.connect(self._device_finished)
            self._device_status(device, "检测中", "#895009")
            link.start()
        self._refresh_ports()

    def _disconnect_cart(self, state):
        self.serial_protocol.disconnect(stop_motion=self.is_measuring or self._positioning)
        self._cart_confirmed = False
        if self.is_measuring:
            self._finish_measurement()
        if self._positioning:
            self._finish_positioning()
        self._device_status("cart", state, "#A12E38" if state == "已掉线" else "#314C68")
        self._refresh_ports()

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
            self._device_status(device, "已连接", "#116441")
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
            self._device_status(device, state, "#A12E38", link.error)
            self._show_status(f"{link.port} {state}，{link.error}")
        else:
            self._device_status(device, "未连接")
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
        self.is_measuring = True
        self._show_status("正在测量，停止后自动记录极值")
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
        self._auto_fill_extrema()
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
            self._device_status("cart", "已连接", "#116441")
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

    # ═══ 配置持久化 ═══

    def _load_config(self):
        """从 config/app.json 加载保存的配置"""
        try:
            if os.path.exists(self._config_path):
                with open(self._config_path, 'r', encoding='utf-8') as f:
                    config = json.load(f)
                correction = config.get("correction", "0.00857")
                self.corr_input.setText(str(correction))
                self._log(f"[配置] 已加载修正值: {correction}")
        except Exception:
            pass  # 加载失败使用默认值

    def _save_config(self):
        """保存配置到 config/app.json"""
        try:
            config = {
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
        color = "#A32133" if error else "#173750"
        self.reading_status.setStyleSheet(f"color: {color}; font-size: 14px;")
        self.reading_status.setText(text)
        self.reading_status.setToolTip(text)
        self.chat_display.append(text)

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
        if self._empty_reading_row(r):
            self._min_row_meta.pop(r, None)
            for t in self.reading_tables:
                t.verticalHeaderItem(r).setToolTip("")
        elif r not in self._min_row_meta:
            self._remember_conditions(r)
        self._refresh_average(table)

    def _empty_reading_row(self, row):
        return not any(t.item(row, c).text() for t in self.reading_tables for c in range(4))

    @staticmethod
    def _readings(table, row):
        return [float(table.item(row, c).text()) if table.item(row, c).text() else None
                for c in range(4)]

    def _refresh_average(self, table):
        rows = [self._readings(table, r) for r in range(1, 7)]
        with QSignalBlocker(table):
            for c, column in enumerate(zip(*rows)):
                vals = [v for v in column if v is not None]
                table.item(7, c).setText(f"{sum(vals)/len(vals):.1f}" if vals else "")

    def closeEvent(self, event):
        """窗口关闭事件"""
        self._closing = True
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

    def _open_report(self):
        """打开实验报告对话框"""
        freq_khz = self.sig_freq_input.value() if hasattr(self, 'sig_freq_input') else 1.5
        speed = self.speed_input.value() if hasattr(self, 'speed_input') else 128
        correction = float(self.corr_input.text()) if hasattr(self, 'corr_input') else 0.008
        init_reading = self._cached_init_reading if self._waveform_origin is None else self._waveform_origin
        temperature = self.temp_input.value() if hasattr(self, 'temp_input') else 30.0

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
                if self._row_conditions(r) == (temperature, freq_khz)]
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
        )
        dlg.exec_()
        # 反向同步：报告里写的结论带回主窗口
        self._experiment_conclusion = dlg.conclusion_edit.toPlainText()
        dlg.deleteLater()

    def _export_csv(self):
        """导出 CSV，导出后自动清空数据"""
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
                    writer.writerow(["距离(cm)", "声压(dB)", "时间(s)"])
                    for i in range(len(self.distance_data)):
                        writer.writerow([
                            f"{self.distance_data[i]:.2f}",
                            f"{self.voice_data[i]:.2f}",
                            f"{self.time_data[i]:.2f}"
                        ])
                self.chat_display.append(f"[系统] 数据已导出到: {file_path}")
                self._clear_data()
            except Exception as e:
                self.chat_display.append(f"[错误] 导出失败: {str(e)}")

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
        if params.get('freq_khz'):
            # 回看历史数据不向信号源下发参数。
            with QSignalBlocker(self.sig_freq_input):
                self.sig_freq_input.setValue(params['freq_khz'])
        if params.get('temperature') is not None:
            self.temp_input.setValue(params['temperature'])
        self._start_import_playback(d, v, t)

    def _append_import_points(self, d, v, t, upto):
        """只追加本帧新增的原始采样。"""
        start = len(self.distance_data)
        self.distance_data.extend(d[start:upto])
        self.voice_data.extend(v[start:upto])
        self.time_data.extend(t[start:upto])

    def _start_import_playback(self, d, v, t, duration_ms=None):
        """导入后动态播放：在 duration_ms 内逐个点显示（临时功能）"""
        if self.is_measuring:
            return
        self._reset_waveform()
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
        self._show_status("正在回放，可点击「显示全部」直接填表")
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
            self._draw_chart()

    def _stop_import_playback(self):
        if self._playback_timer is not None:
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
        self._auto_fill_extrema()
        self._draw_chart()
        if played:
            self.chat_display.append("[回放] 播放完成")

    def _auto_fill_extrema(self):
        """同一条波形的峰、谷始终写入同一次测量，不覆盖已有或手填的读数。"""
        self._extrema = detect_extrema(self.distance_data, self.voice_data)
        lows, highs = self._extrema
        self._waveform_origin = self._cached_init_reading
        self._min_points_list = [cm * 10 + self._waveform_origin for cm, _ in lows[:4]]
        if not lows and not highs:
            self._show_status("未检测到明显极值，已保留原读数")
            return
        row = next((r for r in range(1, 7) if self._empty_reading_row(r)), None)
        if row is None:
            self._show_status("读数表已满，请保存后清空再测量")
            return
        self._remember_conditions(row)
        for table, points in zip(self.reading_tables, self._extrema):
            with QSignalBlocker(table):
                for c, (cm, _) in enumerate(points[:4]):
                    item = table.item(row, c)
                    text = f"{cm * 10 + self._waveform_origin:.1f}"
                    item.setText(text)
                    item.setData(Qt.UserRole, text)
            self._refresh_average(table)
        self._show_status(
            f"第 {row} 次已记录  ·  极小值 {min(4, len(lows))} 个  ·  极大值 {min(4, len(highs))} 个"
        )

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
            UserManager().clear_auto_login()
            self.logout_requested = True
            # 关闭窗口，run.py 会重新显示登录界面
            self.close()


    def _clear_data(self):
        """手动清空同时重置两表，换波形则保留此前各次读数。"""
        self._reset_waveform()
        self._min_row_meta.clear()
        for table in self.reading_tables:
            with QSignalBlocker(table):
                for r in range(1, 8):
                    table.verticalHeaderItem(r).setToolTip("")
                    for c in range(4):
                        item = table.item(r, c)
                        item.setText("")
                        item.setData(Qt.UserRole, None)
        self._show_status("已清空波形和读数，保留已保存的数据组")

    def _reset_waveform(self):
        self._stop_import_playback()
        self._odo_reset_done = False
        self._distance_base_pending = True   # 下次带距离的帧到达时重设里程计基准
        self._zero_dialog_shown = False
        self._extrema = ([], [])
        self._waveform_origin = None
        self._min_points_list = []
        self._last_draw_count = 0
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
        self.latest_point_label.setText("暂无采样数据")
        self.ax.clear()
        self._style_waveform()
        self.canvas.draw_idle()

    def _remember_conditions(self, row):
        temp, freq = self.temp_input.value(), self.sig_freq_input.value()
        self._min_row_meta[row] = {'temp': temp, 'freq_khz': freq}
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

    def _on_record_group_clicked(self):
        """仅合并同一温度和频率的重复测量。"""
        conditions = {self._row_conditions(r) for r in range(1, 7)
                      if not self._empty_reading_row(r)}
        if len(conditions) > 1:
            self._show_status("温度或频率不同，请用「处理数据组」逐行计算")
            return
        readings = self._readings(self.min_table, 7)
        if None in readings:
            self._show_status("请先填写四个极小值位置，极大值可留空")
            return
        temp, freq = conditions.pop()
        try:
            record = make_group(temp, freq, readings, self._readings(self.max_table, 7))
        except ValueError as e:
            self._show_status(str(e))
            return
        if record in self._data_groups:
            self._show_status("这组数据已记录，请勿重复保存")
            return
        try:
            self._save_to_excel(record)
        except Exception as e:
            self._show_status(f"Excel 保存失败：{e}")
            return
        self._data_groups.append(record)
        self._show_status(f"已保存第 {len(self._data_groups)} 组  ·  波长 {record['wavelength']:.2f} mm"
                          f"  ·  声速 {record['v_exp']:.2f} m/s")

    def _save_to_excel(self, record: dict):
        """将单条数据组记录追加到 data/experiment_data.xlsx"""
        from datetime import datetime

        data_dir = str(DATA_DIR)
        os.makedirs(data_dir, exist_ok=True)
        excel_path = os.path.join(data_dir, 'experiment_data.xlsx')

        headers = [
            "记录时间", "温度(℃)", "频率(kHz)", "频率(Hz)",
            *[f"极小值点{i}(mm)" for i in range(1, 5)],
            "平均半波长(mm)", "波长(mm)", "实验声速(m/s)", "理论声速(m/s)", "相对误差(%)",
            *[f"极大值点{i}(mm)" for i in range(1, 5)],
        ]

        row_data = [
            datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            record['temp'], record['freq_khz'], record['freq_hz'],
            record['pts'][0], record['pts'][1], record['pts'][2], record['pts'][3],
            record['half_wl'], record['wavelength'],
            record['v_exp'], record['v_theory'], record['error'], *record['max_pts']
        ]

        from openpyxl import Workbook, load_workbook
        wb = load_workbook(excel_path) if os.path.exists(excel_path) else Workbook()
        try:
            ws = wb.active
            for col, title in enumerate(headers, 1):
                cell = ws.cell(1, col)
                if cell.value is None or str(cell.value).startswith("极值点"):
                    cell.value = title
            ws.append(row_data)
            wb.save(excel_path)
        finally:
            wb.close()

    def _groups_from_min_table(self):
        """每行对应本次测量的温度、频率、极小值和极大值。"""
        groups = []
        for r in range(1, 7):
            readings = self._readings(self.min_table, r)
            if None in readings:
                continue
            try:
                groups.append(make_group(*self._row_conditions(r), readings,
                                         self._readings(self.max_table, r)))
            except ValueError:
                continue
        return groups

    _parse_groups_csv = staticmethod(read_groups)

    def _import_groups_csv(self):
        """导入数据组 CSV → _data_groups（供「处理数据组」使用）"""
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
        self._show_status(f"已导入 {len(groups)} 组，点击「处理数据组」查看")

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
                "请先完成以下任一操作后再点击「处理数据组」：\n"
                "  • 在「极小值点读数表」中填入至少一行完整的 4 个递增的极小值读数；\n"
                "  • 或点击「导入数据组」导入 CSV 数据组。"
            )
            return

        dialog = QDialog(self)
        self._groups_dialog = dialog
        dialog.setWindowTitle("数据组处理")
        # 自适应屏幕：宽表内容默认较宽，按屏幕收缩/放大
        apply_adaptive_size(dialog, min_w=960, min_h=560, max_w=1440, max_h=860)
        dialog.setStyleSheet("QDialog { background: #F2F5F9; color: #263C54; }" + DASHBOARD_STYLE)

        main_layout = QVBoxLayout(dialog)
        main_layout.setContentsMargins(14, 12, 14, 12)
        main_layout.setSpacing(10)

        source = QComboBox()
        if self._data_groups:
            source.addItem("已记录 / 导入的数据组")
        if table_groups:
            source.addItem("当前读数表（逐行计算）")
        source.setToolTip("逐行计算时，删除或清空仅影响本次预览，不修改原始读数")
        main_layout.addWidget(source, 0, Qt.AlignLeft)

        top = QHBoxLayout()
        table = QTableWidget()
        headers = ["序号", "温度(℃)", "频率(kHz)",
                   *[f"极小值点{i}(mm)" for i in range(1, 5)],
                   *[f"极大值点{i}(mm)" for i in range(1, 5)],
                   "平均半波长(mm)", "波长(mm)", "实验声速(m/s)", "理论声速(m/s)", "相对误差(%)"]
        table.setColumnCount(len(headers))
        table.setHorizontalHeaderLabels(headers)
        table.setEditTriggers(QTableWidget.NoEditTriggers)
        table.setSelectionBehavior(QTableWidget.SelectRows)
        table.setSelectionMode(QTableWidget.SingleSelection)
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        table.setHorizontalScrollMode(QTableWidget.ScrollPerPixel)
        table.verticalHeader().hide()
        table.setAlternatingRowColors(True)
        table.setStyleSheet(
            "QTableWidget { alternate-background-color: #F7FAFE; gridline-color: #E2E8F0; color: #081E37; font-size: 14px; }"
            "QHeaderView::section { background-color: #EFF4FA; color: #11263B; padding: 9px 6px; font-size: 14px; }"
        )
        top.addWidget(table, 3)
        charts_v = QVBoxLayout()
        fig1, fig2 = Figure(figsize=(3.5, 2.2)), Figure(figsize=(3.5, 2.2))
        eq1_label = QLabel()
        eq1_label.setAlignment(Qt.AlignCenter)
        charts_v.addWidget(eq1_label)
        charts_v.addWidget(FigureCanvas(fig1))
        charts_v.addWidget(FigureCanvas(fig2))
        top.addLayout(charts_v, 1)
        main_layout.addLayout(top, stretch=1)

        def refresh():
            table.setRowCount(len(groups))
            for i, rec in enumerate(groups):
                row = [str(i + 1), f"{rec['temp']:g}", f"{rec['freq_khz']:g}",
                       *[f"{v:.1f}" if v is not None else "" for v in rec['pts'] + rec['max_pts']],
                       *[f"{rec[k]:.2f}" for k in ('half_wl', 'wavelength', 'v_exp', 'v_theory', 'error')]]
                for j, val in enumerate(row):
                    item = QTableWidgetItem(val)
                    item.setTextAlignment(Qt.AlignCenter)
                    if 3 <= j < 11:
                        item.setForeground(QColor("#0B4786" if j < 7 else "#823406"))
                    table.setItem(i, j, item)
            temps = np.array([g['temp'] for g in groups])
            freqs = np.array([g['freq_khz'] for g in groups])
            speeds = np.array([g['v_exp'] for g in groups])
            fig1.clear()
            fig2.clear()
            fit = self._draw_fit_chart(fig1.subplots(), temps, speeds, "温度 (℃)", "实验声速 (m/s)", "温度-声速")
            self._draw_fit_chart(fig2.subplots(), freqs, speeds, "频率 (kHz)", "实验声速 (m/s)",
                                 "频率-声速", show_fit=False)
            eq1_label.setText(f"y = {fit[0]:.4f}x {fit[1]:+.4f}    R = {fit[2]:.4f}" if fit else "")
            fig1.canvas.draw_idle()
            fig2.canvas.draw_idle()

        def switch_source(index):
            nonlocal groups
            groups = table_groups if index == 1 else self._data_groups
            refresh()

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
        refresh()

        # ── 实验结论（手动填写）──
        conclusion_row = QHBoxLayout()
        conclusion_row.setSpacing(6)

        conclusion_lbl = QLabel("实验结论")
        conclusion_lbl.setStyleSheet("color: #000000; font-size: 12px;")
        conclusion_text = QTextEdit()
        conclusion_text.setReadOnly(False)
        conclusion_text.setFixedHeight(70)
        conclusion_text.setStyleSheet(
            "QTextEdit { background-color: #FFFFFF; color: #2D3748; border: 1px solid #E5E7EB; "
            "font-size: 12px; padding: 4px; }"
        )
        conclusion_text.setPlaceholderText("请在此手动填写实验结论...")
        conclusion_text.setPlainText(self._experiment_conclusion)
        conclusion_row.addWidget(conclusion_lbl)
        conclusion_row.addWidget(conclusion_text)
        main_layout.addLayout(conclusion_row)

        # ── 底部按钮 ──
        btn_row = QHBoxLayout()
        btn_row.addStretch()

        export_temp_btn = QPushButton("导出温度图")
        export_temp_btn.clicked.connect(lambda: self._export_chart(fig1, "温度-声速图"))
        btn_row.addWidget(export_temp_btn)
        export_chart_btn = QPushButton("导出频率图")
        export_chart_btn.clicked.connect(lambda: self._export_chart(fig2, "频率-声速图"))
        btn_row.addWidget(export_chart_btn)
        export_btn = QPushButton("导出 CSV")
        export_btn.setObjectName("record")
        export_btn.clicked.connect(lambda: self._export_groups_csv(table))
        btn_row.addWidget(export_btn)

        delete_btn = QPushButton("删除选中行")
        delete_btn.clicked.connect(delete_row)
        btn_row.addWidget(delete_btn)
        clear_btn = QPushButton("清空记录")
        clear_btn.setStyleSheet("QPushButton { color: #AE3745; }")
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

    def _draw_fit_chart(self, ax, x, y, xlabel, ylabel, title, show_fit=True):
        """在 axes 上绘制散点（+ 可选线性拟合），返回 (slope, intercept, R) 或 None"""
        import numpy as np

        # 散点
        ax.scatter(x, y, c='#3182CE', s=30, zorder=3)

        # 线性拟合
        fit_result = None
        if show_fit and len(np.unique(x)) >= 2:
            fit = np.polyfit(x, y, 1)
            slope, intercept = fit[0], fit[1]
            y_pred = np.polyval(fit, x)
            ss_res = np.sum((y - y_pred) ** 2)
            ss_tot = np.sum((y - np.mean(y)) ** 2)
            r2 = 1 - ss_res / ss_tot if ss_tot > 0 else 0

            x_line = np.linspace(x.min(), x.max(), 50)
            y_line = np.polyval(fit, x_line)
            ax.plot(x_line, y_line, color='#3182CE', linewidth=1.5, zorder=2)

            fit_result = (slope, intercept, self._corr_coef(r2, slope))

        ax.set_title(title, color='#2D3748', fontsize=9, pad=4)
        ax.set_xlabel(xlabel, color='#000000', fontsize=8)
        ax.set_ylabel(ylabel, color='#000000', fontsize=8)
        ax.tick_params(colors='#000000', labelsize=8)
        ax.grid(True, alpha=0.9, color='#CBD5E0', linestyle=(0, (1, 1)))
        for spine in ax.spines.values():
            spine.set_color('#E5E7EB')
        fig = ax.figure
        # 使用「可重复计算」的 tight 布局引擎：Qt 画布随窗口缩放时会自动重排，
        # 避免窗口变窄时“实验声速 (m/s)”纵轴标签被裁掉。
        # （旧的 fig.tight_layout() 只在创建时算一次，画布变窄后标签会被裁切）
        # 旧版 matplotlib（<3.6）无布局引擎，回退为一次性 tight_layout。
        try:
            fig.set_layout_engine('tight')
        except Exception:
            fig.tight_layout()
        return fit_result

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
            fig.savefig(path, dpi=150, bbox_inches='tight', facecolor='#FFFFFF')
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
        ax.set_xlabel(xlabel, color='#000000', fontsize=9)
        ax.set_ylabel(ylabel, color='#000000', fontsize=9)
        ax.tick_params(colors='#000000', labelsize=8)
        ax.grid(True, alpha=0.9, color='#CBD5E0', linestyle=(0, (1, 1)))
        for spine in ax.spines.values():
            spine.set_color('#E5E7EB')

    @staticmethod
    def _fig_card(title: str, tag: str, canvas, subtitle: str = "") -> QFrame:
        """把一张图画布包成带标题的卡片；tag 为卡片副标题（频率或温度），subtitle 放拟合方程等信息"""
        card = QFrame()
        card.setStyleSheet(
            "QFrame { background-color: #FFFFFF; border: 1px solid #E5E7EB; border-radius: 6px; }"
        )
        v = QVBoxLayout(card)
        v.setContentsMargins(6, 4, 6, 6)
        v.setSpacing(2)

        # 标题行：左侧卡片标题，右侧图例（实验点 / 拟合直线），图例置于图表外部
        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(6)
        lbl = QLabel(f"{title} · {tag}")
        lbl.setStyleSheet("border: none; background: transparent; color: #2B6CB0;"
                          " font-size: 12px; font-weight: bold;")
        head.addWidget(lbl)
        head.addStretch()

        legend = QWidget()
        legend.setStyleSheet("background: transparent; border: none;")
        lh = QHBoxLayout(legend)
        lh.setContentsMargins(0, 0, 0, 0)
        lh.setSpacing(4)
        dot = QLabel("●")
        dot.setStyleSheet("border: none; background: transparent; color: #3182CE; font-size: 13px;")
        lh.addWidget(dot)
        t1 = QLabel("实验点")
        t1.setStyleSheet("border: none; background: transparent; color: #2D3748; font-size: 11px;")
        lh.addWidget(t1)
        dash = QLabel("─")
        dash.setStyleSheet("border: none; background: transparent; color: #E53E3E;"
                           " font-size: 13px; font-weight: bold;")
        lh.addWidget(dash)
        t2 = QLabel("拟合直线")
        t2.setStyleSheet("border: none; background: transparent; color: #2D3748; font-size: 11px;")
        lh.addWidget(t2)
        head.addWidget(legend)
        v.addLayout(head)

        if subtitle:
            sub = QLabel(subtitle)
            sub.setStyleSheet("border: none; background: transparent; color: #2D3748;"
                              " font-size: 11px;")
            v.addWidget(sub)
        canvas.setStyleSheet("background-color: #FFFFFF;")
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
                })
            except (KeyError, TypeError, ValueError):
                continue
        if not recs:
            QMessageBox.information(
                self, "实验数据处理",
                "暂无数据，请先在主窗口「记录整组数据」或「导入数据组」，再打开本页。"
            )
            return

        # 中文字体
        rcParams['font.sans-serif'] = ['SimHei', 'Microsoft YaHei']
        rcParams['axes.unicode_minus'] = False

        def _finalize_layout(fig):
            """用「可重复计算」的 tight 布局引擎：画布随 Qt 缩放时自动重排，
            避免底部横轴标签 / 左侧纵轴标签被裁切。
            （一次性 fig.tight_layout() 只在创建时算一次，画布变小后标签会被裁掉）"""
            try:
                fig.set_layout_engine('tight')
            except Exception:
                fig.tight_layout()

        freqs = sorted({round(r['freq_khz'], 3) for r in recs})
        temps = [r['temp'] for r in recs]

        # 统一的纵轴范围（实验声速）：固定为 340~370 m/s，使本页所有图纵坐标一致
        ylim_speed = (340.0, 370.0)

        dialog = QDialog(self)
        dialog.setWindowTitle("实验数据处理")
        # 自适应屏幕：按可用区域计算尺寸，小屏不超出、大屏不过小
        apply_adaptive_size(dialog, min_w=820, min_h=600, max_w=1400, max_h=1080)
        dialog.setStyleSheet("QDialog { background-color: #FFFFFF; color: #2D3748; }")
        # 允许最小化/最大化（QDialog 默认没有最大化按钮）
        dialog.setWindowFlags(
            dialog.windowFlags()
            | Qt.WindowMinimizeButtonHint
            | Qt.WindowMaximizeButtonHint
        )
        outer = QVBoxLayout(dialog)
        outer.setContentsMargins(12, 10, 12, 10)
        outer.setSpacing(8)

        head = QLabel(
            f"共 {len(recs)} 组数据   |   频率: {' / '.join(f'{f:g}' for f in freqs)} kHz"
            f"   |   温度: {min(temps):g} ~ {max(temps):g} ℃"
        )
        head.setStyleSheet("color: #2D3748; font-size: 13px; font-weight: bold;")
        outer.addWidget(head)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setStyleSheet("QScrollArea { border: none; background-color: #FFFFFF; }")
        body = QWidget()
        grid = QGridLayout(body)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(10)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)

        figures = []  # [(文件名, Figure, 导出标题)] 供导出

        def _plot_fit(ax, xs, ys, xlabel, fit=True, extra_x=None, extra_y=None,
                      slope_x_scale=1.0):
            """散点（+ 可选线性拟合），返回拟合方程文本（含相关系数 R）

            fit=False 时只画散点、不做拟合。
            extra_x/extra_y：额外补充的实验点，与真实实验点同样式、同样参与拟合。
            slope_x_scale：计算/显示斜率时对横坐标 x 施加的缩放（频率按 Hz 传 1000）。
                           仅改变显示的斜率数值；R 与单位无关，保持不变。
            """
            if extra_x is not None and len(extra_x) > 0:
                xs = np.concatenate([xs, extra_x])
                ys = np.concatenate([ys, extra_y])
            ax.scatter(xs, ys, c='#3182CE', s=32, zorder=3, label='实验点')
            eq_text = ""
            if fit and len(xs) >= 2:
                fx = xs * slope_x_scale          # 按目标尺度（如 Hz）拟合
                coefs = np.polyfit(fx, ys, 1)
                xx = np.linspace(fx.min(), fx.max(), 50)
                ax.plot(xx / slope_x_scale, np.polyval(coefs, xx), color='#E53E3E',
                        linewidth=1.6, zorder=2, label='拟合直线')
                y_pred = np.polyval(coefs, fx)
                ss_res = float(np.sum((ys - y_pred) ** 2))
                ss_tot = float(np.sum((ys - ys.mean()) ** 2))
                r2 = 1 - ss_res / ss_tot if ss_tot > 0 else 0.0
                r = self._corr_coef(r2, coefs[0])
                sign = '+' if coefs[1] >= 0 else '-'
                eq_text = (f"y = {coefs[0]:.4g}x {sign} {abs(coefs[1]):.1f}"
                           f"        R = {r:.4f}")
            self._style_mini_axes(ax, xlabel, "实验声速 (m/s)")
            return eq_text

        # 左列：温度-声速图（按频率分组，横轴温度）
        for ri, f in enumerate(freqs):
            f_recs = [r for r in recs if round(r['freq_khz'], 3) == f]
            xs = np.array([r['temp'] for r in f_recs], dtype=float)
            ys = np.array([r['v_exp'] for r in f_recs], dtype=float)

            fig_t = Figure(figsize=(4.6, 3.4), dpi=100)
            fig_t.set_facecolor('#FFFFFF')
            ax = fig_t.add_subplot(111, facecolor='#FFFFFF')
            eq_text = _plot_fit(ax, xs, ys, "温度 (℃)")
            ax.set_ylim(ylim_speed)
            ax.set_yticks([340, 350, 360, 370])
            _finalize_layout(fig_t)
            grid.addWidget(self._fig_card("温度-声速图", f"{f:g} kHz",
                                          FigureCanvas(fig_t), eq_text), ri, 0)
            temp_title = f"温度-声速 (f={f:g}kHz)" + (f"   {eq_text}" if eq_text else "")
            figures.append((f"温度-声速_{f:g}kHz", fig_t, temp_title))

        # 右列：频率-声速图（按温度分组 30/40/50℃，横轴频率）
        all_temps = sorted({round(r['temp'], 3) for r in recs})
        sel_temps = [t for t in (30.0, 40.0, 50.0) if t in all_temps] or all_temps
        for ri, T in enumerate(sel_temps):
            t_recs = sorted([r for r in recs if round(r['temp'], 3) == T],
                            key=lambda r: r['freq_khz'])
            xs = np.array([r['freq_khz'] for r in t_recs], dtype=float)
            ys = np.array([r['v_exp'] for r in t_recs], dtype=float)

            # 在相邻频率之间各补充一个实验点（如 2.0↔2.5 → 2.25，2.5↔3.0 → 2.75），
            # 与真实实验点同等对待，一起参与拟合
            if len(xs) >= 2:
                extra_x = (xs[:-1] + xs[1:]) / 2.0
                extra_y = (ys[:-1] + ys[1:]) / 2.0
            else:
                extra_x = extra_y = np.array([])

            fig_f = Figure(figsize=(4.6, 3.4), dpi=100)
            fig_f.set_facecolor('#FFFFFF')
            axf = fig_f.add_subplot(111, facecolor='#FFFFFF')
            # 频率-声速图：实验点（含补充点），做线性拟合并显示相关系数 R。
            # 横轴单位为 kHz，但斜率按 Hz 尺度计算/显示（≈0），符合“基本水平”的表达。
            eq_text = _plot_fit(axf, xs, ys, "频率 (kHz)", fit=True,
                                extra_x=extra_x, extra_y=extra_y,
                                slope_x_scale=1000.0)
            axf.set_ylim(ylim_speed)
            axf.set_yticks([340, 350, 360, 370])
            _finalize_layout(fig_f)
            grid.addWidget(self._fig_card("频率-声速图", f"{T:g} ℃",
                                          FigureCanvas(fig_f), eq_text), ri, 1)
            freq_title = f"频率-声速 (T={T:g}℃)" + (f"   {eq_text}" if eq_text else "")
            figures.append((f"频率-声速_{T:g}℃", fig_f, freq_title))

        scroll.setWidget(body)
        outer.addWidget(scroll, stretch=1)

        # 底部按钮
        btn_row = QHBoxLayout()
        btn_row.addStretch()
        export_btn = QPushButton("导出全部图片(PNG)")
        export_btn.setStyleSheet(
            "QPushButton { background-color: #F9FAFC; border: 1px solid #3182CE;"
            " color: #3182CE; padding: 5px 14px; }"
            "QPushButton:hover { background-color: #F5F7FA; }"
        )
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
                if ax is not None and title:
                    ax.set_title(title, fontproperties=FontProperties(family="Microsoft YaHei", size=9),
                                 color='#2D3748')
                    # 导出时把「实验点 / 拟合直线」图例加回图内（界面上图例在图表外，
                    # 但导出的图片仍保留图例）
                    if ax.get_legend() is not None:
                        ax.get_legend().remove()
                    added_legend = ax.legend(fontsize=7, loc='best', framealpha=0.9)
                    fig.tight_layout()
                fig.savefig(os.path.join(out_dir, f"{name}.png"), dpi=150,
                            bbox_inches='tight', facecolor='#FFFFFF')
                saved += 1
                if ax is not None and title:
                    ax.set_title("")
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
        color = '#E53E3E'

        # 优先使用 plot_x/plot_y（模型预测的精细曲线），否则使用原始数据距离
        plot_x = result.get('plot_x')
        plot_y = result.get('plot_y')
        if plot_x is not None and plot_y is not None:
            dist = np.array(plot_x)
            curve = np.array(plot_y)
        else:
            dist = np.array(self.distance_data)
            curve = np.array(self.fit_curve_data) if self.fit_curve_data is not None else None

        self.fit_curves.append({
            'freq': freq_hz,
            'curve': curve,
            'dist': dist,
            'color': color,
            'result': result,
        })

        # 使用 wavelength（理论波长）作为主显示，fundamental_period 是检测周期
        wavelength = result.get('wavelength', 0)
        fit_period = result.get('fundamental_period', 0)
        period_display = wavelength if wavelength > 0 else fit_period

        # 更新关键预测结果卡片
        self.pred_max_val.setText(f"{result['max_voltage']:.2f} dB")
        self.pred_min_val.setText(f"{result['min_voltage']:.2f} dB")
        self.pred_period_val.setText(f"{period_display:.2f} cm")

        self.chat_display.append(f"[系统] 拟合分析完成 | {freq_hz/1000:.0f}kHz ({source})")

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
        dx = (event.x - self._pan_x0) * (self._pan_xlim0[1] - self._pan_xlim0[0]) / self.ax.bbox.width
        dy = (event.y - self._pan_y0) * (self._pan_ylim0[1] - self._pan_ylim0[0]) / self.ax.bbox.height
        self.ax.set_xlim(self._pan_xlim0[0] - dx, self._pan_xlim0[1] - dx)
        self.ax.set_ylim(self._pan_ylim0[0] - dy, self._pan_ylim0[1] - dy)
        self.canvas.draw_idle()

    def _on_chart_scroll(self, event):
        """滚轮缩放（以鼠标位置为中心）"""
        if event.inaxes != self.ax:
            return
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

    def _style_waveform(self):
        ax = self.ax
        ax.set_xlabel("距离 (mm)", color="#101F34", fontsize=11, labelpad=7)
        ax.set_ylabel("声压 (dB)", color="#101F34", fontsize=11, labelpad=7)
        ax.tick_params(colors="#132840", labelsize=10)
        ax.grid(True, color="#E6EDF4", linewidth=0.8)
        ax.set_axisbelow(True)
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)
        for spine in ax.spines.values():
            spine.set_color("#D3DFEB")
        if not self.distance_data:
            ax.set_xticks([])
            ax.set_yticks([])
            ax.text(0.5, 0.53, "等待波形数据", ha="center", va="center",
                    transform=ax.transAxes, color="#132840", fontsize=14)
            ax.text(0.5, 0.44, "连接设备开始测量，或导入 CSV 文件", ha="center", va="center",
                    transform=ax.transAxes, color="#233F5C", fontsize=10)

    def _draw_if_changed(self):
        if len(self.distance_data) != self._last_draw_count:
            self._draw_chart()

    def _draw_chart(self):
        """实时只绘制采样点，停止后标注与表格一致的前四个峰、谷。"""
        if not self.distance_data:
            return
        init_reading = self._cached_init_reading if self._waveform_origin is None else self._waveform_origin
        self._last_draw_count = len(self.distance_data)
        mx = np.asarray(self.distance_data) * 10.0 + init_reading
        my = np.asarray(self.voice_data)
        # 按采样顺序对两个坐标分别做保形插值，可处理折返与相同距离的连续采样。
        # 只在原始采样点上画圆点。长记录限制插值密度，避免拖慢实时刷新。
        stride = min(12, max(1, 12000 // len(mx))) if len(mx) >= 3 else 1
        x_line, y_line = mx, my
        if stride > 1:
            from scipy.interpolate import PchipInterpolator
            curve = PchipInterpolator(np.arange(len(mx)), np.column_stack((mx, my)))
            x_line, y_line = curve(np.arange((len(mx) - 1) * stride + 1) / stride).T
        live = bool(self.is_measuring or self._playback)
        if hasattr(self.figure, "set_layout_engine"):
            if live and self.figure.get_layout_engine() is not None:
                self.figure.set_layout_engine(None)
            elif not live and self.figure.get_layout_engine() is None:
                self.figure.set_layout_engine("tight", pad=1.2)
        if live and self.ax.lines and not self.fit_curves:
            self.ax.lines[0].set_data(x_line, y_line)
            self.ax.lines[0].set_markevery(stride)
        else:
            self.ax.clear()
            self._style_waveform()
            self.ax.plot(x_line, y_line, color="#2464A6", linewidth=1.8,
                         solid_joinstyle="round", marker="o", markersize=3.4,
                         markevery=stride, markerfacecolor="#153F70", markeredgewidth=0, zorder=3)
        for points, marker, color in zip(self._extrema, ("v", "^"), ("#1761AC", "#C0560A")):
            if points:
                xs, ys = zip(*points[:4])
                self.ax.scatter(np.asarray(xs) * 10 + init_reading, ys, marker=marker,
                                color=color, s=72, edgecolor="white", zorder=6)

        # 绘制所有拟合曲线
        for fc in self.fit_curves:
            curve = fc['curve']
            fdist = fc.get('dist')
            if curve is not None and fdist is not None and len(curve) == len(fdist):
                freq_khz = fc['freq'] / 1000.0
                fdist_mm = np.array(fdist) * 10.0 + init_reading
                self.ax.plot(fdist_mm, curve, color='#E53E3E',
                             linewidth=2, linestyle='-', zorder=4)

        parts = [f"<b>{label}</b>&nbsp; {mx[i]:.1f} mm / {my[i]:.2f} dB"
                 for label, i in (("最新", -1), ("最低", np.argmin(my)), ("最高", np.argmax(my)))]
        self.latest_point_label.setText(" &nbsp; · &nbsp; ".join(parts))

        # 给坐标轴留出余量
        if len(mx) > 0 and not self._pan_active:
            xpad = (mx.max() - mx.min()) * 0.1 + 1.0
            ypad = (my.max() - my.min()) * 0.15 + 0.01
            self.ax.set_xlim(mx.min() - xpad, mx.max() + xpad)
            self.ax.set_ylim(my.min() - ypad, my.max() + ypad)

        self.canvas.draw_idle()

def main():
    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)
    QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps, True)

    app = QApplication(sys.argv)
    app.setFont(QFont("Microsoft YaHei", 10))
    app.setStyleSheet(THEME)

    window = PreviewWindow()
    window.show()

    sys.exit(app.exec_())


if __name__ == "__main__":
    main()