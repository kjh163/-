"""
全局浅色 SaaS 风格主题
声速测量实验上位机 - 专业数据面板风格
"""

THEME = """
/* ═══ 全局 ═══ */
QMainWindow {
    background-color: #FFFFFF;
}

QWidget {
    background-color: transparent;
    color: #2D3748;
    font-family: "Microsoft YaHei", "Segoe UI", sans-serif;
    font-size: 13px;
}

/* 独立对话框必须自带浅底，否则透明背景会落成黑底，深色文字无法阅读 */
QDialog {
    background-color: #F5F7FB;
    color: #162033;
    font-family: "Microsoft YaHei UI", "Microsoft YaHei", "Segoe UI", sans-serif;
    font-size: 13px;
}
QDialog QLabel {
    color: #162033;
    font-size: 13px;
}

/* ═══ 卡片容器 ═══ */
QGroupBox {
    background-color: #FFFFFF;
    border: 1px solid #E5E7EB;
    border-radius: 8px;
    margin-top: 0;
    padding: 16px 12px 12px 12px;
    font-weight: 600;
    font-size: 14px;
    color: #2D3748;
}

QGroupBox::title {
    subcontrol-origin: padding;
    subcontrol-position: top left;
    left: 14px;
    top: 6px;
    padding: 2px 8px;
    color: #000000;
    background-color: #FFFFFF;
    font-size: 13px;
}

/* ═══ 按钮 ═══ */
QPushButton {
    background-color: #FFFFFF;
    border: 1px solid #E5E7EB;
    border-radius: 6px;
    padding: 3px 16px;
    color: #2D3748;
    font-size: 13px;
    min-height: 20px;
}

QPushButton:hover {
    background-color: #F7F4EE;
    border-color: #0F766E;
}

QPushButton:pressed {
    background-color: #E5E7EB;
}

QPushButton:disabled {
    background-color: #F9FAFC;
    border-color: #E5E7EB;
    color: #000000;
}

/* ═══ 下拉框 ═══ */
QComboBox {
    background-color: #FFFFFF;
    border: 1px solid #E5E7EB;
    border-radius: 6px;
    padding: 1px 10px;
    color: #2D3748;
    min-height: 20px;
    font-size: 13px;
}

QComboBox:hover {
    border-color: #0F766E;
}

QComboBox::drop-down {
    subcontrol-origin: padding;
    subcontrol-position: top right;
    width: 20px;
    border-left: 1px solid #E5E7EB;
    background-color: #F9FAFC;
    border-top-right-radius: 6px;
    border-bottom-right-radius: 6px;
}

QComboBox QAbstractItemView {
    background-color: #FFFFFF;
    border: 1px solid #E5E7EB;
    border-radius: 6px;
    selection-background-color: #E5F2F0;
    selection-color: #29241D;
    outline: none;
}

/* ═══ 输入框 ═══ */
QLineEdit, QSpinBox, QDoubleSpinBox {
    background-color: #F9FAFC;
    border: 1px solid #E5E7EB;
    border-radius: 6px;
    padding: 1px 8px;
    color: #2D3748;
    font-family: "Cascadia Code", "Consolas", monospace;
    font-size: 13px;
    min-height: 20px;
}

QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus {
    border-color: #0F766E;
    background-color: #FFFFFF;
}

/* ═══ 表格 ═══ */
QTableWidget {
    background-color: #FFFFFF;
    border: 1px solid #E5E7EB;
    border-radius: 6px;
    gridline-color: #E5E7EB;
    selection-background-color: #E5F2F0;
    selection-color: #29241D;
    font-family: "Cascadia Code", "Consolas", monospace;
    font-size: 13px;
    color: #2D3748;
}

QTableWidget::item {
    padding: 5px 6px;
}

QHeaderView::section {
    background-color: #F9FAFC;
    border: none;
    border-bottom: 1px solid #E5E7EB;
    border-right: 1px solid #E5E7EB;
    padding: 6px 8px;
    color: #000000;
    font-weight: 500;
    font-size: 13px;
}

/* ═══ 文本编辑 ═══ */
QTextEdit {
    background-color: #F9FAFC;
    border: 1px solid #E5E7EB;
    border-radius: 6px;
    padding: 8px;
    color: #2D3748;
    font-family: "Cascadia Code", "Consolas", monospace;
    font-size: 12px;
}

/* ═══ 分割条 ═══ */
QSplitter::handle {
    background-color: #E5E7EB;
}

QSplitter::handle:horizontal {
    width: 1px;
}

QSplitter::handle:vertical {
    height: 1px;
}

QSplitter::handle:hover {
    background-color: #0F766E;
}

/* ═══ 标签 ═══ */
QLabel {
    color: #000000;
    font-size: 12px;
}

/* ═══ 滚动条 ═══ */
QScrollBar:vertical {
    background-color: #F9FAFC;
    width: 8px;
    border-radius: 4px;
}

QScrollBar::handle:vertical {
    background-color: #CBD5E0;
    min-height: 20px;
    border-radius: 4px;
    margin: 2px;
}

QScrollBar::handle:vertical:hover {
    background-color: #A0AEC0;
}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0;
}

QScrollBar:horizontal {
    background-color: #F9FAFC;
    height: 8px;
    border-radius: 4px;
}

QScrollBar::handle:horizontal {
    background-color: #CBD5E0;
    min-width: 20px;
    border-radius: 4px;
    margin: 2px;
}

QScrollBar::handle:horizontal:hover {
    background-color: #A0AEC0;
}

QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {
    width: 0;
}

/* ═══ 复选框 ═══ */
QCheckBox {
    color: #2D3748;
    spacing: 6px;
}

QCheckBox::indicator {
    width: 16px;
    height: 16px;
    border: 1px solid #E5E7EB;
    border-radius: 3px;
    background-color: #FFFFFF;
}

QCheckBox::indicator:checked {
    background-color: #0F766E;
    border-color: #0F766E;
}

/* ═══ 提示框 ═══ */
QToolTip {
    background-color: #FFFFFF;
    border: 1px solid #E5E7EB;
    border-radius: 6px;
    color: #2D3748;
    padding: 4px 8px;
}

/* ═══ 消息框（QMessageBox）═══
   全局 QWidget 背景是 transparent，QMessageBox 若不单独设背景会渲染成黑底，
   深色文字看不清。这里显式给白底 + 深色文字。 */
QMessageBox {
    background-color: #FFFFFF;
}
QMessageBox QLabel {
    color: #2D3748;
    font-size: 13px;
}
QMessageBox QPushButton {
    min-width: 64px;
    padding: 3px 14px;
}
"""

