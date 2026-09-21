"""
实验报告模块 UI
提供学生信息、实验原理、器材认识、实验数据、实验结果、实验结论的填写与导出功能
"""

import os
import datetime
import numpy as np
from PyQt5.QtWidgets import (
    QApplication, QDialog, QVBoxLayout, QHBoxLayout, QTabWidget, QWidget,
    QGroupBox, QLabel, QLineEdit, QTextEdit, QPushButton,
    QTableWidget, QTableWidgetItem, QHeaderView, QFileDialog,
    QMessageBox, QFormLayout, QGridLayout, QFrame, QScrollArea,
    QComboBox, QDateEdit, QCheckBox, QDoubleSpinBox, QProgressBar,
    QAbstractSpinBox,
)
from PyQt5.QtCore import Qt, QDate
from PyQt5.QtGui import QFont, QTextCursor

# 临时开关：自动评分一律给满分（改回 False 即恢复真实评分）
FORCE_FULL_SCORE = True


# ── 深色主题样式 ──
REPORT_STYLE = """
QDialog {
    background-color: #FFFFFF;
}
QTabWidget::pane {
    background-color: #F5F7FA;
    border: 1px solid #E5E7EB;
    border-radius: 4px;
}
QTabBar::tab {
    background-color: #F9FAFC;
    border: 1px solid #E5E7EB;
    border-bottom: none;
    border-top-left-radius: 4px;
    border-top-right-radius: 4px;
    padding: 6px 16px;
    color: #000000;
    font-size: 12px;
    margin-right: 2px;
}
QTabBar::tab:selected {
    background-color: #F5F7FA;
    color: #3182CE;
    border-bottom: 2px solid #3182CE;
}
QTabBar::tab:hover {
    color: #000000;
}
QGroupBox {
    background-color: #F5F7FA;
    border: 1px solid #E5E7EB;
    border-radius: 6px;
    margin-top: 0;
    padding: 12px 10px 8px 10px;
    font-weight: 600;
    font-size: 12px;
    color: #000000;
}
QGroupBox::title {
    subcontrol-origin: padding;
    subcontrol-position: top left;
    left: 8px;
    top: 2px;
    padding: 2px 6px;
    color: #3182CE;
    background-color: #F5F7FA;
}
QLineEdit, QComboBox {
    background-color: #F9FAFC;
    border: 1px solid #E5E7EB;
    border-radius: 4px;
    padding: 5px 8px;
    color: #3182CE;
    font-family: "Microsoft YaHei", "Segoe UI", sans-serif;
    font-size: 12px;
    min-height: 14px;
}
QLineEdit:focus, QComboBox:focus {
    border-color: #3182CE;
    background-color: #FFFFFF;
}
QComboBox::drop-down {
    border-left: 1px solid #E5E7EB;
    background-color: #F9FAFC;
}
QComboBox QAbstractItemView {
    background-color: #F5F7FA;
    border: 1px solid #E5E7EB;
    selection-background-color: #1a3a6a;
    selection-color: #3182CE;
}
QTextEdit {
    background-color: #FFFFFF;
    border: 1px solid #E5E7EB;
    border-radius: 4px;
    padding: 8px;
    color: #000000;
    font-family: "Microsoft YaHei", "Segoe UI", sans-serif;
    font-size: 12px;
}
QTableWidget {
    background-color: #FFFFFF;
    border: 1px solid #E5E7EB;
    border-radius: 4px;
    gridline-color: #F9FAFC;
    selection-background-color: #1a3a6a;
    selection-color: #3182CE;
    font-family: "Cascadia Code", "Consolas", monospace;
    font-size: 11px;
    color: #000000;
}
QTableWidget::item {
    padding: 5px 6px;
    border-bottom: 1px solid #F9FAFC;
}
QHeaderView::section {
    background-color: #F5F7FA;
    border: none;
    border-bottom: 2px solid #3182CE;
    border-right: 1px solid #E5E7EB;
    padding: 6px 8px;
    color: #3182CE;
    font-weight: 600;
    font-size: 11px;
}
QPushButton {
    background-color: #F9FAFC;
    border: 1px solid #E5E7EB;
    border-radius: 4px;
    padding: 6px 14px;
    color: #000000;
    font-size: 12px;
    min-height: 14px;
}
QPushButton:hover {
    background-color: #718096;
    border-color: #3182CE;
    color: #E0E8F0;
}
QPushButton:disabled {
    background-color: #FFFFFF;
    border-color: #E5E7EB;
    color: #000000;
}
QScrollBar:vertical {
    background-color: #FFFFFF;
    width: 8px;
}
QScrollBar::handle:vertical {
    background-color: #E5E7EB;
    min-height: 20px;
    border-radius: 4px;
}
QDateEdit {
    background-color: #FFFFFF;
    border: 1px solid #E5E7EB;
    border-radius: 4px;
    padding: 5px 8px;
    color: #3182CE;
    font-size: 12px;
}
QDateEdit:focus {
    border-color: #3182CE;
}
QCheckBox {
    color: #000000;
    font-size: 12px;
}
QCheckBox::indicator {
    width: 16px;
    height: 16px;
    border: 1px solid #E5E7EB;
    border-radius: 3px;
    background-color: #FFFFFF;
}
QCheckBox::indicator:checked {
    background-color: #1a3a6a;
    border-color: #3182CE;
}
QLabel {
    color: #000000;
    font-size: 12px;
}
"""


