"""
实验报告模块 UI
提供学生信息、实验原理、器材认识、实验数据、实验结果、实验结论的填写与导出功能
"""
from core.theme import palette_text

from itertools import zip_longest
from pathlib import Path

from PyQt5.QtWidgets import QSpinBox, QTextBrowser, QDialogButtonBox, QStyledItemDelegate
from core.ui_utils import FormDialog, NotesEdit, app_icon
from .rubric import DEFAULT, NAMES, calculate, evaluate
from .document import render, overview, grading, report, embed_report_font
from PyQt5.QtWidgets import (
    QApplication, QVBoxLayout, QHBoxLayout, QTabWidget, QWidget,
    QGroupBox, QLabel, QLineEdit, QTextEdit, QPushButton,
    QTableWidget, QTableWidgetItem, QHeaderView, QFileDialog,
    QMessageBox, QFormLayout, QGridLayout, QFrame, QScrollArea,
    QComboBox, QDateEdit, QCheckBox, QTabBar, QToolButton,
    QStyle, QStyleOptionTab, QStylePainter,
)
from PyQt5.QtCore import Qt, QDate


def _apply_adaptive_size(dlg, **kwargs):
    """按屏幕自适应设置弹窗大小。

    延迟导入 core.ui_utils：core/__init__ 在导入期会加载 core.main_window，
    而后者又导入本模块，故不能在模块顶层导入 core，否则形成环状导入。
    """
    from core.ui_utils import apply_adaptive_size
    return apply_adaptive_size(dlg, **kwargs)

# ── 报告主题 ──
REPORT_STYLE = palette_text("""
QDialog, QScrollArea, QWidget#reportPage { background:@paper@; }
QDialog, QLabel, QCheckBox, QLineEdit, QComboBox, QDateEdit, QSpinBox, QTextEdit, QTableWidget, QPushButton {
    color:@carbon@; font:bold 14px Source Han Sans CN; selection-background-color:@selection@; selection-color:@carbon@;
}
QFrame#reportHead { background:@carbon@; border-radius:8px; }
QFrame#reportHead QLabel { color:@surface@; background:transparent; }
QLabel#reportTitle { font-size:19px; font-weight:bold; }
QLabel#reportHint { color:@muted@; }
QTabWidget::pane { background:@surface@; border:1px solid @border@; border-radius:8px; }
QTabBar { font:bold 15px Source Han Sans CN; }
QTabBar::tab {
    padding:10px 24px; margin-right:6px; color:@secondary@;
    min-height:22px; border-bottom:3px solid transparent;
}
QTabBar::scroller { width:64px; }
QTabBar QToolButton { background:@paper@; border:1px solid @border@; border-radius:5px; }
QTabBar::tab:hover { color:@carbon@; background:@paper@; }
QTabBar::tab:selected { color:@carbon@; border-bottom:3px solid @signal@; }
QGroupBox {
    background:@surface@; border:1px solid @border@; border-radius:8px;
    padding:20px 6px 4px; font:bold 15px Source Han Sans CN; color:@carbon@;
}
QGroupBox::title { subcontrol-origin:padding; subcontrol-position:top left; left:18px; top:9px; padding:0; color:@carbon@; background:@surface@; font-size:15px; }
QLineEdit, QComboBox, QDateEdit, QSpinBox, QTextEdit {
    background:@field@; border:1px solid @border@; border-radius:6px; padding:5px 8px;
}
QLineEdit, QComboBox, QDateEdit, QSpinBox { min-height:22px; }
QLineEdit:focus, QComboBox:focus, QDateEdit:focus, QSpinBox:focus, QTextEdit:focus { border-color:@carbon@; }
QLineEdit:read-only { background:@paper@; color:@carbon@; }
QComboBox::drop-down { background:@paper@; border-left:1px solid @border@; }
QComboBox QAbstractItemView { background:@surface@; color:@carbon@; selection-background-color:@selection@; selection-color:@carbon@; }
QTextEdit { padding:10px; }
QTextBrowser { background:@surface@; border:0; padding:10px 16px; }
QTableWidget {
    background:@field@; alternate-background-color:@light_gray@; border:1px solid @border@;
    border-radius:5px; gridline-color:@border_soft@;
}
QTableWidget::item { padding:2px 6px; }
QHeaderView::section {
    background:@hover@; color:@carbon@; font:bold 14px Source Han Sans CN;
    border:none; border-bottom:1px solid @border@; padding:7px;
}
QPushButton {
    background:@surface@; border:1px solid @border@; border-radius:6px; padding:4px 14px;
    min-height:30px; min-width:58px;
}
QPushButton:hover, QPushButton:focus { background:@hover@; border-color:@carbon@; color:@secondary@; }
QPushButton#primary { background:@carbon@; border-color:@carbon@; color:white; font-weight:bold; min-width:76px; }
QPushButton#primary:hover, QPushButton#primary:focus { background:@carbon@; border-color:@carbon@; }
QPushButton:disabled, QPushButton#primary:disabled { background:@disabled@; color:@muted@; border-color:@border@; }
QScrollBar:vertical { background:@paper@; width:10px; margin:0; }
QScrollBar::handle:vertical { background:@border_dark@; min-height:26px; border-radius:5px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height:0; }
QCheckBox::indicator { width:16px; height:16px; }
""")