# ── 公共样式辅助函数 ──

def btn_style(extra=""):
    return f"""
        QPushButton {{
            background-color: #FFFFFF;
            border: 1px solid #E5E7EB;
            border-radius: 6px;
            color: #2D3748;
            font-size: 12px;
            padding: 2px 8px;
            {extra}
        }}
        QPushButton:hover {{ background-color: #F7F4EE; border-color: #0F766E; }}
        QPushButton:disabled {{ background-color: #F9FAFC; color: #000000; }}
    """

def accent_btn_style(bg_color="#FFFFFF", border_color="#E5E7EB", text_color="#2D3748", hover_color="#F5F7FA"):
    return f"""
        QPushButton {{
            background-color: {bg_color};
            border: 1px solid {border_color};
            border-radius: 6px;
            color: {text_color};
            font-size: 12px;
            font-weight: bold;
            padding: 2px 8px;
        }}
        QPushButton:hover {{ background-color: {hover_color}; }}
        QPushButton:disabled {{ background-color: #F9FAFC; color: #000000; }}
    """

def primary_btn_style():
    return """
        QPushButton {
            background-color: #0F766E;
            border: none;
            border-radius: 6px;
            color: #FFFFFF;
            font-size: 13px;
            font-weight: bold;
            padding: 6px 16px;
        }
        QPushButton:hover { background-color: #0C655E; }
        QPushButton:pressed { background-color: #0B4F4A; }
        QPushButton:disabled { background-color: #E7E0D4; color: #756C5F; }
    """

def success_btn_style():
    return """
        QPushButton {
            background-color: #38A169;
            border: none;
            border-radius: 6px;
            color: #FFFFFF;
            font-size: 13px;
            font-weight: bold;
            padding: 6px 16px;
        }
        QPushButton:hover { background-color: #2F855A; }
        QPushButton:pressed { background-color: #276749; }
        QPushButton:disabled { background-color: #CBD5E0; color: #FFFFFF; }
    """

