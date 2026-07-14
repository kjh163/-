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
    QFrame, QSpinBox, QDoubleSpinBox, QAbstractSpinBox, QMessageBox, QDialog
)
from PyQt5.QtCore import Qt, QSize, pyqtSignal, QTimer
from PyQt5.QtGui import QFont, QColor, QTextCursor
from matplotlib.backends.backend_qt5agg import FigureCanvasQTAgg as FigureCanvas
from matplotlib.figure import Figure
import matplotlib.pyplot as plt

from .ai_thread import AIThread
from .fitting_thread import FittingThread
from .serial_protocol import SerialProtocol
from waveform_model.manager import WaveformModelManager
from waveform_model.ui import WaveformModelUI
from .theme import THEME, btn_style, card_qss, lbl_qss, val_qss
from experiment_report.ui import ExperimentReportDialog



class PreviewWindow(QMainWindow):
    """完整功能预览窗口"""

    # AI 信号
    ai_token_received = pyqtSignal(str)
    ai_complete = pyqtSignal(str)
    ai_error = pyqtSignal(str)
    plan_generated = pyqtSignal(str)

    # 拟合信号
    fit_complete = pyqtSignal(dict)
    fit_error = pyqtSignal(str)

    # 串口信号 (voice_db: dB精度0.01, time_s: 秒精度0.01)
    serial_data_received = pyqtSignal(float, float)
    serial_error = pyqtSignal(str)

    def __init__(self):
        super().__init__()
        self.setWindowTitle("声速测量实验上位机")
        self.setMinimumSize(QSize(780, 620))

        # AI 线程
        self.ai_thread = AIThread()
        self.ai_thread.on_token = self._on_ai_token
        self.ai_thread.on_complete = self._on_ai_complete
        self.ai_thread.on_error = self._on_ai_error
        self.ai_thread.on_plan_generated = self._on_plan_generated

        # Task 模式
        self._task_mode = False
        self._task_goal = ""
        self._task_iterations = 0
        self._task_max = 10
        self._task_response_history = []

        # 拟合线程
        self.fitting_thread = FittingThread()
        self.fitting_thread.on_fit_complete = self._on_fit_complete
        self.fitting_thread.on_error = self._on_fit_error

        # 串口协议
        self.serial_protocol = SerialProtocol()
        self.serial_protocol.on_data_received = self._on_serial_data
        self.serial_protocol.on_error = self._on_serial_error

        # 连接信号
        self.ai_token_received.connect(self._handle_ai_token)
        self.ai_complete.connect(self._handle_ai_complete)
        self.ai_error.connect(self._handle_ai_error)
        self.plan_generated.connect(self._handle_plan_generated)
        self.fit_complete.connect(self._handle_fit_complete)
        self.fit_error.connect(self._handle_fit_error)
        self.serial_data_received.connect(self._handle_serial_data)
        self.serial_error.connect(self._handle_serial_error)

        # 当前 AI 响应
        self.current_ai_response = ""
        self._plan_buf = ""
        self.current_plan = None

        # 计划执行状态
        self._plan_steps = []
        self._plan_step_index = 0
        self._plan_timer = None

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
        self._cached_init_reading = 121.70

        # 实验评分跟踪
        self._init_read_error_count = 0   # 初始读数错误次数
        self._temp_freq_records = []       # [(temp, freq_khz), ...] 每次变更记录
        self._did_refresh = False          # 是否已刷新恢复出厂设置
        self._min_point_readings = []      # 极小值点读数记录 (mm)（兼容旧逻辑）
        self._data_groups = []             # 整组数据记录 [{temp, freq, pts[4], half_wl, wl, v_exp, v_theory, error}, ...]

        # 标准数据库（懒加载，首次打开报告时初始化）
        self._standards_manager = None
        self._standard_point = None       # 当前温度/频率对应的标准插值点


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

        # 防止程序化更新端口列表时触发 currentTextChanged
        self._updating_ports = False

        # 图表增量更新缓存
        self._chart_scatter_obj = None
        self._chart_line_obj = None

        main_widget = QWidget()
        self.setCentralWidget(main_widget)
        main_layout = QVBoxLayout(main_widget)
        main_layout.setContentsMargins(4, 4, 4, 4)
        main_layout.setSpacing(2)

        # ═══ 左列：串口参数(上) + 控制面板(下)，等宽等高 ═══
        left_col = QSplitter(Qt.Vertical)
        left_col.setHandleWidth(2)
        left_col.addWidget(self._create_serial_panel())
        left_col.addWidget(self._create_control_panel())
        left_col.setSizes([300, 400])

        # ═══ 右列：波形图(上，较高) + AI助手(下，较矮) ═══
        right_col = QSplitter(Qt.Vertical)
        right_col.setHandleWidth(2)
        right_col.addWidget(self._create_chart_panel())
        right_col.addWidget(self._create_ai_panel())
        right_col.setSizes([500, 250])

        # ═══ 主布局：左列 + 右列 ═══
        main_splitter = QSplitter(Qt.Horizontal)
        main_splitter.setHandleWidth(2)
        main_splitter.addWidget(left_col)
        main_splitter.addWidget(right_col)
        main_splitter.setSizes([240, 800])
        main_layout.addWidget(main_splitter)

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

        # 启动后自动加载 dataset 目录到 RAG
        QTimer.singleShot(1000, self._auto_load_rag)

    def _create_serial_panel(self) -> QWidget:
        """左上角串口参数区（无标题）"""
        widget = QWidget()
        widget.setStyleSheet("QWidget { background-color: #22262e; }")
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(4, 0, 4, 0)
        layout.setSpacing(1)

        # ── 端口 ──
        r0 = QHBoxLayout(); r0.setSpacing(1)
        port_lbl = QLabel("端口")
        port_lbl.setFixedWidth(32)
        r0.addWidget(port_lbl)
        self.port_combo = QComboBox()
        self.port_combo.addItems(["COM3", "COM4", "COM6", "COM9", "COM10"])
        self.port_combo.setCurrentText("COM9")
        self.port_combo.setFixedWidth(100)
        self.port_combo.currentTextChanged.connect(self._on_port_changed)
        r0.addWidget(self.port_combo)
        r0.addStretch()
        layout.addLayout(r0)

        # ── 修正值（隐藏，通过 run.py --correction 设置） ──
        r1 = QHBoxLayout(); r1.setSpacing(4)
        corr_lbl = QLabel("修正值")
        corr_lbl.setFixedWidth(56)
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

        layout.addSpacing(48)

        # ── 初始读数 ──
        r2 = QHBoxLayout(); r2.setSpacing(4)
        init_lbl = QLabel("初始读数(mm)")
        r2.addWidget(init_lbl)
        self.init_read_input = QLineEdit("121.70")
        self.init_read_input.setFixedWidth(100)
        self.init_read_input.setAlignment(Qt.AlignCenter)
        self.init_read_input.setToolTip("标准值 121.70mm，偏离超过 20mm 无法输入")
        self.init_read_input.editingFinished.connect(self._on_init_reading_changed)
        r2.addWidget(self.init_read_input)
        r2.addStretch()
        layout.addLayout(r2)

        # ── 连接行：重新连接 + 状态 ──
        r3 = QHBoxLayout(); r3.setSpacing(6)
        self.connect_btn = QPushButton("重新连接")
        self.connect_btn.setObjectName("connect_btn")
        self.connect_btn.setFixedWidth(100)
        self.connect_btn.clicked.connect(self._toggle_connection)
        r3.addWidget(self.connect_btn)
        self.status_label = QLabel("● 未连接")
        self.status_label.setStyleSheet("color: #80868e;")
        r3.addWidget(self.status_label)
        r3.addStretch()
        layout.addLayout(r3)

        return widget

    def _create_chart_panel(self) -> QWidget:
        """右上角：波形图 + 参数输入（温度/频率/极小值点读数/生成报告）"""
        widget = QWidget()
        widget.setStyleSheet("QWidget { background-color: #1a1d23; }")
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)

        # ── 图表 ──
        plt.rcParams['font.sans-serif'] = ['SimHei', 'Microsoft YaHei']
        plt.rcParams['axes.unicode_minus'] = False

        self.figure = Figure(figsize=(6, 4), dpi=100, facecolor='#1a1d23')
        self.canvas = FigureCanvas(self.figure)
        self.canvas.setStyleSheet("background-color: #1a1d23;")
        layout.addWidget(self.canvas, stretch=1)

        self.ax = self.figure.add_subplot(111, facecolor='#1e2128')
        self.ax.set_xlabel("距离 (mm)", color='#80868e', fontsize=8, labelpad=0)
        self.ax.set_ylabel("声压 (dB)", color='#80868e', fontsize=8)
        self.ax.set_title("声压-距离曲线", color='#c0c5ce', fontsize=8, pad=8)
        self.ax.tick_params(colors='#5a5f67', labelsize=9)
        self.ax.grid(True, alpha=0.15, color='#363b44')
        for spine in self.ax.spines.values():
            spine.set_color('#2d323a')

        self.figure.tight_layout()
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

        # ── 极小值点读数（前4个） ──
        param_min_row = QHBoxLayout(); param_min_row.setSpacing(6)
        param_min_row.setContentsMargins(8, 0, 0, 0)

        min_lbl = QLabel("极小值点读数(mm)")
        param_min_row.addWidget(min_lbl)

        self.min_table = QTableWidget()
        self.min_table.setRowCount(2)
        self.min_table.setColumnCount(4)
        self.min_table.setFixedWidth(302)
        self.min_table.setFixedHeight(50)
        self.min_table.horizontalHeader().setVisible(False)
        self.min_table.verticalHeader().setVisible(False)
        self.min_table.setEditTriggers(QTableWidget.DoubleClicked)
        self.min_table.setSelectionMode(QTableWidget.NoSelection)
        self.min_table.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.min_table.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.min_table.horizontalHeader().setSectionResizeMode(QHeaderView.Fixed)
        for i in range(4):
            self.min_table.setColumnWidth(i, 75)
        self.min_table.verticalHeader().setSectionResizeMode(QHeaderView.Fixed)
        self.min_table.setRowHeight(0, 24)
        self.min_table.setRowHeight(1, 24)
        self.min_table.setStyleSheet(
            "QTableWidget {"
            "  background-color: #1e2128;"
            "  gridline-color: #3a3f47;"
            "  color: #c0c5ce;"
            "  font-size: 11px;"
            "  border: 1px solid #3a3f47;"
            "}"
            "QTableWidget::item {"
            "  border: 1px solid #2d323a;"
            "  padding: 2px;"
            "}"
        )
        for i in range(4):
            header_item = QTableWidgetItem(f"第{i+1}个")
            header_item.setTextAlignment(Qt.AlignCenter)
            header_item.setForeground(QColor("#80868e"))
            header_item.setFlags(header_item.flags() & ~Qt.ItemIsEditable)
            self.min_table.setItem(0, i, header_item)
            # 实测值输入行（橙色），可双击编辑
            meas_item = QTableWidgetItem("")
            meas_item.setTextAlignment(Qt.AlignCenter)
            meas_item.setForeground(QColor("#ff9944"))
            self.min_table.setItem(1, i, meas_item)
        param_min_row.addWidget(self.min_table)

        param_min_row.addStretch()

        layout.addLayout(param_min_row)

        # ── 温度 + 频率 ──
        param_row1 = QHBoxLayout(); param_row1.setSpacing(3)
        param_row1.setContentsMargins(8, 0, 0, 0)

        temp_lbl = QLabel("温度(℃）")
        param_row1.addWidget(temp_lbl)

        self.temp_input = QDoubleSpinBox()
        self.temp_input.setRange(0.0, 100.0)
        self.temp_input.setValue(30.0)
        self.temp_input.setDecimals(1)
        self.temp_input.setSingleStep(0.1)
        self.temp_input.setButtonSymbols(QAbstractSpinBox.NoButtons)
        self.temp_input.setFixedHeight(24)
        self.temp_input.setFixedWidth(52)
        param_row1.addWidget(self.temp_input)

        freq_lbl = QLabel("频率(kHz)")
        param_row1.addWidget(freq_lbl)

        self.freq_input = QDoubleSpinBox()
        self.freq_input.setRange(0.1, 100.0)
        self.freq_input.setValue(1.5)
        self.freq_input.setDecimals(1)
        self.freq_input.setSingleStep(0.1)
        self.freq_input.setButtonSymbols(QAbstractSpinBox.NoButtons)
        self.freq_input.setFixedHeight(24)
        self.freq_input.setFixedWidth(52)
        param_row1.addWidget(self.freq_input)

        # 记录整组数据 + 处理数据组 + 生成报告
        self.record_group_btn = QPushButton("记录整组数据")
        self.record_group_btn.setFixedHeight(24)
        self.record_group_btn.setStyleSheet(
            "QPushButton { background-color: #2d3520; border: 1px solid #8ab44a; "
            "color: #8ab44a; font-size: 10px; padding: 0 6px; }"
            "QPushButton:hover { background-color: #3d4520; }"
        )
        self.record_group_btn.clicked.connect(self._record_data_group)
        param_row1.addWidget(self.record_group_btn)

        self.process_groups_btn = QPushButton("处理数据组")
        self.process_groups_btn.setFixedHeight(24)
        self.process_groups_btn.setStyleSheet(
            "QPushButton { background-color: #2d3035; border: 1px solid #6a8ab4; "
            "color: #8ab4e8; font-size: 10px; padding: 0 6px; }"
            "QPushButton:hover { background-color: #2d3540; }"
        )
        self.process_groups_btn.clicked.connect(self._process_data_groups)
        param_row1.addWidget(self.process_groups_btn)

        report_btn = QPushButton("生成报告")
        report_btn.setFixedWidth(72)
        report_btn.setFixedHeight(24)
        report_btn.setStyleSheet("""
            QPushButton {
                background-color: #3d3520;
                border: 1px solid #e8b44a;
                color: #e8b44a;
                font-weight: bold;
                font-size: 11px;
                padding: 2px 8px;
            }
            QPushButton:hover { background-color: #4d4530; }
        """)
        report_btn.clicked.connect(self._open_report)
        param_row1.addWidget(report_btn)

        param_row1.addStretch()
        layout.addLayout(param_row1)

        return widget

    def _create_realtime_panel(self) -> QGroupBox:
        """实时数据"""
        group = QGroupBox("实时数据")
        layout = QVBoxLayout(group)
        layout.setContentsMargins(8, 6, 8, 6)
        layout.setSpacing(4)

        _card_qss = "QFrame { background-color: #1a1d23; border: 1px solid #2d323a; border-radius: 4px; }"
        _lbl_qss = "color: #5a5f67; font-size: 9px; border: none; background: transparent;"
        _val_qss = "color: #e8b44a; font-size: 13px; font-weight: bold; font-family: 'Cascadia Code', monospace; border: none; background: transparent;"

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
        fit_title.setStyleSheet("color: #e8b44a; font-size: 10px; font-weight: bold; margin-top: 2px;")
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
        lbl.setStyleSheet("color: #80868e; font-size: 10px;")
        return lbl

    def _create_control_panel(self) -> QWidget:
        """控制面板 - 精简版"""
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)

        # ── 控制面板 ──
        ctrl_group = QGroupBox("控制面板")
        ctrl_layout = QVBoxLayout(ctrl_group)
        ctrl_layout.setContentsMargins(6, 6, 6, 4)
        ctrl_layout.setSpacing(1)

        # 方向切换按钮（点击翻转）
        row1 = QHBoxLayout()
        row1.setSpacing(6)

        self.dir_btn = QPushButton("前进")
        self.dir_btn.setMinimumHeight(28)
        self.dir_btn.setFixedWidth(64)
        self.dir_btn.setStyleSheet("""
            QPushButton {
                background-color: #2a5a3a;
                border: 1px solid #3a7a4a;
                color: #c0e0c0;
                font-weight: bold;
                font-size: 13px;
                padding: 2px 4px;
            }
            QPushButton:hover { background-color: #3a7a4a; }
        """)
        self.dir_btn.clicked.connect(self._toggle_direction)
        row1.addWidget(self.dir_btn)

        spd_lbl = QLabel("速度")
        spd_lbl.setFixedWidth(28)
        row1.addWidget(spd_lbl)

        self.speed_input = QSpinBox()
        self.speed_input.setRange(0, 255)
        self.speed_input.setValue(128)
        self.speed_input.setButtonSymbols(QAbstractSpinBox.NoButtons)
        self.speed_input.setFixedWidth(48)
        row1.addWidget(self.speed_input)

        ctrl_layout.addLayout(row1)

        # 急停 + 复位
        row2 = QHBoxLayout()
        row2.setSpacing(4)

        self.estop_btn = QPushButton("急停")
        self.estop_btn.setObjectName("estop_btn")
        self.estop_btn.setMinimumHeight(32)
        self.estop_btn.setStyleSheet("""
            QPushButton {
                background-color: #8b3a3a;
                border: 1px solid #a04040;
                color: #e0d0d0;
                font-weight: bold;
            }
            QPushButton:hover { background-color: #a04040; }
        """)
        self.estop_btn.clicked.connect(self._send_estop)
        row2.addWidget(self.estop_btn)

        self.reset_btn = QPushButton("复位")
        self.reset_btn.setMinimumHeight(32)
        self.reset_btn.clicked.connect(self._send_reset)
        row2.addWidget(self.reset_btn)

        ctrl_layout.addLayout(row2)

        # 测量控制
        row4 = QHBoxLayout()
        row4.setSpacing(4)

        self.start_measure_btn = QPushButton("开始测量")
        self.start_measure_btn.setObjectName("start_measure_btn")
        self.start_measure_btn.setMinimumHeight(30)
        self.start_measure_btn.clicked.connect(self._start_measurement)
        row4.addWidget(self.start_measure_btn)

        self.stop_measure_btn = QPushButton("停止测量")
        self.stop_measure_btn.setObjectName("stop_measure_btn")
        self.stop_measure_btn.setMinimumHeight(30)
        self.stop_measure_btn.clicked.connect(self._stop_measurement)
        row4.addWidget(self.stop_measure_btn)

        ctrl_layout.addLayout(row4)

        # 清空波形图
        row_clear = QHBoxLayout()
        row_clear.setSpacing(4)

        self.clear_data_btn = QPushButton("清空波形图")
        self.clear_data_btn.setMinimumHeight(28)
        self.clear_data_btn.clicked.connect(self._clear_data)
        row_clear.addWidget(self.clear_data_btn)

        ctrl_layout.addLayout(row_clear)


        # 极小值点（自动从每次测量数据中提取）
        self._min_points_list = []  # 所有极小值点位置(cm)

        # 退出登录
        logout_btn = QPushButton("切换用户 / 退出登录")
        logout_btn.setMinimumHeight(24)
        logout_btn.setStyleSheet("""
            QPushButton {
                background: transparent;
                border: 1px solid #4a505a;
                border-radius: 3px;
                color: #80868e;
                font-size: 10px;
                padding: 2px 4px;
            }
            QPushButton:hover { border-color: #ff6b6b; color: #ff6b6b; }
        """)
        logout_btn.clicked.connect(self._logout)
        ctrl_layout.addWidget(logout_btn)

        layout.addWidget(ctrl_group)

        # 隐藏日志控件（_log 方法仍需要）
        self.log_text = QTextEdit()
        self.log_text.setReadOnly(True)

        return widget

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

    def _create_ai_panel(self) -> QGroupBox:
        """右下角：AI 分析助手（聊天框左 + 按钮右）"""
        group = QGroupBox("AI 分析助手")
        outer = QHBoxLayout(group)
        outer.setContentsMargins(6, 6, 6, 6)
        outer.setSpacing(6)

        # ── 左侧：聊天区域 ──
        left = QVBoxLayout()
        left.setSpacing(4)

        self.chat_display = QTextEdit()
        self.chat_display.setReadOnly(True)
        self.chat_display.setMinimumHeight(120)
        self.chat_display.setStyleSheet("font-size: 11px;")
        left.addWidget(self.chat_display)

        self.input_field = QLineEdit()
        self.input_field.setPlaceholderText("输入指令，例如：将速度调为50...")
        self.input_field.setFixedHeight(24)
        self.input_field.returnPressed.connect(self._send_message)
        left.addWidget(self.input_field)

        outer.addLayout(left, stretch=1)

        # ── 右侧：按钮（竖向排列） ──
        right = QVBoxLayout()
        right.setSpacing(6)


        analyze_btn = QPushButton("实验智能\n分析")
        analyze_btn.setFixedWidth(90)
        analyze_btn.setFixedHeight(48)
        analyze_btn.setStyleSheet("""
            QPushButton {
                background-color: #2a3a5a;
                border: 1px solid #4a6a9a;
                color: #a0c0e0;
                font-weight: 600;
            }
            QPushButton:hover { background-color: #3a4a6a; }
        """)
        analyze_btn.clicked.connect(self._quick_analyze)
        right.addWidget(analyze_btn)

        right.addStretch()
        outer.addLayout(right)

        # RAG 管理器（后台自动加载）
        self.rag_manager = self.ai_thread.rag_manager

        return group

    def _send_message(self):
        """发送消息给 AI（以 /task 开头进入自主循环模式）"""
        message = self.input_field.text().strip()
        if not message:
            return

        # Task 模式：/task 或 /t 开头
        if message.startswith("/task ") or message.startswith("/t "):
            goal = message.split(" ", 1)[1].strip()
            self._task_mode = True
            self._task_goal = goal
            self._task_iterations = 0
            self._task_response_history = []
            self.chat_display.append(f"[用户] /task {goal}")
            self.input_field.clear()
            status = self._get_status_context()
            full_prompt = f"{status}\n\n目标: {goal}\n\n当前是Task模式。如果目标需要操作设备（测量、调速、换向等），请分析状态后生成PLAN_JSON逐步完成。如果目标只是聊天、问候或不涉及操作，直接回答即可，不要生成PLAN_JSON。完成后给出总结。"
            rag_context = ""
            try:
                rag_context = self.ai_thread.rag_manager.get_context(goal)
            except Exception:
                pass
            self.current_ai_response = ""
            self._plan_buf = ""
            self.ai_thread.send_message(full_prompt, rag_context=rag_context)
            return

        # 普通模式
        self.chat_display.append(f"[用户] {message}")
        self.input_field.clear()

        status = self._get_status_context()
        full_prompt = f"{status}\n\n用户问题: {message}"

        rag_context = ""
        try:
            rag_context = self.ai_thread.rag_manager.get_context(message)
        except Exception:
            pass

        self.current_ai_response = ""
        self._plan_buf = ""
        self.ai_thread.send_message(full_prompt, rag_context=rag_context)

    def _quick_analyze(self):
        """快速分析波形"""
        self.chat_display.append("[用户] 分析当前波形")
        self.current_ai_response = ""
        self._plan_buf = ""
        status = self._get_status_context()
        prompt = f"{status}\n\n请分析上述实验数据，给出诊断结果和操作建议。"
        rag_context = ""
        try:
            rag_context = self.ai_thread.rag_manager.get_context(prompt)
        except Exception:
            pass
        self.ai_thread.send_message(prompt, rag_context=rag_context)

    def _get_status_context(self) -> str:
        """收集当前实验状态，供 AI 分析时参考"""
        parts = ["[实验状态]"]

        # 距离
        parts.append(f"当前显示距离: {self._display_mm():.1f}mm")

        # 温度 / 频率
        if hasattr(self, 'temp_input'):
            parts.append(f"温度: {self.temp_input.value():.1f}°C")
        if hasattr(self, 'freq_input'):
            parts.append(f"频率: {self.freq_input.value():.2f}kHz")

        # 方向 / 速度
        dir_str = "前进" if self._dir_value == 1 else "后退"
        parts.append(f"方向: {dir_str}")
        if hasattr(self, 'speed_input'):
            parts.append(f"速度: {self.speed_input.value()}")

        # 初始读数
        try:
            parts.append(f"初始读数: {float(self.init_read_input.text()):.2f}mm")
        except (ValueError, AttributeError):
            pass

        # 测量状态
        parts.append(f"测量状态: {'测量中' if self.is_measuring else '已停止'}")
        parts.append(f"数据点数: {len(self.distance_data)}")

        # 串口状态
        parts.append(f"串口: {'已连接' if self.serial_protocol.is_connected else '未连接'}")

        # 拟合结果
        if self.fit_result:
            r2 = self.fit_result.get('r_squared', 0)
            freq = self.fit_result.get('frequency', 0)
            parts.append(f"拟合R²: {r2:.4f}, 频率: {freq:.2f}Hz")

        return " | ".join(parts)

    def _quick_generate_plan(self):
        """快速生成计划"""
        self.chat_display.append("[用户] 请生成一个测量声速的操作计划")
        self.current_ai_response = ""
        self._plan_buf = ""
        self.ai_thread.generate_plan("请生成一个测量声速的操作计划")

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
        self.status_label.setStyleSheet("color: #80868e;")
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
            self.status_label.setStyleSheet("color: #5ac87a;")
            self._log(f"[SERIAL] 连接成功: {port} @ {baud}")
            self._port_refresh_timer.stop()
        else:
            self.connect_btn.setText("重新连接")
            self.status_label.setText("● 未连接")
            self.status_label.setStyleSheet("color: #80868e;")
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
            self._cached_init_reading = 121.70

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

    def _update_dir_btn(self):
        """更新方向按钮文字和样式"""
        if self._dir_value == 1:
            self.dir_btn.setText("前进")
            self.dir_btn.setStyleSheet("""
                QPushButton {
                    background-color: #2a5a3a;
                    border: 1px solid #3a7a4a;
                    color: #c0e0c0;
                    font-weight: bold;
                    font-size: 13px;
                    padding: 2px 4px;
                }
                QPushButton:hover { background-color: #3a7a4a; }
            """)
        else:
            self.dir_btn.setText("后退")
            self.dir_btn.setStyleSheet("""
                QPushButton {
                    background-color: #5a3a2a;
                    border: 1px solid #7a4a3a;
                    color: #e0c0c0;
                    font-weight: bold;
                    font-size: 13px;
                    padding: 2px 4px;
                }
                QPushButton:hover { background-color: #7a4a3a; }
            """)

    def _send_estop(self):
        """发送急停命令 - 仅发送帧，不改变测量状态"""
        try:
            if not self.serial_protocol.is_connected:
                self.chat_display.append("[TX] 急停失败 | 串口未连接")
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
        self._draw_chart(show_markers=True)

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

        # ── 里程计累积：只在主动移动或测量时更新 ──
        if not hasattr(self, '_odometer_cm'):
            self._odometer_cm = 0.0
            self._odometer_base = 0.0
            self._last_distance_cm = 0.0
        active = self.is_measuring
        if active:
            prev_odo = self._odometer_cm
            # 归零检测：dist突然远小于之前里程(硬件计数器被急停重置)，只触发一次
            if dist_cm < prev_odo * 0.3 and prev_odo > 1.0 and not getattr(self, '_odo_reset_done', False):
                self._odometer_base = prev_odo
                self._odo_reset_done = True
                self.chat_display.append(f"[里程计] 计数器归零，基值={self._odometer_base:.2f}cm")
            # 新数据是增量，方向决定加减
            move_dir = self._dir_value  # 1=前进, 0=后退（使用控制面板方向）
            if move_dir == 0:
                self._odometer_cm = self._odometer_base - dist_cm
            else:
                self._odometer_cm = self._odometer_base + dist_cm
            self._last_distance_cm = self._odometer_cm



        # ── 限位保护：500mm 和初始读数(零点)作为前后边界 ──
        init_reading = self._cached_init_reading
        try:
            display_mm = self._display_mm()
            moving = self.is_measuring
            # 前端边界：超过500mm急停，自动切换为后退
            if display_mm > 500.0 and moving:
                self._dir_value = 0
                self._update_dir_btn()
                self.chat_display.append(f"[限位] 距离 {display_mm:.1f}mm 超过 500mm，自动急停 (方向已切换为后退)")
                self._stop_measurement()
                self._send_estop()
            # 后端边界：后退到达初始读数时弹出提示
            if display_mm <= init_reading and moving and self._dir_value == 0 and not getattr(self, '_zero_dialog_shown', False):
                self._zero_dialog_shown = True
                # 先急停，再弹窗询问
                self._stop_measurement()
                self._send_estop()
                reply = QMessageBox.question(
                    self, "零点限位",
                    f"已到达初始读数({init_reading:.1f}mm，当前{display_mm:.1f}mm)\n\n是否继续后退？",
                    QMessageBox.Yes | QMessageBox.No, QMessageBox.No
                )
                if reply == QMessageBox.Yes:
                    self.chat_display.append("[限位] 用户选择继续后退，零点限位已解除")
                    self._dir_value = 0
                    self._update_dir_btn()
                else:
                    self.chat_display.append("[限位] 已到达初始读数，方向已切换为前进")
                    self._dir_value = 1
                    self._update_dir_btn()
            # 回到初始读数以上时重置弹窗标记
            if display_mm > init_reading and getattr(self, '_zero_dialog_shown', False):
                self._zero_dialog_shown = False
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
        self.status_label.setStyleSheet("color: #80868e;")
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
        """初始读数输入框编辑完成时校验，并将当前位置设为初始位置"""
        STANDARD = 121.70
        try:
            val = float(self.init_read_input.text())
        except ValueError:
            self.chat_display.append("[警告] 初始读数格式无效，已恢复标准值 121.70mm")
            self.init_read_input.setText(f"{STANDARD:.2f}")
            self._init_read_error_count += 1
            return
        if abs(val - STANDARD) > 20.0:
            self.chat_display.append(f"[警告] 初始读数 {val:.2f}mm 偏离标准值 {STANDARD:.2f}mm 超过 20mm，已恢复标准值")
            self.init_read_input.setText(f"{STANDARD:.2f}")
            self._init_read_error_count += 1
            return
        # 将当前位置设为初始位置（里程计归零，默认前进方向）
        self._sync_position(0.0)
        self._refresh_cached_config()
        self._zero_dialog_shown = False
        self._dir_value = 1
        self._update_dir_btn()
        self.chat_display.append(f"[配置] 初始读数已更新: {val:.2f}mm，当前位置已设为初始位置")
        # 重绘图表：init_reading 变化会整体平移波形显示
        self._draw_chart(show_markers=True)

    def _refresh_init_reading(self):
        """刷新按钮：恢复初始读数为出厂设置 121.70mm，并将当前位置设为初始位置"""
        self.init_read_input.setText("121.70")
        self._did_refresh = True
        self._sync_position(0.0)
        self._refresh_cached_config()
        self._zero_dialog_shown = False
        self._dir_value = 1
        self._update_dir_btn()
        self.chat_display.append("[操作] 初始读数已恢复出厂设置 121.70mm，当前位置已设为初始位置")
        self._draw_chart(show_markers=True)

    # ═══ AI 回调 ═══

    def _on_ai_token(self, token: str):
        """AI 令牌回调（线程安全）"""
        self.ai_token_received.emit(token)

    def _handle_ai_token(self, token: str):
        """处理 AI 令牌 - 缓冲疑似 PLAN_JSON 的 token，确认后再显示"""
        was_empty = not self.current_ai_response
        self.current_ai_response += token

        resp = self.current_ai_response
        marker = "[PLAN_JSON]"

        # [PLAN_JSON] 完整出现 → 永久拦截
        if marker in resp:
            return

        # 检查尾部是否正在形成 marker 前缀
        matching_prefix = ""
        for n in range(len(marker), 1, -1):
            if resp.endswith(marker[:n]):
                matching_prefix = marker[:n]
                break
        if resp.endswith("["):
            matching_prefix = "["

        if matching_prefix:
            # 正在形成 → 缓冲，不显示
            self._plan_buf += token
            return

        # 不是 PLAN_JSON → 先释放缓冲区，再显示当前 token
        cursor = self.chat_display.textCursor()
        cursor.movePosition(QTextCursor.End)
        if was_empty:
            cursor.insertText("\n")
        if self._plan_buf:
            cursor.insertText(self._plan_buf)
            self._plan_buf = ""
        cursor.insertText(token)
        self.chat_display.setTextCursor(cursor)
        self.chat_display.verticalScrollBar().setValue(
            self.chat_display.verticalScrollBar().maximum()
        )

    def _on_ai_complete(self, response: str):
        """AI 完成回调"""
        self.ai_complete.emit(response)

    def _handle_ai_complete(self, response: str):
        """处理 AI 完成 - 丢弃 PLAN_JSON 缓冲，解析计划"""
        self._plan_buf = ""

        # Task 模式重复检测：连续3次相同响应则终止
        if self._task_mode:
            stripped = response.strip()
            self._task_response_history.append(stripped)
            if len(self._task_response_history) >= 3 and \
               self._task_response_history[-1] == self._task_response_history[-2] == self._task_response_history[-3]:
                self._task_mode = False
                self.chat_display.append(f"[Task] 检测到重复输出，自动停止: {self._task_goal}")
                return

        if "[PLAN_JSON]" in response:
            try:
                plan_part = response.split("[PLAN_JSON]")[1].strip()

                if plan_part.startswith('{'):
                    brace_count = 0
                    end_pos = 0
                    for i, char in enumerate(plan_part):
                        if char == '{':
                            brace_count += 1
                        elif char == '}':
                            brace_count -= 1
                            if brace_count == 0:
                                end_pos = i + 1
                                break

                    if end_pos > 0:
                        plan_str = plan_part[:end_pos]
                        plan = json.loads(plan_str)
                        self.current_plan = plan

                        self._execute_plan_from_chat(plan)
                    else:
                        self.chat_display.append("\n[系统] JSON 格式不完整")
                        self._task_mode = False
                else:
                    self.chat_display.append("\n[系统] 未找到有效的计划 JSON")
                    self._task_mode = False
            except (json.JSONDecodeError, IndexError) as e:
                self.chat_display.append(f"\n[系统] 计划解析失败: {str(e)}")
                self._task_mode = False
        else:
            self.chat_display.append("")
            # Task 模式且无 PLAN_JSON → 最终回答，结束循环
            if self._task_mode:
                self._task_mode = False
                self.chat_display.append(f"[Task] 任务完成: {self._task_goal}")

    def _on_ai_error(self, error: str):
        """AI 错误回调"""
        self.ai_error.emit(error)

    def _handle_ai_error(self, error: str):
        """处理 AI 错误"""
        self.chat_display.append(f"\n[错误] {error}")

    def _on_plan_generated(self, plan: str):
        """计划生成回调"""
        self.plan_generated.emit(plan)

    def _handle_plan_generated(self, plan: str):
        """处理生成的计划 - 自动执行"""
        try:
            plan_dict = plan if isinstance(plan, dict) else json.loads(plan)
            self.current_plan = plan_dict
            self._execute_plan_from_chat(plan_dict)
        except (json.JSONDecodeError, TypeError) as e:
            self.chat_display.append(f"\n[系统] 计划解析失败: {str(e)}")

    def closeEvent(self, event):
        """窗口关闭事件"""
        # 停止测量
        self.is_measuring = False

        # 释放 RAG 模型避免 tokenizers/PyTorch 线程池阻塞退出
        try:
            self.rag_manager.embedding_service.model = None
            self.rag_manager.embedding_service.tokenizer = None
            self.rag_manager.vector_store.index = None
        except Exception:
            pass

        # 停止计划执行
        if self._plan_timer and self._plan_timer.isActive():
            self._plan_timer.stop()

        # 停止响应检测定时器
        if self._response_timer.isActive():
            self._response_timer.stop()

        # 停止实时图表更新定时器
        if self._chart_update_timer.isActive():
            self._chart_update_timer.stop()

        # 断开串口
        if self.serial_protocol.is_connected:
            self.serial_protocol.disconnect()

        event.accept()

    def _execute_current_plan(self):
        """执行当前计划"""
        if not self.current_plan:
            self.chat_display.append("[系统] 没有可执行的计划")
            return

        if hasattr(self, 'exec_plan_btn'):
            self.exec_plan_btn.setEnabled(False)
        self._execute_plan_from_chat(self.current_plan)

    def _execute_plan_from_chat(self, plan):
        """从聊天窗口执行计划"""
        try:
            plan_dict = plan if isinstance(plan, dict) else json.loads(plan)
            steps = plan_dict.get('steps', [])

            if not steps:
                # 静默跳过空计划（非操作指令时 LLM 可能误生成空 PLAN_JSON）
                return

            # 初始化执行状态
            self._plan_steps = steps
            self._plan_step_index = 0
            self._plan_timer = QTimer(self)
            self._plan_timer.timeout.connect(self._execute_next_step)
            self._execute_next_step()

        except json.JSONDecodeError as e:
            self.chat_display.append(f"\n[系统] 计划解析失败: {str(e)}")
            self._task_mode = False
        except Exception as e:
            self.chat_display.append(f"\n[系统] 计划执行失败: {str(e)}")
            self._task_mode = False

    def _execute_next_step(self):
        """执行下一个步骤"""
        # 先停止 timer，防止重复触发
        self._plan_timer.stop()

        if self._plan_step_index >= len(self._plan_steps):
            if hasattr(self, 'exec_plan_btn'):
                self.exec_plan_btn.setEnabled(True)
            # Task 模式：计划执行完毕，发送更新状态继续循环
            if self._task_mode:
                self._continue_task_loop()
            return

        step = self._plan_steps[self._plan_step_index]
        action = step.get('action')
        params = step.get('params', {})
        delay = step.get('delay', 0.5)
        description = step.get('description', '')

        

        if action == 'set_direction':
            dir_val = params.get('dir', 1)
            self._dir_value = dir_val
            self._update_dir_btn()
            if self.serial_protocol.is_connected:
                self._send_control(dir_val)
        elif action == 'set_speed':
            speed_val = params.get('speed', 128)
            self.speed_input.setValue(speed_val)
            if self.serial_protocol.is_connected:
                self._send_control(self._dir_value)
        elif action == 'set_temperature':
            if hasattr(self, 'temp_input'):
                self.temp_input.setValue(params.get('value', 30.0))
        elif action == 'set_frequency':
            if hasattr(self, 'freq_input'):
                self.freq_input.setValue(params.get('value', 2.0))
        elif action == 'set_correction':
            if hasattr(self, 'corr_input'):
                self.corr_input.setText(str(params.get('value', 0.008)))
        elif action == 'set_init_reading':
            if hasattr(self, 'init_read_input'):
                self.init_read_input.setText(str(params.get('value', 121.70)))
            # 触发初始读数变更（归零+方向重置）
            self._on_init_reading_changed()
        elif action == 'start_measurement':
            self._start_measurement()
        elif action == 'stop_measurement':
            self._stop_measurement()
        elif action == 'estop':
            self._send_estop()
        elif action == 'reset':
            self._send_reset()
        elif action in ('find_min_point', 'prev_min_point', 'next_min_point'):
            self.chat_display.append(f"[系统] '{action}' 功能已移除，极小值点在测量时自动显示")
        elif action == 'clear_data':
            self._clear_data()
        elif action == 'refresh_init':
            self._refresh_init_reading()
        elif action == 'generate_report':
            self._open_report()
        elif action == 'delay':
            delay = params.get('seconds', 1.0)

        self._plan_step_index += 1

        # 继续下一步
        if delay > 0:
            self._plan_timer.start(int(delay * 1000))
        else:
            # delay=0 时直接执行下一步，不递归
            self._execute_next_step()

    def _continue_task_loop(self):
        """Task 模式：计划执行完后发送更新状态继续循环"""
        self._task_iterations += 1
        if self._task_iterations >= self._task_max:
            self.chat_display.append(f"[Task] 已达最大迭代次数({self._task_max})，停止")
            self._task_mode = False
            return

        status = self._get_status_context()
        prompt = f"{status}\n\nTask迭代{self._task_iterations}/{self._task_max}。目标: {self._task_goal}\n\n上一步操作已完成。请检查当前状态，判断目标是否达成。如需继续，生成下一步PLAN_JSON；如已完成，直接回答总结。"
        rag_context = ""
        try:
            rag_context = self.ai_thread.rag_manager.get_context(self._task_goal)
        except Exception:
            pass
        self.current_ai_response = ""
        self._plan_buf = ""
        self.ai_thread.send_message(prompt, rag_context=rag_context)

    # ═══ 数据管理方法 ═══

    def _open_report(self):
        """打开实验报告对话框"""
        freq_khz = self.freq_input.value() if hasattr(self, 'freq_input') else 1.5
        speed = self.speed_input.value() if hasattr(self, 'speed_input') else 128
        correction = float(self.corr_input.text()) if hasattr(self, 'corr_input') else 0.008
        init_reading = float(self.init_read_input.text()) if hasattr(self, 'init_read_input') else 121.70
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
        )
        dlg.exec_()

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
        """导入 CSV（自动从文件名解析温度/频率）"""
        from PyQt5.QtWidgets import QFileDialog
        file_path, _ = QFileDialog.getOpenFileName(
            self, "导入 CSV", "", "CSV 文件 (*.csv);;所有文件 (*)"
        )

        if file_path:
            # 清空旧数据，避免不同频率波形混合
            self.distance_data.clear()
            self.voice_data.clear()
            self.time_data.clear()
            self.data_table.setRowCount(0)
            self.fit_curve_data = None
            self.fit_result = None
            self.fit_curves.clear()

            try:
                import csv
                with open(file_path, 'r', encoding='utf-8-sig') as f:
                    reader = csv.reader(f)
                    header = next(reader, None)  # 跳过表头

                    for row in reader:
                        if len(row) >= 3:
                            self.distance_data.append(float(row[0]))
                            self.voice_data.append(float(row[1]))
                            self.time_data.append(float(row[2]))

                            row_num = self.data_table.rowCount()
                            self.data_table.insertRow(row_num)
                            self.data_table.setItem(row_num, 0, QTableWidgetItem(str(row_num + 1)))
                            self.data_table.setItem(row_num, 1, QTableWidgetItem(f"{float(row[0]):.2f}"))
                            self.data_table.setItem(row_num, 2, QTableWidgetItem(f"{float(row[1]):.2f}"))
                            self.data_table.setItem(row_num, 3, QTableWidgetItem(f"{float(row[2]):.2f}"))

                self.chat_display.append(f"[系统] 数据已导入: {file_path}")
                self.chat_display.append(f"[系统] 共导入 {len(self.distance_data)} 条数据")

                # 尝试从文件名解析参数并自动设置频率/温度
                from waveform_model.ui import WaveformModelUI
                params = WaveformModelUI.parse_csv_filename(file_path)
                if params.get('freq_khz'):
                    self.freq_input.setValue(float(params['freq_khz']))
                    self.chat_display.append(f"[系统] 自动识别频率: {params['freq_khz']:.1f} kHz")
                if params.get('temperature') is not None:
                    self.temp_input.setValue(params['temperature'])
                    self.chat_display.append(f"[系统] 自动识别温度: {params['temperature']:.0f} °C")
                if params.get('speed'):
                    self.chat_display.append(f"[系统] 自动识别速度: {params['speed']:.0f}")
            except Exception as e:
                self.chat_display.append(f"[错误] 导入失败: {str(e)}")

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

    def _auto_load_rag(self):
        """启动时自动加载 RAG（索引 + 模型）—— 主线程执行，避免 PyTorch 跨线程崩溃"""
        import os, sys
        dataset_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "dataset")
        rag = self.ai_thread.rag_manager

        try:
            rag._init_components()
            doc_count = len(rag.doc_registry)
            index_size = rag.vector_store.index.ntotal if rag.vector_store and rag.vector_store.index else 0
            print(f"[main] 知识库就绪: {doc_count} 文档, {index_size} 向量", file=sys.stderr, flush=True)

            # 维度不匹配导致索引被清空但 registry 非空 → 全量重建
            if doc_count > 0 and index_size == 0:
                print(f"[main] 索引为空但注册了 {doc_count} 个文档，全量重建...", file=sys.stderr, flush=True)
                total = rag.reload_all()
                print(f"[main] 索引重建完成: {total} 个片段", file=sys.stderr, flush=True)
                return

            if not os.path.exists(dataset_dir):
                return

            files = [f for f in os.listdir(dataset_dir) if f.endswith(('.pdf', '.jsonl'))]
            registered = {d['path'] for d in rag.doc_registry}
            new_files = [f for f in files if os.path.abspath(os.path.join(dataset_dir, f)) not in registered]

            if not new_files:
                return

            total = 0
            for f in new_files:
                fpath = os.path.join(dataset_dir, f)
                doc_type = 'pdf' if f.endswith('.pdf') else 'jsonl'
                try:
                    count = rag.add_document(fpath, doc_type, save=False)
                    total += count
                except Exception as e:
                    print(f"[main] RAG 加载 {f} 失败: {e}", file=sys.stderr, flush=True)

            if new_files:
                try:
                    rag._save_index()
                except Exception:
                    pass
                print(f"[main] 知识库新增 {len(new_files)} 文档, {total} 片段", file=sys.stderr, flush=True)

        except Exception as e:
            print(f"[main] 知识库加载失败: {e}", file=sys.stderr, flush=True)

    def _clear_data(self):
        """清空波形图（不重置位置/初始读数）"""
        self._last_voice_db = None
        self._odo_reset_done = False
        self._zero_dialog_shown = False
        self._min_points_list = []
        # 清空极小值点表格
        if hasattr(self, 'min_table'):
            for i in range(4):
                self.min_table.item(1, i).setText("")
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
        self.chat_display.append("[系统] 波形图已清空")
        # 清空图表
        self.ax.clear()
        self.ax.set_xlabel("距离 (mm)", color='#80868e', fontsize=10)
        self.ax.set_ylabel("声压 (dB)", color='#80868e', fontsize=10)
        self.ax.set_title("声压-距离曲线", color='#c0c5ce', fontsize=11, pad=8)
        self.ax.tick_params(colors='#5a5f67', labelsize=9)
        self.ax.grid(True, alpha=0.15, color='#363b44')
        for spine in self.ax.spines.values():
            spine.set_color('#2d323a')
        self.canvas.draw()

    def _record_data_group(self):
        """记录整组数据：当前温度、频率、前4个极小值点读数，计算波长/声速/误差"""
        import numpy as np

        temp = self.temp_input.value()
        freq_khz = self.freq_input.value()
        freq_hz = freq_khz * 1000.0

        # 从表格读取前4个极小值点读数(mm) —— 手动填写
        readings = []
        for i in range(4):
            val = None
            if hasattr(self, 'min_table'):
                txt = self.min_table.item(1, i).text().strip()
                if txt and txt != "":
                    try:
                        val = float(txt)
                    except ValueError:
                        pass
            readings.append(val)

        if any(v is None for v in readings):
            self.chat_display.append("[警告] 请先在极小值点表格中手动填入4个读数")
            return

        # 平均半波长 = 相邻极小值点间距的平均值 (mm)
        gaps = [readings[i+1] - readings[i] for i in range(3)]
        half_wl = np.mean(gaps)  # mm
        wavelength = 2.0 * half_wl  # mm

        # 实验声速 v = f × λ
        # λ (mm) → λ (m): wavelength / 1000
        # f (kHz) → f (Hz): freq_khz * 1000
        # v (m/s) = (wavelength / 1000) * (freq_khz * 1000) = wavelength * freq_khz
        v_exp = wavelength * freq_khz  # m/s

        # 理论声速 v_theory = 331.3 + 0.606 * T (°C)
        v_theory = 331.3 + 0.606 * temp

        # 相对误差
        error = abs(v_exp - v_theory) / v_theory * 100.0

        record = {
            'temp': temp,
            'freq_khz': freq_khz,
            'freq_hz': freq_hz,
            'pts': readings,
            'half_wl': round(half_wl, 2),
            'wavelength': round(wavelength, 2),
            'v_exp': round(v_exp, 2),
            'v_theory': round(v_theory, 2),
            'error': round(error, 2),
        }
        self._data_groups.append(record)

        self.chat_display.append(
            f"[记录] #{len(self._data_groups)} T={temp:.1f}°C f={freq_khz:.1f}kHz "
            f"半波长={half_wl:.2f}mm λ={wavelength:.2f}mm "
            f"v_exp={v_exp:.2f}m/s v_theory={v_theory:.2f}m/s 误差={error:.2f}%"
        )

    def _process_data_groups(self):
        """打开数据组处理对话框：左侧表格 + 右侧温度-声速 & 频率-声速拟合图"""
        import numpy as np

        dialog = QDialog(self)
        dialog.setWindowTitle("数据组处理")
        dialog.resize(1420, 650)
        dialog.setStyleSheet("QDialog { background-color: #1e2128; color: #c0c5ce; }")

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
        col_widths = [29, 55, 55, 72, 72, 72, 72, 88, 55, 84, 84, 80, 61]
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
            "QTableWidget { background-color: #1a1d23; gridline-color: #3a3f47; color: #c0c5ce; "
            "alternate-background-color: #21252d; }"
            "QHeaderView::section { background-color: #2d323a; color: #a0a5ae; "
            "border: 1px solid #3a3f47; padding: 2px 3px; font-weight: bold; font-size: 10px; }"
            "QTableCornerButton::section { background-color: #2d323a; border: 1px solid #3a3f47; }"
            "QTableWidget::item { border: 1px solid #2d323a; padding: 2px; }"
        )
        table.setMinimumWidth(927)
        table.setMaximumWidth(927)

        # 填充已有数据
        def _fill_table():
            """填充表格内容（不清空表头，只重建数据行）"""
            for i in range(display_rows):
                # 先移除旧的行内控件
                old_widget = table.cellWidget(i, len(headers) - 1)
                if old_widget:
                    old_widget.deleteLater()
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
                    "QPushButton { background-color: #3d2020; border: 1px solid #ff4444; "
                    "color: #ff8888; font-size: 9px; padding: 0; }"
                    "QPushButton:hover { background-color: #5d2020; }"
                )
                del_btn.clicked.connect(lambda checked, di=i: _on_delete(di))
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

        def _on_delete(idx: int):
            """删除指定索引的数据组"""
            if 0 <= idx < len(self._data_groups):
                del self._data_groups[idx]
                self.chat_display.append(f"[数据组] 已删除第{idx+1}组数据")
                _fill_table()

        _fill_table()
        top.addWidget(table)

        # 右侧图表（上下排列）
        charts_v = QVBoxLayout()
        charts_v.setSpacing(4)

        temps = np.array([r['temp'] for r in self._data_groups]) if self._data_groups else np.array([])
        freqs = np.array([r['freq_khz'] for r in self._data_groups]) if self._data_groups else np.array([])
        v_exps = np.array([r['v_exp'] for r in self._data_groups]) if self._data_groups else np.array([])

        # 温度-声速图（始终绘制）
        fig1 = Figure(figsize=(3.5, 2.2), dpi=100)
        fig1.set_facecolor('#1e2128')
        ax1 = fig1.add_subplot(111, facecolor='#1e2128')
        fit1 = self._draw_fit_chart(ax1, temps, v_exps, "温度 (℃)", "实验声速 (m/s)", "温度-声速")
        canvas1 = FigureCanvas(fig1)

        # 图表上方显示拟合方程
        chart1_box = QVBoxLayout()
        chart1_box.setSpacing(2)
        eq1_label = QLabel()
        eq1_label.setStyleSheet("color: #c0c5ce; font-size: 11px; padding: 2px 4px; background: transparent;")
        if fit1 is not None:
            slope, intercept, r2 = fit1
            sign = '+' if intercept >= 0 else '-'
            eq1_label.setText(f"y = {slope:.4f}x {sign} {abs(intercept):.4f}    R² = {r2:.4f}")
        chart1_box.addWidget(eq1_label)
        chart1_box.addWidget(canvas1)
        charts_v.addLayout(chart1_box)

        # 频率-声速图（始终绘制）
        fig2 = Figure(figsize=(3.5, 2.2), dpi=100)
        fig2.set_facecolor('#1e2128')
        ax2 = fig2.add_subplot(111, facecolor='#1e2128')
        fit2 = self._draw_fit_chart(ax2, freqs, v_exps, "频率 (kHz)", "实验声速 (m/s)", "频率-声速")
        canvas2 = FigureCanvas(fig2)

        chart2_box = QVBoxLayout()
        chart2_box.setSpacing(2)
        eq2_label = QLabel()
        eq2_label.setStyleSheet("color: #c0c5ce; font-size: 11px; padding: 2px 4px; background: transparent;")
        if fit2 is not None:
            slope, intercept, r2 = fit2
            sign = '+' if intercept >= 0 else '-'
            eq2_label.setText(f"y = {slope:.4f}x {sign} {abs(intercept):.4f}    R² = {r2:.4f}")
        chart2_box.addWidget(eq2_label)
        chart2_box.addWidget(canvas2)
        charts_v.addLayout(chart2_box)

        top.addLayout(charts_v)
        main_layout.addLayout(top, stretch=1)

        # ── AI 实验结论 ──
        conclusion_row = QHBoxLayout()
        conclusion_row.setSpacing(6)

        ai_conclusion_btn = QPushButton("AI生成实验结论")
        ai_conclusion_btn.setFixedHeight(28)
        ai_conclusion_btn.setStyleSheet(
            "QPushButton { background-color: #2d2035; border: 1px solid #8a4ab4; "
            "color: #c08ae8; font-size: 11px; padding: 0 10px; }"
            "QPushButton:hover { background-color: #3d2045; }"
        )
        conclusion_text = QTextEdit()
        conclusion_text.setReadOnly(True)
        conclusion_text.setFixedHeight(70)
        conclusion_text.setStyleSheet(
            "QTextEdit { background-color: #1a1d23; color: #c0c5ce; border: 1px solid #2d323a; "
            "font-size: 11px; padding: 4px; }"
        )
        conclusion_text.setPlaceholderText("点击「AI生成实验结论」自动分析数据并生成约100字结论...")

        # 点击时生成结论
        def on_generate_conclusion():
            if not self._data_groups:
                conclusion_text.setPlainText("请先记录整组数据后再生成结论。")
                return
            conclusion_text.setPlainText("AI 正在生成实验结论...")
            # 构建数据摘要
            import numpy as np
            lines = []
            for i, r in enumerate(self._data_groups):
                lines.append(
                    f"第{i+1}组: 温度={r['temp']:.1f}℃, 频率={r['freq_khz']:.1f}kHz, "
                    f"实验声速={r['v_exp']:.2f}m/s, 理论声速={r['v_theory']:.2f}m/s, "
                    f"相对误差={r['error']:.2f}%"
                )
            data_text = "\n".join(lines)
            temps = np.array([r['temp'] for r in self._data_groups])
            freqs = np.array([r['freq_khz'] for r in self._data_groups])
            v_exps = np.array([r['v_exp'] for r in self._data_groups])
            prompt = (
                f"以下是声速测量实验的多组数据：\n{data_text}\n\n"
                f"温度范围: {temps.min():.1f}~{temps.max():.1f}℃, "
                f"频率范围: {freqs.min():.1f}~{freqs.max():.1f}kHz\n"
                f"实验声速范围: {v_exps.min():.2f}~{v_exps.max():.2f}m/s\n\n"
                f"请根据以上数据，写一段约100字的实验结论，包含：1)实验条件概述 2)声速测量结果 3)误差分析 4)结论评价。"
                f"直接给出结论文字，不要加额外说明。"
            )
            self.ai_thread.send_message(prompt)

            # 临时连接 AI 完成信号
            def on_ai_done(response):
                try:
                    self.ai_complete.disconnect(on_ai_done)
                except Exception:
                    pass
                conclusion_text.setPlainText(response.strip())
            self.ai_complete.connect(on_ai_done)

        ai_conclusion_btn.clicked.connect(on_generate_conclusion)
        conclusion_row.addWidget(ai_conclusion_btn)
        conclusion_row.addWidget(conclusion_text)
        main_layout.addLayout(conclusion_row)

        # ── 底部按钮 ──
        btn_row = QHBoxLayout()
        btn_row.addStretch()

        export_btn = QPushButton("导出CSV")
        export_btn.setStyleSheet(
            "QPushButton { background-color: #2d3035; border: 1px solid #6a8ab4; "
            "color: #8ab4e8; padding: 4px 12px; }"
            "QPushButton:hover { background-color: #2d3540; }"
        )
        export_btn.clicked.connect(lambda: self._export_groups_csv(table))
        btn_row.addWidget(export_btn)

        clear_btn = QPushButton("清空记录")
        clear_btn.setStyleSheet(
            "QPushButton { background-color: #3d2020; border: 1px solid #b44a4a; "
            "color: #e88a8a; padding: 4px 12px; }"
            "QPushButton:hover { background-color: #4d2020; }"
        )
        clear_btn.clicked.connect(lambda: self._clear_groups(dialog, table))
        btn_row.addWidget(clear_btn)

        close_btn = QPushButton("关闭")
        close_btn.clicked.connect(dialog.accept)
        btn_row.addWidget(close_btn)

        main_layout.addLayout(btn_row)
        dialog.exec_()

    def _draw_fit_chart(self, ax, x, y, xlabel, ylabel, title):
        """在 axes 上绘制散点 + 线性拟合，返回 (slope, intercept, r2) 或 None"""
        import numpy as np

        # 散点
        ax.scatter(x, y, c='#e8b44a', s=30, zorder=3)

        # 线性拟合
        fit_result = None
        if len(x) >= 2:
            fit = np.polyfit(x, y, 1)
            slope, intercept = fit[0], fit[1]
            y_pred = np.polyval(fit, x)
            ss_res = np.sum((y - y_pred) ** 2)
            ss_tot = np.sum((y - np.mean(y)) ** 2)
            r2 = 1 - ss_res / ss_tot if ss_tot > 0 else 0

            x_line = np.linspace(x.min(), x.max(), 50)
            y_line = np.polyval(fit, x_line)
            ax.plot(x_line, y_line, color='#6ab4e8', linewidth=1.5, zorder=2)

            fit_result = (slope, intercept, r2)

        ax.set_title(title, color='#c0c5ce', fontsize=9, pad=4)
        ax.set_xlabel(xlabel, color='#80868e', fontsize=8)
        ax.set_ylabel(ylabel, color='#80868e', fontsize=8)
        ax.tick_params(colors='#5a5f67', labelsize=8)
        ax.grid(True, alpha=0.15, color='#363b44')
        for spine in ax.spines.values():
            spine.set_color('#2d323a')
        fig = ax.figure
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

    def _clear_groups(self, dialog, table):
        """清空数据组"""
        self._data_groups.clear()
        table.setRowCount(16)  # 保留占位行
        self.chat_display.append("[系统] 数据组已清空")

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
        color = '#ff6b6b'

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
        self._draw_chart(show_markers=True)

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

        freq_khz = self.freq_input.value()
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

    def _draw_chart(self, show_markers=False):
        """统一的图表绘制方法

        Args:
            show_markers: True=标注最高/最低点并显示图例（拟合后），False=仅显示数据和曲线（实时）
        """
        if len(self.distance_data) == 0:
            return

        # 读取初始读数 (mm)
        try:
            init_reading = float(self.init_read_input.text())
        except (ValueError, AttributeError):
            init_reading = 121.70

        # 合并连续相同声压的点后绘制，横坐标转为 mm（原始 cm × 10 + 初始读数）
        mx_raw, my = self._merge_duplicates(self.distance_data, self.voice_data)
        mx = np.array(mx_raw) * 10.0 + init_reading
        self.ax.clear()
        self.ax.scatter(mx, my, c='#4a9eff', s=20, alpha=0.7, label='数据', zorder=5)

        # 绘制所有拟合曲线
        for fc in self.fit_curves:
            curve = fc['curve']
            fdist = fc.get('dist')
            if curve is not None and fdist is not None and len(curve) == len(fdist):
                freq_khz = fc['freq'] / 1000.0
                fdist_mm = np.array(fdist) * 10.0 + init_reading
                self.ax.plot(fdist_mm, curve, color='#ff6b6b',
                             linewidth=2, linestyle='-', label=f'拟合 {freq_khz:.1f}kHz', zorder=4)

        # 标注全局最小值点 + 坐标（始终显示）
        if len(mx) > 0:
            min_idx = np.argmin(my)
            min_x, min_y = mx[min_idx], my[min_idx]
            self.ax.scatter([min_x], [min_y], c='#e8b44a', s=80, marker='v', zorder=6,
                           label='最小值' if show_markers else '')
            self.ax.annotate(
                f'({min_x:.1f}, {min_y:.2f})',
                xy=(min_x, min_y), xycoords='data',
                xytext=(10, -15), textcoords='offset points',
                color='#e8b44a', fontsize=9, fontweight='bold',
                arrowprops=dict(arrowstyle='->', color='#e8b44a', lw=1.2),
            )

        # 通用样式
        self.ax.set_xlabel("距离 (mm)", color='#80868e', fontsize=10)
        self.ax.set_ylabel("声压 (dB)", color='#80868e', fontsize=10)
        self.ax.set_title("声压-距离曲线", color='#c0c5ce', fontsize=11, pad=8)
        self.ax.set_box_aspect(0.55)  # 防止横轴延长后图形过扁
        self.ax.xaxis.set_major_formatter(plt.FormatStrFormatter('%.1f'))
        self.ax.yaxis.set_major_formatter(plt.FormatStrFormatter('%.2f'))
        self.ax.tick_params(colors='#5a5f67', labelsize=9)
        self.ax.grid(True, alpha=0.15, color='#363b44')
        for spine in self.ax.spines.values():
            spine.set_color('#2d323a')

        if show_markers:
            self.ax.legend(loc='upper right', fontsize=8, facecolor='#22262e',
                           edgecolor='#2d323a', labelcolor='white')

        # 给坐标轴留出余量，便于平移缩放（用户正在拖拽/缩放时跳过）
        if len(mx) > 0 and not self._pan_active:
            xpad = (mx.max() - mx.min()) * 0.1 + 1.0
            ypad = (my.max() - my.min()) * 0.15 + 0.01
            self.ax.set_xlim(mx.min() - xpad, mx.max() + xpad)
            self.ax.set_ylim(my.min() - ypad, my.max() + ypad)

        self.figure.tight_layout()
        self.canvas.draw()
        if not show_markers:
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