class ReportTabBar(QTabBar):
    """保留 Qt 的滚动和键盘导航，避免边缘只露出半个标签。"""

    def paintEvent(self, event):
        area = self.rect()
        for button in self.findChildren(QToolButton):
            if button.isVisible():
                area.setRight(min(area.right(), button.x() - 1))
        painter = QStylePainter(self)
        for index in range(self.count()):
            if area.contains(self.tabRect(index)):
                option = QStyleOptionTab()
                self.initStyleOption(option, index)
                painter.drawControl(QStyle.CE_TabBarTab, option)


class NotesDelegate(QStyledItemDelegate):
    """备注和器材用途保留换行，Tab 或离开单元格结束编辑。"""

    def createEditor(self, parent, option, index):
        editor = NotesEdit(parent)
        editor.setAcceptRichText(False)
        editor.setTabChangesFocus(True)
        self.parent().setRowHeight(index.row(), max(76, self.parent().rowHeight(index.row())))
        return editor

    def setEditorData(self, editor, index):
        editor.setPlainText(index.data() or "")

    def setModelData(self, editor, model, index):
        model.setData(index, editor.toPlainText())
        self.parent().resizeRowToContents(index.row())


class ExperimentReportDialog(FormDialog):
    """实验报告对话框"""

    def __init__(self, parent=None, distance_data=None, voice_data=None,
                 fit_result=None, freq_khz=1.5, speed=128, correction=0.008,
                 init_read_error_count=0, did_refresh=False, temp_freq_records=None,
                 min_point_readings=None, min_points_list=None,
                 init_reading=121.70, temperature=30.0,
                 standards_manager=None, standard_point=None,
                 experiment_conclusion="", min_reading_columns=None,
                 data_source="来源未知", setting_temperature=None,
                 setting_frequency=None, recorded_condition="未记录"):
        super().__init__(parent)
        self.setWindowTitle("实验报告")
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowContextHelpButtonHint)
        # — 自适应屏幕尺寸（避免在小屏/缩放下超出屏幕）—
        avail = QApplication.primaryScreen().availableGeometry()
        _apply_adaptive_size(self, min_w=760, min_h=560, max_w=1360, max_h=900,
                            min_size_w=680, min_size_h=500)
        self.setStyleSheet(REPORT_STYLE)

        # 实验数据
        self.distance_data = list(distance_data) if distance_data is not None else []
        self.voice_data = list(voice_data) if voice_data is not None else []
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
        self.data_source = data_source or "来源未知"
        self.setting_temperature = temperature if setting_temperature is None else setting_temperature
        self.setting_frequency = freq_khz if setting_frequency is None else setting_frequency
        self.recorded_condition = recorded_condition or "未记录"

        # 标准数据库（插值后的标准值）
        self.standards_manager = standards_manager
        self.standard_point = standard_point  # StandardPoint 或 None

        # 实验结论（与主窗口同步）
        self._experiment_conclusion = experiment_conclusion

        self.weights = DEFAULT
        self.group = None
        self.archive = []
        self.mentor = {}
        self.groups = []
        self.selection = ""
        if hasattr(parent, "_min_row_meta"):
            records = []
            for i in range(1, 7):
                meta = parent._min_row_meta.get(i, {})
                records.append(dict(temp=meta.get("temp"), freq_khz=meta.get("freq_khz"),
                                    source=parent._row_source_label(i) if meta else "未记录",
                                    pts=parent._readings(parent.min_table, i),
                                    max_pts=parent._readings(parent.max_table, i)))
            if (self.distance_data and self.distance_data == parent.distance_data and
                    self.voice_data == parent.voice_data and parent._waveform_row):
                from core.ai_context import build_context
                context = build_context(parent)
                self.mentor = dict(row=context["waveform_row"], trace=context["trace"],
                                   conflict=context["conflict"], analysis=context["analysis"])
            if hasattr(parent, "_trials"):
                from core.trials import check_row, individual
                for row in parent._trials():
                    if not check_row(row):
                        records[row["row"]-1]["v_exp"] = individual(row)["v_exp"]
            self.archive.append(("工作台六次读数", records))
            if parent._data_groups:
                self.archive.append(("已保存数据组", [dict(g, source=self._group_label(g))
                                                    for g in parent._data_groups]))
            self.groups = parent._data_groups or parent._groups_from_min_table()
            self.group_type = "已保存组" if parent._data_groups else "读数表有效组"
        self._drafts = {}
        self._active = 0
        self._wave = (self.data_source, self.temperature, self.freq_khz, self.recorded_condition)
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

        # 频率、速度和修正系数仍按原实验参数预填，供计算使用。
        # 温度、湿度、大气压没有采集记录时保持空白，不把默认值写成测量条件。
        self.input_temp.clear()
        self.input_humidity.clear()
        self.input_pressure.clear()
        self.freq_input.setText(f"{self.freq_khz:g}")
        if self.groups and not self.distance_data:
            self._import_from_experiment()
        else:
            self._refresh()

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.setSpacing(10)
        banner = QFrame()
        banner.setObjectName("reportHead")
        head = QHBoxLayout(banner)
        head.setContentsMargins(14, 9, 14, 9)
        head.setSpacing(10)
        icon = QLabel()
        icon.setPixmap(app_icon().pixmap(30, 30))
        head.addWidget(icon)
        title = QLabel("实验报告")
        title.setObjectName("reportTitle")
        head.addWidget(title)
        head.addStretch()
        self.selector = QComboBox()
        if self.distance_data:
            self.selector.addItem("当前波形")
        for i, g in enumerate(self.groups, 1):
            self.selector.addItem(f"第 {i} 组 · {g['temp']:g} ℃ / {g['freq_khz']:g} kHz")
        if self.groups:
            head.addWidget(self.selector)
        self.selector.currentIndexChanged.connect(self._switch)
        layout.addWidget(banner)
        self.tabs = QTabWidget()
        self.tabs.setTabBar(ReportTabBar())
        self.tabs.setElideMode(Qt.ElideNone)
        self.tabs.setUsesScrollButtons(True)
        self.tabs.tabBar().setExpanding(False)
        self.summary = QTextBrowser()
        self.score_view = QTextBrowser()
        self.tabs.addTab(self.summary, "结果与证据")
        self.tabs.addTab(self._create_data_tab(), "原始数据")
        for name, build in (("基本信息", self._create_student_tab), ("原理", self._create_principle_tab),
                            ("器材", self._create_equipment_tab), ("反思与结论", self._create_conclusion_tab)):
            self.tabs.addTab(self._scroll_page(build()), name)
        self.tabs.addTab(self.score_view, "评分依据")
        layout.addWidget(self.tabs)
        foot = QHBoxLayout()
        self.hint = QLabel()
        self.hint.setObjectName("reportHint")
        self.hint.setWordWrap(True)
        foot.addWidget(self.hint, 1)
        self.adjust = QPushButton("调整权重")
        self.adjust.clicked.connect(self._adjust_weights)
        foot.addWidget(self.adjust)
        for name, action in (("AI 解读", self._open_ai_review), ("预览", self._preview_report), ("导出报告", self._export_report)):
            btn = QPushButton(name)
            btn.setAutoDefault(False)
            btn.clicked.connect(action)
            foot.addWidget(btn)
        btn.setObjectName("primary")
        layout.addLayout(foot)
        self.tabs.currentChanged.connect(self._refresh)
        for combo in (self.selector, self.principle_presets):
            arrow = QLabel("▾")
            arrow.setAttribute(Qt.WA_TransparentForMouseEvents)
            arrow.setStyleSheet(palette_text("color:@carbon@;background:transparent"))
            drop = QHBoxLayout(combo)
            drop.setContentsMargins(0, 0, 6, 0)
            drop.addWidget(arrow, 0, Qt.AlignRight | Qt.AlignVCenter)

    def _scroll_page(self, inner: QWidget) -> QScrollArea:
        """把标签页内容包进滚动区，避免小屏/缩放下内容被裁切"""
        sa = QScrollArea()
        sa.setWidgetResizable(True)
        sa.setFrameShape(QFrame.NoFrame)
        sa.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        sa.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        inner.setObjectName("reportPage")
        sa.setWidget(inner)
        return sa

    def _create_student_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(10)

        # 基本信息：两列紧凑网格，避免全宽输入和巨大空白
        info_group = QGroupBox("基本信息")
        grid = QGridLayout(info_group)
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(8)
        grid.setContentsMargins(12, 16, 12, 12)

        self.input_name = self._make_input(placeholder="请输入姓名")
        self.input_student_id = self._make_input(placeholder="请输入学号")
        self.input_class = self._make_input(placeholder="请输入班级")
        self.input_group = self._make_input(placeholder="请输入组号")
        self.input_teacher = self._make_input(placeholder="请输入指导教师")
        self.input_partner = self._make_input(placeholder="请输入同组人")
        self.date_edit = QDateEdit()
        self.date_edit.setCalendarPopup(True)
        self.date_edit.setDate(QDate.currentDate())
        self.date_edit.setDisplayFormat("yyyy-MM-dd")

        grid.addWidget(QLabel("姓名"), 0, 0)
        grid.addWidget(self.input_name, 0, 1)
        grid.addWidget(QLabel("学号"), 0, 2)
        grid.addWidget(self.input_student_id, 0, 3)
        grid.addWidget(QLabel("班级"), 1, 0)
        grid.addWidget(self.input_class, 1, 1)
        grid.addWidget(QLabel("组号"), 1, 2)
        grid.addWidget(self.input_group, 1, 3)
        grid.addWidget(QLabel("指导教师"), 2, 0)
        grid.addWidget(self.input_teacher, 2, 1)
        grid.addWidget(QLabel("同组人"), 2, 2)
        grid.addWidget(self.input_partner, 2, 3)
        grid.addWidget(QLabel("填报日期"), 3, 0)
        grid.addWidget(self.date_edit, 3, 1)
        grid.setColumnStretch(1, 1)
        grid.setColumnStretch(3, 1)
        layout.addWidget(info_group)

        # 实验条件：字段保留，无记录时为空，不预填默认采集值
        cond_group = QGroupBox("实验条件（人工填写；未记录时留空）")
        cond_grid = QGridLayout(cond_group)
        cond_grid.setHorizontalSpacing(8)
        cond_grid.setVerticalSpacing(8)
        cond_grid.setContentsMargins(12, 16, 12, 12)

        self.input_temp = self._make_input(placeholder="未记录")
        self.input_temp.setMaximumWidth(140)
        self.input_humidity = self._make_input(placeholder="未记录")
        self.input_humidity.setMaximumWidth(140)
        self.input_pressure = self._make_input(placeholder="未记录")
        self.input_pressure.setMaximumWidth(140)

        cond_grid.addWidget(QLabel("温度"), 0, 0)
        cond_grid.addWidget(self.input_temp, 0, 1)
        cond_grid.addWidget(QLabel("℃"), 0, 2)
        cond_grid.addWidget(QLabel("湿度"), 0, 3)
        cond_grid.addWidget(self.input_humidity, 0, 4)
        cond_grid.addWidget(QLabel("%"), 0, 5)
        cond_grid.addWidget(QLabel("大气压"), 1, 0)
        cond_grid.addWidget(self.input_pressure, 1, 1)
        cond_grid.addWidget(QLabel("kPa"), 1, 2)
        cond_note = QLabel("当前设定见结果与证据。这里只填写实际记录或人工确认的条件。")
        cond_note.setWordWrap(True)
        cond_grid.addWidget(cond_note, 2, 0, 1, 6)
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
        self.principle_edit = NotesEdit()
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
        r3.addWidget(QLabel("补充说明"))
        self.input_formula_correction = self._make_input("可选，注明假设和单位，不参与计算")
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
        self.equipment_table.setItemDelegateForColumn(3, NotesDelegate(self.equipment_table))
        self.equipment_table.setHorizontalHeaderLabels(["序号", "器材名称", "型号/规格", "用途说明"])
        self.equipment_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Fixed)
        self.equipment_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.equipment_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.equipment_table.horizontalHeader().setSectionResizeMode(3, QHeaderView.Stretch)
        self.equipment_table.setColumnWidth(0, 50)
        self.equipment_table.verticalHeader().setVisible(False)
        self.equipment_table.setAlternatingRowColors(True)
        self.equipment_table.setMinimumHeight(290)

        # 8行空白行，留给学生填写
        self.equipment_table.setRowCount(8)
        for i in range(8):
            self.equipment_table.setItem(i, 0, QTableWidgetItem(str(i + 1)))

        equip_layout.addWidget(self.equipment_table)
        layout.addWidget(equip_group, 1)

        self.equip_answer_group = QGroupBox("器材参考示例 · 请以实际设备为准")
        answer_out = QVBoxLayout(self.equip_answer_group)
        answer_out.setContentsMargins(8, 12, 8, 8)

        self.equip_answer_table = QTableWidget()
        self.equip_answer_table.setAlternatingRowColors(True)
        self.equip_answer_table.setColumnCount(4)
        self.equip_answer_table.setHorizontalHeaderLabels(["序号", "器材名称", "型号/规格", "用途说明"])
        self.equip_answer_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Fixed)
        self.equip_answer_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.equip_answer_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.equip_answer_table.horizontalHeader().setSectionResizeMode(3, QHeaderView.Stretch)
        self.equip_answer_table.setColumnWidth(0, 50)
        self.equip_answer_table.verticalHeader().setVisible(False)
        self.equip_answer_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.equip_answer_table.verticalHeader().setMinimumSectionSize(28)
        self.equip_answer_table.verticalHeader().setDefaultSectionSize(34)
        self.equip_answer_table.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.equip_answer_table.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)

        correct_equipment = [
            ("1", "信号发生器", "DG800系列正弦波", "产生并驱动声波信号"),
            ("2", "全频扬声器", "8Ω 全频", "作为声源发出声波"),
            ("3", "变温驻波管", "带温控金属管", "形成驻波并调节管内温度"),
            ("4", "声探管", "细探管", "探测管内声压分布"),
            ("5", "导轨", "1000mm", "承载传声器匹配块并移动"),
            ("6", "温控系统", "数字温控 ±0.1℃", "控制实验环境温度"),
            ("7", "温度计", "数字温度计 ±0.1℃", "测量环境温度"),
            ("8", "游标卡尺", "0-150mm / 0.02mm", "测量距离"),
        ]
        self.equip_answer_table.setRowCount(len(correct_equipment))
        for i, (seq, name, spec, usage) in enumerate(correct_equipment):
            self.equip_answer_table.setItem(i, 0, QTableWidgetItem(seq))
            self.equip_answer_table.setItem(i, 1, QTableWidgetItem(name))
            self.equip_answer_table.setItem(i, 2, QTableWidgetItem(spec))
            self.equip_answer_table.setItem(i, 3, QTableWidgetItem(usage))

        # 表格高度按内容自适应：容纳表头 + 全部行，最后一行不再被遮挡、无需内部滚动
        self.equip_answer_table.horizontalHeader().setFixedHeight(38)
        self.equip_answer_table.setFixedHeight(38 + self.equip_answer_table.verticalHeader().length() + 2)
        answer_out.addWidget(self.equip_answer_table)
        layout.addWidget(self.equip_answer_group)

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
        self.data_table.setItemDelegateForColumn(3, NotesDelegate(self.data_table))
        self.data_table.setHorizontalHeaderLabels(["序号", "距离(cm)", "声压(dB)", "备注"])
        self.data_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.data_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Fixed)
        self.data_table.setColumnWidth(0, 68)
        self.data_table.setAlternatingRowColors(True)
        self.data_table.verticalHeader().setVisible(False)
        self.data_table.verticalHeader().setMinimumSectionSize(28)
        self.data_table.verticalHeader().setDefaultSectionSize(36)
        self.data_table.horizontalHeader().setFixedHeight(38)
        self.data_table.setMinimumHeight(140)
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

        self.data_hint = QLabel()
        self.data_hint.setWordWrap(True)
        data_btn_layout.addWidget(self.data_hint, 1, Qt.AlignRight)
        data_layout.addLayout(data_btn_layout)

        layout.addWidget(data_group)

        self.edit_buttons = (add_data_btn, del_data_btn, clear_data_btn)
        row = QHBoxLayout()
        row.addWidget(QLabel("计算频率 / kHz"))
        self.freq_input = self._make_input("正频率")
        self.freq_input.setMaximumWidth(100)
        row.addWidget(self.freq_input)
        row.addStretch()
        layout.addLayout(row)
        self.input_wavelength = QLineEdit()
        self.input_speed = QLineEdit()
        self.input_speed.setReadOnly(True)
        self.input_wavelength.setReadOnly(True)
        for label, field in (("波长 / cm", self.input_wavelength), ("声速 / (m/s)", self.input_speed)):
            row.addWidget(QLabel(label))
            field.setMaximumWidth(100)
            row.addWidget(field)
        self._fill_experiment_data()
        return tab

    def _create_conclusion_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(10)

        review = QGroupBox("用本组读数复算 · 填至小数点后两位")
        form = QGridLayout(review)
        self.calc_hint = QLabel()
        self.calc_hint.setWordWrap(True)
        form.addWidget(self.calc_hint, 0, 0, 1, 4)
        self.wave_check = self._make_input("2 × (末谷 − 首谷) / 3")
        self.speed_check = self._make_input("未舍入波长 × 频率")
        for i, (name, field) in enumerate((("波长 / mm", self.wave_check), ("声速 / (m/s)", self.speed_check))):
            form.addWidget(QLabel(name), 1, i*2)
            form.addWidget(field, 1, i*2+1)
        layout.addWidget(review)

        conclusion_group = QGroupBox("实验结论与分析")
        c_layout = QVBoxLayout(conclusion_group)
        c_layout.setContentsMargins(12, 16, 12, 12)
        c_layout.setSpacing(8)

        self.conclusion_edit = NotesEdit()
        self.conclusion_edit.setMinimumHeight(190)
        self.conclusion_edit.setPlaceholderText(
            "请按自己的读数说明\n"
            "1. 写下本组条件和结果，标明数据来源\n"
            "2. 哪一段读数最值得核对？可能使结果偏大还是偏小？\n"
            "3. 本次不确定度没有覆盖哪些影响？\n"
            "4. 下次只改变什么，如何验证？"
        )
        c_layout.addWidget(self.conclusion_edit)

        layout.addWidget(conclusion_group, 1)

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

        e_layout.addWidget(QLabel("自评等级"))
        self.input_score = self._make_input("")
        self.input_score.setFixedWidth(80)
        self.input_score.setPlaceholderText("A/B/C")
        e_layout.addWidget(self.input_score)

        layout.addWidget(self_eval_group)
        return tab

    def _source_display(self) -> str:
        source = (self.data_source or "来源未知").strip() or "来源未知"
        if source == "实测":
            return "实测"
        if "非实测" in source or source == "来源未知":
            return source if source != "来源未知" else "来源未知"
        if source in ("导入回放", "离线模拟", "合成示例"):
            return f"{source} · 非实测"
        return source

    def _setting_text(self) -> str:
        temp = "未记录" if self.setting_temperature is None else f"{float(self.setting_temperature):g} ℃"
        freq = "未记录" if self.setting_frequency is None else f"{float(self.setting_frequency):g} kHz"
        return f"{temp} · {freq}"

    def _make_input(self, placeholder: str = "", text: str = "") -> QLineEdit:
        """创建统一样式的输入框"""
        inp = QLineEdit(text)
        if placeholder:
            inp.setPlaceholderText(placeholder)
        inp.setMinimumHeight(28)
        return inp

    def _on_principle_preset(self, index: int):
        """选择原理模板"""
        templates = {
            0: "",
            1: (
                "一、实验目的\n"
                "1. 了解声波的产生、发射和接收方法\n"
                "2. 掌握用驻波共振法测量声速的原理\n"
                "3. 学会用四谷法处理实验数据\n\n"
                "二、实验原理\n"
                "声波在空气中的传播速度 v 与频率 f 和波长 λ 的关系为：v = f × λ\n\n"
                "本实验采用驻波共振法测量声速。发射器发出频率为 f 的声波，"
                "接收器在导轨上移动，当发射面与接收面之间的距离等于半波长的整数倍时，"
                "在接收面处形成驻波波腹，接收到的声压达到最大值。\n\n"
                "相邻两次声压最大值对应的接收器位置之差即为半波长 λ/2。"
                "通过测量多个半波长的距离，可计算出平均波长，进而求得声速。"
            ),
            2: (
                "一、实验目的\n"
                "1. 了解声波的产生和接收方法\n"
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
                "时差法通过测量声波脉冲从发射到接收的传播时间 t，"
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
        if self.group:
            points = [(mm, f"{kind}点{i}") for kind, values in
                      (("极小值", self.group["pts"]), ("极大值", self.group.get("max_pts", [])))
                      for i, mm in enumerate(values, 1) if mm is not None]
            rows = [(f"{mm/10:.12g}", "—", note) for mm, note in sorted(points)]
        else:
            rows = [(str(x), str(y), "") for x, y in zip_longest(self.distance_data, self.voice_data, fillvalue="")]
        self.data_table.setRowCount(len(rows))
        for i, row in enumerate(rows):
            for c, val in enumerate((str(i+1), *row)):
                item = QTableWidgetItem(val)
                if c < 3:
                    item.setTextAlignment(Qt.AlignCenter)
                self.data_table.setItem(i, c, item)
        locked = bool(rows)
        self.data_table.setHorizontalHeaderItem(1, QTableWidgetItem("位置 (cm)" if self.group else "相对距离 (cm)"))
        self.data_table.setEditTriggers(QTableWidget.NoEditTriggers if locked else QTableWidget.AllEditTriggers)
        for b in self.edit_buttons:
            b.setVisible(not locked)
        self.freq_input.setReadOnly(locked)
        self.data_hint.setText("数据组仅有极值位置" if self.group else
                               "原始波形只读" if locked else "手录仅作练习，切换标签后计算")

    def _import_from_experiment(self):
        if self.groups:
            self.selector.blockSignals(True)
            self.selector.setCurrentIndex(self.selector.count()-1)
            self.selector.blockSignals(False)
            self._switch(self.selector.currentIndex())

    def _group_label(self, group):
        return self.parent()._group_source_text(group)

    def _switch(self, index):
        if index != self._active:
            fields = [self.wave_check, self.speed_check, self.input_temp, self.input_humidity, self.input_pressure]
            self._drafts[self._active] = [field.text() for field in fields]
            for field, value in zip(fields, self._drafts.get(index, [""] * len(fields))):
                field.setText(value)
            self._active = index
        idx = index - bool(self.distance_data)
        self.group = self.groups[idx] if idx >= 0 else None
        if self.group:
            self.selection = f"{self.group_type} {idx+1}"
            self.temperature = self.group["temp"]
            self.freq_khz = self.group["freq_khz"]
            self.data_source = self._group_label(self.group)
            self.recorded_condition = f"{self.temperature:g} ℃ · {self.freq_khz:g} kHz"
        else:
            self.selection = ""
            self.data_source, self.temperature, self.freq_khz, self.recorded_condition = self._wave
        self.freq_input.setText(f"{self.freq_khz:g}")
        self._fill_experiment_data()
        self._refresh()

    def _auto_calc_wavelength(self):
        rows = [[self._cell_text(i, j).strip() for j in (1, 2, 3)] for i in range(self.data_table.rowCount())]
        d = calculate(rows, self.group, self.init_reading, self.freq_input.text())
        self.input_wavelength.setText(f"{d['wave']/10:.3f}" if d["wave"] else "")
        self.input_speed.setText(f"{d['speed']:.2f}" if d["speed"] else "")
        return rows, d

    def _refresh(self):
        r = self.get_report_data()
        s = r["scoring"]
        d = r["calc"]
        if d["speed"]:
            self.calc_hint.setText(f'首谷 {d["lows"][0]:g} mm　·　末谷 {d["lows"][3]:g} mm　·　频率 {d["f"]:g} kHz　｜　结果可在评分依据中核对')
        else:
            self.calc_hint.setText("请先核对四个递增的谷和正频率。缺项时可留空。")
        scoring = self.tabs.currentWidget() is self.score_view
        self.adjust.setVisible(scoring)
        if scoring:
            self.score_view.setHtml(render(grading(s)))
        elif self.tabs.currentWidget() is self.summary:
            self.summary.setHtml(render(overview(r, compact=True)))
        if scoring:
            hint = "权重仅对本份报告生效，导出时保留。"
        elif not r["calc"]["speed"]:
            hint = "先核对原始数据和频率，再查看结果。"
        elif not all(r["student"][k].strip() for k in ("name","student_id","class")):
            hint = "下一步　补全基本信息，再填写反思与结论。"
        elif not r["conclusion"].strip():
            hint = "下一步　引用一段读数，写下误差和改进。"
        else:
            hint = "提交前　检查评分依据，预览完整报告。"
        self.hint.setText(hint)

    def _get_score_summary(self):
        return self.get_report_data()["scoring"]

    def _adjust_weights(self):
        dlg = FormDialog(self)
        dlg.setWindowTitle("本份报告的评分权重")
        form = QFormLayout(dlg)
        form.setContentsMargins(22, 18, 22, 18)
        form.setSpacing(12)
        title = QLabel("本份报告的评分权重")
        title.setStyleSheet(palette_text("font-size:17px;font-weight:bold;color:@carbon@"))
        form.addRow(title)
        fields = []
        for label, value in zip(NAMES, self.weights):
            box = QSpinBox()
            box.setSuffix(" 分")
            box.setRange(1, 96)
            box.setValue(value)
            form.addRow(label, box)
            fields.append(box)
        status = QLabel()
        form.addRow(status)
        controls = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.RestoreDefaults)
        ok = controls.button(QDialogButtonBox.Ok)
        ok.setText("应用")
        ok.setObjectName("primary")
        reset = controls.button(QDialogButtonBox.RestoreDefaults)
        reset.setText("恢复默认")
        form.addRow(controls)

        def validate():
            total = sum(b.value() for b in fields)
            status.setText(f"合计 {total} / 100　·　误差解释与改进始终由教师评阅")
            ok.setEnabled(total == 100)

        def restore():
            for box, value in zip(fields, DEFAULT):
                box.setValue(value)
        reset.clicked.connect(restore)
        for box in fields:
            box.valueChanged.connect(validate)
        controls.accepted.connect(dlg.accept)
        validate()
        if dlg.exec_():
            self.weights = tuple(b.value() for b in fields)
            self._refresh()

    def _open_ai_review(self):
        from core.ai_assistant import DeepSeekClient, DeepSeekConfig, DeepSeekWorker
        r = self.get_report_data()
        dlg = FormDialog(self)
        dlg.setWindowTitle("报告解读")
        dlg.resize(min(self.width(), 800), min(self.height(), 650))
        layout = QVBoxLayout(dlg)
        layout.addWidget(QLabel("本地规则检查　·　下方仅展示可核对的证据与改进建议"))
        view = QTextBrowser()
        view.setHtml(render(grading(r["scoring"])))
        layout.addWidget(view)
        result = QTextEdit()
        result.setReadOnly(True)
        tips = [text for tag, text in overview(r) if tag == "p"]
        conflict = r.get("mentor", {}).get("conflict")
        result.setPlainText("本地提示　" + (conflict or tips[-1]) +
                            "\n\n可选 AI 解释　只发送通用方法问题，不发送实验记录、分数或个人信息。建议不写入报告或计分。")
        result.setMaximumHeight(136)
        layout.addWidget(result)
        run = QPushButton("请 DeepSeek 解释复核方法")
        layout.addWidget(run, 0, Qt.AlignRight)
        if not r["calc"]["has_data"]:
            run.setText("请先提供有效数据")
            run.setEnabled(False)

        def explain():
            config = DeepSeekConfig.load()
            if not config.api_key:
                result.append("请先在工作台的 AI 助手中配置密钥。离线仍可查看上方规则。")
                return
            messages = [
                dict(role="system", content="为初学者解释声速实验的复核方法。你没有收到实验记录，不得假定具体结果、补造数字、打分、代写或控制设备。"),
                dict(role="user", content="请解释如何从原始采样核对四个波谷与相邻间距，区分回放和实测、仪器分量和独立复测的不确定度。给出一个可复核的误差排查步骤，说明为什么误差解释须人工待评。")]
            worker = DeepSeekWorker(DeepSeekClient(config), messages, dlg)
            worker.done.connect(lambda answer, usage: result.setPlainText("AI 建议 · 需核对，不参与计分\n" + answer))
            worker.failed.connect(lambda error: result.setPlainText("AI 请求未完成，可继续使用本地规则。"))
            dlg.finished.connect(worker.cancel)
            run.setEnabled(False)
            run.setText("AI 建议仅供参考")
            result.setPlainText("正在解释通用复核方法…")
            worker.start()
        run.clicked.connect(explain)
        dlg.exec_()
        dlg.deleteLater()

    def _preview_report(self):
        dlg = FormDialog(self)
        dlg.setWindowTitle("报告预览 · 与 HTML 导出同源")
        dlg.resize(min(self.width(), 980), self.height())
        layout = QVBoxLayout(dlg)
        preview = QTextBrowser()
        preview.setHtml(self._generate_html())
        layout.addWidget(preview)
        export = QPushButton("导出报告")
        export.clicked.connect(self._export_report)
        export.setObjectName("primary")
        foot = QHBoxLayout()
        foot.addWidget(QLabel("HTML 报告可用浏览器打开，按 A4 纵向打印。"), 1)
        foot.addWidget(export)
        layout.addLayout(foot)
        dlg.exec_()
        dlg.deleteLater()

    def _export_report(self):
        filters = {"HTML 报告 (*.html)": ".html", "Markdown (*.md)": ".md", "纯文本 (*.txt)": ".txt"}
        path, selected = QFileDialog.getSaveFileName(self, "导出报告", "声速测量实验报告", ";;".join(filters))
        if not path:
            return
        target = Path(path)
        if target.suffix.lower() not in filters.values():
            target = Path(path + filters.get(selected, ".html"))
        try:
            content = self._generate_report_content(target)
            if target.suffix.lower() == ".html":
                content = embed_report_font(content)
            target.write_text(content, encoding="utf-8")
        except OSError as exc:
            QMessageBox.warning(self, "导出失败", str(exc))
            return
        self.hint.setText("已导出　" + target.name)

    def _generate_report_content(self, file_path):
        return render(report(self.get_report_data()), Path(file_path).suffix.lstrip(".").lower())

    def _generate_html(self):
        return self._generate_report_content("report.html")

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
        rows, calc = self._auto_calc_wavelength()
        source, recorded = self._source_display(), self.recorded_condition
        if not self.group and not (self.distance_data or self.voice_data):
            source = "手录 · 非实测" if rows else "无数据"
            recorded = "未记录"
        equipment = [[self._eq_cell(i,j) for j in (1,2,3)] for i in range(self.equipment_table.rowCount())]
        data = dict(calc=calc, source=source, recorded=recorded, setting=self._setting_text(),
                    rows=rows, archive=self.archive, group=self.group, origin=self.init_reading, selection=self.selection,
                    equipment=[row for row in equipment if any(row)])
        data.update({
            "student": {
                "name": self.input_name.text(),
                "wave_check": self.wave_check.text().strip(),
                "speed_check": self.speed_check.text().strip(),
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
            },
            "conclusion": self.conclusion_edit.toPlainText(),
            "self_eval": {
                "op_correct": self.check_op_correct.isChecked(),
                "data_valid": self.check_data_valid.isChecked(),
                "complete": self.check_complete.isChecked(),
                "score": self.input_score.text(),
            },
        })
        if self.mentor and not self.group:
            data["mentor"] = self.mentor
        data["scoring"] = evaluate(calc, source, recorded, data["student"], data["conclusion"], self.weights)
        return data