def danger_btn_style():
    return """
        QPushButton {
            background-color: #E53E3E;
            border: none;
            border-radius: 6px;
            color: #FFFFFF;
            font-size: 13px;
            font-weight: bold;
            padding: 6px 16px;
        }
        QPushButton:hover { background-color: #C53030; }
        QPushButton:pressed { background-color: #9B2C2C; }
        QPushButton:disabled { background-color: #CBD5E0; color: #FFFFFF; }
    """

card_qss = """
    QFrame {
        background-color: #FFFFFF;
        border: 1px solid #E5E7EB;
        border-radius: 8px;
    }
"""

lbl_qss = "color: #000000; font-size: 11px; font-weight: 500;"
val_qss = "color: #0F766E; font-size: 15px; font-weight: bold;"


# 仅应用于测量工作区，避免影响报告和助手等独立窗口。
DASHBOARD_STYLE = """
/* 暖米色工作台：深石墨顶栏，深青为唯一强调色 */
QWidget#workspace {
    background-color: #F3EFE6;
    font-family: "Microsoft YaHei UI", "Microsoft YaHei", "Segoe UI", sans-serif;
    color: #29241D;
}

/* 墨色单行顶栏 */
QFrame#masthead {
    background: qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #20262B,stop:0.68 #232D30,stop:1 #1D3234);
    border: none;
}
QFrame#masthead QLabel#appTitle {
    color: #F7F3EB;
    font-size: 17px;
    font-weight: 600;
    letter-spacing: 0.2px;
}
QFrame#masthead QLabel#modeBadge {
    color: #D7E4E2;
    background-color: #2C3838;
    border: none;
    border-radius: 8px;
    padding: 0 12px;
    font-size: 12px;
    font-weight: 600;
}
QFrame#masthead QLabel#editionBadge {
    color: #D7E4E2;
    background-color: #2C3838;
    border: 1px solid #3E4E4C;
    border-radius: 6px;
    padding: 2px 7px;
    font-size: 12px;
    font-weight: 600;
}
QFrame#masthead QPushButton {
    background: #303C40;
    border: 1px solid transparent;
    border-radius: 6px;
    color: #F3FFFC;
    padding: 0;
    font-size: 13px;
    font-weight: 500;
}
QFrame#masthead QPushButton:hover { background: #3D5053; }
QFrame#masthead QPushButton:focus { border-color: #83E8D6; }
QFrame#masthead QPushButton:pressed { background: #174843; }
QFrame#masthead QPushButton#topSecondary::menu-indicator { image: none; width: 0; }
QTabBar#seriesMode::tab, QPushButton#seriesButton {
    font: 13px "Microsoft YaHei";
    height: 30px;
    padding: 0 8px;
    border: 1px solid transparent;
    color: #343B39;
    background: #FFFCF6;
    border-radius: 6px;
}
QTabBar#seriesMode::tab { width:78px; }
QTabBar#seriesMode::tab:first { border-top-right-radius:0; border-bottom-right-radius:0; }
QTabBar#seriesMode::tab:last { border-top-left-radius:0; border-bottom-left-radius:0; }
QTabBar#seriesMode::tab:hover, QPushButton#seriesButton:hover { background: #DBECE7; }
QTabBar#seriesMode::tab:selected {background:#CFE8E1; color:#0D4944; font-weight:600;}
QTabBar#seriesMode::tab:focus, QPushButton#seriesButton:focus { border-color:#0F766E; }
QPushButton#seriesButton:pressed { background:#C3DED8; }
QPushButton#seriesButton:disabled {background:#EDE8DF; color:#615B54;}
QScrollArea#settingsScroll,
QScrollArea#settingsScroll > QWidget,
QScrollArea#settingsScroll QWidget#qt_scrollarea_viewport {
    background-color: #FFFCF6;
    border: none;
}
QFrame#settings {
    background-color: #FFFCF6;
    border: none;
}
QFrame#settings QLabel {
    color: #2C3336;
    font-size: 12px;
}
QFrame#settings QLabel#channelName {
    color: #20282D;
    font-size: 13px;
    font-weight: 600;
}
QFrame#settings QLabel#channelHint {
    color: #59544F;
    font-size: 12px;
}
QFrame#settings QLabel#channelStatus {
    color: #3A4448;
    font-size: 12px;
    font-weight: 600;
}
QFrame#settings QLabel#mutedHint {
    color: #59544F;
    font-size: 12px;
}
QFrame#settings QPushButton#sectionToggle {
    background-color: transparent;
    border: none;
    border-radius: 6px;
    color: #20282D;
    font-size: 13px;
    font-weight: 600;
    text-align: left;
    padding: 8px 4px;
}
QFrame#settings QPushButton#sectionToggle:hover {
    background-color: #F2F0EB;
    color: #20282D;
}
QFrame#settings QLabel#sectionMeta {
    color: #544B42;
    font-size: 12px;
    font-weight: 500;
}
QFrame#settings QLabel#railNote {
    color: #544B42;
    font-size: 12px;
    padding-top: 4px;
}
QFrame#settings QPushButton {
    background-color: #FCFCF8;
    color: #20282D;
    border: 1px solid #D5D0C8;
}
QFrame#settings QPushButton:hover {
    background-color: #F2F0EB;
    border-color: #8AA8A4;
    color: #1F4E54;
}
QFrame#settings QPushButton#subtleBtn,
QFrame#settings QPushButton#connect_btn {
    background-color: #F7F5F0;
    color: #2C3336;
    border: 1px solid #D5D0C8;
    font-weight: 600;
}
QFrame#settings QPushButton#subtleBtn:hover,
QFrame#settings QPushButton#connect_btn:hover {
    background-color: #EFEDE7;
    border-color: #8AA8A4;
    color: #1F4E54;
}
QFrame#settings QLineEdit,
QFrame#settings QComboBox,
QFrame#settings QDoubleSpinBox,
QFrame#controls QSpinBox {
    color: #0F172A;
    background-color: #FFFFFF;
    border: 1px solid #D5D0C8;
    padding: 4px 8px;
    border-radius: 6px;
    font-family: "Consolas", "Microsoft YaHei UI", monospace;
    font-size: 13px;
    min-height: 24px;
}
QFrame#settings QComboBox {
    font-family: "Microsoft YaHei UI", "Microsoft YaHei", "Segoe UI", sans-serif;
    font-size: 12px;
}
QFrame#settings QComboBox QAbstractItemView {
    background-color: #FFFFFF;
    color: #0F172A;
    selection-background-color: #E4EFEE;
    selection-color: #0F172A;
}
QFrame#settings QLineEdit:focus,
QFrame#settings QComboBox:focus,
QFrame#settings QDoubleSpinBox:focus,
QFrame#controls QSpinBox:focus {
    background-color: #FFFFFF;
    border-color: #2F6F78;
}
QFrame#settings QPushButton#connect_btn:focus, QFrame#settings QPushButton#subtleBtn:focus {
    border-color: #0F766E;
}
QFrame#settings QPushButton#connect_btn:pressed, QFrame#settings QPushButton#subtleBtn:pressed {
    background:#D6EAE3;
}
QFrame#settings QLineEdit:read-only {
    background-color: #F2F0EB;
    color: #20282D;
    border-color: #D5D0C8;
}

/* 主工作区：暖白平面，少卡片叠层 */
QWidget#workspace {
    background-color: #F3EFE6;
}
QFrame#panel, QFrame#analysisPanel, QFrame#readingPanel {
    background-color: #FFFCF6;
    border: none;
    border-radius: 12px;
}
QScrollArea#workScroll {
    background: #F3EFE6;
    border: none;
}
QLabel#tableResult {
    color: #155A54;
    font-size: 13px;
    font-weight: 600;
}
QLabel#startLead {
    color: #304B49;
    font-size: 13px;
}
QPushButton#emptyAction {
    color: #0F665F;
    background: transparent;
    border: 1px solid transparent;
    padding: 4px 8px;
    min-height: 34px;
    font-weight: 600;
}
QPushButton#emptyAction:hover, QPushButton#emptyAction:focus {
    background: #E5F2F0;
}
QFrame#readingPanel QPushButton#record {
    min-height: 34px;
}
QLabel#readingsHeading {
    color: #29241D;
    font-size: 15px;
    font-weight: 600;
}
QLabel#readingsMeta {
    color: #544B42;
    font-size: 12px;
}
QLabel#minTableTitle {
    color: #0F5C56;
    font-size: 13px;
    font-weight: 600;
}
QLabel#maxTableTitle {
    color: #3F3830;
    font-size: 13px;
    font-weight: 600;
}

/* 顶部实测结果条（等宽数字防抖动） */
QFrame#metricTile {
    background: transparent;
    border: none;
}
QLabel#sourceLine {
    color: #8A5A12;
    font-size: 12px;
    font-weight: 600;
}
QLabel#emptyTitle {
    color: #29241D;
    font-size: 15px;
    font-weight: 600;
}
QLabel#conditionTitle {
    color: #544B42;
    font-size: 12px;
    font-weight: 600;
}
QLabel#conditionCaption {
    color: #544B42;
    font-size: 12px;
}
QLabel#conditionValue {
    color: #29241D;
    font-family: "Consolas", "Microsoft YaHei UI", monospace;
    font-size: 13px;
    font-weight: 600;
}
QLabel#metricCaption {
    color: #50473F;
    font-size: 13px;
    font-weight: 600;
}
QLabel#metricValue {
    color: #29241D;
    font-family: "Consolas", "Microsoft YaHei UI", monospace;
    font-size: 15px;
    font-weight: 600;
}
QLabel#metricValuePrimary {
    color: #0F3F3C;
    font-family: "Consolas", "Microsoft YaHei UI", monospace;
    font-size: 17px;
    font-weight: 600;
}
QLabel#metricValueUnc {
    color: #29241D;
    font-family: "Consolas", "Microsoft YaHei UI", monospace;
    font-size: 15px;
    font-weight: 600;
}
QLabel#metricValueRef {
    color: #3F3830;
    font-family: "Consolas", "Microsoft YaHei UI", monospace;
    font-size: 15px;
    font-weight: 600;
}
QLabel#diagnosisTitle {
    color: #0F3F3C;
    font-size: 13px;
    font-weight: 600;
}
QLabel#diagnosisText {
    color: #234D48;
    font-size: 13px;
}
QLabel#diagnosisSource {
    color: #0F766E;
    font-size: 12px;
    font-weight: 600;
}
QLabel#metricHint {
    color: #544B42;
    font-size: 12px;
}
QLabel#metricSub {
    color: #59544F;
    font-family: "Consolas", "Microsoft YaHei UI", monospace;
    font-size: 12px;
}


/* 离线模拟数据标识徽章（克制琥珀提示色，不与主蓝或急停红冲突） */
QLabel#simBadge {
    color: #8A5A12;
    font-size: 12px;
    font-weight: 600;
}
QLabel#importBadge {
    color: #8A5A12;
    background-color: #F8F1E3;
    border: 1px solid #E4D3B0;
    border-radius: 6px;
    padding: 2px 8px;
    font-size: 12px;
    font-weight: 600;
}
QLabel#measuredBadge {
    color: #0F766E;
    background-color: #F0FDFA;
    border: 1px solid #99F6E4;
    border-radius: 6px;
    padding: 2px 8px;
    font-size: 12px;
    font-weight: 600;
}

/* 收起左栏后的三路设备概要，状态与数据来源、运行状态分开显示 */
QFrame#deviceStrip {
    background: transparent;
    border: none;
}
QLabel#stripChannel {
    color: #5C564F;
    font-size: 13px;
}

/* 图表标题与实时点位 */
QLabel#chartTitle {
    color: #29241D;
    font-size: 15px;
    font-weight: 600;
}
QLabel#latestPoint {
    color: #544B42;
    font-family: "Consolas", "Microsoft YaHei UI", monospace;
    font-size: 12px;
}

/* 状态提示条 */
QLabel#alertBar {
    color: #544B42;
    background: transparent;
    font-size: 12px;
    padding: 0;
}

/* 底部控制栏 */
QFrame#controls {
    background-color: #FFFCF6;
    border: none;
}

/* 按钮层级：默认次要描边按钮 */
QPushButton {
    background-color: #FFFCF6;
    color: #29241D;
    border: 1px solid #DED4C3;
    border-radius: 6px;
    font-size: 13px;
    font-weight: 500;
    padding: 4px 8px;
}
QPushButton:hover {
    background-color: #F7F3EB;
    border-color: #C4B8A8;
}
QPushButton:pressed {
    background-color: #EFE6D8;
}
QPushButton:focus {
    border-color: #0F766E;
}

/* 弱化次要按钮 */
QPushButton#subtleBtn {
    background-color: #FFFCF6;
    color: #3F3830;
    border: 1px solid #DED4C3;
    font-size: 13px;
    padding: 4px 8px;
}
QPushButton#subtleBtn:hover {
    background-color: #F7F3EB;
    border-color: #C4B8A8;
    color: #29241D;
}
QPushButton#subtleBtn:checked {
    background-color: #E5F2F0;
    border-color: #0F766E;
    color: #0F3F3C;
}

/* 主操作：深青，只给已具备条件的开始与记录整组 */
QPushButton#start_measure_btn, QPushButton#record {
    background-color: #0F766E;
    border: 1px solid #0F766E;
    color: #FFFCF6;
    font-weight: 600;
    padding: 4px 8px;
    font-size: 15px;
}
QFrame#controls QPushButton#start_measure_btn,
QFrame#controls QPushButton#stop_measure_btn,
QFrame#controls QPushButton#estop_btn {
    min-height: 34px;
    padding: 4px 8px;
    font-size: 15px;
}
QFrame#controls QSpinBox, QFrame#controls QPushButton#direction, QFrame#controls QPushButton#subtleBtn {
    min-height: 22px;
    padding: 4px 8px;
}
QPushButton#start_measure_btn:hover, QPushButton#record:hover {
    background-color: #0C655E;
    border-color: #0C655E;
}
QPushButton#record:disabled {
    background-color: #EEEAE2;
    border: 1px solid #DED4C3;
    color: #5D544B;
}
QPushButton#start_measure_btn:pressed, QPushButton#record:pressed {
    background-color: #0B4F4A;
}
QPushButton#start_measure_btn[blocked="true"] {
    background-color: #F7F3EB;
    border: 1px solid #DED4C3;
    color: #544B42;
    font-weight: 600;
}
QPushButton#start_measure_btn[blocked="true"]:hover {
    background-color: #EFE6D8;
    border-color: #C4B8A8;
    color: #3F3830;
}

/* 语义安全红：仅限急停 */
QPushButton#estop_btn {
    background-color: #D02227;
    border: 1px solid #D02227;
    color: #FFFFFF;
    font-weight: 600;
}
QPushButton#estop_btn:hover {
    background-color: #B91C1C;
    border-color: #B91C1C;
}

/* 方向/连接：克制中性强调（不再使用棕橘色块） */
QPushButton#direction, QPushButton#connect_btn, QPushButton#stop_measure_btn {
    background-color: #F7F5F0;
    color: #20282D;
    border: 1px solid #D5D0C8;
    font-weight: 600;
}
QPushButton#start_measure_btn:focus, QPushButton#stop_measure_btn:focus, QPushButton#estop_btn:focus {
    border: 1px solid #132F42;
}
QPushButton#record:focus {
    border: 2px solid #132F42;
}
QPushButton#direction:hover, QPushButton#connect_btn:hover, QPushButton#stop_measure_btn:hover {
    background-color: #EFEDE7;
    border-color: #8AA8A4;
    color: #1F4E54;
}

QPushButton:disabled, QPushButton#start_measure_btn:disabled, QPushButton#stop_measure_btn:disabled {
    background-color: #EFE6D8;
    color: #544B42;
    border: 1px solid #DED4C3;
}
QFrame#settings QPushButton#connect_btn:disabled, QFrame#settings QPushButton#subtleBtn:disabled,
QFrame#settings QPushButton:disabled {
    background-color: #EFEDE7;
    color: #59544F;
    border: 1px solid #D5D0C8;
}
"""

