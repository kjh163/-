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
from PyQt5.QtCore import Qt, QSize, pyqtSignal, QTimer
from PyQt5.QtGui import QFont, QColor, QKeySequence
from matplotlib.backends.backend_qt5agg import FigureCanvasQTAgg as FigureCanvas
from matplotlib.figure import Figure
import matplotlib.pyplot as plt

from .fitting_thread import FittingThread
from .serial_protocol import SerialProtocol
from .signal_generator import SignalGenerator
from waveform_model.manager import WaveformModelManager
from waveform_model.ui import WaveformModelUI
from .theme import THEME, btn_style, card_qss, lbl_qss, val_qss
from .ui_utils import apply_adaptive_size, adaptive_size
from experiment_report.ui import ExperimentReportDialog

# 导入数据后动态播放时长(ms)：在此时长内逐个点显示；设为 0 则关闭，直接全部显示（临时功能）
IMPORT_PLAYBACK_MS = 12000
# 演示：改变目标温度后，当前温度平滑逼近目标值的时长(ms)
TEMP_RAMP_MS = 10000
# 演示：点「前进」时自动读取并回放的 CSV 文件
DEMO_REPLAY_CSV = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "..", "collect", "7-60s-30t-1.5khz-20v.csv"
)
# 演示：信号调节系统默认显示为「已连接」（跳过实际扫描/连接）
SIGNAL_DEFAULT_CONNECTED = True
# 演示：信号源地址默认预填
DEFAULT_SIG_ADDR = "USB0::0x1AB1::0x0641::DG1ZA000000000::INSTR"


