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
    QFrame, QSpinBox, QDoubleSpinBox, QAbstractSpinBox
)
from PyQt5.QtCore import Qt, QSize, pyqtSignal, QTimer
from PyQt5.QtGui import QFont, QTextCursor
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
        self._last_move_diff = None  # 上一次到达检测偏差，用于检测超调
        self._initializing = True  # UI 初始化期间，跳过自动连接

        # 实验评分跟踪
        self._init_read_error_count = 0   # 初始读数错误次数
        self._temp_freq_records = []       # [(temp, freq_khz), ...] 每次变更记录
        self._did_refresh = False          # 是否已刷新恢复出厂设置
        self._min_point_readings = []      # 极小值点读数记录 (mm)


        # 下位机响应跟踪
        self._waiting_response = False
        self._response_timer = QTimer(self)
        self._response_timer.setSingleShot(True)
        self._response_timer.timeout.connect(self._on_response_timeout)

        # 实时图表更新定时器
        self._chart_update_timer = QTimer(self)
        self._chart_update_timer.timeout.connect(self._draw_chart)
        self._chart_update_interval = 100  # 100ms 更新一次

        # 定时急停
        self._auto_estop_timer = QTimer(self)
        self._auto_estop_timer.timeout.connect(self._auto_estop_tick)
        self._auto_estop_remaining = 0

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
        r0 = QHBoxLayout(); r0.setSpacing(2)
        port_lbl = QLabel("端口")
        port_lbl.setFixedWidth(42)
        r0.addWidget(port_lbl)
        self.port_combo = QComboBox()
        self.port_combo.addItems(["COM3", "COM4", "COM6", "COM9", "COM10"])
        self.port_combo.setCurrentText("COM9")
        self.port_combo.setFixedWidth(100)
        self.port_combo.currentTextChanged.connect(self._on_port_changed)
        r0.addWidget(self.port_combo)
        r0.addStretch()
        layout.addLayout(r0)

        # ── 修正值 ──
        r1 = QHBoxLayout(); r1.setSpacing(4)
        corr_lbl = QLabel("修正值")
        corr_lbl.setFixedWidth(56)
        r1.addWidget(corr_lbl)
        self.corr_input = QLineEdit("0.00857")
        self.corr_input.setFixedWidth(100)
        self.corr_input.setAlignment(Qt.AlignCenter)
        self.corr_input.editingFinished.connect(self._on_correction_changed)
        r1.addWidget(self.corr_input)
        r1.addStretch()
        layout.addLayout(r1)

        # ── 初始读数 ──
        r2 = QHBoxLayout(); r2.setSpacing(4)
        init_lbl = QLabel("初始读数")
        init_lbl.setFixedWidth(56)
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
        self.connect_btn.setFixedWidth(76)
        self.connect_btn.clicked.connect(self._toggle_connection)
        r3.addWidget(self.connect_btn)
        self.status_label = QLabel("● 未连接")
        self.status_label.setStyleSheet("color: #80868e;")
        r3.addWidget(self.status_label)
        r3.addStretch()
        layout.addLayout(r3)

        # ── 按钮行：刷新 + 清空缓存 ──
        r4 = QHBoxLayout(); r4.setSpacing(4)
        refresh_btn = QPushButton("刷新")
        refresh_btn.setFixedWidth(52)
        refresh_btn.clicked.connect(self._refresh_init_reading)
        r4.addWidget(refresh_btn)
        clear_btn = QPushButton("清空缓存")
        clear_btn.setFixedWidth(100)
        clear_btn.clicked.connect(self._clear_buffer)
        r4.addWidget(clear_btn)
        r4.addStretch()
        layout.addLayout(r4)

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

        # ── 参数输入行1：温度 + 频率 ──
        param_row1 = QHBoxLayout(); param_row1.setSpacing(6)
        param_row1.setContentsMargins(8, 0, 0, 0)

        temp_lbl = QLabel("温度")
        temp_lbl.setFixedWidth(28)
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

        temp_unit = QLabel("°C")
        temp_unit.setFixedWidth(20)
        temp_unit.setStyleSheet("color: #80868e; font-size: 11px;")
        param_row1.addWidget(temp_unit)

        freq_lbl = QLabel("频率")
        freq_lbl.setFixedWidth(28)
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

        freq_unit = QLabel("kHz")
        freq_unit.setFixedWidth(24)
        freq_unit.setStyleSheet("color: #80868e; font-size: 11px;")
        param_row1.addWidget(freq_unit)

        param_row1.addStretch()
        layout.addLayout(param_row1)

        # ── 参数输入行2：极小值点读数 + 生成报告 ──
        param_row2 = QHBoxLayout(); param_row2.setSpacing(6)
        param_row2.setContentsMargins(8, 0, 0, 0)

        min_lbl = QLabel("极小值点读数")
        min_lbl.setFixedWidth(70)
        param_row2.addWidget(min_lbl)

        self.min_point_input = QDoubleSpinBox()
        self.min_point_input.setRange(0.0, 999.9)
        self.min_point_input.setDecimals(1)
        self.min_point_input.setButtonSymbols(QAbstractSpinBox.NoButtons)
        self.min_point_input.setFixedWidth(62)
        self.min_point_input.setFixedHeight(24)
        self.min_point_input.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        param_row2.addWidget(self.min_point_input)

        min_unit = QLabel("mm")
        min_unit.setFixedWidth(20)
        min_unit.setStyleSheet("color: #80868e; font-size: 11px;")
        param_row2.addWidget(min_unit)

        param_row2.addStretch()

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
        param_row2.addWidget(report_btn)

        layout.addLayout(param_row2)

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
        ctrl_layout.setSpacing(3)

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

        # 清空数据
        row_clear = QHBoxLayout()
        row_clear.setSpacing(4)

        self.clear_data_btn = QPushButton("清空数据")
        self.clear_data_btn.setMinimumHeight(28)
        self.clear_data_btn.clicked.connect(self._clear_data)
        row_clear.addWidget(self.clear_data_btn)

        ctrl_layout.addLayout(row_clear)

        # 寻找极小值点 + 上一个/下一个
        row6 = QHBoxLayout()
        row6.setSpacing(4)

        self.find_min_btn = QPushButton("寻找极小值点")
        self.find_min_btn.setMinimumHeight(28)
        self.find_min_btn.setStyleSheet("""
            QPushButton {
                background-color: #1e2a3a;
                border: 1px solid #4a6a9a;
                color: #a0c0e0;
                font-weight: bold;
                font-size: 11px;
            }
            QPushButton:hover { border-color: #c0d0f0; color: #c0d0f0; }
        """)
        self.find_min_btn.clicked.connect(self._find_min_point)
        row6.addWidget(self.find_min_btn)
        ctrl_layout.addLayout(row6)

        row7 = QHBoxLayout()
        row7.setSpacing(4)

        self.prev_min_btn = QPushButton("后退到上一个")
        self.prev_min_btn.setMinimumHeight(26)
        self.prev_min_btn.clicked.connect(self._prev_min_point)
        row7.addWidget(self.prev_min_btn)

        self.next_min_btn = QPushButton("前进到下一个")
        self.next_min_btn.setMinimumHeight(26)
        self.next_min_btn.clicked.connect(self._next_min_point)
        row7.addWidget(self.next_min_btn)

        ctrl_layout.addLayout(row7)

        self._min_points_list = []  # 所有极小值点位置(cm)
        self._current_min_index = -1  # 当前选中的极小值点索引

        # 小车移动到极小值点
        self._move_target_cm = None  # 目标距离(cm)
        self._move_direction = 1  # 移动方向 1=前进 0=后退
        self._move_start_time = 0.0  # 移动开始时间，用于超时保护
        self._move_timer = QTimer(self)
        self._move_timer.timeout.connect(self._check_move_arrival)
        self._move_timer.setInterval(100)  # 每100ms检查一次，响应更快

        # 定时急停
        row5 = QHBoxLayout()
        row5.setSpacing(4)

        timer_lbl = QLabel("定时")
        timer_lbl.setFixedWidth(28)
        row5.addWidget(timer_lbl)

        self.timer_input = QSpinBox()
        self.timer_input.setRange(0, 3600)
        self.timer_input.setValue(0)
        self.timer_input.setSuffix("s")
        self.timer_input.setButtonSymbols(QAbstractSpinBox.NoButtons)
        self.timer_input.setFixedWidth(55)
        row5.addWidget(self.timer_input)

        self.timer_countdown_label = QLabel("")
        self.timer_countdown_label.setStyleSheet("color: #e8b44a; font-weight: bold;")
        row5.addWidget(self.timer_countdown_label)

        ctrl_layout.addLayout(row5)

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

        clear_btn = QPushButton("清空数据")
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

        send_btn = QPushButton("发送")
        send_btn.setFixedWidth(90)
        send_btn.setFixedHeight(32)
        send_btn.setStyleSheet("""
            QPushButton {
                background-color: #3d3520;
                border: 1px solid #e8b44a;
                color: #e8b44a;
                font-weight: 600;
            }
            QPushButton:hover { background-color: #4d4530; }
        """)
        send_btn.clicked.connect(self._send_message)
        right.addWidget(send_btn)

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
        """发送消息给 AI"""
        message = self.input_field.text().strip()
        if not message:
            return

        self.chat_display.append(f"[用户] {message}")
        self.input_field.clear()

        # 构建完整提示（system prompt 已包含操作规则，此处不再重复）
        full_prompt = message

        # 在主线程预计算 RAG 上下文，避免 daemon 线程调用 PyTorch/FAISS 导致卡死/闪退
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
        prompt = "请分析当前的声速测量实验数据，给出操作建议。"
        rag_context = ""
        try:
            rag_context = self.ai_thread.rag_manager.get_context(prompt)
        except Exception:
            pass
        self.ai_thread.send_message(prompt, rag_context=rag_context)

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

    def _send_control_raw(self, direction: int, speed: int):
        """发送控制命令（指定速度值，用于减速停靠）"""
        try:
            if not self.serial_protocol.is_connected:
                self.chat_display.append("[TX] 控制失败 | 串口未连接")
                return

            frame = self.serial_protocol.build_tx_frame(dir=direction, speed=speed, estop=0, reset=0)
            success = self.serial_protocol.send_control(direction, speed)
            status = "成功" if success else "失败"
            self.chat_display.append(f"[TX] 控制命令 {status} | 方向={'前进' if direction else '后退'}, 速度={speed}")
        except Exception as e:
            self.chat_display.append(f"[TX] 控制异常: {str(e)}")

    def _toggle_direction(self):
        """点击切换方向（仅翻转状态，不下发指令）"""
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

            # 停止定时急停
            self._stop_auto_estop_timer()

            success = self.serial_protocol.send_estop()

            status = "成功" if success else "失败"
            self.chat_display.append(f"[TX] 急停命令 {status}")
        except Exception as e:
            self.chat_display.append(f"[TX] 急停异常: {str(e)}")

    def _send_reset(self):
        """发送复位命令"""
        try:
            if not self.serial_protocol.is_connected:
                self._log("[TX] 复位失败 | 串口未连接")
                return

            frame = self.serial_protocol.build_tx_frame(dir=0, speed=0, estop=0, reset=1)
            success = self.serial_protocol.send_reset()
            status = "成功" if success else "失败"
            self._log(f"[TX] 复位命令 {status} | {frame.hex(' ').upper()}")
        except Exception as e:
            self._log(f"[TX] 复位异常: {str(e)}")

    def _start_measurement(self):
        """开始测量 - 发送控制命令启动下位机"""
        direction = self._dir_value
        speed = self.speed_input.value()
        frame = self.serial_protocol.build_tx_frame(dir=direction, speed=speed, estop=0, reset=0)
        success = self.serial_protocol.send_control(direction, speed)
        self.is_measuring = True
        self._last_voice_db = None
        self.start_measure_btn.setEnabled(False)
        self.stop_measure_btn.setEnabled(True)
        # 启动实时图表更新
        self._chart_update_timer.start(self._chart_update_interval)
        status = "成功" if success else "失败"
        self._log(f"[TX] 开始测量 {status} | 方向={'前进' if direction else '后退'}, 速度={speed} | {frame.hex(' ').upper()}")

        # 启动定时急停
        timer_sec = self.timer_input.value()
        if timer_sec > 0:
            self._auto_estop_remaining = timer_sec
            self._auto_estop_timer.start(1000)  # 每秒更新
            self._update_countdown_label()
            self._log(f"[SYS] 定时急停已启动 | {timer_sec}秒后自动停止")

    def _stop_measurement(self):
        """停止测量 - 发送急停帧给下位机"""
        # 停止定时急停
        self._stop_auto_estop_timer()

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

    def _auto_estop_tick(self):
        """定时倒计时 → 到时间停止测量"""
        self._auto_estop_remaining -= 1
        self._update_countdown_label()

        if self._auto_estop_remaining <= 0:
            self._auto_estop_timer.stop()
            self._log("[SYS] 定时到 - 停止测量")
            self._stop_measurement()

    def _stop_auto_estop_timer(self):
        """停止定时急停计时器"""
        if self._auto_estop_timer.isActive():
            self._auto_estop_timer.stop()
            self._auto_estop_remaining = 0
            self.timer_countdown_label.setText("")

    def _update_countdown_label(self):
        """更新倒计时显示"""
        self.timer_countdown_label.setText(f"{self._auto_estop_remaining}s")

    def _on_serial_data(self, voice_db: float, time_s: float):
        """串口数据接收回调（线程安全）"""
        self.serial_data_received.emit(voice_db, time_s)

    def _handle_serial_data(self, voice_db: float, time_s: float):
        """处理接收的串口数据（新协议：声压0.01dB精度，时间0.01s精度）"""
        if self._waiting_response:
            self._waiting_response = False
            self._response_timer.stop()
            self._log("[RX] 下位机响应正常")

        # 始终计算当前距离，供到达检测使用
        # 移动中使用减速后的实际速度，而非界面速度
        if getattr(self, '_move_target_cm', None) is not None and getattr(self, '_move_phase', 0) == 1:
            speed = max(30, getattr(self, '_move_full_speed', 128) // 4)
        else:
            speed = self.speed_input.value()
        try:
            correction = float(self.corr_input.text())
        except ValueError:
            correction = 0.00857
        dist_cm = time_s * speed * correction

        # ── 里程计累积：根据移动方向加减 ──
        if not hasattr(self, '_odometer_cm'):
            self._odometer_cm = 0.0
            self._odometer_base = 0.0
        prev_odo = self._odometer_cm
        # 归零检测：dist突然远小于之前里程(硬件计数器被急停重置)，只触发一次
        if dist_cm < prev_odo * 0.3 and prev_odo > 1.0 and not getattr(self, '_odo_reset_done', False):
            self._odometer_base = prev_odo
            self._odo_reset_done = True
            self.chat_display.append(f"[里程计] 计数器归零，基值={self._odometer_base:.2f}cm")
        # 新数据是增量，方向决定加减
        move_dir = getattr(self, '_move_direction', 1)  # 1=前进, 0=后退
        if move_dir == 0:
            self._odometer_cm = self._odometer_base - dist_cm
        else:
            self._odometer_cm = self._odometer_base + dist_cm
        self._last_distance_cm = self._odometer_cm

        # 已停靠在极小值点时，保持停靠位置不变
        if getattr(self, '_move_target_cm', None) is None and getattr(self, '_stopped_at_cm', None) is not None:
            self._odometer_cm = self._stopped_at_cm
            self._odometer_base = self._stopped_at_cm
            self._last_distance_cm = self._stopped_at_cm

        # ── 限位保护：超过500mm自动急停 ──
        limit_mm = self._odometer_cm * 10.0
        if limit_mm > 500.0 and not getattr(self, '_limit_stopped', False):
            self._limit_stopped = True
            self.chat_display.append(f"[限位] 距离 {limit_mm:.1f}mm 超过 500mm，自动停止测量并急停")
            self._stop_measurement()
            self._send_estop()
            self._move_timer.stop()
            self._move_target_cm = None

        if self.is_measuring:
            # 合并相邻声压相同的点
            if self._last_voice_db is not None and voice_db == self._last_voice_db:
                return
            self._last_voice_db = voice_db

            self.distance_data.append(dist_cm)
            self.voice_data.append(voice_db)
            self.time_data.append(time_s)
            self._log(f"[RX] 数据 | 距离={dist_cm:.2f}cm, 声压={voice_db:.2f}dB, 时间={time_s:.2f}s")

            # 更新表格
            row = self.data_table.rowCount()
            self.data_table.insertRow(row)
            self.data_table.setItem(row, 0, QTableWidgetItem(str(row + 1)))
            self.data_table.setItem(row, 1, QTableWidgetItem(f"{dist_cm:.2f}"))
            self.data_table.setItem(row, 2, QTableWidgetItem(f"{voice_db:.2f}"))
            self.data_table.setItem(row, 3, QTableWidgetItem(f"{time_s:.2f}"))
            self.data_table.scrollToBottom()

            # 更新实时数据卡片
            self.realtime_cards["距离"].setText(f"{dist_cm:.2f} cm")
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
        self._log(f"[配置] 修正值已更新: {self.corr_input.text()}")

    def _on_init_reading_changed(self):
        """初始读数输入框编辑完成时校验"""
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
        self.chat_display.append(f"[配置] 初始读数已更新: {val:.2f}mm")

    def _refresh_init_reading(self):
        """刷新按钮：恢复初始读数为出厂设置 121.70mm"""
        self.init_read_input.setText("121.70")
        self._did_refresh = True
        self.chat_display.append("[操作] 初始读数已恢复出厂设置 121.70mm")

    # ═══ 极小值点定位 ═══

    def _find_min_point(self):
        """寻找极小值点：优先从拟合曲线找，否则从原始数据中找所有谷底，定位最近的一个"""
        import numpy as np
        from scipy import signal as scipy_signal

        if len(self.distance_data) < 5:
            self.chat_display.append("[系统] 数据点不足，至少需要5个点")
            return

        # 优先使用拟合曲线，否则使用原始数据
        if self.fit_result and self.fit_result.get('plot_x') and len(self.fit_result['plot_x']) >= 5:
            plot_x = np.array(self.fit_result['plot_x'])
            plot_y = np.array(self.fit_result['plot_y'])
            source = "拟合曲线"
        else:
            # 原始数据需要和当前位置用同一套修正值，所以直接从 distance_data 取
            plot_x = np.array(self.distance_data)
            plot_y = np.array(self.voice_data)
            source = "原始数据"

        if len(plot_x) < 5:
            self.chat_display.append("[系统] 数据不足")
            return

        # 先找所有候选谷底（找 -plot_y 的峰 = plot_y 的谷）
        valley_idx, _ = scipy_signal.find_peaks(-plot_y, distance=5)
        if len(valley_idx) == 0:
            self.chat_display.append("[系统] 未检测到极小值点")
            return

        # ── 振幅过滤：极小值必须在信号下半区（真正的谷底，不是峰顶） ──
        y_mid = (plot_y.max() + plot_y.min()) / 2.0
        amp_keep = plot_y[valley_idx] < y_mid
        valley_idx = valley_idx[amp_keep]
        removed_amp = np.sum(~amp_keep)
        if len(valley_idx) == 0:
            self.chat_display.append("[系统] 候选谷底均未通过振幅验证（声压偏高）")
            return

        valley_x = plot_x[valley_idx]

        # ── 通过谷底间隔剔除异常点 ──
        if len(valley_x) >= 3:
            gaps = np.diff(valley_x)
            median_gap = np.median(gaps)

            keep = np.ones(len(valley_x), dtype=bool)
            for i in range(len(valley_x)):
                left_ok = True
                if i > 0:
                    left_ok = 0.4 < gaps[i-1] / median_gap < 2.5
                right_ok = True
                if i < len(gaps):
                    right_ok = 0.4 < gaps[i] / median_gap < 2.5
                if not left_ok and not right_ok:
                    keep[i] = False
                elif (i == 0 and not right_ok and gaps[i] > median_gap * 2.0) or \
                     (i == len(valley_x) - 1 and not left_ok and gaps[i-1] > median_gap * 2.0):
                    keep[i] = False

            removed_gap = len(valley_x) - np.sum(keep)
            valley_x = valley_x[keep]
            if removed_gap > 0 or removed_amp > 0:
                total_removed = removed_amp + removed_gap
                self.chat_display.append(f"[系统] 剔除 {total_removed} 个异常谷底 (振幅{removed_amp}+间隔{removed_gap}, 中位间隔={median_gap:.2f}cm)")

        # ── 升序排列：从小到大，便于空间导航 ──
        self._min_points_list = sorted(valley_x)

        # 找到最近当前位置的极小值点（全局最近）
        current_dist = self._last_distance_cm
        nearest_idx = int(np.argmin(np.abs(np.array(self._min_points_list) - current_dist)))
        self._current_min_index = nearest_idx

        # 更新输入框（cm -> mm + 初始读数）
        self._update_min_point_display()

        # 初始化读数记录（等待操作者输入）
        if hasattr(self, 'min_point_input'):
            self._min_point_readings = []

        self.chat_display.append(f"[操作] 从{source}找到 {len(self._min_points_list)} 个极小值点，"
                  f"当前第 {nearest_idx+1} 个，距离={self._min_points_list[nearest_idx]:.2f}cm")
        self._draw_chart(show_markers=True)
        # 初始化移动方向（等待操作者点击导航按钮）
        self._move_direction = 1  # 默认前进

    def _update_min_point_display(self):
        """更新极小值点读数输入框"""
        if self._current_min_index < 0 or self._current_min_index >= len(self._min_points_list):
            return

        min_cm = self._min_points_list[self._current_min_index]
        try:
            init_read = float(self.init_read_input.text())
        except (ValueError, AttributeError):
            init_read = 121.70
        min_mm = min_cm * 10.0 + init_read

        if hasattr(self, 'min_point_input'):
            self.min_point_input.setValue(round(min_mm, 1))
        self.chat_display.append(f"[极小值] 位置={min_mm:.1f}mm (距离{min_cm:.2f}cm + 初始读数{init_read:.1f}mm)")

    def _prev_min_point(self):
        """上一个极小值点：往零点方向最近的一个（< 当前位置的最大值）"""
        if not self._min_points_list:
            self._find_min_point()
            return
        # 只有已到达当前极小值点时才记录读数
        if getattr(self, '_arrived_at_current', False):
            if hasattr(self, 'min_point_input'):
                val = self.min_point_input.value()
                self._min_point_readings.extend([val, val, val])
                self.chat_display.append(f"[记录] 极小值点读数已记录: {val:.1f}mm (三次)")
        else:
            self.chat_display.append("[警告] 尚未到达当前极小值点，读数未记录")

        current_cm = self._last_distance_cm
        # 找小于当前位置的最大值（往零点方向最近的）
        smaller = [x for x in self._min_points_list if x < current_cm - 0.05]
        if smaller:
            target_cm = max(smaller)
        else:
            self.chat_display.append(f"[极小值] 已到最小极小值点，无法继续后退 (当前位置={current_cm:.2f}cm)")
            return
        self._current_min_index = self._min_points_list.index(target_cm)
        self._arrived_at_current = False  # 新目标，尚未到达
        self._update_min_point_display()
        self.chat_display.append(f"[极小值] 后退到上一个 → 距离={target_cm:.2f}cm (当前位置={current_cm:.2f}cm)")
        self._draw_chart(show_markers=True)
        self._move_to_target()

    def _next_min_point(self):
        """下一个极小值点：远离零点方向最近的一个（> 当前位置的最小值）"""
        if not self._min_points_list:
            self._find_min_point()
            return
        # 只有已到达当前极小值点时才记录读数
        if getattr(self, '_arrived_at_current', False):
            if hasattr(self, 'min_point_input'):
                val = self.min_point_input.value()
                self._min_point_readings.extend([val, val, val])
                self.chat_display.append(f"[记录] 极小值点读数已记录: {val:.1f}mm (三次)")
        else:
            self.chat_display.append("[警告] 尚未到达当前极小值点，读数未记录")

        current_cm = self._last_distance_cm
        # 找大于当前位置的最小值（远离零点方向最近的）
        larger = [x for x in self._min_points_list if x > current_cm + 0.05]
        if larger:
            target_cm = min(larger)
        else:
            self.chat_display.append(f"[极小值] 已到最大极小值点，无法继续前进 (当前位置={current_cm:.2f}cm)")
            return
        self._current_min_index = self._min_points_list.index(target_cm)
        self._arrived_at_current = False  # 新目标，尚未到达
        self._update_min_point_display()
        self.chat_display.append(f"[极小值] 前进到下一个 → 距离={target_cm:.2f}cm (当前位置={current_cm:.2f}cm)")
        self._draw_chart(show_markers=True)
        self._move_to_target()

    def _move_to_target(self):
        """控制小车移动到当前选中的极小值点（两段式：快速靠近→减速停靠）"""
        if self._current_min_index < 0 or self._current_min_index >= len(self._min_points_list):
            return
        if not self.serial_protocol.is_connected:
            self.chat_display.append("[极小值] 串口未连接，无法移动小车")
            return

        # 停止当前正在进行的移动（但跳过500ms内的新移动，防快速连点）
        if self._move_target_cm is not None:
            move_age = time.time() - getattr(self, '_move_start_time', 0)
            if move_age > 0.5:
                self._move_timer.stop()
                self._send_estop()
                self.chat_display.append("[极小值] 中断当前移动，切换目标")
            else:
                self.chat_display.append("[极小值] 移动刚开始，忽略本次点击")
                return

        # 先解除位置冻结，获取实时位置
        self._stopped_at_cm = None

        target_cm = self._min_points_list[self._current_min_index]
        current_cm = self._last_distance_cm

        # 安全检查：如果当前位置为0或明显异常，拒绝移动
        if current_cm < 0.1:
            self.chat_display.append(f"[警告] 当前位置({current_cm:.2f}cm)异常，无法移动。请确认串口已连接并正在接收数据。")
            return

        # 下限保护：不能后退到零点(121.7mm)以下
        if target_cm < 0:
            self.chat_display.append(f"[警告] 目标位置({target_cm:.2f}cm)超出范围，无法移动")
            return

        # 判断方向
        if target_cm > current_cm:
            direction = 1  # 前进
        else:
            direction = 0  # 后退

        speed = self.speed_input.value()
        self._move_target_cm = target_cm
        self._move_direction = direction
        self._move_full_speed = speed
        self._move_phase = 0  # 0=快速, 1=减速靠近
        self._move_start_time = time.time()
        self._move_last_data_cm = current_cm
        self._last_move_diff = None
        self._arrived_at_current = False  # 尚未到达，禁止记录读数
        self._odo_reset_done = False  # 允许下次归零检测
        self._limit_stopped = False   # 允许限位检测

        self.chat_display.append(f"[极小值] 移动小车: {current_cm:.2f}cm → {target_cm:.2f}cm "
                               f"(方向={'前进' if direction else '后退'}, 速度={speed})")

        # 全速出发，位置检测式减速
        self._send_control(direction)
        self._move_timer.start()

    def _on_slowdown(self):
        """减速定时器回调：时间到，发送低速指令"""
        if self._move_target_cm is None or self._move_phase != 0:
            return  # 已经到达或已经减速
        slow_speed = max(30, self._move_full_speed // 4)
        self._move_phase = 1
        self.chat_display.append(f"[极小值] 减速至 {slow_speed}")
        self._send_control_raw(self._move_direction, slow_speed)

    def _check_move_arrival(self):
        """检查小车是否到达目标极小值点"""
        if self._move_target_cm is None:
            self._move_timer.stop()
            return

        current_cm = self._last_distance_cm
        diff = abs(current_cm - self._move_target_cm)
        elapsed = time.time() - getattr(self, '_move_start_time', time.time())
        phase = getattr(self, '_move_phase', 0)

        # 刷新图表
        self._draw_chart(show_markers=True)

        # 起步保护：0.3秒内不检查（给硬件响应时间）
        if elapsed < 0.3:
            return

        # 数据停滞：3秒内位置没变化则急停
        last_data = getattr(self, '_move_last_data_cm', current_cm)
        if abs(current_cm - last_data) < 0.02 and elapsed > 3:
            self.chat_display.append(f"[极小值] 数据停滞({elapsed:.0f}s)，急停")
            self._move_timer.stop()
            self._move_target_cm = None
            self._send_estop()
            return
        if abs(current_cm - last_data) >= 0.02:
            self._move_last_data_cm = current_cm

        # 超时保护：20秒
        if elapsed > 20:
            self.chat_display.append(f"[极小值] 移动超时，急停")
            self._move_timer.stop()
            self._move_target_cm = None
            self._send_estop()
            return

        # 靠近减速：距目标 < 5cm 且尚未减速
        if phase == 0 and diff < 5.0:
            slow_speed = max(30, self._move_full_speed // 4)
            self._move_phase = 1
            self.chat_display.append(f"[极小值] 靠近目标({diff:.1f}cm)，减速至 {slow_speed}")
            self._send_control_raw(self._move_direction, slow_speed)

        # 到达检测
        if diff < 0.5:  # 5mm 内视为到达
            self.chat_display.append(f"[极小值] 到达目标 {self._move_target_cm:.2f}cm (偏差{diff*10:.1f}mm, 耗时{elapsed:.1f}s)")
            self._move_timer.stop()
            self._send_estop()
            # 校准位置到精确目标值
            self._stopped_at_cm = self._move_target_cm
            self._last_distance_cm = self._move_target_cm
            self._odometer_cm = self._move_target_cm
            self._odometer_base = self._move_target_cm
            self._move_target_cm = None
            self._arrived_at_current = True
            self._update_min_point_display()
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
        # 丢弃残留缓冲（[PLAN_JSON 相关未显示的内容）
        self._plan_buf = ""

        if "[PLAN_JSON]" in response:
            try:
                plan_part = response.split("[PLAN_JSON]")[1].strip()

                # 通过计算大括号匹配来提取完整 JSON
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

                        # 自动执行计划
                        self._execute_plan_from_chat(plan)
                    else:
                        self.chat_display.append("\n[系统] JSON 格式不完整")
                else:
                    self.chat_display.append("\n[系统] 未找到有效的计划 JSON")
            except (json.JSONDecodeError, IndexError) as e:
                self.chat_display.append(f"\n[系统] 计划解析失败: {str(e)}")
        else:
            self.chat_display.append("")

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

        # 停止定时急停
        self._stop_auto_estop_timer()

        # 停止极小值点移动定时器
        if hasattr(self, '_move_timer') and self._move_timer.isActive():
            self._move_timer.stop()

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
        except Exception as e:
            self.chat_display.append(f"\n[系统] 计划执行失败: {str(e)}")

    def _execute_next_step(self):
        """执行下一个步骤"""
        # 先停止 timer，防止重复触发
        self._plan_timer.stop()

        if self._plan_step_index >= len(self._plan_steps):
            if hasattr(self, 'exec_plan_btn'):
                self.exec_plan_btn.setEnabled(True)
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
        elif action == 'start_measurement':
            self._start_measurement()
        elif action == 'stop_measurement':
            self._stop_measurement()
        elif action == 'estop':
            self._send_estop()
        elif action == 'reset':
            self._send_reset()
        elif action == 'delay':
            delay = params.get('seconds', 1.0)

        self._plan_step_index += 1

        # 继续下一步
        if delay > 0:
            self._plan_timer.start(int(delay * 1000))
        else:
            # delay=0 时直接执行下一步，不递归
            self._execute_next_step()

    # ═══ 数据管理方法 ═══

    def _open_report(self):
        """打开实验报告对话框"""
        freq_khz = self.freq_input.value() if hasattr(self, 'freq_input') else 1.5
        speed = self.speed_input.value() if hasattr(self, 'speed_input') else 128
        correction = float(self.corr_input.text()) if hasattr(self, 'corr_input') else 0.008
        init_reading = float(self.init_read_input.text()) if hasattr(self, 'init_read_input') else 121.70
        temperature = self.temp_input.value() if hasattr(self, 'temp_input') else 30.0

        # 记录当前极小值点读数（如果已到达且尚未记录）
        if hasattr(self, 'min_point_input') and hasattr(self, '_min_point_readings'):
            val = self.min_point_input.value()
            if getattr(self, '_arrived_at_current', False) and val > 0:
                # 检查是否已记录过（最后3个值相同则跳过）
                if len(self._min_point_readings) < 3 or abs(val - self._min_point_readings[-1]) > 0.05:
                    self._min_point_readings.extend([val, val, val])
                    self.chat_display.append(f"[记录] 极小值点读数已记录: {val:.1f}mm (三次)")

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
        """清空数据"""
        self._last_voice_db = None
        self._last_distance_cm = 0.0
        self._odometer_cm = 0.0
        self._odometer_base = 0.0
        self._odo_reset_done = False
        self._limit_stopped = False
        self._stopped_at_cm = None
        self._last_move_diff = None
        self._min_points_list = []
        self._current_min_index = -1
        self._arrived_at_current = False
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
        self.chat_display.append("[系统] 数据已清空")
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

        # 标注最高点和最低点（仅在完整模式）
        if show_markers and self.fit_result and len(mx) > 0:
            max_idx = np.argmax(my)
            min_idx = np.argmin(my)
            self.ax.scatter([mx[max_idx]], [my[max_idx]], c='#ff6b6b', s=80, marker='^', zorder=6, label='最高点')
            self.ax.scatter([mx[min_idx]], [my[min_idx]], c='#e8b44a', s=80, marker='v', zorder=6, label='最低点')

        # 标注极小值点（谷底）
        if self._min_points_list:
            min_pts_mm = np.array(self._min_points_list) * 10.0 + init_reading
            # 在拟合曲线上找对应的声压值（如果有拟合曲线则从曲线取值，否则从原始数据取）
            if self.fit_result and self.fit_result.get('plot_y'):
                plot_x_full = np.array(self.fit_result['plot_x']) * 10.0 + init_reading
                plot_y_full = np.array(self.fit_result['plot_y'])
                min_y_vals = np.interp(min_pts_mm, plot_x_full, plot_y_full)
            else:
                min_y_vals = np.interp(min_pts_mm, mx, my)
            # 绘制所有极小值点
            self.ax.scatter(min_pts_mm, min_y_vals, c='#4ae85a', s=50, marker='v',
                           zorder=7, label=f'极小值点({len(min_pts_mm)})')
            # 高亮目标极小值点（金色=移动中，红色=已到达）
            if 0 <= self._current_min_index < len(min_pts_mm):
                cur_x = min_pts_mm[self._current_min_index]
                cur_y = min_y_vals[self._current_min_index]
                arrived = getattr(self, '_arrived_at_current', False)
                color = '#ff4444' if arrived else '#ffdd57'
                edge = '#ff8888' if arrived else '#fff'
                label = '目标极小值(已到达)' if arrived else '目标极小值'
                self.ax.scatter([cur_x], [cur_y],
                               c=color, s=120, marker='v', edgecolors=edge, linewidths=1,
                               zorder=8, label=label)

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