# 数据处理 / 数据组处理对话框：暖白、深石墨、深青。不改主工作台结构。
SCIENCE_DIALOG_STYLE = """
QDialog {
    background-color: #F7F3EB;
    color: #29241D;
    font-family: "Microsoft YaHei UI", "Microsoft YaHei", "Segoe UI", sans-serif;
    font-size: 13px;
}
QDialog QLabel {
    color: #29241D;
    font-size: 13px;
}
QLabel#scienceHead {
    color: #20262B;
    font-size: 14px;
    font-weight: 600;
}
QLabel#scienceNote {
    color: #3F4A4A;
    font-size: 12px;
}
QFrame#sourceBanner {
    background-color: #FFFCF6;
    border: 1px solid #D7CDBD;
    border-left: 4px solid #0F766E;
    border-radius: 6px;
}
QFrame#sourceBanner QLabel {
    color: #20262B;
    font-size: 13px;
}
QTableWidget {
    background-color: #FFFCF6;
    alternate-background-color: #F3EFE6;
    border: 1px solid #DED4C3;
    gridline-color: #E7E0D4;
    color: #29241D;
    font-size: 13px;
    selection-background-color: #D7EBE8;
    selection-color: #0F3F3C;
}
QHeaderView::section {
    background-color: #EFE8DC;
    color: #20262B;
    border: none;
    border-bottom: 1px solid #DED4C3;
    border-right: 1px solid #E7E0D4;
    padding: 6px 6px;
    font-size: 12px;
    font-weight: 600;
}
QComboBox, QLineEdit, QTextEdit {
    background-color: #FFFCF6;
    border: 1px solid #DED4C3;
    border-radius: 4px;
    color: #29241D;
    padding: 3px 8px;
}
QPushButton {
    background-color: #FFFCF6;
    border: 1px solid #DED4C3;
    border-radius: 4px;
    color: #29241D;
    padding: 4px 12px;
}
QPushButton:hover {
    background-color: #F3EFE6;
    border-color: #0F766E;
    color: #0F3F3C;
}
QPushButton#sciencePrimary {
    background-color: #0F766E;
    border: 1px solid #0F766E;
    color: #FFFFFF;
    font-weight: 600;
}
QPushButton#sciencePrimary:hover {
    background-color: #0C655E;
    color: #FFFFFF;
}
QScrollArea {
    background-color: #F7F3EB;
    border: none;
}
QMenu {
    background-color: #FFFCF6;
    color: #29241D;
    border: 1px solid #DED4C3;
    padding: 6px;
}
QMenu::item {
    padding: 7px 18px;
}
QMenu::item:selected {
    background-color: #D7EBE8;
    color: #0F3F3C;
}
"""