class PreviewWindow(QMainWindow):
    """完整功能预览窗口"""

    # 拟合信号
    fit_complete = pyqtSignal(dict)
    fit_error = pyqtSignal(str)

    # 串口信号 (voice_db: dB精度0.01, time_s: 秒精度0.01)
    serial_data_received = pyqtSignal(float, float)
    serial_error = pyqtSignal(str)

    # 信号源扫描结果 (资源列表, 错误信息)
    sig_scan_done = pyqtSignal(list, str)
    # 信号源自动连接结果 (是否成功, 信息/错误)
    sig_conn_done = pyqtSignal(bool, str)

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
        self.serial_protocol.on_error = self._on_serial_error

        # 信号发生器（RIGOL，频率/幅值控制）
        self.signal_generator = SignalGenerator()

        # 连接信号
        self.fit_complete.connect(self._handle_fit_complete)
        self.fit_error.connect(self._handle_fit_error)
        self.serial_data_received.connect(self._handle_serial_data)
        self.serial_error.connect(self._handle_serial_error)
        self.sig_scan_done.connect(self._on_sig_scan_done)
        self.sig_conn_done.connect(self._on_sig_conn_done)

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
        self._last_voice_db = None  # 上一次声压值，用于合并相同声压的点
        self._last_distance_cm = 0.0  # 最近一次距离(cm)，停测时也更新，供小车到达检测用
        self._initializing = True  # UI 初始化期间，跳过自动连接

        # 缓存高频读取的配置值（避免每次串口数据包都解析UI控件）
        self._cached_correction = 0.00857
        self._cached_init_reading = 60.0

        # 实验评分跟踪
        self._init_read_error_count = 0   # 初始读数错误次数
        self._temp_freq_records = []       # [(temp, freq_khz), ...] 每次变更记录
        self._did_refresh = False          # 是否已刷新恢复出厂设置
        self._min_point_readings = []      # 极小值点读数记录 (mm)（兼容旧逻辑）
        self._data_groups = []             # 整组数据记录 [{temp, freq, pts[4], half_wl, wl, v_exp, v_theory, error}, ...]
        self._experiment_conclusion = ""   # 实验结论（处理数据组与实验报告同步）
        self._min_row_meta = {}            # 每行极小值点读数对应的 (温度,频率)（导入时记录）
        self._last_min_fill_row = None     # 最近一次自动填入的行号(1~6)

        # 标准数据库（懒加载，首次打开报告时初始化）
        self._standards_manager = None
        self._standard_point = None
        self._groups_dialog = None       # 当前温度/频率对应的标准插值点


        # 下位机响应跟踪
        self._waiting_response = False
        self._response_timer = QTimer(self)
        self._response_timer.setSingleShot(True)
        self._response_timer.timeout.connect(self._on_response_timeout)

        # 实时图表更新定时器
        self._chart_update_timer = QTimer(self)
        self._chart_update_timer.timeout.connect(self._draw_chart)
        self._chart_update_interval = 100  # 100ms 更新一次

        # 端口自动刷新定时器（未连接时每 2 秒扫描）
        self._port_refresh_timer = QTimer(self)
        self._port_refresh_timer.timeout.connect(self._auto_refresh_ports)
        self._port_refresh_timer.setInterval(2000)

        # 信号源「改动即自动下发」防抖计时器
        self._sig_apply_timer = QTimer(self)
        self._sig_apply_timer.setSingleShot(True)
        self._sig_apply_timer.setInterval(500)
        self._sig_apply_timer.timeout.connect(self._auto_apply_signal)

        # 信号源：未连接时定期重扫（插上即自动发现/连接）；扫描/连接进行中标志
        self._sig_scan_timer = QTimer(self)
        self._sig_scan_timer.setInterval(3000)
        self._sig_scan_timer.timeout.connect(self._auto_rescan_signals)
        self._sig_scanning = False
        self._sig_connecting = False

        # 防止程序化更新端口列表时触发 currentTextChanged
        self._updating_ports = False

        # 图表增量更新缓存
        self._chart_scatter_obj = None
        self._chart_line_obj = None

        # 导入动态回放
        self._playback = None
        self._playback_timer = None

        main_widget = QWidget()
        self.setCentralWidget(main_widget)
        outer_layout = QVBoxLayout(main_widget)
        outer_layout.setContentsMargins(0, 0, 0, 0)
        outer_layout.setSpacing(0)

        # ═══ 顶部状态栏 (48px) ═══
        top_bar = QFrame()
        top_bar.setFixedHeight(48)
        top_bar.setStyleSheet("QFrame { background-color: #F5F7FA; border: none; }")
        top_bar_layout = QHBoxLayout(top_bar)
        top_bar_layout.setContentsMargins(16, 0, 16, 0)

        title_lbl = QLabel("声速测量实验上位机")
        title_lbl.setStyleSheet("color: #2D3748; font-size: 17px; font-weight: bold;")
        top_bar_layout.addWidget(title_lbl)
        top_bar_layout.addStretch()

        # 实验数据处理（独立页：温度-声速图 + 频率-声速图）
        self.data_proc_btn = QPushButton("实验数据处理")
        self.data_proc_btn.setFixedHeight(30)
        self.data_proc_btn.setStyleSheet(
            "QPushButton { background-color: #EBF8FF; border: 1px solid #3182CE;"
            " color: #2B6CB0; font-weight: bold; font-size: 13px;"
            " padding: 4px 16px; border-radius: 4px; }"
            "QPushButton:hover { background-color: #BEE3F8; }"
        )
        self.data_proc_btn.setToolTip("打开实验数据处理页：温度-声速图（按频率）/ 频率-声速图（按温度 30/40/50℃）")
        self.data_proc_btn.clicked.connect(self._open_data_processing)
        top_bar_layout.addWidget(self.data_proc_btn)

        outer_layout.addWidget(top_bar)

        # ═══ 内容区：左侧面板 + 右侧主内容 ═══
        content_layout = QHBoxLayout()
        content_layout.setContentsMargins(0, 0, 0, 0)
        content_layout.setSpacing(0)

        # ═══ 左侧面板 (280px, 色差自然分区 + 右边缘微阴影) ═══
        left_panel = QFrame()
        left_panel.setStyleSheet("QFrame { background-color: #F5F7FA; border: none; }")
        left_sidebar = QVBoxLayout(left_panel)
        left_sidebar.setContentsMargins(12, 10, 12, 8)
        left_sidebar.setSpacing(10)

        # 串口设置
        serial_section = QLabel("串口设置")
        serial_section.setStyleSheet("color: #2B6CB0; font-size: 15px; font-weight: bold; padding: 0;")
        left_sidebar.addWidget(serial_section)
        left_sidebar.addWidget(self._create_serial_panel())

        left_sidebar.addSpacing(4)
        sep1 = QFrame()
        sep1.setFixedHeight(1)
        sep1.setStyleSheet("background-color: rgba(42, 48, 58, 0.6); margin: 8px 0;")
        left_sidebar.addWidget(sep1)
        left_sidebar.addSpacing(4)

        # 温控系统
        temp_section = QLabel("温控系统")
        temp_section.setStyleSheet("color: #C53030; font-size: 15px; font-weight: bold; padding: 0;")
        left_sidebar.addWidget(temp_section)
        left_sidebar.addWidget(self._create_temperature_panel())

        left_sidebar.addSpacing(16)
        sep2 = QFrame()
        sep2.setFixedHeight(1)
        sep2.setStyleSheet("background-color: rgba(42, 48, 58, 0.6); margin: 8px 0;")
        left_sidebar.addWidget(sep2)
        left_sidebar.addSpacing(16)

        # 信号调节模块
        signal_section = QLabel("信号调节系统")
        signal_section.setStyleSheet("color: #2F855A; font-size: 15px; font-weight: bold; padding: 0;")
        left_sidebar.addWidget(signal_section)
        left_sidebar.addWidget(self._create_signal_panel())

        left_sidebar.addStretch()

        # 退出登录
        logout_btn = QPushButton("切换用户 / 退出登录")
        logout_btn.setMinimumHeight(22)
        logout_btn.setStyleSheet("""
            QPushButton {
                background: transparent;
                border: 1px solid #E5E7EB;
                border-radius: 3px;
                color: #000000;
                font-size: 11px;
                padding: 2px 4px;
            }
            QPushButton:hover { border-color: #E53E3E; color: #E53E3E; }
        """)
        logout_btn.clicked.connect(self._logout)
        left_sidebar.addWidget(logout_btn)

        left_scroll = QScrollArea()
        left_scroll.setFixedWidth(280)
        left_scroll.setWidgetResizable(True)
        left_scroll.setFrameShape(QFrame.NoFrame)
        left_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        left_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        left_scroll.setStyleSheet("QScrollArea { background-color: #F5F7FA; border: none; }")
        left_scroll.viewport().setStyleSheet("background-color: #F5F7FA;")
        left_scroll.setWidget(left_panel)
        content_layout.addWidget(left_scroll)

        # ═══ 右侧主内容区 (bg-base, 24px padding) ═══
        right_panel = QWidget()
        right_panel.setStyleSheet("QWidget { background-color: #FFFFFF; }")
        right_area = QVBoxLayout(right_panel)
        right_area.setContentsMargins(24, 16, 24, 24)
        right_area.setSpacing(8)

        # 声压曲线图标题
        self.chart_title_label = QLabel("声压-距离曲线")
        self.chart_title_label.setStyleSheet(
            "color: #333333; font-size: 13px; font-weight: bold; padding: 0;"
        )
        right_area.addWidget(self.chart_title_label)

        # 最新点坐标
        self.latest_point_label = QLabel("最新点: (----.- mm, --.-- dB)  |  最低点: (----.- mm, --.-- dB)")
        self.latest_point_label.setStyleSheet(
            "color: #000000; font-size: 12px; padding: 0 0 0 4px; font-family: 'Cascadia Code', 'Consolas', monospace;"
        )
        right_area.addWidget(self.latest_point_label)

        # 声压曲线图区 - 卡片
        chart_card = QGroupBox()
        chart_card_layout = QVBoxLayout(chart_card)
        chart_card_layout.setContentsMargins(2, 2, 2, 6)
        chart_card_layout.addWidget(self._create_chart_panel())
        right_area.addWidget(chart_card, stretch=8)

        # 参数控制条（横排）：置于声压-距离曲线图下方
        right_area.addWidget(self._create_control_bar())
        right_area.addSpacing(16)

        content_layout.addWidget(right_panel, stretch=1)
        outer_layout.addLayout(content_layout, stretch=1)

        # 波形模型管理器（创建于 chart_panel 之后，供拟合使用）
        self.waveform_model_manager = WaveformModelManager()
        self.waveform_model_ui = WaveformModelUI(self.waveform_model_manager)

        # 后台数据面板（realtime_cards / data_table 仍被代码引用，但不加入主布局）
        self._realtime_panel = self._create_realtime_panel()
        self._data_panel = self._create_data_panel()

        # 波特率默认 115200（不再显示输入框）
        from PyQt5.QtWidgets import QComboBox as _QCB
        self.baud_combo = _QCB()
        self.baud_combo.addItem("115200")

        # 配置文件路径
        self._config_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), "config", "app.json")

        # 初始化串口（必须在 UI 创建之后）
        self._init_serial()

        # 加载保存的配置（修正值）
        self._load_config()

        self._initializing = False  # UI 初始化完成，之后端口变化才触发连接

        # 启动后自动扫描一次信号源（USB/VISA 设备），之后未连接时定期重扫并自动连接
        # 演示模式（SIGNAL_DEFAULT_CONNECTED）下直接显示为已连接，不再扫描
        if not SIGNAL_DEFAULT_CONNECTED:
            QTimer.singleShot(800, self._auto_scan_signals)
            self._sig_scan_timer.start()

    def eventFilter(self, obj, event):
        """全局事件过滤：
        1) 数值框/下拉框上的滚轮不改数值，改为滚动其所在滚动区域；
        2) 点击表格外任意位置提交极小值表格编辑。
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
        # 2) 点击表格外任意位置提交极小值表格编辑
        if event.type() == QEvent.MouseButtonPress:
            if hasattr(self, 'min_table') and self.min_table.state() == QTableWidget.EditingState:
                pos = self.min_table.viewport().mapFromGlobal(event.globalPos())
                if not self.min_table.viewport().rect().contains(pos):
                    self.min_table.clearFocus()
        return super().eventFilter(obj, event)

    def _create_serial_panel(self) -> QWidget:
        """左上角串口参数区（无标题）"""
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(4, 0, 4, 0)
        layout.setSpacing(20)

        # ── 端口 + 状态 ──
        r0 = QHBoxLayout(); r0.setSpacing(6)
        port_lbl = QLabel("端口")
        port_lbl.setFixedWidth(32)
        port_lbl.setStyleSheet("color: #2B6CB0; font-size: 14px;")
        r0.addWidget(port_lbl)
        self.port_combo = QComboBox()
        self.port_combo.addItems(["COM3", "COM4", "COM6", "COM9", "COM10"])
        self.port_combo.setCurrentText("COM9")
        self.port_combo.setFixedWidth(100)
        self.port_combo.currentTextChanged.connect(self._on_port_changed)
        r0.addWidget(self.port_combo)
        self.status_label = QLabel("● 未连接")
        self.status_label.setStyleSheet("color: #000000;")
        r0.addWidget(self.status_label)
        r0.addStretch()
        layout.addLayout(r0)

        # ── 重新连接（端口正下方） ──
        r_conn = QHBoxLayout(); r_conn.setSpacing(6)
        r_conn.setContentsMargins(38, 0, 0, 0)
        self.connect_btn = QPushButton("重新连接")
        self.connect_btn.setObjectName("connect_btn")
        self.connect_btn.setFixedWidth(96)
        self.connect_btn.clicked.connect(self._toggle_connection)
        r_conn.addWidget(self.connect_btn)
        r_conn.addStretch()
        layout.addLayout(r_conn)

        # ── 修正值（隐藏，通过 run.py --correction 设置） ──
        r1 = QHBoxLayout(); r1.setSpacing(4)
        corr_lbl = QLabel("修正值")
        corr_lbl.setFixedWidth(56)
        corr_lbl.setStyleSheet("color: #2B6CB0; font-size: 14px;")
        corr_lbl.hide()
        r1.addWidget(corr_lbl)
        self.corr_input = QLineEdit("0.00857")
        self.corr_input.setFixedWidth(100)
        self.corr_input.setAlignment(Qt.AlignCenter)
        self.corr_input.editingFinished.connect(self._on_correction_changed)
        self.corr_input.hide()
        r1.addWidget(self.corr_input)
        r1.addStretch()
        layout.addLayout(r1)

        layout.addSpacing(6)

        # ── 初始读数 ──
        r2 = QHBoxLayout(); r2.setSpacing(4)
        init_lbl = QLabel("初始读数(mm)")
        init_lbl.setStyleSheet("color: #2B6CB0; font-size: 14px;")
        r2.addWidget(init_lbl)
        self.init_read_input = QLineEdit("60.0")
        self.init_read_input.setFixedWidth(100)
        self.init_read_input.setAlignment(Qt.AlignCenter)
        self.init_read_input.setToolTip("初始读数，默认 60.0mm（精度 0.1mm）")
        self.init_read_input.editingFinished.connect(self._on_init_reading_changed)
        r2.addWidget(self.init_read_input)
        r2.addStretch()
        layout.addLayout(r2)

        return widget

    def _create_chart_panel(self) -> QWidget:
        """波形图 + 右侧参数面板"""
        widget = QWidget()
        layout = QHBoxLayout(widget)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        # ── 左侧：图表 ──
        plt.rcParams['font.sans-serif'] = ['SimHei', 'Microsoft YaHei']
        plt.rcParams['axes.unicode_minus'] = False

        self.figure = Figure(figsize=(6, 4), dpi=100, facecolor='#FFFFFF')
        self.canvas = FigureCanvas(self.figure)
        self.canvas.setStyleSheet("background-color: #FFFFFF;")
        layout.addWidget(self.canvas, stretch=1)

        self.ax = self.figure.add_subplot(111, facecolor='#FFFFFF')
        self.ax.set_xlabel("距离 (mm)", color='#000000', fontsize=10, labelpad=6)
        self.ax.set_ylabel("声压 (dB)", color='#000000', fontsize=10, labelpad=6)
        # 声压标题固定在绘图区最左侧，不随刻度数字宽度变化而被挤压
        self.ax.yaxis.set_label_coords(-0.12, 0.5)
        self.ax.tick_params(colors='#000000', labelsize=9)
        self.ax.grid(True, alpha=0.9, color='#CBD5E0', linestyle=(0, (1, 1)))
        for spine in self.ax.spines.values():
            spine.set_color('#E5E7EB')

        self.figure.tight_layout(pad=1.0)
        self.ax.set_position([0.13, 0.24, 0.84, 0.70])
        self.canvas.draw()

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

        # ── 右侧面板：极小值表 + 温度调节系统 + 操作按钮 ──
        right_panel = QVBoxLayout()
        right_panel.setSpacing(4)

        # 极小值点读数
        min_lbl = QLabel("极小值点读数(mm)")
        min_lbl.setStyleSheet("color: #333333; font-size: 13px; font-weight: bold;")
        right_panel.addWidget(min_lbl)

        self.min_table = QTableWidget()
        self.min_table.setRowCount(8)   # 0=表头, 1..6=第1~6次, 7=平均值
        self.min_table.setColumnCount(4)
        self.min_table.setFixedWidth(310)
        self.min_table.setFixedHeight(322)
        self.min_table.horizontalHeader().setVisible(False)
        self.min_table.verticalHeader().setVisible(True)
        self.min_table.verticalScrollBar().setEnabled(False)
        self.min_table.horizontalScrollBar().setEnabled(False)
        self.min_table.setEditTriggers(QTableWidget.CurrentChanged)
        self.min_table.setSelectionMode(QTableWidget.NoSelection)
        self.min_table.setFocusPolicy(Qt.NoFocus)
        self.min_table.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.min_table.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.min_table.horizontalHeader().setSectionResizeMode(QHeaderView.Fixed)
        for i in range(4):
            self.min_table.setColumnWidth(i, 63)
        self.min_table.verticalHeader().setSectionResizeMode(QHeaderView.Fixed)
        self.min_table.verticalHeader().setFixedWidth(56)
        for r in range(8):
            self.min_table.setRowHeight(r, 40)
        self.min_table.setShowGrid(True)
        self.min_table.setStyleSheet(
            "QTableWidget {"
            "  background-color: #FFFFFF;"
            "  gridline-color: #E5E7EB;"
            "  color: #2D3748;"
            "  font-size: 10px;"
            "  border: 1px solid #E5E7EB;"
            "  border-radius: 6px;"
            "  outline: none;"
            "}"
            "QTableWidget::item {"
            "  border: none;"
            "  padding: 2px 1px;"
            "}"
            "QTableWidget::item:focus {"
            "  outline: none;"
            "  border: none;"
            "}"
            "QHeaderView::section {"
            "  background-color: #F5F7FA;"
            "  border: none;"
            "  border-right: 1px solid #E5E7EB;"
            "  border-bottom: 1px solid #E5E7EB;"
            "  color: #000000;"
            "  font-size: 10px;"
            "  padding: 2px 1px;"
            "}"
            "QTableWidget QLineEdit, QTableWidget QSpinBox {"
            "  font-size: 10px;"
            "  padding: 0px 2px;"
            "}"
        )
        # 行标签：第1~6次 + 平均值
        vlabels = [""] + [f"第{i}次" for i in range(1, 7)] + ["平均值"]
        for r, txt in enumerate(vlabels):
            vi = QTableWidgetItem(txt)
            vi.setTextAlignment(Qt.AlignCenter)
            self.min_table.setVerticalHeaderItem(r, vi)
        # 表头(第1~4个) + 6 行数据 + 1 行平均值
        for i in range(4):
            header_item = QTableWidgetItem(f"第{i+1}个")
            header_item.setTextAlignment(Qt.AlignCenter)
            header_item.setForeground(QColor("#000000"))
            _hf = header_item.font()
            _hf.setBold(True)
            header_item.setFont(_hf)
            header_item.setFlags(header_item.flags() & ~Qt.ItemIsEditable)
            self.min_table.setItem(0, i, header_item)
            for r in range(1, 7):
                meas_item = QTableWidgetItem("")
                meas_item.setTextAlignment(Qt.AlignCenter)
                meas_item.setForeground(QColor("#3182CE"))
                self.min_table.setItem(r, i, meas_item)
            avg_item = QTableWidgetItem("")
            avg_item.setTextAlignment(Qt.AlignCenter)
            avg_item.setForeground(QColor("#38A169"))
            _af = avg_item.font()
            _af.setBold(True)
            avg_item.setFont(_af)
            avg_item.setFlags(avg_item.flags() & ~Qt.ItemIsEditable)
            self.min_table.setItem(7, i, avg_item)
        right_panel.addWidget(self.min_table)

        # 连接信号：输入后自动保留一位小数（0.1mm 精度）
        self.min_table.itemChanged.connect(self._on_min_table_changed)

        right_panel.addSpacing(2)

        # 操作按钮
        self.record_group_btn = QPushButton("记录整组数据")
        self.record_group_btn.setFixedHeight(26)
        self.record_group_btn.setStyleSheet("""
            QPushButton {
                background-color: #F9FAFC;
                border: 1px solid #3182CE;
                color: #3182CE;
                font-weight: bold;
                font-size: 12px;
                padding: 2px 8px;
            }
            QPushButton:hover { background-color: #F5F7FA; }
        """)
        self.record_group_btn.clicked.connect(self._on_record_group_clicked)

        self.import_groups_btn = QPushButton("导入数据组")
        self.import_groups_btn.setFixedHeight(26)
        self.import_groups_btn.setStyleSheet("""
            QPushButton {
                background-color: #F9FAFC;
                border: 1px solid #3182CE;
                color: #3182CE;
                font-weight: bold;
                font-size: 12px;
                padding: 2px 8px;
            }
            QPushButton:hover { background-color: #F5F7FA; }
        """)
        self.import_groups_btn.setToolTip("从 CSV 导入数据组：列 = 温度(℃), 频率(kHz), 极值点1~4(mm)")
        self.import_groups_btn.clicked.connect(self._import_groups_csv)

        self.process_groups_btn = QPushButton("处理数据组")
        self.process_groups_btn.setFixedHeight(26)
        self.process_groups_btn.setStyleSheet("""
            QPushButton {
                background-color: #F9FAFC;
                border: 1px solid #3182CE;
                color: #3182CE;
                font-weight: bold;
                font-size: 12px;
                padding: 2px 8px;
            }
            QPushButton:hover { background-color: #F5F7FA; }
        """)
        self.process_groups_btn.clicked.connect(self._process_data_groups)

        report_btn = QPushButton("生成报告")
        report_btn.setFixedHeight(26)
        report_btn.setStyleSheet("""
            QPushButton {
                background-color: #F9FAFC;
                border: 1px solid #3182CE;
                color: #3182CE;
                font-weight: bold;
                font-size: 12px;
                padding: 2px 8px;
            }
            QPushButton:hover { background-color: #F5F7FA; }
        """)
        report_btn.clicked.connect(self._open_report)

        # 操作按钮：主按钮(记录整组数据)整行，其余三个并排一行，
        # 节省纵向空间，避免右侧面板过高而把极小值表「平均值」行压到按钮下面
        btn_grid = QGridLayout()
        btn_grid.setContentsMargins(0, 0, 0, 0)
        btn_grid.setSpacing(6)
        btn_grid.addWidget(self.record_group_btn, 0, 0, 1, 3)
        btn_grid.addWidget(self.import_groups_btn, 1, 0)
        btn_grid.addWidget(self.process_groups_btn, 1, 1)
        btn_grid.addWidget(report_btn, 1, 2)
        right_panel.addLayout(btn_grid)

        right_panel.addStretch()
        layout.addLayout(right_panel)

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
        widget = QWidget()
        bar = QHBoxLayout(widget)
        bar.setContentsMargins(0, 0, 0, 0)
        bar.setSpacing(8)

        # 速度
        spd_lbl = QLabel("速度")
        spd_lbl.setFixedWidth(28)
        bar.addWidget(spd_lbl)
        self.speed_input = QSpinBox()
        self.speed_input.setRange(0, 255)
        self.speed_input.setValue(120)
        self.speed_input.setButtonSymbols(QAbstractSpinBox.NoButtons)
        self.speed_input.setFixedHeight(28)
        self.speed_input.setFixedWidth(52)
        bar.addWidget(self.speed_input)

        # 前进
        self.dir_btn = QPushButton("前进")
        self.dir_btn.setFixedSize(104, 28)
        self.dir_btn.setStyleSheet("""
            QPushButton {
                background-color: #3182CE;
                border: none;
                color: #FFFFFF;
                font-weight: bold;
                font-size: 14px;
                padding: 2px 4px;
            }
            QPushButton:hover { background-color: #2B6CB0; }
        """)
        self.dir_btn.clicked.connect(self._toggle_direction)
        bar.addWidget(self.dir_btn)

        # 急停 / 复位
        self.estop_btn = QPushButton("急停")
        self.estop_btn.setObjectName("estop_btn")
        self.estop_btn.setFixedSize(104, 28)
        self.estop_btn.setStyleSheet("""
            QPushButton {
                background-color: #E53E3E;
                border: none;
                color: #FFFFFF;
                font-weight: bold;
            }
            QPushButton:hover { background-color: #C53030; }
        """)
        self.estop_btn.clicked.connect(self._send_estop)
        bar.addWidget(self.estop_btn)

        self.reset_btn = QPushButton("复位")
        self.reset_btn.setFixedSize(104, 28)
        self.reset_btn.clicked.connect(self._send_reset)
        bar.addWidget(self.reset_btn)

        # 开始 / 停止测量
        self.start_measure_btn = QPushButton("开始测量")
        self.start_measure_btn.setObjectName("start_measure_btn")
        self.start_measure_btn.setFixedSize(104, 28)
        self.start_measure_btn.clicked.connect(self._start_measurement)
        bar.addWidget(self.start_measure_btn)

        self.stop_measure_btn = QPushButton("停止测量")
        self.stop_measure_btn.setObjectName("stop_measure_btn")
        self.stop_measure_btn.setFixedSize(104, 28)
        self.stop_measure_btn.clicked.connect(self._stop_measurement)
        bar.addWidget(self.stop_measure_btn)

        # 清空波形图
        self.clear_data_btn = QPushButton("清空波形图")
        self.clear_data_btn.setFixedSize(104, 28)
        self.clear_data_btn.clicked.connect(self._clear_data)
        bar.addWidget(self.clear_data_btn)

        # 导入数据
        self.import_data_btn = QPushButton("导入数据")
        self.import_data_btn.setFixedSize(104, 28)
        self.import_data_btn.clicked.connect(self._import_csv)
        bar.addWidget(self.import_data_btn)

        bar.addStretch()

        # 极小值点（自动从每次测量数据中提取）
        self._min_points_list = []  # 所有极小值点位置(cm)

        # 隐藏日志控件（_log 方法仍需要）
        self.log_text = QTextEdit()
        self.log_text.setReadOnly(True)

        # 隐藏消息控件（原 AI 面板聊天区，保留以承载系统/操作日志）
        self.chat_display = QTextEdit()
        self.chat_display.setReadOnly(True)

        return widget

    def _create_temperature_panel(self) -> QWidget:
        """温控模块：目标温度 + 当前温度"""
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(20)

        # 目标值
        temp_row = QHBoxLayout(); temp_row.setSpacing(4)
        temp_lbl = QLabel("目标值(℃)")
        temp_lbl.setMinimumWidth(60)
        temp_lbl.setStyleSheet("color: #C53030; font-size: 14px;")
        temp_row.addWidget(temp_lbl)
        self.temp_input = QDoubleSpinBox()
        self.temp_input.setRange(0.0, 100.0)
        self.temp_input.setValue(30.0)
        self.temp_input.setDecimals(1)
        self.temp_input.setSingleStep(0.1)
        self.temp_input.setButtonSymbols(QAbstractSpinBox.NoButtons)
        self.temp_input.setFixedHeight(24)
        self.temp_input.setFixedWidth(58)
        temp_row.addWidget(self.temp_input)
        self.temp_apply_btn = QPushButton("确定")
        self.temp_apply_btn.setFixedSize(66, 32)
        self.temp_apply_btn.setCursor(Qt.PointingHandCursor)
        self.temp_apply_btn.setStyleSheet(
            "QPushButton { background-color: #C53030; border: none; border-radius: 5px;"
            " color: #FFFFFF; font-size: 15px; font-weight: bold; }"
            "QPushButton:hover { background-color: #9B2C2C; }"
        )
        self.temp_apply_btn.clicked.connect(self._apply_target_temp)
        temp_row.addWidget(self.temp_apply_btn)
        temp_row.addStretch()
        layout.addLayout(temp_row)

        # 当前值（显示框；暂无硬件，默认跟随目标值）
        cur_row = QHBoxLayout(); cur_row.setSpacing(4)
        cur_lbl = QLabel("当前值(℃)")
        cur_lbl.setMinimumWidth(60)
        cur_lbl.setStyleSheet("color: #C53030; font-size: 14px;")
        cur_row.addWidget(cur_lbl)
        self.temp_current_input = QLineEdit(f"{self.temp_input.value():.1f}")
        self.temp_current_input.setFixedHeight(24)
        self.temp_current_input.setFixedWidth(58)
        self.temp_current_input.setAlignment(Qt.AlignCenter)
        self.temp_current_input.setReadOnly(True)
        self.temp_current_input.setStyleSheet(
            "QLineEdit { background-color: #EEF1F5; border: 1px solid #CBD5E0; "
            "border-radius: 6px; color: #000000; }"
        )
        cur_row.addWidget(self.temp_current_input)
        cur_row.addStretch()
        layout.addLayout(cur_row)

        # 输入目标值后，点「确定」按钮（或按回车）才生效（当前值平滑逼近）
        self.temp_input.editingFinished.connect(self._apply_target_temp)
        return widget

    def _create_signal_panel(self) -> QWidget:
        """「信号调节系统」面板：连接 RIGOL 信号发生器并下发频率/幅值"""
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(20)

        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(20)
        grid.setColumnStretch(1, 1)

        def _mk_label(text):
            lb = QLabel(text)
            lb.setMinimumWidth(52)
            lb.setStyleSheet("color: #2F855A; font-size: 14px;")
            return lb

        row = 0

        # 资源地址（VISA）
        self.sig_addr_input = QLineEdit()
        self.sig_addr_input.setText(DEFAULT_SIG_ADDR)
        self.sig_addr_input.setPlaceholderText("USB0::0x1AB1::...::INSTR")
        grid.addWidget(_mk_label("地址"), row, 0)
        grid.addWidget(self.sig_addr_input, row, 1)
        row += 1

        # 频率
        grid.addWidget(_mk_label("频率(kHz)"), row, 0)
        self.sig_freq_input = QDoubleSpinBox()
        self.sig_freq_input.setRange(0.001, 100000.0)
        self.sig_freq_input.setDecimals(3)
        self.sig_freq_input.setValue(1.6)
        self.sig_freq_input.setButtonSymbols(QAbstractSpinBox.NoButtons)
        grid.addWidget(self.sig_freq_input, row, 1)
        row += 1

        # 幅值
        grid.addWidget(_mk_label("幅值(Vpp)"), row, 0)
        self.sig_amp_input = QDoubleSpinBox()
        self.sig_amp_input.setRange(0.001, 20.0)
        self.sig_amp_input.setDecimals(2)
        self.sig_amp_input.setValue(20.0)
        self.sig_amp_input.setButtonSymbols(QAbstractSpinBox.NoButtons)
        grid.addWidget(self.sig_amp_input, row, 1)
        row += 1

        layout.addLayout(grid)

        # 改变频率/幅值后，防抖自动下发到信号源
        self.sig_freq_input.valueChanged.connect(self._schedule_auto_apply)
        self.sig_amp_input.valueChanged.connect(self._schedule_auto_apply)

        # 状态（扫描 / 连接 / 下发 全自动，无手动按钮）
        self.sig_status_label = QLabel("● 已连接" if SIGNAL_DEFAULT_CONNECTED else "● 未连接")
        self.sig_status_label.setStyleSheet("color: #38A169;" if SIGNAL_DEFAULT_CONNECTED else "color: #000000;")
        layout.addWidget(self.sig_status_label)

        return widget

    def _auto_scan_signals(self):
        """启动后自动扫描一次（仅在已安装 VISA/pyvisa 时），不打扰用户"""
        if SignalGenerator.pyvisa_available():
            self._begin_scan_signal_devices()

    def _begin_scan_signal_devices(self, silent: bool = False):
        """在后台线程扫描 VISA 设备（避免阻塞 UI）"""
        if self._sig_scanning:
            return
        if not SignalGenerator.pyvisa_available():
            if not silent:
                self.chat_display.append("[信号源] 未安装 pyvisa，无法扫描（pip install pyvisa pyvisa-py）")
            return
        self._sig_scanning = True
        if not silent:
            self.chat_display.append("[信号源] 正在扫描 VISA 设备...")

        def _work():
            try:
                res = SignalGenerator.list_visa_resources()
                err = ""
            except Exception as e:
                res, err = [], str(e)
            self.sig_scan_done.emit(list(res), err)

        threading.Thread(target=_work, daemon=True).start()

    def _auto_rescan_signals(self):
        """未连接时定期重扫：插上设备即自动发现并连接"""
        if self.signal_generator.is_connected or self._sig_connecting:
            return
        if not SignalGenerator.pyvisa_available():
            return
        self._begin_scan_signal_devices(silent=True)

    def _on_sig_scan_done(self, res: list, err: str):
        """扫描结果回到主线程：填入地址，并在未连接时自动连接（优先 RIGOL）"""
        self._sig_scanning = False
        if err or not res:
            return  # 未发现设备：保持未连接，静默等待下次重扫
        rigol = [r for r in res if "0x1ab1" in r.lower() or "rigol" in r.lower()]
        pick = (rigol or res)[0]
        if self.sig_addr_input.text().strip() != pick:
            self.sig_addr_input.setText(pick)
        if not self.signal_generator.is_connected:
            self._auto_connect_signal(pick)

    def _auto_connect_signal(self, addr: str):
        """后台线程自动连接信号源；结果回到主线程处理"""
        addr = (addr or "").strip()
        if not addr or self._sig_connecting or self.signal_generator.is_connected:
            return
        self._sig_connecting = True
        self.signal_generator.channel = 1

        def _work():
            try:
                idn = self.signal_generator.connect_visa(addr)
                self.sig_conn_done.emit(True, idn)
            except Exception as e:
                self.sig_conn_done.emit(False, str(e))

        threading.Thread(target=_work, daemon=True).start()

    def _on_sig_conn_done(self, ok: bool, info: str):
        """自动连接结果回到主线程：更新状态并首次下发"""
        self._sig_connecting = False
        if ok:
            self._update_signal_status(True)
            self.chat_display.append(f"[信号源] 已自动连接: {info}")
            # 连接后把当前频率/幅值下发一次
            self._do_apply_signal(silent=True)
        else:
            self._update_signal_status(False)
            self.chat_display.append(f"[信号源] 自动连接失败: {info}")

    def _update_signal_status(self, connected: bool):
        """更新信号源状态标签"""
        if connected:
            self.sig_status_label.setText("● 已连接")
            self.sig_status_label.setStyleSheet("color: #38A169;")
        else:
            self.sig_status_label.setText("● 未连接")
            self.sig_status_label.setStyleSheet("color: #000000;")

    def _schedule_auto_apply(self, *args):
        """频率/幅值改动后防抖自动下发（仅已连接时）"""
        if self.signal_generator.is_connected:
            self._sig_apply_timer.start()

    def _auto_apply_signal(self):
        """防抖计时器到点 → 静默自动下发"""
        self._do_apply_signal(silent=True)

    def _do_apply_signal(self, silent: bool):
        """下发频率/幅值/波形到信号源；silent=True 时未连接不提示"""
        if not self.signal_generator.is_connected:
            if not silent:
                self.chat_display.append("[信号源] 未连接，请先连接")
            return
        freq_khz = self.sig_freq_input.value()
        vpp = self.sig_amp_input.value()
        ch = 1
        self.signal_generator.channel = ch
        try:
            self.signal_generator.apply(freq_hz=freq_khz * 1000.0, vpp=vpp,
                                        waveform="SIN", output_on=True)
            self.chat_display.append(
                f"[信号源] 已下发: 通道{ch} {freq_khz:.3f}kHz / {vpp:.2f}Vpp 正弦波"
            )
        except Exception as e:
            self.chat_display.append(f"[信号源] 下发失败: {e}")
            # 下发失败通常意味着掉线：断开后可被定期重扫自动重连
            self.signal_generator.disconnect()
            self._update_signal_status(False)

    def _apply_target_temp(self):
        """点「确定」按钮 / 按回车时，把输入的目标值应用到温控演示"""
        self._on_target_temp_changed(self.temp_input.value())

    def _on_target_temp_changed(self, value: float):
        """目标温度变化时，当前值在 TEMP_RAMP_MS 内平滑逼近目标（演示用）"""
        if not hasattr(self, 'temp_current_input'):
            return
        # 同一目标且动画进行中则忽略（避免「回车 + 点确定」重复触发）
        timer = getattr(self, '_temp_anim_timer', None)
        if (timer is not None and timer.isActive()
                and getattr(self, '_temp_anim_target', None) == float(value)):
            return
        # 起点 = 当前显示值（无法解析则直接用目标）
        try:
            start = float(self.temp_current_input.text())
        except (TypeError, ValueError):
            start = float(value)
        self._temp_anim_start = start
        self._temp_anim_target = float(value)
        self._temp_anim_t0 = time.time()
        self._temp_anim_dur = TEMP_RAMP_MS / 1000.0  # 秒
        if timer is None:
            timer = QTimer(self)
            timer.setInterval(50)
            timer.timeout.connect(self._tick_temp_anim)
            self._temp_anim_timer = timer
        timer.start()
        self._tick_temp_anim()

    def _tick_temp_anim(self):
        """温度逼近定时器：缓出曲线（先快后慢）刷新当前值显示"""
        frac = (time.time() - self._temp_anim_t0) / self._temp_anim_dur
        if frac >= 1.0:
            self.temp_current_input.setText(f"{self._temp_anim_target:.1f}")
            self._temp_anim_timer.stop()
            return
        ease = 1.0 - (1.0 - frac) ** 3  # 缓出：起步快、越接近目标越慢
        cur = self._temp_anim_start + (self._temp_anim_target - self._temp_anim_start) * ease
        self.temp_current_input.setText(f"{cur:.1f}")

    def _create_data_panel(self) -> QWidget:
        """数据表格 + 模型预测"""
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)

        # ── 数据表格 ──
        data_group = QGroupBox("采集数据")
        data_layout = QVBoxLayout(data_group)
        data_layout.setContentsMargins(6, 6, 6, 4)
        data_layout.setSpacing(4)

        self.data_table = QTableWidget()
        self.data_table.setColumnCount(4)
        self.data_table.setHorizontalHeaderLabels(["序列", "距离(cm)", "声压(dB)", "时间戳"])
        self.data_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.data_table.verticalHeader().setVisible(False)
        self.data_table.setMinimumHeight(100)
        data_layout.addWidget(self.data_table)

        data_layout.addSpacing(6)

        # 按钮行：均匀铺满
        btn_row = QHBoxLayout()
        btn_row.setSpacing(6)

        export_btn = QPushButton("导出CSV")
        export_btn.setFixedHeight(22)
        export_btn.clicked.connect(self._export_csv)
        btn_row.addWidget(export_btn)
        btn_row.addStretch()

        import_btn = QPushButton("导入CSV")
        import_btn.setFixedHeight(22)
        import_btn.clicked.connect(self._import_csv)
        btn_row.addWidget(import_btn)
        btn_row.addStretch()

        clear_btn = QPushButton("清空波形图")
        clear_btn.setFixedHeight(22)
        clear_btn.clicked.connect(self._clear_data)
        btn_row.addWidget(clear_btn)

        data_layout.addLayout(btn_row)

        layout.addWidget(data_group, stretch=3)

        return widget


    # ═══ 串口通信方法 ═══

    def _init_serial(self):
        """初始化串口"""
        self._refresh_ports()
        self._port_refresh_timer.start()  # 启动自动刷新（仅未连接时生效）

    def _refresh_ports(self):
        """刷新串口列表"""
        self._updating_ports = True
        self.port_combo.clear()
        ports = SerialProtocol.list_ports()
        self.port_combo.addItems(ports)
        self._updating_ports = False
        if ports:
            self._log(f"发现 {len(ports)} 个串口: {', '.join(ports)}")
        else:
            self._log("未发现串口设备")

    def _auto_refresh_ports(self):
        """自动刷新串口列表（仅未连接时，静默更新，不写日志）"""
        if self.serial_protocol.is_connected:
            return
        current_ports = SerialProtocol.list_ports()
        combo_ports = [self.port_combo.itemText(i) for i in range(self.port_combo.count())]
        if current_ports != combo_ports:
            self._updating_ports = True
            self.port_combo.clear()
            self.port_combo.addItems(current_ports)
            self._updating_ports = False

    def _on_port_changed(self, port: str):
        """端口下拉框改变 → 自动连接（初始化/程序更新期间跳过）"""
        if self._initializing or self._updating_ports or not port:
            return
        self._do_connect(port)

    def _on_baud_changed(self, baud_str: str):
        """波特率改变 → 如果已连接则重新连接"""
        if self.serial_protocol.is_connected:
            self._do_connect(self.port_combo.currentText())

    def _toggle_connection(self):
        """连接/断开切换按钮"""
        if self.serial_protocol.is_connected:
            # 当前已连接 → 断开
            self._manual_disconnect()
        else:
            # 当前未连接 → 重新连接
            port = self.port_combo.currentText()
            if not port:
                self._log("[SERIAL] 无可用端口")
                return
            self._do_connect(port)

    def _manual_disconnect(self):
        """手动断开连接，恢复未连接状态"""
        self.serial_protocol.disconnect()
        self.connect_btn.setText("重新连接")
        self.status_label.setText("● 未连接")
        self.status_label.setStyleSheet("color: #000000;")
        self._log("[SERIAL] 串口已断开")
        # 重新启用端口搜索（自动刷新 + 点击端口自动连接）
        self._port_refresh_timer.start()
        # 如果正在测量，停止测量
        if self.is_measuring:
            self._stop_measurement()

    def _do_connect(self, port: str):
        """执行连接"""
        # 防止重复连接同一端口
        if self.serial_protocol.is_connected:
            current = self.serial_protocol.serial_port.port if self.serial_protocol.serial_port else ""
            if current == port:
                return
            # 端口变化了，先断开
            self.serial_protocol.disconnect()

        baud = int(self.baud_combo.currentText())
        if self.serial_protocol.connect(port, baud):
            self.connect_btn.setText("断开连接")
            self.status_label.setText(f"● 已连接 {port}")
            self.status_label.setStyleSheet("color: #38A169;")
            self._log(f"[SERIAL] 连接成功: {port} @ {baud}")
            self._port_refresh_timer.stop()
        else:
            self.connect_btn.setText("重新连接")
            self.status_label.setText("● 未连接")
            self.status_label.setStyleSheet("color: #000000;")
            self._log(f"[SERIAL] 连接失败: {port}")
            self._port_refresh_timer.start()

    def _toggle_serial(self):
        """切换串口连接状态（保留：被断开后的手动连接）"""
        if self.serial_protocol.is_connected:
            self._manual_disconnect()
        else:
            self._do_connect(self.port_combo.currentText())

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
        try:
            if self._dir_value == 0 and self._display_mm() >= 500.0:
                self.chat_display.append("[限位] 已到达500mm边界，禁止前进")
                return
        except Exception as e:
            self.chat_display.append(f"[限位] 检查异常: {e}")
        self._dir_value = 1 - self._dir_value  # 0↔1 翻转
        self._update_dir_btn()
        # 演示：点方向按钮即回放固定曲线的数据（首次点击就播放，无需先切到「前进」）
        self._demo_play_csv()
        # 测量中切换方向时发送新控制帧
        if self.is_measuring and self.serial_protocol.is_connected:
            self._send_control(self._dir_value)

    def _update_dir_btn(self):
        """更新方向按钮文字和样式"""
        if self._dir_value == 1:
            self.dir_btn.setText("前进")
            self.dir_btn.setStyleSheet("""
                QPushButton {
                    background-color: #3182CE;
                    border: none;
                    color: #FFFFFF;
                    font-weight: bold;
                    font-size: 14px;
                    padding: 2px 4px;
                }
                QPushButton:hover { background-color: #2B6CB0; }
            """)
        else:
            self.dir_btn.setText("后退")
            self.dir_btn.setStyleSheet("""
                QPushButton {
                    background-color: #38A169;
                    border: none;
                    color: #FFFFFF;
                    font-weight: bold;
                    font-size: 14px;
                    padding: 2px 4px;
                }
                QPushButton:hover { background-color: #2F855A; }
            """)

    def _send_estop(self):
        """急停：立即停止本地演示回放；若串口已连接再发送急停帧"""
        # 演示：立即停止正在进行的曲线回放（不等播放结束）
        self._stop_import_playback()
        # 演示：即使没播完，也把当前已检测到的极小值点填入右侧读数表
        self._auto_fill_min_points()
        try:
            if not self.serial_protocol.is_connected:
                self.chat_display.append("[TX] 急停 | 已立即停止回放（串口未连接）")
                return

            success = self.serial_protocol.send_estop()

            status = "成功" if success else "失败"
            self.chat_display.append(f"[TX] 急停命令 {status}")
        except Exception as e:
            self.chat_display.append(f"[TX] 急停异常: {str(e)}")

    def _send_reset(self):
        """发送复位命令（采用控制面板实时速度）"""
        try:
            if not self.serial_protocol.is_connected:
                self._log("[TX] 复位失败 | 串口未连接")
                return

            speed = self.speed_input.value()
            frame = self.serial_protocol.build_tx_frame(dir=0, speed=speed, estop=0, reset=1)
            success = self.serial_protocol.send_reset(speed=speed)
            status = "成功" if success else "失败"
            self._log(f"[TX] 复位命令 {status} | 速度={speed} | {frame.hex(' ').upper()}")
        except Exception as e:
            self._log(f"[TX] 复位异常: {str(e)}")

    def _start_measurement(self):
        """开始测量 - 发送控制命令启动下位机"""
        # 清除上次测量数据
        self._clear_data()
        direction = self._dir_value
        # 限位保护：500mm边界禁止前进
        try:
            if direction == 1 and self._display_mm() >= 500.0:
                self.chat_display.append("[限位] 已到达500mm边界，禁止前进")
                return
        except Exception as e:
            self.chat_display.append(f"[限位] 检查异常: {e}")
        speed = self.speed_input.value()
        frame = self.serial_protocol.build_tx_frame(dir=direction, speed=speed, estop=0, reset=0)
        success = self.serial_protocol.send_control(direction, speed)
        self.is_measuring = True
        self._last_voice_db = None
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
        success = self.serial_protocol.send_frame(frame)  # 只发 1 次
        self.is_measuring = False
        self._last_voice_db = None
        self.start_measure_btn.setEnabled(True)
        self.stop_measure_btn.setEnabled(False)
        # 停止实时图表更新，但保留数据、极小值点和位置状态
        self._chart_update_timer.stop()
        self.chat_display.append(f"[系统] 测量已停止 (数据/极小值点/位置状态已保留)")
        # 刷新图表显示最终波形
        self._draw_chart()

    def _on_serial_data(self, voice_db: float, time_s: float):
        """串口数据接收回调（线程安全）"""
        self.serial_data_received.emit(voice_db, time_s)

    def _handle_serial_data(self, voice_db: float, time_s: float):
        """处理接收的串口数据（新协议：声压0.01dB精度，时间0.01s精度）"""
        if self._waiting_response:
            self._waiting_response = False
            self._response_timer.stop()
            self._log("[RX] 下位机响应正常")

        # 始终计算当前距离，供到达检测使用（使用缓存修正值，避免每次解析UI）
        speed = self.speed_input.value()
        dist_cm = time_s * speed * self._cached_correction

        # ── 里程计累积 ──
        if not hasattr(self, '_odometer_cm'):
            self._odometer_cm = 0.0
            self._odometer_base = 0.0
            self._last_distance_cm = 0.0
        active = self.is_measuring
        if active:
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
            # 合并相邻声压相同的点
            if self._last_voice_db is not None and voice_db == self._last_voice_db:
                return
            self._last_voice_db = voice_db

            # 存储累积位置（而非原始增量），消除里程计回绕/方向切换的不一致
            cumulative_cm = self._odometer_cm
            self.distance_data.append(cumulative_cm)
            self.voice_data.append(voice_db)
            self.time_data.append(time_s)
            self._log(f"[RX] 数据 | 距离={cumulative_cm:.2f}cm, 声压={voice_db:.2f}dB, 时间={time_s:.2f}s")

            # 更新最新点坐标显示（最低点由绘制时补充）
            mm = cumulative_cm * 10.0 + self._cached_init_reading
            self.latest_point_label.setText(f"最新点: ({mm:.1f} mm, {voice_db:.2f} dB)  |  最低点: (----.- mm, --.-- dB)")

            # 更新表格
            row = self.data_table.rowCount()
            self.data_table.insertRow(row)
            self.data_table.setItem(row, 0, QTableWidgetItem(str(row + 1)))
            self.data_table.setItem(row, 1, QTableWidgetItem(f"{cumulative_cm:.2f}"))
            self.data_table.setItem(row, 2, QTableWidgetItem(f"{voice_db:.2f}"))
            self.data_table.setItem(row, 3, QTableWidgetItem(f"{time_s:.2f}"))
            self.data_table.scrollToBottom()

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
        # 检测串口自发断开（读取错误通常意味着设备断开）
        if self.serial_protocol.is_connected:
            # 尝试检查串口是否仍然可用
            try:
                if self.serial_protocol.serial_port and self.serial_protocol.serial_port.is_open:
                    _ = self.serial_protocol.serial_port.in_waiting
                else:
                    raise Exception("port closed")
            except Exception:
                # 串口确实断开了
                self._on_spontaneous_disconnect()

    def _on_spontaneous_disconnect(self):
        """串口自发断开时的处理"""
        self.serial_protocol.is_connected = False
        self.connect_btn.setText("重新连接")
        self.status_label.setText("● 未连接")
        self.status_label.setStyleSheet("color: #000000;")
        self._log("[SERIAL] 检测到串口自发断开")
        self._port_refresh_timer.start()
        # 如果正在测量，停止测量
        if self.is_measuring:
            self._stop_measurement()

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
        except ValueError:
            self.chat_display.append("[警告] 初始读数格式无效，已恢复默认值 60.0mm")
            self.init_read_input.setText("60.0")
            self._init_read_error_count += 1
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
        # 重绘图表：init_reading 变化会整体平移波形显示
        self._draw_chart()

    def _refresh_init_reading(self):
        """刷新按钮：恢复初始读数为出厂设置 60.0mm，并将当前位置设为初始位置"""
        self.init_read_input.setText("60.0")
        self._did_refresh = True
        self._sync_position(0.0)
        self._refresh_cached_config()
        self._zero_dialog_shown = False
        self._dir_value = 1
        self._update_dir_btn()
        self.chat_display.append("[操作] 初始读数已恢复出厂设置 60.0mm，当前位置已设为初始位置")
        self._draw_chart()

    def _on_min_table_changed(self, item: QTableWidgetItem):
        """数据行(第1~6次)输入后保留一位小数（0.1mm），并刷新平均值行"""
        if item is None or not (1 <= item.row() <= 6):
            return
        try:
            val = float(item.text())
            formatted = f"{val:.1f}"
            if item.text() != formatted:
                self.min_table.itemChanged.disconnect(self._on_min_table_changed)
                item.setText(formatted)
                self.min_table.itemChanged.connect(self._on_min_table_changed)
        except ValueError:
            pass
        self._refresh_min_average()

    def _refresh_min_average(self):
        """计算第1~6次读数的平均值，写入「平均值」行"""
        if not hasattr(self, 'min_table'):
            return
        self.min_table.itemChanged.disconnect(self._on_min_table_changed)
        for c in range(4):
            vals = []
            for r in range(1, 7):
                t = self.min_table.item(r, c).text().strip()
                if t:
                    try:
                        vals.append(float(t))
                    except ValueError:
                        pass
            self.min_table.item(7, c).setText(f"{sum(vals)/len(vals):.1f}" if vals else "")
        self.min_table.itemChanged.connect(self._on_min_table_changed)

    def closeEvent(self, event):
        """窗口关闭事件"""
        # 停止测量
        self.is_measuring = False

        # 停止响应检测定时器
        if self._response_timer.isActive():
            self._response_timer.stop()

        # 停止实时图表更新定时器
        if self._chart_update_timer.isActive():
            self._chart_update_timer.stop()

        # 停止导入回放定时器
        self._stop_import_playback()

        # 断开串口
        if self.serial_protocol.is_connected:
            self.serial_protocol.disconnect()

        # 断开信号源
        if self.signal_generator.is_connected:
            self.signal_generator.disconnect()

        event.accept()


    # ═══ 数据管理方法 ═══

    def _open_report(self):
        """打开实验报告对话框"""
        freq_khz = self.sig_freq_input.value() if hasattr(self, 'sig_freq_input') else 1.5
        speed = self.speed_input.value() if hasattr(self, 'speed_input') else 128
        correction = float(self.corr_input.text()) if hasattr(self, 'corr_input') else 0.008
        init_reading = float(self.init_read_input.text()) if hasattr(self, 'init_read_input') else 60.0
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
            min_point_readings=list(self._min_point_readings) if hasattr(self, '_min_point_readings') else [],
            min_points_list=list(self._min_points_list) if hasattr(self, '_min_points_list') else [],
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

    def _export_csv(self):
        """导出 CSV，导出后自动清空数据"""
        if not self.distance_data:
            self.chat_display.append("[系统] 没有数据可导出")
            return

        from PyQt5.QtWidgets import QFileDialog

        default_dir = os.path.join(os.path.dirname(os.path.dirname(__file__)), "collect")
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

    def _import_csv(self):
        """导入 CSV（自动从文件名解析温度/频率）；导入后动态播放"""
        from PyQt5.QtWidgets import QFileDialog
        file_path, _ = QFileDialog.getOpenFileName(
            self, "导入 CSV", "", "CSV 文件 (*.csv);;所有文件 (*)"
        )
        if not file_path:
            return

        # 清空旧数据，避免不同频率波形混合
        self._stop_import_playback()
        self.distance_data.clear()
        self.voice_data.clear()
        self.time_data.clear()
        self.data_table.setRowCount(0)
        self.fit_curve_data = None
        self.fit_result = None
        self.fit_curves.clear()

        try:
            import csv
            d, v, t = [], [], []
            with open(file_path, 'r', encoding='utf-8-sig') as f:
                reader = csv.reader(f)
                next(reader, None)  # 跳过表头
                for row in reader:
                    if len(row) >= 3:
                        try:
                            d.append(float(row[0]))
                            v.append(float(row[1]))
                            t.append(float(row[2]))
                        except ValueError:
                            continue

            self.chat_display.append(f"[系统] 数据已导入: {file_path}")
            self.chat_display.append(f"[系统] 共导入 {len(d)} 条数据")

            # 尝试从文件名解析参数并自动设置频率/温度
            try:
                from waveform_model.ui import WaveformModelUI
                params = WaveformModelUI.parse_csv_filename(file_path)
            except Exception:
                params = {}
            if params.get('freq_khz'):
                self.sig_freq_input.setValue(float(params['freq_khz']))
                self.chat_display.append(f"[系统] 自动识别频率: {params['freq_khz']:.1f} kHz")
            if params.get('temperature') is not None:
                self.temp_input.setValue(params['temperature'])
                self.chat_display.append(f"[系统] 自动识别温度: {params['temperature']:.0f} °C")
            if params.get('speed'):
                self.chat_display.append(f"[系统] 自动识别速度: {params['speed']:.0f}")

            # 动态播放：在 IMPORT_PLAYBACK_MS 内逐个点显示（设为 0 则直接全部显示）
            self._start_import_playback(d, v, t)
        except Exception as e:
            self.chat_display.append(f"[错误] 导入失败: {str(e)}")

    def _demo_play_csv(self):
        """演示：读取固定 CSV 并动态回放其曲线（点「前进」时触发）"""
        path = DEMO_REPLAY_CSV
        if not os.path.isfile(path):
            self.chat_display.append(f"[演示] 未找到数据文件: {path}")
            return
        try:
            import csv
            d, v, t = [], [], []
            with open(path, 'r', encoding='utf-8-sig') as f:
                reader = csv.reader(f)
                next(reader, None)  # 跳过表头
                for row in reader:
                    if len(row) >= 3:
                        try:
                            d.append(float(row[0]))
                            v.append(float(row[1]))
                            t.append(float(row[2]))
                        except ValueError:
                            continue
            if not d:
                self.chat_display.append("[演示] 数据文件无可识别数据")
                return
            # 清空旧数据后动态回放
            self._stop_import_playback()
            self.distance_data.clear()
            self.voice_data.clear()
            self.time_data.clear()
            self.data_table.setRowCount(0)
            self.fit_curve_data = None
            self.fit_result = None
            self.fit_curves.clear()
            self.chat_display.append(f"[演示] 回放 {os.path.basename(path)}（{len(d)} 个点）")
            self._start_import_playback(d, v, t)
        except Exception as e:
            self.chat_display.append(f"[演示] 回放失败: {e}")

    def _append_import_points(self, d, v, t, upto):
        """把导入数据的前 upto 个点增量写入数据/表格（供回放逐点显示）"""
        while len(self.distance_data) < upto:
            i = len(self.distance_data)
            self.distance_data.append(d[i])
            self.voice_data.append(v[i])
            self.time_data.append(t[i])
            r = self.data_table.rowCount()
            self.data_table.insertRow(r)
            self.data_table.setItem(r, 0, QTableWidgetItem(str(r + 1)))
            self.data_table.setItem(r, 1, QTableWidgetItem(f"{d[i]:.2f}"))
            self.data_table.setItem(r, 2, QTableWidgetItem(f"{v[i]:.2f}"))
            self.data_table.setItem(r, 3, QTableWidgetItem(f"{t[i]:.2f}"))

    def _start_import_playback(self, d, v, t, duration_ms=None):
        """导入后动态播放：在 duration_ms 内逐个点显示（临时功能）"""
        self._stop_import_playback()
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
        self._playback_start = time.time()
        self._playback_duration = float(duration_ms)
        self._playback_timer = QTimer(self)
        self._playback_timer.setInterval(30)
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
        frac = (time.time() - self._playback_start) / (self._playback_duration / 1000.0)
        target = min(n, max(1, int(n * frac)))
        self._append_import_points(pb['d'], pb['v'], pb['t'], target)
        self.data_table.scrollToBottom()
        if self.distance_data:
            self.realtime_cards["距离"].setText(f"{self.distance_data[-1]:.2f} cm")
            self.realtime_cards["声压"].setText(f"{self.voice_data[-1]:.2f} dB")
            self.realtime_cards["数据点"].setText(str(len(self.distance_data)))
        self._draw_chart()
        if len(self.distance_data) >= n:
            self._stop_import_playback()
            self._refresh_after_import(n, played=True)

    def _stop_import_playback(self):
        """停止动态播放（若有）"""
        t = getattr(self, '_playback_timer', None)
        if t is not None:
            try:
                t.stop()
            except Exception:
                pass
            self._playback_timer = None
        self._playback = None

    def _refresh_after_import(self, n, played=False):
        """播放/显示结束后：刷新标签、卡片、极小值点与逐行 meta"""
        if self.distance_data:
            mm = self.distance_data[-1] * 10.0 + self._cached_init_reading
            self.latest_point_label.setText(
                f"最新点: ({mm:.1f} mm, {self.voice_data[-1]:.2f} dB)  |  最低点: (----.- mm, --.-- dB)"
            )
            self.realtime_cards["距离"].setText(f"{self.distance_data[-1]:.2f} cm")
            self.realtime_cards["声压"].setText(f"{self.voice_data[-1]:.2f} dB")
            self.realtime_cards["数据点"].setText(str(len(self.distance_data)))
        self._draw_chart()
        self._auto_fill_min_points()
        # 记录本行极小值点对应的温度/频率（供“处理数据组”逐行计算）
        row = getattr(self, '_last_min_fill_row', None)
        if row is not None:
            self._min_row_meta[row] = {
                'temp': self.temp_input.value(),
                'freq_khz': self.sig_freq_input.value(),
            }
        if played:
            self.chat_display.append("[回放] 播放完成")

    def _auto_fill_min_points(self):
        """从当前波形数据检测极小值点(谷底)，自动填入极小值点读数表(前4个, mm)"""
        import numpy as np
        from scipy.signal import find_peaks
        if not hasattr(self, 'min_table') or len(self.distance_data) < 5:
            return
        dist = np.asarray(self.distance_data, dtype=float)
        volt = np.asarray(self.voice_data, dtype=float)
        rng = float(volt.max() - volt.min())
        if rng < 1.0:
            return
        idx, _ = find_peaks(-volt, prominence=0.2 * rng, distance=2)
        if len(idx) == 0:
            idx = np.array([int(np.argmin(volt))])
        try:
            init = float(self.init_read_input.text())
        except Exception:
            init = 60.0
        xs_mm = sorted(float(dist[i]) * 10.0 + init for i in idx)[:4]
        # 填入第一个空的次数行（导入多次即累计多组）
        target = None
        for r in range(1, 7):
            if all(not self.min_table.item(r, c).text().strip() for c in range(4)):
                target = r
                break
        if target is None:
            target = 1
        self._last_min_fill_row = target
        self.min_table.itemChanged.disconnect(self._on_min_table_changed)
        for i in range(4):
            self.min_table.item(target, i).setText(f"{xs_mm[i]:.1f}" if i < len(xs_mm) else "")
        self.min_table.itemChanged.connect(self._on_min_table_changed)
        self._refresh_min_average()
        self.chat_display.append(f"[极小值] 自动检测到 {len(idx)} 个谷底，填入 第{target}次")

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
            # 关闭窗口，run.py 会重新显示登录界面
            self.close()


    def _clear_data(self):
        """清空波形图（不重置位置/初始读数）"""
        self._stop_import_playback()
        self._last_voice_db = None
        self._odo_reset_done = False
        self._zero_dialog_shown = False
        self._min_points_list = []
        # 清空极小值点表格（数据行 + 平均值行）
        if hasattr(self, 'min_table'):
            for r in range(1, 8):
                for c in range(4):
                    self.min_table.item(r, c).setText("")
        self.distance_data.clear()
        self.voice_data.clear()
        self.time_data.clear()
        self.data_table.setRowCount(0)
        self.fit_curve_data = None
        self.fit_result = None
        self.fit_curves.clear()
        self.pred_max_val.setText("— dB")
        self.pred_min_val.setText("— dB")
        self.pred_period_val.setText("— cm")
        self.realtime_cards["距离"].setText("— cm")
        self.realtime_cards["声压"].setText("— dB")
        self.realtime_cards["数据点"].setText("0")
        self.latest_point_label.setText("最新点: (----.- mm, --.-- dB)  |  最低点: (----.- mm, --.-- dB)")
        self.chat_display.append("[系统] 波形图已清空")
        # 清空图表
        self.ax.clear()
        self.ax.set_xlabel("距离 (mm)", color='#000000', fontsize=10, labelpad=6)
        self.ax.set_ylabel("声压 (dB)", color='#000000', fontsize=10, labelpad=6)
        # 声压标题固定在绘图区最左侧，不随刻度数字宽度变化而被挤压
        self.ax.yaxis.set_label_coords(-0.12, 0.5)
        self.ax.tick_params(colors='#000000', labelsize=9)
        self.ax.grid(True, alpha=0.9, color='#CBD5E0', linestyle=(0, (1, 1)))
        for spine in self.ax.spines.values():
            spine.set_color('#E5E7EB')
        self.canvas.draw()

    def _record_data_group(self, save=False):
        """计算整组数据：当前温度、频率、前4个极小值点读数 → 波长/声速/误差
        save=True 时存入 _data_groups 并写 Excel"""
        import numpy as np

        temp = self.temp_input.value()
        freq_khz = self.sig_freq_input.value()
        freq_hz = freq_khz * 1000.0

        if hasattr(self, 'min_table'):
            self._refresh_min_average()
        readings = []
        for i in range(4):
            val = None
            if hasattr(self, 'min_table'):
                txt = self.min_table.item(7, i).text().strip()   # 用第1~6次的平均值
                if txt and txt != "":
                    try:
                        val = float(txt)
                    except ValueError:
                        pass
            readings.append(val)

        if any(v is None for v in readings):
            self.chat_display.append(f"[警告] 请先填入极小值点读数（当前均值: {readings}）")
            return

        gaps = [readings[i+1] - readings[i] for i in range(3)]
        half_wl = np.mean(gaps)
        wavelength = 2.0 * half_wl
        v_exp = wavelength * freq_khz
        v_theory = 331.3 + 0.606 * temp
        error = abs(v_exp - v_theory) / v_theory * 100.0

        self.chat_display.append(
            f"📊 [计算] T={temp:.1f}°C f={freq_khz:.1f}kHz "
            f"半波长={half_wl:.2f}mm λ={wavelength:.2f}mm "
            f"v实验={v_exp:.2f}m/s v理论={v_theory:.2f}m/s 误差={error:.2f}%"
        )

        if save:
            # 检查是否已存在相同数据
            for g in self._data_groups:
                if all(abs(g['pts'][i] - readings[i]) < 0.005 for i in range(4)):
                    self.chat_display.append(f"⏭️ 数据重复，跳过保存")
                    return

            record = {
                'temp': temp, 'freq_khz': freq_khz, 'freq_hz': freq_hz,
                'pts': readings, 'half_wl': round(half_wl, 2),
                'wavelength': round(wavelength, 2),
                'v_exp': round(v_exp, 2), 'v_theory': round(v_theory, 2),
                'error': round(error, 2),
            }
            self._data_groups.append(record)
            self.chat_display.append(f"✅ 第{len(self._data_groups)}组已存入数据组")
            self._save_to_excel(record)

    def _on_record_group_clicked(self):
        """记录整组数据按钮：计算并保存"""
        self._record_data_group(save=True)

    def _save_to_excel(self, record: dict):
        """将单条数据组记录追加到 data/experiment_data.xlsx"""
        from datetime import datetime

        data_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'data')
        os.makedirs(data_dir, exist_ok=True)
        excel_path = os.path.join(data_dir, 'experiment_data.xlsx')

        headers = [
            "记录时间", "温度(℃)", "频率(kHz)", "频率(Hz)",
            "极值点1(mm)", "极值点2(mm)", "极值点3(mm)", "极值点4(mm)",
            "平均半波长(mm)", "波长(mm)", "实验声速(m/s)", "理论声速(m/s)", "相对误差(%)"
        ]

        row_data = [
            datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            record['temp'], record['freq_khz'], record['freq_hz'],
            record['pts'][0], record['pts'][1], record['pts'][2], record['pts'][3],
            record['half_wl'], record['wavelength'],
            record['v_exp'], record['v_theory'], record['error']
        ]

        try:
            from openpyxl import Workbook, load_workbook
            if os.path.exists(excel_path):
                wb = load_workbook(excel_path)
                ws = wb.active
            else:
                wb = Workbook()
                ws = wb.active
                ws.append(headers)

            ws.append(row_data)
            wb.save(excel_path)
            print(f"[Excel] 数据已保存到 {excel_path}", file=sys.stderr, flush=True)
        except Exception as e:
            print(f"[Excel] 保存失败: {e}", file=sys.stderr, flush=True)

    def _groups_from_min_table(self):
        """把极小值点读数表里每个已填满的行（第1~6次）各算作一组，返回记录列表。

        温度/频率优先用该行导入时记录的（_min_row_meta），否则用当前输入值。
        """
        import numpy as np

        groups = []
        cur_temp = self.temp_input.value()
        cur_freq = self.sig_freq_input.value()
        for r in range(1, 7):
            vals = []
            for c in range(4):
                t = self.min_table.item(r, c).text().strip()
                try:
                    vals.append(float(t))
                except ValueError:
                    vals = []
                    break
            if len(vals) != 4:
                continue
            meta = self._min_row_meta.get(r, {})
            temp = float(meta.get('temp', cur_temp))
            freq_khz = float(meta.get('freq_khz', cur_freq))
            freq_hz = freq_khz * 1000.0
            gaps = [vals[i + 1] - vals[i] for i in range(3)]
            half_wl = float(np.mean(gaps))
            wavelength = 2.0 * half_wl
            v_exp = wavelength * freq_khz
            v_theory = 331.3 + 0.606 * temp
            error = abs(v_exp - v_theory) / v_theory * 100.0 if v_theory else 0.0
            groups.append({
                'temp': temp, 'freq_khz': freq_khz, 'freq_hz': freq_hz,
                'pts': vals, 'half_wl': round(half_wl, 2),
                'wavelength': round(wavelength, 2),
                'v_exp': round(v_exp, 2), 'v_theory': round(v_theory, 2),
                'error': round(error, 2),
            })
        return groups

    @staticmethod
    def _parse_groups_csv(path: str):
        """解析数据组 CSV：表头后每行 = 温度(℃), 频率(kHz), 极值点1~4(mm)。
        返回记录列表（字段与 _groups_from_min_table 一致）。"""
        import csv
        import numpy as np

        groups = []
        with open(path, 'r', encoding='utf-8-sig') as f:
            reader = csv.reader(f)
            next(reader, None)  # 跳过表头
            for row in reader:
                if len(row) < 6:
                    continue
                try:
                    temp = float(row[0])
                    freq_khz = float(row[1])
                    pts = [float(row[2]), float(row[3]), float(row[4]), float(row[5])]
                except ValueError:
                    continue
                gaps = [pts[i + 1] - pts[i] for i in range(3)]
                half_wl = float(np.mean(gaps))
                wavelength = 2.0 * half_wl
                v_exp = wavelength * freq_khz
                v_theory = 331.3 + 0.606 * temp
                error = abs(v_exp - v_theory) / v_theory * 100.0 if v_theory else 0.0
                groups.append({
                    'temp': temp, 'freq_khz': freq_khz, 'freq_hz': freq_khz * 1000.0,
                    'pts': pts, 'half_wl': round(half_wl, 2),
                    'wavelength': round(wavelength, 2),
                    'v_exp': round(v_exp, 2), 'v_theory': round(v_theory, 2),
                    'error': round(error, 2),
                })
        return groups

    def _import_groups_csv(self):
        """导入数据组 CSV → _data_groups（供「处理数据组」使用）"""
        from PyQt5.QtWidgets import QFileDialog, QMessageBox

        default_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'data')
        path, _ = QFileDialog.getOpenFileName(
            self, "导入数据组", default_dir if os.path.isdir(default_dir) else "",
            "CSV 文件 (*.csv);;所有文件 (*)"
        )
        if not path:
            return
        try:
            groups = self._parse_groups_csv(path)
        except Exception as e:
            self.chat_display.append(f"[错误] 导入数据组失败: {e}")
            return
        if not groups:
            self.chat_display.append("[提示] CSV 无可识别数据组（列需为: 温度(℃), 频率(kHz), 极值点1~4(mm)）")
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
        self.chat_display.append(
            f"[数据组] 已导入 {len(groups)} 组（当前共 {len(self._data_groups)} 组），可点击「处理数据组」查看"
        )

    def _process_data_groups(self):
        """打开数据组处理对话框：把极小值点读数表逐行计算并展示"""
        import numpy as np

        # 把极小值点读数表的每个已填行（第1~6次）各算作一组；没有则沿用已有记录
        groups = self._groups_from_min_table()
        if groups:
            self._data_groups = groups
            self.chat_display.append(f"[数据组] 已按极小值点读数表计算 {len(groups)} 组")
        elif len(self._data_groups) == 0:
            # 无任何可用数据：给出可见反馈（chat_display 是隐藏控件，之前导致"点了没反应"）
            self.chat_display.append("[提示] 暂无数据组，请先填入极小值点读数")
            QMessageBox.information(
                self, "暂无数据组",
                "暂无数据组可处理。\n\n"
                "请先完成以下任一操作后再点击「处理数据组」：\n"
                "  • 在「极小值点读数表」中填入至少一行完整的 4 个极值点读数；\n"
                "  • 或点击「导入数据组」导入 CSV 数据组。"
            )
            return

        dialog = QDialog(self)
        self._groups_dialog = dialog
        dialog.setWindowTitle("数据组处理")
        # 自适应屏幕：宽表内容默认较宽，按屏幕收缩/放大
        apply_adaptive_size(dialog, min_w=960, min_h=560, max_w=1440, max_h=860)
        dialog.setStyleSheet("QDialog { background-color: #FFFFFF; color: #2D3748; }")

        main_layout = QVBoxLayout(dialog)
        main_layout.setContentsMargins(0, 4, 0, 4)
        main_layout.setSpacing(4)

        # ── 上半部分：表格（左） + 图表（右） ──
        top = QHBoxLayout()
        top.setSpacing(6)

        # 左侧表格（至少 16 行占位）
        display_rows = max(len(self._data_groups), 16)
        table = QTableWidget()
        table.setRowCount(display_rows)
        headers = ["序号", "温度(℃)", "频率(kHz)", "极值点1(mm)", "极值点2(mm)",
                   "极值点3(mm)", "极值点4(mm)", "平均半波长(mm)", "波长(mm)",
                   "实验声速(m/s)", "理论声速(m/s)", "相对误差(%)", "操作"]
        table.setColumnCount(len(headers))
        table.setHorizontalHeaderLabels(headers)
        table.horizontalHeader().setMinimumSectionSize(60)  # 确保每列足够宽
        table.setEditTriggers(QTableWidget.NoEditTriggers)
        table.setSelectionBehavior(QTableWidget.SelectRows)
        table.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        table.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        # 按内容宽度为每列分配空间，确保长文本不被截断
        col_widths = [35, 58, 58, 86, 86, 86, 86, 112, 58, 90, 90, 86, 62]
        for ci, w in enumerate(col_widths):
            table.setColumnWidth(ci, w)
        table.verticalHeader().setVisible(False)  # 隐藏行号列，序号列已包含
        table.verticalHeader().setSectionResizeMode(QHeaderView.Stretch)
        table.setAlternatingRowColors(True)
        # "相对误差(%)" 表头文字向左偏移
        last_header = table.horizontalHeaderItem(11)
        if last_header:
            last_header.setTextAlignment(Qt.AlignCenter)
        # 单独为最后一列表头加一点左内边距微调
        table.setStyleSheet(
            "QTableWidget { background-color: #FFFFFF; gridline-color: #E5E7EB; color: #000000; "
            "alternate-background-color: #F9FAFC; }"
            "QHeaderView::section { background-color: #E5E7EB; color: #000000; "
            "border: 1px solid #E5E7EB; padding: 2px 3px; font-weight: bold; font-size: 11px; }"
            "QTableCornerButton::section { background-color: #E5E7EB; border: 1px solid #E5E7EB; }"
            "QTableWidget::item { border: 1px solid #E5E7EB; padding: 2px; }"
        )
        table.setMinimumWidth(1030)
        table.setMaximumWidth(1030)

        # 填充已有数据
        def _fill_table():
            """填充表格内容（不清空表头，只重建数据行）"""
            for i in range(display_rows):
                # 先移除旧的行内控件
                old_widget = table.cellWidget(i, len(headers) - 1)
                if old_widget:
                    table.removeCellWidget(i, len(headers) - 1)
                    old_widget.setParent(None)
                # 清空该行所有单元格
                for j in range(len(headers)):
                    item = table.item(i, j)
                    if item:
                        item.setText("")
                    else:
                        table.setItem(i, j, QTableWidgetItem(""))

            for i, rec in enumerate(self._data_groups):
                row = [
                    str(i+1),
                    f"{rec['temp']:.1f}",
                    f"{rec['freq_khz']:.1f}",
                    f"{rec['pts'][0]:.1f}",
                    f"{rec['pts'][1]:.1f}",
                    f"{rec['pts'][2]:.1f}",
                    f"{rec['pts'][3]:.1f}",
                    f"{rec['half_wl']:.2f}",
                    f"{rec['wavelength']:.2f}",
                    f"{rec['v_exp']:.2f}",
                    f"{rec['v_theory']:.2f}",
                    f"{rec['error']:.2f}",
                ]
                for j, val in enumerate(row):
                    item = table.item(i, j)
                    if item is None:
                        item = QTableWidgetItem()
                        table.setItem(i, j, item)
                    item.setText(val)
                    item.setTextAlignment(Qt.AlignCenter)
                # 删除按钮
                del_btn = QPushButton("删除")
                del_btn.setFixedSize(40, 20)
                del_btn.setStyleSheet(
                    "QPushButton { background-color: #F9FAFC; border: 1px solid #E53E3E; "
                    "color: #E53E3E; font-size: 10px; padding: 0; }"
                    "QPushButton:hover { background-color: #F5F7FA; }"
                )
                row_idx = i
                del_btn.clicked.connect(lambda checked, ri=row_idx: _safe_delete(ri))
                table.setCellWidget(i, len(headers) - 1, del_btn)

            # 预填充剩余空行（保持网格线完整）
            for i in range(len(self._data_groups), display_rows):
                for j in range(len(headers)):
                    item = table.item(i, j)
                    if item is None:
                        item = QTableWidgetItem()
                        table.setItem(i, j, item)
                    item.setText(str(i+1) if j == 0 else "")
                    item.setTextAlignment(Qt.AlignCenter)

        def _safe_delete(idx: int):
            """安全删除：断开旧按钮后删除"""
            if not dialog.isVisible():
                return
            # 先断开该行按钮的信号
            old_btn = table.cellWidget(idx, len(headers) - 1)
            if old_btn:
                old_btn.blockSignals(True)
                table.removeCellWidget(idx, len(headers) - 1)
            _on_delete(idx)

        def _on_delete(idx: int):
            """删除指定索引的数据组"""
            if not dialog.isVisible():
                return
            if 0 <= idx < len(self._data_groups):
                del self._data_groups[idx]
                self.chat_display.append(f"[数据组] 已删除第{idx+1}组数据")
                _fill_table()

        _fill_table()
        dialog._fill_fn = _fill_table
        top.addWidget(table)

        # 右侧图表（上下排列）
        charts_v = QVBoxLayout()
        charts_v.setSpacing(4)

        temps = np.array([r['temp'] for r in self._data_groups]) if self._data_groups else np.array([])
        freqs = np.array([r['freq_khz'] for r in self._data_groups]) if self._data_groups else np.array([])
        v_exps = np.array([r['v_exp'] for r in self._data_groups]) if self._data_groups else np.array([])

        # 温度-声速图（始终绘制）
        fig1 = Figure(figsize=(3.5, 2.2), dpi=100)
        fig1.set_facecolor('#FFFFFF')
        ax1 = fig1.add_subplot(111, facecolor='#FFFFFF')
        fit1 = self._draw_fit_chart(ax1, temps, v_exps, "温度 (℃)", "实验声速 (m/s)", "温度-声速")
        canvas1 = FigureCanvas(fig1)

        # 图表上方显示拟合方程
        chart1_box = QVBoxLayout()
        chart1_box.setSpacing(2)
        eq1_label = QLabel()
        eq1_label.setStyleSheet("color: #000000; font-size: 12px; padding: 2px 4px; background: transparent;")
        if fit1 is not None:
            slope, intercept, r = fit1
            sign = '+' if intercept >= 0 else '-'
            eq1_label.setText(f"y = {slope:.4f}x {sign} {abs(intercept):.4f}    R = {r:.4f}")
        chart1_box.addWidget(eq1_label)
        chart1_box.addWidget(canvas1)
        charts_v.addLayout(chart1_box)

        # 频率-声速图（始终绘制）
        fig2 = Figure(figsize=(3.5, 2.2), dpi=100)
        fig2.set_facecolor('#FFFFFF')
        ax2 = fig2.add_subplot(111, facecolor='#FFFFFF')
        self._draw_fit_chart(ax2, freqs, v_exps, "频率 (kHz)", "实验声速 (m/s)", "频率-声速", show_fit=False)
        canvas2 = FigureCanvas(fig2)

        chart2_box = QVBoxLayout()
        chart2_box.setSpacing(2)
        chart2_box.addWidget(canvas2)
        charts_v.addLayout(chart2_box)

        top.addLayout(charts_v)
        main_layout.addLayout(top, stretch=1)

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

        # 导出右侧两张图（温度-声速图 / 频率-声速图）为 PNG
        _chart_btn_style = (
            "QPushButton { background-color: #F9FAFC; border: 1px solid #3182CE; "
            "color: #3182CE; padding: 4px 12px; }"
            "QPushButton:hover { background-color: #F5F7FA; }"
        )
        export_temp_btn = QPushButton("导出温度-声速图(PNG)")
        export_temp_btn.setStyleSheet(_chart_btn_style)
        export_temp_btn.clicked.connect(lambda: self._export_chart(fig1, "温度-声速图"))
        btn_row.addWidget(export_temp_btn)

        export_chart_btn = QPushButton("导出频率-声速图(PNG)")
        export_chart_btn.setStyleSheet(_chart_btn_style)
        export_chart_btn.clicked.connect(lambda: self._export_chart(fig2, "频率-声速图"))
        btn_row.addWidget(export_chart_btn)

        export_btn = QPushButton("导出CSV")
        export_btn.setStyleSheet(
            "QPushButton { background-color: #F9FAFC; border: 1px solid #3182CE; "
            "color: #3182CE; padding: 4px 12px; }"
            "QPushButton:hover { background-color: #F5F7FA; }"
        )
        export_btn.clicked.connect(lambda: self._export_groups_csv(table))
        btn_row.addWidget(export_btn)

        clear_btn = QPushButton("清空记录")
        clear_btn.setStyleSheet(
            "QPushButton { background-color: #F9FAFC; border: 1px solid #E53E3E; "
            "color: #E53E3E; padding: 4px 12px; }"
            "QPushButton:hover { background-color: #F5F7FA; }"
        )
        clear_btn.clicked.connect(lambda: self._clear_groups(dialog, table))
        btn_row.addWidget(clear_btn)

        close_btn = QPushButton("关闭")
        close_btn.clicked.connect(dialog.accept)
        btn_row.addWidget(close_btn)

        main_layout.addLayout(btn_row)

        # 关闭时保存实验结论
        def _on_dialog_finished(result):
            self._experiment_conclusion = conclusion_text.toPlainText()

        dialog.finished.connect(_on_dialog_finished)
        # 默认全屏（最大化）打开：宽表 + 右侧图表需要足够宽度，否则最右「操作」列被挤压看不到
        dialog.setWindowFlags(
            dialog.windowFlags() | Qt.WindowMinimizeButtonHint | Qt.WindowMaximizeButtonHint
        )
        dialog.showMaximized()
        dialog.exec_()
        self._groups_dialog = None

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
        if show_fit and len(x) >= 2:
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
        with open(path, 'w', newline='', encoding='utf-8-sig') as f:
            writer = csv.writer(f)
            # 写表头
            headers = [table.horizontalHeaderItem(j).text()
                       for j in range(table.columnCount())]
            writer.writerow(headers)
            # 写数据
            for i in range(table.rowCount()):
                row = [table.item(i, j).text() if table.item(i, j) else ""
                       for j in range(table.columnCount())]
                # 跳过全空行
                if any(cell for cell in row):
                    writer.writerow(row)
        self.chat_display.append(f"[系统] 数据组已导出到 {path}")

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

    def _clear_groups(self, dialog, table):
        """清空数据组"""
        self._data_groups.clear()
        table.setRowCount(16)  # 保留占位行
        self.chat_display.append("[系统] 数据组已清空")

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
        plt.rcParams['font.sans-serif'] = ['SimHei', 'Microsoft YaHei']
        plt.rcParams['axes.unicode_minus'] = False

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

    @staticmethod
    def _merge_duplicates(dist, voice):
        """合并连续相同声压的点：距离取平均，声压保留"""
        if len(dist) == 0:
            return np.array([]), np.array([])
        d, v = np.array(dist), np.array(voice)
        m_dist, m_voice = [], []
        start = 0
        for i in range(1, len(v)):
            if v[i] != v[start]:
                m_dist.append(np.mean(d[start:i]))
                m_voice.append(v[start])
                start = i
        m_dist.append(np.mean(d[start:]))
        m_voice.append(v[start])
        return np.array(m_dist), np.array(m_voice)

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

        # 记录温度频率变更（去重：与上次不同才记录）
        current = (temperature, freq_khz)
        if not self._temp_freq_records or self._temp_freq_records[-1] != current:
            self._temp_freq_records.append(current)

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
        self._pan_active = True
        self._pan_x0 = event.xdata
        self._pan_y0 = event.ydata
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
        dx = event.xdata - self._pan_x0
        dy = event.ydata - self._pan_y0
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

    def _draw_chart(self):
        """绘制图表"""
        if len(self.distance_data) == 0:
            return

        # 读取初始读数 (mm)
        try:
            init_reading = float(self.init_read_input.text())
        except (ValueError, AttributeError):
            init_reading = 60.0

        # 合并连续相同声压的点后绘制，横坐标转为 mm（原始 cm × 10 + 初始读数）
        mx_raw, my = self._merge_duplicates(self.distance_data, self.voice_data)
        mx = np.array(mx_raw) * 10.0 + init_reading
        self.ax.clear()
        self.ax.scatter(mx, my, c='#3182CE', s=20, alpha=0.7, zorder=5)

        # 绘制所有拟合曲线
        for fc in self.fit_curves:
            curve = fc['curve']
            fdist = fc.get('dist')
            if curve is not None and fdist is not None and len(curve) == len(fdist):
                freq_khz = fc['freq'] / 1000.0
                fdist_mm = np.array(fdist) * 10.0 + init_reading
                self.ax.plot(fdist_mm, curve, color='#E53E3E',
                             linewidth=2, linestyle='-', zorder=4)

        # 图表上方状态行：最新点 + 最低点坐标（最低点只在上方显示坐标，曲线图上不再画倒三角）
        if len(mx) > 0:
            min_idx = np.argmin(my)
            min_x, min_y = mx[min_idx], my[min_idx]
            label_text = f"最新点: ({mx[-1]:.1f} mm, {my[-1]:.2f} dB)  |  最低点: ({min_x:.1f} mm, {min_y:.2f} dB)"
            if label_text != self.latest_point_label.text():
                self.latest_point_label.setText(label_text)

        # 通用样式
        self.ax.set_xlabel("距离 (mm)", color='#000000', fontsize=10, labelpad=6)
        self.ax.set_ylabel("声压 (dB)", color='#000000', fontsize=10, labelpad=6)
        # 声压标题固定在绘图区最左侧，不随刻度数字宽度变化而被挤压
        self.ax.yaxis.set_label_coords(-0.12, 0.5)
        self.ax.xaxis.set_major_formatter(plt.FormatStrFormatter('%.1f'))
        self.ax.yaxis.set_major_formatter(plt.FormatStrFormatter('%.2f'))
        self.ax.tick_params(colors='#000000', labelsize=9)
        self.ax.grid(True, alpha=0.9, color='#CBD5E0', linestyle=(0, (1, 1)))
        for spine in self.ax.spines.values():
            spine.set_color('#E5E7EB')

        # 给坐标轴留出余量
        if len(mx) > 0 and not self._pan_active:
            xpad = (mx.max() - mx.min()) * 0.1 + 1.0
            ypad = (my.max() - my.min()) * 0.15 + 0.01
            self.ax.set_xlim(mx.min() - xpad, mx.max() + xpad)
            self.ax.set_ylim(my.min() - ypad, my.max() + ypad)

        self.ax.set_position([0.13, 0.24, 0.84, 0.70])
        self.canvas.draw()
        self.canvas.flush_events()

        # 清理增量缓存
        self._chart_scatter_obj = None
        self._chart_line_obj = None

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