class ExperimentReportDialog(QDialog):
    """实验报告对话框"""

    def __init__(self, parent=None, distance_data=None, voice_data=None,
                 fit_result=None, freq_khz=1.5, speed=128, correction=0.008,
                 init_read_error_count=0, did_refresh=False, temp_freq_records=None,
                 min_point_readings=None, min_points_list=None,
                 init_reading=121.70, temperature=30.0,
                 standards_manager=None, standard_point=None,
                 experiment_conclusion=""):
        super().__init__(parent)
        self.setWindowTitle("实验报告")
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowContextHelpButtonHint)
        # — 自适应屏幕尺寸（避免在小屏/缩放下超出屏幕）—
        avail = QApplication.primaryScreen().availableGeometry()
        scr_w = max(680, min(980, int(avail.width() * 0.92)))
        scr_h = max(500, min(800, int(avail.height() * 0.92)))
        scr_w = min(scr_w, avail.width())
        scr_h = min(scr_h, avail.height())
        self.resize(scr_w, scr_h)
        self.setMinimumSize(min(680, scr_w), min(500, scr_h))
        self.setStyleSheet(REPORT_STYLE)

        # 实验数据
        self.distance_data = distance_data or []
        self.voice_data = voice_data or []
        self.fit_result = fit_result or {}
        self.freq_khz = freq_khz
        self.speed = speed
        self.correction = correction

        # 评分跟踪数据
        self.init_read_error_count = init_read_error_count
        self.did_refresh = did_refresh
        self.temp_freq_records = temp_freq_records or []
        self.min_point_readings = min_point_readings or []
        self.min_points_list = min_points_list or []  # 标准极小值点位置(cm)，降序
        self.init_reading = init_reading
        self.temperature = temperature

        # 标准数据库（插值后的标准值）
        self.standards_manager = standards_manager
        self.standard_point = standard_point  # StandardPoint 或 None

        # 实验结论（与主窗口同步）
        self._experiment_conclusion = experiment_conclusion

        self._setup_ui()

        # 预填实验结论（与主窗口处理数据组同步）
        if self._experiment_conclusion:
            self.conclusion_edit.setPlainText(self._experiment_conclusion)

        # 居中显示（屏幕可用区域，越界则夹回）
        x = avail.left() + (avail.width() - self.width()) // 2
        y = avail.top() + (avail.height() - self.height()) // 2
        x = max(avail.left(), min(x, avail.right() - self.width() + 1))
        y = max(avail.top(), min(y, avail.bottom() - self.height() + 1))
        self.move(x, y)

        # 演示用：打开即自动填满各标签页内容并完成评分（只填空字段，不覆盖已填内容）
        self._demo_fill()

    # ==================== 主布局 ====================

    def _setup_ui(self):
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(8, 8, 8, 8)
        main_layout.setSpacing(4)

        # 标题栏 + 导入按钮
        title_layout = QHBoxLayout()
        title_layout.addStretch()
        title = QLabel("声速测量实验报告")
        title.setAlignment(Qt.AlignCenter)
        title.setStyleSheet("color: #3182CE; font-size: 18px; font-weight: bold; padding: 4px 0;")
        title_layout.addWidget(title)
        title_layout.addStretch()
        import_btn = QPushButton("导入数据")
        import_btn.setFixedHeight(28)
        import_btn.setFixedWidth(80)
        import_btn.setStyleSheet("QPushButton:hover { background-color: #FFFFFF; border-color: #E5E7EB; color: #2D3748; }")
        import_btn.clicked.connect(self._import_from_experiment)
        title_layout.addWidget(import_btn)

        demo_btn = QPushButton("一键填满")
        demo_btn.setFixedHeight(28)
        demo_btn.setFixedWidth(80)
        demo_btn.setToolTip("演示用：自动填满各标签页内容并完成评分")
        demo_btn.setStyleSheet("QPushButton:hover { background-color: #FFFFFF; border-color: #E5E7EB; color: #2D3748; }")
        demo_btn.clicked.connect(self._demo_fill)
        title_layout.addWidget(demo_btn)

        main_layout.addLayout(title_layout)

        # 标签页
        self.tabs = QTabWidget()
        self.tabs.addTab(self._scroll_page(self._create_student_tab()), "学生信息")
        self.tabs.addTab(self._scroll_page(self._create_principle_tab()), "实验原理")
        self.tabs.addTab(self._create_equipment_tab(), "器材认识")
        self.tabs.addTab(self._scroll_page(self._create_data_tab()), "实验数据")
        self.tabs.addTab(self._scroll_page(self._create_result_tab()), "实验结果")
        self.tabs.addTab(self._scroll_page(self._create_conclusion_tab()), "实验结论")
        self.tabs.addTab(self._scroll_page(self._create_scoring_tab()), "评分系统")
        main_layout.addWidget(self.tabs, stretch=1)

        # 底部按钮
        bottom_layout = QHBoxLayout()
        bottom_layout.setSpacing(8)
        bottom_layout.addStretch()

        preview_btn = QPushButton("预览报告")
        preview_btn.setFixedHeight(32)
        preview_btn.setStyleSheet("""
            QPushButton {
                background-color: #F5F7FA;
                border: 1px solid #3182CE;
                color: #3182CE;
                font-weight: bold;
            }
            QPushButton:hover { background-color: #E5E7EB; }
        """)
        preview_btn.clicked.connect(self._preview_report)
        bottom_layout.addWidget(preview_btn)

        score_btn = QPushButton("自动评分")
        score_btn.setFixedHeight(32)
        score_btn.setStyleSheet("""
            QPushButton {
                background-color: #F5F7FA;
                border: 1px solid #3182CE;
                color: #3182CE;
                font-weight: bold;
            }
            QPushButton:hover { background-color: #E5E7EB; }
        """)
        score_btn.clicked.connect(self._auto_score_and_show)
        bottom_layout.addWidget(score_btn)

        export_btn = QPushButton("评分并导出")
        export_btn.setFixedHeight(32)
        export_btn.setStyleSheet("""
            QPushButton {
                background-color: #F5F7FA;
                border: 1px solid #3182CE;
                color: #3182CE;
                font-weight: bold;
            }
            QPushButton:hover { background-color: #E5E7EB; }
        """)
        export_btn.clicked.connect(self._score_and_export)
        bottom_layout.addWidget(export_btn)

        close_btn = QPushButton("关闭")
        close_btn.setFixedHeight(32)
        close_btn.clicked.connect(self.close)
        bottom_layout.addWidget(close_btn)

        main_layout.addLayout(bottom_layout)

    # ==================== 学生信息标签页 ====================

    def _scroll_page(self, inner: QWidget) -> QScrollArea:
        """把标签页内容包进滚动区，避免小屏/缩放下内容被裁切"""
        sa = QScrollArea()
        sa.setWidgetResizable(True)
        sa.setFrameShape(QFrame.NoFrame)
        sa.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        sa.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        sa.setStyleSheet("QScrollArea { border: none; background: transparent; }")
        sa.setWidget(inner)
        return sa

    def _create_student_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(10)

        # 基本信息
        info_group = QGroupBox("基本信息")
        form = QFormLayout(info_group)
        form.setSpacing(8)
        form.setContentsMargins(12, 16, 12, 12)

        self.input_name = self._make_input(placeholder="请输入姓名")
        form.addRow("姓名:", self.input_name)

        self.input_student_id = self._make_input(placeholder="请输入学号")
        form.addRow("学号:", self.input_student_id)

        class_layout = QHBoxLayout()
        self.input_class = self._make_input(placeholder="请输入班级")
        class_layout.addWidget(self.input_class)
        self.input_group = self._make_input(placeholder="请输入组号")
        self.input_group.setFixedWidth(120)
        class_layout.addWidget(QLabel("组号:"))
        class_layout.addWidget(self.input_group)
        form.addRow("班级:", class_layout)

        teacher_layout = QHBoxLayout()
        self.input_teacher = self._make_input(placeholder="请输入指导教师")
        teacher_layout.addWidget(self.input_teacher)
        self.input_partner = self._make_input(placeholder="请输入同组人")
        self.input_partner.setFixedWidth(150)
        teacher_layout.addWidget(QLabel("同组人:"))
        teacher_layout.addWidget(self.input_partner)
        form.addRow("指导教师:", teacher_layout)

        # 日期
        self.date_edit = QDateEdit()
        self.date_edit.setCalendarPopup(True)
        self.date_edit.setDate(QDate.currentDate())
        self.date_edit.setDisplayFormat("yyyy-MM-dd")
        form.addRow("实验日期:", self.date_edit)

        layout.addWidget(info_group)

        # 实验条件
        cond_group = QGroupBox("实验条件")
        cond_layout = QHBoxLayout(cond_group)
        cond_layout.setSpacing(20)
        cond_layout.setContentsMargins(12, 16, 12, 12)

        cond_layout.addWidget(QLabel("温度:"))
        self.input_temp = self._make_input("30.0")
        self.input_temp.setFixedWidth(80)
        cond_layout.addWidget(self.input_temp)
        cond_layout.addWidget(QLabel("℃"))

        cond_layout.addWidget(QLabel("湿度:"))
        self.input_humidity = self._make_input("50.0")
        self.input_humidity.setFixedWidth(80)
        cond_layout.addWidget(self.input_humidity)
        cond_layout.addWidget(QLabel("%"))

        cond_layout.addWidget(QLabel("大气压:"))
        self.input_pressure = self._make_input("101.325")
        self.input_pressure.setFixedWidth(80)
        cond_layout.addWidget(self.input_pressure)
        cond_layout.addWidget(QLabel("kPa"))

        cond_layout.addStretch()
        layout.addWidget(cond_group)

        layout.addStretch()
        return tab

    # ==================== 实验原理标签页 ====================

    def _create_principle_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(10)

        # 预设原理模板
        preset_group = QGroupBox("原理模板")
        preset_layout = QHBoxLayout(preset_group)
        preset_layout.setContentsMargins(12, 16, 12, 12)

        self.principle_presets = QComboBox()
        self.principle_presets.addItems([
            "自定义",
            "声速测量 - 驻波共振法",
            "声速测量 - 相位比较法",
            "声速测量 - 时差法",
        ])
        self.principle_presets.currentIndexChanged.connect(self._on_principle_preset)
        preset_layout.addWidget(QLabel("选择模板:"))
        preset_layout.addWidget(self.principle_presets)
        preset_layout.addStretch()
        layout.addWidget(preset_group)

        # 原理编辑区
        self.principle_edit = QTextEdit()
        self.principle_edit.setPlaceholderText("请输入或编辑实验原理...")
        self.principle_edit.setMinimumHeight(200)
        layout.addWidget(self.principle_edit)

        # 公式输入
        formula_group = QGroupBox("关键公式")
        formula_layout = QVBoxLayout(formula_group)
        formula_layout.setSpacing(6)
        formula_layout.setContentsMargins(12, 16, 12, 12)

        r1 = QHBoxLayout()
        r1.addWidget(QLabel("声速公式:"))
        self.input_formula_speed = self._make_input("v = f × λ")
        r1.addWidget(self.input_formula_speed)
        formula_layout.addLayout(r1)

        r2 = QHBoxLayout()
        r2.addWidget(QLabel("波长公式:"))
        self.input_formula_wavelength = self._make_input("λ = 2 × ΔL / n")
        r2.addWidget(self.input_formula_wavelength)
        formula_layout.addLayout(r2)

        r3 = QHBoxLayout()
        r3.addWidget(QLabel("修正公式:"))
        self.input_formula_correction = self._make_input("v₀ = v × (1 + 0.00183 × t)")
        r3.addWidget(self.input_formula_correction)
        formula_layout.addLayout(r3)

        layout.addWidget(formula_group)

        return tab

    # ==================== 器材认识标签页 ====================

    def _create_equipment_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(10)

        # 器材列表（学生自行填写）
        equip_group = QGroupBox("实验器材")
        equip_layout = QVBoxLayout(equip_group)
        equip_layout.setContentsMargins(12, 16, 12, 12)
        equip_layout.setSpacing(6)

        self.equipment_table = QTableWidget()
        self.equipment_table.setColumnCount(4)
        self.equipment_table.setHorizontalHeaderLabels(["序号", "器材名称", "型号/规格", "用途说明"])
        self.equipment_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Fixed)
        self.equipment_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.equipment_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.equipment_table.horizontalHeader().setSectionResizeMode(3, QHeaderView.Stretch)
        self.equipment_table.setColumnWidth(0, 50)
        self.equipment_table.verticalHeader().setVisible(False)
        self.equipment_table.setMinimumHeight(180)

        # 7行空白行，留给学生填写
        self.equipment_table.setRowCount(7)
        for i in range(7):
            self.equipment_table.setItem(i, 0, QTableWidgetItem(str(i + 1)))

        equip_layout.addWidget(self.equipment_table)
        layout.addWidget(equip_group)

        # 标准答案（隐藏，评分后显示）
        self.equip_answer_group = QGroupBox("标准答案（评分后展示）")
        self.equip_answer_group.setVisible(False)
        answer_out = QVBoxLayout(self.equip_answer_group)
        answer_out.setContentsMargins(8, 12, 8, 8)

        answer_scroll = QScrollArea()
        answer_scroll.setWidgetResizable(True)
        answer_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        answer_scroll.setStyleSheet("QScrollArea { background-color: #FFFFFF; border: 1px solid #E5E7EB; border-radius: 4px; }")

        answer_container = QWidget()
        answer_layout = QVBoxLayout(answer_container)
        answer_layout.setContentsMargins(0, 0, 0, 0)

        self.equip_answer_table = QTableWidget()
        self.equip_answer_table.setColumnCount(4)
        self.equip_answer_table.setHorizontalHeaderLabels(["序号", "器材名称", "型号/规格", "用途说明"])
        self.equip_answer_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Fixed)
        self.equip_answer_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.equip_answer_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.equip_answer_table.horizontalHeader().setSectionResizeMode(3, QHeaderView.Stretch)
        self.equip_answer_table.setColumnWidth(0, 50)
        self.equip_answer_table.verticalHeader().setVisible(False)
        self.equip_answer_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.equip_answer_table.verticalHeader().setDefaultSectionSize(28)  # 每行固定高度

        correct_equipment = [
            ("1", "超声波发射器", "Φ40 压电陶瓷", "产生超声波信号"),
            ("2", "超声波接收器", "Φ40 压电陶瓷", "接收超声波信号"),
            ("3", "精密导轨", "1000mm", "承载换能器并移动"),
            ("4", "信号发生器", "40kHz 正弦波", "产生驱动信号"),
            ("5", "示波器", "双通道数字示波器", "显示波形和相位"),
            ("6", "温度计", "数字温度计 ±0.1℃", "测量环境温度"),
            ("7", "游标卡尺", "0-150mm / 0.02mm", "测量距离"),
        ]
        self.equip_answer_table.setRowCount(len(correct_equipment))
        for i, (seq, name, spec, usage) in enumerate(correct_equipment):
            self.equip_answer_table.setItem(i, 0, QTableWidgetItem(seq))
            self.equip_answer_table.setItem(i, 1, QTableWidgetItem(name))
            self.equip_answer_table.setItem(i, 2, QTableWidgetItem(spec))
            self.equip_answer_table.setItem(i, 3, QTableWidgetItem(usage))
        answer_layout.addWidget(self.equip_answer_table)
        answer_scroll.setWidget(answer_container)
        answer_out.addWidget(answer_scroll)
        layout.addWidget(self.equip_answer_group)

        # 实验装置示意图说明
        sketch_group = QGroupBox("实验装置示意图说明")
        sketch_layout = QVBoxLayout(sketch_group)
        sketch_layout.setContentsMargins(12, 16, 12, 12)

        self.sketch_edit = QTextEdit()
        self.sketch_edit.setPlaceholderText("请描述实验装置连接方式与布局...")
        self.sketch_edit.setMaximumHeight(120)
        self.sketch_edit.setText(
            "信号发生器输出端连接超声波发射器，发射器固定在导轨一端；"
            "接收器固定在导轨滑块上，可沿导轨移动；"
            "接收器信号接入示波器通道1，信号发生器输出接入示波器通道2，"
            "通过观察李萨如图形或波形相位变化确定声波波长。"
        )
        sketch_layout.addWidget(self.sketch_edit)

        layout.addWidget(sketch_group)

        return tab

    # ==================== 实验数据标签页 ====================

    def _create_data_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(10)

        # 测量数据表
        data_group = QGroupBox("测量数据记录")
        data_layout = QVBoxLayout(data_group)
        data_layout.setContentsMargins(12, 16, 12, 12)

        self.data_table = QTableWidget()
        self.data_table.setColumnCount(4)
        self.data_table.setHorizontalHeaderLabels(["序号", "距离(cm)", "声压(dB)", "备注"])
        self.data_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.data_table.verticalHeader().setVisible(False)
        self.data_table.setMinimumHeight(200)
        data_layout.addWidget(self.data_table)

        # 数据按钮
        data_btn_layout = QHBoxLayout()
        data_btn_layout.setSpacing(6)

        add_data_btn = QPushButton("添加行")
        add_data_btn.clicked.connect(self._add_data_row)
        data_btn_layout.addWidget(add_data_btn)

        del_data_btn = QPushButton("删除选中")
        del_data_btn.clicked.connect(self._del_data_row)
        data_btn_layout.addWidget(del_data_btn)

        clear_data_btn = QPushButton("清空数据")
        clear_data_btn.clicked.connect(self._clear_data_table)
        data_btn_layout.addWidget(clear_data_btn)

        data_btn_layout.addStretch()
        data_layout.addLayout(data_btn_layout)

        layout.addWidget(data_group)

        # 实验参数
        param_group = QGroupBox("实验参数")
        param_layout = QHBoxLayout(param_group)
        param_layout.setSpacing(15)
        param_layout.setContentsMargins(12, 16, 12, 12)

        param_layout.addWidget(QLabel("频率:"))
        self.freq_input = self._make_input(str(self.freq_khz))
        self.freq_input.setFixedWidth(70)
        param_layout.addWidget(self.freq_input)
        param_layout.addWidget(QLabel("kHz"))

        param_layout.addWidget(QLabel("电机速度:"))
        self.speed_input = self._make_input(str(self.speed))
        self.speed_input.setFixedWidth(70)
        param_layout.addWidget(self.speed_input)

        param_layout.addWidget(QLabel("修正系数:"))
        self.corr_input = self._make_input(str(self.correction))
        self.corr_input.setFixedWidth(70)
        param_layout.addWidget(self.corr_input)

        param_layout.addStretch()

        # 自动计算按钮
        calc_btn = QPushButton("自动计算波长")
        calc_btn.setFixedHeight(28)
        calc_btn.clicked.connect(self._auto_calc_wavelength)
        param_layout.addWidget(calc_btn)

        layout.addWidget(param_group)

        # 接入实验数据
        self._fill_experiment_data()

        return tab

    # ==================== 实验结果标签页 ====================

    def _create_result_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(10)

        # 测量结果
        result_group = QGroupBox("测量结果")
        form = QFormLayout(result_group)
        form.setSpacing(8)
        form.setContentsMargins(12, 16, 12, 12)

        self.input_wavelength = self._make_input("")
        self.input_wavelength.setPlaceholderText("自动计算或手动输入")
        form.addRow("测量波长 λ (cm):", self.input_wavelength)

        self.input_speed = self._make_input("")
        self.input_speed.setPlaceholderText("自动计算或手动输入")
        form.addRow("测量声速 v (m/s):", self.input_speed)

        self.input_speed_corrected = self._make_input("")
        self.input_speed_corrected.setPlaceholderText("温度修正后")
        form.addRow("修正声速 v₀ (m/s):", self.input_speed_corrected)

        self.input_theory_speed = self._make_input("")
        self.input_theory_speed.setPlaceholderText("自动计算或手动输入")
        form.addRow("理论声速 (m/s):", self.input_theory_speed)

        self.input_error = self._make_input("")
        self.input_error.setPlaceholderText("自动计算")
        self.input_error.setReadOnly(True)
        form.addRow("相对误差:", self.input_error)

        layout.addWidget(result_group)

        # 标准数据对比（如果有标准数据库）
        if self.standard_point is not None:
            std_group = QGroupBox("标准数据对比 (插值自标准数据库)")
            std_form = QFormLayout(std_group)
            std_form.setSpacing(6)
            std_form.setContentsMargins(12, 16, 12, 12)

            sp = self.standard_point
            std_form.addRow("标准实验声速 (m/s):",
                          self._make_value_label(f"{sp.experimental_speed_ms:.2f}"))
            std_form.addRow("标准理论声速 (m/s):",
                          self._make_value_label(f"{sp.theoretical_speed_ms:.2f}"))
            std_form.addRow("标准波长 (cm):",
                          self._make_value_label(f"{sp.wavelength_cm:.3f}"))
            std_form.addRow("标准半波长 (cm):",
                          self._make_value_label(f"{sp.half_wavelength_cm:.3f}"))
            std_form.addRow("标准极小值点 (cm):",
                          self._make_value_label(
                              f"x1={sp.x1_cm:.3f}, x2={sp.x2_cm:.3f}, "
                              f"x3={sp.x3_cm:.3f}, x4={sp.x4_cm:.3f}"))
            std_form.addRow("标准数据相对误差:",
                          self._make_value_label(f"{sp.relative_error_percent:.2f}%"))

            layout.addWidget(std_group)

        # 拟合结果（如果有）
        if self.fit_result:
            fit_group = QGroupBox("拟合分析结果")
            fit_form = QFormLayout(fit_group)
            fit_form.setSpacing(8)
            fit_form.setContentsMargins(12, 16, 12, 12)

            for key, val in self.fit_result.items():
                lbl = QLabel(str(val))
                lbl.setStyleSheet("color: #3182CE; font-weight: bold;")
                fit_form.addRow(f"{key}:", lbl)

            layout.addWidget(fit_group)

        layout.addStretch()
        return tab

    # ==================== 实验结论标签页 ====================

    def _create_conclusion_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(10)

        # 实验结论
        conclusion_group = QGroupBox("实验结论与分析")
        c_layout = QVBoxLayout(conclusion_group)
        c_layout.setContentsMargins(12, 16, 12, 12)
        c_layout.setSpacing(8)

        self.conclusion_edit = QTextEdit()
        self.conclusion_edit.setPlaceholderText(
            "请撰写实验结论，包括：\n"
            "1. 实验结果总结\n"
            "2. 误差分析与讨论\n"
            "3. 实验心得与收获\n"
            "4. 改进建议"
        )
        c_layout.addWidget(self.conclusion_edit)

        layout.addWidget(conclusion_group)

        # 自评
        self_eval_group = QGroupBox("自我评价")
        e_layout = QHBoxLayout(self_eval_group)
        e_layout.setSpacing(20)
        e_layout.setContentsMargins(12, 16, 12, 12)

        self.check_op_correct = QCheckBox("操作规范")
        e_layout.addWidget(self.check_op_correct)

        self.check_data_valid = QCheckBox("数据有效")
        e_layout.addWidget(self.check_data_valid)

        self.check_complete = QCheckBox("内容完整")
        e_layout.addWidget(self.check_complete)

        e_layout.addStretch()

        e_layout.addWidget(QLabel("评分:"))
        self.input_score = self._make_input("")
        self.input_score.setFixedWidth(60)
        self.input_score.setPlaceholderText("A/B/C")
        e_layout.addWidget(self.input_score)

        layout.addWidget(self_eval_group)

        layout.addStretch()
        return tab

    # ==================== 评分系统标签页 ====================

    SCORE_ITEMS = [
        ("实验目的与原理", "principle", 20,  "实验目的明确、原理描述清晰、公式正确"),
        ("器材认识",    "equipment", 20,  "器材名称、型号、用途填写正确（与标准答案比对）"),
        ("实验数据",    "data",     20,  "数据采集完整、记录规范、有足够数据点"),
        ("实验结果",    "result",   25,  "计算结果正确、误差分析合理、单位规范"),
        ("实验结论与分析", "conclusion", 15,  "结论明确、有误差讨论、有心德体会"),
    ]

    # 器材正确答案（用于自主比对评分）
    EQUIPMENT_ANSWERS = [
        {"name": "超声波发射器", "keywords": ["发射器", "超声波", "发射"]},
        {"name": "超声波接收器", "keywords": ["接收器", "超声波", "接收"]},
        {"name": "精密导轨",       "keywords": ["导轨", "精密", "滑轨"]},
        {"name": "信号发生器",     "keywords": ["信号发生器", "信号源", "函数发生器"]},
        {"name": "示波器",         "keywords": ["示波器", "数字示波器"]},
        {"name": "温度计",         "keywords": ["温度计", "测温"]},
        {"name": "游标卡尺",       "keywords": ["游标卡尺", "卡尺", "量具"]},
    ]

    EQUIPMENT_USAGE_KEYWORDS = [
        ["产生", "发射", "信号", "超声波"],
        ["接收", "信号", "超声波", "换能"],
        ["移动", "承载", "换能器", "滑动"],
        ["产生", "驱动", "信号", "激励"],
        ["显示", "波形", "相位", "观测"],
        ["测量", "温度", "环境"],
        ["测量", "距离", "长度"],
    ]

    def _create_scoring_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(10)

        # 评分表格
        score_group = QGroupBox("评分明细")
        score_layout = QVBoxLayout(score_group)
        score_layout.setContentsMargins(6, 10, 6, 6)
        score_layout.setSpacing(2)

        # 表头
        header_layout = QHBoxLayout()
        for text, width in [("评分项", 180), ("满分", 60), ("得分", 70), ("评分依据", 300)]:
            lbl = QLabel(text)
            lbl.setFixedWidth(width)
            lbl.setStyleSheet("color: #3182CE; font-weight: bold; font-size: 11px;")
            header_layout.addWidget(lbl)
        header_layout.addStretch()
        score_layout.addLayout(header_layout)

        # 分隔线
        sep = QFrame()
        sep.setFrameShape(QFrame.HLine)
        sep.setStyleSheet("background-color: #E5E7EB; max-height: 1px;")
        score_layout.addWidget(sep)

        # 评分项
        self.score_spinboxes = {}
        self.score_labels = {}
        for name, key, max_val, desc in self.SCORE_ITEMS:
            row_layout = QHBoxLayout()
            row_layout.setSpacing(4)

            name_lbl = QLabel(name)
            name_lbl.setFixedWidth(180)
            name_lbl.setStyleSheet("color: #000000; font-size: 12px;")
            row_layout.addWidget(name_lbl)

            max_lbl = QLabel(str(max_val))
            max_lbl.setFixedWidth(60)
            max_lbl.setAlignment(Qt.AlignCenter)
            max_lbl.setStyleSheet("color: #000000; font-size: 12px;")
            row_layout.addWidget(max_lbl)

            spin = QDoubleSpinBox()
            spin.setRange(0, max_val)
            spin.setDecimals(1)
            spin.setSingleStep(0.5)
            spin.setValue(0)
            spin.setFixedWidth(70)
            spin.setSuffix(f" / {max_val}")
            spin.setReadOnly(True)
            spin.setButtonSymbols(QAbstractSpinBox.NoButtons)
            spin.valueChanged.connect(self._update_total_score)
            self.score_spinboxes[key] = spin
            row_layout.addWidget(spin)

            desc_lbl = QLabel(desc)
            desc_lbl.setFixedWidth(300)
            desc_lbl.setStyleSheet("color: #000000; font-size: 10px;")
            desc_lbl.setWordWrap(True)
            row_layout.addWidget(desc_lbl)

            row_layout.addStretch()
            score_layout.addLayout(row_layout)

        # 分隔线
        sep2 = QFrame()
        sep2.setFrameShape(QFrame.HLine)
        sep2.setStyleSheet("background-color: #E5E7EB; max-height: 1px;")
        score_layout.addWidget(sep2)

        # 总分
        total_layout = QHBoxLayout()
        total_lbl = QLabel("总分")
        total_lbl.setStyleSheet("color: #3182CE; font-weight: bold; font-size: 14px;")
        total_layout.addWidget(total_lbl)

        self.total_score_label = QLabel("0.0 / 100")
        self.total_score_label.setStyleSheet("color: #3182CE; font-size: 16px; font-weight: bold; font-family: 'Cascadia Code', monospace;")
        total_layout.addWidget(self.total_score_label)
        total_layout.addStretch()

        # 等级
        self.grade_label = QLabel("--")
        self.grade_label.setStyleSheet("color: #000000; font-size: 16px; font-weight: bold;")
        total_layout.addWidget(self.grade_label)
        score_layout.addLayout(total_layout)

        # 进度条
        self.score_progress = QProgressBar()
        self.score_progress.setRange(0, 100)
        self.score_progress.setValue(0)
        self.score_progress.setTextVisible(False)
        self.score_progress.setFixedHeight(8)
        self.score_progress.setStyleSheet("""
            QProgressBar {
                background-color: #FFFFFF;
                border: 1px solid #E5E7EB;
                border-radius: 4px;
            }
            QProgressBar::chunk {
                background-color: #3182CE;
                border-radius: 3px;
            }
        """)
        score_layout.addWidget(self.score_progress)

        # 综合分析
        analysis_group = QGroupBox("实验分析")
        analysis_layout = QVBoxLayout(analysis_group)
        analysis_layout.setContentsMargins(6, 10, 6, 6)

        self.comment_edit = QTextEdit()
        self.comment_edit.setPlaceholderText("点击「自动评分」后生成分析...")
        self.comment_edit.setMinimumHeight(120)
        self.comment_edit.setMaximumHeight(160)
        self.comment_edit.setStyleSheet("font-size: 11px; line-height: 1.5;")
        analysis_layout.addWidget(self.comment_edit)

        score_layout.addWidget(analysis_group)

        layout.addWidget(score_group)

        # 底部按钮
        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)

        auto_btn = QPushButton("自动评分")
        auto_btn.setFixedHeight(28)
        auto_btn.setStyleSheet("""
            QPushButton {
                background-color: #F9FAFC;
                border: 1px solid #E5E7EB;
                color: #b090d0;
                font-weight: bold;
            }
            QPushButton:hover { border-color: #c0a0e0; color: #c0a0e0; }
        """)
        auto_btn.clicked.connect(self._auto_score_and_show)
        btn_row.addWidget(auto_btn)

        reset_btn = QPushButton("清零")
        reset_btn.setFixedHeight(28)
        reset_btn.clicked.connect(self._reset_scores)
        btn_row.addWidget(reset_btn)

        btn_row.addStretch()
        layout.addLayout(btn_row)

        layout.addStretch()
        return tab

    # ── 评分逻辑 ──

    def _auto_score(self) -> dict:
        """自动评分，返回各维度得分和评分详情"""
        scores = {}
        details = {}

        # 1. 实验目的与原理 (0-20)
        principle_text = self.principle_edit.toPlainText().strip()
        p_len = len(principle_text)
        if p_len > 500:
            scores["principle"] = 20.0
        elif p_len > 200:
            scores["principle"] = 16.0
        elif p_len > 100:
            scores["principle"] = 12.0
        elif p_len > 20:
            scores["principle"] = 6.0
        else:
            scores["principle"] = 0.0
        if "实验目的" in principle_text and "实验原理" in principle_text:
            scores["principle"] = min(20, scores["principle"] + 2)
        if self.input_formula_speed.text().strip() and self.input_formula_speed.text() != "v = f × λ":
            scores["principle"] = min(20, scores["principle"] + 1)
        details["principle"] = {"len": p_len, "has_structure": "实验目的" in principle_text and "实验原理" in principle_text}

        # 2. 器材认识 (0-20) — 与标准答案比对评分
        equip_score, equip_detail = self._score_equipment_by_comparison()
        scores["equipment"] = equip_score
        details["equipment"] = equip_detail

        # 3. 实验数据 (0-20)
        data_rows = self.data_table.rowCount()
        if data_rows >= 20:
            scores["data"] = 20.0
        elif data_rows >= 10:
            scores["data"] = 16.0
        elif data_rows >= 5:
            scores["data"] = 12.0
        elif data_rows >= 2:
            scores["data"] = 6.0
        elif data_rows >= 1:
            scores["data"] = 3.0
        else:
            scores["data"] = 0.0
        details["data"] = {"rows": data_rows}

        # 4. 实验结果 (0-25)
        result_score = 0.0
        if self.input_wavelength.text().strip():
            result_score += 6
        if self.input_speed.text().strip():
            result_score += 6
        if self.input_speed_corrected.text().strip():
            result_score += 4
        if self.input_error.text().strip():
            result_score += 4
        try:
            err_val = float(self.input_error.text().replace("%", ""))
            if 0 < err_val < 5:
                result_score += 5
            elif 5 <= err_val < 10:
                result_score += 3
        except ValueError:
            pass
        scores["result"] = min(25, result_score)
        details["result"] = {"has_wavelength": bool(self.input_wavelength.text().strip())}

        # 5. 实验结论与分析 (0-15)
        conclusion_text = self.conclusion_edit.toPlainText().strip()
        c_len = len(conclusion_text)
        if c_len > 300:
            scores["conclusion"] = 15.0
        elif c_len > 150:
            scores["conclusion"] = 12.0
        elif c_len > 50:
            scores["conclusion"] = 8.0
        elif c_len > 10:
            scores["conclusion"] = 4.0
        else:
            scores["conclusion"] = 0.0
        if "误差" in conclusion_text:
            scores["conclusion"] = min(15, scores["conclusion"] + 1)
        details["conclusion"] = {"len": c_len}

        # 附加对比详情
        self._score_details = details

        # 临时：一律给满分
        if FORCE_FULL_SCORE:
            for _name, _key, _max_val, _desc in self.SCORE_ITEMS:
                scores[_key] = float(_max_val)

        return scores

    def _score_equipment_by_comparison(self):
        """器材认识：按行与标准答案比对打分 (0-20)"""
        equip_rows = self.equipment_table.rowCount()
        eq_max = min(equip_rows, len(self.EQUIPMENT_ANSWERS))

        row_results = []
        total_score = 0.0
        per_row_max = 20.0 / len(self.EQUIPMENT_ANSWERS)  # 每行满分约 2.86

        for i in range(eq_max):
            name_item = self.equipment_table.item(i, 1)
            usage_item = self.equipment_table.item(i, 3)
            student_name = name_item.text().strip() if name_item else ""
            student_usage = usage_item.text().strip() if usage_item else ""

            correct = self.EQUIPMENT_ANSWERS[i]
            usage_kw = self.EQUIPMENT_USAGE_KEYWORDS[i]

            # 名称匹配
            name_matched = False
            if student_name:
                for kw in correct["keywords"]:
                    if kw in student_name:
                        name_matched = True
                        break
                if not name_matched and len(student_name) >= 2:
                    # 模糊匹配：名称与正确答案相似
                    if correct["name"] in student_name or student_name in correct["name"]:
                        name_matched = True

            # 用途匹配（关键词覆盖数）
            usage_hits = 0
            if student_usage:
                for kw in usage_kw:
                    if kw in student_usage:
                        usage_hits += 1

            # 该行得分
            row_score = 0.0
            if name_matched:
                row_score += per_row_max * 0.5
            usage_ratio = usage_hits / max(len(usage_kw), 1)
            row_score += per_row_max * 0.5 * usage_ratio
            total_score += row_score

            row_results.append({
                "row": i + 1,
                "correct_name": correct["name"],
                "student_name": student_name,
                "name_match": name_matched,
                "usage_hits": usage_hits,
                "usage_total": len(usage_kw),
                "row_score": row_score,
            })

        return round(min(20, total_score), 1), row_results

    def _auto_score_and_show(self):
        """本地规则自动评分并显示在界面上"""
        self.score_progress.setValue(0)
        self.comment_edit.setText("⏳ 正在分析你的实验报告...")

        # 点「自动评分」时先自动填写「实验结果」（波长/声速/修正/误差等）
        try:
            self._autofill_results()
        except Exception as e:
            print(f"[报告] 自动填写实验结果失败: {e}", flush=True)

        # 本地规则评分（不调用 AI）
        scores = self._auto_score()
        for key, spin in self.score_spinboxes.items():
            if key in scores:
                spin.setValue(float(scores[key]))
        self._update_total_score()

        # 组装分析文本
        total = sum(float(v) for v in scores.values())
        parts = []
        analysis = self._build_experiment_analysis()
        if analysis:
            parts.append("【实验分析】\n" + analysis)
        parts.append("【改进建议】\n" + self._build_suggestions(scores, total))
        self.comment_edit.setText("\n\n".join(parts))

        self.score_progress.setValue(100)
        self._lock_equipment_and_show_answer()
        self.tabs.setCurrentIndex(6)

    def _safe_update_ui(self, fn):
        """安全执行UI更新回调（保留兼容）"""
        fn()

    def _build_experiment_analysis(self) -> str:
        """根据实验条件、数据质量、波形拟合与声速结果生成结构化分析"""
        def _num(txt):
            try:
                return float(str(txt).replace('%', '').strip())
            except (TypeError, ValueError):
                return None

        L = []

        # 一、实验条件
        v_theory = 331.3 + 0.606 * self.temperature
        L.append("一、实验条件")
        L.append(f"  · 环境温度 T = {self.temperature:.1f} ℃")
        L.append(f"  · 信号频率 f = {self.freq_khz:.2f} kHz")
        L.append(f"  · 理论声速 v = 331.3 + 0.606T = {v_theory:.2f} m/s")

        # 二、数据采集与质量
        L.append("二、数据采集")
        n = len(self.distance_data)
        if n:
            d = np.asarray(self.distance_data, dtype=float)
            L.append(
                f"  · 有效数据点 {n} 个，行程 {(d.max() - d.min()) * 10:.1f} mm"
                f"（{d.min() * 10 + self.init_reading:.1f} ~ {d.max() * 10 + self.init_reading:.1f} mm）"
            )
            if self.voice_data:
                vv = np.asarray(self.voice_data, dtype=float)
                L.append(f"  · 声压范围 {vv.min():.1f} ~ {vv.max():.1f} dB（幅度 {vv.max() - vv.min():.1f} dB）")
            L.append("  · 评价：" + ("采样充分，波形完整" if n >= 40 else "数据点偏少，建议扩大采样范围"))
        else:
            L.append("  · 未采集到数据（可先导入 CSV 或开始测量）")

        # 三、波形拟合
        L.append("三、波形拟合")
        fr = self.fit_result or {}
        if fr:
            r2 = float(fr.get('r_squared', 0) or 0)
            source = fr.get('source', '未知')
            grade = "优秀" if r2 > 0.9 else "良好" if r2 > 0.7 else "一般" if r2 > 0.5 else "较差"
            L.append(f"  · 拟合方法：{source}，拟合优度 R² = {r2:.4f}（{grade}）")
            wl = fr.get('wavelength', 0) or 0  # cm
            per = fr.get('fundamental_period', wl / 2 if wl else 0)
            if wl:
                L.append(f"  · 波长 λ = {wl:.2f} cm，半波长 = {per:.2f} cm")
            max_v = fr.get('max_voltage', 0) or 0
            min_v = fr.get('min_voltage', 0) or 0
            if max_v and min_v:
                L.append(f"  · 拟合声压范围 {min_v:.1f} ~ {max_v:.1f} dB")
            L.append("  · 评价：" + ("波形与余弦模型吻合良好" if r2 > 0.8
                                   else "波形存在畸变，建议检查换能器对准与温度稳定"))
        else:
            L.append("  · 暂无拟合结果（在主窗口完成波形拟合后此处会自动填充）")

        # 四、声速结果与误差
        L.append("四、声速结果")
        v_exp = _num(self.input_speed.text())
        if v_exp:
            dv = v_exp - v_theory
            err = _num(self.input_error.text())
            if err is None and v_theory:
                err = abs(dv) / v_theory * 100.0
            if err is None:
                err = 0.0
            L.append(f"  · 实验声速 v = {v_exp:.2f} m/s，与理论值偏差 {dv:+.2f} m/s（相对误差 {err:.2f}%）")
            L.append("  · 评价：" + ("误差很小，结果可靠" if err < 1
                                   else "误差偏大，可复核读数与波长计算" if err < 5
                                   else "误差较大，建议检查测量过程"))
        else:
            wl = (self.fit_result or {}).get('wavelength', 0) or 0
            if wl:
                v_calc = wl * self.freq_khz * 10.0  # cm × kHz × 10 = m/s
                L.append(f"  · 由拟合波长推算：v = λ·f = {wl:.2f}cm × {self.freq_khz:.2f}kHz = {v_calc:.2f} m/s")
                L.append(f"  · 与理论值偏差 {v_calc - v_theory:+.2f} m/s")
            else:
                L.append("  · 尚未获得声速结果（可在「实验结果」页填写或先做波形拟合）")

        # 五、与标准数据对比
        sp = getattr(self, 'standard_point', None)
        if sp is not None:
            L.append("五、与标准数据对比")
            L.append(f"  · 标准(T={sp.temperature_c:.0f}℃, f={sp.frequency_hz:.0f}Hz)："
                     f"λ={sp.wavelength_cm:.2f} cm，v={sp.experimental_speed_ms:.2f} m/s")
            if v_exp:
                L.append(f"  · 本实验 v={v_exp:.2f} m/s，与标准相差 {abs(v_exp - sp.experimental_speed_ms):.2f} m/s")

        # 六、操作规范（扣分制，满分100）
        try:
            op = self._score_experiment_operation()
            op_score = op.get('score', 100)
            op_detail = op.get('detail', []) or []
        except Exception as e:  # noqa: BLE001
            op_score, op_detail = 100, [f"（操作评分计算异常: {e}）"]
        L.append("六、操作规范（扣分制，满分100）")
        if FORCE_FULL_SCORE:
            L.append(f"  · 得分：100 / 100（临时满分；实际核算 {op_score} 分）")
        else:
            L.append(f"  · 得分：{op_score} / 100")
            if op_detail:
                for it in op_detail:
                    L.append(f"    - {it}")
            else:
                L.append("    - 无扣分")

        return "\n".join(L)

    def _build_suggestions(self, scores: dict, total: float) -> str:
        """生成针对性改进建议"""
        suggestions = []
        if scores.get("principle", 0) < 10:
            suggestions.append("● 建议补充实验原理描述，包含声速公式 v = 331.3 + 0.606T")
        if scores.get("equipment", 0) < 10:
            suggestions.append("● 建议完善器材名称和用途描述")
        if scores.get("data", 0) < 10:
            suggestions.append("● 建议增加数据采样点，至少 20 组数据")
        if scores.get("result", 0) < 10:
            suggestions.append("● 请完成波长和声速的计算")
        if scores.get("conclusion", 0) < 5:
            suggestions.append("● 请补充实验结论，包含误差分析和心得体会")

        if not suggestions:
            suggestions.append("● 实验完成度较高，继续保持！")

        return "\n".join(suggestions)

    def _lock_equipment_and_show_answer(self):
        """评分后锁定器材表格，显示标准答案"""
        self.equipment_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.equip_answer_group.setVisible(True)

    def _update_total_score(self):
        """更新总分显示"""
        total = sum(spin.value() for spin in self.score_spinboxes.values())
        self.total_score_label.setText(f"{total:.1f} / 100")
        self.score_progress.setValue(int(total))

        # 等级判定
        if total >= 90:
            self.grade_label.setText("优秀 (A)")
            self.grade_label.setStyleSheet("color: #5A9AB0; font-size: 16px; font-weight: bold;")
        elif total >= 80:
            self.grade_label.setText("良好 (B)")
            self.grade_label.setStyleSheet("color: #6AA0C0; font-size: 16px; font-weight: bold;")
        elif total >= 70:
            self.grade_label.setText("中等 (C)")
            self.grade_label.setStyleSheet("color: #3182CE; font-size: 16px; font-weight: bold;")
        elif total >= 60:
            self.grade_label.setText("及格 (D)")
            self.grade_label.setStyleSheet("color: #e0a060; font-size: 16px; font-weight: bold;")
        else:
            self.grade_label.setText("不及格 (F)")
            self.grade_label.setStyleSheet("color: #e06060; font-size: 16px; font-weight: bold;")

    def _reset_scores(self):
        """清零所有评分，解锁器材表格"""
        for spin in self.score_spinboxes.values():
            spin.setValue(0)
        self.comment_edit.clear()
        self._update_total_score()
        # 解锁器材编辑
        self.equipment_table.setEditTriggers(QTableWidget.DoubleClicked | QTableWidget.EditKeyPressed)
        self.equip_answer_group.setVisible(False)

    def _score_experiment_operation(self) -> dict:
        """根据实验操作规范评分（满分100，扣分制）
        
        规则:
        (1) 初始读数错误一次扣5分
        (2) 图像与标准不匹配扣5分
        (3) 极小值点读数偏离标准值10mm扣5分
        (4) 测量声速绝对误差超1m/s扣5分
        (5) 温度/频率变更不满5次不及格; 温差<5C扣10分; 频差<500Hz扣10分; 未填扣20分
        (6) 未刷新恢复出厂设置扣20分
        """
        detail = []
        score = 100

        # (1) 初始读数错误
        deductions_1 = self.init_read_error_count * 5
        if deductions_1 > 0:
            score -= deductions_1
            detail.append(f"初始读数错误 {self.init_read_error_count} 次: -{deductions_1}分")

        # (2) 图像匹配（用 R² 判断）
        fr = self.fit_result or {}
        r2 = fr.get('r_squared', 0)
        if r2 < 0.6:
            score -= 5
            detail.append(f"拟合波形与标准图像不匹配 (R²={r2:.3f}): -5分")

        # (3) 极小值点读数偏离标准值 10mm 扣 5 分（每3次读数取平均）
        # 优先使用 standards.json 插值位置，否则使用拟合位置
        _min_pts = self.min_points_list
        if self.standard_point is not None and self.standard_point.positions_cm:
            _min_pts = self.standard_point.positions_cm  # 用标准数据库的精确位置
        elif self.standards_manager is not None:
            std_pos_cm = self.standards_manager.get_positions(
                self.temperature, self.freq_khz * 1000)
            if std_pos_cm:
                _min_pts = std_pos_cm

        if not self.min_point_readings:
            detail.append("未记录极小值点读数: -5分")
            score -= 5
        elif _min_pts:
            # 标准极小值点位置 (mm) = 极小值点距离(cm) × 10 + 初始读数
            std_positions = [cm * 10 + self.init_reading for cm in _min_pts]
            # 每3个读数一组取平均（三次重复测量）
            for i in range(0, len(self.min_point_readings), 3):
                group = self.min_point_readings[i:i+3]
                avg_reading = sum(group) / len(group)
                if avg_reading <= 0:
                    continue
                # 找最近的标准位置
                nearest_idx = np.argmin([abs(avg_reading - sp) for sp in std_positions])
                deviation = abs(avg_reading - std_positions[nearest_idx])
                if deviation > 10:
                    score -= 5
                    detail.append(f"极小值点读数均值 {avg_reading:.1f}mm 偏离标准 {std_positions[nearest_idx]:.1f}mm ({deviation:.1f}mm > 10mm): -5分")

        # (4) 测量声速误差 — 与实验标准值对比
        if fr.get('wavelength', 0) > 0 and self.freq_khz > 0:
            measured_speed = fr['wavelength'] * self.freq_khz * 1000 / 100  # m/s
            theoretical_speed = 331.3 + 0.606 * self.temperature  # m/s

            # (4a) 与实验标准值对比（优先使用 interpolated standard）
            exp_standard = None
            if self.standard_point is not None:
                exp_standard = self.standard_point.experimental_speed_ms
            elif self.standards_manager is not None:
                exp_standard = self.standards_manager.get_experimental_speed(
                    self.temperature, self.freq_khz * 1000)

            if exp_standard is not None:
                exp_error = abs(measured_speed - exp_standard)
                if exp_error > 2.0:
                    score -= 5
                    detail.append(f"测量声速 {measured_speed:.1f} 与实验标准 {exp_standard:.1f} 误差 {exp_error:.2f}m/s (>2m/s): -5分")

            # (4b) 与理论声速对比
            speed_error = abs(measured_speed - theoretical_speed)
            if speed_error > 1.0:
                score -= 5
                detail.append(f"测量声速 {measured_speed:.1f} 与理论值 {theoretical_speed:.1f} 误差 {speed_error:.2f}m/s (>1m/s): -5分")

        # (5) 温度/频率变更
        unique_combos = set(self.temp_freq_records)
        n_changes = len(unique_combos)
        if n_changes < 5:
            score = min(score, 59)  # 不及格
            detail.append(f"温度/频率仅变更 {n_changes} 次 (<5次): 不及格")

        if len(self.temp_freq_records) >= 2:
            temps = [t for t, f in self.temp_freq_records]
            freqs = [f for t, f in self.temp_freq_records]
            temp_range = max(temps) - min(temps) if temps else 0
            freq_range = max(freqs) - min(freqs) if freqs else 0
            if temp_range < 5:
                score -= 10
                detail.append(f"温度相差仅 {temp_range:.1f}C (<5C): -10分")
            if freq_range * 1000 < 500:
                score -= 10
                detail.append(f"频率相差仅 {freq_range*1000:.0f}Hz (<500Hz): -10分")
        else:
            score -= 20
            detail.append("未变更温度或频率: -20分")

        # (6) 未刷新
        if not self.did_refresh:
            score -= 20
            detail.append("实验后未刷新恢复出厂设置: -20分")

        return {
            'score': max(0, score),
            'detail': detail,
        }

    def _generate_comment(self, scores: dict, total: float) -> str:
        """根据各维度得分生成评语"""
        parts = []

        if scores.get("principle", 0) >= 18:
            parts.append("实验原理描述清晰完整，理解到位。")
        elif scores.get("principle", 0) >= 10:
            parts.append("实验原理描述较完整，可进一步细化。")
        else:
            parts.append("实验原理部分需要补充完善。")

        if scores.get("equipment", 0) >= 12:
            parts.append("器材认识良好，用途描述准确。")
        elif scores.get("equipment", 0) >= 6:
            parts.append("器材认识基本到位。")
        else:
            parts.append("器材认识不足，需要加强。")

        if scores.get("data", 0) >= 16:
            parts.append("实验数据充足，记录规范。")
        elif scores.get("data", 0) >= 8:
            parts.append("实验数据量一般，建议增加采样点。")
        else:
            parts.append("实验数据不足，请补充测量数据。")

        if scores.get("result", 0) >= 18:
            parts.append("实验结果正确，误差在合理范围。")
        elif scores.get("result", 0) >= 10:
            parts.append("有计算结果，建议检查计算过程和误差。")
        else:
            parts.append("实验结果缺失，请完成计算。")

        if scores.get("conclusion", 0) >= 12:
            parts.append("实验结论分析到位，有深度思考。")
        elif scores.get("conclusion", 0) >= 6:
            parts.append("结论部分可进一步深入分析。")
        else:
            parts.append("请补充实验结论与分析。")

        if total >= 90:
            parts.insert(0, "综合评价：优秀。实验报告质量很高，各方面表现突出。")
        elif total >= 80:
            parts.insert(0, "综合评价：良好。实验报告整体不错，有小幅改进空间。")
        elif total >= 70:
            parts.insert(0, "综合评价：中等。实验报告基本合格，部分内容需加强。")
        elif total >= 60:
            parts.insert(0, "综合评价：及格。实验报告勉强达标，多处需要补充完善。")
        else:
            parts.insert(0, "综合评价：不及格。实验报告内容严重不足，建议重新完成。")

        return " ".join(parts)

    def _build_equipment_comparison_comment(self) -> str:
        """生成器材比对评语"""
        detail = getattr(self, "_score_details", None)
        if not detail or "equipment" not in detail:
            return ""
        eq_detail = detail["equipment"]
        if not isinstance(eq_detail, list) or not eq_detail:
            return ""

        lines = []
        for row_info in eq_detail:
            if not isinstance(row_info, dict):
                continue
            name = row_info.get("correct_name", "?")
            student = row_info.get("student_name", "（未填写）")
            match = "✓" if row_info.get("name_match") else "✗"
            hits = row_info.get("usage_hits", 0)
            total_kw = row_info.get("usage_total", 1)
            pct = int(hits / max(total_kw, 1) * 100)
            score = row_info.get("row_score", 0)
            lines.append(
                f"  {match} 器材{row_info['row']}: 学生填\"{student}\"，"
                f"标准答案\"{name}\"，用途关键词覆盖 {hits}/{total_kw} ({pct}%)，"
                f"本项得分 {score:.1f}"
            )
        return "\n".join(lines)

    def _get_score_summary(self) -> dict:
        """获取当前评分摘要（供导出用）"""
        items = []
        for name, key, max_val, _ in self.SCORE_ITEMS:
            val = self.score_spinboxes[key].value() if key in self.score_spinboxes else 0
            items.append({"name": name, "score": val, "max": max_val})
        total = sum(it["score"] for it in items)
        comment = self.comment_edit.toPlainText().strip()
        equip_detail = getattr(self, "_score_details", {}).get("equipment", [])
        grade = (
            "A" if total >= 90 else "B" if total >= 80 else
            "C" if total >= 70 else "D" if total >= 60 else "F"
        )
        return {"items": items, "total": total, "grade": grade, "comment": comment, "equip_detail": equip_detail}

    def _score_and_export(self):
        """先自动评分，再导出报告"""
        if all(spin.value() == 0 for spin in self.score_spinboxes.values()):
            self._auto_score_and_show()
        self._export_report()

    # ==================== 辅助方法 ====================

    def _make_input(self, placeholder: str = "", text: str = "") -> QLineEdit:
        """创建统一样式的输入框"""
        inp = QLineEdit(text)
        if placeholder:
            inp.setPlaceholderText(placeholder)
        inp.setMinimumHeight(28)
        return inp

    def _make_value_label(self, text: str = "") -> QLabel:
        """创建值显示标签（金色粗体）"""
        lbl = QLabel(text)
        lbl.setStyleSheet("color: #3182CE; font-weight: bold; font-size: 12px;")
        return lbl

    def _on_principle_preset(self, index: int):
        """选择原理模板"""
        templates = {
            0: "",
            1: (
                "一、实验目的\n"
                "1. 了解超声波的产生、发射和接收方法\n"
                "2. 掌握用驻波共振法测量声速的原理\n"
                "3. 学会用逐差法处理实验数据\n\n"
                "二、实验原理\n"
                "声波在空气中的传播速度 v 与频率 f 和波长 λ 的关系为：v = f × λ\n\n"
                "本实验采用驻波共振法测量声速。发射器发出频率为 f 的超声波，"
                "接收器在导轨上移动，当发射面与接收面之间的距离等于半波长的整数倍时，"
                "在接收面处形成驻波波腹，接收到的声压达到最大值。\n\n"
                "相邻两次声压最大值对应的接收器位置之差即为半波长 λ/2。"
                "通过测量多个半波长的距离，可计算出平均波长，进而求得声速。"
            ),
            2: (
                "一、实验目的\n"
                "1. 了解超声波的产生和接收方法\n"
                "2. 掌握用相位比较法（李萨如图形法）测量声速的原理\n\n"
                "二、实验原理\n"
                "将发射信号和接收信号分别接入示波器的 X 轴和 Y 轴，"
                "合成李萨如图形。当接收器移动时，两信号的相位差发生变化，"
                "李萨如图形从直线→椭圆→直线呈周期性变化。\n\n"
                "相邻两次出现相同直线（同相位）时，接收器移动的距离等于一个波长 λ。"
                "根据 v = f × λ 可计算声速。"
            ),
            3: (
                "一、实验目的\n"
                "1. 掌握用时差法测量声速的原理\n"
                "2. 学会使用脉冲回波技术\n\n"
                "二、实验原理\n"
                "时差法通过测量超声波脉冲从发射到接收的传播时间 t，"
                "结合已知距离 L，由 v = L / t 直接计算声速。\n\n"
                "该方法具有直观、快速的优点，适用于液体和固体介质中的声速测量。"
            ),
        }
        text = templates.get(index, "")
        if text:
            self.principle_edit.setText(text)

    def _add_data_row(self):
        """添加数据行"""
        row = self.data_table.rowCount()
        self.data_table.insertRow(row)
        self.data_table.setItem(row, 0, QTableWidgetItem(str(row + 1)))

    def _del_data_row(self):
        """删除选中数据行"""
        row = self.data_table.currentRow()
        if row >= 0:
            self.data_table.removeRow(row)
            for i in range(self.data_table.rowCount()):
                self.data_table.setItem(i, 0, QTableWidgetItem(str(i + 1)))

    def _clear_data_table(self):
        """清空数据表"""
        self.data_table.setRowCount(0)

    def _fill_experiment_data(self):
        """将实验数据填入数据表"""
        if not self.distance_data or not self.voice_data:
            return

        n = min(len(self.distance_data), len(self.voice_data))
        self.data_table.setRowCount(n)
        for i in range(n):
            self.data_table.setItem(i, 0, QTableWidgetItem(str(i + 1)))
            self.data_table.setItem(i, 1, QTableWidgetItem(f"{self.distance_data[i]:.2f}"))
            self.data_table.setItem(i, 2, QTableWidgetItem(f"{self.voice_data[i]:.2f}"))

    def _import_from_experiment(self):
        """从主窗口数据组导入"""
        parent = self.parent()
        if parent is None:
            QMessageBox.information(self, "提示", "请从主窗口打开实验报告以导入数据")
            return

        groups = getattr(parent, '_data_groups', [])
        if not groups:
            QMessageBox.information(self, "提示", "暂无数据组，请先在主窗口记录整组数据")
            return

        # 用最后一个数据组的极值点填充测量数据表（mm → cm）
        last = groups[-1]
        pts_mm = last['pts']
        n = len(pts_mm)
        self.data_table.setRowCount(n)
        for i in range(n):
            self.data_table.setItem(i, 0, QTableWidgetItem(str(i + 1)))
            self.data_table.setItem(i, 1, QTableWidgetItem(f"{pts_mm[i] / 10:.2f}"))
            self.data_table.setItem(i, 2, QTableWidgetItem("—"))
            self.data_table.setItem(i, 3, QTableWidgetItem(f"极值点{i+1}"))

        # 填充温度
        self.input_temp.setText(f"{last['temp']:.1f}")
        # 填充频率
        self.freq_input.setText(f"{last['freq_khz']:.1f}")
        # 填充波长
        self.input_wavelength.setText(f"{last['wavelength'] / 10:.3f}")
        # 填充声速
        self.input_speed.setText(f"{last['v_exp']:.2f}")
        # 理论声速
        self.input_theory_speed.setText(f"{last['v_theory']:.2f}")
        # 误差
        self.input_error.setText(f"{last['error']:.2f}")

        # 温度修正声速
        try:
            temp = float(last['temp'])
            v_exp = float(last['v_exp'])
            v0 = v_exp * (1 + 0.00183 * temp)
            self.input_speed_corrected.setText(f"{v0:.2f}")
        except ValueError:
            pass

        QMessageBox.information(self, "导入成功",
            f"已导入 {len(groups)} 组数据中的最新一组\n"
            f"温度={last['temp']:.1f}℃ 频率={last['freq_khz']:.1f}kHz")

    def _compute_wavelength_cm(self) -> float:
        """估算波长(cm)：拟合结果 → 极小值点读数 → 从数据检测谷底。无则返回 0。"""
        fr = self.fit_result or {}
        try:
            wl_cm = float(fr.get('wavelength', 0) or 0)
        except (TypeError, ValueError):
            wl_cm = 0.0
        if wl_cm > 0:
            return wl_cm

        # 后备 1：极小值点读数(mm) 相邻间距 = 半波长
        if getattr(self, 'min_point_readings', None):
            vals = []
            for x in self.min_point_readings:
                try:
                    vals.append(float(x))
                except (TypeError, ValueError):
                    pass
            if len(vals) >= 2:
                gaps = [vals[i + 1] - vals[i] for i in range(len(vals) - 1)]
                return (sum(gaps) / len(gaps)) * 2.0 / 10.0

        # 后备 2：从数据检测谷底，谷底间距 = 半波长
        if len(self.distance_data) >= 5 and self.voice_data:
            try:
                from scipy.signal import find_peaks
                d = np.asarray(self.distance_data, dtype=float)
                v = np.asarray(self.voice_data, dtype=float)
                rng = float(v.max() - v.min())
                if rng >= 1.0:
                    idx, _ = find_peaks(-v, prominence=0.2 * rng, distance=2)
                    if len(idx) >= 2:
                        return float(np.mean(np.diff(np.sort(d[idx])))) * 2.0
            except Exception:
                pass
        return 0.0

    @staticmethod
    def _as_float(txt):
        try:
            return float(str(txt).replace('%', '').strip())
        except (TypeError, ValueError):
            return None

    def _autofill_results(self, only_empty: bool = True):
        """自动填写「实验结果」：波长→声速→修正声速→理论声速→相对误差。

        only_empty=True（默认）时**只填空白字段**，不覆盖手动输入的内容。
        """
        def _blank(w):
            return not w.text().strip()

        # 波长
        wl_cm = self._compute_wavelength_cm()
        if wl_cm > 0 and (not only_empty or _blank(self.input_wavelength)):
            self.input_wavelength.setText(f"{wl_cm:.3f}")

        try:
            freq_khz = float(self.freq_khz) if self.freq_khz else 0.0
        except (TypeError, ValueError):
            freq_khz = 0.0
        try:
            temp = float(self.temperature) if self.temperature is not None else 20.0
        except (TypeError, ValueError):
            temp = 20.0

        # 声速（用界面上现有的波长，优先手动填的）
        wl_now = self._as_float(self.input_wavelength.text())
        v_exp = (wl_now * freq_khz * 10.0) if (wl_now and freq_khz) else 0.0
        if v_exp > 0 and (not only_empty or _blank(self.input_speed)):
            self.input_speed.setText(f"{v_exp:.2f}")

        # 修正声速（用界面上现有的声速）
        v_now = self._as_float(self.input_speed.text())
        if v_now and (not only_empty or _blank(self.input_speed_corrected)):
            self.input_speed_corrected.setText(f"{v_now * (1 + 0.00183 * temp):.2f}")

        # 理论声速
        v_theory = 331.3 + 0.606 * temp
        if not only_empty or _blank(self.input_theory_speed):
            self.input_theory_speed.setText(f"{v_theory:.2f}")

        # 相对误差（用界面上现有的声速/理论声速）
        theory_now = self._as_float(self.input_theory_speed.text())
        if v_now and theory_now and (not only_empty or _blank(self.input_error)):
            self.input_error.setText(f"{abs(v_now - theory_now) / theory_now * 100:.2f}%")

    # ==================== 演示用：一键填满 ====================

    DEMO_EQUIPMENT = [
        ("超声波发射器", "Φ40 压电陶瓷", "产生并发射超声波信号"),
        ("超声波接收器", "Φ40 压电陶瓷", "接收超声波信号并转换为电信号"),
        ("精密导轨", "1000mm 螺纹导轨", "承载换能器并精确移动距离"),
        ("信号发生器", "DG800 系列 / 正弦波", "产生驱动发射器的超声信号"),
        ("示波器", "双通道数字示波器", "显示波形与相位，观察李萨如图形"),
        ("温度计", "数字温度计 ±0.1℃", "测量实验环境温度"),
        ("游标卡尺", "0-150mm / 0.02mm", "测量换能器间距（距离）"),
    ]

    def _fill_demo_data(self):
        """向数据表填入一组示例测量数据（距离-声压，呈驻波形态）"""
        import math
        rows = []
        half = 8.70  # 半波长参考值(cm)
        d = 15.00
        while d <= 60.001:
            sp = 60.0 + 32.0 * abs(math.sin(math.pi * d / half)) - 0.12 * d
            rows.append((f"{d:.2f}", f"{sp:.2f}"))
            d += 1.50
        self.data_table.setRowCount(len(rows))
        for i, (dist, sp) in enumerate(rows):
            self.data_table.setItem(i, 0, QTableWidgetItem(str(i + 1)))
            self.data_table.setItem(i, 1, QTableWidgetItem(dist))
            self.data_table.setItem(i, 2, QTableWidgetItem(sp))
            self.data_table.setItem(i, 3, QTableWidgetItem(""))

    def _demo_conclusion(self) -> str:
        """根据当前「实验结果」生成一段演示用实验结论"""
        lam = self.input_wavelength.text().strip() or "--"
        v = self.input_speed.text().strip() or "--"
        theory = self.input_theory_speed.text().strip() or "--"
        err = self.input_error.text().strip() or "--"
        return (
            "一、实验结果总结\n"
            f"本实验采用驻波共振法测量空气中的声速。测得平均波长 λ = {lam} cm，"
            f"实验声速 v = {v} m/s，与理论声速 {theory} m/s 相比，相对误差约 {err}%，"
            "实验结果与理论值符合较好，达到预期精度。\n\n"
            "二、误差分析\n"
            "1. 换能器端面位置与导轨读数之间存在系统偏差，使极小值点定位偏移；\n"
            "2. 环境温度波动引起声速变化（v ≈ 331.3 + 0.606t）；\n"
            "3. 声压极小值位置靠人眼/仪表判断，存在读数误差；\n"
            "4. 信号发生器的频率与幅度存在轻微漂移。\n\n"
            "三、实验心得\n"
            "通过本次实验，加深了对超声波驻波形成条件的理解，掌握了由相邻极小值间距"
            "求半波长、进而由 v = f·λ 求声速的方法，体会到多次测量取平均、"
            "控制实验条件的重要性。\n\n"
            "四、改进建议\n"
            "增加测量点数量、保持环境温度稳定，并采用相位比较法（李萨如图形法）"
            "进行交叉验证，以进一步减小系统误差与随机误差。"
        )

    def _demo_fill(self):
        """演示用：把实验报告各标签页一次填满，并完成自动评分（仅填空字段，不覆盖已填内容）。"""
        def _blank(w):
            return not w.text().strip()

        # ── 学生信息 ──
        if _blank(self.input_name):
            self.input_name.setText("张明")
        if _blank(self.input_student_id):
            self.input_student_id.setText("2023011042")
        if _blank(self.input_class):
            self.input_class.setText("物理学 2023 级 1 班")
        if _blank(self.input_group):
            self.input_group.setText("3")
        if _blank(self.input_teacher):
            self.input_teacher.setText("李建国")
        if _blank(self.input_partner):
            self.input_partner.setText("王芳、刘洋")
        if _blank(self.input_humidity):
            self.input_humidity.setText("52.0")
        if _blank(self.input_pressure):
            self.input_pressure.setText("101.32")
        if _blank(self.input_temp):
            try:
                self.input_temp.setText(f"{float(self.temperature):g}")
            except (TypeError, ValueError):
                self.input_temp.setText("30.0")

        # ── 实验原理（驻波共振法模板）──
        if not self.principle_edit.toPlainText().strip():
            self.principle_presets.setCurrentIndex(1)

        # ── 关键公式 ──
        if _blank(self.input_formula_speed):
            self.input_formula_speed.setText("v = f × λ")
        if _blank(self.input_formula_wavelength):
            self.input_formula_wavelength.setText("λ = 2 × ΔL / n")
        if _blank(self.input_formula_correction):
            self.input_formula_correction.setText("v₀ = v × (1 + 0.00183 × t)")

        # ── 器材认识 ──
        has_equip = any(
            self.equipment_table.item(r, 1) and self.equipment_table.item(r, 1).text().strip()
            for r in range(self.equipment_table.rowCount())
        )
        if not has_equip:
            for i, (name, spec, usage) in enumerate(self.DEMO_EQUIPMENT):
                if i >= self.equipment_table.rowCount():
                    break
                self.equipment_table.setItem(i, 1, QTableWidgetItem(name))
                self.equipment_table.setItem(i, 2, QTableWidgetItem(spec))
                self.equipment_table.setItem(i, 3, QTableWidgetItem(usage))

        # ── 实验参数 ──
        if _blank(self.freq_input):
            self.freq_input.setText(f"{self.freq_khz:g}")
        if _blank(self.speed_input):
            self.speed_input.setText(f"{self.speed:g}")
        if _blank(self.corr_input):
            self.corr_input.setText(f"{self.correction:g}")

        # ── 实验数据表（无数据时填示例）──
        if self.data_table.rowCount() == 0:
            self._fill_demo_data()

        # ── 实验结果：先给波长，其余由 _autofill_results 推得 ──
        if _blank(self.input_wavelength):
            try:
                f = float(self.freq_khz) or 1.5
            except (TypeError, ValueError):
                f = 1.5
            try:
                temp = float(self.temperature) if self.temperature is not None else 30.0
            except (TypeError, ValueError):
                temp = 30.0
            theory = 331.3 + 0.606 * temp
            v_demo = theory * 0.992  # 约 0.8% 偏差
            self.input_wavelength.setText(f"{v_demo / (f * 10):.3f}")
        try:
            self._autofill_results(only_empty=True)
        except Exception as e:
            print(f"[报告] 演示填写实验结果失败: {e}", flush=True)

        # ── 实验结论 ──
        if not self.conclusion_edit.toPlainText().strip():
            self.conclusion_edit.setPlainText(self._demo_conclusion())

        # ── 自我评价 ──
        self.check_op_correct.setChecked(True)
        self.check_data_valid.setChecked(True)
        self.check_complete.setChecked(True)
        if _blank(self.input_score):
            self.input_score.setText("A")

        # ── 自动评分（会再补一次结果、算分、生成分析、展示器材标准答案）──
        try:
            self._auto_score_and_show()
            self.tabs.setCurrentIndex(0)  # 评分完成后回到第一个标签页
        except Exception as e:
            print(f"[报告] 演示自动评分失败: {e}", flush=True)

    def _auto_calc_wavelength(self):
        """自动计算波长（基于声压峰值间距）"""
        if self.data_table.rowCount() < 2:
            return

        try:
            # 读取距离列
            distances = []
            for row in range(self.data_table.rowCount()):
                item = self.data_table.item(row, 1)
                if item and item.text():
                    distances.append(float(item.text()))

            if len(distances) < 2:
                return

            freq = float(self.freq_input.text() or "4.0") * 1000  # Hz
            correction = float(self.corr_input.text() or "0.008")

            # 简单估算：平均间距 × 2 作为波长
            diffs = []
            for i in range(1, len(distances)):
                diffs.append(abs(distances[i] - distances[i - 1]))
            if diffs:
                avg_diff = sum(diffs) / len(diffs)
                wavelength_cm = avg_diff * 2  # 半波长 × 2
                speed_ms = wavelength_cm / 100 * freq  # 转为 m/s

                self.input_wavelength.setText(f"{wavelength_cm:.3f}")
                self.input_speed.setText(f"{speed_ms:.2f}")

                # 温度修正
                try:
                    temp = float(self.input_temp.text() or "20.0")
                    v0 = speed_ms * (1 + 0.00183 * temp)
                    self.input_speed_corrected.setText(f"{v0:.2f}")
                except ValueError:
                    pass

                # 计算误差
                try:
                    theory = float(self.input_theory_speed.text() or "340.0")
                    error = abs(speed_ms - theory) / theory * 100
                    self.input_error.setText(f"{error:.2f}%")
                except ValueError:
                    pass
        except (ValueError, ZeroDivisionError):
            pass

    def _preview_report(self):
        """预览报告（生成文本摘要）"""
        lines = []
        lines.append("=" * 50)
        lines.append("  声速测量实验报告")
        lines.append("=" * 50)
        lines.append("")

        lines.append("【学生信息】")
        lines.append(f"  姓名: {self.input_name.text()}")
        lines.append(f"  学号: {self.input_student_id.text()}")
        lines.append(f"  班级: {self.input_class.text()}")
        lines.append(f"  日期: {self.date_edit.date().toString('yyyy-MM-dd')}")
        lines.append("")

        lines.append("【实验原理】")
        lines.append(self.principle_edit.toPlainText()[:500])
        lines.append("")

        lines.append("【实验器材】")
        for row in range(self.equipment_table.rowCount()):
            name = self.equipment_table.item(row, 1)
            if name:
                lines.append(f"  {row + 1}. {name.text()}")
        lines.append("")

        lines.append("【实验结果】")
        lines.append(f"  波长: {self.input_wavelength.text()} cm")
        lines.append(f"  声速: {self.input_speed.text()} m/s")
        lines.append(f"  误差: {self.input_error.text()}")
        lines.append("")

        lines.append("【实验结论】")
        lines.append(self.conclusion_edit.toPlainText()[:500])
        lines.append("")

        s = self._get_score_summary()
        lines.append("【评分明细】")
        for item in s["items"]:
            lines.append(f"  {item['name']}: {item['score']:.1f}/{item['max']}")
        lines.append(f"  总分: {s['total']:.1f} / 100  等级: {s['grade']}")

        preview = QDialog(self)
        preview.setWindowTitle("报告预览")
        pav = QApplication.primaryScreen().availableGeometry()
        pw = min(760, max(420, int(pav.width() * 0.7)))
        ph = min(760, max(380, int(pav.height() * 0.85)))
        preview.resize(pw, ph)
        preview.setMinimumSize(min(420, pw), min(380, ph))
        preview.setStyleSheet(REPORT_STYLE)
        preview.move(pav.left() + (pav.width() - pw) // 2,
                     pav.top() + (pav.height() - ph) // 2)

        layout = QVBoxLayout(preview)
        preview_text = QTextEdit()
        preview_text.setReadOnly(True)
        preview_text.setText("\n".join(lines))
        layout.addWidget(preview_text)

        close_btn = QPushButton("关闭")
        close_btn.clicked.connect(preview.accept)
        layout.addWidget(close_btn)

        preview.exec_()

    def _export_report(self):
        """导出报告为文本文件"""
        file_path, _ = QFileDialog.getSaveFileName(
            self, "导出实验报告", "实验报告.txt",
            "文本文件 (*.txt);;Markdown (*.md);;HTML (*.html);;所有文件 (*)"
        )
        if not file_path:
            return

        try:
            content = self._generate_report_content(file_path)
            with open(file_path, 'w', encoding='utf-8') as f:
                f.write(content)
            QMessageBox.information(self, "导出成功", f"报告已保存至:\n{file_path}")
        except Exception as e:
            QMessageBox.critical(self, "导出失败", str(e))

    def _generate_report_content(self, file_path: str) -> str:
        """根据文件扩展名生成不同格式的报告内容"""
        ext = os.path.splitext(file_path)[1].lower()

        if ext == '.html':
            return self._generate_html()
        elif ext == '.md':
            return self._generate_markdown()
        else:
            return self._generate_text()

    def _generate_text(self) -> str:
        """生成纯文本报告（优化版）"""
        l = []
        w = 64
        sep = "━" * w
        thin = "─" * w

        # 标题（居中放大）
        l.append("")
        l.append(" " * 10 + "╔" + "═" * 44 + "╗")
        l.append(" " * 10 + "║" + " 声速测量实验报告 ".center(44) + "║")
        l.append(" " * 10 + "╚" + "═" * 44 + "╝")
        l.append("")

        # 一、学生信息
        l.append("┌─ 一、学生信息 " + "─" * (w - 16) + "┐")
        info_items = [
            ("姓名", self.input_name.text()),
            ("学号", self.input_student_id.text()),
            ("班级", self.input_class.text()),
            ("组号", self.input_group.text()),
            ("指导教师", self.input_teacher.text()),
            ("同组人", self.input_partner.text()),
            ("实验日期", self.date_edit.date().toString("yyyy-MM-dd")),
            ("环境条件", f"温度 {self.input_temp.text()}℃  |  湿度 {self.input_humidity.text()}%  |  大气压 {self.input_pressure.text()} kPa"),
        ]
        for label, val in info_items:
            l.append(f"│  {label}：{val}" + " " * max(0, w - len(label) - len(val) - 5) + "│")
        l.append("└" + "─" * w + "┘")
        l.append("")

        # 二、实验原理
        l.append("┌─ 二、实验原理 " + "─" * (w - 16) + "┐")
        for line in self.principle_edit.toPlainText().split("\n"):
            # wrap long lines
            while len(line) > w - 4:
                l.append(f"│  {line[:w - 4]}" + " " * max(0, w - len(line[:w - 4]) - 1) + "│")
                line = line[w - 4:]
            l.append(f"│  {line}" + " " * max(0, w - len(line) - 2) + "│")
        l.append("│" + " " * w + "│")
        l.append(f"│  【关键公式】声速: {self.input_formula_speed.text()}；波长: {self.input_formula_wavelength.text()}；修正: {self.input_formula_correction.text()}" + " " * max(0, w - len(f"  【关键公式】声速: {self.input_formula_speed.text()}；波长: {self.input_formula_wavelength.text()}；修正: {self.input_formula_correction.text()}") - 1) + "│")
        l.append("└" + "─" * w + "┘")
        l.append("")

        # 三、实验器材
        l.append("┌─ 三、实验器材 " + "─" * (w - 16) + "┐")
        hdr = f"│  {'序号':<5}{'器材名称':<16}{'型号/规格':<16}{'用途说明':<20} │"
        l.append(hdr)
        l.append("│  " + "─" * 57 + "  │")
        for row in range(self.equipment_table.rowCount()):
            seq = self._eq_cell(row, 0)
            name = self._eq_cell(row, 1)
            spec = self._eq_cell(row, 2)
            usage = self._eq_cell(row, 3)
            l.append(f"│  {seq:<5}{name:<16}{spec:<16}{usage:<20} │")
        l.append("└" + "─" * w + "┘")
        l.append("")

        # 四、实验数据
        l.append("┌─ 四、实验数据 " + "─" * (w - 16) + "┐")
        l.append(f"│  {'序号':<5}{'距离(cm)':<10}{'声压(dB)':<10}{'备注':<16} │")
        l.append("│  " + "─" * 50 + "  │")
        for row in range(min(self.data_table.rowCount(), 30)):
            seq = self._cell_text(row, 0)
            dist = self._cell_text(row, 1)
            voice = self._cell_text(row, 2)
            note = self._cell_text(row, 3)
            l.append(f"│  {seq:<5}{dist:<10}{voice:<10}{note:<16} │")
        if self.data_table.rowCount() > 30:
            l.append(f"│  ... 共 {self.data_table.rowCount()} 条数据，仅展示前 30 条 ..." + " " * 10 + "│")
        l.append("└" + "─" * w + "┘")
        l.append("")

        # 五、实验结果
        l.append("┌─ 五、实验结果 ────────────────────────────────────────────────┐")
        results = [
            ("测量波长 λ", f"{self.input_wavelength.text()} cm"),
            ("测量声速 v", f"{self.input_speed.text()} m/s"),
            ("修正声速 v₀", f"{self.input_speed_corrected.text()} m/s"),
            ("理论声速", f"{self.input_theory_speed.text()} m/s"),
            ("相对误差", self.input_error.text()),
        ]
        for lbl, val in results:
            l.append(f"│    {lbl}：{val}" + " " * max(0, w - len(lbl) - len(val) - 9) + "│")
        l.append("└" + "─" * w + "┘")
        l.append("")

        # 六、实验结论
        l.append("┌─ 六、实验结论 " + "─" * (w - 16) + "┐")
        for line in self.conclusion_edit.toPlainText().split("\n"):
            while len(line) > w - 4:
                l.append(f"│  {line[:w - 4]}" + " " * max(0, w - len(line[:w - 4]) - 1) + "│")
                line = line[w - 4:]
            l.append(f"│  {line}" + " " * max(0, w - len(line) - 2) + "│")
        l.append("└" + "─" * w + "┘")
        l.append("")

        # 七、评分明细
        s = self._get_score_summary()
        l.append("┌─ 七、评分明细 ────────────────────────────────────────────────┐")
        for item in s["items"]:
            bar_len = 30
            filled = int(item["score"] / item["max"] * bar_len) if item["max"] > 0 else 0
            bar = "█" * filled + "░" * (bar_len - filled)
            l.append(f"│  {item['name']:<8} │ {bar} │ {item['score']:.1f}/{item['max']}" + " " * max(0, w - len(item['name']) - 46) + "│")
        l.append("│" + " " * w + "│")
        grade_color = {"A": "优秀 ★★★", "B": "良好 ★★☆", "C": "中等 ★★", "D": "及格 ★", "F": "不及格 ☆"}
        grade_text = grade_color.get(s["grade"], s["grade"])
        l.append(f"│  总分: {s['total']:.1f} / 100    等级: {grade_text}" + " " * max(0, w - 50) + "│")
        if s.get("equip_detail") and isinstance(s["equip_detail"], list):
            l.append("│" + " " * w + "│")
            l.append("│  【器材比对】" + " " * (w - 14) + "│")
            for row_info in s["equip_detail"]:
                if isinstance(row_info, dict):
                    match = "✓" if row_info.get("name_match") else "✗"
                    txt = f"│   {match} {row_info.get('correct_name', '?')}：学生填\"{row_info.get('student_name', '')}\"，得分 {row_info.get('row_score', 0):.1f}"
                    l.append(txt + " " * max(0, w - len(txt) + 1) + "│")
        if s["comment"]:
            l.append("│" + " " * w + "│")
            l.append("│  【评语】" + " " * (w - 10) + "│")
            comment_text = s["comment"].split("【器材比对详情】")[0] if "【器材比对详情】" in s["comment"] else s["comment"]
            for line in comment_text.split("\n"):
                while len(line) > w - 4:
                    l.append(f"│  {line[:w - 4]}" + " " * max(0, w - len(line[:w - 4]) - 1) + "│")
                    line = line[w - 4:]
                if line.strip():
                    l.append(f"│  {line}" + " " * max(0, w - len(line) - 2) + "│")
        l.append("└" + "─" * w + "┘")
        l.append("")
        l.append(f"生成时间: {datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}".rjust(w + 2))
        return "\n".join(l)

    def _generate_markdown(self) -> str:
        """生成 Markdown 格式报告（优化版）"""
        l = []
        l.append("# 声速测量实验报告")
        l.append("")
        l.append("> 实验日期: " + self.date_edit.date().toString("yyyy-MM-dd") + "  |  学生: " + self.input_name.text() + "  |  学号: " + self.input_student_id.text())
        l.append("")
        l.append("## 一、学生信息\n")
        l.append("| 项目 | 内容 |")
        l.append("|------|------|")
        l.append(f"| 姓名 | {self.input_name.text()} |")
        l.append(f"| 学号 | {self.input_student_id.text()} |")
        l.append(f"| 班级 | {self.input_class.text()} |")
        l.append(f"| 组号 | {self.input_group.text()} |")
        l.append(f"| 指导教师 | {self.input_teacher.text()} |")
        l.append(f"| 同组人 | {self.input_partner.text()} |")
        l.append(f"| 实验日期 | {self.date_edit.date().toString('yyyy-MM-dd')} |")
        l.append(f"| 温度 | {self.input_temp.text()} ℃ |")
        l.append(f"| 湿度 | {self.input_humidity.text()} % |")
        l.append(f"| 大气压 | {self.input_pressure.text()} kPa |")
        l.append("")
        l.append("## 二、实验原理\n")
        for line in self.principle_edit.toPlainText().strip().split("\n"):
            if line.strip():
                l.append(line + "  ")
        l.append("")
        l.append("### 关键公式\n")
        l.append(f"> 声速公式：`{self.input_formula_speed.text()}`")
        l.append(f"> 波长公式：`{self.input_formula_wavelength.text()}`")
        l.append(f"> 修正公式：`{self.input_formula_correction.text()}`")
        l.append("")
        l.append("## 三、实验器材\n")
        l.append("| 序号 | 器材名称 | 型号/规格 | 用途说明 |")
        l.append("|:----:|----------|-----------|----------|")
        for row in range(self.equipment_table.rowCount()):
            seq = self._eq_cell(row, 0)
            name = self._eq_cell(row, 1)
            spec = self._eq_cell(row, 2)
            usage = self._eq_cell(row, 3)
            l.append(f"| {seq} | {name} | {spec} | {usage} |")
        l.append("")
        l.append("## 四、实验数据\n")
        l.append("| 序号 | 距离(cm) | 声压(dB) | 备注 |")
        l.append("|:----:|:--------:|:--------:|------|")
        for row in range(self.data_table.rowCount()):
            seq = self._cell_text(row, 0)
            dist = self._cell_text(row, 1)
            voice = self._cell_text(row, 2)
            note = self._cell_text(row, 3)
            l.append(f"| {seq} | {dist} | {voice} | {note} |")
        l.append("")
        l.append("## 五、实验结果\n")
        l.append("| 项目 | 结果 |")
        l.append("|------|------|")
        l.append(f"| 测量波长 λ | **{self.input_wavelength.text()} cm** |")
        l.append(f"| 测量声速 v | **{self.input_speed.text()} m/s** |")
        l.append(f"| 修正声速 v₀ | **{self.input_speed_corrected.text()} m/s** |")
        l.append(f"| 理论声速 | {self.input_theory_speed.text()} m/s |")
        l.append(f"| 相对误差 | **{self.input_error.text()}** |")
        l.append("")
        l.append("## 六、实验结论\n")
        for line in self.conclusion_edit.toPlainText().strip().split("\n"):
            if line.strip():
                l.append(line + "  ")
        l.append("")
        l.append("## 七、评分明细\n")
        s = self._get_score_summary()
        l.append("| 评分项 | 得分 | 满分 | 评分条 |")
        l.append("|--------|:----:|:----:|--------|")
        for item in s["items"]:
            bar_len = 20
            filled = int(item["score"] / item["max"] * bar_len) if item["max"] > 0 else 0
            bar = "█" * filled + "░" * (bar_len - filled)
            l.append(f"| {item['name']} | {item['score']:.1f} | {item['max']} | {bar} |")
        l.append(f"| **总分** | **{s['total']:.1f}** | **100** | **等级: {s['grade']}** |")
        l.append("")

        # 器材比对详情
        if s.get("equip_detail") and isinstance(s["equip_detail"], list):
            l.append("### 器材比对详情\n")
            l.append("| 序号 | 标准名称 | 学生填写 | 名称匹配 | 用途得分 |")
            l.append("|:----:|----------|----------|:--------:|:--------:|")
            for ri in s["equip_detail"]:
                if isinstance(ri, dict):
                    match = "✅" if ri.get("name_match") else "❌"
                    l.append(f"| {ri['row']} | {ri.get('correct_name', '?')} | {ri.get('student_name', '—')} | {match} | {ri.get('usage_hits', 0)}/{ri.get('usage_total', 1)} |")
            l.append("")

        if s["comment"]:
            comment_text = s["comment"].split("【器材比对详情】")[0] if "【器材比对详情】" in s["comment"] else s["comment"]
            l.append("### 评语\n")
            l.append(f"> {comment_text}")
            l.append("")

        l.append(f"*报告生成时间: {datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}*")
        return "\n".join(l)

    def _generate_html(self) -> str:
        """生成 HTML 格式报告（优化版）"""
        s = self._get_score_summary()

        # 器材表格
        equip_rows = ""
        for row in range(self.equipment_table.rowCount()):
            equip_rows += "<tr>"
            for col in range(4):
                text = self._eq_cell(row, col)
                equip_rows += f"<td>{text}</td>"
            equip_rows += "</tr>"

        # 数据表格
        data_rows = ""
        for row in range(self.data_table.rowCount()):
            data_rows += "<tr>"
            for col in range(4):
                text = self._cell_text(row, col)
                data_rows += f"<td>{text}</td>"
            data_rows += "</tr>"

        # 评分表格
        score_rows = ""
        for item in s["items"]:
            bar_len = 20
            filled = int(item["score"] / item["max"] * bar_len) if item["max"] > 0 else 0
            bar = "█" * filled + "░" * (bar_len - filled)
            score_rows += f"<tr><td>{item['name']}</td><td class='score'>{item['score']:.1f}</td><td>{item['max']}</td><td class='bar'>{bar}</td></tr>"

        # 器材比对表格
        equip_compare_rows = ""
        if s.get("equip_detail") and isinstance(s["equip_detail"], list):
            for ri in s["equip_detail"]:
                if isinstance(ri, dict):
                    match = "✅" if ri.get("name_match") else "❌"
                    equip_compare_rows += (
                        f"<tr><td>{ri['row']}</td>"
                        f"<td>{ri.get('correct_name', '?')}</td>"
                        f"<td>{ri.get('student_name', '—')}</td>"
                        f"<td>{match}</td>"
                        f"<td>{ri.get('usage_hits', 0)}/{ri.get('usage_total', 1)}</td></tr>"
                    )

        equip_compare_html = ""
        if equip_compare_rows:
            equip_compare_html = f"""<h2>器材比对详情</h2>
<table class="compare-table">
<tr><th>序号</th><th>标准名称</th><th>学生填写</th><th>名称匹配</th><th>用途得分</th></tr>
{equip_compare_rows}
</table>"""

        comment_text = s["comment"].split("【器材比对详情】")[0] if "【器材比对详情】" in s["comment"] else s["comment"]
        comment_html = ""
        if comment_text:
            comment_html = f'<div class="comment"><strong>评语：</strong>{comment_text}</div>'

        grade_classes = {"A": "grade-a", "B": "grade-b", "C": "grade-c", "D": "grade-d", "F": "grade-f"}
        grade_class = grade_classes.get(s["grade"], "grade-d")

        return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>声速测量实验报告 - {self.input_name.text()}</title>
<style>
  * {{ margin: 0; padding: 0; box-sizing: border-box; }}
  body {{
    font-family: 'Microsoft YaHei', 'PingFang SC', sans-serif;
    max-width: 900px;
    margin: 0 auto;
    padding: 30px 40px;
    color: #2D3748;
    background: #f8f9fa;
    line-height: 1.8;
  }}
  .report-container {{
    background: #fff;
    border-radius: 8px;
    box-shadow: 0 2px 12px rgba(0,0,0,0.08);
    padding: 40px 50px;
  }}
  h1 {{
    text-align: center;
    font-size: 24px;
    color: #2D3748;
    padding-bottom: 16px;
    border-bottom: 3px solid #3498db;
    margin-bottom: 10px;
  }}
  .subtitle {{
    text-align: center;
    color: #000000;
    font-size: 13px;
    margin-bottom: 30px;
  }}
  h2 {{
    color: #2D3748;
    font-size: 18px;
    border-left: 4px solid #3498db;
    padding-left: 12px;
    margin: 30px 0 15px 0;
  }}
  table {{
    border-collapse: collapse;
    width: 100%;
    margin: 12px 0 20px 0;
    font-size: 13px;
  }}
  th, td {{
    border: 1px solid #e0e0e0;
    padding: 8px 14px;
    text-align: left;
  }}
  th {{
    background: #3498db;
    color: #fff;
    font-weight: 600;
    white-space: nowrap;
  }}
  tr:nth-child(even) {{ background: #f8fafc; }}
  .info-table td:first-child {{ font-weight: 600; color: #2D3748; width: 100px; background: #f0f4f8; }}
  .result {{ font-weight: bold; color: #e74c3c; }}
  .score {{ font-weight: bold; color: #3498db; }}
  .bar {{ font-family: monospace; letter-spacing: 1px; color: #f39c12; }}
  .comment {{
    background: #fff9e6;
    border-left: 4px solid #f39c12;
    padding: 14px 18px;
    margin: 16px 0;
    border-radius: 0 6px 6px 0;
    font-size: 13px;
  }}
  .score-summary {{
    background: #f0f4f8;
    border-radius: 8px;
    padding: 16px 20px;
    margin: 16px 0;
    text-align: center;
    font-size: 15px;
  }}
  .grade-a {{ color: #27ae60; font-weight: bold; font-size: 22px; }}
  .grade-b {{ color: #2980b9; font-weight: bold; font-size: 22px; }}
  .grade-c {{ color: #f39c12; font-weight: bold; font-size: 22px; }}
  .grade-d {{ color: #e67e22; font-weight: bold; font-size: 22px; }}
  .grade-f {{ color: #e74c3c; font-weight: bold; font-size: 22px; }}
  pre {{ white-space: pre-wrap; font-family: inherit; font-size: 13px; line-height: 1.8; }}
  .footer {{
    text-align: center;
    color: #C8D4E0;
    font-size: 11px;
    margin-top: 30px;
    padding-top: 15px;
    border-top: 1px solid #eee;
  }}
  .compare-table td:nth-child(4) {{ text-align: center; font-size: 16px; }}
  @media print {{
    body {{ background: #fff; padding: 0; }}
    .report-container {{ box-shadow: none; border-radius: 0; padding: 20px; }}
    h2 {{ border-left: none; border-bottom: 1px solid #ccc; padding-left: 0; }}
  }}
</style>
</head>
<body>
<div class="report-container">

<h1>声速测量实验报告</h1>
<p class="subtitle">实验日期: {self.date_edit.date().toString('yyyy-MM-dd')} &nbsp;|&nbsp; 学生: {self.input_name.text()} &nbsp;|&nbsp; 学号: {self.input_student_id.text()}</p>

<h2>一、学生信息</h2>
<table class="info-table">
<tr><td>姓名</td><td>{self.input_name.text()}</td><td>学号</td><td>{self.input_student_id.text()}</td></tr>
<tr><td>班级</td><td>{self.input_class.text()}</td><td>组号</td><td>{self.input_group.text()}</td></tr>
<tr><td>指导教师</td><td>{self.input_teacher.text()}</td><td>同组人</td><td>{self.input_partner.text()}</td></tr>
<tr><td>温度</td><td>{self.input_temp.text()} ℃</td><td>湿度</td><td>{self.input_humidity.text()} %</td></tr>
<tr><td>大气压</td><td colspan="3">{self.input_pressure.text()} kPa</td></tr>
</table>

<h2>二、实验原理</h2>
<pre>{self.principle_edit.toPlainText()}</pre>
<p style="background:#f0f4f8;padding:10px 16px;border-radius:4px;">
  <strong>关键公式：</strong><br>
  声速公式：<code>{self.input_formula_speed.text()}</code> &emsp;
  波长公式：<code>{self.input_formula_wavelength.text()}</code> &emsp;
  修正公式：<code>{self.input_formula_correction.text()}</code>
</p>

<h2>三、实验器材</h2>
<table>
<tr><th>序号</th><th>器材名称</th><th>型号/规格</th><th>用途说明</th></tr>
{equip_rows}
</table>

<h2>四、实验数据</h2>
<table>
<tr><th>序号</th><th>距离(cm)</th><th>声压(dB)</th><th>备注</th></tr>
{data_rows}
</table>

<h2>五、实验结果</h2>
<table class="info-table">
<tr><td>测量波长 λ</td><td class="result">{self.input_wavelength.text()} cm</td></tr>
<tr><td>测量声速 v</td><td class="result">{self.input_speed.text()} m/s</td></tr>
<tr><td>修正声速 v₀</td><td class="result">{self.input_speed_corrected.text()} m/s</td></tr>
<tr><td>理论声速</td><td>{self.input_theory_speed.text()} m/s</td></tr>
<tr><td>相对误差</td><td class="result">{self.input_error.text()}</td></tr>
</table>

<h2>六、实验结论</h2>
<pre>{self.conclusion_edit.toPlainText()}</pre>

<h2>七、评分明细</h2>
<div class="score-summary">
  总分：<span class="{grade_class}">{s['total']:.1f} / 100</span> &emsp; 等级：<span class="{grade_class}">{s['grade']}</span>
</div>
<table>
<tr><th>评分项</th><th>得分</th><th>满分</th><th>评分条</th></tr>
{score_rows}
</table>

{equip_compare_html}

{comment_html}

<div class="footer">报告生成时间: {datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}</div>
</div>
</body>
</html>"""

    def _cell_text(self, row: int, col: int) -> str:
        """安全获取数据表格单元格文本"""
        item = self.data_table.item(row, col)
        return item.text() if item else ""

    def _eq_cell(self, row: int, col: int) -> str:
        """安全获取器材表格单元格文本"""
        item = self.equipment_table.item(row, col)
        return item.text() if item else ""

    def get_report_data(self) -> dict:
        """获取所有报告数据（供外部调用）"""
        return {
            "student": {
                "name": self.input_name.text(),
                "student_id": self.input_student_id.text(),
                "class": self.input_class.text(),
                "group": self.input_group.text(),
                "teacher": self.input_teacher.text(),
                "partner": self.input_partner.text(),
                "date": self.date_edit.date().toString('yyyy-MM-dd'),
                "temp": self.input_temp.text(),
                "humidity": self.input_humidity.text(),
                "pressure": self.input_pressure.text(),
            },
            "principle": self.principle_edit.toPlainText(),
            "formulas": {
                "speed": self.input_formula_speed.text(),
                "wavelength": self.input_formula_wavelength.text(),
                "correction": self.input_formula_correction.text(),
            },
            "results": {
                "wavelength": self.input_wavelength.text(),
                "speed": self.input_speed.text(),
                "speed_corrected": self.input_speed_corrected.text(),
                "theory_speed": self.input_theory_speed.text(),
                "error": self.input_error.text(),
            },
            "conclusion": self.conclusion_edit.toPlainText(),
            "self_eval": {
                "op_correct": self.check_op_correct.isChecked(),
                "data_valid": self.check_data_valid.isChecked(),
                "complete": self.check_complete.isChecked(),
                "score": self.input_score.text(),
            },
            "scoring": self._get_score_summary(),
        }