# 离线演示对话框：独立预览，不改主工作台。
DEMO_DIALOG_STYLE = """
QDialog {
    background-color: #F7F3EB;
    color: #29241D;
    font-family: "Microsoft YaHei UI", "Microsoft YaHei", "Segoe UI", sans-serif;
    font-size: 13px;
}
QLabel#demoBanner {
    color: #9A3412;
    background-color: #FFF7ED;
    border: 1px solid #FDBA74;
    border-radius: 6px;
    padding: 8px 12px;
    font-size: 16px;
    font-weight: 700;
}
QLabel#demoStep {
    color: #20262B;
    font-size: 16px;
    font-weight: 700;
}
QLabel#demoSource, QLabel#demoHint, QLabel#demoBody {
    color: #3F3830;
    font-size: 13px;
}
QLabel#demoHint {
    color: #756C5F;
    font-size: 12px;
}
QFrame#demoCard {
    background-color: #FFFCF6;
    border: 1px solid #DED4C3;
    border-radius: 8px;
}
QTextEdit#demoDraft {
    background-color: #FFFCF6;
    border: 1px solid #DED4C3;
    color: #29241D;
    font-size: 13px;
}
QPushButton#demoNext {
    background-color: #0F766E;
    border: 1px solid #0F766E;
    color: #FFFFFF;
    font-weight: 700;
    padding: 6px 14px;
}
QPushButton#demoNext:hover {
    background-color: #0C655E;
    color: #FFFFFF;
}
QTableWidget {
    background-color: #FFFCF6;
    border: 1px solid #DED4C3;
    gridline-color: #E7E0D4;
    color: #29241D;
}
QLabel#demoHero { color: #20262B; font-size: 27px; font-weight: 700; }
QLabel#demoSubtitle { color: #756C5F; font-size: 13px; }
QFrame#demoMetric { background: #EFF5F0; border: 1px solid #CFDED4; border-radius: 7px; }
QLabel#demoMetricLabel { color: #364B47; font-size: 13px; font-weight: 600; }
QLabel#demoMetricValue { color: #074F49; font-family: "Consolas", "Microsoft YaHei"; font-size: 25px; font-weight: 700; }
QLabel#demoBody { font-size: 15px; }
"""
